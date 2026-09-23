"""`cluster vsphere-ha` — enable, disable, reset and inspect vSphere HA on a cluster.

Enable and disable change only the switch: every other HA parameter — admission control,
host and VM monitoring, the failover policy — is left exactly as it was, because the
reconfigure is a partial one (`ops.start_cluster_ha`). Reset is disable then enable, waiting
at each step for the reconfigure task *and* for the hosts to finish electing a master; the
live table shows both happening. Disable and reset are impacting — they confirm, take `-y`,
support `--dry-run`, and are refused for a cluster on the `protected` list. See AGENTS.md §8b.
"""

from __future__ import annotations

import dataclasses
import time
from dataclasses import dataclass

import typer
from pyVmomi import vim
from rich.padding import Padding
from rich.text import Text

from .. import inventory, objects, ops, pageview, render, theme
from ..errors import TaskFailed, UsageError

app = typer.Typer(no_args_is_help=True)

# How long a single step may take before it is called a failure: the reconfigure task plus
# the host re-election after it. Ninety seconds is generous for a handful of hosts; a host
# partitioned from the others that never elects is the case this stops from hanging forever.
STEP_TIMEOUT = 90

# The `dasHostState.state` values that mean the HA agent has finished and taken a side.
_ELECTED = {"master", "connectedToMaster"}


@dataclass
class _Host:
    moref: str
    name: str
    state: str           # runtime.dasHostState.state
    connected: bool
    maintenance: bool

    @property
    def eligible(self) -> bool:
        """A host HA can actually configure: connected, and not parked in maintenance."""
        return self.connected and not self.maintenance


# ── reading the cluster and its hosts ────────────────────────────────────────


_HOST_PROPS = ("name", "runtime.dasHostState.state", "runtime.connectionState",
               "runtime.inMaintenanceMode")


def _resolve(session, ref: str) -> dict:
    """The cluster row, with the columns' data on it.

    `resolve_one` names the object; the full listing row (`rows_for`) carries the summary and
    the HA switch the `cluster list` columns read, and the live table draws through those
    exact columns — so we take the listing row and keep the resolved object on it."""
    row = inventory.resolve_one(session, ref, "cl")
    full = next((r for r in inventory.rows_for(session, "cl")
                 if r.get("moref") == row.get("moref")), None)
    return {**(full or {}), **row}


def _as_host(moref: str, rec: dict) -> _Host:
    return _Host(
        moref=str(moref or rec.get("moref", "")),
        name=str(rec.get("name", "?")),
        state=str(rec.get("runtime.dasHostState.state", "") or ""),
        connected=str(rec.get("runtime.connectionState", "")) == "connected",
        maintenance=bool(rec.get("runtime.inMaintenanceMode")),
    )


def _hosts(session, row: dict) -> list[_Host]:
    """Every host's HA agent state.

    Live, straight off `cluster.host` with a fresh `collect_for` — one batched round trip
    per call, which is what the poll makes a few times a second so the election shows
    moving. A recorded fixture's cluster object carries no `.host`, so there we fall back to
    the collected host rows for the morefs the cluster row lists; the fixture does not change
    under us, so the cache is as fresh as anything.
    """
    cluster = row.get("obj")
    mobs = list(getattr(cluster, "host", []) or [])
    if mobs:
        got = session.collect_for(mobs, _HOST_PROPS)
        return [_as_host(getattr(mob, "_moId", ""), got.get(getattr(mob, "_moId", ""), {}))
                for mob in mobs]
    want = {getattr(ref, "_moId", None) for ref in (row.get("host") or [])}
    return [_as_host(host.get("moref", ""), host) for host in inventory.rows_for(session, "h")
            if host.get("moref") in want]


def _settled(hosts: list[_Host], enabled: bool) -> bool:
    """Whether the hosts have finished reacting to the switch.

    Enabling is done when every eligible host has come out of the election on one side or
    the other, with a master among them. Disabling is done when no eligible host is still
    running an agent — HA leaves `dasHostState` empty once it is off. A host in maintenance
    or disconnected is not waited on: it is not HA's to configure right now.
    """
    eligible = [h for h in hosts if h.eligible]
    if not eligible:
        return True
    if enabled:
        return (all(h.state in _ELECTED for h in eligible)
                and any(h.state == "master" for h in eligible))
    return all(h.state not in _ELECTED and h.state != "election" for h in eligible)


