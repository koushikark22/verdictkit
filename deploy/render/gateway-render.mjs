#!/usr/bin/env node
/*
 * VerdictKit public demonstration gateway for Render (deployment/render-demo branch only).
 *
 * This is a separate file from scripts/gateway.mjs. The certified local gateway stays loopback-only
 * and unchanged. This gateway is the ONLY listener on a non-loopback address in the Render image:
 *
 *   0.0.0.0:$PORT   this gateway (user vk-gateway, no access to vault, drafts, keys or the socket)
 *   127.0.0.1:8000  certified FastAPI backend (vk-custodian), never published
 *   /run/vk/...     examiner Unix socket (vk-examiner), never published
 *
 * Controls added for public exposure (docs: deploy/render/README.md, SECURITY_REVIEW_BATCH3.md NB-1..NB-5):
 *   - Host allowlist (RENDER_EXTERNAL_HOSTNAME + VK_PUBLIC_HOSTS); 421 otherwise.           [NB-2]
 *   - Cross-site write refusal: Origin allowlist + Sec-Fetch-Site + JSON/zip content types. [NB-1]
 *   - Case ownership: a case is reachable only from the browser session that created it
 *     (HttpOnly, SameSite=Strict cookie). Other sessions get the backend's 404 shape.      [cross-user exposure]
 *   - No per-request logging; the backend runs with its access log disabled.               [NB-3]
 *   - ':' and '~' refused in paths (NTFS alias names).                                     [NB-5]
 *   - Per-client and global rate, concurrency, body-size, stream and case-count limits.   [resource exhaustion]
 *   - Sample-data policy: no free text reaches the engine (pastedText refused, form strings
 *     restricted to short code/number tokens). Uploaded bundles are replayed, never stored.
 *
 * Standard library only. Configuration is by environment variable; there is no bind-address option.
 */
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

const CONTRACT = "1.2.0";
const BIND = "0.0.0.0";
const env = process.env;
const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(env.VK_APP_ROOT ?? path.join(here, "..", ".."));

function log(line) { process.stdout.write(`[gateway] ${line}\n`); }
function die(line) { process.stderr.write(`[gateway] FATAL ${line}\n`); process.exit(2); }

function intEnv(name, fallback, lo, hi) {
  const raw = env[name] ?? String(fallback);
  const v = Number(raw);
  if (!Number.isInteger(v) || v < lo || v > hi) die(`${name} must be an integer from ${lo} to ${hi}`);
  return v;
}

const port = intEnv("PORT", 10000, 1024, 65535);
const apiPort = intEnv("VK_API_PORT", 8000, 1024, 65535);
if (port === apiPort) die("PORT must differ from the backend port");

// ── Host allowlist ────────────────────────────────────────────────────────────────────────────────
const HOST_RE = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*(?::[0-9]{1,5})?$/;
const hosts = new Set();
for (const raw of [...(env.VK_PUBLIC_HOSTS ?? "").split(","), env.RENDER_EXTERNAL_HOSTNAME ?? ""]) {
  const h = raw.trim().toLowerCase();
  if (!h) continue;
  if (!HOST_RE.test(h)) die(`invalid public host name: ${JSON.stringify(raw)}`);
  hosts.add(h);
}
if (hosts.size === 0) die("no public host configured (set VK_PUBLIC_HOSTS or run on Render)");
// Plain-http origins exist only for local acceptance runs; on Render every origin is https.
const allowHttp = env.VK_ALLOW_HTTP_ORIGIN === "1";
const origins = new Set();
for (const h of hosts) { origins.add(`https://${h}`); if (allowHttp) origins.add(`http://${h}`); }
const secureCookie = !allowHttp;

