"""The one place colours and glyphs are defined.

These hex values are lifted verbatim from docs/index.html so the CLI, the TUI and the
documentation cannot drift apart. The palette is grounded in the ESXi direct console:
cool blue-grey ground, signal amber for anything the operator acts on, and semantic
health colours kept deliberately separate from that amber.
"""

from __future__ import annotations

from rich.box import Box
from rich.theme import Theme

# ── Palette ──────────────────────────────────────────────────────────────────

BAR = "#10141B"
LINE = "#2B333F"
INK = "#CED6E0"
MUTED = "#737E8C"

AMBER = "#F0C24B"  # accent: keys, selection, values you set
GREEN = "#61BC8D"  # ok / powered on
ORANGE = "#E0904F"  # warning / degraded
RED = "#E4695E"  # critical / failed
BLUE = "#6EA9DC"  # informational / tags
CYAN = "#5FB6B6"  # section headings, type tags
VIOLET = "#A98CD8"  # a fourth categorical hue, for service tags
TEAL = "#4FB39A"
ROSE = "#D98CA6"

# Data types that recur everywhere and benefit from being recognisable at a glance.
MAC = "#8FA3C4"  # hardware addresses: cool, quiet, clearly not a hostname
IP = "#7FC6E8"  # addresses you might type into a browser or ssh

RICH_THEME = Theme(
    {
        "ink": INK,
        "muted": MUTED,
        "accent": AMBER,
        "ok": GREEN,
        "warn": ORANGE,
        "crit": RED,
        "info": BLUE,
        "head": CYAN,
        "sect": f"bold {CYAN}",
        "key": AMBER,
        "val": AMBER,
        "line": LINE,
        "sel": f"on {LINE}",
        "inv": f"bold {BAR} on {AMBER}",
        # table chrome
        "table.header": f"{MUTED}",
        "table.border": LINE,
    }
)

# ── Glyphs ───────────────────────────────────────────────────────────────────
# Deliberately restricted to glyphs that render at exactly one cell in a terminal
# monospace font. Anything wider breaks every box drawing in the app.
ON = "●"
OFF = "○"
PARTIAL = "◐"
OK = "✓"
FAIL = "✗"
WARN = "⚠"
CURSOR = "▸"
OPEN = "▾"
CLOSED = "▸"
DASH = "—"
BAR_FULL = "█"
BAR_EMPTY = "░"
SPINNER = "⠿"

# ── Boxes ────────────────────────────────────────────────────────────────────
# Rich's SQUARE box draws a full grid; the documented look is a plain outline with a
# left-aligned title, so heavy internal dividers are stripped out.
ROUNDED_OUTLINE = Box(
    "╭─┬╮\n"
    "│ ││\n"
    "├─┼┤\n"
    "│ ││\n"
    "├─┼┤\n"
    "├─┼┤\n"
    "│ ││\n"
    "╰─┴╯\n"
)


# Rich resolves style *names* through a Theme; Textual's console has no such theme, so
# the TUI needs the literal colour. Descriptors return names, this maps them.
STYLE_HEX = {
    "ok": GREEN,
    "warn": ORANGE,
    "crit": RED,
    "muted": MUTED,
    "info": BLUE,
    "head": CYAN,
    "accent": AMBER,
    "ink": INK,
}


def hexed(name: str | None) -> str:
    """Style name -> hex, for anywhere Rich's theme is not available.

    A literal hex passes straight through, which lets a column's style function return a
    gradient colour rather than being limited to the named buckets.
    """
    if name and name.startswith("#"):
        return name
    return STYLE_HEX.get(name or "", INK)


# ── semantic colour, applied everywhere ──────────────────────────────────────
# One rule across the whole app: green is good, red is bad, orange is a warning,
# blue is unknown or merely informational. Anything that reports a state routes
# through here so the same word never appears in two different colours.
GOOD = GREEN
BAD = RED
WARN_C = ORANGE
UNKNOWN = BLUE

