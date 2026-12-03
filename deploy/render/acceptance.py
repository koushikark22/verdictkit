"""Deployment and security acceptance checks for the Render demonstration image.

Standard library only. Two explicit modes:

    # Local container (VK_ALLOW_HTTP_ORIGIN=1). Full adversarial suite. Each test session gets its own
    # synthetic CF-Connecting-IP so per-client limits are attributable; only loopback targets are allowed.
    python deploy/render/acceptance.py http://localhost:10000 --mode local --cli .venv\\Scripts\\verdictkit.exe

    # Deployed service over public HTTPS. Sends only headers a real browser sends: never CF-Connecting-IP,
    # X-Forwarded-For or any other forwarding header (Cloudflare refuses those, error 1000). All sessions
    # share your one real address, so requests are paced under the gateway's per-address budgets.
    # Checks whose outcome the upstream ingress decides (Host spoofing, malformed paths, oversized declared
    # Content-Length, TRACE/OPTIONS, rate-limit stress) are reported SKIPPED, never PASS.
    python deploy/render/acceptance.py https://verdictkit-demo.onrender.com --mode public --cli .venv\\Scripts\\verdictkit.exe

--cli PATH runs the certified CLI on a downloaded signed bundle (signature, trust, tamper rejection,
replay); without it those checks are SKIPPED. Output never contains cookies, keys, case or run ids.
Exit status: 0 only if no check FAILED and at least one PASSED; 1 otherwise; 2 for a usage error.
"""
from __future__ import annotations

import argparse
import collections
import http.client
import json
import os
import re
import ssl
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from urllib.parse import urlsplit

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"
RESULTS: list[tuple[str, str]] = []
LAST: dict[str, str] = {"response": ""}

_REDACT = [
    (re.compile(r"case_[0-9a-f]{8,}"), "case_<redacted>"),
    (re.compile(r"run_[0-9a-f]{8,}"), "run_<redacted>"),
    (re.compile(r"vk_demo_sid=[^;\s]*"), "vk_demo_sid=<redacted>"),
    (re.compile(r"[0-9a-f]{48,}"), "<redacted-hex>"),
]


def redact(text: object) -> str:
    s = str(text)
    for pattern, repl in _REDACT:
        s = pattern.sub(repl, s)
    return s[:300]


def check(ok: bool, name: str, detail: str = "") -> bool:
    status = PASS if ok else FAIL
    RESULTS.append((status, name))
    print(f"{status}  {name}")
    if not ok:
        why = detail or LAST["response"]
        if why:
            print(f"      diagnostic: {redact(why)}")
    return bool(ok)


def skip(name: str, reason: str) -> None:
    RESULTS.append((SKIP, name))
    print(f"SKIP  {name}  ({reason})")


class Pacer:
    """Public mode: every session shares one real address, so keep the whole run under its budgets.

    Gateway per-address budgets are 120 API / 60 writes / 12 uploads per minute, and the backend's
    120 requests/min is shared with every other visitor; the run stays well below all of them.
    """

    def __init__(self, enabled: bool, api: int = 90, writes: int = 40, uploads: int = 8):
        self.enabled = enabled
        self.budgets = {"api": api, "writes": writes, "uploads": uploads}
        self.seen = {k: collections.deque() for k in self.budgets}

    def wait(self, kinds: list[str]) -> None:
        if not self.enabled:
            return
        for kind in kinds:
            q, limit = self.seen[kind], self.budgets[kind]
            while q and time.monotonic() - q[0] >= 60:
                q.popleft()
            if len(q) >= limit:
                pause = 60.5 - (time.monotonic() - q[0])
                print(f"      pacing: {kind} budget for the shared address reached, waiting {pause:.0f} s")
                time.sleep(max(0.0, pause))
                while q and time.monotonic() - q[0] >= 60:
                    q.popleft()
        for kind in kinds:
            self.seen[kind].append(time.monotonic())


