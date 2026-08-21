"""``tui`` — explicit launcher. A bare ``zcli-vsphere`` does the same thing."""

from __future__ import annotations

import typer


def tui_cmd(
    ctx: typer.Context,
    no_mouse: bool = typer.Option(
        False, "--no-mouse",
        help="Leave the mouse to the terminal: its own selection, scrollback and paste. "
             "The same thing the INPUT section of F10 saves, for one run."),
) -> None:
    """Launch the interactive TUI."""
    from ..tui.app import run
    from . import state_of

    state = state_of(ctx)
    # No "which vCenter" line here: the TUI's own header bar says it on every screen, all
    # the time, and a line printed under a full-screen application is a line nobody sees —
    # it scrolls away the moment the alternate screen opens.
    state._said_where = True
    # `None` rather than `True` when the flag is absent, so the saved setting is what
    # decides: a flag that defaults to "on" would override the operator's own choice every
    # time they launched without it.
    run(state, mouse=False if no_mouse else None)
