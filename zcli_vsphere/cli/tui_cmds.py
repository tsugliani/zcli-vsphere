"""``tui`` — explicit launcher. A bare ``zcli-vsphere`` does the same thing."""

from __future__ import annotations

import typer


def tui_cmd(ctx: typer.Context) -> None:
    """Launch the interactive TUI."""
    from ..tui.app import run
    from . import state_of

    run(state_of(ctx))