class Client:
    """One browser-like session with its own cookie jar.

    Local mode also gives each session its own synthetic CF-Connecting-IP (the local gateway trusts it,
    which makes per-client limits attributable). Public mode sends no forwarding header of any kind.
    """

    def __init__(self, base: str, mode: str, pacer: Pacer, host_header: str | None = None):
        u = urlsplit(base)
        self.scheme, self.host, self.port = u.scheme, u.hostname, u.port or (443 if u.scheme == "https" else 80)
        self.host_header = u.netloc if host_header is None else host_header
        self.origin = f"{u.scheme}://{u.netloc}"
        self.mode, self.pacer = mode, pacer
        self.cookie: str | None = None
        self.ip = f"198.51.100.{uuid.uuid4().int % 250 + 1}" if mode == "local" else None
        self.timeout = 60 if mode == "local" else 120

    @staticmethod
    def _kinds(method: str, path: str) -> list[str]:
        if not path.startswith("/api/") or path in ("/api/v1/health", "/api/v1/claim-types"):
            return []
        kinds = ["api"]
        if method in ("POST", "PATCH"):
            kinds.append("writes")
            if path.startswith(("/api/v1/replays", "/api/v1/demo/verify")):
                kinds.append("uploads")
        return kinds

    def _once(self, method: str, path: str, body: bytes | None, h: dict):
        conn_cls = http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(self.host, self.port, timeout=self.timeout)
        try:
            conn.request(method, path, body=body, headers=h)
            r = conn.getresponse()
            data = r.read()
            return r.status, dict((k.lower(), v) for k, v in r.getheaders()), data
        finally:
            conn.close()

    def req(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None,
            browser: bool = True, cookie: bool = True):
        h = {"Host": self.host_header, "Accept": "application/json"}
        if self.ip:
            h["CF-Connecting-IP"] = self.ip
        if browser:
            h["Sec-Fetch-Site"] = "same-origin"
            if method in ("POST", "PATCH"):
                h["Origin"] = self.origin
        if cookie and self.cookie:
            h["Cookie"] = self.cookie
        h.update(headers or {})
        safe_path = redact(path)
        st, rh, data = 0, {}, b""
        for attempt in (1, 2):
            self.pacer.wait(self._kinds(method, path))
            try:
                st, rh, data = self._once(method, path, body, h)
            except (OSError, http.client.HTTPException, ssl.SSLError) as e:
                LAST["response"] = f"{method} {safe_path}: network error {type(e).__name__}: {e}"
                print(f"      network: {redact(LAST['response'])}")
                return 0, {}, b""
            sc = rh.get("set-cookie")
            if sc and sc.startswith("vk_demo_sid=") and cookie:
                self.cookie = sc.split(";", 1)[0]
            source = "gateway/backend"
            low = data[:4096].lower()
            if st >= 400 and b"contractversion" not in low and (b"cloudflare" in low or b"error code:" in low):
                source = "upstream ingress (Cloudflare/Render), not the application"
            LAST["response"] = f"{method} {safe_path} -> HTTP {st} from {source}"
            retry_after = rh.get("retry-after", "")
            if self.mode == "public" and st == 429 and attempt == 1 and retry_after.isdigit() and int(retry_after) <= 60:
                print(f"      shared budget: HTTP 429 on {safe_path}, retrying once after {retry_after} s")
                time.sleep(int(retry_after) + 1)
                continue
            break
        return st, rh, data

    def json(self, method: str, path: str, payload=None, **kw):
        body = None if payload is None else json.dumps(payload).encode()
        hdr = {"Content-Type": "application/json", **kw.pop("headers", {})}
        st, h, data = self.req(method, path, body, hdr, **kw)
        try:
            return st, h, json.loads(data or b"null")
        except ValueError:
            return st, h, None


def dig(obj, *keys):
    for k in keys:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(k)
    return obj


def lease_intake(ex: dict) -> dict:
    f = ex["form"]
    return {"claimType": "quote.lease.v1", "dataMode": "LIVE_EVIDENCE", "form": {
        "params": {"adjusted_cap_cost": f["adjusted_cap_cost"], "residual_value": f["residual_value"],
                   "money_factor": f["money_factor"], "tax_rate_pct": f["tax_rate_pct"],
                   "term_months": int(f["term_months"]), "rounding_convention": f["rounding_convention"]},
        "outcomes": ex["stated"], "assumptions": {}}}


def run_case(c: Client, intake: dict) -> tuple[str | None, dict | None, bytes | None]:
    st, _, created = c.json("POST", "/api/v1/cases", intake)
    cid = dig(created, "caseId")
    if st != 201 or not isinstance(cid, str):
        print(f"      create -> HTTP {st}, error {redact(dig(created, 'error', 'code'))}")
        return None, None, None
    c.json("POST", f"/api/v1/cases/{cid}/freeze")
    c.json("POST", f"/api/v1/cases/{cid}/evidence")
    st, _, run = c.json("POST", f"/api/v1/cases/{cid}/runs")
    if st != 202 or not isinstance(run, dict):
        print(f"      run -> HTTP {st}")
        return cid, None, None
    if run.get("state") != "COMPLETED":
        c.req("GET", f"/api/v1/cases/{cid}/runs/{run.get('runId')}/events", headers={"Accept": "text/event-stream"})
    _, _, outcome = c.json("GET", f"/api/v1/cases/{cid}/outcome")
    st, _, bundle = c.req("GET", f"/api/v1/cases/{cid}/bundle", headers={"Accept": "application/zip"})
    ok = st == 200 and bundle[:2] == b"PK"
    return cid, (outcome if isinstance(outcome, dict) else None), (bundle if ok else None)


