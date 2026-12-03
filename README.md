# VerdictKit: The Claim Autopsy Engine

> **Don't trust the claim. Verify the evidence. Reproduce the verdict.**

VerdictKit freezes a claim, seals the claimed answer away from the examiner, recomputes it blind on policy-checked evidence across a bounded assumption grid, and returns a **reproducible verdict bundle that anyone can verify and replay offline**, with Ed25519 signing in the demonstration configuration. It says plainly when a claim cannot be checked.

**One examination framework, three surfaces, no duplicated trust code.**

> **Live demo: [verdictkit-demo.onrender.com](https://verdictkit-demo.onrender.com)**. A restricted, sample-data-only hosted demonstration of the same engine, running with ENFORCED isolation and judge mode. It runs on Render's free tier, so the first request after 15 idle minutes can take about a minute while the service wakes. [How to test it](#test-the-live-demo) · [How it is hosted](https://github.com/koushikark22/verdictkit/blob/deployment/render-demo/deploy/render/README.md)

![VerdictKit unified portal with live system status](docs/screenshots/01-landing-desktop.png)

[Live demo](https://verdictkit-demo.onrender.com) · [Quickstart](#run-it) · [Product tour](docs/PRODUCT_TOUR.md) · [How it works](docs/HOW_IT_WORKS.md) · [Verified CI run](https://github.com/koushikark22/verdictkit/actions/runs/46066572479)

| Surface | What it examines | Try it (opens the live demo) |
|---|---|---|
| **Quote Autopsy** | Vehicle finance and lease worksheets. Recomputes every line, finds the first line that breaks. | [`/quote/?demo=padded`](https://verdictkit-demo.onrender.com/quote/?demo=padded) |
| **Reel Autopsy** | Mechanical trading-strategy claims on labelled synthetic data. Tests a claim against a perfect-foresight ceiling. | [`/reel/?demo=fx_reel_impossible_sma`](https://verdictkit-demo.onrender.com/reel/?demo=fx_reel_impossible_sma) |
| **Verify Lab** | Any signed bundle: five verifier scenarios side by side, then offline replay. | [`/verify?auto=1&sample=lease-consistent&scenario=tampered-bundle`](https://verdictkit-demo.onrender.com/verify?auto=1&sample=lease-consistent&scenario=tampered-bundle) |

A third claim type (`examples/stub_claimtype`) runs through the same core with zero core edits. That is the reuse proof.

## Built with Kiro: engineering evidence

VerdictKit uses Kiro specifications, steering, automated security hooks and a native MCP integration. The recovered owner audit records **3,210.48 metadata-attributed credits**, **2,745 unique request identifiers**, and **4/4 MCP tools successfully exercised** in the final November 27 session. The existing repository evidence records an automatic security fence run with 61 passing tests.

[Explore the Kiro engineering evidence](docs/kiro-evidence/README.md) for the contribution matrix, usage methodology, execution records, cropped screenshots and integrity manifest. The audit is owner-generated, with explicit attribution and verification limitations.

## See it in action

| Quote Autopsy | Reel Autopsy |
|---|---|
| ![Constructed finance worksheet contradiction](docs/screenshots/02-quote-contradicted-desktop.png) | ![Synthetic trading claim exceeds the mathematical bound](docs/screenshots/03-reel-impossible-desktop.png) |
| Finds a $400 discrepancy in a constructed finance worksheet. | Tests a claimed 3,400% return against a 2,872.54% ceiling on labelled synthetic data. |

![Verify Lab showing signature and replay scenarios](docs/screenshots/04-verify-lab-desktop.png)

The Verify Lab separates integrity, signature validity, signer trust, authenticity, reproducibility and isolation. A valid signature is not proof that a claim is true.

## Test the live demo

[verdictkit-demo.onrender.com](https://verdictkit-demo.onrender.com) is for trying VerdictKit with the built-in samples. **Use sample data only.** Do not enter personal, account or other real financial information.

1. Open the site. If it has been idle it shows a loading page for up to about a minute. The header should then report API 1.2.0, ENFORCED isolation and judge mode.
2. **Quote Autopsy**: [`/quote/?demo=padded`](https://verdictkit-demo.onrender.com/quote/?demo=padded). Expect `CONTRADICTED` (*Internal arithmetic*), with the first broken line named in a constructed worksheet that hides 400.00 in the amount financed. Also try `consistent`, `lease-consistent` and `lease-padded`, or change numbers in the form.
3. **Reel Autopsy**: [`/reel/?demo=fx_reel_impossible_sma`](https://verdictkit-demo.onrender.com/reel/?demo=fx_reel_impossible_sma). Expect `IMPOSSIBLE` (*Mathematical bound*): a claimed +3,400% on labelled synthetic data against a 2,872.54% perfect-foresight ceiling.
4. **Verify Lab**: [`/verify?auto=1&sample=lease-consistent&scenario=tampered-bundle`](https://verdictkit-demo.onrender.com/verify?auto=1&sample=lease-consistent&scenario=tampered-bundle). Run the five verifier scenarios. A tampered bundle shows integrity `FAILED` and authenticity not established.
5. **Offline check (optional)**: download a bundle and the public trust store **in the same visit**, then run the `verdictkit replay` command from [Run it](#run-it) on your own machine.

What differs from a local run, by design:

* Free text is refused. Pasted text and form values that are not numbers or short codes get a `DEMO_POLICY` message, so the Reel "paste a claim" box does not work on the hosted demo. The guided samples and numeric forms do.
* A case can be opened only by the browser session that created it. Cases expire after 24 hours, and all of them are lost whenever the service restarts or goes to sleep.
* The demonstration signing key is disposable and is created again at every start. A bundle downloaded before a restart shows an untrusted signer against a newer trust store. That is the correct result, not a failure.
* Requests are rate-limited per visitor and overall. On heavy use, wait for the time shown and retry.
* The page footer says "local demonstration build, not a public service". That text is part of the certified UI and was left unchanged on purpose. The hosted site is a demonstration, not a production service.

## The journey

**Claim** → **Evidence** → **Deterministic examination** → **Verdict** → **Signed bundle** → **Independent verification** → **Offline replay**

1. The claim is frozen into a canonical spec. The claimed figures are sealed (AES-GCM) in a vault the examiner cannot read.
2. The examiner is a different OS user, reached over an authenticated Unix socket. It receives the spec and the evidence, never the claimed result.
3. It sweeps a bounded grid of assumptions and returns findings. Only then is the claim revealed and compared.
4. The verdict goes into a bundle (hash-chained ledger, commitment, spec hash), signed with Ed25519 when signing is enabled.
5. A verifier checks integrity, signature, signer trust, authenticity, reproducibility and isolation as six separate results, against a trust store **the verifier** configured. A key inside a bundle is never trusted.
6. `verdictkit replay` re-runs the examination from the bundle with no network.

Findings are labelled by kind: a contradiction inside a claim's own arithmetic (`CONTRADICTED`) is never confused with a refutation by outside evidence (`REFUTED`). `INDETERMINATE`, `CONDITIONAL` and `BLOCKED` are first-class answers. Results read "verified at N grid points", never "for all values".

## Run it

**Prerequisites:** Git, a running Docker engine (Docker Desktop on Windows/macOS), and Node.js 20 or newer with npm. No paid API key or Kiro account is needed to try the bundled samples. The first build requires internet access to fetch dependencies and container layers; offline replay is supported after setup.

Clone the repository:

```bash
git clone https://github.com/koushikark22/verdictkit.git
cd verdictkit
```

Start from the repository root. For the first run or after updating the code, rebuild to avoid stale cached artifacts.

**Windows (PowerShell)**

```powershell
powershell -ExecutionPolicy Bypass -File scripts\Start-VerdictKit.ps1 -Image verdictkit:batch3 -Rebuild
```

**Linux / macOS (Bash)**

```bash
bash scripts/start-verdictkit.sh --image verdictkit:batch3 --rebuild
```

Open the URL printed by the launcher (normally `http://127.0.0.1:5170/`). The launcher builds the backend and UI, checks health and starts a loopback-only gateway. Confirm the portal reports API 1.2.0, ENFORCED isolation and judge mode. Subsequent starts can omit the rebuild flag if the checkout has not changed, retaining the same image argument.

To stop, run `powershell -ExecutionPolicy Bypass -File scripts\Stop-VerdictKit.ps1` on Windows or `bash scripts/stop-verdictkit.sh` on Linux/macOS. If a port is occupied, use the URL printed by the launcher rather than stopping unrelated services.

Then follow the three-minute tour in [`docs/PRODUCT_TOUR.md`](docs/PRODUCT_TOUR.md). To verify a bundle offline, download the bundle and public trust store from Verify Lab, open a terminal in that download directory and replace `CASE_FILENAME.vkb` with the downloaded filename. On Bash:

```bash
docker run --rm --network none -v "$(pwd):/data:ro" verdictkit:batch3 verdictkit replay /data/CASE_FILENAME.vkb --trust-store /data/vk-demo-trust-store.json
```

On PowerShell:

```powershell
docker run --rm --network none -v "${PWD}:/data:ro" verdictkit:batch3 verdictkit replay /data/CASE_FILENAME.vkb --trust-store /data/vk-demo-trust-store.json
```

## What has been verified

### Final certified CI run

| Commit | Run | Result |
|---|---|---|
| `4dcd90fa267b26eb747dadfe0a9b65f833c25a75` (tag `certified-2026-11-27`) | [46066572479](https://github.com/koushikark22/verdictkit/actions/runs/46066572479), Integration gate, 2026-11-27 | both jobs (`security-and-regression`, `web-ui`) passed; 36 of 36 steps successful |

### Development evidence (historical)

These are local runs from 2026-11-27 on Windows 11 with Docker Desktop, made during development and recorded in the execution ledger [`docs/next-phase/EXECUTION_EVIDENCE.md`](docs/next-phase/EXECUTION_EVIDENCE.md). They are historical evidence, not results of the certified CI run above. In particular, the browser end-to-end suite needs Docker and a system Chrome and is not part of the CI workflow.

| Check | Result |
|---|---|
| Python regression, Windows (`pytest -m "not isolation"`, CI Hypothesis profile) | 642 passed, 16 skipped, 4 deselected |
| Same suite inside the Linux image as the custodian user | 623 passed, 15 skipped, 6 deselected |
| Enforced-isolation gates (`--network none`): startup, isolation, signed bundles, judge-mode HTTP lifecycle, case and replay | all passed; the judge-mode scan found no vault key in 926 samples |
| Frontend: typecheck, unit tests, production build | clean; 53 tests |
| Browser end-to-end against the real backend (Chrome, no mocks) | 105 checks passed, 0 console errors |
| Dependency audits | `npm audit` and `pip-audit`: no known vulnerabilities |
| Independent security review | no blocker found; see [`docs/SECURITY_REVIEW_BATCH3.md`](docs/SECURITY_REVIEW_BATCH3.md) |

**Certified implementation:** commit `4dcd90fa267b26eb747dadfe0a9b65f833c25a75` (tag `certified-2026-11-27`). Later commits on this branch change documentation only.

### Hosted demonstration (added 2026-12-03)

Deployed from branch [`deployment/render-demo`](https://github.com/koushikark22/verdictkit/tree/deployment/render-demo). That branch adds deployment files only (`deploy/render/`, `render.yaml`) on top of `4dcd90f`. It changes no application code.

| Check | Result |
|---|---|
| Running deployment | commit `209062b`; Render free instance; auto-deploy off; health check `/__gateway/health` |
| Cloud startup | contract 1.2.0, isolation ENFORCED, judge mode on, Ed25519 demonstration signer, separate OS users for gateway, custodian and examiner |
| Local container acceptance (`deploy/render/acceptance.py --mode local`) | 67 passed, 0 failed, 0 skipped |
| Public HTTPS acceptance (`--mode public`, against the live URL) | 50 passed, 0 failed, 20 skipped |
| Memory, hardened image in local Docker | 86.91 MiB of 512 MiB (16.97%) |

The 20 public skips are checks whose outcome the hosting edge decides rather than the application: foreign Host headers, malformed paths, oversized uploads, OPTIONS/TRACE and rate-limit stress. They run in the local container suite. They are not counted as passed.

The same stub claim yields the same sealed verdict hash (`547fba0c…aaa79`) in-process on Windows and inside the enforced Linux container. The isolation mode is recorded and differs; the verdict does not.

## What it does not claim

* Not every claim is verifiable. A signature says who sealed a bundle, never that the claim is true.
* Reproducibility is claimed for a pinned environment. Blinding rests on OS-user separation, encryption and a type partition, not on hashes.
* The signing key in the demonstration is disposable and new at every start. It proves nothing about a real signer.
* Quote worksheets are constructed. Reel data is synthetic and labelled; real Reel claims are blocked until licensed data exists. External tax and fee checks cover Texas finance worksheets only, against a hash-pinned snapshot.
* The certified application is a local, loopback-only demonstration, and it stays separate from the hosted one. The [live demo](https://verdictkit-demo.onrender.com) is a restricted, sample-data-only deployment of the same engine. A separate public gateway adds Host validation, cross-site write refusal, per-session case ownership, rate and size limits, and a no-free-text policy. It is not a production service: there is no persistence, the signer is disposable and new at every start, and it runs as one free instance that sleeps when idle.
* Plugin loading is still not allow-listed (KL-1). In the hosted image the claim types are fixed when the image is built from the locked dependencies, and no environment variable is configured on the service. A request cannot load a plugin, but the fail-closed loader is not implemented.

## How Kiro was used

Specs (`.kiro/specs/`: core, Reel, Quote, and the next-phase plan), steering (`.kiro/steering/`, six files that tests enforce), agent hooks (`.kiro/hooks/`) and an MCP server (`.kiro/settings/mcp.json`). What was actually observed inside Kiro, and what was not, is recorded without embellishment in [`docs/KIRO_USAGE.md`](docs/KIRO_USAGE.md). Genuine Kiro execution evidence includes an automatic LLM-fence hook (61 tests passed) and all four MCP tool calls on contract 1.2.0, with matching verdict hashes and reproducible replay. The Windows MCP run was UNENFORCED; enforced isolation is demonstrated by the Docker gates. Earlier implementation passes were done with Claude Code and are labelled as such.

## For developers

The optional full product browser acceptance suite additionally needs host Python 3.12, `uv`, the locked workspace dependencies installed in `.venv`, and a system Chrome or Edge browser. These are test prerequisites, not requirements for the Docker quickstart. Run `uv sync --frozen --all-packages --all-extras --group dev` before the suite. Set `VK_E2E_BASE` to the launcher URL and `VK_IMAGE` to the image used by the launcher if they differ from the test defaults. The suite includes cooldowns to respect the existing API rate limit.

Public-checkout acceptance on Windows, 2026-11-27: the Docker rebuild and loopback startup succeeded at base commit `64bb6e0`; with the developer dependencies and the three-line test pacing correction included here, all 105 product checks passed, with zero browser errors and exit code 0. This was a separate checkout on an existing Docker workstation, not a virgin-machine test.

```bash
uv sync --frozen --all-packages --all-extras --group dev
HYPOTHESIS_PROFILE=ci uv run --no-sync pytest -q -m "not isolation"
uv run --no-sync verdictkit replay examples/stub_claimtype/golden.vkb
npm ci && npm run typecheck && npm test && npm run build:portal
docker build -t verdictkit . && docker run --rm --network none verdictkit gate-http
node tests/ui/e2e_product.cjs      # needs the stack running; see docs/PRODUCT_TOUR.md
```

* How it works in one page: [`docs/HOW_IT_WORKS.md`](docs/HOW_IT_WORKS.md). Architecture and decision log: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). Signing and trust: [`docs/SIGNING.md`](docs/SIGNING.md). HTTP contract (1.2.0): [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md), `api/openapi.yaml`.
* Judge reproduction: [`docs/PRODUCT_TOUR.md`](docs/PRODUCT_TOUR.md) (current); [`docs/JUDGE_DEMO.md`](docs/JUDGE_DEMO.md) (historical baseline). Competition text and demo plan: [`docs/DEVPOST.md`](docs/DEVPOST.md), [`docs/DEMO_STORYBOARD.md`](docs/DEMO_STORYBOARD.md).
* Layout: `core/src/verdictkit/` (custody, examiner, evidence, sweep, bundle, signing, API, MCP server), `apps/quote-autopsy`, `apps/reel-autopsy`, `ui/hub` (portal and Verify Lab), `ui-kit` (shared UI), `deploy/` (container entrypoint; the hosted-demonstration packaging is in `deploy/render/` on branch `deployment/render-demo`), `scripts/` (start, stop, gateway, gates).
* MCP server: `python -m verdictkit.mcp_server` (stdio; tools `list_claim_types`, `verify_claim`, `explain_verdict`, `replay_bundle`; file access limited to approved roots).
