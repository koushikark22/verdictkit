# VerdictKit — Render public demonstration image (deployment/render-demo branch only).
#
# Build context: repository root.   docker build -f deploy/render/Dockerfile -t verdictkit:render-demo .
#
# One container, three OS users, one external listener:
#   vk-gateway   (uid 903)  Node gateway on 0.0.0.0:$PORT; serves the built UIs, proxies /api/v1
#   vk-custodian (uid 900)  certified FastAPI backend on 127.0.0.1:8000 (vault, drafts, signing key)
#   vk-examiner  (uid 901)  certified examiner worker on a Unix socket; never reads the vault
# The certified Dockerfile, entrypoint and engine are unchanged; this file adds the UI build, the gateway
# and a loopback-only launcher around them.

# ── Stage 1: build the three web UIs (portal + Verify Lab, Quote Autopsy, Reel Autopsy) ─────────────────
# Pin by digest before deploying (see deploy/render/README.md, "Pin the Node image"):
#   docker pull node:22-bookworm-slim && docker image inspect node:22-bookworm-slim --format '{{index .RepoDigests 0}}'
FROM node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb AS ui
WORKDIR /src
COPY package.json package-lock.json ./
COPY ui-kit/                  ./ui-kit/
COPY ui/hub/                  ./ui/hub/
COPY apps/quote-autopsy/web/  ./apps/quote-autopsy/web/
COPY apps/reel-autopsy/web/   ./apps/reel-autopsy/web/
RUN npm ci --no-audit --no-fund --ignore-scripts && npm run build:portal \
    && test -f ui/hub/dist/index.html \
    && test -f apps/quote-autopsy/web/dist/index.html \
    && test -f apps/reel-autopsy/web/dist/index.html

# ── Stage 2: runtime (same digest-pinned base as the certified Dockerfile) ────────────────────────────
FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

RUN apt-get update && \
    apt-get install -y --no-install-recommends util-linux procps ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Certified identities, plus vk-gateway: no home, no shell, no supplementary groups (not in vk-ipc).
RUN useradd --system --no-create-home --shell /bin/false --uid 900 vk-custodian && \
    useradd --system --no-create-home --shell /bin/false --uid 901 vk-examiner && \
    useradd --system --no-create-home --shell /bin/false --uid 903 vk-gateway
RUN groupadd --system --gid 902 vk-ipc && \
    usermod -aG vk-ipc vk-custodian && \
    usermod -aG vk-ipc vk-examiner

COPY --from=ghcr.io/astral-sh/uv:0.5.4@sha256:5436c72d52c9c0d011010ce68f4c399702b3b0764adcf282fe0e546f20ebaef6 /uv /uvx /usr/local/bin/
# Node runtime for the gateway only (the official binary; it needs only glibc and libgcc_s).
COPY --from=ui /usr/local/bin/node /usr/local/bin/node

WORKDIR /app
COPY pyproject.toml ./
COPY core/      ./core/
COPY examples/  ./examples/
COPY apps/      ./apps/
COPY api/       ./api/
COPY scripts/   ./scripts/
COPY uv.lock    ./

# Runtime dependencies from the frozen lock (no dev group: no pytest or test tree in the public image).
ENV UV_PROJECT_ENVIRONMENT=/app/.venv
RUN uv sync --frozen --all-packages --all-extras --no-dev && chmod -R a+rX /app/.venv

# Built UIs (read-only for everyone; owned by root).
COPY --from=ui /src/ui/hub/dist                 /app/ui/hub/dist
COPY --from=ui /src/apps/quote-autopsy/web/dist /app/apps/quote-autopsy/web/dist
COPY --from=ui /src/apps/reel-autopsy/web/dist  /app/apps/reel-autopsy/web/dist

RUN install -d -m 700 -o vk-custodian -g vk-custodian /var/lib/vk/vault && \
    install -d -m 750 -o vk-custodian -g vk-examiner  /var/lib/vk/evidence && \
    install -d -m 755 -o root          -g root         /var/lib/vk/work && \
    install -d -m 755 -o vk-examiner   -g vk-examiner  /run/vk

# Certified entrypoint, unchanged. Its helper functions (everything above "# dispatch") are extracted verbatim
# into a library so the Render entrypoint reuses the certified setpriv / environment-scrubbing / key hand-off.
COPY deploy/entrypoint.sh /usr/local/bin/entrypoint.sh
COPY deploy/render/entrypoint-render.sh /usr/local/bin/entrypoint-render.sh
COPY deploy/render/api_launcher.py deploy/render/gateway-render.mjs /opt/vk-render/
RUN chmod 755 /usr/local/bin/entrypoint.sh /usr/local/bin/entrypoint-render.sh && \
    chmod 644 /opt/vk-render/* && \
    install -d -m 755 /usr/local/lib/vk && \
    sed '/^# dispatch$/,$d' /usr/local/bin/entrypoint.sh > /usr/local/lib/vk/entrypoint-lib.sh && \
    chmod 644 /usr/local/lib/vk/entrypoint-lib.sh && \
    bash -c 'set -e; . /usr/local/lib/vk/entrypoint-lib.sh; \
             for f in setup_vault as_custodian as_examiner prepare_key_dir provision_random_vault_key; do \
               declare -F "$f" >/dev/null || { echo "missing certified helper $f" >&2; exit 1; }; done' && \
    node --check /opt/vk-render/gateway-render.mjs && \
    /app/.venv/bin/python -I -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" /opt/vk-render/api_launcher.py

# Render injects PORT (default 10000). Only the gateway listens on it.
ENV PORT=10000
EXPOSE 10000
# No default USER: the entrypoint starts as root only to set up directories and drop into each user.
ENTRYPOINT ["/usr/local/bin/entrypoint-render.sh"]
CMD ["render-demo"]
