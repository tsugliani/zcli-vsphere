"""The one place colours and glyphs are defined.

Two palettes, one set of roles. The dark one is the tool's own, grounded in the ESXi
direct console: cool blue-grey ground, signal amber for anything the operator acts on, and
semantic health colours kept deliberately separate from that amber. The light one is that
same theme for a light terminal — the same hues, the same distances, the same decisions —
rather than somebody else's palette borrowed for the occasion. Catppuccin Latte was tried
first and dropped: it is a fine palette and it is not this one, and a light theme that
disagrees with the dark theme about what green means is two themes.

**Roles, not colours.** Nothing outside this module should know that "ok" is `#61BC8D`;
it asks for `theme.GREEN` — or better, for `state_colour(...)` — and gets whichever
palette is in force. Switching is `use("light")`, which rewrites the module's own globals
and rebuilds everything derived from them, so a call site that reads `theme.MUTED` at draw
time follows without knowing there are two of anything.

**Contrast is a requirement, not an aesthetic**, and so is not having too much of it.
Every text role clears 4:1 against the ground it is drawn on — the floor the dark palette
already held — and the signal colours are deliberately held in one band near 5:1 rather
than spread from 4 to 12 as the dark ones are. On a dark ground a bright colour glows; on
a light one it glares, and a palette where every colour is at maximum contrast is a
palette nobody can read for an hour. A test measures all of them and fails on a
regression, because a colour that is merely *nearly* readable is the kind of thing that
ships.
"""

from __future__ import annotations

from rich.box import Box
from rich.theme import Theme

# ── Palettes ─────────────────────────────────────────────────────────────────
# The roles, and what each one is for:
#
#   BAR     the deepest chrome — status bars, and the text colour laid *over* an accent
#   PANEL   what the body is painted on, and what a picture of either surface sits on
#   LINE    rules, borders and the empty half of a usage bar
#   INK     primary text
#   MUTED   secondary text: labels, units, anything read after the value beside it
#   AMBER   the accent: keys, selection, values you set
#   GREEN   ok, powered on              ORANGE  warning, degraded
#   RED     critical, failed            BLUE    informational, tags, build numbers
#   CYAN    section headings, type tags VIOLET  a fourth categorical hue, and versions
#   TEAL, ROSE, PEACH, MAC, IP          the remaining categorical hues
#   DEEP_RED  further behind than RED: older rather than louder
#
# Both dicts carry the same keys — a test asserts it, because a role missing from one
# palette is an AttributeError on somebody's terminal and nowhere else.

_DARK = {
    "BAR": "#10141B",
    "PANEL": "#171C24",
    "LINE": "#2B333F",
    "INK": "#CED6E0",
    "MUTED": "#737E8C",
    "AMBER": "#F0C24B",
    "GREEN": "#61BC8D",
    "ORANGE": "#E0904F",
    "PEACH": "#F0BE9A",
    "RED": "#E4695E",
    "BLUE": "#6EA9DC",
    "CYAN": "#5FB6B6",
    "VIOLET": "#A98CD8",
    "SHIELD": "#C792EA",   # protected objects — a reserved purple, brighter than VIOLET
    "TEAL": "#4FB39A",
    "ROSE": "#D98CA6",
    "MAC": "#8FA3C4",
    "IP": "#7FC6E8",
    "DEEP_RED": "#A2352E",
    # The grounds between the body and the rule: a hovered row, a selected one, the
    # selection itself, and the two heavier borders. Written out rather than mixed from
    # PANEL and LINE because these are what every committed screenshot is drawn on and a
    # derivation that lands three units away is a re-baseline of seventy-five pictures for
    # nothing. The light palette's are the same relationships, measured against its ground.
    "RAISED": "#1E242E",
    "SELECTED": "#232B36",
    "ACTIVE": "#253040",
    "RULE": "#39424E",
    "RULE_STRONG": "#4A5462",
    # The one warm ground in the app: a row that is warning you.
    "WARM": "#3A2A18",
}

