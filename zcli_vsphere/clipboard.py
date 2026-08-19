"""Putting a string on the system clipboard, from either surface.

The TUI already had one: Textual's `App.copy_to_clipboard`, which writes an OSC 52 escape
sequence to the terminal — the only mechanism that reaches the clipboard of the machine
you are *sitting at* when the app is running over ssh. The command line had none, because
nothing it printed was worth copying by itself.

Then `vm screenshot` started writing files. What it prints is a path, and a path exists to
be pasted somewhere else — into a ticket, a chat, an image viewer — which meant selecting
it out of a terminal by hand every time.

So: the local clipboard helpers when one is installed, and nothing at all when none is.
This never raises and never blocks for long. A clipboard that is not there is a nuisance,
not a failure — the path is printed either way, and the caller says which happened rather
than claiming a copy that did not occur.
"""

from __future__ import annotations

import shutil
import subprocess

from .log import mod

log = mod("clipboard")

# In order: macOS, Wayland, X11 (two of them, because a distribution ships one or the
# other), and Windows. First one present wins.
HELPERS: tuple[tuple[str, ...], ...] = (
    ("pbcopy",),
    ("wl-copy",),
    ("xclip", "-selection", "clipboard"),
    ("xsel", "--clipboard", "--input"),
    ("clip",),
)


def copy(text: str) -> bool:
    """Put `text` on the clipboard. `False` when there is nowhere to put it."""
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


def available() -> bool:
    """Whether anything on this machine can hold a clipboard for us."""
    return any(shutil.which(helper[0]) for helper in HELPERS)


__all__ = ["HELPERS", "available", "copy"]
