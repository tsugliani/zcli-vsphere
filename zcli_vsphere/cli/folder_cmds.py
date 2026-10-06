"""``folder`` — the inventory folders this tool makes, and the one way to remove them.

`vm deploy` and `template sync` create a folder when the path they are given does not
exist. Nothing here could remove one, so a cancelled deploy left a folder behind and the
only way to clear it was the vSphere client — which is how a lab collects twenty of them.

`rm` is guarded rather than absent, for the same reasons `datastore rm` is: what makes the
operation dangerous is knowable in advance, so it is answered before anything is asked of
vCenter. An empty folder only, never one of vCenter's own four, and a confirmation that
lists every folder a glob matched.
"""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import folders, inventory, objects, render

app = typer.Typer(no_args_is_help=True)

PATH_HELP = "An inventory path, a name or a glob: /dc/vm/lab, lab, '/dc/vm/zcli-*'."


@app.command("list")
def folder_list(
    ctx: typer.Context,
    path: str = typer.Argument(None, help="Only folders under this path."),
    kind: str = typer.Option("vm", "--kind",
                             help="Which tree: vm, host, datastore, network, or all."),
) -> None:
    """The folders in the inventory, with what each one holds.

    Defaults to the `vm` tree, which is the one an operator organises and the only one this
    tool creates folders in. `--kind all` shows the other three as well.
    """
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    rows = folders.under(session, path, kind="" if kind == "all" else kind)

    render.print_list(objects.FOLDER, rows, as_json=state.as_json,
                      moref=state.moref, long=state.long,
                      summary=objects.plural(len(rows), "folder"))


@app.command("create")
def folder_create(
    ctx: typer.Context,
    path: str = typer.Argument(..., help="/DATACENTER/vm/NAME — parents are created too."),
) -> None:
    """Create a folder. Parents are created with it, and doing it twice is not an error."""
    from . import state_of

    state = state_of(ctx)
    session = state.session()

    if state.dry_run:
        plan = {"dry_run": True, "action": "create folder", "path": path}
        if state.as_json:
            render.print_json(plan)
            return
        out = render.console()
        out.print()
        out.print(Padding(Text(f"would create {path}", style="bold"), (0, 0, 1, 2)))
        out.print(Padding(Text("with any parent folders · nothing was changed",
                               style="muted"), (0, 0, 1, 2)))
        return

    existed = folders._folder_at(session, path.rstrip("/")) is not None
    row = folders.create(session, path)

    if state.as_json:
        render.print_json({"path": row.get("path"), "moref": row.get("moref"),
                           "created": not existed})
        return
    out = render.console()
    out.print()
    render.step(out, "already there" if existed else "created", row.get("path", path), "")
    out.print()


@app.command("rm")
def folder_rm(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help=PATH_HELP),
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
) -> None:
    """Remove empty folders. Refuses anything with something in it.

    A folder holding a VM, a template, a vApp or another folder is refused by name — not
    destroyed with its contents, which is what vCenter's own destroy does and does not ask
    about. Move or remove what is inside first.
    """
    from . import state_of
    from .ops_cmds import _confirm

    state = state_of(ctx)
    session = state.session()
    rows = inventory.resolve(session, ref, "f", many=True)

    # Guarded before the confirmation, so a glob that caught something with a VM in it says
    # which folder and what is in it rather than asking about a plan it cannot carry out.
    # The declared list first: a folder the operator protected is refused as itself, not
    # as "not empty".
    from .. import ops

    ops.refuse_protected_rows(rows, "remove")
    for row in rows:
        folders.refuse_unless_removable(session, row)

    if state.dry_run:
        plan = {"dry_run": True, "action": "remove folder",
                "folders": [{"name": row.get("name"), "path": row.get("path"),
                             "moref": row.get("moref")} for row in rows]}
        if state.as_json:
            render.print_json(plan)
            return
        out = render.console()
        out.print()
        out.print(Padding(Text(f"would remove {len(rows)} folder(s)", style="bold"),
                          (0, 0, 1, 2)))
        for row in rows:
            out.print(Padding(Text(row.get("path", "?"), style="ink"), (0, 0, 0, 4)))
        out.print(Padding(Text("all empty · nothing was changed", style="muted"),
                          (1, 0, 1, 2)))
        return

    _confirm(state, f"remove {len(rows)} empty folder(s)", rows,
             detail="the folders themselves only — each one is empty, checked above",
             yes=yes)

    removed = []
    for row in rows:
        folders.destroy(session, row)
        removed.append(row)
    session.invalidate("f")

    if state.as_json:
        render.print_json({"removed": [{"name": row.get("name"), "path": row.get("path")}
                                       for row in removed]})
        return
    out = render.console()
    out.print()
    for row in removed:
        render.step(out, "removed", row.get("path", "?"), "")
    out.print(Padding(Text(f"{len(removed)} folder(s) removed", style="muted"),
                      (1, 0, 1, 2)))
