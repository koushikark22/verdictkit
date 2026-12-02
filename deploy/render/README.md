# VerdictKit on Render — public competition demonstration

Branch `deployment/render-demo` only. The certified default branch (`feature/kiro-next-phase` at
`4dcd90f`), the tags `v1.0.0-submission` and `verified-quote-e2e-20261118`, and every `evidence/*` and
`backup/*` branch are untouched. Nothing in `core/`, `apps/`, `api/`, `ui/`, `ui-kit/`, `scripts/` or
`deploy/entrypoint.sh` is modified; this directory and `render.yaml` are the whole change.

## What runs

One container, three OS users, one external listener.

| Process | OS user | Listens on | Can read |
|---|---|---|---|
| Gateway (`gateway-render.mjs`, Node) | `vk-gateway` (903, no groups, no capabilities, no-new-privs) | `0.0.0.0:$PORT` | the built UIs only |
| API (`api_launcher.py` → certified `verdictkit.api`) | `vk-custodian` (900) | `127.0.0.1:8000` | vault, drafts, signing key |
| Examiner (certified worker) | `vk-examiner` (901) | Unix socket `/run/vk/examiner.sock`, peer-UID checked | evidence (read-only) |

The startup sequence is the certified `demo` mode with two differences: the API binds loopback with its
access log off, and the gateway starts only after the API reports contract `1.2.0`, `ENFORCED`
isolation and judge mode (otherwise the container exits). The Render health check
(`/__gateway/health`) applies the same test, so Render never routes traffic to an instance that is not
ENFORCED. The vault key and the Ed25519 demonstration signer are created inside the container at every
start (disposable); no secret is configured, stored in Render or printed.

## Public-exposure controls (SECURITY_REVIEW_BATCH3.md)

| Item | Control in this deployment |
|---|---|
| NB-1 cross-site writes | Gateway refuses POST/PATCH whose `Origin` is not the service's own https origin, any `/api` request with `Sec-Fetch-Site` other than `same-origin`/`none`, JSON writes not sent as `application/json` (CORS-simple requests) and uploads not sent as zip. Session cookie is `SameSite=Strict`. |
| NB-2 Host header | API is reachable only on loopback inside the container. Gateway accepts only `RENDER_EXTERNAL_HOSTNAME` (plus optional `VK_PUBLIC_HOSTS`); anything else gets 421. |
| NB-3 case ids in logs | API access log disabled by the launcher; gateway logs one startup line and nothing per request. |
| NB-4 `drafts.sqlite3` 0644 | Unchanged (engine). The file is inside a 0700 custodian directory; the gateway and examiner users cannot enter it (verified). Not a blocker. |
| NB-5 NTFS alias paths | Gateway refuses `:` and `~` in paths (400). Linux has no such aliases in any case. |
| NB-6 duplicate zip member names | Unchanged (engine, demo-lab copy only; the real verifier still checks). Not a blocker. |
| Cross-user data exposure | A case is bound to the browser session that created it (random 256-bit `HttpOnly; Secure; SameSite=Strict` cookie). Any other session, or no cookie, receives the backend's own `404 Case unavailable`. Case and run ids are also random (UUID4). |
| Resource exhaustion | Per client: 300 requests/min, 120 API/min (cached health and claim-type answers not counted), 60 writes/min, 12 uploads/min, 8 in flight, 3 progress streams, 25 live cases, 40 writes per case. Global: 100 writes/min, 32 in flight, 24 streams, 2 concurrent uploads, 2,000 live cases, 256 connections; header/request timeouts. JSON bodies ≤ 64 KiB, bundles ≤ 8 MiB, all streamed with a hard cap. The certified backend limits (120 requests/min, now shared by all users because they arrive over loopback; 30 s upload deadline; 64/128 MiB replay quotas; 24 h case expiry) still apply behind it. |
| Sensitive personal or financial data | Sample-data policy at the gateway: pasted free text is refused, and every string in a case body must be a short code or number token (`[A-Za-z0-9_.:+/-]`, ≤ 40 characters), so names, addresses, e-mail addresses and narrative text cannot be submitted. Uploaded bundles are replayed in a temporary namespace and never stored. Cases expire after 24 h and all state is lost at every restart. The UI's own footer already states "synthetic and constructed data only". |

All limits can be lowered (or raised) without a code change through `VK_LIMIT_*` environment variables
(names in `gateway-render.mjs`); the defaults match the certified backend's 120 requests/min so the
certified browser E2E pacing passes unchanged.

Residual, stated plainly: a numeric field can still carry digits a visitor chooses to type; that is
inherent in a calculator and is mitigated by expiry, per-session isolation and no logging. Per-client
limits use Cloudflare's `CF-Connecting-IP`; the global limits hold regardless. A single abusive client
can still make other users wait up to a minute (429), but cannot read or alter their cases.

## Resources (Render Starter, 0.5 CPU / 512 MB)

Measured in a native replica of this image (same users, setpriv, tmpfs key hand-off), proportional set size:

