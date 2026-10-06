"""``datastore files`` — list a datastore, make a directory, put a file on it.

Three commands under one noun, spelled the way the rest of the tree is: a group is a thing
(`vm net`, `vm disk`, `host service`, `datastore cluster`) and the leaves are what you do to
it. `browse` is a hidden alias of the group, because the vSphere name for this is the
datastore *browser* and that is what an operator will reach for first.

`rm` is guarded rather than absent — `zcli_vsphere/files.py` sets out the three guards. The
short version: never a datastore's root or a directory vSphere owns, never a registered
VM's home directory, and everything that would go is drawn as a tree above a confirmation
that has to be answered.
"""

from __future__ import annotations

from pathlib import Path

import typer
from rich.padding import Padding
from rich.progress import BarColumn, Progress, TextColumn
from rich.text import Text

from .. import files, inventory, objects, policies, render, theme
from ..objects import file_size, human_bytes
from .apps import ds_app

files_app = typer.Typer(no_args_is_help=True)
ds_app.add_typer(files_app, name="files",
                 help="Files on a datastore: list, mkdir, upload. No delete — by design.")

PATH_HELP = "NFS-05, NFS-05:/ISOS, or \"[NFS-05] ISOS\" — all three are accepted."

# KIND, SIZE and MODIFIED at their widest, plus the gaps and the indent. What is left is
# what the name column may have.
OTHER_COLUMNS = len("folder") + len("1006.9 GB") + len("2026-08-26 14:20") + 10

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
    """The name, with a trailing slash on a directory — the one convention every shell has.

    The *friendly* name where vSAN gives one, because that is the name the VM is called
    everywhere else in this tool. The UUID is not dropped, it moves to its own column, and
    the column this returns into is the one that gives way when the row will not fit.
    """
    line = Text(prefix, style="muted") if prefix else Text()
    line.append(entry.label + ("/" if entry.is_dir else ""), style=_kind_style(entry.kind))
    return line


