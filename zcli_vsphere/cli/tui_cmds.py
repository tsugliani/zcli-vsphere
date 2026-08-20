"""``tui`` — explicit launcher. A bare ``zcli-vsphere`` does the same thing."""

from __future__ import annotations

import typer


def tui_cmd(ctx: typer.Context) -> None:
    """Launch the interactive TUI."""
    from ..tui.app import run
    from . import state_of

    state = state_of(ctx)
    # No "which vCenter" line here: the TUI's own header bar says it on every screen, all
    # the time, and a line printed under a full-screen application is a line nobody sees —
    # it scrolls away the moment the alternate screen opens.
    state._said_where = True
    run(state)
