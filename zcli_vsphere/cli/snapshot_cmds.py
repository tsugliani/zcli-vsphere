"""Snapshots, read-only.

Read-only on purpose, and stated here so nobody adds the other half by reflex: there is
no create, no revert, no delete, on either surface. A revert on the wrong VM is
unrecoverable and takes everything written since with it, and the one thing a terminal
tool is unusually good at is doing something to the object you did not mean.

What is missing from an estate is the *reading*: which VMs are carrying snapshots, how
old, how deep, and which node is current. That is a question nobody can answer from the
vSphere client without opening VMs one at a time."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, objects, render, theme
from ..objects import human_bytes
from .apps import snap_app


def _snapshot_targets(session, refs: list[str] | None):
    """The VM rows to read: the ones named, or every VM in the environment."""
    if refs:
        return [inventory.resolve_one(session, ref, "vm") for ref in refs]
    return inventory.rows_for(session, "vm")


def _chain_depth(snapshots) -> int:
    return max((snap.depth for snap in snapshots), default=-1) + 1


def _snapshot_summary(row: dict, snapshots: list) -> dict:
    """One VM's snapshot state, as values. The shape `--json` returns."""
    oldest = max((snap.age_days for snap in snapshots), default=0)
    current = next((snap for snap in snapshots if snap.current), None)
    return {
        "vm": row.get("name"),
        "moref": row.get("moref"),
        "path": row.get("path"),
        "snapshots": len(snapshots),
        "depth": _chain_depth(snapshots),
        "oldest_days": oldest,
        "current": current.name if current else None,
        "with_memory": sum(1 for snap in snapshots if snap.has_memory),
    }


def _age_style(days: int) -> str:
    """A snapshot is a debt: a week is a note, three months is a problem."""
    return "crit" if days > 90 else "warn" if days > 7 else "muted"


@snap_app.command("list")
def snapshot_list(
    ctx: typer.Context,
    refs: list[str] = typer.Argument(None, help="VMs to read. Every VM if none are named."),
    everywhere: bool = typer.Option(False, "--all-envs",
                                    help="Every registered environment. Accepted before "
                                         "the command too."),
    days: int = typer.Option(0, "--older-than", help="Only VMs whose oldest is older."),
) -> None:
    """Which VMs are carrying snapshots, how many, how old and how deep.

    One batched read of the whole environment: the snapshot tree is a collectable
    property, so a hundred VMs cost one call rather than a hundred. Sizes are not — they
    come out of `layoutEx`, which is heavy — so they live on `snapshot tree` for one VM.
    """
    from .. import storage as storage_info
    from . import state_of
    from .across import across, report_unreachable

    state = state_of(ctx)
    out = render.console()
    names = state.env_names(everywhere)

    def gather(session):
        rows = _snapshot_targets(session, refs)
        trees = storage_info.snapshots_across(session, rows)
        found = [_snapshot_summary(row, trees[row["moref"]])
                 for row in rows if row["moref"] in trees]
        found = [item for item in found if item["oldest_days"] >= days]
        found.sort(key=lambda item: (-item["oldest_days"], item["vm"] or ""))
        return found, len(rows)

    rows, scanned, unreachable = across(state, names, gather)
    report_unreachable(unreachable)

    if state.as_json:
        render.print_json(rows)
        return

    out.print()
    if not rows:
        where = "these vCenters" if len(names) > 1 else "this vCenter"
        note = f" older than {days} days" if days else ""
        out.print(Padding(Text(f"no snapshots{note} on {where}", style="muted"),
                          (0, 0, 1, 2)))
        return

    width = max(len(str(item.get("_env") or "")) for item in rows) if len(names) > 1 else 0
    # Measured over the VMs in the listing rather than cut at 32: a VM name is the only
    # thing on the line that says *which* VM is carrying the snapshots, and it is the
    # value most likely to be long — `vcfinstaller.vcf910latest.zpod.io` is 33.
    vm_column = render.pad_column((item["vm"] or "?" for item in rows), minimum=34)
    for item in rows:
        line = Text("  ")
        if width:
            line.append(f"{item.get('_env', ''):<{width + 2}}", style="accent")
        line.append_text(objects.marker("vm"))
        line.append(f"{item['vm'] or '?':<{vm_column}}", style="ink")
        line.append(f"{item['snapshots']:>3} ", style=theme.SNAPSHOT)
        line.append(f"{'snapshot' if item['snapshots'] == 1 else 'snapshots':<10}",
                    style="muted")
        line.append(f"oldest {item['oldest_days']:>4}d  ", style=_age_style(item["oldest_days"]))
        line.append(f"depth {item['depth']}  ", style="muted")
        if item["with_memory"]:
            line.append(f"{item['with_memory']} with memory  ", style="muted")
        line.append(f"current: {item['current'] or theme.DASH}", style="muted")
        out.print(line)

    carrying = len(rows)
    worst = max(item["oldest_days"] for item in rows)
    note = Text(f"  {carrying} of {scanned} VM{'' if scanned == 1 else 's'} carrying "
                f"snapshots", style="muted")
    note.append(f" · oldest {worst} days", style=_age_style(worst))
    if len(names) > 1:
        note.append(f" · {len(names)} environments: {', '.join(names)}", style="muted")
    out.print(Padding(note, (1, 0, 1, 0)))