| State | Gateway | API | Examiner | Total |
|---|---|---|---|---|
| Idle after start | 49 MiB | 61 MiB | 16 MiB | 128 MiB |
| 8 concurrent full examinations + replays + Verify Lab + two 8 MiB junk uploads | 67 MiB | 84 MiB | 16 MiB | 169 MiB |
| Two concurrent 48 MiB-uncompressed hostile bundles | 59 MiB | 89 MiB | 16 MiB | 166 MiB |

Starter is sufficient: about 3x headroom on memory. The gateway's V8 heap is capped at 96 MiB. CPU is the
tighter resource (0.5 CPU): examinations will be slower than on a workstation, and throughput is bounded
by the backend's shared 120 requests/min (roughly 10 complete examinations per minute site-wide), which
is ample for judging. Use Standard (1 CPU / 2 GB, $25/month) only if judges report slowness.
The image build runs on Render's builders, not within the 512 MB instance.

## Before deploying

1. Pin the Node build image (the sandbox that prepared this branch could not reach Docker Hub):

   ```powershell
   docker pull node:22-bookworm-slim
   docker image inspect node:22-bookworm-slim --format '{{index .RepoDigests 0}}'
   ```
   Replace `FROM node:22-bookworm-slim AS ui` in `deploy/render/Dockerfile` with
   `FROM node:22-bookworm-slim@sha256:<digest> AS ui`, commit to `deployment/render-demo`.

2. Build and accept locally (PowerShell, repository root, on `deployment/render-demo`):

   ```powershell
   docker build -f deploy/render/Dockerfile -t verdictkit:render-demo .
   docker run -d --name vk-render-test -p 127.0.0.1:10000:10000 `
     -e VK_PUBLIC_HOSTS=localhost:10000 -e VK_ALLOW_HTTP_ORIGIN=1 verdictkit:render-demo
   docker logs vk-render-test          # expect "Backend healthy: contract 1.2.0, isolation ENFORCED, judge mode on."
   python deploy/render/acceptance.py http://localhost:10000 --cli .venv\Scripts\verdictkit.exe
   docker rm -f vk-render-test
   docker run --rm verdictkit:render-demo gate-sign      # certified signing gate, run inside this image
   docker run --rm verdictkit:render-demo gate-startup   # certified judge-mode startup gate
   ```
   `VK_ALLOW_HTTP_ORIGIN=1` exists only for this local http test; never set it on Render.
   Optional browser E2E (certified script, unchanged): with the test container running,
   `$env:VK_E2E_BASE="http://localhost:10000"; node tests/ui/e2e_product.cjs`. Expected differences:
   the Reel "handle in pasted text -> PRIVACY_REJECTED" check now shows `DEMO_POLICY` (free text is
   refused at the gateway before it reaches the engine), and the offline section needs the image name
   in `VK_IMAGE=verdictkit:render-demo`.

## Render Dashboard settings (manual web service)

New → Web Service → connect `koushikark22/verdictkit`.

| Setting | Value |
|---|---|
| Name | `verdictkit-demo` |
| Language / Runtime | Docker |
| Branch | `deployment/render-demo` |
| Region | Ohio (US East) |
| Root Directory | *(blank)* |
| Dockerfile Path | `./deploy/render/Dockerfile` |
| Docker Build Context Directory | `.` |
| Docker Command | *(blank — uses the image's `render-demo`)* |
| Instance Type | Starter — 0.5 CPU, 512 MB ($7/month, prorated) |
| Environment Variables | none (optionally `VK_PUBLIC_HOSTS=<custom domain>` if you add one) |
| Secret Files | none |
| Health Check Path | `/__gateway/health` |
| Auto-Deploy | Off (or "No" / trigger `off`) |
| Persistent Disk | none |
| Instances | 1 (do not scale out: ownership and keys are per instance) |

Blueprint alternative: New → Blueprint → this repository, branch `deployment/render-demo`; it reads
`render.yaml` with the same values. Do not set `PORT`; Render provides it.

## After the first deploy

1. Logs must show, in order: `Backend healthy: contract 1.2.0, isolation ENFORCED, judge mode on.` and
   `[gateway] listening on 0.0.0.0:10000`. Two platform-specific stops are fail-closed by design and mean
   **do not proceed**: `[keys] /dev/shm/vk-keys is not on tmpfs; refusing ...` or a `setpriv` permission
   error. Neither is to be worked around by weakening the key hand-off or the user separation.
2. `python deploy/render/acceptance.py https://verdictkit-demo.onrender.com --cli .venv\Scripts\verdictkit.exe`
   (it ends with a 130-request rate probe that briefly limits your own address; add `--no-rate` to skip it).
3. Open the URL, confirm the header shows API 1.2.0 / ENFORCED / judge mode, run one Quote, one Reel and
   one Verify Lab demonstration.

## Rollback and teardown

The service is independent of the certified code: suspend or delete it in the Dashboard (Settings →
Suspend Service / Delete Web Service). Deleting the branch removes everything this deployment added.