// ── Limits (defaults sized for a 0.5 CPU / 512 MB instance) ──────────────────────────────────────────
const L = {
  reqPerMin: intEnv("VK_LIMIT_REQ_PER_MIN", 300, 10, 100000),            // everything, per client
  apiPerMin: intEnv("VK_LIMIT_API_PER_MIN", 120, 5, 100000),              // /api/*, per client
  writesPerMin: intEnv("VK_LIMIT_WRITES_PER_MIN", 60, 1, 100000),        // POST/PATCH, per client
  globalWritesPerMin: intEnv("VK_LIMIT_GLOBAL_WRITES_PER_MIN", 100, 1, 100000),
  uploadsPerMin: intEnv("VK_LIMIT_UPLOADS_PER_MIN", 12, 1, 1000),         // bundle uploads, per client
  inflight: intEnv("VK_LIMIT_INFLIGHT", 32, 1, 1000),                    // proxied requests, global
  inflightPerClient: intEnv("VK_LIMIT_INFLIGHT_PER_CLIENT", 8, 1, 1000),
  streams: intEnv("VK_LIMIT_STREAMS", 24, 1, 1000),                      // open progress streams, global
  streamsPerClient: intEnv("VK_LIMIT_STREAMS_PER_CLIENT", 3, 1, 100),
  casesPerSession: intEnv("VK_LIMIT_CASES_PER_SESSION", 25, 1, 10000),
  casesTotal: intEnv("VK_LIMIT_CASES_TOTAL", 2000, 10, 100000),
  writesPerCase: intEnv("VK_LIMIT_WRITES_PER_CASE", 40, 5, 10000),
  jsonBytes: 64 * 1024,                                                  // backend allows 256 KiB; samples are < 4 KiB
  uploadBytes: 8 * 1024 * 1024,                                          // same as the backend's MAX_BUNDLE
  caseTtlMs: 24 * 60 * 60 * 1000,                                        // the backend's judge-mode expiry
};

// ── Static UI, preloaded once (no file system access per request) ────────────────────────────────────
const MOUNTS = [
  { prefix: "/quote/", dir: path.join(root, "apps", "quote-autopsy", "web", "dist") },
  { prefix: "/reel/", dir: path.join(root, "apps", "reel-autopsy", "web", "dist") },
  { prefix: "/", dir: path.join(root, "ui", "hub", "dist") },
];
const MIME = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8", ".json": "application/json; charset=utf-8", ".svg": "image/svg+xml",
  ".png": "image/png", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8", ".woff2": "font/woff2",
};
for (const m of MOUNTS) {
  m.files = new Map();
  const walk = (dir, rel) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      if (entry.name.startsWith(".")) continue;
      const r = rel ? `${rel}/${entry.name}` : entry.name;
      if (entry.isDirectory()) walk(path.join(dir, entry.name), r);
      else if (entry.isFile() && !r.endsWith(".map")) m.files.set(r, fs.readFileSync(path.join(dir, entry.name)));
    }
  };
  if (!fs.existsSync(path.join(m.dir, "index.html"))) die(`UI not built: ${path.relative(root, m.dir)}/index.html missing`);
  walk(m.dir, "");
}

const SECURITY = {
  "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY",
  "Cross-Origin-Resource-Policy": "same-origin", "Cross-Origin-Opener-Policy": "same-origin",
  "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
  ...(allowHttp ? {} : { "Strict-Transport-Security": "max-age=31536000" }),
};
const REQUEST_HEADERS = ["accept", "content-type", "last-event-id"];
const RESPONSE_HEADERS = ["content-type", "content-length", "content-disposition", "cache-control", "x-verdictkit-contract", "retry-after"];

// ── Helpers ──────────────────────────────────────────────────────────────────────────────────────────
function send(res, status, body, headers = {}) {
  if (res.headersSent) return res.destroy();
  res.writeHead(status, { ...SECURITY, "Cache-Control": "no-store", ...headers });
  res.end(body);
}
function sendJson(res, status, value, headers = {}) {
  const body = JSON.stringify(value);
  send(res, status, body, { "Content-Type": "application/json; charset=utf-8", "Content-Length": Buffer.byteLength(body), ...headers });
}
/** Errors in the contract's own shape, so the UI shows the message instead of a contract mismatch. */
function apiError(res, status, code, message, extra = {}) {
  sendJson(res, status, { contractVersion: CONTRACT, error: { code, message, field: null } }, extra);
}

