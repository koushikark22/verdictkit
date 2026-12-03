"""Deployment and security acceptance checks for the Render demonstration image.

Standard library only. Runs against any instance of the Render image:

    python deploy/render/acceptance.py http://localhost:10000          # local container (VK_ALLOW_HTTP_ORIGIN=1)
    python deploy/render/acceptance.py https://<service>.onrender.com  # after deployment (read-mostly; see --no-rate)

Optional: --cli PATH_TO_VERDICTKIT verifies a downloaded signed bundle offline (signature, trust,
tamper rejection, replay) with the certified CLI. --no-rate skips the rate-limit probe.
Exit status 0 only if every check passes. Prints no case ids, keys or bundle contents.
"""
from __future__ import annotations

import argparse
import http.client
import json
import os
import subprocess
import sys
import tempfile
import uuid
import zipfile
from urllib.parse import urlsplit

RESULTS: list[tuple[bool, str]] = []


def check(ok: bool, name: str) -> bool:
    RESULTS.append((bool(ok), name))
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    return bool(ok)


class Client:
    """One browser-like session: its own cookie jar and its own client address bucket."""

    def __init__(self, base: str, host_header: str | None = None):
        u = urlsplit(base)
        self.scheme, self.host, self.port = u.scheme, u.hostname, u.port or (443 if u.scheme == "https" else 80)
        self.host_header = u.netloc if host_header is None else host_header
        self.origin = f"{u.scheme}://{u.netloc}"
        self.cookie: str | None = None
        self.ip = f"198.51.100.{uuid.uuid4().int % 250 + 1}"

    def req(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None,
            browser: bool = True, cookie: bool = True):
        conn_cls = http.client.HTTPSConnection if self.scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(self.host, self.port, timeout=60)
        h = {"Host": self.host_header, "Accept": "application/json", "CF-Connecting-IP": self.ip}
        if browser:
            h["Sec-Fetch-Site"] = "same-origin"
            if method in ("POST", "PATCH"):
                h["Origin"] = self.origin
        if cookie and self.cookie:
            h["Cookie"] = self.cookie
        h.update(headers or {})
        conn.request(method, path, body=body, headers=h)
        r = conn.getresponse()
        data = r.read()
        sc = r.getheader("Set-Cookie")
        if sc and sc.startswith("vk_demo_sid=") and cookie:
            self.cookie = sc.split(";", 1)[0]
        conn.close()
        return r.status, dict((k.lower(), v) for k, v in r.getheaders()), data

    def json(self, method: str, path: str, payload=None, **kw):
        body = None if payload is None else json.dumps(payload).encode()
        hdr = {"Content-Type": "application/json", **kw.pop("headers", {})}
        st, h, data = self.req(method, path, body, hdr, **kw)
        try:
            return st, h, json.loads(data or b"null")
        except ValueError:
            return st, h, None


def lease_intake(ex: dict) -> dict:
    f = ex["form"]
    return {"claimType": "quote.lease.v1", "dataMode": "LIVE_EVIDENCE", "form": {
        "params": {"adjusted_cap_cost": f["adjusted_cap_cost"], "residual_value": f["residual_value"],
                   "money_factor": f["money_factor"], "tax_rate_pct": f["tax_rate_pct"],
                   "term_months": int(f["term_months"]), "rounding_convention": f["rounding_convention"]},
        "outcomes": ex["stated"], "assumptions": {}}}


def run_case(c: Client, intake: dict) -> tuple[str | None, dict | None, bytes | None]:
    st, _, created = c.json("POST", "/api/v1/cases", intake)
    if st != 201:
        print(f"      create -> {st} {created}")
        return None, None, None
    cid = created["caseId"]
    c.json("POST", f"/api/v1/cases/{cid}/freeze")
    c.json("POST", f"/api/v1/cases/{cid}/evidence")
    st, _, run = c.json("POST", f"/api/v1/cases/{cid}/runs")
    if st != 202:
        return cid, None, None
    if run.get("state") != "COMPLETED":
        c.req("GET", f"/api/v1/cases/{cid}/runs/{run['runId']}/events", headers={"Accept": "text/event-stream"})
    _, _, outcome = c.json("GET", f"/api/v1/cases/{cid}/outcome")
    st, _, bundle = c.req("GET", f"/api/v1/cases/{cid}/bundle", headers={"Accept": "application/zip"})
    return cid, outcome, (bundle if st == 200 else None)


