"""Which palette this run should use, and how that is worked out.

Three inputs, in order: what the operator typed (`--theme`), what they saved (F10), and
what the terminal says about itself. The last one is the interesting one.

**Asking the terminal.** A terminal will tell you its background colour if you ask:
`ESC ] 11 ; ? BEL` and it answers `ESC ] 11 ; rgb:eeee/f1f1/f5f5 ESC \\`. This is the only
method that works *over ssh*, because the reply comes from the terminal emulator on the
machine the operator is sitting at rather than from the host the tool is running on —
which is exactly the case a light-theme user on a remote box is in, and exactly the case
every environment variable gets wrong.

It is a query with a reply, so it needs the terminal in raw mode for a moment and a
timeout for the terminals that do not answer at all. Both are handled here, and every
failure path ends in "assume dark": a probe that hangs, a terminal that says nothing, no
tty at all, a platform without termios. The one thing this must never do is delay a
command that had a perfectly good answer without asking.
"""

from __future__ import annotations

import os
import re

from .log import mod

log = mod("palette")

# Long enough for a terminal on the other end of an ssh session to answer, short enough
# that a terminal which never will is not worth noticing. Measured against a local
# terminal answering in about a millisecond.
TIMEOUT = 0.12

_REPLY = re.compile(r"rgb:([0-9a-fA-F]+)/([0-9a-fA-F]+)/([0-9a-fA-F]+)")


def _channel(value: str) -> int:
    """`ffff` → 255. Terminals answer in 1, 2 or 4 hex digits per channel."""
    scale = 16 ** len(value) - 1
    return round(int(value, 16) / scale * 255)


def _is_light(red: int, green: int, blue: int) -> bool:
    """Whether text on this background should be dark.

    Perceived luminance rather than the mean: a saturated blue at the same average is a
    dark background and a pale yellow is a light one, and the eye is not confused about
    which.
    """
    return (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255 > 0.5


def from_colorfgbg() -> str | None:
    """`COLORFGBG=15;0` → dark. What rxvt and a few others export.

    The second field is the background as an ANSI colour index: 0–6 and 8 are the dark
    ones, 7 and 9–15 the light ones. Read only when the terminal did not answer, because
    it is set by the shell and survives an ssh hop into a terminal that looks nothing like
    it.
    """
    raw = os.environ.get("COLORFGBG", "")
    if ";" not in raw:
        return None
    background = raw.rsplit(";", 1)[-1].strip()
    if not background.isdigit():
        return None
    index = int(background)
    return "light" if index == 7 or index >= 9 else "dark"


def query_terminal(timeout: float = TIMEOUT) -> str | None:
    """Ask the terminal for its background colour. `None` if it will not say.

    Opens the controlling terminal directly rather than using stdin/stdout: a run whose
    output is piped into `less` still has a terminal, and the question is about that
    terminal rather than about where the answer is going.
    """
    try:
        import select
        import termios
        import tty
    except ImportError:  # pragma: no cover - Windows, which has no termios
        return None

    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return None

    try:
        saved = termios.tcgetattr(fd)
    except termios.error:
        os.close(fd)
        return None

    try:
        tty.setraw(fd)
        os.write(fd, b"\x1b]11;?\x07")
        found = b""
        # Read what arrives until the reply terminates or the terminal has had its chance.
        # A terminal that answers does so in one burst; the loop is for the one that
        # answers in two.
        while select.select([fd], [], [], timeout)[0]:
            chunk = os.read(fd, 64)
            if not chunk:
                break
            found += chunk
            if b"\x07" in found or b"\x1b\\" in found:
                break
    except OSError:
        return None
    finally:
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)
        finally:
            os.close(fd)

    match = _REPLY.search(found.decode("ascii", "ignore"))
    if not match:
        return None
    red, green, blue = (_channel(part) for part in match.groups())
    answer = "light" if _is_light(red, green, blue) else "dark"
    log.debug(f"terminal background rgb({red},{green},{blue}) — {answer}")
    return answer


def detect() -> str:
    """The terminal's own answer, or the best guess available. Never raises."""
    try:
        return query_terminal() or from_colorfgbg() or "dark"
    except Exception as exc:  # noqa: BLE001 - a palette is not worth failing a command for
        log.debug(f"could not detect the terminal background: {exc}")
        return "dark"


def resolve(asked: str | None, saved: str | None = None) -> str:
    """Which palette to use: what was typed, then what was saved, then the terminal.

    `auto` in either of the first two means "ask the terminal", which is the default —
    somebody who has never opened F10 gets the right one on a light terminal without
    knowing there is a setting.
    """
    # A flag that was typed wins outright, including `--theme auto`: somebody who typed
    # the word `auto` is asking for the terminal to be consulted *now*, not for whatever
    # they saved in F10 six months ago.
    if asked in ("dark", "light"):
        return asked
    if asked != "auto" and saved in ("dark", "light"):
        return saved
    return detect()


def apply(asked: str | None = None, saved: str | None = None) -> str:
    """Resolve and switch. Returns the palette that is now in force."""
    from . import render, theme

    chosen = resolve(asked, saved)
    if chosen != theme.active():
        theme.use(chosen)
        # The console holds the Rich theme it was built with, so it has to go: a listing
        # printed through a console built before the switch is a listing in the other
        # palette.
        render.forget_console()
    return chosen
