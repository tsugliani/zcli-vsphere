"""``datastore files`` — list a datastore, make a directory, put a file on it.

Three commands under one noun, spelled the way the rest of the tree is: a group is a thing
(`vm net`, `vm disk`, `host service`, `datastore cluster`) and the leaves are what you do to
it. `browse` is a hidden alias of the group, because the vSphere name for this is the
datastore *browser* and that is what an operator will reach for first.

There is no `rm`, and `zcli_vsphere/files.py` says why at length. The short version: a
datastore holds the disks of running VMs, and a delete here would look exactly like the
delete that is safe.
"""

from __future__ import annotations

from pathlib import Path

import typer
from rich.padding import Padding
from rich.progress import BarColumn, Progress, TextColumn
from rich.text import Text

from .. import files, inventory, render, theme
from ..objects import file_size, human_bytes
from .apps import ds_app

files_app = typer.Typer(no_args_is_help=True)
ds_app.add_typer(files_app, name="files",
                 help="Files on a datastore: list, mkdir, upload. No delete — by design.")

PATH_HELP = "NFS-05, NFS-05:/ISOS, or \"[NFS-05] ISOS\" — all three are accepted."

# The kinds worth colouring, and nothing else. A listing of a VM's folder is mostly `disk`,
# `vmx` and `log`, and colouring all three makes the one ISO in it harder to find rather
# than easier. Roles rather than colours: `theme.AMBER` read at import time is the dark
# palette's amber for the life of the process, and a light-theme capture would draw it.
KIND_ROLE = {"folder": "BLUE", "iso": "AMBER", "disk": "INK"}


def _kind_style(kind: str) -> str:
    return getattr(theme, KIND_ROLE.get(kind, "INK"), theme.INK)


def _datastore(state, path: files.DsPath) -> dict:
    """The datastore row a path names, resolved the way every other command resolves one."""
    return inventory.resolve_one(state.session(), path.store, "ds")


def _when(entry: files.Entry) -> str:
    return entry.modified.strftime("%Y-%m-%d %H:%M") if entry.modified else ""


def _size(entry: files.Entry) -> str:
    return "" if entry.is_dir else file_size(entry.size or 0)


def _name_text(entry: files.Entry, *, prefix: str = "") -> Text:
    """The name, with a trailing slash on a directory — the one convention every shell has."""
    line = Text(prefix, style="muted") if prefix else Text()
    line.append(entry.name + ("/" if entry.is_dir else ""), style=_kind_style(entry.kind))
    return line


@files_app.command("list")
def files_list(
    ctx: typer.Context,
    path: str = typer.Argument(..., help=PATH_HELP),
    tree: bool = typer.Option(False, "--tree", help="Everything underneath, as a tree."),
) -> None:
    """What is on a datastore, or in one directory of it.

    `datastore files list NFS-05` is the root; `NFS-05:/ISOS` is a directory. `--tree` walks
    the whole thing, which on a datastore holding VMs is long — that is what the directory
    argument is for.
    """
    from . import state_of

    state = state_of(ctx)
    where = files.DsPath.parse(path)
    row = _datastore(state, where)
    session = state.session()

    if tree:
        walked = files.tree(session, row["obj"], where)
        rows = [entry for _depth, entry in walked]
    else:
        rows = files.browse(session, row["obj"], where)
        walked = [(0, entry) for entry in rows]

    if state.as_json:
        render.print_json([entry.as_json() for entry in rows])
        return

    out = render.console()
    out.print()
    out.print(Padding(Text(where.display, style="head"), (0, 0, 1, 2)))

    if not rows:
        out.print(Padding(Text("empty", style="muted"), (0, 0, 1, 4)))
        return

    prefixes = render.tree_prefixes([depth for depth, _entry in walked]) if tree else \
        [""] * len(walked)
    names = [entry.name + ("/" if entry.is_dir else "") for _depth, entry in walked]
    first = render.tree_column(prefixes, names, minimum=len("NAME"))

    grid = render.grid()
    grid.add_column("NAME", width=first)
    grid.add_column("KIND", width=len("KIND"))
    grid.add_column("SIZE", width=len("SIZE"), justify="right")
    grid.add_column("MODIFIED", width=len("MODIFIED"))
    for prefix, (_depth, entry) in zip(prefixes, walked, strict=True):
        grid.add_row(_name_text(entry, prefix=prefix),
                     Text(entry.kind, style="muted"),
                     Text(_size(entry)),
                     Text(_when(entry), style="muted"))
    out.print(Padding(grid, (0, 0, 0, 2)))

    folders = sum(1 for entry in rows if entry.is_dir)
    items = len(rows) - folders
    summary = Text("  ")
    summary.append(f"{items} file(s)", style="muted")
    if folders:
        summary.append(f" · {folders} folder(s)", style="muted")
    summary.append(f" · {file_size(files.total_size(rows))}", style="muted")
    out.print(Padding(summary, (1, 0, 1, 2)))