def _hosts_json(hosts: list[_Host]) -> list[dict]:
    return [{"name": h.name, "state": h.state or None,
             "role": objects.HA_ROLES.get(h.state, ("", ""))[1] or None,
             "connected": h.connected, "maintenance": h.maintenance} for h in hosts]


# ── the live table ───────────────────────────────────────────────────────────

_FRAMES = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"  # braille dots, as `render.working` spins


def _spin(t: float) -> str:
    return _FRAMES[int(t * 12) % len(_FRAMES)]


def _host_cell(host: _Host, enabled: bool, settled: bool, t: float) -> Text:
    """One host's HA cell: its elected role when settled, a spinner and the phase while not."""
    if not host.connected:
        return Text("disconnected", style="muted")
    if host.maintenance:
        return Text("maintenance", style="muted")
    if settled:
        if not enabled:
            return Text(theme.DASH, style="muted")
        mark, why = objects.HA_ROLES.get(host.state, ("!", objects._spaced_lower(host.state)))
        return Text(f"{mark} {why}", style=theme.role(objects.HA_INK.get(mark, "MUTED")))
    phase = {"election": "electing"}.get(host.state, "configuring" if enabled else "unconfiguring")
    return Text(f"{_spin(t)} {phase}", style="warn")


# The live table *is* `cluster list --tree`: the same columns, drawn by `render.table`, with
# only the HA cell going live. A per-row `_ha` override carries this frame's `(text, style)`;
# where it is unset the normal `cluster_ha_cell` answers, so a host HA is not configuring keeps
# the role it already had. The cell is padded to the HA column's own width so the column does
# not breathe a cell wider and narrower as the words change and shove EVC/VMS/UPTIME about.
_HA_WIDTH = next(c.width for c in objects.CLUSTER.columns if c.header == "HA")


def _live_ha_text(row: dict) -> str:
    live = row.get("_ha")
    text = live[0] if live else objects.cluster_ha_cell(row)
    return f"{text:<{_HA_WIDTH}}"


def _live_ha_style(row: dict) -> str:
    live = row.get("_ha")
    return live[1] if live else objects.cluster_ha_style(row)


# `cluster list`'s own type, with the HA column swapped for the live one — every other column
# is exactly the listing's, so the layout is the listing's.
_LIVE_SPEC = dataclasses.replace(objects.CLUSTER, columns=tuple(
    dataclasses.replace(column, get=_live_ha_text, style=_live_ha_style)
    if column.header == "HA" else column
    for column in objects.CLUSTER.columns))


def _drawn(session, cluster_row: dict) -> list[dict]:
    """The cluster and its hosts as `cluster list --tree` builds them: the hosts stemmed under
    the cluster and cast into the cluster's columns (`_as_a_cluster_row`). Built once; only the
    HA cell is rewritten per frame."""
    from .inv_cmds import _as_a_cluster_row, _under_this_path

    hosts = _under_this_path(session, cluster_row, "h")
    ordered = [(0, cluster_row), *[(1, host) for host in hosts]]
    stems = render.tree_prefixes([level for level, _ in ordered], indent="")
    drawn = []
    for (level, source), stem in zip(ordered, stems, strict=True):
        copy = dict(source)
        copy["name"] = f"{stem}{source.get('name', '?')}" if level else source.get("name", "?")
        if level:
            copy.update(_as_a_cluster_row(source))
            copy["tag"] = "h"
        drawn.append(copy)
    # The cluster's VM total is summed from its hosts, exactly as `cluster list` does — the
    # raw row does not carry one, so its VMS column would sit empty without this.
    drawn[0]["_vms"] = sum(len(host.get("vm") or []) for host in hosts)
    return drawn


def _paint(drawn: list[dict], hosts: list[_Host], *, enabled: bool, task_done: bool,
           settled: bool, t: float):
    """Rewrite this frame's HA cell on each row, then render the listing's own table."""
    by_moref = {host.moref: host for host in hosts}
    for row in drawn:
        if row.get("tag") != "h":
            row["_ha"] = (("on" if enabled else "off", "ok" if enabled else "muted")
                          if task_done else
                          (f"{_spin(t)} {'enabling' if enabled else 'disabling'}", "warn"))
            continue
        host = by_moref.get(row.get("moref"))
        if host is not None:
            row["runtime.dasHostState.state"] = host.state  # keep the fallback cell honest
        if host is None or not host.eligible or (settled and (not enabled or host.state)):
            row["_ha"] = None  # let `cluster_ha_cell` say the role, or the maintenance state
        else:
            phase = "electing" if enabled else "clearing"
            row["_ha"] = (f"{_spin(t)} {phase}", "warn")
    return render.table(_LIVE_SPEC, drawn)