// Client identity for per-client limits. On Render the public ingress sets CF-Connecting-IP to the
// connecting client's address and overwrites any client-supplied value, so it is the only trusted source.
// X-Forwarded-For is never read. A request without a valid trusted header (not expected on Render) is
// put in one shared "untrusted" bucket: it can neither borrow another client's quota nor mint new ones.
// IPv6 clients are bucketed per /64, so rotating addresses inside one allocation gains nothing.
const IP_HEADER = (env.VK_CLIENT_IP_HEADER ?? "cf-connecting-ip").toLowerCase();
if (IP_HEADER !== "socket" && !/^[a-z0-9-]{1,64}$/.test(IP_HEADER)) die("VK_CLIENT_IP_HEADER must be a header name or 'socket'");
function v6Prefix64(v) {
  let s = v.toLowerCase().split("%")[0];
  const tail4 = /^(.*:)(\d+)\.(\d+)\.(\d+)\.(\d+)$/.exec(s);
  if (tail4) {
    const o = tail4.slice(2).map(Number);
    s = `${tail4[1]}${((o[0] << 8) | o[1]).toString(16)}:${((o[2] << 8) | o[3]).toString(16)}`;
  }
  const parts = s.split("::");
  const head = parts[0] ? parts[0].split(":") : [];
  const tail = parts.length > 1 && parts[1] ? parts[1].split(":") : [];
  const groups = parts.length > 1 ? [...head, ...Array(8 - head.length - tail.length).fill("0"), ...tail] : head;
  return `${groups.slice(0, 4).map((g) => parseInt(g, 16).toString(16)).join(":")}::/64`;
}
function bucketIp(raw) {
  if (typeof raw !== "string") return null;
  const v = raw.trim();
  const kind = net.isIP(v);
  if (kind === 4) return v;
  if (kind !== 6) return null;
  const mapped = /^::ffff:(\d+\.\d+\.\d+\.\d+)$/i.exec(v);
  return mapped ? mapped[1] : v6Prefix64(v);
}
function clientKey(req) {
  if (IP_HEADER === "socket") return bucketIp(req.socket.remoteAddress) ?? "untrusted:socket";
  return bucketIp(req.headers[IP_HEADER]) ?? "untrusted:no-client-ip";
}

// Fixed 60 s windows with a hard bound on tracked keys. Map order is window-start order (an expired key
// is deleted before it is re-inserted), so expired entries are always at the front and cleanup stops at
// the first live one. When the bound is reached and nothing has expired, a NEW key is refused (429)
// rather than growing the map; keys already tracked keep being served normally.
const MAX_TRACKED = intEnv("VK_LIMIT_TRACKED_CLIENTS", 20000, 100, 200000);
class Window {
  constructor(limit, maxKeys = MAX_TRACKED) { this.limit = limit; this.maxKeys = maxKeys; this.map = new Map(); }
  sweep(now = Date.now()) {
    for (const [k, v] of this.map) { if (now - v.start < 60000) break; this.map.delete(k); }
  }
  hit(key, now = Date.now()) {
    let w = this.map.get(key);
    if (w && now - w.start >= 60000) { this.map.delete(key); w = undefined; }
    if (!w) {
      if (this.map.size >= this.maxKeys) this.sweep(now);
      if (this.map.size >= this.maxKeys) {
        const oldest = this.map.values().next().value;
        return Math.max(1, Math.ceil((oldest.start + 60000 - now) / 1000));
      }
      w = { start: now, count: 0 };
      this.map.set(key, w);
    }
    if (w.count >= this.limit) return Math.max(1, Math.ceil((w.start + 60000 - now) / 1000));
    w.count += 1;
    return 0;
  }
}
const rlAll = new Window(L.reqPerMin), rlApi = new Window(L.apiPerMin), rlWrite = new Window(L.writesPerMin);
const rlGlobalWrite = new Window(L.globalWritesPerMin), rlUpload = new Window(L.uploadsPerMin);
const WINDOWS = [rlAll, rlApi, rlWrite, rlGlobalWrite, rlUpload];
setInterval(() => { const now = Date.now(); for (const w of WINDOWS) w.sweep(now); }, 15000).unref();