# Catppuccin Latte. The ground is Latte's own — base, crust, surface1, text, subtext0 —
# and each accent keeps its Latte hue with the lightness taken down to clear 4:1 on base.
# The comment on each line is the Latte colour it comes from and what it measures.
# The same theme, for a light terminal. Not somebody else's palette: this one is the dark
# one's own decisions, mirrored — every role keeps its exact hue and as much of its chroma
# as sRGB will hold, so amber is the same amber and the four categorical hues stay as far
# apart as they were.
#
# What changes is the two things that cannot be mirrored literally. The *ground* is the
# dark ground's hue at the lightness a page can be looked at all day: cool blue-grey, off
# white rather than white, because white is a lamp. And the *spread* is compressed — the
# dark theme runs from 4.1:1 to 11.7:1 against its ground, which on a light background is
# the difference between reading and being shouted at. Every signal colour lands in one
# band around 5:1, close enough that no colour outranks another by force, far enough that
# each is unambiguous. Text is 9:1 rather than the dark theme's 11.7, since black on near
# white is the pairing that actually hurts.
#
# A ground keeps its *distance from the text*, whichever side of the text it is on: the
# status bar is darker than the body in the dark theme and lighter than it here, because
# in both it is the surface furthest from what you are reading.
_LIGHT = {
    "BAR": "#EBF1FA",      # chrome: away from the text, as it is in the dark theme
    "PANEL": "#E3E6EC",    # the ground
    "LINE": "#C3CCDA",     # a rule against it
    "INK": "#333B45",      # 9.1:1 — read all day, short of black on white
    "MUTED": "#606C7C",    # 4.3:1 — the dark theme's muted grey sits at 4.15
    "AMBER": "#7D6000",    # 4.7:1 — the accent. A yellow that reads on white is a gold
    "GREEN": "#006E46",    # 5.1:1
    "ORANGE": "#944E00",   # 5.0:1
    "PEACH": "#8D5A33",    # 4.6:1 — quieter than orange, as it is in the dark theme
    "RED": "#B72926",      # 5.0:1
    "BLUE": "#176298",     # 5.2:1
    "CYAN": "#006C6C",     # 5.0:1
    "VIOLET": "#6F4D9F",   # 5.2:1
    "SHIELD": "#7A3EA8",   # 5.4:1 — protected objects, reserved
    "TEAL": "#006E5A",     # 5.0:1
    "ROSE": "#974665",     # 5.0:1
    "MAC": "#4B5F82",      # 5.2:1
    "IP": "#006587",       # 5.2:1
    "DEEP_RED": "#9B1616",  # further behind than red: duller and further from the ground
    # The grounds between the body and the rule, at the distances the dark palette's have
    # from theirs.
    "RAISED": "#D5DDE9",
    "SELECTED": "#CCD5E2",
    "ACTIVE": "#C3D0E2",
    "RULE": "#B2BCC9",
    "RULE_STRONG": "#9FA9B7",
    "WARM": "#E0CDBA",
}

PALETTES: dict[str, dict[str, str]] = {"dark": _DARK, "light": _LIGHT}

# Filled in by `use()` below, which runs at import. Declared here so a reader sees what
# this module exports and a type checker sees names rather than magic.
BAR = PANEL = LINE = INK = MUTED = AMBER = GREEN = ORANGE = PEACH = RED = ""
BLUE = CYAN = VIOLET = SHIELD = TEAL = ROSE = MAC = IP = DEEP_RED = ""
RAISED = SELECTED = ACTIVE = RULE = RULE_STRONG = WARM = ""
# The semantic roles — what a *kind of thing* is drawn in, as opposed to what a hue is.
# Filled in by `_derive()`; see the block that sets them for what each one is for.
ENV = MOREF = VLAN = PROTOCOL = DEVICE = RATE = AGE = UPDATE = FREE_SPACE = ""
TASK_RUNNING = DATASTORE_NAME = PORTGROUP = PORTGROUP_KIND = PORTGROUP_UPLINK = ""
SEVERITY: dict[str, str] = {}
LOG_LEVEL: dict[str, str] = {}
TASK_STATE: dict[str, str] = {}

_active = "dark"


def active() -> str:
    """Which palette is in force."""
    return _active


def use(name: str) -> str:
    """Switch palettes, and rebuild everything derived from them.

    Everything that reads `theme.X` at draw time follows immediately. Everything that
    *captured* a colour into a table at import time — the Rich theme, the storage parts,
    the service and claim colours, the two gradients — is rebuilt here, because those are
    exactly the places a half-switched palette would hide: a listing in the new colours
    with its bars still in the old ones.
    """
    global _active

    palette = PALETTES.get(name)
    if palette is None:
        raise ValueError(f"no palette named {name!r} — have: {', '.join(PALETTES)}")
    globals().update(palette)
    _active = name
    _derive()
    return name