RATE_CHECKS = ["rate probe finished inside one 60 s window (otherwise the result is inconclusive)",
               "rate probe saw only 404 (counted) and 429 (limited)",
               "no more than {limit} requests passed the per-client limit",
               "at least {extra} requests over the limit were refused with 429",
               "every 429 carries Retry-After (1-60 s)"]


def rate_probe(base: str, pacer: Pacer, limit: int, extra: int = 20, workers: int = 4) -> None:
    """Local only. Send limit+extra API requests from one synthetic client inside one 60 s window.

    The target is an unknown case id: the gateway counts it against the per-client API limit and answers
    404 itself, so the probe never reaches the backend and never spends its shared request budget.
    """
    import threading

    c = Client(base, "local", pacer)
    conn_cls = http.client.HTTPSConnection if c.scheme == "https" else http.client.HTTPConnection
    path = "/api/v1/cases/case_" + "0" * 32
    headers = {"Host": c.host_header, "Accept": "application/json", "CF-Connecting-IP": c.ip,
               "Sec-Fetch-Site": "same-origin", "Connection": "keep-alive"}
    total = limit + extra
    lock = threading.Lock()
    todo = list(range(total))
    seen: list[tuple[int, str | None]] = []

    def worker() -> None:
        conn = conn_cls(c.host, c.port, timeout=30)
        while True:
            with lock:
                if not todo:
                    break
                todo.pop()
            try:
                conn.request("GET", path, headers=headers)
                r = conn.getresponse()
                r.read()
                item = (r.status, r.getheader("Retry-After"))
            except (OSError, http.client.HTTPException):
                conn.close()
                conn = conn_cls(c.host, c.port, timeout=30)
                item = (0, None)
            with lock:
                seen.append(item)
        conn.close()

    start = time.monotonic()
    threads = [threading.Thread(target=worker) for _ in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.monotonic() - start
    passed = sum(1 for s, _ in seen if s == 404)
    limited = [ra for s, ra in seen if s == 429]
    other = sorted({s for s, _ in seen if s not in (404, 429)})
    names = [n.format(limit=limit, extra=extra) for n in RATE_CHECKS]
    print(f"      {total} requests in {elapsed:.1f} s: {passed} x 404 (counted, not limited), {len(limited)} x 429, other {other or 'none'}")
    errors = sum(1 for s, _ in seen if s == 0)
    if not check(elapsed < 50 and errors == 0, names[0], f"took {elapsed:.1f} s; {errors} network errors"):
        for n in names[1:]:
            skip(n, "inconclusive window")
        return
    check(not other, names[1], f"other statuses {other}")
    check(passed <= limit, names[2], f"{passed} passed")
    check(len(limited) >= extra, names[3], f"{len(limited)} refused")
    check(bool(limited) and all(ra and ra.isdigit() and 1 <= int(ra) <= 60 for ra in limited), names[4],
          "Retry-After missing or out of range")


def run_cli(cli: str, argv: list[str]):
    try:
        return subprocess.run([cli, *argv], capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as e:
        LAST["response"] = f"CLI {argv[0]}: {type(e).__name__}: {e}"
        return None


def report() -> int:
    passed = sum(1 for s, _ in RESULTS if s == PASS)
    failed = [n for s, n in RESULTS if s == FAIL]
    skipped = sum(1 for s, _ in RESULTS if s == SKIP)
    print(f"\nPASS {passed}   FAIL {len(failed)}   SKIPPED {skipped}   (total {len(RESULTS)}; skipped checks are not passes)")
    for n in failed:
        print(f"  failed: {n}")
    return 0 if not failed and passed > 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--mode", choices=["local", "public"], default="local",
                    help="local: loopback container, full adversarial suite (default). public: deployed HTTPS service.")
    ap.add_argument("--cli", help="path to the verdictkit CLI for offline verification")
    ap.add_argument("--no-rate", action="store_true", help="skip the local rate-limit probe")
    ap.add_argument("--rate-limit", type=int, default=120, help="the gateway's VK_LIMIT_API_PER_MIN (default 120)")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    u = urlsplit(base)
    loopback = u.hostname in ("localhost", "127.0.0.1", "::1")
    if args.mode == "local" and not loopback:
        print("usage: --mode local targets only a loopback container; use --mode public for a deployed service", file=sys.stderr)
        return 2
    if args.mode == "public" and u.scheme != "https":
        print("usage: --mode public requires an https:// URL", file=sys.stderr)
        return 2
    public = args.mode == "public"
    local_only = "local-only: upstream ingress decides this outcome over public HTTPS"
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "..", "..", "apps", "quote-autopsy", "web", "src", "examples.json")) as f:
        examples = json.load(f)
    pacer = Pacer(enabled=public)

    def client(host_header: str | None = None) -> Client:
        return Client(base, args.mode, pacer, host_header)

    print(f"mode: {args.mode}" + ("  (no forwarding headers; sessions share one real address; requests paced)" if public else ""))
    a, b = client(), client()

    if public:
        print("== Wake-up (Render Free may be cold)")
        deadline = time.monotonic() + 240
        st = 0
        while time.monotonic() < deadline:
            st, _, _ = a.req("GET", "/__gateway/health")
            if st == 200:
                break
            time.sleep(10)
        if not check(st == 200, "service reachable over public HTTPS"):
            print("\nstopping: the service is not reachable")
            return report()

    print("== Product surfaces")
    for p in ("/", "/verify", "/quote/", "/reel/"):
        st, h, data = a.req("GET", p, headers={"Accept": "text/html"})
        check(st == 200 and b"<html" in data.lower() and "text/html" in h.get("content-type", ""), f"GET {p} serves the UI")
    st, h, data = a.req("GET", "/__gateway/health")
    try:
        green = st == 200 and json.loads(data) == {"ok": True}
    except ValueError:
        green = False
    check(green, "platform health check is green")
    st, h, health = a.json("GET", "/api/v1/health")
    check(st == 200 and dig(health, "contractVersion") == "1.2.0" and dig(health, "isolationMode") == "ENFORCED"
          and dig(health, "judgeMode") is True, "API health: contract 1.2.0, isolation ENFORCED, judge mode on")
    st, _, status = a.json("GET", "/api/v1/demo/status")
    check(st == 200 and dig(status, "signer", "disposable") is True, "Verify Lab: disposable demonstration signer active")

    print("== Engine flows through the gateway")
    reel = {"claimType": "reel.mechanical.v1", "dataMode": "SYNTHETIC_DEMO", "fixtureId": "fx_reel_impossible_sma", "pastedText": None}
    _, rout, _ = run_case(a, reel)
    check(dig(rout, "headline", "status") == "IMPOSSIBLE" and dig(rout, "isolationMode") == "ENFORCED",
          "Reel synthetic demo -> IMPOSSIBLE under ENFORCED isolation")
    lease = {e["id"]: e for e in examples["leaseExamples"]}
    qid, qout, qbundle = run_case(a, lease_intake(lease["lease-padded"]))
    check(dig(qout, "headline", "status") == "CONTRADICTED", "Quote lease-padded sample -> CONTRADICTED")
    _, cout, _ = run_case(a, lease_intake(lease["lease-consistent"]))
    check(dig(cout, "headline", "status") not in (None, "CONTRADICTED"), "Quote lease-consistent sample -> not contradicted")
    if qid:
        st, _, meta = a.json("GET", f"/api/v1/cases/{qid}/bundle/metadata")
        check(st == 200 and dig(meta, "integrity", "status") == "VERIFIED", "bundle metadata: integrity VERIFIED")
    else:
        check(False, "bundle metadata: integrity VERIFIED", "no Quote case was created")
    check(qbundle is not None, "signed bundle downloads as a zip")
    verify_expect = {"trusted-signer": "ESTABLISHED", "unknown-signer": "UNTRUSTED_SIGNER", "revoked-signer": "KEY_REVOKED",
                     "unsigned-historical": "UNSIGNED", "tampered-bundle": "FAILED"}
    if qbundle:
        st, _, raw = a.req("POST", "/api/v1/replays", qbundle, {"Content-Type": "application/zip"})
        try:
            rep = json.loads(raw)
        except ValueError:
            rep = None
        check(st == 200 and dig(rep, "reproducibility", "status") == "REPRODUCED", "server replay -> REPRODUCED")
        for scen, needle in verify_expect.items():
            st, _, raw = a.req("POST", f"/api/v1/demo/verify?scenario={scen}", qbundle, {"Content-Type": "application/zip"})
            check(st == 200 and needle in raw.decode("utf-8", "replace"), f"Verify Lab {scen}: reports {needle}")
    else:
        check(False, "server replay -> REPRODUCED", "no signed bundle was downloaded")
        for scen, needle in verify_expect.items():
            check(False, f"Verify Lab {scen}: reports {needle}", "no signed bundle was downloaded")

    offline = ["offline verify: signature VALID, authenticity ESTABLISHED", "offline replay: REPRODUCED",
               "offline verify without a trust store: signer NOT_EVALUATED (exit 1)", "offline verify rejects a tampered verdict"]
    print("== Offline verification with the certified CLI")
    if not args.cli:
        for n in offline:
            skip(n, "no --cli given")
    elif not qbundle:
        for n in offline:
            check(False, n, "no signed bundle was downloaded")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            bpath, tpath, bad = (os.path.join(tmp, n) for n in ("signed.vkb", "trust.json", "tampered.vkb"))
            with open(bpath, "wb") as f:
                f.write(qbundle)
            st, _, ts = a.req("GET", "/api/v1/demo/trust-store")
            with open(tpath, "wb") as f:
                f.write(ts)
            out = run_cli(args.cli, ["verify", bpath, "--trust-store", tpath])
            check(out is not None and out.returncode == 0 and "VALID" in out.stdout and "ESTABLISHED" in out.stdout, offline[0])
            out = run_cli(args.cli, ["replay", bpath, "--trust-store", tpath])
            check(out is not None and out.returncode == 0 and "REPRODUCED" in out.stdout, offline[1])
            out = run_cli(args.cli, ["verify", bpath])
            check(out is not None and out.returncode == 1 and "NOT_EVALUATED" in out.stdout, offline[2])
            with zipfile.ZipFile(bpath) as zin, zipfile.ZipFile(bad, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info)
                    if info.filename.endswith("verdict.json"):
                        data = data.replace(b"CONTRADICTED", b"CONSISTENTXX", 1)
                    zout.writestr(info, data)
            out = run_cli(args.cli, ["verify", bad, "--trust-store", tpath])
            check(out is not None and out.returncode != 0 and "FAILED" in out.stdout, offline[3])

    print("== Cross-user isolation (case ownership)")
    b.req("GET", "/")   # session B obtains its own cookie before probing session A's case
    check(bool(a.cookie) and bool(b.cookie) and a.cookie != b.cookie, "test sessions hold independent session cookies",
          "a session cookie was not issued")
    iso = ["", "/outcome", "/bundle", "/bundle/metadata", "/evidence"]
    if qid:
        for suffix in iso:
            st, _, _ = b.req("GET", f"/api/v1/cases/{qid}{suffix}")
            check(st == 404, f"another session cannot read /api/v1/cases/<case>{suffix}")
        st, _, _ = b.json("PATCH", f"/api/v1/cases/{qid}", {"confirmed": []})
        check(st == 404, "another session cannot modify the case")
        st, _, _ = b.json("POST", f"/api/v1/cases/{qid}/runs")
        check(st == 404, "another session cannot start a run on the case")
        st, _, _ = a.req("GET", f"/api/v1/cases/{qid}", cookie=False)
        check(st == 404, "a request without the session cookie cannot read the case")
        st, _, _ = a.req("GET", f"/api/v1/cases/{qid}")
        check(st == 200, "the creating session can still read its case")
    else:
        for name in [f"another session cannot read /api/v1/cases/<case>{s}" for s in iso] + [
                "another session cannot modify the case", "another session cannot start a run on the case",
                "a request without the session cookie cannot read the case", "the creating session can still read its case"]:
            check(False, name, "no Quote case was created")
    st, h, _ = client().req("GET", "/")
    sc = h.get("set-cookie", "")
    check("HttpOnly" in sc and "SameSite=Strict" in sc, "session cookie is HttpOnly and SameSite=Strict")
    if base.startswith("https"):
        check("Secure" in sc, "session cookie is Secure")
        check("strict-transport-security" in h, "HSTS is sent")

    print("== Cross-site writes (NB-1)")
    st, _, _ = b.json("POST", "/api/v1/cases", reel, headers={"Origin": "https://evil.example"})
    check(st == 403, "foreign Origin is refused")
    st, _, _ = b.json("POST", "/api/v1/cases", reel, headers={"Sec-Fetch-Site": "cross-site"})
    check(st == 403, "Sec-Fetch-Site: cross-site is refused")
    st, _, _ = b.req("POST", "/api/v1/cases", json.dumps(reel).encode(), {"Content-Type": "text/plain"})
    check(st == 415, "text/plain write (a CORS-simple request) is refused")
    st, _, _ = b.req("POST", "/api/v1/cases", json.dumps(reel).encode(), {})
    check(st == 415, "write without Content-Type is refused")
    st, _, _ = b.req("GET", "/api/v1/demo/status", headers={"Sec-Fetch-Site": "cross-site"})
    check(st == 403, "cross-site API read is refused")

    print("== Host validation (NB-2)")
    for host in ("evil.example", "evil.example:10000", f"{a.host_header}.", "127.0.0.1:8000", ""):
        name = f"foreign Host {host!r} is refused"
        if public:
            skip(name, local_only)
            continue
        st, _, _ = client(host_header=host).req("GET", "/api/v1/health")
        check(st in (400, 421), name)

    print("== Sample-data policy")
    st, _, body = b.json("POST", "/api/v1/cases", {"claimType": "reel.mechanical.v1", "dataMode": "LIVE_EVIDENCE",
                                                   "pastedText": "My name is Jane Doe, account 12345"})
    check(st == 422 and dig(body, "error", "code") == "DEMO_POLICY", "pasted free text is refused")
    bad = lease_intake(lease["lease-consistent"])
    bad["form"]["params"]["residual_value"] = "jane.doe@example.com"
    st, _, body = b.json("POST", "/api/v1/cases", bad)
    check(st == 422 and dig(body, "error", "code") == "DEMO_POLICY", "free text inside a form value is refused")
    bad["form"]["params"]["residual_value"] = "Jane Doe"
    st, _, body = b.json("POST", "/api/v1/cases", bad)
    check(st == 422 and dig(body, "error", "code") == "DEMO_POLICY", "a name with a space inside a form value is refused")

    print("== Resource limits")
    st, _, _ = b.json("POST", "/api/v1/cases", {"claimType": "x", "pad": "0" * 70000})
    check(st == 413, "JSON body over 64 KiB is refused")
    if public:
        skip("declared upload over 8 MiB is refused", local_only)
        skip("streamed upload over 8 MiB is refused", local_only + "; a mid-stream refusal can surface as a reset")
    else:
        st, _, _ = b.req("POST", "/api/v1/replays", b"x", {"Content-Type": "application/zip", "Content-Length": "9999999"})
        check(st == 413, "declared upload over 8 MiB is refused")
        st, _, _ = b.req("POST", "/api/v1/replays", b"PK" + b"\0" * (8 * 1024 * 1024 + 10), {"Content-Type": "application/zip"})
        check(st == 413, "streamed upload over 8 MiB is refused")
    st, _, _ = b.req("POST", "/api/v1/replays", b"PK", {"Content-Type": "text/plain"})
    check(st == 415, "upload with a non-zip media type is refused")
    for m in ("DELETE", "PUT", "OPTIONS", "TRACE"):
        name = f"{m} on the API is refused"
        if public and m in ("OPTIONS", "TRACE"):
            skip(name, local_only)
            continue
        st, _, _ = b.req(m, "/api/v1/cases")
        check(st == 405, name)

    print("== Paths (NB-5 and traversal)")
    for p in ("/index.html::$DATA", "/INDEX~1.HTM", "/assets/..%2f..%2fpackage.json", "/%2e%2e/%2e%2e/etc/passwd",
              "/.git/config", "/.env", "/quote/..%5c..%5cpackage.json", "/__gateway/../api/v1/health%00"):
        name = f"path {p!r} exposes nothing"
        if public and p not in ("/.git/config", "/.env"):
            skip(name, local_only)
            continue
        st, h, data = b.req("GET", p)
        check(st in (400, 404) or (st == 200 and b"<html" in data.lower() and b"root:" not in data), name)

    print("== Rate limiting")
    if public:
        for n in RATE_CHECKS:
            skip(n.format(limit=args.rate_limit, extra=20), "local-only: sessions share one real address and other visitors' traffic")
    elif args.no_rate:
        for n in RATE_CHECKS:
            skip(n.format(limit=args.rate_limit, extra=20), "--no-rate")
    else:
        rate_probe(base, pacer, args.rate_limit)

    return report()


if __name__ == "__main__":
    sys.exit(main())
