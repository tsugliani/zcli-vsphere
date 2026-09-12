"""Snapshots: three ways to read them, and three to change them, guarded by their cost.

The reading came first and is still the part an estate is missing: which VMs are carrying
snapshots, how old, how deep, and which node is current — a question nobody can answer
from the vSphere client without opening VMs one at a time.

`create`, `rm` and `revert` were added later, in that order and with that much more caution
each time. **A snapshot taken by mistake costs disk. A snapshot removed by mistake costs
the ability to go back. A snapshot *reverted* by mistake costs everything written since it
was taken** — so the first is an ordinary command, the second is guarded, and the third is
guarded the hardest: it is the one operation where a terminal's great strength, doing
exactly what it was told to the object it was told, is the whole danger, so it draws what it
would do, warns that the running state is gone for good, and makes you type the name.

The guard on `rm` and `revert` is identification before ceremony. vSphere allows two
snapshots of one VM to carry the same name, *including two children of the same parent*, so
a name that matches more than one node is refused with every candidate's id instead of
resolved by taking the first — see `storage.find_snapshot`. What happens is drawn before it
happens, the name has to be typed, and for `rm` `--children` is a separate instruction from
removing one node."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, objects, render, theme
from ..errors import UsageError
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
                "create_time": snap.created.isoformat() if snap.created else None,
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
        # "zbox-36 has no snapshots" — the named form dropped its "no" for two releases,
        # which inverted the answer precisely for the VM somebody asked about.
        subject = f"{ref} has no" if ref else f"nothing on {where} has"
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
    # The id column: `7`, the one identifier that always names exactly one node. Read off
    # the tree and handed straight to `rm` or `info` — `rm <vm> 7` — where a name is
    # ambiguous and a path is something you would have to assemble by hand. Bare, not `#7`:
    # `#` opens a comment in every shell, so `rm <vm> #7` silently loses its argument. The
    # colour is what marks it an id; `#7` is still accepted for anyone who types it.
    id_w = max((len(str(snap.snapshot_id)) for snap in snapshots), default=1)
    for snap, prefix in zip(snapshots, shape, strict=True):
        out.append("  " + prefix, style=theme.LINE)
        room = max(8, width - len(prefix))
        # Padded one wider than the column, so a name of exactly that width still has a
        # gap after it: `VM Snapshot 8/26/2025, 12:26:52 PM7` was one row of this.
        out.append(f"{snap.name:<{room + 1}}",
                   style=f"bold {theme.INK}" if snap.current else theme.MUTED)
        out.append(f"{snap.snapshot_id:<{id_w + 2}}", style=theme.MOREF)
        out.append(f"{snap.created:%Y-%m-%d %H:%M}  " if snap.created else " " * 18,
                   style=theme.MUTED)
        out.append(f"{snap.age_days:>4}d  ", style=_age_style(snap.age_days))
        out.append(f"{human_bytes(snap.size) if snap.size else theme.DASH:>9}  ",
                   style=theme.SNAPSHOT if snap.size else theme.MUTED)
        out.append("with memory" if snap.has_memory else "disk only", style=theme.MUTED)
        if snap.quiesced:
            out.append("  quiesced", style=theme.MUTED)
        # The current marker rides at the *end* of the row, not in a column of its own: `←`
        # is an ambiguous-width character, two cells in some terminals and one in others, so
        # a column that padded the other rows with spaces to match it lined up in the SVG
        # and drifted by a cell in a real terminal. At the end, nothing after it has to line
        # up, and the current node is already the one drawn in bold.
        if snap.current:
            out.append("  ← current", style=theme.AMBER)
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
    name: str = typer.Argument(
        None, help="Its id (7), its path (/a/b), or its name. The current one if absent."),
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
        # The same three spellings `rm` and `revert` take, so an id read off the tree works
        # here too: an id (`7` or `#7`, unique), a path (`/a/b`), else a name. Read-only, so
        # the first match of an ambiguous name is shown rather than refused.
        wanted = name.strip()
        if wanted.lstrip("#").isdigit():
            matches = [snap for snap in snapshots if snap.snapshot_id == int(wanted.lstrip("#"))]
        elif wanted.startswith("/"):
            matches = [snap for snap in snapshots if snap.path == wanted.rstrip("/")]
        else:
            matches = [snap for snap in snapshots if snap.name == wanted]
        if not matches:
            raise NotFound(
                f'no snapshot {wanted!r} on {row.get("name", "?")}',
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
        "id": snap.snapshot_id,
        "name": snap.name,
        "path": snap.path,
        "description": snap.description or None,
        "created": snap.created.isoformat() if snap.created else None,
        "create_time": snap.created.isoformat() if snap.created else None,
        "depth": snap.depth,
        "size_bytes": snap.size,
        "with_memory": snap.has_memory,
        "quiesced": snap.quiesced,
        "current": snap.current,
        "parent": parent.name if parent else None,
        "parent_id": parent.snapshot_id if parent else None,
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
        ("id", Text(str(snap.snapshot_id), style=theme.MOREF)),
        render.kv("taken", f"{snap.created:%Y-%m-%d %H:%M}" if snap.created else theme.DASH),
        ("age", Text(f"{snap.age_days} days", style=_age_style(snap.age_days))),
        render.kv("size", human_bytes(snap.size) if snap.size
                  else "not attributable on a branched tree"),
        render.kv("memory", "captured" if snap.has_memory else "disk only"),
        render.kv("quiesced", "yes" if snap.quiesced else "no"),
        render.kv("current", "yes" if snap.current else "no"),
        render.kv("parent", f"{parent.name}  ({parent.snapshot_id})" if parent
                  else "none — this is a root"),
        render.kv("children", ", ".join(children) if children else "none — this is a leaf"),
    ]
    if snap.description:
        rows.insert(1, render.kv("description", snap.description))
    # `sections` prints; printing what it returns puts a `None` under the block.
    render.sections([("SNAPSHOT", rows)])
    # And the whole tree under it, ids and all: `info` names one node, but which node it is
    # is a question about the shape, and the id column is what carries you to `rm` or to a
    # sibling's `info` without leaving the page.
    out.print(Padding(Text("IN THE TREE", style="sect"), (0, 0, 0, 2)))
    out.print(_snapshot_tree_text(snapshots))
    out.print()


# ── the two verbs that act ───────────────────────────────────────────────────
#
# This file was read-only, and said so at the top for a reason that still holds for
# `revert`: it is unrecoverable and takes everything written since the snapshot with it.
# Taking one and removing one are different in kind. A snapshot taken by mistake costs
# disk; a snapshot removed by mistake costs the ability to go back — so `create` is an
# ordinary command and `rm` is a guarded one.


def _vm_row(state, ref: str) -> dict:
    """The VM, or the template — a template carries snapshots like anything else."""
    return inventory.resolve_one(state.session(), ref, ("vm", "tpl"))


def _identity(row: dict) -> dict:
    """Which VM a payload is about. Every snapshot payload starts with it."""
    return {"name": row.get("name"), "moref": row.get("moref"), "path": row.get("path")}


@snap_app.command("create")
def snapshot_create(
    ctx: typer.Context,
    ref: str,
    name: str = typer.Argument(..., help="What to call it."),
    description: str = typer.Option("", "--description", help="Why it was taken."),
    memory: bool = typer.Option(False, "--memory",
                                help="Capture RAM too: resumable, and as large as the VM."),
    quiesce: bool = typer.Option(False, "--quiesce",
                                 help="Ask Tools to flush the guest's filesystems first."),
) -> None:
    """Take a snapshot of a VM.

    \b
    zcli-vsphere vm snapshot create zbox-35 "before the 9.1 upgrade"
    zcli-vsphere vm snapshot create zbox-35 "mid-flight" --memory
    zcli-vsphere vm snapshot create db01 "pre-migration" --quiesce \\
        --description "taken by the migration runbook, step 3"

    The two options are the whole of what a snapshot *is*, and neither is free.
    `--memory` writes the guest's RAM beside its disks — a 64 GB VM writes 64 GB — and
    makes the result resumable rather than crash-consistent; it needs the VM running.
    `--quiesce` asks VMware Tools to still the filesystems first, so what lands on disk is
    a filesystem rather than the state after a power cut; it needs Tools, and it is refused
    rather than quietly skipped when they are not there.

    A snapshot is a debt. `vm snapshot list` is what tells you how old the estate's are.
    """
    from .. import ops
    from .. import storage as storage_info
    from . import state_of

    state = state_of(ctx)
    row = _vm_row(state, ref)
    vm = row["obj"]
    out = render.console()

    if state.dry_run:
        plan = {"dry_run": True, "action": "snapshot create", "name": row["name"],
                "moref": row["moref"], "snapshot": name, "memory": memory,
                "quiesce": quiesce, "description": description or None}
        if state.as_json:
            render.print_json(plan)
            return
        out.print()
        out.print(Padding(Text(f"would snapshot {row['name']} as {name!r}", style="bold"),
                          (0, 0, 1, 2)))
        render.step(out, "memory", "captured" if memory else "not captured",
                    "as large as the VM's RAM" if memory else "crash-consistent")
        render.step(out, "quiesce", "yes" if quiesce else "no",
                    "needs VMware Tools" if quiesce else "")
        out.print(Padding(Text("nothing was created", style="muted"), (1, 0, 1, 2)))
        return

    with render.working(f"taking {name!r} on {row['name']}", quiet=state.as_json):
        ops.take_snapshot(vm, name, description=description, memory=memory, quiesce=quiesce)
    state.session().invalidate("vm")

    found = storage_info.snapshot_nodes(vm)
    made = found[-1] if found else None
    if state.as_json:
        render.print_json({**_identity(row), "snapshot": name,
                           "id": made[1] if made else None,
                           "path": made[0] if made else None,
                           "memory": memory, "quiesced": quiesce})
        return

    out.print()
    render.step(out, "snapshot", name, f"id {made[1]} · {made[0]}" if made else "")
    render.step(out, "memory", "captured" if memory else "not captured", "")
    out.print(Padding(Text(f"remove it with: zcli-vsphere vm snapshot rm {row['name']} "
                           f"{made[1] if made else '<id>'}", style="muted"), (1, 0, 1, 2)))


@snap_app.command("rm")
def snapshot_rm(
    ctx: typer.Context,
    ref: str,
    snapshot: str = typer.Argument(..., help="Its id (7), its path (/a/b), or its name."),
    children: bool = typer.Option(False, "--children",
                                  help="Remove everything under it as well."),
    confirm: str = typer.Option(None, "--confirm", help="Type the snapshot's name."),
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
) -> None:
    """Remove a snapshot, and only the one you meant.

    \b
    zcli-vsphere vm snapshot tree zbox-35            # find it, and read its id
    zcli-vsphere --dry-run vm snapshot rm zbox-35 7
    zcli-vsphere vm snapshot rm zbox-35 "/before the upgrade/after the upgrade"
    zcli-vsphere vm snapshot rm zbox-35 7 --children

    **A name is not an identifier here.** vSphere allows two snapshots of one VM to carry
    the same name, including two children of the same parent, so a name that matches more
    than one node is refused with every candidate's id rather than resolved by picking the
    first — which for a delete is the difference between a command and an accident. The id
    is unique and stable, and the tree prints it bare so it pastes straight into a shell —
    `#7` is accepted too, but the `#` starts a comment unless you quote it.

    By default **only that snapshot** goes: its delta is consolidated into its parent and
    everything below it survives, re-parented by vSphere. `--children` removes the subtree,
    and then the confirmation lists every node that would go, because "delete this
    snapshot" and "delete these six" are not the same instruction.
    """
    from .. import ops
    from .. import storage as storage_info
    from . import state_of

    state = state_of(ctx)
    row = _vm_row(state, ref)
    vm = row["obj"]
    # Refuse before the plan is drawn: a management appliance — this session's own vCenter,
    # or an NSX / SDDC / Aria node — is never a snapshot this tool will remove.
    ops.refuse_if_protected(vm, "snapshot rm")
    out = render.console()

    path, snapshot_id, node = storage_info.find_snapshot(vm, snapshot)
    everything = storage_info.snapshot_nodes(vm)
    below = [item for item in everything
             if item[0].startswith(f"{path}/") and item[1] != snapshot_id]
    going = [(path, snapshot_id)] + [(p, sid) for p, sid, _n in below] if children \
        else [(path, snapshot_id)]

    # What a reader has to know before answering, and what a `y` cannot carry: whether the
    # node they named is the one the VM would revert to, and how many others go with it.
    current = next((snap for snap in storage_info.vm_storage(state.session(), vm).snapshots
                    if snap.current), None)
    is_current = bool(current and current.snapshot_id == snapshot_id)

    if state.as_json and state.dry_run:
        render.print_json({"dry_run": True, "action": "snapshot rm", **_identity(row),
                           "removing": [{"id": sid, "path": p} for p, sid in going],
                           "children": children, "was_current": is_current,
                           "orphans_reparented": 0 if children else len(below)})
        return

    out.print()
    if below and not children:
        out.print(Padding(
            Text(f"{theme.WARN} {len(below)} snapshot(s) below this one stay, re-parented "
                 "by vSphere onto its parent", style="warn"), (0, 0, 1, 2)))
    if is_current:
        out.print(Padding(
            Text(f"{theme.WARN} this is the CURRENT snapshot — after removing it the VM "
                 "reverts to its parent instead", style="warn"), (0, 0, 1, 2)))

    out.print(Padding(Text(f"{theme.WARN} REMOVE — a snapshot removed cannot be taken back",
                           style="crit"), (0, 0, 1, 2)))
    for going_path, going_id in going:
        render.step(out, "remove", str(going_id), going_path, warn=True)
    out.print()

    if state.dry_run:
        out.print(Padding(Text("nothing was removed", style="muted"), (0, 0, 1, 2)))
        return

    # Typed rather than a y/N, like `vapp rm`: this is the command that takes away the
    # ability to go back, and a reflex `y` is exactly what a guard is for.
    if not (state.yes or yes):
        # `node.name`, not the tail of the path: a name can contain a slash (`VM Snapshot
        # 8/20/2026, 4:33:39 PM`), and splitting the path to recover it asked you to type
        # `2026, 4:33:39 PM` — which is not the name, so nothing would ever confirm.
        typed = confirm or typer.prompt(
            f"  Type the snapshot's name to confirm ({node.name})")
        if typed.strip() != node.name:
            raise UsageError("that is not the snapshot's name — nothing was removed")

    with render.working(f"removing snapshot {snapshot_id} from {row['name']}",
                        quiet=state.as_json):
        ops.remove_snapshot(node, children=children)
    state.session().invalidate("vm")

    if state.as_json:
        render.print_json({**_identity(row), "removed": [{"id": sid, "path": p}
                                                         for p, sid in going]})
        return
    out.print()
    render.step(out, "removed", f"{len(going)} snapshot(s)", "consolidated into the parent")
    out.print()


@snap_app.command("revert")
def snapshot_revert(
    ctx: typer.Context,
    ref: str,
    snapshot: str = typer.Argument(..., help="Its id (7), its path (/a/b), or its name."),
    confirm: str = typer.Option(None, "--confirm", help="Type the snapshot's name."),
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
) -> None:
    """Revert a VM to a snapshot — its disks, and its memory where the snapshot has it.

    \b
    zcli-vsphere vm snapshot tree zbox-35            # find it, and read its id
    zcli-vsphere --dry-run vm snapshot revert zbox-35 7
    zcli-vsphere vm snapshot revert zbox-35 "/before the upgrade"

    **The running state is discarded, and there is no undo.** Reverting rolls the VM back to
    the snapshot: every change to its disks since then is gone and cannot be recovered —
    take a snapshot first if the current state is worth keeping. A snapshot taken *with
    memory* resumes running from where it was; a disk-only one comes back powered off.

    **A name is not an identifier here**, for the same reason it is not for `rm`: vSphere
    lets two nodes of one VM share a name, so a name that matches more than one is refused
    with every candidate's id. The id is what the tree prints beside each node and the one
    thing that names exactly one snapshot — bare (`7`) so it pastes into a shell, though
    `#7` works if you quote it.
    """
    from .. import ops
    from .. import storage as storage_info
    from . import state_of

    state = state_of(ctx)
    row = _vm_row(state, ref)
    vm = row["obj"]
    # Refuse before the plan is drawn: reverting a management appliance — this session's
    # own vCenter, or an NSX / SDDC / Aria node — is exactly the outage this guard exists
    # to prevent, and it is absolute (no -y).
    ops.refuse_if_protected(vm, "snapshot revert")
    out = render.console()

    path, snapshot_id, node = storage_info.find_snapshot(vm, snapshot)
    snaps = storage_info.vm_storage(state.session(), vm).snapshots
    target = next((snap for snap in snaps if snap.snapshot_id == snapshot_id), None)
    resumes = bool(target and target.has_memory)
    already = bool(target and target.current)
    name = node.name  # not the path tail: a snapshot's name can itself contain a slash

    if state.as_json and state.dry_run:
        render.print_json({"dry_run": True, "action": "snapshot revert", **_identity(row),
                           "reverting_to": {"id": snapshot_id, "path": path},
                           "resumes_running": resumes, "already_current": already})
        return

    out.print()
    if already:
        out.print(Padding(
            Text(f"{theme.WARN} this is already the current snapshot — reverting to it "
                 "throws away what has changed since it, which is the live state",
                 style="warn"), (0, 0, 1, 2)))
    out.print(Padding(
        Text(f"{theme.WARN} REVERT — the running state is discarded and cannot be taken back",
             style="crit"), (0, 0, 1, 2)))
    render.step(out, "revert to", str(snapshot_id), path, warn=True)
    out.print(Padding(
        Text("  the VM comes back " + ("running, its memory restored" if resumes
                                       else "powered off"), style="muted"), (0, 0, 1, 2)))
    out.print()

    if state.dry_run:
        out.print(Padding(Text("nothing was reverted", style="muted"), (0, 0, 1, 2)))
        return

    # Typed rather than a y/N, like `rm` and `vapp rm`: this discards the running state for
    # good, and a reflex `y` is exactly what a guard is for.
    if not (state.yes or yes):
        typed = confirm or typer.prompt(
            f"  Type the snapshot's name to confirm ({name})")
        if typed.strip() != name:
            raise UsageError("that is not the snapshot's name — nothing was reverted")

    with render.working(f"reverting {row['name']} to snapshot {snapshot_id}",
                        quiet=state.as_json):
        ops.revert_snapshot(node)
    state.session().invalidate("vm")

    if state.as_json:
        render.print_json({**_identity(row),
                           "reverted_to": {"id": snapshot_id, "path": path}})
        return
    out.print()
    render.step(out, "reverted", row["name"], f"to snapshot {snapshot_id}")
    out.print()
