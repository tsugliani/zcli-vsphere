"""The vocabulary a detail page is laid out in: its columns, and its small formatters.

Column widths, the continuation marker, the percentage cell, and the handful of
one-expression helpers that every block uses. It lives in a module of its own because
both halves of the page need it — `detail.py`, which composes the widgets, and
`blocks.py`, which renders the sections — and with it in either of those two the other
one imports it and the two import each other.
"""

from __future__ import annotations

from .. import (
    pageview,
)

GB = 1024**3
# "  62%  " between a bar and the figures that follow it, and the three cells the section
# renderer puts in front of a full-width row. The first comes from `pageview`, which is
# where the listings that budget against it now live.
PCT_CELL = pageview.PCT_CELL
SECTION_INDENT = 3
# The label column _sections gives a row that has one: its floor of fourteen plus the two
# cells of gutter. Sections whose labels run longer measure their own; the utilisation
# blocks that use this one do not.
LABEL = 16
# A row of label · bar · percentage and nothing after it. Both earlier guesses at this
# number were a cell or two short, which is how the bar ended up one cell over the pane.
BARE_RESERVE = SECTION_INDENT + LABEL + len(" 100%")
# A blank label means "full width, this row does its own alignment" — the topology diagram
# and the attached-VM lists rely on it. A label of one space is the other case: a value
# continued onto another line, which should sit under the value column above it.
# Both markers come from `pageview`, which is where the builders that emit them live.
CONTINUED = pageview.CONTINUED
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