_GOOD_WORDS = {
    "connected", "ok", "on", "poweredon", "running", "yes", "enabled", "up",
    "normal", "green", "accessible", "current", "true", "available", "mounted",
}
_BAD_WORDS = {
    "disconnected", "notresponding", "error", "failed", "red", "inaccessible",
    "unsupported", "blacklisted", "down", "false", "critical",
}
_WARN_WORDS = {
    "maintenance", "inmaintenancemode", "partial", "degraded", "yellow", "warning",
    "outdated", "needupgrade", "suspended", "stale",
}


def state_colour(value: object) -> str:
    """Colour a state word by meaning rather than by where it happens to appear.

    Callers pass whatever vSphere gave them — ``connected``, ``poweredOn``, ``True`` —
    and get a consistent colour. Anything unrecognised is blue, which reads as
    "informational", not as an alarm.
    """
    if value is None:
        return UNKNOWN
    if isinstance(value, bool):
        return GOOD if value else MUTED
    word = str(value).strip().lower().replace(" ", "").replace("_", "")
    if word in _GOOD_WORDS:
        return GOOD
    if word in _BAD_WORDS:
        return BAD
    if word in _WARN_WORDS:
        return WARN_C
    return UNKNOWN


# Distinct hues for VMkernel services, so a glance at a host tells you which port carries
# what. Known services are pinned; anything new gets a stable colour from its own name
# rather than an arbitrary one, so it does not change between runs.
SERVICE_COLOURS = {
    "management": BLUE,
    "vmotion": CYAN,
    "vsan": AMBER,
    "vsanwitness": AMBER,
    "faulttolerancelogging": ORANGE,
    "vspherereplication": VIOLET,
    "vspherereplicationnfc": VIOLET,
    "vsphereprovisioning": TEAL,
    "vsphereblockmigration": ROSE,
    "nvmetcp": ROSE,
    "nvmerdma": ROSE,
    "ptp": TEAL,
}

_ROTATION = (VIOLET, TEAL, ROSE, CYAN, BLUE, AMBER)


def service_colour(name: str) -> str:
    key = name.strip().lower().replace("_", "")
    if key in SERVICE_COLOURS:
        return SERVICE_COLOURS[key]
    # Stable across runs: the same unknown service always gets the same colour.
    return _ROTATION[sum(ord(c) for c in key) % len(_ROTATION)]


# ── usage gradient ───────────────────────────────────────────────────────────
# Green until it matters, then amber, orange and red. The stops are where an operator's
# concern actually changes, not evenly spaced.
_STOPS = ((0.0, GREEN), (60.0, AMBER), (80.0, ORANGE), (100.0, RED))


def _mix(low: str, high: str, ratio: float) -> str:
    ratio = max(0.0, min(1.0, ratio))
    pairs = [
        (int(low[i : i + 2], 16), int(high[i : i + 2], 16)) for i in (1, 3, 5)
    ]
    return "#" + "".join(f"{round(a + (b - a) * ratio):02x}" for a, b in pairs)


def gradient(pct: float) -> str:
    """A colour for a percentage, interpolated between the stops above.

    A gradient rather than three buckets because 79% and 81% are not meaningfully
    different, and a hard jump at the boundary implies they are.
    """
    pct = max(0.0, min(100.0, float(pct)))
    for (low_pct, low_hex), (high_pct, high_hex) in zip(_STOPS, _STOPS[1:], strict=False):
        if pct <= high_pct:
            span = high_pct - low_pct
            return _mix(low_hex, high_hex, (pct - low_pct) / span if span else 0.0)
    return RED


def usage_style(pct: float) -> str:
    """Colour a usage percentage. The thresholds are the whole point of the bars:
    a nearly-full datastore has to be visible without reading the number."""
    if pct >= 90:
        return "crit"
    if pct >= 75:
        return "warn"
    return "ok"


# Eighth-blocks, for bars where the interesting values sit in a narrow band. A 0-100%
# bar spends most of its width on range nobody is using: every vSAN disk group on a
# healthy cluster lands between 16% and 35%, which at ten cells is two or three blocks
# for all of them.
EIGHTHS = "▏▎▍▌▋▊▉"

