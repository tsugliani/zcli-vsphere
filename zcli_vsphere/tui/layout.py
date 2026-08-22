"""The vocabulary a detail page is laid out in: its columns, and its small formatters.

Column widths, the continuation marker, the percentage cell, and the handful of
one-expression helpers that every block uses. It lives in a module of its own because
both halves of the page need it — `detail.py`, which composes the widgets, and
`blocks.py`, which renders the sections — and with it in either of those two the other
one imports it and the two import each other.
"""

from __future__ import annotations

from rich.text import Text

from .. import (
    theme,
)
from .widgets import (
    key_hint,
)

GB = 1024**3
# Column widths for the per-host cluster table: bar, percentage, and for memory the
# absolute GB alongside it.
# What sits beside a bar in a section row and cannot be given to it: the label column, the
# section indent, the percentage, and the figures that follow. Two shapes cover every row
# on these pages — one with trailing figures, one without.
# "  62%  " between a bar and the figures that follow it, and the three cells the section
# renderer puts in front of a full-width row.
PCT_CELL = 7
SECTION_INDENT = 3
# What each kind of storage-policy fact looks like. FTT is the one an operator scans for,
# so it takes the accent; the level it implies sits beside it in the informational hue;
# a rule that trades away a guarantee is warned about rather than listed.
# Role names rather than colours: this is built at import, and the palette is chosen
# after that — `theme.role` resolves them where they are drawn.
POLICY_COLOURS = {"ftt": "AMBER", "raid": "BLUE", "plain": "MUTED", "warn": "ORANGE"}
# The label column _sections gives a row that has one: its floor of fourteen plus the two
# cells of gutter. Sections whose labels run longer measure their own; the utilisation
# blocks that use this one do not.
LABEL = 16
# A row of label · bar · percentage and nothing after it. Both earlier guesses at this
# number were a cell or two short, which is how the bar ended up one cell over the pane.
BARE_RESERVE = SECTION_INDENT + LABEL + len(" 100%")
# Everything in a per-host cell that is not the bar: the percentage and its gutter, plus
# the "123G" a memory cell carries. Column width is one of these plus the bar.
CPU_FIGURES = 6
MEM_FIGURES = 11
NET_COL = 9
# A blank label means "full width, this row does its own alignment" — the topology diagram
# and the attached-VM lists rely on it. A label of one space is the other case: a value
# continued onto another line, which should sit under the value column above it.
CONTINUED = " "
def _pct(part: float, whole: float) -> float:
    return 0.0 if not whole else max(0.0, min(100.0, part / whole * 100))
def _rate(kbps: float) -> str:
    """Throughput in the unit that shows it. A busy-enough guest doing 10 KB/s reads as
    ``0.01 MB/s``, which is indistinguishable from idle at a glance."""
    if kbps >= 1024:
        return f"{kbps / 1024:.2f} MB/s"
    return f"{kbps:.0f} KB/s"
def _bar_cell(pct: float, suffix: str = "", bar_width: int = 6, pad: int = 0,
              colour: str = "") -> Text:
    """A bar and its percentage as a fixed-width table cell, with no label of its own.

    Used where a column header names the metric, so repeating it on every row would be
    thirteen wasted cells per host and one more thing between the eye and the numbers.

    ``colour`` opts out of the usage gradient, for a column where a high number is the
    normal state rather than a warning — consumed memory being the case that matters.
    """
    out = Text()
    # Three digits is all a percentage needs, and the cell it saves becomes the gutter
    # between this column and the next.
    out.append(theme.bar_pct(pct, bar_width), style=colour or theme.gradient(pct))
    if suffix:
        out.append(f" {suffix:>4}", style=theme.MUTED)
    if pad:
        out.append(" " * max(1, pad - out.cell_len))
    return out
def update_rows(update, feed) -> list:
    """The update block, for either page that shows one.

    One renderer for both because it is one question — an operator should not have to
    notice which kind of thing they are looking at to read the answer. It answers that one
    question and stops: which releases, published when, and where to read about them is a
    second subject, and it has a pane of its own now (`x` then `u`).
    """
    from .. import lifecycle

    colour = theme.GREEN if update else theme.MUTED
    out: list = []
    for label, value in lifecycle.lines(update, feed):
        if label == "update" and update:
            line = Text(f"{theme.UP} {value}", style=colour)
            # The hint sits on the row it applies to, and names the two keys that get
            # there: the pane is reached through the actions list like everything else.
            line.append_text(key_hint("x u", "see every release"))
            out.append((label, line, None))
            continue
        out.append((label, value, colour if label in ("update", "released") else None))

    return out
def version_line(version, build, feed, prefix: str = "") -> Text:
    """The version row: what is running, and what that release is called.

    The name goes in parentheses and in the muted grey, because it is a gloss on the build
    number rather than a second fact — `8.0.3 build 24674346` and `vCenter Server 8.0 U3e`
    are one thing said twice, and rendering them at equal weight reads as two.

    One function for both pages. The two rows were assembled separately and would have
    gained the name separately, which is how two pages answering one question drift into
    two answers.
    """
    from .. import lifecycle

    line = Text(f"{prefix}{version}   build {build}".strip(), style=theme.INK)
    named = lifecycle.running(feed, build)
    if named:
        line.append(f"   ({named.name})", style=theme.MUTED)
    return line
def _update_row(row: dict) -> list:
    """The update block under a host's version."""
    from .. import lifecycle

    feed = lifecycle.cached("esxi")
    return update_rows(lifecycle.for_host(feed, row), feed)
def short_host(name: str) -> str:
    """Drop the domain from a hostname — but never from an address.

    Every host in a cluster shares a domain, so it is noise. Splitting on the first dot
    turns 10.0.0.50 into "172", which is how a perfectly good table starts lying.
    """
    first = name.split(".")[0]
    return name if first.isdigit() else first
def _backing_ref(device) -> str:
    """The portgroup a NIC is attached to, whichever backing it uses.

    Standard portgroups name their network; a DVPG carries a port connection with the
    portgroup key. Keying off the name is what breaks on a DVPG called "VM Network".
    """
    backing = getattr(device, "backing", None)
    port = getattr(backing, "port", None)
    if port is not None:
        return getattr(port, "portgroupKey", "") or ""
    network = getattr(backing, "network", None)
    return getattr(network, "_moId", "") if network is not None else ""