def _tree_payload(row: dict, info) -> dict:
    """One VM's tree, as values — the shape `--json` returns for each VM."""
    return {
        **_snapshot_summary(row, info.snapshots),
        "total_bytes": info.snapshot_bytes or None,
        "tree": [
            {
                "name": snap.name,
                "description": snap.description or None,
                "created": snap.created.isoformat() if snap.created else None,
                "age_days": snap.age_days,
                "depth": snap.depth,
                "size_bytes": snap.size,
                "with_memory": snap.has_memory,
                "quiesced": snap.quiesced,
                "current": snap.current,
            }
            for snap in info.snapshots
        ],
    }


@snap_app.command("tree")
def snapshot_tree(
    ctx: typer.Context,
    ref: str = typer.Argument(None, help="A VM. Every VM carrying snapshots if absent."),
    everywhere: bool = typer.Option(False, "--all-envs",
                                    help="Every registered environment. Accepted before "
                                         "the command too."),
) -> None:
    """Snapshot trees, with sizes and the current node marked.

    One VM when you name one, every VM carrying snapshots when you do not — and across
    environments with `--all-envs` or `-e "cloud, vcf910400"`, because "where are the
    snapshots" is an estate-wide question and answering it one vCenter at a time is what
    the flag exists to avoid.

    The sizes come from each VM's file layout, which is a read per VM rather than one for
    the estate: `snapshot list` is the cheap sweep, and this is the one that costs
    something. On a linear chain the nth redo log belongs to the nth snapshot; on a
    branched tree it does not, and those are left unsized rather than attributed to the
    wrong branch.
    """
    from .. import storage as storage_info
    from ..errors import NotFound
    from . import state_of
    from .across import across, report_unreachable

    state = state_of(ctx)
    out = render.console()
    names = state.env_names(everywhere)
    several = len(names) > 1

    def gather(session):
        try:
            rows = _snapshot_targets(session, [ref] if ref else None)
        except NotFound:
            # A name that is not in *this* vCenter is not an error across four of them.
            if several:
                return [], 0
            raise
        # The estate sweep first, so the per-VM file-layout read only happens for VMs that
        # actually carry something. A named VM skips it: one read is cheaper than a sweep,
        # and the answer for a VM with no snapshots is a tree saying so.
        carrying = {} if ref else storage_info.snapshots_across(session, rows)
        found = []
        for row in rows:
            if not ref and row["moref"] not in carrying:
                continue
            info = storage_info.vm_storage(session, row["obj"])
            if info.snapshots or ref:
                found.append({"row": row, "info": info})
        return found, len(found)

    found, _total, unreachable = across(state, names, gather)
    report_unreachable(unreachable)

    if state.as_json:
        render.print_json([
            {**_tree_payload(item["row"], item["info"]),
             **({"env": item["_env"]} if item.get("_env") else {})}
            for item in found
        ])
        return

    out.print()
    if not found or not any(item["info"].snapshots for item in found):
        where = "these vCenters" if several else "this vCenter"
        subject = f"{ref} has" if ref else f"nothing on {where} has"
        out.print(Padding(Text(f"{subject} snapshots", style="muted"), (0, 0, 1, 2)))
        return

    total_bytes = 0
    oldest = 0
    for index, item in enumerate(found):
        row, info = item["row"], item["info"]
        if not info.snapshots:
            continue
        if index:
            out.print()
        head = Text("  ")
        head.append_text(objects.marker("vm"))
        head.append(row.get("name", "?"), style=f"bold {theme.INK}")
        if item.get("_env"):
            head.append(f"   {item['_env']}", style=theme.AMBER)
        out.print(head)
        out.print(_snapshot_tree_text(info.snapshots))
        total_bytes += info.snapshot_bytes or 0
        oldest = max(oldest, max(snap.age_days for snap in info.snapshots))

    drawn = [item for item in found if item["info"].snapshots]
    note = Text(f"  {storage_info.plural(len(drawn), 'VM')} carrying "
                f"{sum(len(item['info'].snapshots) for item in drawn)} snapshots",
                style="muted")
    if total_bytes:
        note.append(f" · {human_bytes(total_bytes)}", style=theme.SNAPSHOT)
    note.append(" · oldest ", style="muted")
    note.append(f"{oldest} days", style=_age_style(oldest))
    if several:
        note.append(f" · {len(names)} environments: {', '.join(names)}", style="muted")
    out.print(Padding(note, (1, 0, 1, 0)))