class Gauge {
  constructor(total, per) { this.total = total; this.per = per; this.n = 0; this.by = new Map(); }
  take(key) {
    const k = this.by.get(key) ?? 0;
    if (this.n >= this.total || k >= this.per) return null;
    this.n += 1; this.by.set(key, k + 1);
    let released = false;
    return () => {
      if (released) return; released = true;
      this.n -= 1; const left = (this.by.get(key) ?? 1) - 1;
      if (left <= 0) this.by.delete(key); else this.by.set(key, left);
    };
  }
}
const inflight = new Gauge(L.inflight, L.inflightPerClient);
const streams = new Gauge(L.streams, L.streamsPerClient);
const uploadsActive = new Gauge(2, 1);   // the backend serves two uploads at a time

// ── Sessions and case ownership (in memory; the backend's disposable keys also reset on restart) ──────
const SID_RE = /^[A-Za-z0-9_-]{43}$/;
const CASE_RE = /^case_[0-9a-f]{32}$/;
const cases = new Map();            // caseId -> { sid, at, writes }
const sessionCases = new Map();     // sid -> count of live cases

function session(req, res) {
  const m = /(?:^|;\s*)vk_demo_sid=([^;]+)/.exec(String(req.headers.cookie ?? ""));
  if (m && SID_RE.test(m[1])) return m[1];
  const sid = crypto.randomBytes(32).toString("base64url");
  res.setHeader("Set-Cookie",
    `vk_demo_sid=${sid}; Path=/; Max-Age=86400; HttpOnly; SameSite=Strict${secureCookie ? "; Secure" : ""}`);
  return sid;
}
function pruneCases(now = Date.now()) {
  for (const [id, c] of cases) {
    if (now - c.at < L.caseTtlMs) continue;
    cases.delete(id);
    const n = (sessionCases.get(c.sid) ?? 1) - 1;
    if (n <= 0) sessionCases.delete(c.sid); else sessionCases.set(c.sid, n);
  }
}
setInterval(pruneCases, 60000).unref();
function ownedCase(id, sid) {
  const c = cases.get(id);
  if (!c || c.sid !== sid || Date.now() - c.at >= L.caseTtlMs) return null;
  return c;
}
function registerCase(id, sid) {
  if (cases.has(id)) return;
  cases.set(id, { sid, at: Date.now(), writes: 0 });
  sessionCases.set(sid, (sessionCases.get(sid) ?? 0) + 1);
}

// ── Sample-data policy: structured tokens only, no free text ─────────────────────────────────────────
const KEY_RE = /^[A-Za-z_][A-Za-z0-9_.]{0,63}$/;
const TOKEN_RE = /^[A-Za-z0-9_.:+/-]{0,40}$/;
function policyViolation(body) {
  if (body === null || typeof body !== "object" || Array.isArray(body)) return "The request body must be a JSON object";
  if (body.pastedText !== undefined && body.pastedText !== null && body.pastedText !== "") {
    return "Free-text input is disabled on this public demonstration. Use the guided samples or the structured form.";
  }
  let budget = 0;
  const walk = (v, depth) => {
    if (++budget > 2000 || depth > 8) return "The request is too complex for this demonstration";
    if (v === null || typeof v === "boolean") return null;
    if (typeof v === "number") return Number.isFinite(v) ? null : "Numbers must be finite";
    if (typeof v === "string") {
      return TOKEN_RE.test(v) ? null
        : "Only numbers and short codes are accepted on this public demonstration (no names, addresses or other free text).";
    }
    if (Array.isArray(v)) { for (const x of v) { const e = walk(x, depth + 1); if (e) return e; } return null; }
    if (typeof v === "object") {
      for (const [k, x] of Object.entries(v)) {
        if (!KEY_RE.test(k)) return "Unexpected field name";
        const e = walk(x, depth + 1); if (e) return e;
      }
      return null;
    }
    return "Unsupported value";
  };
  return walk(body, 0);
}