def rate_probe(base: str, limit: int, extra: int = 20, workers: int = 4) -> None:
    """Send limit+extra API requests from one client inside one 60 s window, over keep-alive connections.

    The target is an unknown case id: the gateway counts it against the per-client API limit and answers
    404 itself, so the probe never reaches the backend and never spends its shared request budget.
    Earlier requests from the same address in the same minute also count, so at most `limit` may pass.
    """
    import threading
    import time

    c = Client(base)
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
    print(f"      {total} requests in {elapsed:.1f} s: {passed} x 404 (counted, not limited), {len(limited)} x 429, other {other or 'none'}")
    if not check(elapsed < 50, "rate probe finished inside one 60 s window (otherwise the result is inconclusive)"):
        return
    check(not other, "rate probe saw only 404 (counted) and 429 (limited)")
    check(passed <= limit, f"no more than {limit} requests passed the per-client limit")
    check(len(limited) >= extra, f"at least {extra} requests over the limit were refused with 429")
    check(bool(limited) and all(ra and ra.isdigit() and 1 <= int(ra) <= 60 for ra in limited), "every 429 carries Retry-After (1-60 s)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("base")
    ap.add_argument("--cli", help="path to the verdictkit CLI for offline verification")
    ap.add_argument("--no-rate", action="store_true")
    ap.add_argument("--rate-limit", type=int, default=120, help="the gateway's VK_LIMIT_API_PER_MIN (default 120)")
    args = ap.parse_args()
    base = args.base.rstrip("/")
    here = os.path.dirname(os.path.abspath(__file__))
    examples = json.load(open(os.path.join(here, "..", "..", "apps", "quote-autopsy", "web", "src", "examples.json")))

    a, b = Client(base), Client(base)

    print("== Product surfaces")
    for p in ("/", "/verify", "/quote/", "/reel/"):
        st, h, data = a.req("GET", p, headers={"Accept": "text/html"})
        check(st == 200 and b"<html" in data.lower() and "text/html" in h.get("content-type", ""), f"GET {p} serves the UI")
    st, h, data = a.req("GET", "/__gateway/health")
    check(st == 200 and json.loads(data) == {"ok": True}, "platform health check is green")
    st, h, health = a.json("GET", "/api/v1/health")
    check(st == 200 and health.get("contractVersion") == "1.2.0" and health.get("isolationMode") == "ENFORCED"
          and health.get("judgeMode") is True, "API health: contract 1.2.0, isolation ENFORCED, judge mode on")
    st, _, status = a.json("GET", "/api/v1/demo/status")
    check(st == 200 and (status.get("signer") or {}).get("disposable") is True, "Verify Lab: disposable demonstration signer active")

    print("== Engine flows through the gateway")
    reel = {"claimType": "reel.mechanical.v1", "dataMode": "SYNTHETIC_DEMO", "fixtureId": "fx_reel_impossible_sma", "pastedText": None}
    rid, rout, rbundle = run_case(a, reel)
    check(rout is not None and rout.get("headline", {}).get("status") == "IMPOSSIBLE" and rout.get("isolationMode") == "ENFORCED",
          "Reel synthetic demo -> IMPOSSIBLE under ENFORCED isolation")
    lease = {e["id"]: e for e in examples["leaseExamples"]}
    qid, qout, qbundle = run_case(a, lease_intake(lease["lease-padded"]))
    check(qout is not None and qout.get("headline", {}).get("status") == "CONTRADICTED", "Quote lease-padded sample -> CONTRADICTED")
    cid, cout, cbundle = run_case(a, lease_intake(lease["lease-consistent"]))
    check(cout is not None and cout.get("headline", {}).get("status") not in (None, "CONTRADICTED"), "Quote lease-consistent sample -> not contradicted")
    if qid:
        st, _, meta = a.json("GET", f"/api/v1/cases/{qid}/bundle/metadata")
        check(st == 200 and meta.get("integrity", {}).get("status") == "VERIFIED", "bundle metadata: integrity VERIFIED")
    if qbundle:
        st, _, rep = a.req("POST", "/api/v1/replays", qbundle, {"Content-Type": "application/zip"})
        rep = json.loads(rep)
        check(st == 200 and rep["reproducibility"]["status"] == "REPRODUCED", "server replay -> REPRODUCED")
        expect = {"trusted-signer": "ESTABLISHED", "unknown-signer": "UNTRUSTED_SIGNER", "revoked-signer": "KEY_REVOKED",
                  "unsigned-historical": "UNSIGNED", "tampered-bundle": "FAILED"}
        for scen, needle in expect.items():
            st, _, rep = a.req("POST", f"/api/v1/demo/verify?scenario={scen}", qbundle, {"Content-Type": "application/zip"})
            check(st == 200 and needle in rep.decode(), f"Verify Lab {scen}: reports {needle}" + ("" if st == 200 else f" (HTTP {st})"))

    if args.cli and qbundle:
        print("== Offline verification with the certified CLI")
        with tempfile.TemporaryDirectory() as tmp:
            bpath, tpath, bad = (os.path.join(tmp, n) for n in ("signed.vkb", "trust.json", "tampered.vkb"))
            open(bpath, "wb").write(qbundle)
            st, _, ts = a.req("GET", "/api/v1/demo/trust-store")
            open(tpath, "wb").write(ts)
            out = subprocess.run([args.cli, "verify", bpath, "--trust-store", tpath], capture_output=True, text=True)
            check(out.returncode == 0 and "VALID" in out.stdout and "ESTABLISHED" in out.stdout, "offline verify: signature VALID, authenticity ESTABLISHED")
            out = subprocess.run([args.cli, "replay", bpath, "--trust-store", tpath], capture_output=True, text=True)
            check(out.returncode == 0 and "REPRODUCED" in out.stdout, "offline replay: REPRODUCED")
            out = subprocess.run([args.cli, "verify", bpath], capture_output=True, text=True)
            check(out.returncode == 1 and "NOT_EVALUATED" in out.stdout, "offline verify without a trust store: signer NOT_EVALUATED (exit 1)")
            with zipfile.ZipFile(bpath) as zin, zipfile.ZipFile(bad, "w") as zout:
                for info in zin.infolist():
                    data = zin.read(info)
                    if info.filename.endswith("verdict.json"):
                        data = data.replace(b"CONTRADICTED", b"CONSISTENTXX", 1)
                    zout.writestr(info, data)
            out = subprocess.run([args.cli, "verify", bad, "--trust-store", tpath], capture_output=True, text=True)
            check(out.returncode != 0 and "FAILED" in out.stdout, "offline verify rejects a tampered verdict")

    print("== Cross-user isolation (case ownership)")
    if qid:
        for path in (f"/api/v1/cases/{qid}", f"/api/v1/cases/{qid}/outcome", f"/api/v1/cases/{qid}/bundle",
                     f"/api/v1/cases/{qid}/bundle/metadata", f"/api/v1/cases/{qid}/evidence"):
            st, _, _ = b.req("GET", path)
            check(st == 404, f"another session cannot read {path.replace(qid, '<case>')}")
        st, _, _ = b.json("PATCH", f"/api/v1/cases/{qid}", {"confirmed": []})
        check(st == 404, "another session cannot modify the case")
        st, _, _ = b.json("POST", f"/api/v1/cases/{qid}/runs")
        check(st == 404, "another session cannot start a run on the case")
        st, _, _ = a.req("GET", f"/api/v1/cases/{qid}", cookie=False)
        check(st == 404, "a request without the session cookie cannot read the case")
        st, _, _ = a.req("GET", f"/api/v1/cases/{qid}")
        check(st == 200, "the creating session can still read its case")
    st, h, _ = Client(base).req("GET", "/")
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
        st, _, _ = Client(base, host_header=host).req("GET", "/api/v1/health")
        check(st in (400, 421), f"foreign Host {host!r} is refused")

    print("== Sample-data policy")
    st, _, body = b.json("POST", "/api/v1/cases", {"claimType": "reel.mechanical.v1", "dataMode": "LIVE_EVIDENCE",
                                                   "pastedText": "My name is Jane Doe, account 12345"})
    check(st == 422 and body["error"]["code"] == "DEMO_POLICY", "pasted free text is refused")
    bad = lease_intake(lease["lease-consistent"])
    bad["form"]["params"]["residual_value"] = "jane.doe@example.com"
    st, _, body = b.json("POST", "/api/v1/cases", bad)
    check(st == 422 and body["error"]["code"] == "DEMO_POLICY", "free text inside a form value is refused")
    bad["form"]["params"]["residual_value"] = "Jane Doe"
    st, _, body = b.json("POST", "/api/v1/cases", bad)
    check(st == 422 and body["error"]["code"] == "DEMO_POLICY", "a name with a space inside a form value is refused")

    print("== Resource limits")
    big = {"claimType": "x", "pad": "0" * 70000}
    st, _, _ = b.json("POST", "/api/v1/cases", big)
    check(st == 413, "JSON body over 64 KiB is refused")
    st, _, _ = b.req("POST", "/api/v1/replays", b"x", {"Content-Type": "application/zip", "Content-Length": "9999999"})
    check(st == 413, "declared upload over 8 MiB is refused")
    st, _, _ = b.req("POST", "/api/v1/replays", b"PK" + b"\0" * (8 * 1024 * 1024 + 10), {"Content-Type": "application/zip"})
    check(st == 413, "streamed upload over 8 MiB is refused")
    st, _, _ = b.req("POST", "/api/v1/replays", b"PK", {"Content-Type": "text/plain"})
    check(st == 415, "upload with a non-zip media type is refused")
    for m in ("DELETE", "PUT", "OPTIONS", "TRACE"):
        st, _, _ = b.req(m, "/api/v1/cases")
        check(st == 405, f"{m} on the API is refused")

    print("== Paths (NB-5 and traversal)")
    for p in ("/index.html::$DATA", "/INDEX~1.HTM", "/assets/..%2f..%2fpackage.json", "/%2e%2e/%2e%2e/etc/passwd",
              "/.git/config", "/.env", "/quote/..%5c..%5cpackage.json", "/__gateway/../api/v1/health%00"):
        st, h, data = b.req("GET", p)
        check(st in (400, 404) or (st == 200 and b"<html" in data.lower() and b"root:" not in data), f"path {p!r} exposes nothing")

    if not args.no_rate:
        print("== Rate limiting")
        rate_probe(base, args.rate_limit)

    failed = [n for ok, n in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