# ── the step: flip the switch, wait for the task and the election ────────────


def _apply_step(session, row: dict, enabled: bool, *, on_frame=None) -> list[_Host]:
    """Flip HA on/off and wait for the reconfigure task, then for the hosts to settle.

    Returns the final host states. Raises `TaskFailed` if the reconfigure errors or the
    hosts do not settle within `STEP_TIMEOUT`. `on_frame(task_done, settled, hosts)` is
    called every loop for the live table; omit it for headless (`--json`) runs.
    """
    handle = ops.start_cluster_ha(row["obj"], enabled)
    deadline = time.monotonic() + STEP_TIMEOUT
    hosts: list[_Host] = []
    last_poll = 0.0
    while True:
        state = handle.info.state
        if state == vim.TaskInfo.State.error:
            raise TaskFailed(handle.info.descriptionId or "reconfigure failed",
                             detail=ops.fault_text(handle.info.error))
        now = time.monotonic()
        if not hosts or now - last_poll >= 1.2:
            hosts = _hosts(session, row)
            last_poll = now
        task_done = state == vim.TaskInfo.State.success
        settled = task_done and _settled(hosts, enabled)
        if on_frame is not None:
            on_frame(task_done, settled, hosts)
        if settled:
            return hosts
        if now > deadline:
            raise TaskFailed(
                f"vSphere HA did not settle within {STEP_TIMEOUT}s",
                detail="a host may be partitioned or unreachable; check `cluster vsphere-ha info`")
        time.sleep(0.12)


def _run(state, row: dict, steps: list[tuple[bool]]) -> None:
    """Run the (enabled,) steps in order.

    A live, redrawing table on a real terminal — the point of the feature. Off a terminal
    (a pipe, `--json`, `--quiet`) the table would be either a corrupted payload or a screen
    of repeated frames, so the steps run headless and the settled state is stated once: the
    JSON document under `--json`, one final table otherwise, nothing under `--quiet`.
    """
    session = state.session()
    name = str(row.get("name", "?"))
    out = render.console()
    drawn = _drawn(session, row)

    if not out.is_terminal or state.as_json or state.quiet:
        hosts: list[_Host] = []
        enabled = True
        for (enabled,) in steps:
            hosts = _apply_step(session, row, enabled)
        if state.as_json:
            render.print_json({"cluster": name, "moref": row["moref"],
                               "enabled": enabled, "hosts": _hosts_json(hosts)})
        elif not state.quiet:
            out.print()
            out.print(Padding(_paint(drawn, hosts, enabled=enabled, task_done=True,
                                     settled=True, t=0), (0, 0, 0, 2)))
            out.print()
        return

    from rich.live import Live

    out.print()
    with Live(console=out, refresh_per_second=12, transient=False) as live:
        for (enabled,) in steps:
            start = time.monotonic()

            def frame(task_done, settled, hosts, _enabled=enabled, _start=start):
                live.update(Padding(_paint(drawn, hosts, enabled=_enabled, task_done=task_done,
                                           settled=settled, t=time.monotonic() - _start),
                                    (0, 0, 0, 2)))

            _apply_step(session, row, enabled, on_frame=frame)
    out.print()


# ── info: read-only ──────────────────────────────────────────────────────────


def _print_section(out, title: str, rows: list[tuple]) -> None:
    out.print(Text(f"  {title}", style=f"bold {theme.CYAN}"))
    width = max((len(str(label)) for label, *_ in rows if label), default=0) + 2
    for label, value, *rest in rows:
        line = Text(f"    {str(label):<{width}}", style="muted")
        colour = rest[0] if rest else None
        if isinstance(value, Text):
            line.append_text(value)
        else:
            # `theme.INK`, not `"default"`: Rich's HTML export (the form the website embeds)
            # renders an unstyled value as black — `var(--c-000000)` — which is a black smear
            # on the terminal ground, while the SVG export happened to render it light. INK is
            # the light the command line itself is drawn in, and it is one colour on both.
            line.append(str(value), style=colour or theme.INK)
        out.print(line)
    out.print()