def bar_text(pct: float, width: int, colour: str, track: str = LINE):
    """A bar drawn with a solid track instead of a dotted one.

    The eighth-block characters only paint part of their cell; whatever is behind shows
    through the rest. Over the terminal background that reads as a black notch cut into
    the bar — so the track is a real background colour, and the partial cell carries it
    too. Returns a Rich Text so the fill and the track can differ.
    """
    from rich.text import Text as _Text

    pct = max(0.0, min(100.0, float(pct)))
    exact = pct / 100 * width
    whole = int(exact)
    eighths = int(round((exact - whole) * 8))
    if eighths == 8:
        whole, eighths = whole + 1, 0

    out = _Text()
    if whole:
        out.append(BAR_FULL * whole, style=f"{colour} on {track}")
    if eighths and whole < width:
        out.append(EIGHTHS[eighths - 1], style=f"{colour} on {track}")
    remaining = width - len(out.plain)
    if remaining > 0:
        out.append(" " * remaining, style=f"on {track}")
    return out


MARK = "▲"


def scale_lines(width: int, total: float, marks, indent: str = "") -> list:
    """A caret under a bar for each value that matters, with its label below it.

    A bar answers "how full", and that is the wrong question for a thinly-provisioned
    disk: what is written, what the guest was promised and what the datastore would owe if
    every disk filled are three different numbers on one axis. Marking them on the axis
    puts them in proportion, which no column of figures does.

    ``marks`` is ``(value, label, colour)``. Labels are packed greedily onto as few lines
    as fit without touching — at eighty columns three of them rarely share one, and a
    wrapped label reads as a different fact.
    """
    from rich.text import Text as _Text

    if width <= 0 or total <= 0:
        return []

    placed = []
    for value, label, colour in marks:
        # The last cell, not one past it: a value equal to the total marks the bar's end
        # rather than falling off it.
        column = min(width - 1, max(0, int(round(value / total * width))))
        placed.append((column, label, colour))
    placed.sort(key=lambda m: m[0])

    carets = _Text(indent)
    cursor = 0
    for column, _label, colour in placed:
        if column < cursor:
            # Two values close enough to share a cell: one caret carries both, and their
            # labels below say which is which.
            continue
        carets.append(" " * (column - cursor))
        carets.append(MARK, style=colour)
        cursor = column + 1

    lines = [carets]
    remaining = list(placed)
    while remaining:
        line = _Text(indent)
        left = []
        for column, label, colour in remaining:
            # Measured off the line itself rather than tracked alongside it: the first
            # version tracked it and was one cell out, which is how two labels ended up
            # rendered as "46.6 GB written300.0 GB allocated".
            here = len(line.plain) - len(indent)
            if line.plain.strip() and column < here + 1:
                left.append((column, label, colour))
                continue
            line.append(" " * max(0, column - here))
            line.append(label, style=colour)
        lines.append(line)
        remaining = left
    return lines


# A bar is only worth drawing between these bounds. Under six cells an eighth-block is
# most of the fill and the picture stops being readable; past forty it is a ruler, and the
# figure beside it was the answer anyway.
BAR_MIN, BAR_MAX = 6, 40


def bar_cells(available: int, settings: object | None = None) -> int:
    """How many cells a usage bar should get, given the space it has to live in.

    ``available`` is what the caller can actually spend: the measured widget in the TUI,
    the terminal minus the fixed columns in the CLI. Auto-size takes all of it, a fixed
    width takes what it asked for, and both are clamped — including by ``available``, so a
    fixed 40 on an 80-column terminal shrinks instead of overrunning the line.
    """
    wanted = available
    if settings is not None and not getattr(settings, "auto_bars", True):
        wanted = getattr(settings, "bar_width", BAR_MIN)
    return max(BAR_MIN, min(BAR_MAX, wanted, max(available, BAR_MIN)))


def bar(pct: float, width: int = 10) -> str:
    """Fixed-width usage bar. Never rounds up to a filled cell at 0%, because an
    empty resource showing one block reads as 'something is running here'."""
    pct = max(0.0, min(100.0, pct))
    filled = int(pct / 100 * width)
    if pct > 0 and filled == 0:
        filled = 1
    return BAR_FULL * filled + BAR_EMPTY * (width - filled)


def power_glyph(state: str) -> tuple[str, str]:
    """(glyph, style) for a vSphere power state."""
    if state == "poweredOn":
        return ON, "ok"
    if state == "suspended":
        return PARTIAL, "warn"
    return OFF, "muted"
