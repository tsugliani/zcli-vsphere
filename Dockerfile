# zcli-vsphere — a CLI and TUI over vSphere, in a small container (~93 MB).
#
# Build:
#   docker build -t zcli-vsphere .
#
# Use your own configuration (the important part): zcli-vsphere keeps an encrypted store
# (`config.enc`) and its Fernet key (`key`) in one directory. The image points
# ZCLI_VSPHERE_CONFIG_DIR at /config, so bind-mount your host config directory there and
# every vCenter you have already added is available immediately:
#
#   # macOS host
#   docker run --rm -it \
#     -v "$HOME/Library/Application Support/zcli-vsphere:/config" \
#     zcli-vsphere ls /
#
#   # Linux host
#   docker run --rm -it \
#     -v "$HOME/.config/zcli-vsphere:/config" \
#     zcli-vsphere ls /
#
#   # the full-screen TUI needs a TTY — that is what -it is for
#   docker run --rm -it -v "$HOME/.config/zcli-vsphere:/config" zcli-vsphere tui
#
# Mount read-only (`:ro`) to browse without letting the container rewrite your store; drop
# `:ro` when you want `env add` inside the container to persist back to the host. The key
# travels with the store, so a directory mounted from any machine decrypts — guard it like
# the secret it is. The container must be able to reach your vCenter over the network
# (default bridge is usually fine; use `--network host` if vCenter is only routable from
# the host).
#
# Small by construction: an Alpine (musl) base rather than Debian, the build tools left in
# the builder stage, no pip in the runtime venv, and no cached bytecode. Installed with uv
# — the same tool the project uses everywhere else — which builds the venv without pip in
# it at all, so there is nothing to strip back out.

# ── build: install the project and its dependencies into an isolated venv ──────────────
FROM python:3.13-alpine AS builder

# Build tooling lives only in this stage. Every compiled dependency (cryptography,
# pydantic-core, cffi) ships a musllinux wheel; PyYAML does not, so a compiler has to be
# here for the one that falls back to building from source.
RUN apk add --no-cache build-base libffi-dev

# uv ships a static musl binary; take just it from the pinned image. It resolves and
# installs in parallel — noticeably faster than pip on a cold cache — and `uv venv` makes a
# venv with no pip, which is the ~12 MB pip would otherwise weigh at runtime.
COPY --from=ghcr.io/astral-sh/uv:0.12.7 /uv /bin/uv
RUN uv venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH" \
    UV_PYTHON=/opt/venv/bin/python

WORKDIR /src
# Only what the wheel build reads: the metadata, the readme it names, and the package. The
# version comes from zcli_vsphere/__init__.py, so no .git is needed.
COPY pyproject.toml README.md ./
COPY zcli_vsphere ./zcli_vsphere
RUN uv pip install --no-cache .
# Bytecode the app never needs shipped — it is written fresh on first import if at all.
RUN find /opt/venv -name '__pycache__' -type d -prune -exec rm -rf {} + \
    && find /opt/venv -name '*.pyc' -delete

# ── runtime: the venv, a non-root user, and the config directory to mount over ─────────
FROM python:3.13-alpine

# libffi is the one shared library the wheels link at runtime (cffi, under cryptography);
# the cryptography wheel bundles its own OpenSSL, so nothing else is needed. Then an
# unprivileged user: a host directory bind-mounted at /config must be readable by this uid,
# and writable too if you want `env add` in the container to persist.
RUN apk add --no-cache libffi \
    && adduser -D -u 1000 zcli \
    && mkdir -p /config && chown zcli /config

COPY --from=builder /opt/venv /opt/venv

ENV PATH="/opt/venv/bin:$PATH" \
    ZCLI_VSPHERE_CONFIG_DIR=/config \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    # `docker -t` sets TERM=xterm and nothing sets COLORTERM, so Rich would see only a
    # 16-colour terminal and quantise this app's true-colour theme to something that does
    # not resemble it. Declare true colour — every modern terminal handles it, output that
    # is not a TTY gets no colour anyway, and `-e COLORTERM=` or NO_COLOR=1 overrides it.
    COLORTERM=truecolor

VOLUME ["/config"]
USER zcli
WORKDIR /home/zcli

# The console script is the entrypoint, so `docker run zcli-vsphere ls /` passes `ls /`
# straight to it; a bare run prints help.
ENTRYPOINT ["zcli-vsphere"]
CMD ["--help"]
