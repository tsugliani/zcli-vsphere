"""`env report` — a whole-environment overview: counts, what needs attention, and load.

The command is thin: it gathers one `report.Overview` per environment (behind a spinner,
because the report makes many round trips and a still cursor reads as a hang) and hands it
to a renderer or to `--json`. All the reading lives in `report.py`; all the shaping lives
here, so the two surfaces cannot disagree about what the environment's state is.
"""
from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import render, report, theme
from ..objects import human_bytes, marker, plural
from .env_cmds import app as env_app

_SEVERITY_STYLE = {"critical": "crit", "warning": "warn", "info": "info"}
NETWORK_LIMIT = 12   # busiest portgroups shown; the rest are one "and N more" line


@env_app.command("report")
def env_report(ctx: typer.Context) -> None:
    """A whole-environment overview — inventory, what needs attention, capacity and load.

    Read-only, and read-heavy: alarms, host and vSAN health, datastore and cluster load,
    snapshots and recent tasks in one pass. Runs against the current environment, a
    comma-separated `-e a,b`, or every registered one with `--all-envs`. `--json` gives the
    whole thing as a document — a single object for one environment, an array for several.
    """
    from . import state_of

    state = state_of(ctx)
    # An empty list is the ordinary single-environment run: `None` resolves the default
    # environment lazily, exactly as the list views do.
    names = state.env_names() or [None]
    overviews = []
    for name in names:
        try:
            session = state.session(name)
        except Exception as exc:  # noqa: BLE001 - one environment down is a line, not the end
            overviews.append(report.Overview(
                env=name or "default", reachable=False,
                error=getattr(exc, "message", None) or str(exc)))
            continue
        label = name or getattr(session.env, "name", "") or "env"
        with render.working(f"Gathering {label} data …") as tick:
            overviews.append(report.overview(
                session, label,
                progress=lambda text, label=label, tick=tick: tick(f"{label} · {text} …")))

    if state.as_json:
        payload = [_overview_json(over) for over in overviews]
        render.print_json(payload[0] if len(payload) == 1 else payload)
        return

    out = render.console()
    for over in overviews:
        _render(out, over)


def _render(out, over: report.Overview) -> None:
    """One environment's overview: header, counts, NEEDS ATTENTION, CAPACITY & USAGE."""
    out.print()
    head = Text()
    head.append(f"{over.env}  ", style=f"bold {theme.ENV}")
    head.append(over.vcenter, style="ink")
    if over.version:
        head.append(f"  ·  vSphere {over.version}", style="muted")
        if over.build:
            head.append(f" ({over.build})", style="muted")
    out.print(Padding(head, (0, 0, 1, 2)))

    if not over.reachable:
        out.print(Padding(Text(f"{theme.WARN} unreachable — {over.error}", style="crit"),
                          (0, 0, 1, 2)))
        return

    counts = Text("  ".join([
        plural(over.hosts, "host"), plural(over.clusters, "cluster"),
        f"{over.vms_on} on / {over.vms_off} off",
        plural(over.datastores, "datastore"), plural(over.templates, "template"),
    ]), style="muted")
    if over.running_tasks:
        counts.append(f"  ·  {plural(over.running_tasks, 'task')} running", style="muted")
    if over.snapshots.total:
        size = (f", {human_bytes(over.snapshots.total_bytes)}"
                if over.snapshots.total_bytes else "")
        counts.append(f"  ·  {plural(over.snapshots.total, 'snapshot')}"
                      f" ({over.snapshots.oldest_days}d oldest{size})", style="muted")
    out.print(Padding(counts, (0, 0, 1, 2)))

    _render_compute(out, over)
    _render_storage(out, over)
    _render_networks(out, over)
    _render_attention(out, over)


def _render_attention(out, over: report.Overview) -> None:
    attention = over.attention
    label = f"NEEDS ATTENTION  ({len(attention)})" if attention else "NEEDS ATTENTION"
    out.print(Padding(Text(label, style="muted"), (0, 0, 1, 2)))
    if not attention:
        out.print(Padding(Text(f"{theme.OK} nothing — everything reads nominal",
                               style="info"), (0, 0, 1, 2)))
        return
    grid = render.grid(padding=(0, 2))
    grid.add_column("SEVERITY")
    grid.add_column("WHAT")
    grid.add_column("SUBJECT")
    grid.add_column("REASON", no_wrap=False, overflow="fold")
    for finding in attention:
        grid.add_row(
            Text(finding.severity, style=_SEVERITY_STYLE.get(finding.severity, "ink")),
            Text(finding.category, style="muted"),
            Text(finding.subject, style="ink"),
            _reason_text(finding))
    out.print(Padding(grid, (0, 0, 1, 2)))


