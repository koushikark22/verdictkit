#!/usr/bin/env bash
# VerdictKit Render entrypoint (deployment/render-demo branch only).
#
#   render-demo   (default) public competition demonstration:
#                   examiner worker  vk-examiner   Unix socket /run/vk/examiner.sock (private)
#                   API backend      vk-custodian  127.0.0.1:8000 (loopback, access log off)
#                   gateway          vk-gateway    0.0.0.0:$PORT  (the only external listener)
#                 Judge mode, ENFORCED isolation, contract 1.2.0, a disposable demonstration signer and a
#                 random vault key, all created inside the container at every start. No secret is read
#                 from the environment and none is ever printed.
#   anything else is handed to the certified entrypoint unchanged (gate-sign, gate-http, verdictkit ...).
#
# The security helpers (setup_vault, as_custodian, as_examiner, prepare_key_dir, provision_random_vault_key)
# are the certified ones: the image extracts them verbatim from deploy/entrypoint.sh at build time.
set -euo pipefail

CERTIFIED=/usr/local/bin/entrypoint.sh
LIB=/usr/local/lib/vk/entrypoint-lib.sh
API_PORT=8000

if [ "${1:-render-demo}" != "render-demo" ]; then
    exec "$CERTIFIED" "$@"
fi

# shellcheck source=/dev/null
. "$LIB"

GATEWAY_PORT="${PORT:-10000}"
case "$GATEWAY_PORT" in ''|*[!0-9]*) echo "[render] PORT must be a number" >&2; exit 2 ;; esac
[ "$GATEWAY_PORT" != "$API_PORT" ] || { echo "[render] PORT must not be ${API_PORT} (reserved for the loopback backend)" >&2; exit 2; }

pids=()
stop_all() {
    for p in "${pids[@]}"; do kill "$p" 2>/dev/null || true; done
    # setpriv/env/bash wrappers may leave the real server as a grandchild: stop by owner as well.
    # These users exist only inside this container, so nothing outside it is touched.
    for u in vk-gateway vk-custodian vk-examiner; do pkill -TERM -u "$u" 2>/dev/null || true; done
    wait 2>/dev/null || true
}
trap 'stop_all; rm -f "$KEY_DIR/vault.key"' EXIT
trap 'exit 143' TERM INT

echo "[render] Setting up custody directories..."
setup_vault
mkdir -p /tmp/vk-custodian /tmp/vk-examiner /tmp/vk-gateway
chown vk-custodian /tmp/vk-custodian
chown vk-examiner  /tmp/vk-examiner
chown vk-gateway   /tmp/vk-gateway

sign_dir=/var/lib/vk/signing
lab_dir=/var/lib/vk/demo-lab
install -d -m 700 -o vk-custodian -g vk-custodian "$sign_dir"
install -d -m 755 -o vk-custodian -g vk-custodian "$lab_dir"
echo "[render] Provisioning the disposable demonstration signer (private key stays custodian-only)..."
as_custodian bash -c "cd /app && /app/.venv/bin/python scripts/demo_signer.py provision '$sign_dir' '$lab_dir'" >/dev/null
VK_SIGNING_KEY_FILE="$sign_dir/signing.pem"
VK_TRUST_STORE_FILE="$lab_dir/trust-trusted.json"
VK_TRUST_STORE_SHA256="$(sha256sum "$VK_TRUST_STORE_FILE" | cut -d' ' -f1)"
VK_DEMO_LAB_DIR="$lab_dir"
VK_JUDGE_MODE=1
export VK_SIGNING_KEY_FILE VK_TRUST_STORE_FILE VK_TRUST_STORE_SHA256 VK_DEMO_LAB_DIR VK_JUDGE_MODE

rm -f "$SOCKET_PATH"
prepare_key_dir
# prepare_key_dir installs its own EXIT trap; keep ours, which also stops the children.
trap 'stop_all; rm -f "$KEY_DIR/vault.key"' EXIT
provision_random_vault_key

echo "[render] Starting examiner worker as vk-examiner (no key of any kind in its environment)..."
as_examiner bash -c "cd /app && python -I -m verdictkit.examiner.worker" &
pids+=("$!")
retries=50
while [ "$retries" -gt 0 ] && [ ! -S "$SOCKET_PATH" ]; do sleep 0.2; retries=$((retries - 1)); done
[ -S "$SOCKET_PATH" ] || { echo "[render] ERROR: examiner socket timeout" >&2; exit 1; }
chgrp vk-ipc "$SOCKET_PATH"
chmod 660 "$SOCKET_PATH"