@app.command("info")
def ha_info(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Cluster name, path or moref."),
) -> None:
    """Show vSphere HA on a cluster: whether it is on, its policy, and each host's role."""
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    row = _resolve(session, ref)
    cluster = row["obj"]
    enabled = ops.cluster_ha_enabled(cluster)
    hosts = _hosts(session, row)

    options = _ha_options(cluster)
    heartbeat = _heartbeat_datastores(session, cluster) if enabled else []
    if state.as_json:
        render.print_json({"cluster": row.get("name"), "moref": row["moref"],
                           "enabled": enabled,
                           # As strings: an advanced option is an opaque config knob, and a
                           # live vCenter types `das.*` bools as bools while the recorded
                           # estate stored them as text — one representation, both surfaces.
                           "advanced_options": {key: _opt_str(value) for key, value in options},
                           "heartbeat_datastores": [{"datastore": name, "hosts": count}
                                                    for name, count in heartbeat],
                           "hosts": _hosts_json(hosts)})
        return

    out = render.console()
    out.print()
    out.print(render.panel(str(row.get("name", "?")), session.env.name))
    out.print()
    _print_section(out, "HIGH AVAILABILITY", pageview.ha_rows(cluster))
    if _is_vsan(cluster) and not enabled:
        out.print(Padding(Text(
            f"{theme.WARN} vSAN cluster with HA off — vSAN relies on HA to restart a failed "
            "host's VMs; turn it back on once the maintenance that needed it is done.",
            style="warn"), (0, 0, 1, 2)))
    if heartbeat:
        _print_section(out, "HEARTBEAT DATASTORES",
                       [(name, f"{count} {'host' if count == 1 else 'hosts'}")
                        for name, count in heartbeat])
    if options:
        _print_section(out, "ADVANCED OPTIONS",
                       [(key, _opt_str(value)) for key, value in options])
    host_rows = [(h.name, _host_cell(h, enabled, True, 0.0)) for h in hosts]
    if host_rows:
        _print_section(out, "HOSTS", host_rows)


# ── enable / disable / reset ─────────────────────────────────────────────────


@app.command("enable")
def ha_enable(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Cluster name, path or moref."),
) -> None:
    """Turn vSphere HA on, leaving every other HA parameter as it was. Additive, so it does
    not confirm — it only restores the protection a disable removed."""
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    row = _resolve(session, ref)
    if ops.cluster_ha_enabled(row["obj"]):
        _say(state, f"vSphere HA is already on for {row['name']}")
        return
    _run(state, row, [(True,)])


@app.command("disable")
def ha_disable(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Cluster name, path or moref."),
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
) -> None:
    """Turn vSphere HA off, leaving every other HA parameter as it was.

    Impacting: the cluster loses failover protection, so it confirms, takes `-y`, honours
    `--dry-run`, and is refused for a cluster on the `protected` list.

    A word on vSAN. vSAN — OSA or ESA — relies on vSphere HA to bring a failed host's VMs
    back up, and on a vSAN cluster HA heartbeats over the vSAN network. Disabling HA for a
    specific maintenance step is supported and sometimes required; the storage stays
    available meanwhile, but nothing restarts a host's VMs until HA is on again, so it is
    not a state to leave a vSAN cluster in. The confirmation says which case you are in."""
    from . import state_of
    from .ops_cmds import _confirm, _dry_run

    state = state_of(ctx)
    session = state.session()
    row = _resolve(session, ref)
    ops.refuse_protected_rows([row], "vsphere-ha disable")
    if not ops.cluster_ha_enabled(row["obj"]):
        _say(state, f"vSphere HA is already off for {row['name']}")
        return
    if state.dry_run:
        _dry_run(state, "disable vSphere HA on", [row])
        return
    _confirm(state, f"vSphere HA will be DISABLED on {row['name']}", [row],
             detail=_impact(row["obj"]), yes=yes)
    _run(state, row, [(False,)])