def _derive() -> None:
    """Rebuild every table that holds a colour rather than reading one.

    Called by `use()`, and once at import. Each of these is a *map from meaning to
    colour* — the Rich theme, the storage parts, the VMkernel services, the storage
    claims, the two gradients — and all of them were literals beside the palette until
    there were two palettes. They are here rather than at their call sites for the reason
    they always were: a colour decided in a render function is a colour the next render
    function decides differently.
    """
    global RICH_THEME, STYLE_HEX, MATCH, VERSION, DISK, SWAP, SNAPSHOT, OTHER
    global STORAGE_PART, GOOD, BAD, WARNING, UNKNOWN, SERVICE_COLOURS, CLAIM_COLOURS
    global _ROTATION, _STOPS, _BEHIND_STOPS, _FREE_STOPS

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

    # What a filter matched. Reversed rather than recoloured: the message column already
    # carries meaning in its colour — red is an error event — and a hit that repainted the
    # text would take that away exactly where the operator is looking hardest. Amber is the
    # accent for values you set, and a filter query is one.
    MATCH = f"{BAR} on {AMBER}"

    # Driver and firmware versions. They were the same muted grey as the labels around
    # them, which is wrong twice over: they are *values*, and they are the values a vendor
    # asks for first when a NIC starts dropping frames or a disk starts logging errors.
    # Violet because every other categorical hue already means something on those rows —
    # amber is vSAN, blue is a datastore, cyan is a protocol, and the MAC has its own.
    VERSION = VIOLET

    # What a VM's space is made of. One colour per part, used wherever a part is named — the
    # maximum's terms, the swap row, the allocation — so the same fact is the same colour
    # everywhere and a sum can be read against the rows above it without a legend.
    DISK, SWAP, SNAPSHOT, OTHER = CYAN, VIOLET, ROSE, MAC
    STORAGE_PART = {"disks": DISK, "snapshots": SNAPSHOT, "swap": SWAP, "other": OTHER}

    # One rule across the whole app: green is good, red is bad, orange is a warning, blue
    # is unknown or merely informational.
    GOOD, BAD, WARNING, UNKNOWN = GREEN, RED, ORANGE, BLUE

    # Distinct hues for VMkernel services, so a glance at a host tells you which port
    # carries what. Known services are pinned; anything new gets a stable colour from its
    # own name rather than an arbitrary one, so it does not change between runs.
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

    # What has claimed a host's storage device, in the colour that thing wears elsewhere in
    # the app. vSAN is amber because the VMkernel tag for vSAN is amber: one subsystem, one
    # colour, wherever it is mentioned. VMFS takes the datastore blue for the same reason —
    # a VMFS partition *is* a datastore — while VMFS-L, which is ESXi's own system partition
    # and not a datastore at all, is deliberately not that blue.
    CLAIM_COLOURS = {
        "vsan": AMBER,
        "vsancache": AMBER,
        "vmfs": BLUE,
        "vmfs5": BLUE,
        "vmfs6": BLUE,
        "vmfs7": BLUE,
        # ESXi's own system partition — the OSDATA volume. Named for what it is rather than
        # for the filesystem it happens to be formatted with, and in the light orange beside
        # the dark one `unmounted` wears: the two are related facts about a disk you did not
        # put there, one harmless and one a warning.
        "esxosdata": PEACH,
        "vffs": TEAL,
        "vfat": MUTED,
        # A partition table nothing has mounted. Orange because this is the one storage tag
        # that is a *warning*: the disk is not free, whatever the mounted-volume list says,
        # and treating it as free is how a detached datastore gets reformatted.
        "unmounted": ORANGE,
        # Nothing on it. Muted, because an empty disk is not news until you are looking for
        # one — and then it is the only thing on the screen you are reading.
        "none": MUTED,
    }

    # ── What a *kind of thing* is drawn in ───────────────────────────────────
    #
    # One name per kind of object or value this app puts on a screen, so a colour is
    # decided once and both surfaces follow. Everything above this block is a *palette*
    # role — what a hue is — and everything in it is a *semantic* role — what a thing is.
    # Changing what colour a moref is, everywhere, on both surfaces, is one line here.
    #
    # It was written after an audit found the same value drawn two ways in fifteen places:
    # a warning orange in the CLI and amber in the TUI, a moref muted in one and cyan in
    # the other, an available update green in three files and orange in two. Each of those
    # was a call site picking a hue rather than naming a thing.
    #
    # A role whose colour is still under discussion says so in its comment. A role that is
    # deliberately the ordinary text colour is `INK` here rather than absent, so that
    # giving it a hue later is one line and not an archaeology exercise.
    global ENV, MOREF, VLAN, PROTOCOL, DEVICE, RATE, AGE, UPDATE, FREE_SPACE
    global TASK_RUNNING, DATASTORE_NAME, PORTGROUP, PORTGROUP_KIND, PORTGROUP_UPLINK
    global SEVERITY, LOG_LEVEL, TASK_STATE

    # An environment: the ENV column, `env list`, the heading over a tree, the name in a
    # fan-out's line. Amber because the palette's word for amber is *values you set*, and
    # `-e` is the flag that sets this one.
    ENV = AMBER
    # A managed object reference. Cyan, the hue this app gives an identity — a type tag, a
    # section heading — because a moref *is* the object's identity, and it is what somebody
    # is looking for when they have gone looking for one. Chosen 2026-08-27, against muted,
    # which is what every CLI surface drew.
    MOREF = CYAN
    # A VLAN id. Violet — `objects.pg_vlan_style` decides the shade for the special cases
    # (a trunk range is blue, none is muted, mixed is orange) and this is the ordinary one.
    VLAN = VIOLET
    # A storage protocol — NFS 4.1, iSCSI, FC. Violet, the hue this app already gives a
    # version: both are *what something is*, read off the thing rather than chosen for it.
    # Chosen 2026-08-27, against cyan, which is what a host's HBA row drew and what the
    # comment above `CLAIM_COLOURS` claims.
    PROTOCOL = VIOLET
    # A device or adapter name: `vmk1`, `vmhba64`, an uplink. It had been `MAC`, which is
    # the colour of a MAC address and nothing else — nine sites had drifted into using MAC
    # as an ad-hoc "network-ish" hue, which weakens the one thing it is pinned to.
    DEVICE = MAC
    # A throughput figure — MB/s on a NIC, on a port, on a lease. Also formerly `MAC`.
    RATE = MAC
    # A timestamp, an age, a "3 days ago". Muted everywhere: it is context for the value
    # beside it, not the value.
    AGE = MUTED
    # An update is available — the `↑` beside a version. Orange: it is not a fault, but it
    # is the one thing in a version column somebody has to do something about, and this
    # app's orange is what says *attention* without saying *broken*. Chosen 2026-08-27,
    # against green, which is what `host list` and the env pane drew.
    UPDATE = ORANGE
    # How much room is left on a datastore, where the figure stands on its own and there is
    # no percentage to colour it by. `free_space()` is what draws it when there is one.
    FREE_SPACE = MUTED
    # A task that is running. **Two answers today**: blue in the CLI, cyan in the TUI.
    # Blue provisionally: blue is what this app uses for what is informational and live.
    TASK_RUNNING = BLUE
    # A datastore's name where it is written out rather than marked with its type icon.
    # Blue, which is the datastore type's own colour — `theme.py` says so twice, "blue is a
    # datastore" and "VMFS takes the datastore blue", and a name in a different hue from
    # its own type marker is the same object twice. Chosen 2026-08-27, against the cyan the
    # pages drew.
    DATASTORE_NAME = BLUE
    # A portgroup's name, and what kind it is. `objects.pg_kind_style` decides the special
    # cases — an uplink group, one nothing can reach.
    PORTGROUP = INK
    PORTGROUP_KIND = CYAN
    PORTGROUP_UPLINK = ORANGE

    # One table for an alarm's severity, one for a log level, one for a task's state.
    # There were three severity tables in three files, disagreeing about two of the four
    # values; a log level was amber where a warning is orange everywhere else.
    SEVERITY = {"red": BAD, "critical": BAD, "yellow": WARNING, "warning": WARNING,
                "green": GOOD, "ok": GOOD, "gray": UNKNOWN, "grey": UNKNOWN,
                "unknown": UNKNOWN}
    LOG_LEVEL = {"CRITICAL": BAD, "ERROR": BAD, "WARNING": WARNING, "SUCCESS": GOOD,
                 "INFO": INK, "DEBUG": MUTED, "TRACE": MUTED}
    TASK_STATE = {"success": GOOD, "error": BAD, "running": TASK_RUNNING,
                  "queued": MUTED}

    # Green until it matters, then amber, orange and red. The stops are where an operator's
    # concern actually changes, not evenly spaced.
    _STOPS = ((0.0, GREEN), (60.0, AMBER), (80.0, ORANGE), (100.0, RED))
    # The same metric read from the other end. `_STOPS` colours how much is *used* and runs
    # green→red as it rises; these colour how much is *left* and run green→red as it falls.
    # One datastore, two figures, and they must never disagree about which end of the ramp
    # it is at — a bar going orange beside a free figure still in green is two answers to
    # one question.
    #
    # Deliberately a shade more cautious than the exact mirror of `_STOPS`, and only here:
    # free space is the number somebody acts on, and it is the one figure in this app where
    # the last twentieth is an incident rather than a data point. The usage ramp is shared
    # with CPU and memory, where 75% is a Tuesday.
    _FREE_STOPS = ((0.0, RED), (5.0, RED), (25.0, ORANGE), (50.0, AMBER), (100.0, GREEN))
    # And how far behind a build is: amber at one or two, orange in the middle, and a red
    # darker than "failed" at the far end, which reads as older rather than as broken.
    _BEHIND_STOPS = ((1.0, AMBER), (6.0, ORANGE), (10.0, RED), (16.0, DEEP_RED))


