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
    return Path(user_state_dir("zcli-vsphere", ensure_exists=True))


def setup(verbose: int = 0, quiet: bool = False, log_file: Path | None = None) -> Path:
    """Configure sinks. Returns the path of the rotating log file."""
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

    target = log_file or (log_dir() / "zcli-vsphere.log")
    logger.add(
        target,
        level="DEBUG",
        format="{time:YYYY-MM-DD HH:mm:ss.SSS} {level: <5} {extra[mod]: <14} {message}",
        rotation="10 MB",
        retention=5,
        filter=_scrub,
        enqueue=True,
    )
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
