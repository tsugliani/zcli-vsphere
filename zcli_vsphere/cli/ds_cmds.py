"""Datastores: mounting an existing NFS share, and adding a new one."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, render, theme
from .apps import (
    ds_app,
)

SECTION_HELP = "Only these sections, repeatable. `--section ?` lists them."


# ── mounting ─────────────────────────────────────────────────────────────────


def _host_rows(session, wanted: list[str] | None, *, missing_from=None,
               mounted_on=None) -> list[dict]:
    """The hosts named, or every host that is missing this datastore.

    Named hosts go through `inventory.resolve_one` and nothing else. This used to keep its
    own short-name fallback, which is why `host vmknics esxi11` worked while
    `host info esxi11` answered "no object named esxi11" on the same vCenter — the rule
    lives in `inventory.names_the_same` now, where every command gets it.
    """
    from .. import mounts

    if wanted:
        return [inventory.resolve_one(session, name.strip(), "h") for name in wanted]
    if missing_from is not None:
        return mounts.hosts_without(session, missing_from)
    if mounted_on is not None:
        return mounts.hosts_with(session, mounted_on)
    return inventory.rows_for(session, "h")


def _mount_plan(state, out, share, rows: list[dict], per_host: dict | None = None) -> None:
    """What a mount *would* do, for `--dry-run`.

    Worth having on exactly these two commands: a mount is additive and reversible only
    from the client, and the two ways to get it wrong — a folder with a typo and an adapter
    on the wrong subnet — both look identical until every host has answered. This is the
    cheap way to read it back, and it is the only form of these commands a screenshot may
    be taken of.
    """
    if state.as_json:
        render.print_json({"dry_run": True, **share.as_json(),
                           "hosts": [{"name": row.get("name"), "moref": row.get("moref"),
                                      "vmknic": (per_host or {}).get(row.get("moref", ""))
                                      or share.vmknic or None}
                                     for row in rows]})
        return

    out.print()
    out.print(Padding(Text("would mount ", style="muted")
                      + Text(share.name, style=f"bold {theme.INK}"), (0, 0, 1, 2)))
    for label, value, style in (
            ("server", f"{share.server}:{share.folder}", theme.INK),
            ("protocol", share.protocol, theme.PROTOCOL),
            ("access", "read-only" if share.read_only else "read-write", theme.INK)):
        line = Text("    ")
        line.append(f"{label:<10}", style="muted")
        line.append(value, style=style)
        out.print(line)
    out.print()
    width = max([len(row.get("name", "")) for row in rows] or [10])
    for row in rows:
        line = Text("    ")
        line.append(f"{row.get('name', '?'):<{width + 2}}", style="ink")
        adapter = (per_host or {}).get(row.get("moref", "")) or share.vmknic
        line.append(f"via {adapter}" if adapter else "any adapter", style=theme.DEVICE)
        out.print(line)
    out.print(Padding(
        Text(f"{len(rows)} host(s) · nothing was changed", style="muted"), (1, 0, 1, 2)))


def _mount_report(out, share, rows: list[dict], results: list, *,
                  verb: str = "mounted") -> int:
    """One line per host, and the tally. Returns how many failed.

    `verb` is what a host that succeeded did. Removing prints the same shape — the share,
    then a line per host — because it is the same operation read backwards, and a reader
    who has seen one should not have to learn a second layout to read the other.
    """
    out.print()
    heading = "removing " if verb == "removed" else "mounting "
    out.print(Padding(
        Text(heading, style="muted") + Text(share.name, style=f"bold {theme.INK}")
        + Text(f"  {share.server}:{share.folder}", style=theme.MUTED)
        + Text(f"  {share.protocol}", style=theme.PROTOCOL)
        + (Text(f"  via {share.vmknic}", style=theme.DEVICE) if share.vmknic else Text("")),
        (0, 0, 1, 2)))

    width = max([len(r.get("name", "")) for r in rows] or [10])
    failed = 0
    for outcome in results:
        line = Text("  ")
        line.append(f"{outcome.host:<{width + 2}}", style="ink")
        if outcome.ok:
            line.append(f"{theme.OK} ", style="ok")
            line.append(outcome.detail or verb, style="ok")
        else:
            failed += 1
            line.append(f"{theme.FAIL} ", style="crit")
            # The host's own words, not a code: this is the whole reason the operator ran
            # it here rather than in the client.
            line.append(outcome.detail or "failed", style="crit")
        out.print(line)
    return failed


@ds_app.command("mount")
def ds_mount(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="The datastore to mount elsewhere."),
    hosts: list[str] = typer.Argument(None, help="Hosts to mount it on. Every host that "
                                                 "does not have it if none are named."),
    vmknic: str = typer.Option(None, "--vmknic",
                               help="Bind the mount to this VMkernel adapter. "
                                    "`host vmknics` shows which is on which subnet."),
) -> None:
    """Mount an existing NFS datastore on hosts that do not have it.

    The share's details — server, path, protocol, access mode — are read off the datastore
    itself rather than asked for again, so the second host mounts *the same share* as the
    first by construction. With no hosts named it goes to every host in the environment
    that is missing it, which is the question this command exists to answer.

    `datastore rm` is the other direction, and it is guarded rather than absent: NFS only,
    nothing registered on the share, and a confirmation that names both.
    """
    from .. import mounts
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    session = state.session()
    row = inventory.resolve_one(session, ref, "ds")
    share = mounts.share_of(row["obj"])
    if vmknic:
        from dataclasses import replace

        share = replace(share, vmknic=vmknic)

    targets = _host_rows(session, hosts, missing_from=row["obj"])
    if not targets:
        if state.as_json:
            render.print_json({"datastore": share.name, "results": []})
            return
        out.print()
        out.print(Padding(Text(f"every host already has {share.name}", style="ok"),
                          (0, 0, 1, 2)))
        return

    if state.dry_run:
        _mount_plan(state, out, share, targets)
        return

    plan = mounts.Plan(share=share, hosts=targets)
    with render.working(f"mounting {share.name} on {len(targets)} hosts",
                        quiet=state.as_json):
        results = mounts.mount(plan)

    if state.as_json:
        render.print_json({**share.as_json(),
                           "results": [item.as_json() for item in results]})
        return

    failed = _mount_report(out, share, targets, results)
    _mount_tail(out, results, failed)


def _mount_tail(out, results, failed: int) -> None:
    note = Text("  ")
    ok = len(results) - failed
    note.append(f"{ok} mounted", style="ok" if ok else "muted")
    if failed:
        note.append(f" · {failed} failed", style="crit")
    out.print(Padding(note, (1, 0, 1, 0)))
    if failed:
        from ..errors import Partial

        raise Partial(f"{failed} of {len(results)} hosts did not mount it")


@ds_app.command("rm")
def ds_rm(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="The datastore to remove."),
    hosts: list[str] = typer.Argument(None, help="Hosts to remove it from. Every host "
                                                 "that has it if none are named."),
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
) -> None:
    """Remove an NFS datastore from hosts, once nothing is registered on it.

    The opposite of `mount`, and deliberately harder to reach. Three things are true of it
    that are not true of mounting, and each has a guard:

    * A VMFS datastore is a LUN and removing it is a different operation. NFS only.
    * A registered VM or template keeps its files on the share, and an inventory entry
      pointing at a datastore that is gone is recoverable only by remounting it under the
      same name. Checked against the *datastore*, so a share holding a VM is refused on
      every host, including the ones the VM is not registered on.
    * It cannot be undone from here except by mounting the share again, so it asks first —
      naming the datastore and the hosts, because "are you sure" answers a question nobody
      asked.

    With no hosts named it removes the datastore from every host that has it, which for a
    share mounted across a cluster is the whole cluster: that is the operation, and the
    confirmation lists them.
    """
    from .. import mounts
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    session = state.session()
    row = inventory.resolve_one(session, ref, "ds")
    datastore = row["obj"]

    # Before the plan, not after: `--dry-run` on something that would be refused should
    # say so rather than print a tidy plan for an operation that cannot happen. The
    # protected guard first — a datastore the operator declared off-limits is refused
    # before any of the removability checks. See AGENTS.md §8b.
    from .. import ops

    ops.refuse_protected_rows([row], "remove")
    mounts.removable(datastore)

    targets = _host_rows(session, hosts, mounted_on=datastore)
    name = row.get("name", ref)
    if not targets:
        if state.as_json:
            render.print_json({"datastore": name, "results": []})
            return
        out.print()
        out.print(Padding(Text(f"no host has {name}", style="ok"), (0, 0, 1, 2)))
        return

    if state.dry_run:
        _remove_plan(state, out, name, targets)
        return

    if not (yes or state.yes):
        from .ops_cmds import _confirm

        _confirm(state, f"remove {name} from {len(targets)} host(s)", targets,
                 detail="nothing is registered on it — mounting it again is the only way "
                        "back", yes=False)

    with render.working(f"removing {name} from {len(targets)} hosts",
                        quiet=state.as_json):
        results = mounts.remove(datastore, targets)

    if state.as_json:
        render.print_json({"datastore": name,
                           "results": [item.as_json() for item in results]})
        return

    failed = _mount_report(out, mounts.share_of(datastore), targets, results,
                           verb="removed")
    _remove_tail(out, results, failed)


def _remove_plan(state, out, name: str, rows: list[dict]) -> None:
    """What a removal *would* do, for `--dry-run`."""
    if state.as_json:
        render.print_json({"dry_run": True, "datastore": name, "would_remove_from":
                           [row.get("name", "?") for row in rows]})
        return
    out.print()
    out.print(Padding(Text(f"would remove {name}", style="head"), (0, 0, 1, 2)))
    for row in rows:
        out.print(Padding(Text(row.get("name", "?"), style="ink"), (0, 0, 0, 4)))
    out.print(Padding(Text(f"{len(rows)} host(s) · nothing was changed", style="muted"),
                      (1, 0, 1, 2)))


def _remove_tail(out, results, failed: int) -> None:
    note = Text("  ")
    ok = len(results) - failed
    note.append(f"{ok} removed", style="ok" if ok else "muted")
    if failed:
        note.append(f" · {failed} failed", style="crit")
    out.print(Padding(note, (1, 0, 1, 0)))
    if failed:
        from ..errors import Partial

        raise Partial(f"{failed} of {len(results)} hosts did not remove it")


@ds_app.command("add")
def ds_add(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="What the datastore will be called."),
    server: str = typer.Option(..., "--server", help="The NFS server."),
    folder: str = typer.Option(..., "--folder", help="The exported path on it."),
    hosts: list[str] = typer.Argument(None, help="Hosts to mount it on. Every host in the "
                                                 "environment if none are named."),
    nfs41: bool = typer.Option(False, "--nfs41", help="NFS 4.1 instead of NFS 3."),
    read_only: bool = typer.Option(False, "--read-only", help="Mount read-only."),
    vmknic: str = typer.Option(None, "--vmknic",
                               help="Bind the mount to this VMkernel adapter. "
                                    "`host=vmk1` repeated names one per host. "
                                    "`host vmknics` shows which is on which subnet."),
    connections: int = typer.Option(0, "--connections",
                                    help="nConnect: TCP connections per share."),
) -> None:
    """Add an NFS datastore and mount it on hosts.

    The same call as `ds mount`, with the share described rather than read off an existing
    datastore — vSphere has no notion of "a datastore that exists but is mounted nowhere",
    so adding one *is* mounting it on the first host.
    """
    from .. import mounts
    from ..errors import UsageError
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    session = state.session()

    share = mounts.Share(name=name, server=server, folder=folder, nfs41=nfs41,
                         read_only=read_only, vmknic=(vmknic or "") if vmknic and
                         "=" not in (vmknic or "") else "",
                         connections=connections)
    targets = _host_rows(session, hosts)
    if not targets:
        raise UsageError("no hosts in this environment to mount it on")

    # `--vmknic host=vmk1` names one adapter per host; a bare `--vmknic vmk1` is all of
    # them. The two spellings exist because a cluster whose hosts number their adapters
    # differently is the ordinary case, not the exotic one.
    per_host: dict = {}
    if vmknic and "=" in vmknic:
        for pair in vmknic.split(","):
            host_name, _, adapter = pair.partition("=")
            match = next((r for r in targets
                          if r.get("name", "").startswith(host_name.strip())), None)
            if match is None:
                raise UsageError(f"{host_name.strip()} is not one of the hosts named")
            per_host[match["moref"]] = adapter.strip()

    if state.dry_run:
        _mount_plan(state, out, share, targets, per_host)
        return

    plan = mounts.Plan(share=share, hosts=targets, per_host=per_host)
    with render.working(f"mounting {share.name} on {len(targets)} hosts",
                        quiet=state.as_json):
        results = mounts.mount(plan)

    if state.as_json:
        render.print_json({**share.as_json(),
                           "results": [item.as_json() for item in results]})
        return

    failed = _mount_report(out, share, targets, results)
    _mount_tail(out, results, failed)