def shade(low: str, high: str, ratio: float) -> str:
    """A colour between two roles. `shade(PANEL, LINE, 0.35)` is one step off the body.

    The stylesheet used to hold seven of these as literal hexes — a row hover, a selected
    row, a stronger rule — each picked by eye against the dark background and meaningless
    against a light one. Written as a mix of two roles they follow the palette: a step
    *toward the rule colour* is a step darker on the dark theme and a step lighter on the
    light one, which is what "one step off the body" meant in the first place. Two of the
    seven turned out to be `#1E242E` and `#1E242D`, which is the drift this prevents.
    """
    return _mix(low, high, ratio)


def role(name: str | None) -> str:
    """A role *name* — "AMBER", "MUTED" — as the hex it currently means.

    For the tables that map something to a colour and are built once, at import: the log
    viewer's levels, an alarm's severities, a task's states, a storage policy's terms. A
    hex written into one of those is read before anybody has chosen a palette, and stays
    the colour it was — nineteen of them did, and they all belonged to the dark theme.
    A literal hex passes through, so a caller with a gradient colour is not forced to
    invent a role for it.
    """
    if name and name.startswith("#"):
        return name
    return globals().get(name or "", "") or INK


def css_tokens() -> dict[str, str]:
    """The palette as Textual CSS variables, for `App.get_css_variables`.

    Named `zc-` so nothing here can collide with Textual's own design tokens, which the
    app also uses and which have their own meanings.
    """
    return {f"zc-{role.lower().replace('_', '-')}": value
            for role, value in PALETTES[_active].items()}


