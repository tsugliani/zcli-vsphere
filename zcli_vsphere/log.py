"""loguru wiring: console sink, always-on rotating file sink, and redaction.

Redaction is applied at the sink rather than the call site. Call sites forget; a sink
cannot. That is what makes verbose output and the log file safe to paste into an issue.
"""

from __future__ import annotations

import re
import sys
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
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
    # The CLI flag forms, where the value follows a *space* rather than an `=` and so the
    # patterns above — written for `key=value` protocol dumps — miss it. The command line is
    # logged verbatim as the first record of every run, so `env add … --password s3cret` and
    # esxcli's own `-p s3cret` in a passthrough would otherwise sit in a file people paste.
    # `--password-stdin` takes no value and is left alone: nothing follows `password` but `-`.
    re.compile(r"(?i)(--password\s+)(\S+)"),
    re.compile(r"(?i)(--pwd\s+)(\S+)"),
    re.compile(r"(?i)(?<![\w-])(-p[=\s])(\S+)"),
    re.compile(r"(?i)(ticket\s*[=:]\s*)(\S+)"),
    re.compile(r"(?i)(vmware-api-session-id\s*[=:]\s*)(\S+)"),
    re.compile(r"(?i)(<password>)(.*?)(</password>)"),
    re.compile(r"(?i)(authorization:\s*\S+\s+)(\S+)"),
]

# The console ladder, one rung per `-v`. Index 0 is the *first* `-v`, because with none
# there is no console sink at all: the command's own output is the answer, and a log line
# beside it is the same event printed twice. `zcli-vsphere vapp rm nosuchthing` said
# `ERROR cli exit 4 · not found: ...` and then `✗ not found  ...` — one failure, two lines,
# and the first one in a format nobody reading a failed command asked for.
#
# WARNING is not a rung of its own. Every warning this tool raises is either already in the
# command's own output — a host that did not mount is a red line in the mount report before
# it is a log record — or it is diagnostic, which is what INFO is for. A rung whose only job
# is to sit between two others is a rung people have to memorise.
LEVELS = ["ERROR", "INFO", "DEBUG", "TRACE"]

# From this rung up, a failure re-raises and Python prints its traceback. Below it, `-v` is
# a level and not a debugger: somebody who asked to see the error line did not ask for
# forty frames of pyVmomi underneath it.
TRACEBACK_AT = LEVELS.index("DEBUG") + 1


@dataclass(frozen=True)
class Entry:
    """One record, as the log viewer needs it: already redacted, not yet formatted."""

    time: str
    level: str
    mod: str
    message: str


# The TUI log viewer drains this instead of owning a sink of its own.
#
# Structured rather than pre-formatted, because the pane filters by level: a list of
# strings can only be filtered by looking for the word WARNING inside one, which is both
# slow and wrong the moment a message contains it.
TAIL: deque[Entry] = deque(maxlen=500)

# loguru's own numbering, so a comparison here means what it means to a sink.
LEVEL_NO = {"DEBUG": 10, "INFO": 20, "SUCCESS": 25, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}
# What the TUI offers. SUCCESS and CRITICAL are real levels but not useful thresholds —
# nobody wants "everything at SUCCESS and above".
PANE_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")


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


def silence_until_configured() -> None:
    """Take loguru's own stderr sink away, before anything can write to it.

    loguru adds one at import, at DEBUG, and `setup` removes it as its first act — which
    covers every run that reaches `setup` and no others. `--version` answers and exits from
    the callback before it, and the entry point's `finally` then logs the run's timing:
    that line arrived on somebody's terminal in loguru's format, under a command with no
    `-v` on it at all.
    """
    logger.remove()


def console_level(verbose: int) -> str | None:
    """The console sink's floor for a `-v` count — or `None` for no console sink at all.

    One function, so the ladder is read the same way by the sink, by the `--help` text that
    describes it and by the tests that pin it. A count past the top clamps to `TRACE`
    rather than falling off it: `-vvvvvv` is somebody leaning on a key and meaning
    "everything", not asking for an IndexError.
    """
    if verbose <= 0:
        return None
    return LEVELS[min(verbose - 1, len(LEVELS) - 1)]