// ── Body reading with a hard cap ─────────────────────────────────────────────────────────────────────
function readBody(req, cap) {
  return new Promise((resolve) => {
    const declared = req.headers["content-length"];
    if (declared !== undefined && (!/^[0-9]{1,10}$/.test(declared) || Number(declared) > cap)) return resolve({ tooLarge: true });
    const chunks = []; let total = 0; let done = false;
    const finish = (v) => { if (!done) { done = true; resolve(v); } };
    req.on("data", (c) => {
      total += c.length;
      if (total > cap) { finish({ tooLarge: true }); req.resume(); return; }
      chunks.push(c);
    });
    req.on("end", () => finish({ body: Buffer.concat(chunks) }));
    req.on("error", () => finish({ aborted: true }));
    req.on("aborted", () => finish({ aborted: true }));
  });
}

// ── Proxy ────────────────────────────────────────────────────────────────────────────────────────────
function forwardHeaders(req, body) {
  const h = {};
  for (const name of REQUEST_HEADERS) if (req.headers[name]) h[name] = req.headers[name];
  if (body) h["content-length"] = String(body.length);
  return h;
}
/**
 * Proxy one request. `body` (Buffer) is sent instead of the request stream when given.
 * `inspect(status, buffer)` is called with the whole response when given (small JSON responses only).
 */
function proxy(req, res, pathAndQuery, { body, inspect, stream = false, timeoutMs = 60000, uploadCap = 0, release } = {}) {
  const upstream = http.request({ host: "127.0.0.1", port: apiPort, method: req.method, path: pathAndQuery,
    headers: forwardHeaders(req, body) }, (up) => {
    const out = { ...SECURITY };
    for (const name of RESPONSE_HEADERS) if (up.headers[name]) out[name] = up.headers[name];
    if (inspect) {
      const chunks = []; let total = 0;
      up.on("data", (c) => { total += c.length; if (total <= 512 * 1024) chunks.push(c); });
      up.on("end", () => {
        const buf = Buffer.concat(chunks);
        if (total > 512 * 1024) return apiError(res, 502, "BACKEND_RESPONSE_TOO_LARGE", "Backend response refused");
        try { inspect(up.statusCode ?? 502, buf); } catch { /* inspection never blocks the answer */ }
        out["content-length"] = String(buf.length);
        if (!res.headersSent) { res.writeHead(up.statusCode ?? 502, out); res.end(buf); }
      });
      return;
    }
    res.writeHead(up.statusCode ?? 502, out);
    up.pipe(res);
  });
  let refused = false;
  if (!stream) upstream.setTimeout(timeoutMs, () => upstream.destroy(new Error("timeout")));
  upstream.on("error", () => {
    if (refused) return;
    if (res.headersSent) return res.destroy();
    sendJson(res, 502, { error: { code: "BACKEND_UNAVAILABLE", message: "API backend is unavailable" } });
  });
  res.on("close", () => { upstream.destroy(); if (release) release(); });
  if (body !== undefined) { upstream.end(body); return; }
  if (uploadCap) {
    let total = 0;
    req.on("data", (c) => {
      total += c.length;
      if (total > uploadCap && !refused) {
        refused = true;
        req.unpipe(upstream);
        upstream.destroy();
        apiError(res, 413, "BODY_TOO_LARGE", "Request body exceeds size limit");
        req.resume();
      }
    });
  }
  req.pipe(upstream);
}