# ── Glyphs ───────────────────────────────────────────────────────────────────
# Deliberately restricted to glyphs that render at exactly one cell in a terminal
# monospace font. Anything wider breaks every box drawing in the app.
ON = "●"
OFF = "○"
PARTIAL = "◐"
OK = "✓"
FAIL = "✗"
# The mark inside a box you can change: `[x]` / `[ ]`. Deliberately not `✓` — the tick is
# this app's word for *a thing that happened and went well*, and it is on task rows, health
# lines and acknowledged alarms. A checkbox is a decision nobody has acted on yet, so it
# gets a mark of its own and every box in the app draws the same one.
CHECK = "x"
WARN = "⚠"
# The shield of a protected object — see design/cli.md §zcli_shield. A Nerd Font glyph, so a
# renderer swaps it for a text tag under `--no-icons`, the way the type markers are swapped.
SHIELD_GLYPH = ""  # nf-fa-shield
CURSOR = "▸"
OPEN = "▾"
CLOSED = "▸"
DASH = "—"
# A newer build exists. Deliberately not a coloured dot: an update is a direction, and
# type or state is never conveyed by colour alone anywhere else in this app either.
UP = "↑"
# A task that is still going. A grey dot said "nothing to report", which is the opposite
# of what a running task is — it is the row you are watching, and it is the only one on the
# listing whose answer has not arrived yet.
RUNNING = "▶"
BAR_FULL = "█"
BAR_EMPTY = "░"


