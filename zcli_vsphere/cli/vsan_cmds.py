"""vSAN cluster status: health, capacity, resync and disks.

Read-only windows onto the vSAN management service — see :mod:`zcli_vsphere.vsan` for why it
is a second endpoint and how its version is negotiated. Each verb takes a cluster, or finds
the one vSAN cluster when a lab has exactly one, and refuses a cluster that is not running
vSAN by name rather than printing an empty table.
"""
from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, render, theme, vsan
from ..errors import UsageError
from .apps import vsan_app

_UNIT = ((1024**4, "TiB"), (1024**3, "GiB"), (1024**2, "MiB"), (1024, "KiB"))


def _size(num: int) -> str:
    for scale, unit in _UNIT:
        if num >= scale:
            return f"{num / scale:.2f} {unit}"
    return f"{num} B"


def _resolve_cluster(session, name: str | None):
    """The named cluster, or the one vSAN cluster when a lab has exactly one."""
    if name:
        return inventory.resolve_one(session, name, "cl")["obj"]
    vsan_clusters = [r["obj"] for r in inventory.rows_for(session, "cl")
                     if vsan.is_vsan(r["obj"])]
    if len(vsan_clusters) == 1:
        return vsan_clusters[0]
    if not vsan_clusters:
        raise UsageError("no vSAN cluster on this vCenter")
    raise UsageError("more than one vSAN cluster — name one: "
                     + ", ".join(c.name for c in vsan_clusters))


def _cluster_or_exit(session, name: str | None):
    try:
        return _resolve_cluster(session, name)
    except vsan.NotAVsanCluster as exc:
        raise UsageError(str(exc)) from exc


# ── health ───────────────────────────────────────────────────────────────────


@vsan_app.command("health")
def vsan_health(ctx: typer.Context, cluster: str = typer.Argument(None)) -> None:
    """The vSAN Skyline-health rollup: overall, and a colour per check group."""
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    obj = _cluster_or_exit(session, cluster)
    try:
        report = vsan.health(session, obj)
    except vsan.NotAVsanCluster as exc:
        raise UsageError(str(exc)) from exc

    if state.as_json:
        render.print_json({"name": report.cluster, "overall": report.overall,
                           "groups": [{"name": g.name, "health": g.health}
                                      for g in report.groups]})
        return

    out = render.console()
    out.print()
    out.print(Padding(Text.assemble(
        (report.cluster + "  ", "ink"),
        (report.overall.upper(), theme.state_colour(report.overall))), (0, 0, 1, 2)))
    grid = render.grid(padding=(0, 1))
    grid.add_column("CHECK", width=40, no_wrap=False, overflow="fold")
    grid.add_column("HEALTH")
    for group in report.groups:
        grid.add_row(Text(group.name, style="ink"),
                     Text(group.health, style=theme.state_colour(group.health)))
    out.print(Padding(grid, (0, 0, 1, 2)))


# ── capacity ─────────────────────────────────────────────────────────────────


@vsan_app.command("capacity")
def vsan_capacity(ctx: typer.Context, cluster: str = typer.Argument(None)) -> None:
    """Raw datastore capacity: total, free and used, coloured by how full it is."""
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    obj = _cluster_or_exit(session, cluster)
    try:
        cap = vsan.capacity(session, obj)
    except vsan.NotAVsanCluster as exc:
        raise UsageError(str(exc)) from exc

    if state.as_json:
        render.print_json({"name": cap.cluster, "capacity_bytes": cap.total_bytes,
                           "free_bytes": cap.free_bytes, "used_bytes": cap.used_bytes,
                           "used_percent": round(cap.used_fraction * 100, 1)})
        return

    out = render.console()
    out.print()
    pct = cap.used_fraction * 100
    colour = "red" if cap.used_fraction >= 0.85 else (
        "yellow" if cap.used_fraction >= 0.75 else "green")
    out.print(Padding(Text.assemble(
        (cap.cluster + "  ", "ink"),
        (f"{_size(cap.used_bytes)} of {_size(cap.total_bytes)} used  ", "muted"),
        (f"({pct:.0f}%)", theme.state_colour(colour))), (0, 0, 0, 2)))
    out.print(Padding(Text(f"{_size(cap.free_bytes)} free", style="muted"), (0, 0, 1, 2)))


# ── resync ───────────────────────────────────────────────────────────────────


@vsan_app.command("resync")
def vsan_resync(ctx: typer.Context, cluster: str = typer.Argument(None)) -> None:
    """What vSAN is still rebuilding — objects and bytes left, with an ETA when it has one."""
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    obj = _cluster_or_exit(session, cluster)
    try:
        res = vsan.resync(session, obj)
    except vsan.NotAVsanCluster as exc:
        raise UsageError(str(exc)) from exc

    if state.as_json:
        render.print_json({"name": res.cluster, "active": res.active,
                           "objects": res.objects, "remaining_bytes": res.remaining_bytes,
                           "eta_seconds": res.eta_seconds})
        return

    out = render.console()
    out.print()
    if not res.active:
        out.print(Padding(Text.assemble((res.cluster + "  ", "ink"),
                          ("no resync in progress", theme.state_colour("green"))),
                          (0, 0, 1, 2)))
        return
    eta = f"  ETA {res.eta_seconds // 60} min" if res.eta_seconds else ""
    out.print(Padding(Text.assemble(
        (res.cluster + "  ", "ink"),
        (f"{res.objects} objects, {_size(res.remaining_bytes)} left{eta}",
         theme.state_colour("yellow"))), (0, 0, 1, 2)))


# ── disks ────────────────────────────────────────────────────────────────────


@vsan_app.command("disks")
def vsan_disks(ctx: typer.Context, cluster: str = typer.Argument(None)) -> None:
    """Every physical disk vSAN owns, host by host — OSA disk groups or ESA storage pools."""
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    obj = _cluster_or_exit(session, cluster)
    try:
        report = vsan.disks(session, obj)
    except vsan.NotAVsanCluster as exc:
        raise UsageError(str(exc)) from exc

    if state.as_json:
        render.print_json({"name": report.cluster, "architecture": report.architecture,
                           "disks": [{"host": d.host, "name": d.name, "tier": d.tier,
                                      "capacity_bytes": d.capacity_bytes, "state": d.state}
                                     for d in report.disks]})
        return

    out = render.console()
    out.print()
    grid = render.grid(padding=(0, 1))
    grid.add_column("HOST", width=28, no_wrap=False, overflow="fold")
    grid.add_column("TIER")
    grid.add_column("DISK", no_wrap=False, overflow="fold")
    grid.add_column("SIZE", justify="right")
    grid.add_column("STATE")
    for disk in report.disks:
        grid.add_row(Text(disk.host, style="ink"), Text(disk.tier, style="muted"),
                     Text(disk.name, style="muted"), Text(_size(disk.capacity_bytes), style="ink"),
                     Text(disk.state, style=theme.state_colour(disk.state)))
    out.print(Padding(grid, (0, 0, 1, 2)))
    total = sum(d.capacity_bytes for d in report.disks)
    out.print(Padding(Text(
        f"{len(report.disks)} disks · {report.architecture} · {_size(total)} raw",
        style="muted"), (0, 0, 1, 2)))
