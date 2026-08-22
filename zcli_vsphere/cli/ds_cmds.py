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


def _host_rows(session, wanted: list[str] | None, *, missing_from=None) -> list[dict]:
    """The hosts named, or every host that is missing this datastore.

    Named hosts are resolved rather than matched on the string, so `esxi11` reaches
    `esxi11.cloud.zpod.io` the way it does everywhere else in this tool.
    """
    from .. import mounts
    from ..errors import NotFound

    if wanted:
        rows = inventory.rows_for(session, "h")
        found = []
        for name in wanted:
            try:
                found.append(inventory.resolve_one(session, name, "h"))
                continue
            except NotFound:
                # `esxi12` for `esxi12.cloud.zpod.io`: a host's name is its FQDN and
                # nobody types the domain when every host in the cluster shares it. Only
                # when it is unambiguous — two hosts starting the same way is a question,
                # not a guess.
                short = [row for row in rows
                         if row.get("name", "").split(".", 1)[0] == name.strip()]
                if len(short) != 1:
                    raise
                found.append(short[0])
        return found
    if missing_from is not None:
        return mounts.hosts_without(session, missing_from)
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
            ("protocol", share.protocol, theme.VERSION),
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
        line.append(f"via {adapter}" if adapter else "any adapter", style=theme.MAC)
        out.print(line)
    out.print(Padding(
        Text(f"{len(rows)} host(s) · nothing was changed", style="muted"), (1, 0, 1, 2)))


def _mount_report(out, share, rows: list[dict], results: list) -> int:
    """One line per host, and the tally. Returns how many failed."""
    out.print()
    out.print(Padding(
        Text("mounting ", style="muted") + Text(share.name, style=f"bold {theme.INK}")
        + Text(f"  {share.server}:{share.folder}", style=theme.MUTED)
        + Text(f"  {share.protocol}", style=theme.VERSION)
        + (Text(f"  via {share.vmknic}", style=theme.MAC) if share.vmknic else Text("")),
        (0, 0, 1, 2)))

    width = max([len(r.get("name", "")) for r in rows] or [10])
    failed = 0
    for outcome in results:
        line = Text("  ")
        line.append(f"{outcome.host:<{width + 2}}", style="ink")
        if outcome.ok:
            line.append(f"{theme.OK} ", style="ok")
            line.append(outcome.detail or "mounted", style="ok")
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
                               help="Bind the mount to this VMkernel adapter."),
) -> None:
    """Mount an existing NFS datastore on hosts that do not have it.

    The share's details — server, path, protocol, access mode — are read off the datastore
    itself rather than asked for again, so the second host mounts *the same share* as the
    first by construction. With no hosts named it goes to every host in the environment
    that is missing it, which is the question this command exists to answer.

    There is no unmount, here or anywhere in this tool: a datastore with a running VM on it
    is not recoverable from this side of the API, and the operation reads identically to
    the safe one right up until it does not.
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
                                    "`host=vmk1` repeated names one per host."),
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


@ds_app.command("vmknics")
def ds_vmknics(ctx: typer.Context,
               hosts: list[str] = typer.Argument(None, help="Hosts. All of them if none "
                                                            "are named.")) -> None:
    """Which VMkernel adapters each host has, for binding a mount to one."""
    from .. import mounts
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    rows = _host_rows(session, hosts)
    found = [{"host": row.get("name"), "moref": row.get("moref"),
              "vmknics": mounts.vmknics(row["obj"])} for row in rows]

    if state.as_json:
        render.print_json(found)
        return

    out = render.console()
    out.print()
    width = max([len(item["host"] or "") for item in found] or [10])
    for item in found:
        line = Text("  ")
        line.append(f"{item['host']:<{width + 2}}", style="ink")
        line.append("  ".join(item["vmknics"]) or theme.DASH, style=theme.MAC)
        out.print(line)
    out.print(Padding(Text(f"  {len(found)} hosts", style="muted"), (1, 0, 1, 0)))