def human_duration(seconds: float | None) -> str:
    """`4s`, `1m 12s`, `2h 05m`, `3d 04h` — the shape that reads at a glance.

    Two units, never three: `1h 02m 33s` is a number nobody parses in a table column, and
    the third unit is always the one that does not matter. Under a minute keeps its
    seconds, because a task that took four seconds and one that took forty are different
    events and `0m` would say neither.
    """
    if seconds is None:
        return ""
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02d}s"
    if seconds < 86400:
        return f"{seconds // 3600}h {(seconds % 3600) // 60:02d}m"
    return f"{seconds // 86400}d {(seconds % 86400) // 3600:02d}h"


def elide_left(text: str, width: int) -> str:
    """Cut from the *front* with a marker: `…/kubelet/plugins/kubernetes.io/csi`.

    For values whose end is the part that identifies them — a mount path, a datastore file,
    an inventory path. Eleven Kubernetes mounts cut from the right are eleven rows reading
    `/var/lib/kubelet/plugin`, which is a column of one repeated value where the reader
    needed eleven different ones.
    """
    text = str(text)
    return text if len(text) <= width else "…" + text[-(max(1, width - 1)):]


def elide(text: str, width: int) -> str:
    """Cut to ``width`` with a marker, for the hand-drawn columns only.

    Nothing in a widget should call this: a DataTable clips its own cells to the column
    width, and a scrolling pane can simply be wider. It exists for the blocks that are one
    ``Static`` drawing several columns itself, where a long value in the first column would
    push every value after it out of alignment — there is no component to manage that, so
    the block manages it, and says so with a marker rather than pretending the value ended
    where it was cut.
    """
    text = str(text)
    return text if len(text) <= width else text[: max(1, width - 1)] + "…"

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


def snapshot_age_colour(days: float) -> str:
    """A snapshot is a debt: a week is a note, three months is a problem.

    One ramp. The CLI listing had 7/90, the report 15/30/90 and the VM page its own copy
    of 7/90 inline — three answers to how old is too old, on one surface pair that is
    meant to agree.
    """
    if days > 90:
        return BAD
    if days > 7:
        return WARNING
    return MUTED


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
        return WARNING
    return UNKNOWN


# Distinct hues for VMkernel services, so a glance at a host tells you which port carries
# what. Known services are pinned; anything new gets a stable colour from its own name
# rather than an arbitrary one, so it does not change between runs.
# What has claimed a host's storage device, in the colour that thing wears elsewhere in
# the app. vSAN is amber because the VMkernel tag for vSAN is amber: one subsystem, one
# colour, wherever it is mentioned. VMFS takes the datastore blue for the same reason — a
# VMFS partition *is* a datastore — while VMFS-L, which is ESXi's own system partition and
# not a datastore at all, is deliberately not that blue.
#
# Beside SERVICE_COLOURS rather than in the view that draws it: the two tables answer the
# same question about two different columns, and a colour decided in a render function is
# a colour the next render function will decide differently.
def claim_colour(name: str) -> str:
    """The colour for a storage-device tag. Unknown claims get a stable hue, as services do."""
    key = name.strip().lower().replace("-", "").replace(" ", "")
    if key in CLAIM_COLOURS:
        return CLAIM_COLOURS[key]
    return _ROTATION[sum(ord(c) for c in key) % len(_ROTATION)]


def service_colour(name: str) -> str:
    key = name.strip().lower().replace("_", "")
    if key in SERVICE_COLOURS:
        return SERVICE_COLOURS[key]
    # Stable across runs: the same unknown service always gets the same colour.
    return _ROTATION[sum(ord(c) for c in key) % len(_ROTATION)]


# ── usage gradient ───────────────────────────────────────────────────────────
# Green until it matters, then amber, orange and red. The stops are where an operator's
# concern actually changes, not evenly spaced.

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