@files_app.command("list")
def files_list(
    ctx: typer.Context,
    path: str = typer.Argument(..., help=PATH_HELP),
    tree: bool = typer.Option(False, "--tree", help="Everything underneath, as a tree."),
    depth: int = typer.Option(2, "--depth",
                              help="How far --tree goes. 0 is no limit, and can be slow."),
) -> None:
    """What is on a datastore, or in one directory of it.

    `datastore files list NFS-05` is the root; `NFS-05:/ISOS` is a directory. On vSAN a VM's
    folder is named after an object UUID and the name you know is a symlink beside it — both
    are shown, the name first.

    `--tree` walks a level at a time, two deep by default: a datastore holding twenty VMs is
    thousands of files, and the version of this that asked vCenter for the whole subtree in
    one call took minutes and printed nothing while it did.

    On a datastore with storage policies — a vSAN datastore especially — a `POLICY` column
    is joined on last, from SPBM: the policy behind each disk, and each VM home at the root.
    It carries into `--json` as `storage_policy`. Best-effort — a vCenter or account that
    cannot answer SPBM leaves the column off rather than failing the listing.
    """
    from . import state_of

    state = state_of(ctx)
    where = files.DsPath.parse(path)
    row = _datastore(state, where)
    session = state.session()

    unopened: list[files.Entry] = []
    if tree:
        with render.working(f"reading {where.display}", quiet=state.as_json) as say:
            walk = files.tree(session, row["obj"], where, depth=depth,
                              on_progress=lambda folders, found:
                              say(f"reading {where.display} · {folders} folder(s), "
                                  f"{found} entries"))
        walked = walk.rows
        rows = walk.entries
        unopened = walk.unopened
    else:
        with render.working(f"reading {where.display}", quiet=state.as_json):
            rows = files.browse(session, row["obj"], where)
        walked = [(0, entry) for entry in rows]

    # The storage policy behind each file, joined from SPBM — the thing the datastore
    # browser cannot see and the reason to look at a vSAN folder at all. Best-effort: a
    # vCenter without it, or an account without the privilege, leaves the map empty and the
    # column simply does not appear.
    policy_map = policies.for_datastore(session, row["obj"], row["name"])

    def policy_of(entry) -> str:
        return policies.of(policy_map, entry)

    if state.as_json:
        render.print_json([{**entry.as_json(), "storage_policy": policy_of(entry) or None}
                           for entry in rows])
        return

    out = render.console()
    out.print()
    out.print(Padding(Text(where.display, style="head"), (0, 0, 1, 2)))

    if not rows:
        out.print(Padding(Text("empty", style="muted"), (0, 0, 1, 4)))
        return

    prefixes = render.tree_prefixes([depth for depth, _entry in walked]) if tree else \
        [""] * len(walked)
    names = [entry.label + ("/" if entry.is_dir else "") for _depth, entry in walked]
    # Only where there is something to put in it: a VMFS or NFS listing has no friendly
    # names, and an empty column of hyphens is worse than no column.
    renamed = any(entry.friendly and entry.friendly != entry.name for _d, entry in walked)
    # The last column, and only where there is a policy to put in it: a datastore without
    # SPBM, or a folder of files that carry none, gets no empty column of dashes. Capped so
    # a long policy name — `mgmt-domain-cl01 - Optimal Datastore Default Policy - AutoRAID` —
    # does not push the name off the row; the name is the identity and wins the width.
    policy_w = max((len(policy_of(entry)) for _d, entry in walked), default=0)
    # The cap is a third of the terminal, not a constant forty-four: on a wide terminal
    # the policy name is whole, and on a narrow one the name column still wins.
    policy_col = (min(max(len("POLICY"), policy_w), max(24, render.console().width // 3))
                  if policy_w else 0)
    # The name column is capped against the terminal rather than sized on the longest name,
    # because on vSAN both are long: a 49-character template name beside a 36-character
    # object UUID is wider than any terminal, and the column that lost the argument was
    # SIZE, which printed as `SI…`.
    room = render.console().width - (OTHER_COLUMNS + (len("OBJECT") + 32 if renamed else 0)
                                     + (policy_col + 2 if policy_col else 0))
    first = render.tree_column(prefixes, names, minimum=len("NAME"),
                               maximum=max(18, room))

    grid = render.grid()
    # The cap is a measurement, never a constant, and Rich does the cutting: a name longer
    # than the room left ends in an ellipsis rather than wrapping onto a line that reads as
    # a second column.
    grid.add_column("NAME", width=first, no_wrap=True, overflow="ellipsis")
    grid.add_column("KIND", width=len("KIND"))
    grid.add_column("SIZE", width=len("SIZE"), justify="right")
    grid.add_column("MODIFIED", width=len("MODIFIED"))
    if renamed:
        grid.add_column("OBJECT", width=len("OBJECT"))
    if policy_col:
        grid.add_column("POLICY", width=policy_col, no_wrap=True, overflow="ellipsis")
    for prefix, (_depth, entry) in zip(prefixes, walked, strict=True):
        cells = [_name_text(entry, prefix=prefix),
                 Text(entry.kind, style="muted"),
                 Text(_size(entry)),
                 Text(_when(entry), style=theme.AGE)]
        if renamed:
            # The UUID, which is what the path is actually made of — and what an operator
            # over SSH is looking at.
            cells.append(Text(entry.name if entry.friendly else "", style="muted"))
        if policy_col:
            policy = policy_of(entry)
            cells.append(Text(policy or theme.DASH, style="ink" if policy else "muted"))
        grid.add_row(*cells)
    out.print(Padding(grid, (0, 0, 0, 2)))

    folders = sum(1 for entry in rows if entry.is_dir)
    items = len(rows) - folders
    summary = Text("  ")
    summary.append(f"{items} file(s)", style="muted")
    if folders:
        summary.append(f" · {folders} folder(s)", style="muted")
    summary.append(f" · {file_size(files.total_size(rows))}", style="muted")
    if unopened:
        # Never a silent truncation: the reader is told how much of the datastore this did
        # not look at, and the flag that would.
        summary.append(f" · {len(unopened)} folder(s) not opened at --depth {depth}",
                       style="warn")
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

    # Where it would land, and whether it may — both before anything is drawn, so a refusal
    # is a refusal rather than a progress bar that turns into one. `lands_at` is the same
    # function the upload uses, so the plan and the transfer cannot name different files,
    # and the rehearsal refuses exactly what the real one would.
    target = files.lands_at(session, row["obj"], source, where)
    files.refuse_a_file_at_a_vsan_root(row.get("summary.type", ""), target)

    missing = (None if files.exists(session, row["obj"], target.parent)
               else target.parent if target.parent.path else None)

    if state.dry_run:
        plan = {"dry_run": True, "action": "upload", "file": str(source),
                "bytes": source.stat().st_size, "path": target.display,
                "datastore_path": target.vsphere, "datastore": target.store,
                # Named rather than implied: the endpoint would make it silently, and a
                # folder appearing on a shared datastore is a change worth a line.
                "creates": missing.display if missing else None}
        if state.as_json:
            render.print_json(plan)
            return
        out = render.console()
        out.print()
        out.print(Padding(Text(f"would upload {source.name}", style="bold"), (0, 0, 1, 2)))
        fields = (("from", str(source)), ("to", target.display),
                  ("size", human_bytes(plan["bytes"])),
                  *((("creating", missing.display),) if missing else ()))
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
    if missing is not None:
        # Before the bar, because it happens before the transfer and because a line that
        # appears after a progress bar reads as something the transfer did.
        files.ensure_directory(session, row["obj"], target)
        render.step(out, "created", missing.display, "it was not there")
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

        result = files.upload(session, row["obj"], source, where, force=force,
                              store_type=row.get("summary.type", ""), on_progress=update)

    landed = result.target or target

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


def _doomed_tree(out, doomed: files.Doomed) -> None:
    """What is about to be deleted, as the tree it is.

    A single file is one line, because a tree of one thing is a decoration. A directory is
    itself and everything under it — `DeleteDatastoreFile_Task` takes a directory whole, so
    what is in it is exactly what the operator has to have read before answering.
    """
    out.print(Padding(Text("Files to be deleted:", style="bold"), (0, 0, 1, 2)))
    # The *full* path, because this is the thing being named: a bare `testfolder/` is what
    # it is called, and `NFS-05:/testfolder` is what is about to go.
    head = Text(doomed.target.display, style=_kind_style("folder" if doomed.is_dir else "file"))
    if doomed.is_dir:
        head.append("/")
    out.print(Padding(head, (0, 0, 0, 4)))
    if not doomed.rows:
        return

    stems = render.tree_prefixes([depth for depth, _entry in doomed.rows], indent="")
    names = [entry.label + ("/" if entry.is_dir else "") for _depth, entry in doomed.rows]
    width = render.tree_column(stems, names, minimum=len("NAME"),
                               maximum=max(18, render.console().width - 40))
    grid = render.grid(padding=(0, 1), show_header=False)
    grid.add_column("", width=width, no_wrap=True, overflow="ellipsis")
    grid.add_column("", width=len("folder"))
    grid.add_column("", width=len("1006.9 GB"), justify="right")
    for stem, (_depth, entry) in zip(stems, doomed.rows, strict=True):
        grid.add_row(_name_text(entry, prefix=stem),
                     Text(entry.kind, style="muted"),
                     Text(_size(entry), style="muted"))
    out.print(Padding(grid, (0, 0, 0, 6)))


def _doomed_summary(doomed: files.Doomed) -> str:
    parts = [objects.plural(doomed.files, "file")]
    if doomed.folders:
        parts.append(objects.plural(doomed.folders, "folder"))
    return " · ".join(parts) + f" · {file_size(doomed.size)}"


@files_app.command("rm")
def files_rm(
    ctx: typer.Context,
    # Not `PATH_HELP`: that one opens with `NFS-05`, a datastore's root, which this command
    # refuses three lines further down. Help that contradicts the paragraph under it is
    # worse than no example.
    path: str = typer.Argument(
        ..., help="A file or a directory: NFS-05:/ISOS/debian.iso, NFS-05:/ISOS, "
                  "\"[NFS-05] ISOS\". Never a datastore's root."),
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
) -> None:
    """Delete a file, or a directory and everything in it.

    Guarded before it asks anything of vCenter: never a datastore's root, never one of the
    dotted directories vSphere keeps there, and never a registered VM's home directory —
    that one is refused by the VM's name, because deleting it destroys the disks and leaves
    the inventory entry pointing at nothing.

    What would go is drawn as a tree first. A directory is removed whole, in one task, so
    the tree is the thing to read before answering.
    """
    from ..errors import Aborted
    from . import state_of

    state = state_of(ctx)
    where = files.DsPath.parse(path)
    row = _datastore(state, where)
    session = state.session()

    doomed = files.refuse_unless_removable(session, row["obj"], where)

    if state.as_json and state.dry_run:
        render.print_json({"dry_run": True, "action": "delete", "path": where.display,
                           "datastore_path": where.vsphere, "folder": doomed.is_dir,
                           "files": doomed.files, "folders": doomed.folders,
                           "bytes": doomed.size,
                           "contents": [entry.as_json() for _d, entry in doomed.rows]})
        return

    out = render.console()
    out.print()
    _doomed_tree(out, doomed)
    out.print(Padding(Text(_doomed_summary(doomed), style="muted"), (1, 0, 1, 2)))

    if state.dry_run:
        out.print(Padding(Text("nothing was deleted", style="muted"), (0, 0, 1, 2)))
        return

    if not (yes or state.yes):
        # Red, and it says what cannot be undone rather than "are you sure": a datastore
        # delete is not recoverable from this side of the API, and the tree above is the
        # whole of what goes.
        out.print(Padding(
            Text(f"{theme.WARN} DELETE — {doomed.total} item(s) on {where.store}, "
                 f"and there is no undo from here", style="crit"), (0, 0, 1, 2)))
        if not typer.confirm(f"  Delete {where.display}?", default=False):
            raise Aborted("cancelled by the operator")

    files.remove(session, row["obj"], where)
    if state.as_json:
        render.print_json({"deleted": where.display, "datastore_path": where.vsphere,
                           "files": doomed.files, "folders": doomed.folders,
                           "bytes": doomed.size})
        return
    render.step(out, "deleted", where.display, _doomed_summary(doomed))
    out.print()
