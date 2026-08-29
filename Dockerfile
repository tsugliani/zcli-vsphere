# zcli-vsphere — a CLI and TUI over vSphere, in a container.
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

# ── build: install the project and its dependencies into an isolated venv ──────────────
FROM python:3.13-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

# A venv rather than the system site-packages, so the runtime stage copies one directory
# and inherits nothing else the builder installed.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /src
# Only what the wheel build reads: the metadata, the readme it names, and the package. The
# version comes from zcli_vsphere/__init__.py, so no .git is needed. Every dependency
# (cryptography, pyvmomi, textual …) ships a cp313 wheel, so slim needs no compiler.
COPY pyproject.toml README.md ./
COPY zcli_vsphere ./zcli_vsphere
RUN pip install .

# ── runtime: the venv, a non-root user, and the config directory to mount over ─────────
FROM python:3.13-slim

# Runs as an unprivileged user. A host directory bind-mounted at /config must be readable
# by this uid, and writable too if you want `env add` in the container to persist.
RUN useradd --create-home --uid 1000 zcli \
    && mkdir -p /config \
    && chown zcli:zcli /config

COPY --from=builder /opt/venv /opt/venv

ENV PATH="/opt/venv/bin:$PATH" \
    ZCLI_VSPHERE_CONFIG_DIR=/config \
    PYTHONUNBUFFERED=1

VOLUME ["/config"]
USER zcli
WORKDIR /home/zcli

# The console script is the entrypoint, so `docker run zcli-vsphere ls /` passes `ls /`
# straight to it; a bare run prints help.
ENTRYPOINT ["zcli-vsphere"]
CMD ["--help"]