def free_space(free_pct: float | None) -> str:
    """A colour for how much room is *left*, from `_FREE_STOPS`.

    Asked for, and right: the muted grey this used to be says nothing, and the flat green
    it was before that said "good" about a share with two gigabytes on it. What an operator
    wants from this figure is the same thing they want from the bar beside it — how worried
    to be — and a number carrying its own answer is one less thing to read across for.

    Green at 100, amber around half, orange from a quarter down, red at the last twentieth,
    interpolated rather than bucketed: 26% and 24% are not different things and a hard jump
    at the boundary implies they are.

    `None` when nothing knows the percentage — a free figure with no capacity beside it —
    and then it is the muted grey of `FREE_SPACE`, which claims nothing.
    """
    if free_pct is None:
        return FREE_SPACE
    pct = max(0.0, min(100.0, float(free_pct)))
    for (low_pct, low_hex), (high_pct, high_hex) in zip(_FREE_STOPS, _FREE_STOPS[1:],
                                                        strict=False):
        if pct <= high_pct:
            span = high_pct - low_pct
            return _mix(low_hex, high_hex, (pct - low_pct) / span if span else 0.0)
    return GREEN


# ── how far behind ───────────────────────────────────────────────────────────
# A count of releases, not a percentage, so it needs its own scale: one behind is a patch
# somebody has not got to yet, and thirteen is an estate nobody is looking after. Amber at
# the near end, orange in the middle, and darker than the palette's red at the far one —
# a red darker than "failed" reads as older rather than as broken, which is the difference
# being drawn. Written as a gradient rather than three buckets for the same reason the
# usage one is: five and six are not different things.

def behind_colour(count: float) -> str:
    """A colour for "n releases behind". Amber near, deep red far."""
    count = max(1.0, float(count))
    for (low, low_hex), (high, high_hex) in zip(_BEHIND_STOPS, _BEHIND_STOPS[1:],
                                                strict=False):
        if count <= high:
            span = high - low
            return _mix(low_hex, high_hex, (count - low) / span if span else 0.0)
    return DEEP_RED


# Eighth-blocks, for bars where the interesting values sit in a narrow band. A 0-100%
# bar spends most of its width on range nobody is using: every vSAN disk group on a
# healthy cluster lands between 16% and 35%, which at ten cells is two or three blocks
# for all of them.
EIGHTHS = "▏▎▍▌▋▊▉"

def bar_text(pct: float, width: int, colour: str, track: str | None = None):
    """A bar drawn with a solid track instead of a dotted one.

    The eighth-block characters only paint part of their cell; whatever is behind shows
    through the rest. Over the terminal background that reads as a black notch cut into
    the bar — so the track is a real background colour, and the partial cell carries it
    too. Returns a Rich Text so the fill and the track can differ.
    """
    from rich.text import Text as _Text

    # Resolved here rather than in the signature: a default argument is evaluated once, at
    # import, which under two palettes means every bar in the light theme keeps the dark
    # one's track.
    track = track or LINE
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


def bar_pct(pct: float, width: int) -> str:
    """A bar and its figure, with the gap between them guaranteed.

    Four cells for the number, not three. Three is enough for the digits and nothing else,
    so at 100% the figure ran straight into the bar — `████████100%` — and the one reading
    that fixed widths always get wrong is the one at the top of the range. Written here
    because this was being formatted three different ways at sixteen call sites, and only
    one of the three was wrong: the difference is a single space nobody would notice
    reviewing it.
    """
    return f"{bar(pct, width)}{pct:>4.0f}%"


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
    # Read directly: `Settings` declares both of these with defaults, and a `getattr`
    # default here is a second one that will disagree with the first the day either
    # changes. `settings is None` is the real case — a caller that has none — and that is
    # what the branch is for.
    wanted = available
    if settings is not None and not settings.auto_bars:
        wanted = settings.bar_width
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


def svg_theme():
    """This palette as a Rich terminal theme, for `--svg`.

    An exported picture used to come out on Rich's own grey — a different background,
    different reds and a different green from everything the tool draws — so a CLI capture
    beside a TUI capture read as two different programs. The terminal in the picture is
    the terminal this tool paints.
    """
    from rich.terminal_theme import TerminalTheme

    def rgb(value: str) -> tuple[int, int, int]:
        value = value.lstrip("#")
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]

    # The eight ANSI slots, in their conventional order, filled from the palette this app
    # already uses — so a red in a picture is the red on the screen.
    normal = [rgb(c) for c in (BAR, RED, GREEN, AMBER, BLUE, VIOLET, CYAN, INK)]
    bright = [rgb(c) for c in (MUTED, RED, GREEN, AMBER, BLUE, VIOLET, TEAL, "#FFFFFF")]
    return TerminalTheme(rgb(PANEL), rgb(INK), normal, bright)



# The dark palette is the default: it is what every committed picture is drawn in, and a
# run that never asks for a theme should look like every one before it.
use("dark")