draft_dir="${VK_DRAFT_DIR:-/var/lib/vk/drafts}"
install -d -m 700 -o vk-custodian -g vk-custodian "$draft_dir"

echo "[render] Starting API as vk-custodian on 127.0.0.1:${API_PORT} (judge mode, ENFORCED, signing on, no access log)..."
as_custodian env VK_DRAFT_DIR="$draft_dir" \
    bash -c "cd /app && python /opt/vk-render/api_launcher.py --host 127.0.0.1 --port ${API_PORT}" &
pids+=("$!")

# Fail closed: the gateway starts only after the backend proves contract 1.2.0, ENFORCED and judge mode.
ok=0
for _ in $(seq 1 120); do
    if python3 -I - "$API_PORT" <<'PY' 2>/dev/null
import json, sys, urllib.request
with urllib.request.urlopen(f"http://127.0.0.1:{sys.argv[1]}/api/v1/health", timeout=2) as r:
    h = json.load(r)
ok = h.get("contractVersion") == "1.2.0" and h.get("isolationMode") == "ENFORCED" and h.get("judgeMode") is True
sys.exit(0 if ok else 3)
PY
    then ok=1; break; fi
    for p in "${pids[@]}"; do kill -0 "$p" 2>/dev/null || { echo "[render] ERROR: a backend process exited during startup" >&2; exit 1; }; done
    sleep 0.5
done
[ "$ok" = 1 ] || { echo "[render] ERROR: backend did not report contract 1.2.0 / ENFORCED / judge mode" >&2; exit 1; }
echo "[render] Backend healthy: contract 1.2.0, isolation ENFORCED, judge mode on."

# Optional limit overrides (numbers only; the gateway validates ranges). Nothing else is passed through.
limits=()
for name in VK_LIMIT_REQ_PER_MIN VK_LIMIT_API_PER_MIN VK_LIMIT_WRITES_PER_MIN VK_LIMIT_GLOBAL_WRITES_PER_MIN \
            VK_LIMIT_UPLOADS_PER_MIN VK_LIMIT_INFLIGHT VK_LIMIT_INFLIGHT_PER_CLIENT VK_LIMIT_STREAMS \
            VK_LIMIT_STREAMS_PER_CLIENT VK_LIMIT_CASES_PER_SESSION VK_LIMIT_CASES_TOTAL VK_LIMIT_WRITES_PER_CASE \
            VK_LIMIT_TRACKED_CLIENTS; do
    value="${!name:-}"
    [ -z "$value" ] && continue
    case "$value" in *[!0-9]*) echo "[render] ${name} must be a number" >&2; exit 2 ;; esac
    limits+=("${name}=${value}")
done

echo "[render] Starting public gateway as vk-gateway on 0.0.0.0:${GATEWAY_PORT}..."
setpriv --reuid=vk-gateway --regid=vk-gateway --clear-groups --no-new-privs -- \
    env -i \
        PATH="/usr/local/bin:/usr/bin:/bin" \
        HOME="/tmp/vk-gateway" \
        NODE_ENV=production \
        PORT="$GATEWAY_PORT" \
        VK_API_PORT="$API_PORT" \
        VK_APP_ROOT=/app \
        ${RENDER_EXTERNAL_HOSTNAME:+RENDER_EXTERNAL_HOSTNAME="$RENDER_EXTERNAL_HOSTNAME"} \
        ${VK_PUBLIC_HOSTS:+VK_PUBLIC_HOSTS="$VK_PUBLIC_HOSTS"} \
        ${VK_ALLOW_HTTP_ORIGIN:+VK_ALLOW_HTTP_ORIGIN="$VK_ALLOW_HTTP_ORIGIN"} \
        ${VK_CLIENT_IP_HEADER:+VK_CLIENT_IP_HEADER="$VK_CLIENT_IP_HEADER"} \
        "${limits[@]}" \
    node --max-old-space-size=96 /opt/vk-render/gateway-render.mjs &
pids+=("$!")

echo "[render] Running. Any process exiting stops the container (the platform restarts it)."
rc=0
wait -n "${pids[@]}" || rc=$?
echo "[render] A process exited (status ${rc}); stopping." >&2
exit 1