// Health and claim types are identical for every caller: answer from a short cache so open tabs
// polling every 30 s do not spend the backend's shared request budget.
// Bounded by construction: only these two fixed paths (no query string) are ever stored, one entry each,
// each body at most 512 KiB (the proxy's inspection cap), replaced in place every 10 s.
const CACHEABLE = new Set(["/api/v1/health", "/api/v1/claim-types"]);
const cache = new Map();   // path -> { at, status, headers, body }
function cachedGet(req, res, p) {
  const hit = cache.get(p);
  if (hit && Date.now() - hit.at < 10000) {
    res.writeHead(hit.status, { ...SECURITY, ...hit.headers });
    return res.end(hit.body);
  }
  proxy(req, res, p, { inspect: (status, buf) => {
    if (status === 200 && CACHEABLE.has(p)) cache.set(p, { at: Date.now(), status, body: buf,
      headers: { "content-type": "application/json", "cache-control": "no-store", "x-verdictkit-contract": CONTRACT } });
  } });
}
function backendHealth() {
  return new Promise((resolve) => {
    const hit = cache.get("/api/v1/health");
    if (hit && Date.now() - hit.at < 10000) return resolve(hit.body);
    const r = http.get({ host: "127.0.0.1", port: apiPort, path: "/api/v1/health", timeout: 4000 }, (up) => {
      const chunks = [];
      up.on("data", (c) => chunks.push(c));
      up.on("end", () => {
        const body = Buffer.concat(chunks);
        if (up.statusCode === 200) cache.set("/api/v1/health", { at: Date.now(), status: 200, body,
          headers: { "content-type": "application/json", "cache-control": "no-store", "x-verdictkit-contract": CONTRACT } });
        resolve(up.statusCode === 200 ? body : null);
      });
    });
    r.on("timeout", () => r.destroy());
    r.on("error", () => resolve(null));
  });
}

// ── API routing ──────────────────────────────────────────────────────────────────────────────────────
const UPLOAD_PATHS = new Set(["/api/v1/replays", "/api/v1/demo/verify"]);
const UPLOAD_TYPES = new Set(["application/zip", "application/octet-stream", "application/x-zip-compressed"]);
const mediaType = (req) => String(req.headers["content-type"] ?? "").split(";")[0].trim().toLowerCase();

