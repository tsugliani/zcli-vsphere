"""loguru wiring: console sink, always-on rotating file sink, and redaction.

Redaction is applied at the sink rather than the call site. Call sites forget; a sink
cannot. That is what makes `-vv` output and the log file safe to paste into an issue.
"""

from __future__ import annotations

import re
import sys
from collections import deque
from pathlib import Path

from loguru import logger
from platformdirs import user_state_dir

# Secrets registered at runtime (passwords, session tokens, NFC lease tickets).
# Exact-string replacement catches values that no pattern would recognise.
_SECRETS: set[str] = set()

# Patterns for secrets we never see as a bare value — key=value pairs in protocol dumps.
_PATTERNS = [
    re.compile(r"(?i)(password\s*[=:]\s*)(\S+)"),
    re.compile(r"(?i)(pwd\s*[=:]\s*)(\S+)"),
    re.compile(r"(?i)(ticket\s*[=:]\s*)(\S+)"),
    re.compile(r"(?i)(vmware-api-session-id\s*[=:]\s*)(\S+)"),
    re.compile(r"(?i)(<password>)(.*?)(</password>)"),
    re.compile(r"(?i)(authorization:\s*\S+\s+)(\S+)"),
]

# Default console level is WARNING: normal output is the command's own, not a log.
# -v turns on DEBUG, -vv adds protocol detail. The file sink always records DEBUG.
LEVELS = ["WARNING", "DEBUG", "TRACE"]

# The TUI log pane drains this instead of owning a sink of its own.
TAIL: deque[str] = deque(maxlen=500)


def register_secret(value: str | None) -> None:
    """Mark a literal string as never-loggable. Short values are ignored: redacting
    a 3-character password would mangle unrelated text everywhere."""
    if value and len(value) >= 4:
        _SECRETS.add(value)


def redact(text: str) -> str:
    for secret in _SECRETS:
        text = text.replace(secret, "***")
    for pattern in _PATTERNS:
        # Three groups means the secret is wrapped (<password>x</password>).
        replacement = r"\1***\3" if pattern.groups == 3 else r"\1***"
        text = pattern.sub(replacement, text)
    return text


def log_dir() -> Path:
    """Where the always-on log lives — the platform's *state* directory.

    Not the config directory: this is machine-local, disposable and regenerated, and it
    must not end up in whatever the operator syncs or backs up their config with. The
    override exists for the same reason the config and cache ones do — so a test run never
    writes into the operator's own.
    """
    import os

    override = os.environ.get("ZCLI_VSPHERE_STATE_DIR")
    if override:
        path = Path(override)
        path.mkdir(parents=True, exist_ok=True)
        return path
    return Path(user_state_dir("zcli-vsphere", ensure_exists=True))


def log_path() -> Path:
    """The rotating log file. One place computes this, so anything that reports the path
    to an operator and the sink that writes it cannot disagree."""
    return log_dir() / "zcli-vsphere.log"


FILE_FORMAT = "{time:YYYY-MM-DD HH:mm:ss.SSS} {level: <5} {extra[mod]: <14} {message}"


def setup(verbose: int = 0, quiet: bool = False, log_file: Path | None = None) -> Path:
    """Configure sinks. Returns the path of the always-on rotating log file."""
    logger.remove()

    fmt = (
        "<dim>{time:HH:mm:ss.SSS}</dim> <level>{level: <5}</level> "
        "<dim>{extra[mod]: <14}</dim> {message}"
    )
    logger.configure(extra={"mod": "-"})

    if not quiet:
        level = LEVELS[min(verbose, len(LEVELS) - 1)]
        logger.add(
            sys.stderr,
            level=level,
            format=fmt,
            colorize=True,
            filter=_scrub,
            backtrace=verbose > 0,
            diagnose=False,
        )

    target = log_path()
    logger.add(
        target,
        level="DEBUG",
        format=FILE_FORMAT,
        rotation="10 MB",
        retention=5,
        filter=_scrub,
        enqueue=True,
    )

    # `--log-file` adds a sink, it does not move the one that is always on. It used to
    # replace it — so an operator told "run that again with --log-file /tmp/x.log" would
    # silently stop writing to the place they had just been told to look, and the flag's
    # own help text said "Extra log sink" the whole time it was doing the opposite.
    # No rotation on this one: an explicit path means that file, not that file and four
    # numbered friends.
    if log_file:
        logger.add(log_file, level="DEBUG", format=FILE_FORMAT, filter=_scrub, enqueue=True)

    return target


def _scrub(record) -> bool:
    """loguru filter, abused as a mutation hook: rewrite the message in place, then
    let it through. Also feeds the TUI's tail buffer so there is one scrubbed copy."""
    record["message"] = redact(record["message"])
    TAIL.append(f"{record['time']:%H:%M:%S} {record['level'].name:<5} {record['message']}")
    return True


def mod(name: str):
    """Module-tagged logger: ``mod("sync.lease").info(...)``."""
    return logger.bind(mod=name)