@files_app.command("mkdir")
def files_mkdir(
    ctx: typer.Context,
    path: str = typer.Argument(..., help=PATH_HELP),
) -> None:
    """Create a directory on a datastore. Running it twice is not an error.

    Parents are created with it: `NFS-05:/ISOS/linux` is one command, not two.
    """
    from . import state_of

    state = state_of(ctx)
    where = files.DsPath.parse(path)
    row = _datastore(state, where)
    session = state.session()

    if state.dry_run:
        plan = {"dry_run": True, "action": "mkdir", "path": where.display,
                "datastore_path": where.vsphere, "datastore": where.store}
        if state.as_json:
            render.print_json(plan)
            return
        out = render.console()
        out.print()
        out.print(Padding(Text(f"would create {where.display}", style="bold"), (0, 0, 1, 2)))
        out.print(Padding(Text("with any parent directories · nothing was changed",
                               style="muted"), (0, 0, 1, 2)))
        return

    existed = files.exists(session, row["obj"], where)
    files.mkdir(session, row["obj"], where)

    if state.as_json:
        render.print_json({"path": where.display, "datastore_path": where.vsphere,
                           "created": not existed})
        return
    out = render.console()
    out.print()
    render.step(out, "already there" if existed else "created", where.display, "")
    out.print()


@files_app.command("upload")
def files_upload(
    ctx: typer.Context,
    local: Path = typer.Argument(..., help="The local file to send."),
    path: str = typer.Argument(..., help=PATH_HELP + " A directory, or the full target name."),
    force: bool = typer.Option(False, "--force", help="Replace a file that is already there."),
) -> None:
    """Put a local file on a datastore.

    The target may be a directory — the file keeps its own name — or the full path to write,
    which is how a file gets renamed on the way. Overwriting is refused without `--force`,
    because the file being replaced may be the ISO a running VM booted from.
    """
    from . import state_of

    state = state_of(ctx)
    where = files.DsPath.parse(path)
    row = _datastore(state, where)
    session = state.session()
    source = Path(local).expanduser()

    if not source.is_file():
        from ..errors import UsageError

        raise UsageError(f"no such file: {source}")

    if state.dry_run:
        target = where.child(source.name) if not source.name.endswith(where.name) else where
        plan = {"dry_run": True, "action": "upload", "file": str(source),
                "bytes": source.stat().st_size, "path": target.display,
                "datastore_path": target.vsphere, "datastore": target.store}
        if state.as_json:
            render.print_json(plan)
            return
        out = render.console()
        out.print()
        out.print(Padding(Text(f"would upload {source.name}", style="bold"), (0, 0, 1, 2)))
        fields = (("from", str(source)), ("to", target.display),
                  ("size", human_bytes(plan["bytes"])))
        width = render.pad_column([label for label, _ in fields], minimum=6)
        for label, value in fields:
            line = Text("    ")
            line.append(f"{label:<{width}}", style="muted")
            line.append(value, style="ink")
            out.print(line)
        out.print(Padding(Text("nothing was written", style="muted"), (1, 0, 1, 2)))
        return

    out = render.console()
    out.print()
    columns = [
        TextColumn("   [dim]upload    [/dim]"),
        BarColumn(bar_width=28, complete_style=theme.GREEN),
        TextColumn("[bold]{task.percentage:>3.0f}%[/bold]"),
        TextColumn("[dim]{task.fields[note]}[/dim]"),
    ]
    with Progress(*columns, console=out, disable=state.as_json) as bar:
        handle = bar.add_task("x", total=100, note=source.name)

        def update(progress: files.Progress) -> None:
            bar.update(handle, completed=progress.percent,
                       note=f"{source.name}  {human_bytes(progress.sent)}")

        result = files.upload(session, row["obj"], source, where,
                              force=force, on_progress=update)

    landed = result.target or where

    if state.as_json:
        render.print_json({"file": str(source), "bytes": result.sent,
                           "path": landed.display, "datastore_path": landed.vsphere})
        return
    render.step(out, "wrote", landed.display, human_bytes(result.sent))
    out.print(Padding(Text(f"next: zcli-vsphere vm hw iso VM --iso {landed.display}",
                           style="head"), (1, 0, 1, 2)))


def register() -> None:
    """`browse` as a second name for the group, hidden.

    The alias is the vSphere word for this — the API object is a `HostDatastoreBrowser` —
    and it is what somebody who has used the client will type. `files` is the name in the
    help because the group also makes directories and uploads, which no browser does.
    """
    import copy

    for group in list(ds_app.registered_groups):
        if group.name == "files":
            other = copy.copy(group)
            other.name = "browse"
            other.hidden = True
            ds_app.registered_groups.append(other)
            break