def _snapshot_tree_text(snapshots: list) -> Text:
    """The tree as a tree, one line per snapshot."""
    out = Text()
    shape = render.tree_prefixes(snap.depth for snap in snapshots)
    # No maximum. The cap was 46, which cut `Before VCF 9.1 upgrade — rollback point`
    # short in the one column that tells two snapshots of the same VM apart; the columns
    # after it move right instead, which is what a terminal that runs out of room is for.
    width = render.tree_column(shape, [snap.name for snap in snapshots], minimum=24)
    for snap, prefix in zip(snapshots, shape, strict=True):
        out.append("  " + prefix, style=theme.LINE)
        room = max(8, width - len(prefix))
        # Padded one wider than the column, so a name of exactly that width still has a
        # gap after it: `VM Snapshot 8/26/2025, 12:26:52 PM← current` was one row of this,
        # and it is the third time this fault has been written in this codebase.
        out.append(f"{snap.name:<{room + 1}}",
                   style=f"bold {theme.INK}" if snap.current else theme.MUTED)
        out.append("← current  " if snap.current else "           ", style=theme.AMBER)
        out.append(f"{snap.created:%Y-%m-%d %H:%M}  " if snap.created else " " * 18,
                   style=theme.MUTED)
        out.append(f"{snap.age_days:>4}d  ", style=_age_style(snap.age_days))
        out.append(f"{human_bytes(snap.size) if snap.size else theme.DASH:>9}  ",
                   style=theme.SNAPSHOT if snap.size else theme.MUTED)
        out.append("with memory" if snap.has_memory else "disk only", style=theme.MUTED)
        if snap.quiesced:
            out.append("  quiesced", style=theme.MUTED)
        out.append("\n")
        if snap.description:
            out.append("  " + prefix.replace("└─ ", "   ").replace("├─ ", "│  "),
                       style=theme.LINE)
            out.append(f"  {snap.description}\n", style=theme.MUTED)
    return out


@snap_app.command("info")
def snapshot_info(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Name, inventory path or moref."),
    name: str = typer.Argument(None, help="A snapshot by name. The current one if absent."),
) -> None:
    """Everything about one snapshot: when, how big, memory, quiesced, where in the tree."""
    from .. import storage as storage_info
    from ..errors import NotFound
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    row = inventory.resolve_one(session, ref, "vm")
    info = storage_info.vm_storage(session, row["obj"])
    snapshots = info.snapshots

    if not snapshots:
        raise NotFound(f"{row.get('name', '?')} has no snapshots")

    if name:
        matches = [snap for snap in snapshots if snap.name == name]
        if not matches:
            raise NotFound(
                f'no snapshot named "{name}" on {row.get("name", "?")}',
                near=[snap.name for snap in snapshots][:6],
            )
        snap = matches[0]
    else:
        snap = next((s for s in snapshots if s.current), snapshots[-1])

    parent = next((other for other in reversed(snapshots[:snapshots.index(snap)])
                   if other.depth == snap.depth - 1), None)
    children = [other.name for other in snapshots[snapshots.index(snap) + 1:]
                if other.depth == snap.depth + 1
                and all(between.depth > snap.depth
                        for between in snapshots[snapshots.index(snap) + 1:
                                                 snapshots.index(other)])]

    payload = {
        "vm": row.get("name"),
        "name": snap.name,
        "description": snap.description or None,
        "created": snap.created.isoformat() if snap.created else None,
        "age_days": snap.age_days,
        "depth": snap.depth,
        "size_bytes": snap.size,
        "with_memory": snap.has_memory,
        "quiesced": snap.quiesced,
        "current": snap.current,
        "parent": parent.name if parent else None,
        "children": children,
    }
    if state.as_json:
        render.print_json(payload)
        return

    out = render.console()
    out.print()
    out.print(Padding(render.panel(snap.name, f"{row.get('name', '?')} · snapshot"),
                      (0, 0, 0, 2)))
    rows = [
        render.kv("vm", row.get("name", "?")),
        render.kv("taken", f"{snap.created:%Y-%m-%d %H:%M}" if snap.created else theme.DASH),
        ("age", Text(f"{snap.age_days} days", style=_age_style(snap.age_days))),
        render.kv("size", human_bytes(snap.size) if snap.size
                  else "not attributable on a branched tree"),
        render.kv("memory", "captured" if snap.has_memory else "disk only"),
        render.kv("quiesced", "yes" if snap.quiesced else "no"),
        render.kv("current", "yes" if snap.current else "no"),
        render.kv("parent", parent.name if parent else "none — this is a root"),
        render.kv("children", ", ".join(children) if children else "none — this is a leaf"),
    ]
    if snap.description:
        rows.insert(1, render.kv("description", snap.description))
    # `sections` prints; printing what it returns puts a `None` under the block.
    render.sections([("SNAPSHOT", rows)])
    out.print()