def setup(verbose: int = 0, quiet: bool = False, log_file: Path | None = None) -> Path:
    """Configure sinks. Returns the path of the always-on rotating log file."""
    logger.remove()

    fmt = (
        "<dim>{time:HH:mm:ss.SSS}</dim> <level>{level: <5}</level> "
        "<dim>{extra[mod]: <14}</dim> {message}"
    )
    logger.configure(extra={"mod": "-"})

    level = console_level(verbose)
    if not quiet and level is not None:
        logger.add(
            sys.stderr,
            level=level,
            format=fmt,
            colorize=True,
            filter=_scrub,
            backtrace=verbose >= TRACEBACK_AT,
            diagnose=False,
        )

    target = log_path()
    logger.add(
        target,
        level="DEBUG",
        format=FILE_FORMAT,
        rotation="10 MB",
        retention=5,
        filter=_scrub_and_tail,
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
    """loguru filter, abused as a mutation hook: rewrite the message in place, then let it
    through. Idempotent, which matters — every sink runs its own filter over the same
    record, so this runs more than once per line."""
    record["message"] = redact(record["message"])
    return True


def _scrub_and_tail(record) -> bool:
    """The file sink's filter: scrub, and keep a copy for the TUI's log viewer.

    Tailing belongs to exactly one sink, and it has to be this one. It was on the shared
    filter, which runs once per sink — so anything at WARNING or above passed both the
    console and the file filter and was appended to the buffer twice, while DEBUG lines
    appeared once. This sink is unconditional and always at DEBUG, so hanging the buffer
    off it captures every record exactly once.
    """
    _scrub(record)
    TAIL.append(Entry(
        time=f"{record['time']:%H:%M:%S}",
        level=record["level"].name,
        mod=str(record["extra"].get("mod", "-")),
        message=record["message"],
    ))
    return True


def tail(level: str = "DEBUG") -> list[Entry]:
    """Buffered records at or above ``level``, oldest first."""
    floor = LEVEL_NO.get(level, 0)
    return [e for e in TAIL if LEVEL_NO.get(e.level, 0) >= floor]


def mod(name: str):
    """Module-tagged logger: ``mod("sync.lease").info(...)``."""
    return logger.bind(mod=name)


def handoff() -> None:
    """Close the sinks now, because this process is about to stop being this process.

    The always-on file sink is added with ``enqueue=True``: loguru hands each record to a
    background writer thread through a `multiprocessing.SimpleQueue`, which on POSIX costs
    eight named semaphores and a resource-tracker child process. Both are cleaned up by
    the interpreter on the way out — an atexit hook drains the queue, and multiprocessing's
    finalizers unlink the semaphores.

    `vm ssh` and `host ssh` never reach the way out. They call `os.execvp`, which replaces
    the process image outright: no atexit, no finalizers, no writer thread. Two things
    followed from that, and only the first was reported. The resource tracker saw its pipe
    close with eight names still registered and printed a `UserWarning` about leaked
    semaphores over the top of the ssh session that was starting. And every record still in
    the queue — including the one saying which object was resolved and where the session was
    being sent — died with the thread, so the log of the run that led to the hand-off ended
    several lines early, every time.

    Removing the handlers fixes both: loguru joins the writer thread, which drains the
    queue, then closes it; the queue, its event and its lock become unreachable and their
    finalizers unlink the semaphores and unregister them from the tracker. Refcounting does
    that the moment the handler goes, so the explicit collection is insurance against a
    cycle rather than the mechanism — and it costs nothing on a process this close to being
    replaced.

    Call it immediately before the exec, not earlier: after this, nothing is logged.
    """
    import gc

    logger.remove()
    gc.collect()


def absent(where: str, exc: BaseException) -> None:
    """A page section that could not be read, recorded where it can be found later.

    Both surfaces build their pages section by section, and a section that raises is
    dropped so the rest of the page still draws — which is right, and leaves a page that
    is indistinguishable from an object with nothing to say. There was no trace of it at
    any level, so the log viewer and `--log-file`, which exist for exactly this question,
    could not answer it.

    DEBUG, because it is not a failure of the command: the page was produced. It is the
    line that turns "why is there no evacuation section on this host" from a mystery into
    a fault message.
    """
    from .errors import fault_text

    logger.bind(mod="page").debug(f"{where} unavailable: {fault_text(exc)}")


@contextmanager
def quiet():
    """Silence this package's logging for the length of the block.

    For work that runs a page builder for something other than its output — naming the
    sections a page can draw, at startup, before anybody has asked for anything. The
    builders record every section they could not read, which is exactly right when a
    reader is waiting for that page and is twelve lines of noise on stderr when nothing is
    being drawn at all.
    """
    logger.disable("zcli_vsphere")
    try:
        yield
    finally:
        logger.enable("zcli_vsphere")