async function api(req, res, url, pathname, client, sid) {
  const method = req.method ?? "";
  if (!["GET", "HEAD", "POST", "PATCH"].includes(method)) return apiError(res, 405, "METHOD_NOT_ALLOWED", "HTTP method unavailable");
  // Fetch metadata: the API is for this origin's own pages only.
  const site = req.headers["sec-fetch-site"];
  if (site !== undefined && site !== "same-origin" && site !== "none") {
    return apiError(res, 403, "CROSS_SITE_REFUSED", "Cross-site requests are refused");
  }
  const unsafe = method === "POST" || method === "PATCH";
  if (unsafe) {
    const origin = req.headers.origin;
    if (origin !== undefined && !origins.has(origin)) return apiError(res, 403, "CROSS_SITE_REFUSED", "Cross-site requests are refused");
  }
  const target = url.pathname + url.search;
  // Health and claim types come from a 10 s cache and never reach the backend: not counted.
  if (method === "GET" && CACHEABLE.has(pathname) && !url.search) {
    return cachedGet(req, res, pathname);
  }
  let wait = rlApi.hit(client);
  if (wait) return apiError(res, 429, "RATE_LIMITED", "Request rate limit exceeded", { "Retry-After": String(wait) });
  if (unsafe) {
    wait = rlWrite.hit(client) || rlGlobalWrite.hit("*");
    if (wait) return apiError(res, 429, "RATE_LIMITED", "Request rate limit exceeded", { "Retry-After": String(wait) });
  }

  const release = inflight.take(client);
  if (!release) return apiError(res, 503, "BUSY", "The demonstration is busy; retry shortly", { "Retry-After": "5" });
  let handedOff = false;
  try {
    // Bundle uploads (Verify Lab, replay): streamed, size-capped, never stored by the gateway.
    if (UPLOAD_PATHS.has(pathname)) {
      if (method !== "POST") return apiError(res, 405, "METHOD_NOT_ALLOWED", "HTTP method unavailable");
      if (!UPLOAD_TYPES.has(mediaType(req))) return apiError(res, 415, "UNSUPPORTED_MEDIA_TYPE", "A bundle must be sent as application/zip");
      const declared = req.headers["content-length"];
      if (declared !== undefined && (!/^[0-9]{1,10}$/.test(declared) || Number(declared) > L.uploadBytes)) {
        return apiError(res, 413, "BODY_TOO_LARGE", "Request body exceeds size limit");
      }
      wait = rlUpload.hit(client);
      if (wait) return apiError(res, 429, "RATE_LIMITED", "Upload rate limit exceeded", { "Retry-After": String(wait) });
      const slot = uploadsActive.take(client);
      if (!slot) return apiError(res, 429, "RATE_LIMITED", "Replay capacity exhausted; retry later", { "Retry-After": "5" });
      handedOff = true;
      return proxy(req, res, target, { uploadCap: L.uploadBytes, timeoutMs: 90000, release: () => { slot(); release(); } });
    }

    // Case routes: ownership is checked before anything reaches the backend.
    let caseId = null;
    if (pathname.startsWith("/api/v1/cases/")) {
      caseId = pathname.split("/")[4] ?? "";
      const owned = CASE_RE.test(caseId) ? ownedCase(caseId, sid) : null;
      if (!owned) return apiError(res, 404, "NOT_FOUND", "Case unavailable");
      if (unsafe && ++owned.writes > L.writesPerCase) return apiError(res, 429, "RATE_LIMITED", "This case has reached its demonstration limit");
    }

    if (unsafe) {
      if (mediaType(req) !== "application/json") return apiError(res, 415, "UNSUPPORTED_MEDIA_TYPE", "Requests must be sent as application/json");
      const read = await readBody(req, L.jsonBytes);
      if (read.aborted) return res.destroy();
      if (read.tooLarge) return apiError(res, 413, "BODY_TOO_LARGE", "Request body exceeds size limit");
      if (read.body.length) {
        let parsed;
        try { parsed = JSON.parse(read.body.toString("utf8")); } catch { return apiError(res, 400, "SCHEMA_INVALID", "Request body is not valid JSON"); }
        const violation = policyViolation(parsed);
        if (violation) return apiError(res, 422, "DEMO_POLICY", violation);
      }
      if (pathname === "/api/v1/cases" && method === "POST") {
        pruneCases();
        if ((sessionCases.get(sid) ?? 0) >= L.casesPerSession || cases.size >= L.casesTotal) {
          return apiError(res, 429, "DEMO_CAPACITY", "The demonstration has reached its case limit; retry later", { "Retry-After": "60" });
        }
        handedOff = true;
        return proxy(req, res, target, { body: read.body, release, inspect: (status, buf) => {
          if (status !== 201 && status !== 422) return;
          const id = JSON.parse(buf.toString("utf8"))?.caseId;
          if (typeof id === "string" && CASE_RE.test(id)) registerCase(id, sid);
        } });
      }
      handedOff = true;
      return proxy(req, res, target, { body: read.body, release });
    }

    // Progress streams hold a connection open: bounded separately.
    if (caseId && pathname.endsWith("/events")) {
      const slot = streams.take(client);
      if (!slot) return apiError(res, 429, "RATE_LIMITED", "Too many open progress streams", { "Retry-After": "5" });
      handedOff = true;
      return proxy(req, res, target, { stream: true, release: () => { slot(); release(); } });
    }
    handedOff = true;
    return proxy(req, res, target, { release });
  } finally {
    if (!handedOff) release();
  }
}

