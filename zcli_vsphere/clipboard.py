"""Putting a string on the system clipboard, from either surface.

Two mechanisms, and which one is right depends entirely on where the terminal is.

**Local helpers** — `pbcopy`, `wl-copy`, `xclip` — put text on the clipboard of the
machine the *process* is running on. Sitting at that machine, they are the reliable
answer.

**OSC 52** is an escape sequence written to the terminal, which the terminal emulator
turns into a clipboard write on the machine *it* is running on. Over ssh that is the only
one of the two that is any use: the remote box either has no clipboard helper at all, or —
worse — has `xclip` and an X display, and copies your path to a clipboard on a machine
nobody is looking at. So over ssh this is tried first, and locally it is the fallback for
a machine with no helper installed.

Both are wrapped for the multiplexers, which swallow escape sequences they do not
recognise: tmux needs the sequence inside its own passthrough and its escapes doubled, and
screen needs it split into chunks it will forward.

This never raises and never blocks for long. A clipboard that is not there is a nuisance,
not a failure — the value is printed either way, and the caller says which happened rather
than claiming a copy that did not occur.
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess

from .log import mod

log = mod("clipboard")

# Terminals do not agree on a limit and mostly do not document one; the common ceiling is
# around 100 KB and the common failure is silent truncation, which is worse than a refusal
# because you paste something that looks complete. Anything this big is not something
# anybody meant to paste anyway — the largest thing either surface copies is an object as
# JSON, a few kilobytes.
OSC52_LIMIT = 100_000

# In order: macOS, Wayland, X11 (two of them, because a distribution ships one or the
# other), and Windows. First one present wins.
HELPERS: tuple[tuple[str, ...], ...] = (
    ("pbcopy",),
    ("wl-copy",),
    ("xclip", "-selection", "clipboard"),
    ("xsel", "--clipboard", "--input"),
    ("clip",),
)


def over_ssh() -> bool:
    """Whether this process is running on the far end of an ssh session."""
    return bool(os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"))


def _wrapped(sequence: str) -> str:
    """The escape sequence, wrapped for whichever multiplexer is in the way.

    tmux passes nothing through by default: its own passthrough sequence is required, with
    every escape inside it doubled. screen forwards a DCS string but truncates long ones,
    so the payload goes in chunks it will carry. Outside both, the sequence is itself.
    """
    if os.environ.get("TMUX"):
        return "\x1bPtmux;" + sequence.replace("\x1b", "\x1b\x1b") + "\x1b\\"
    if (os.environ.get("TERM") or "").startswith("screen"):
        chunks = [sequence[at:at + 480] for at in range(0, len(sequence), 480)]
        return "".join(f"\x1bP{chunk}\x1b\\" for chunk in chunks)
    return sequence


def to_terminal(text: str) -> bool:
    """Write `text` to the terminal's clipboard with OSC 52. `False` if it cannot be sent.

    Written to `/dev/tty` rather than to stdout: the sequence is for the terminal, and a
    run whose output is piped into a file or `less` still has one — printing it into the
    pipe would put escape codes in somebody's file and copy nothing.

    There is no reply to read. A terminal that does not support OSC 52, or that has it
    turned off — which is the default in xterm and in tmux — ignores it silently, so a
    `True` from here means "sent", not "pasted". That is the honest limit of the
    mechanism, and it is still the only one that reaches the right machine over ssh.
    """
    if len(text.encode()) > OSC52_LIMIT:
        log.debug(f"{len(text)} characters is past what a terminal will take")
        return False
    payload = base64.b64encode(text.encode()).decode("ascii")
    try:
        handle = os.open("/dev/tty", os.O_WRONLY | os.O_NOCTTY)
    except OSError as exc:
        log.debug(f"no terminal to write to: {exc}")
        return False
    try:
        os.write(handle, _wrapped(f"\x1b]52;c;{payload}\x07").encode("ascii"))
    except OSError as exc:
        log.debug(f"could not write to the terminal: {exc}")
        return False
    finally:
        os.close(handle)
    return True


def _helpers(text: str) -> bool:
    """The local clipboard helpers, first one present wins."""
    for helper in HELPERS:
        found = shutil.which(helper[0])
        if not found:
            continue
        try:
            subprocess.run([found, *helper[1:]], input=text.encode(),
                           check=True, timeout=5)
        except Exception as exc:  # noqa: BLE001 - a clipboard is never worth an exception
            log.debug(f"{helper[0]} refused: {exc!r}")
            continue
        return True
    return False


def copy(text: str) -> bool:
    """Put `text` on the clipboard the operator is sitting in front of.

    Over ssh the terminal is asked first, because a helper on the remote host is either
    absent or pointing at a clipboard on a machine nobody is looking at — and that second
    case is the one worth being careful about, since it *succeeds*, and the operator finds
    out by pasting something else.
    """
    if over_ssh():
        return to_terminal(text) or _helpers(text)
    return _helpers(text) or to_terminal(text)


def available() -> bool:
    """Whether anything can hold a clipboard for us: a local helper, or a terminal."""
    if any(shutil.which(helper[0]) for helper in HELPERS):
        return True
    try:
        os.close(os.open("/dev/tty", os.O_WRONLY | os.O_NOCTTY))
    except OSError:
        return False
    return True


__all__ = ["HELPERS", "available", "copy", "over_ssh", "to_terminal"]
