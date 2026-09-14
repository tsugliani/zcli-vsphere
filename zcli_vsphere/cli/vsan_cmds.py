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

from .. import config, inventory, render, theme, vsan
from ..errors import UsageError
from ..objects import marker, plural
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
                           "groups": [{"name": g.name, "health": g.health,
                                       "checks": [{"name": c.name, "health": c.health,
                                                   "reason": c.reason} for c in g.checks]}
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

    # Why a group is not green: the failing checks, each with the reason vCenter gives. A
    # colour on its own is not something an operator can act on — the finding beside it is.
    attention = report.attention()
    if attention:
        out.print(Padding(Text("NEEDS ATTENTION", style="muted"), (0, 0, 1, 2)))
        for group_name, check in attention:
            head = Text()
            head.append(f"{check.health:<8}", style=theme.state_colour(check.health))
            head.append(f"{group_name} · ", style="muted")
            head.append(check.name, style="ink")
            out.print(Padding(head, (0, 0, 0, 2)))
            if check.reason:
                out.print(Padding(Text(check.reason, style="muted"), (0, 0, 0, 12)))
        out.print()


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
        render.print_json({
            "name": cap.cluster, "capacity_bytes": cap.total_bytes,
            "free_bytes": cap.free_bytes, "used_bytes": cap.used_bytes,
            "used_percent": round(cap.used_fraction * 100, 1),
            "physical_used_bytes": cap.physical_used_bytes,
            "dedup_saving_bytes": cap.dedup_saving_bytes,
            "compression_saving_bytes": cap.compression_saving_bytes,
            "by_type": [{"object_type": entry.obj_type, "used_bytes": entry.used_bytes}
                        for entry in cap.by_type]})
        return

    out = render.console()
    settings = config.settings()
    width = render.console().width
    out.print()
    pct = cap.used_fraction * 100
    colour = "red" if cap.used_fraction >= 0.85 else "yellow" if cap.used_fraction >= 0.75 else "green"
    out.print(Padding(Text.assemble(
        (cap.cluster + "   ", "ink"),
        (f"{_size(cap.used_bytes)} of {_size(cap.total_bytes)} used   ", "muted"),
        (f"{pct:.0f}%", theme.state_colour(colour)),
        (f"    {_size(cap.free_bytes)} free", "muted")), (0, 0, 1, 2)))
    out.print(Padding(Text(theme.bar(pct, theme.bar_cells(width - 8, settings)),
                           style=theme.gradient(pct)), (0, 0, 1, 2)))

    # What is physically on disk after dedup and compression, and what those two saved.
    if cap.physical_used_bytes:
        line = Text(f"{_size(cap.physical_used_bytes)} physically on disk", style="ink")
        if cap.saving_bytes:
            line.append(f"   dedup + compression saved {_size(cap.saving_bytes)}"
                        f"  ({cap.saving_ratio:.1f}:1)", style=theme.GREEN)
        out.print(Padding(line, (0, 0, 1, 2)))

    # Where the space actually goes, biggest first — the reading a bare "used" hides.
    shown = [entry for entry in cap.by_type if entry.used_bytes][:8]
    if shown:
        out.print(Padding(Text("BY OBJECT TYPE", style="muted"), (0, 0, 1, 2)))
        name_w = max(len(entry.obj_type) for entry in shown) + 2
        peak = max(entry.used_bytes for entry in shown)
        cells = theme.bar_cells(width - name_w - 20, settings)
        for entry in shown:
            row = Text(f"  {entry.obj_type:<{name_w}}", style="ink")
            row.append(theme.bar(entry.used_bytes / peak * 100 if peak else 0, cells),
                       style=theme.CYAN)
            row.append(f"  {_size(entry.used_bytes)}", style="muted")
            out.print(row)
        out.print()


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
        render.print_json({
            "name": report.cluster, "architecture": report.architecture,
            "groups": [
                {"host": group.host, "kind": group.kind,
                 "capacity_bytes": group.capacity_bytes,
                 "disks": [{"name": disk.name, "tier": disk.tier,
                            "capacity_bytes": disk.capacity_bytes, "state": disk.state,
                            "encrypted": disk.encrypted} for disk in group.disks]}
                for group in report.groups]})
        return

    out = render.console()
    out.print()
    # A tree, host to disk group/pool to disk: a flat list said "which disks" but not the
    # shape a reader is checking — which cache disk fronts which capacity disks, and which
    # group a failed disk takes down with it.
    rows: list[tuple[int, str, object]] = []
    hosts: dict[str, list] = {}
    for group in report.groups:
        hosts.setdefault(group.host, []).append(group)
    for host, groups in hosts.items():
        rows.append((0, "host", host))
        for group in groups:
            rows.append((1, "group", group))
            for disk in group.disks:
                rows.append((2, "disk", disk))
    stems = render.tree_prefixes([depth for depth, _kind, _obj in rows], indent="  ")
    for (_depth, kind, obj), stem in zip(rows, stems, strict=True):
        line = Text(stem, style=theme.LINE)
        if kind == "host":
            line.append_text(marker("h"))
            line.append(str(obj), style="ink")
        elif kind == "group":
            line.append(obj.kind, style="ink")
            line.append(f"  ·  {_size(obj.capacity_bytes)} usable · "
                        f"{plural(len(obj.disks), 'disk')}", style="muted")
        else:
            glyph, colour = _disk_glyph(obj.state)
            line.append(f"{glyph} ", style=colour)
            line.append(f"{obj.tier:<11}", style="muted")
            line.append(f"{_size(obj.capacity_bytes):>10}   ", style="ink")
            line.append(obj.name, style="muted")
            if obj.state not in ("mounted", "ok"):
                line.append(f"  · {obj.state}", style=theme.state_colour("red"))
            if obj.encrypted:
                line.append("  · encrypted", style="muted")
        out.print(line)
    unit = "group" if report.architecture == "OSA" else "pool"
    raw = sum(disk.capacity_bytes for disk in report.disks)
    out.print(Padding(Text(
        f"{plural(len(report.disks), 'disk')} in {plural(len(report.groups), unit)} · "
        f"{report.architecture} · {_size(raw)} raw", style="muted"), (1, 0, 1, 2)))


def _disk_glyph(state: str) -> tuple[str, str]:
    """A disk's status as a coloured mark: healthy, absent, or failed."""
    if state == "error":
        return "✗", theme.RED
    if state in ("unmounted", "off"):
        return "○", theme.AMBER
    return "●", theme.GREEN