// ── Static ───────────────────────────────────────────────────────────────────────────────────────────
function serveStatic(req, res, pathname) {
  const mount = MOUNTS.find((m) => pathname.startsWith(m.prefix)) ?? MOUNTS[MOUNTS.length - 1];
  let rel = path.posix.normalize(pathname.slice(mount.prefix.length) || "index.html");
  if (rel.startsWith("..") || rel.startsWith("/")) return send(res, 400, "Bad path");
  if (rel.split("/").some((s) => s.startsWith("."))) return send(res, 404, "Not found");
  if (rel.endsWith("/")) rel += "index.html";
  let data = mount.files.get(rel);
  let isIndex = rel === "index.html";
  if (!data) {
    if (path.posix.extname(rel)) return send(res, 404, "Not found");
    data = mount.files.get("index.html");
    isIndex = true;
  }
  const ext = isIndex ? ".html" : path.posix.extname(rel).toLowerCase();
  const immutable = !isIndex && ext !== ".html" && rel.startsWith("assets/");
  res.writeHead(200, { ...SECURITY, "Content-Type": MIME[ext] ?? "application/octet-stream", "Content-Length": data.length,
    "Cache-Control": immutable ? "public, max-age=31536000, immutable" : "no-store" });
  res.end(req.method === "HEAD" ? undefined : data);
}

// ── Server ───────────────────────────────────────────────────────────────────────────────────────────
const server = http.createServer(async (req, res) => {
  try {
    let url, pathname;
    try {
      if ((req.url ?? "").length > 2048) return send(res, 414, "URI too long");
      url = new URL(req.url ?? "/", "http://gateway.invalid");
      pathname = decodeURIComponent(url.pathname);
    } catch { return send(res, 400, "Bad request"); }
    if (/[\0\\:~]/.test(pathname)) return send(res, 400, "Bad request");

    // Platform health check: answers on any Host, says only whether the backend is fit to serve.
    if (pathname === "/__gateway/health" && (req.method === "GET" || req.method === "HEAD")) {
      const body = await backendHealth();
      let ok = false;
      try { const h = JSON.parse(body.toString("utf8")); ok = h.contractVersion === CONTRACT && h.isolationMode === "ENFORCED" && h.judgeMode === true; } catch { ok = false; }
      return sendJson(res, ok ? 200 : 503, { ok });
    }
    if (!hosts.has(String(req.headers.host ?? "").toLowerCase())) {
      return send(res, 421, "Misdirected request", { "Content-Type": "text/plain; charset=utf-8" });
    }
    const client = clientKey(req);
    const wait = rlAll.hit(client);
    if (wait) return send(res, 429, "Too many requests", { "Content-Type": "text/plain; charset=utf-8", "Retry-After": String(wait) });
    const sid = session(req, res);

    if (pathname === "/__gateway/config.json") return sendJson(res, 200, { image: "verdictkit:render-demo" });
    if (pathname.startsWith("/api/")) return await api(req, res, url, pathname, client, sid);
    if (req.method !== "GET" && req.method !== "HEAD") return send(res, 405, "Method not allowed");
    if (pathname === "/quote" || pathname === "/reel") return send(res, 308, "", { Location: `${pathname}/${url.search}` });
    return serveStatic(req, res, pathname);
  } catch {
    if (!res.headersSent) send(res, 500, "Internal error"); else res.destroy();
  }
});
server.headersTimeout = 15000;
server.requestTimeout = 120000;
server.keepAliveTimeout = 5000;
server.maxHeadersCount = 64;
server.maxRequestsPerSocket = 200;
server.maxConnections = 256;
server.on("clientError", (_e, socket) => { if (socket.writable) socket.end("HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n"); else socket.destroy(); });
server.on("error", (e) => die(`listen failed: ${e.code ?? e.message}`));
server.listen(port, BIND, () => {
  log(`listening on ${BIND}:${port}; backend 127.0.0.1:${apiPort} (loopback); hosts: ${[...hosts].join(", ")}; client address from ${IP_HEADER}`);
});
for (const signal of ["SIGINT", "SIGTERM"]) process.on(signal, () => server.close(() => process.exit(0)));