def _age_style(days: int) -> str:
    """A snapshot age, coloured by how far past a sane life it is — 15 days is already bad."""
    return "crit" if days >= 90 else "warn" if days >= 30 else "info" if days >= 15 else "muted"


def _size_style(size: int | None) -> str:
    """A snapshot's size, coloured — a redo log this big is a restore that takes hours."""
    if not size:
        return "muted"
    gb = size / 1024 ** 3
    return "crit" if gb >= 100 else "warn" if gb >= 20 else "info" if gb >= 5 else "muted"


def _reason_text(finding: report.Finding) -> Text:
    """A finding's reason — with a snapshot's age and size each coloured by how bad it is,
    so the year-old 300 GB redo log reads worse than the fortnight-old one beside it."""
    if finding.category == "snapshot" and finding.age_days:
        text = Text("snapshot ", style="muted")
        text.append(f"{finding.age_days}d", style=_age_style(finding.age_days))
        text.append(" old", style="muted")
        if finding.size:
            text.append(" · ", style="muted")
            text.append(human_bytes(finding.size), style=_size_style(finding.size))
        return text
    return Text(finding.reason, style="muted")


def _render_compute(out, over: report.Overview) -> None:
    """COMPUTE — the vCenter, its clusters, and their hosts as a tree with load bars."""
    if not over.cluster_usage:
        return
    from .. import config

    out.print(Padding(Text("COMPUTE", style="muted"), (0, 0, 1, 2)))
    settings = config.settings()
    width = render.console().width

    # A tree rooted at the vCenter, clusters hanging off it and hosts off each cluster, so a
    # top-level cluster no longer reads as a stray child of nothing. Each row is marked with
    # its object-type icon — the same `objects.marker` the lists use — because for a person a
    # glyph says "cluster" or "host" faster than the indentation does; a script reads `--json`
    # and never sees this. The vCenter is a **label only**: it has no load of its own, and
    # summing separate clusters into one number is not a reading that means anything.
    nodes = [(depth, node)
             for cluster in over.cluster_usage
             for depth, node in [(0, cluster), *((1, host) for host in cluster.hosts)]]
    if nodes:
        stems = render.tree_prefixes([depth for depth, _node in nodes], indent="  ")
        node_list = [node for _depth, node in nodes]
        # `+ 6`: four cells for the type icon, two for the gap before the bars.
        column = render.tree_column(stems, [node.name for node in node_list]) + 6
        dens_w = max((len(_density(node)) for node in node_list), default=0)
        shr_w = max((len(f"  shr {node.shared_gb:.0f}G")
                     for node in node_list if node.shared_gb >= 1), default=0)
        # Three bars share the line — cpu, memory consumed, memory active — so each takes a
        # third of what is left after the name column, the labels, a host's shared figure and
        # a cluster's density. Each bar's own percentage carries its number; the absolute GHz
        # and GB are one command away and would only crowd the line.
        #
        # Three bars where they fit at the bar's floor, two where they do not, one, then
        # none — the way the vApp page gives up its bars. The floor used to win instead:
        # a 120-column terminal with a 22-character host name was two cells short of three
        # six-cell bars, the bars were drawn at six anyway, and the cluster's `mem 0.5:1`
        # wrapped onto a line of its own. The density is what stays, because the ratios
        # are what the row is read for; a bar at its floor is barely a bar.
        room = width - column - shr_w - dens_w
        gauges = next((n for n in (3, 2, 1) if (room - _GAUGE_FIXED[n]) // n >= theme.BAR_MIN), 0)
        cells = theme.bar_cells((room - _GAUGE_FIXED[gauges]) // gauges, settings) if gauges else 0

        root_line = Text("  ", style=theme.LINE)
        root_line.append_text(marker("vc"))
        root_line.append(over.vcenter or over.env or "vCenter", style="ink")
        out.print(root_line)
        for (depth, node), stem in zip(nodes, stems, strict=True):
            line = Text(stem, style=theme.LINE)
            line.append_text(marker("cl" if depth == 0 else "h"))
            line.append(f"{node.name:<{column - len(stem) - 4}}", style="ink")
            _append_load(line, node, cells, gauges)
            out.print(line)

    out.print()


def _render_storage(out, over: report.Overview) -> None:
    """STORAGE — datastores grouped by kind, fullest first, with a fullness bar."""
    if not over.datastore_usage:
        return
    import itertools

    from .. import config

    out.print(Padding(Text("STORAGE", style="muted"), (0, 0, 1, 2)))
    settings = config.settings()
    width = render.console().width
    store_width = max(len(u.name) for u in over.datastore_usage) + 2
    fig_w = max(len(f"{human_bytes(u.used)} / {human_bytes(u.total)}")
                for u in over.datastore_usage)
    ds_cells = theme.bar_cells(max(6, width - store_width - fig_w - 37), settings)
    # Grouped by kind — vSAN, NFS, the shared VMFS LUNs, local VMFS — because they are
    # different failure domains and a reader scans one kind at a time. The `prov` figure is
    # storage consolidation: provisioned over capacity, coloured once the thin disks could
    # outgrow the datastore.
    for kind, group in itertools.groupby(over.datastore_usage, key=lambda u: u.kind):
        out.print(Text(f"  {kind}", style="muted"))
        for store in group:
            line = Text("    ", style=theme.LINE)
            line.append_text(marker("ds"))
            line.append(f"{store.name:<{store_width}}", style="ink")
            line.append(_gauge(store.percent, ds_cells), style=theme.gradient(store.percent))
            line.append(f"  {human_bytes(store.used)} / {human_bytes(store.total)}",
                        style="muted")
            over_style = ("crit" if store.overcommit >= report.DS_OVERCOMMIT_CRIT
                          else "warn" if store.overcommit >= report.DS_OVERCOMMIT else "muted")
            line.append(f"  · overcommit {store.overcommit:.1f}:1", style=over_style)
            out.print(line)
    out.print()


def _render_networks(out, over: report.Overview) -> None:
    """NETWORKS — the busiest portgroups, by the number of VMs connected to each."""
    if not over.networks:
        return
    from .. import config

    out.print(Padding(Text("NETWORKS", style="muted"), (0, 0, 1, 2)))
    settings = config.settings()
    width = render.console().width
    shown = over.networks[:NETWORK_LIMIT]
    name_w = max(len(net.name) for net in shown) + 2
    peak = max(net.vms for net in shown)
    cells = theme.bar_cells(max(6, width - name_w - 18), settings)
    for net in shown:
        line = Text("  ", style=theme.LINE)
        line.append_text(marker("pg"))
        line.append(f"{net.name:<{name_w}}", style="ink")
        line.append(theme.bar(net.vms / peak * 100 if peak else 0, cells), style=theme.CYAN)
        line.append(f"  {plural(net.vms, 'VM')}", style="muted")
        out.print(line)
    extra = len(over.networks) - len(shown)
    if extra:
        out.print(Text(f"       … and {extra} more", style="muted"))
    out.print()


def _density(node: report.NodeUsage) -> str:
    """The density text a cluster carries, used to measure its width; empty for a host."""
    if not node.vms:
        return ""
    return (f"  ·  {node.vms} VMs · cpu {node.cpu_consolidation:.1f}:1"
            f" · mem {node.mem_consolidation:.1f}:1")


def _ratio_style(value: float, warn: float, crit: float) -> str:
    """A consolidation ratio coloured by how packed it is — calm, then amber, then red."""
    return "crit" if value >= crit else "warn" if value >= warn else "info"


def _append_density(line: Text, node: report.NodeUsage) -> None:
    """A cluster's VM count and cpu/memory consolidation, each ratio coloured by its risk so
    an overcommitted cluster stands out from a comfortable one."""
    if not node.vms:
        return
    line.append(f"  ·  {node.vms} VMs · cpu ", style="muted")
    line.append(f"{node.cpu_consolidation:.1f}:1",
                style=_ratio_style(node.cpu_consolidation, 4.0, 6.0))
    line.append(" · mem ", style="muted")
    line.append(f"{node.mem_consolidation:.1f}:1",
                style=_ratio_style(node.mem_consolidation, 1.25, 1.5))


# What a row spends on its gauges besides the bars themselves, by how many it draws: the
# labels (`cpu `, `   mem `, `   act `), five cells of `  NN%` after each bar, and one of
# slack. Measured from the strings `_append_load` writes, so the budget and the row agree.
_GAUGE_FIXED = {
    0: 0,
    1: len("cpu ") + 5 + 1,
    2: len("cpu ") + len("   mem ") + 10 + 1,
    3: len("cpu ") + len("   mem ") + len("   act ") + 15 + 1,
}


def _append_load(line: Text, node: report.NodeUsage, cells: int, gauges: int = 3) -> None:
    """The cpu, memory-consumed and memory-active gauges, on one line — the gap between the
    last two is the reclaimable memory — with a cluster's density figures after them.
    `gauges` is how many of the three the width holds, left to right."""
    if gauges >= 1:
        line.append("cpu ", style="muted")
        line.append(_gauge(node.cpu.percent, cells), style=theme.gradient(node.cpu.percent))
    if gauges >= 2:
        line.append("   mem ", style="muted")
        line.append(_gauge(node.memory.percent, cells),
                    style=theme.gradient(node.memory.percent))
    if gauges >= 3:
        line.append("   act ", style="muted")
        active = node.active.percent if node.active else 0.0
        line.append(_gauge(active, cells), style=theme.gradient(active))
    if node.shared_gb >= 1:
        line.append(f"  shr {node.shared_gb:.0f}G", style="muted")
    _append_density(line, node)


def _gauge(percent: float, cells: int) -> str:
    return theme.bar_pct(percent, cells)


def _node_json(node: report.NodeUsage) -> dict:
    """A cluster or host's load — CPU in MHz, memory in MB, per the units convention."""
    data = {
        "name": node.name,
        "cpu_usage_mhz": round(node.cpu.used),
        "cpu_capacity_mhz": round(node.cpu.total),
        "cpu_used_percent": round(node.cpu.percent, 1),
        "consumed_memory_mb": round(node.memory.used * 1024),
        "memory_capacity_mb": round(node.memory.total * 1024),
        "memory_used_percent": round(node.memory.percent, 1),
    }
    if node.active is not None:
        data["active_memory_mb"] = round(node.active.used * 1024)
        data["active_memory_percent"] = round(node.active.percent, 1)
    if node.shared_gb:
        data["shared_memory_mb"] = round(node.shared_gb * 1024)
    if node.pcores:
        data["vms"] = node.vms
        data["vcpus"] = node.vcpus
        data["physical_cores"] = node.pcores
        data["cpu_consolidation_ratio"] = round(node.cpu_consolidation, 2)
        data["allocated_memory_mb"] = node.vmem_mb
        data["physical_memory_mb"] = node.pmem_mb
        data["memory_consolidation_ratio"] = round(node.mem_consolidation, 2)
    return data


def _overview_json(over: report.Overview) -> dict:
    """The overview as a document: full values, keys aligned to the vSphere property and an
    explicit unit — bytes for a datastore, MHz for cluster CPU, MB for cluster memory."""
    return {
        "env": over.env,
        "vcenter": over.vcenter,
        "version": over.version or None,
        "build": over.build or None,
        "reachable": over.reachable,
        "error": over.error or None,
        "counts": {
            "hosts": over.hosts,
            "clusters": over.clusters,
            "vms_on": over.vms_on,
            "vms_off": over.vms_off,
            "datastores": over.datastores,
            "templates": over.templates,
            "running_tasks": over.running_tasks,
        },
        "snapshots": {
            "total": over.snapshots.total,
            "total_bytes": over.snapshots.total_bytes,
            "oldest_days": over.snapshots.oldest_days,
            "oldest_vm": over.snapshots.oldest_vm or None,
        },
        "attention": [
            {"severity": f.severity, "category": f.category,
             "subject": f.subject, "reason": f.reason}
            for f in over.attention
        ],
        "usage": {
            "clusters": [
                {**_node_json(c), "hosts": [_node_json(h) for h in c.hosts]}
                for c in over.cluster_usage
            ],
            "datastores": [
                {"name": u.name,
                 "kind": u.kind,
                 "used_bytes": round(u.used),
                 "capacity_bytes": round(u.total),
                 "used_percent": round(u.percent, 1),
                 "provisioned_bytes": round(u.provisioned),
                 "overcommit_ratio": round(u.overcommit, 2)}
                for u in over.datastore_usage
            ],
        },
        "networks": [{"name": net.name, "vms": net.vms} for net in over.networks],
    }