@app.command("reset")
def ha_reset(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Cluster name, path or moref."),
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
) -> None:
    """Disable then re-enable vSphere HA, waiting for the hosts to settle at each step — the
    way to re-run configuration and re-elect a master without changing any HA parameter.
    Impacting: it drops failover protection for the length of the reconfigure."""
    from . import state_of
    from .ops_cmds import _confirm, _dry_run

    state = state_of(ctx)
    session = state.session()
    row = _resolve(session, ref)
    ops.refuse_protected_rows([row], "vsphere-ha reset")
    if not ops.cluster_ha_enabled(row["obj"]):
        raise UsageError(f"vSphere HA is disabled on {row['name']} — there is nothing to reset",
                         hint=f"zcli-vsphere cluster vsphere-ha enable {row['name']}")
    if state.dry_run:
        _dry_run(state, "disable then re-enable vSphere HA on", [row])
        return
    detail = "failover protection is dropped only for the length of the reconfigure."
    if _is_vsan(row["obj"]):
        detail += " This is a vSAN cluster — the window is brief, but its failure response " \
                  "is HA's during it, so run this when the cluster is otherwise healthy."
    _confirm(state, f"vSphere HA will be reset (briefly disabled) on {row['name']}", [row],
             detail=detail, yes=yes)
    _run(state, row, [(False,), (True,)])


def _is_vsan(cluster) -> bool:
    vsan = getattr(getattr(cluster, "configurationEx", None), "vsanConfigInfo", None)
    return bool(getattr(vsan, "enabled", False))


def _impact(cluster) -> str:
    """What turning HA off costs, spelled out — with the vSAN caveat when it applies.

    Any cluster with HA off will not restart a failed host's VMs until it is back on. On a
    vSAN cluster the warning is sharper: vSAN — OSA or ESA — leans on vSphere HA to respond
    to a host failure by restarting the VMs elsewhere, and on a vSAN cluster HA runs its
    heartbeats over the *vSAN* network rather than the management one. So with HA off the
    storage objects stay available and resync as normal, but nothing brings a failed host's
    VMs back up. Disabling it for a specific maintenance step is a supported thing to do;
    leaving a vSAN cluster with HA off is not a state to walk away from.
    """
    base = ("the cluster loses failover protection — a host failure will not restart its VMs "
            "elsewhere until HA is enabled again.")
    if _is_vsan(cluster):
        return (base + " This is a vSAN cluster: vSAN relies on HA for failure response and "
                "heartbeats over the vSAN network, so turn HA off only for the maintenance "
                "step that needs it and back on straight after.")
    return base


def _ha_options(cluster) -> list[tuple[str, object]]:
    """The HA advanced options — the `das.*` key/values an admin sets by hand: isolation
    addresses (`das.isolationaddress0`), the heartbeat-datastore rules (`das.heartbeatDsPerHost`,
    `das.ignoreInsufficientHbDatastore`), the FDM timings, and the rest. Read straight off
    `dasConfig.option`, which is where vCenter keeps them and where nothing else in this tool
    surfaces them; sorted so the list reads the same every time."""
    das = getattr(getattr(cluster, "configurationEx", None), "dasConfig", None)
    options = getattr(das, "option", None) or []
    return sorted(((str(opt.key), opt.value) for opt in options if getattr(opt, "key", None)),
                  key=lambda pair: pair[0])


def _opt_str(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _heartbeat_datastores(session, cluster) -> list[tuple[str, int]]:
    """The datastores HA actually uses for datastore heartbeating, each with the number of
    hosts that heartbeat through it.

    HA falls back to a datastore heartbeat to tell an isolated host from a dead one, and picks
    a couple **automatically** unless told which — so `dasConfig.heartbeatDatastore` (the manual
    preference) is empty on a default cluster and answers the wrong question. The runtime call
    is the one that reports what HA *chose*: `RetrieveDasAdvancedRuntimeInfo().heartbeatDatastoreInfo`.
    It is a method, not a property, and it wants HA up — a cluster with HA off has nothing to
    report — so the caller gates on that and a vCenter that will not answer degrades to none.
    Names come off the inventory the session already has, so naming them costs no round trip.
    """
    try:
        info = cluster.RetrieveDasAdvancedRuntimeInfo().heartbeatDatastoreInfo or []
    except Exception:  # noqa: BLE001 - HA off, no permission, or a vCenter that will not say
        return []
    names = {row["moref"]: row.get("name", "") for row in inventory.rows_for(session, "ds")}
    picked = [(names.get(getattr(entry.datastore, "_moId", ""), "?"),
               len(getattr(entry, "hosts", []) or [])) for entry in info]
    return sorted(picked)


def _say(state, message: str) -> None:
    """A one-line, nothing-happened result — silent under `--json` beyond a small payload."""
    if state.as_json:
        render.print_json({"changed": False, "message": message})
        return
    render.console().print(Padding(Text(message, style="muted"), (1, 0, 1, 2)))
