"""Performance counters and triggered alarms.

Two things vCenter keeps outside the ordinary property tree.

**Counters** come from ``PerfManager`` and have to be looked up by name before they can be
queried. The interesting one is memory: ``consumed`` (what the host has handed out) and
``active`` (what the guests are actually touching) usually differ by a wide margin, and
seeing only one of them is how capacity gets misjudged in both directions.

**Alarms** hang off every managed entity as ``triggeredAlarmState`` and are the fastest
answer to "is anything wrong with this object".
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from datetime import datetime

from pyVmomi import vim, vmodl

from .log import mod
from .vsphere import unwrap

log = mod("metrics")

# name -> (counter key, unit). Resolved once per session; the ids are not stable across
# vCenters, so they cannot be hard-coded.
COUNTERS = {
    "cpu.usage": ("cpu.usage.average", "percent"),
    "cpu.usagemhz": ("cpu.usagemhz.average", "megaHertz"),
    "mem.active": ("mem.active.average", "kiloBytes"),
    "mem.consumed": ("mem.consumed.average", "kiloBytes"),
    "mem.shared": ("mem.shared.average", "kiloBytes"),
    "mem.usage": ("mem.usage.average", "percent"),
    "net.usage": ("net.usage.average", "kiloBytesPerSecond"),
    "disk.usage": ("disk.usage.average", "kiloBytesPerSecond"),
    # A VM does not report disk.usage at all — it reports its virtual disks, read and
    # write separately. Asking for a counter an entity does not have costs nothing, so one
    # counter set serves both hosts and VMs.
    "vdisk.read": ("virtualDisk.read.average", "kiloBytesPerSecond"),
    "vdisk.write": ("virtualDisk.write.average", "kiloBytesPerSecond"),
    "disk.latency": ("disk.maxTotalLatency.latest", "millisecond"),
}


@dataclass
class Sample:
    """One host's live utilisation."""

    cpu_pct: float = 0.0
    cpu_mhz: float = 0.0
    mem_active_kb: float = 0.0
    mem_consumed_kb: float = 0.0
    mem_shared_kb: float = 0.0
    mem_pct: float = 0.0
    net_kbps: float = 0.0
    disk_kbps: float = 0.0
    vdisk_read_kbps: float = 0.0
    vdisk_write_kbps: float = 0.0
    latency_ms: float = 0.0

    @property
    def mem_active_gb(self) -> float:
        return self.mem_active_kb / 1024 / 1024

    @property
    def mem_consumed_gb(self) -> float:
        return self.mem_consumed_kb / 1024 / 1024

    @property
    def mem_shared_gb(self) -> float:
        return self.mem_shared_kb / 1024 / 1024


def _counter_ids(session) -> dict[str, int]:
    """Resolve counter names to ids, once per session."""
    cached = getattr(session, "_counter_ids", None)
    if cached is not None:
        return cached

    manager = session.content.perfManager
    wanted = {full for full, _unit in COUNTERS.values()}
    ids: dict[str, int] = {}
    for counter in manager.perfCounter:
        full = f"{counter.groupInfo.key}.{counter.nameInfo.key}.{counter.rollupType}"
        if full in wanted:
            ids[full] = counter.key
    session._counter_ids = ids
    log.debug(f"resolved {len(ids)} performance counters")
    return ids


def sample_entities(session, entities: list) -> dict[str, Sample]:
    """Live utilisation for several objects in **one** query.

    ``QueryPerf`` takes a list of specs, so N entities cost one round trip rather than N —
    the same rule as the property collector. Hosts and VMs are both valid entities.
    """
    if not entities:
        return {}

    ids = _counter_ids(session)
    if not ids:
        return {}

    metrics = [
        vim.PerformanceManager.MetricId(counterId=key, instance="")
        for key in ids.values()
    ]
    # Unwrapped here rather than in each caller: this is the one place a page's managed
    # object becomes part of a request, and every counter on every page comes through it.
    specs = [
        vim.PerformanceManager.QuerySpec(
            entity=unwrap(entity), metricId=metrics, maxSample=1, intervalId=20
        )
        for entity in entities
    ]

    by_id = {key: name for name, key in ids.items()}
    out: dict[str, Sample] = {}
    try:
        for result in session.content.perfManager.QueryPerf(querySpec=specs) or []:
            sample = Sample()
            for series in result.value or []:
                name = by_id.get(series.id.counterId, "")
                value = float(series.value[-1]) if series.value else 0.0
                if name.startswith("cpu.usage.average"):
                    sample.cpu_pct = value / 100
                elif name.startswith("cpu.usagemhz"):
                    sample.cpu_mhz = value
                elif name.startswith("mem.active"):
                    sample.mem_active_kb = value
                elif name.startswith("mem.consumed"):
                    sample.mem_consumed_kb = value
                elif name.startswith("mem.shared"):
                    sample.mem_shared_kb = value
                elif name.startswith("mem.usage"):
                    sample.mem_pct = value / 100
                elif name.startswith("net.usage"):
                    sample.net_kbps = value
                elif name.startswith("disk.usage"):
                    sample.disk_kbps = value
                elif name.startswith("virtualDisk.read"):
                    sample.vdisk_read_kbps = value
                elif name.startswith("virtualDisk.write"):
                    sample.vdisk_write_kbps = value
                elif name.startswith("disk.maxTotalLatency"):
                    sample.latency_ms = value
            out[result.entity._moId] = sample
    except Exception as exc:  # noqa: BLE001 - counters are a nicety, not a blocker
        log.warning(f"performance query failed: {exc}")
    return out


@dataclass
class VmMetrics:
    """One VM's live utilisation, with the denominator for each figure."""

    cpu_mhz: float = 0.0
    cpu_max_mhz: float = 0.0
    active_mb: float = 0.0
    consumed_mb: float = 0.0
    total_mb: float = 0.0
    committed_gb: float = 0.0
    provisioned_gb: float = 0.0
    net_kbps: float = 0.0
    disk_read_kbps: float = 0.0
    disk_write_kbps: float = 0.0
    latency_ms: float = 0.0
    uptime_s: int = 0
    balloon_mb: float = 0.0
    swapped_mb: float = 0.0

    @property
    def cpu_pct(self) -> float:
        return _ratio(self.cpu_mhz, self.cpu_max_mhz)

    @property
    def active_pct(self) -> float:
        return _ratio(self.active_mb, self.total_mb)

    @property
    def consumed_pct(self) -> float:
        return _ratio(self.consumed_mb, self.total_mb)


def _ratio(part: float, whole: float) -> float:
    return 0.0 if not whole else max(0.0, min(100.0, part / whole * 100))


def vm_metrics(session, vm) -> VmMetrics:
    """Live utilisation for one VM.

    Two reads for one object: ``summary`` — whose ``quickStats`` vCenter has already
    totalled — and one ``QueryPerf`` for the throughput counters, which ``quickStats`` does
    not carry. Neither belongs in the VM property set: the list views collect hundreds of
    VMs at a time and would pay for data only this page shows.
    """
    summary = vm.summary
    stats = summary.quickStats
    storage = summary.storage

    out = VmMetrics(
        cpu_mhz=stats.overallCpuUsage or 0,
        cpu_max_mhz=summary.runtime.maxCpuUsage or 0,
        # guestMemoryUsage is active memory, hostMemoryUsage is consumed — the same pair
        # the cluster page shows, and the same reason for showing both.
        active_mb=stats.guestMemoryUsage or 0,
        consumed_mb=stats.hostMemoryUsage or 0,
        total_mb=getattr(summary.config, "memorySizeMB", 0) or 0,
        committed_gb=(storage.committed or 0) / 1024**3,
        provisioned_gb=((storage.committed or 0) + (storage.uncommitted or 0)) / 1024**3,
        uptime_s=stats.uptimeSeconds or 0,
        balloon_mb=stats.balloonedMemory or 0,
        swapped_mb=stats.swappedMemory or 0,
    )

    sample = sample_entities(session, [vm]).get(vm._moId)
    if sample is not None:
        out.net_kbps = sample.net_kbps
        out.disk_read_kbps = sample.vdisk_read_kbps
        out.disk_write_kbps = sample.vdisk_write_kbps
        out.latency_ms = sample.latency_ms
    return out


# ── alarms ───────────────────────────────────────────────────────────────────

SEVERITY = {"red": "critical", "yellow": "warning", "green": "ok", "gray": "unknown"}


@dataclass
class Alarm:
    name: str
    severity: str  # critical / warning / ok / unknown
    entity: str
    entity_type: str
    time: object = None
    acknowledged: bool = False
    acknowledged_by: str = ""
    description: str = ""
    key: str = ""
    # The two managed objects AlarmManager needs to be told about. `entity` above is the
    # name a reader identifies it by; these are what vCenter identifies it by.
    alarm_ref: object = None
    entity_ref: object = None
    # Which vCenter it came from, filled in only when a run covers several: a row that
    # says `critical  Host memory usage  esxi11` is ambiguous the moment two environments
    # are in the same listing, and both of them have an esxi11.
    env: str = ""



def _alarm_name(state, known: dict | None = None) -> tuple[str, str]:
    """The definition's name and description.

    `known` is the batch resolved by `_resolve` — the normal path. Falling through to
    `state.alarm.info` costs a round trip, which is what this did for every triggered
    alarm on every page, every refresh, for a set of definitions that does not change
    between them.
    """
    if known is not None:
        entry = known.get(getattr(state.alarm, "_moId", ""))
        if entry is not None:
            return entry

    try:
        info = state.alarm.info
        return info.name or "?", (info.description or "").strip()
    except Exception:  # noqa: BLE001 - a deleted definition must not break the list
        return "?", ""


def _resolve(session, states) -> tuple[dict, dict]:
    """Definition names and entity names for a batch of triggered alarms, in two calls.

    Both were read one at a time off the managed objects — `state.alarm.info` and
    `state.entity.name`, a round trip each — so a page with three alarms on it made five
    calls to render three lines.

    Definitions are cached for the session on top of that. An alarm definition is a
    vCenter-wide object that a page does not change by looking at it, and the same handful
    are resolved again by every page, every refresh and every rebuild of the Alarms view.
    """
    if session is None or not states:
        return {}, {}

    names: dict = getattr(session, "_alarm_defs", None) if hasattr(session, "_alarm_defs") else None
    if names is None:
        names = {}
        with contextlib.suppress(Exception):
            session._alarm_defs = names

    wanted = [s.alarm for s in states
              if s.alarm is not None and getattr(s.alarm, "_moId", "") not in names]
    if wanted:
        with contextlib.suppress(Exception):
            for ref, row in session.collect_for(wanted, ("info.name", "info.description")).items():
                names[ref] = (row.get("info.name") or "?",
                              (row.get("info.description") or "").strip())

    entities: dict = {}
    targets = [s.entity for s in states if s.entity is not None]
    if targets:
        with contextlib.suppress(Exception):
            entities = {ref: row.get("name", "?")
                        for ref, row in session.collect_for(targets, ("name",)).items()}
    return names, entities


def alarms_for(session, entity) -> list[Alarm]:
    """Triggered alarms on one object."""
    states = getattr(entity, "triggeredAlarmState", None) or []
    known, entity_names = _resolve(session, states)
    out = []
    for state in states:
        name, description = _alarm_name(state, known)
        out.append(
            Alarm(
                name=name,
                description=description,
                severity=SEVERITY.get(str(state.overallStatus), "unknown"),
                entity=entity_names.get(getattr(state.entity, "_moId", ""))
                or getattr(state.entity, "name", "?"),
                entity_type=type(state.entity).__name__.replace("vim.", ""),
                time=state.time,
                acknowledged=bool(state.acknowledged),
                acknowledged_by=state.acknowledgedByUser or "",
                key=state.key,
                alarm_ref=state.alarm,
                entity_ref=state.entity,
            )
        )
    return _sorted(out)


def vcenter_alarms(session) -> list[Alarm]:
    """Triggered alarms on the vCenter itself, rather than on anything inside it.

    Certificate expiry, database health, a full log partition — these hang off the root
    of the inventory, which the vSphere client labels with the vCenter's own hostname.
    They are the alarms least likely to be noticed and most likely to matter, and they
    belonged to no page at all: every other page asks its managed object for its alarms,
    and the vCenter row has no managed object to ask.

    Matched two ways because the root goes by two names: pyVmomi calls it
    ``Folder-group-d1``, and the client shows it as the vCenter's hostname.
    """
    root = getattr(getattr(session, "content", None), "rootFolder", None)
    host = getattr(getattr(session, "env", None), "host", None)
    out = []
    for alarm in all_alarms(session):
        on_root = root is not None and alarm.entity_ref == root
        if on_root or (host and alarm.entity == host):
            out.append(alarm)
    return _sorted(out)


def all_alarms(session) -> list[Alarm]:
    """Every triggered alarm on the vCenter, from the root folder down.

    The root folder aggregates its descendants' alarm states, so this is one property read
    rather than a walk.
    """
    # A session may carry its own alarms (the fixture session does); ask before querying.
    supplied = getattr(session, "alarms", None)
    if supplied is not None:
        return _sorted(supplied())

    rows = session.collect(vim.ManagedEntity, ("name", "triggeredAlarmState"))

    # The root folder's own alarms, which the view above cannot contain.
    #
    # `CreateContainerView(rootFolder, ...)` returns what is *inside* the container; the
    # container is never a member of its own view. So every entity in the inventory was
    # read except the one the vCenter's own alarms hang from — certificate expiry,
    # database health, a full log partition — and those appeared in this tool nowhere at
    # all while sitting in red in the vSphere client.
    #
    # One extra attribute read on one object. This module's rule is that nothing reads a
    # managed object attribute per row; one read of one object is the exception that rule
    # exists to make affordable.
    root_states = []
    with contextlib.suppress(Exception):
        root = session.content.rootFolder
        root_states = list(getattr(root, "triggeredAlarmState", None) or [])
        # Labelled with the vCenter's hostname rather than with what the API calls the
        # root folder. pyVmomi answers "Datacenters"; the vSphere client shows the vCenter
        # there, and so does every operator's memory of where the alarm was.
        rows = [*rows, {"name": getattr(getattr(session, "env", None), "host", None)
                                or getattr(root, "name", "?"),
                        "triggeredAlarmState": root_states,
                        "_is_root": True}]

    # The whole Alarms view resolves its definitions in one call rather than one per
    # alarm. This is the surface where it mattered most: a busy estate has dozens of
    # triggered alarms, and it was a round trip each, every time the view rebuilt.
    every_state = [state for row in rows for state in (row.get("triggeredAlarmState") or [])]
    known, entity_names = _resolve(session, every_state)

    out: list[Alarm] = []
    seen: set[str] = set()
    for row in rows:
        for state in row.get("triggeredAlarmState") or []:
            if state.key in seen:
                continue
            seen.add(state.key)
            name, description = _alarm_name(state, known)
            out.append(
                Alarm(
                    name=name,
                    description=description,
                    severity=SEVERITY.get(str(state.overallStatus), "unknown"),
                    entity=(row["name"] if row.get("_is_root")
                            else entity_names.get(getattr(state.entity, "_moId", ""))
                            or getattr(state.entity, "name", row.get("name", "?"))),
                    entity_type=type(state.entity).__name__.replace("vim.", ""),
                    time=state.time,
                    acknowledged=bool(state.acknowledged),
                    acknowledged_by=state.acknowledgedByUser or "",
                    key=state.key,
                    alarm_ref=state.alarm,
                    entity_ref=state.entity,
                )
            )
    return _sorted(out)


def _sorted(alarms: list[Alarm]) -> list[Alarm]:
    """Critical first, then warning, then the rest; unacknowledged before acknowledged."""
    order = {"critical": 0, "warning": 1, "unknown": 2, "ok": 3}
    return sorted(
        alarms,
        key=lambda a: (order.get(a.severity, 9), a.acknowledged, a.name.lower()),
    )


# ── running tasks ────────────────────────────────────────────────────────────


@dataclass
class RunningTask:
    """One task, as the Tasks view and `vm tasks` both read it."""

    name: str
    target: str
    state: str
    progress: int
    user: str
    # The moref of the object the task is on, or "" when it could not be read. Never
    # collected alongside the fields above — see `entity_refs` for why it is asked for
    # separately, and why it is allowed to come back empty. `target` remains the name,
    # because that is what a table prints; this is what a *match* should use, since two
    # VMs in two folders can share a name and cannot share a moref.
    entity: str = ""
    queued: object = None
    started: object = None
    completed: object = None
    error: str = ""
    detail: str = ""
    # What "now" means for a task that has not finished. Only the fixture sets it: its
    # clock is frozen so a screenshot taken twice is the same screenshot, and a duration
    # measured against the real clock would grow by a day every day.
    now: object = None

    @property
    def seconds(self) -> float | None:
        """How long it took, or has been running so far.

        Computed rather than reported: vCenter gives the timestamps and no duration, and
        "started 14:02:11, ended 14:04:23" is arithmetic the reader should not be doing
        in a table. A task still running is measured against now, so the column counts up
        instead of sitting empty until it finishes.
        """
        if self.started is None:
            return None
        end = self.completed
        if end is None:
            if self.state not in ("running", "queued"):
                return None
            # tz-aware or naive, matched to whatever vCenter sent, or the subtraction
            # raises rather than answers.
            end = self.now or (datetime.now(self.started.tzinfo) if self.started.tzinfo
                               else datetime.now())
        return (end - self.started).total_seconds()


# The fields a task row is built from. One list, shared by the initial read and the live
# watcher, because two lists of the same fields is how the first paint and every paint
# after it come to disagree.
TASK_PATHS = (
    "info.state", "info.progress", "info.entityName", "info.descriptionId",
    "info.name", "info.error", "info.queueTime", "info.startTime",
    "info.completeTime", "info.reason", "info.description",
)


def entity_refs(session, tasks: list) -> dict[str, str]:
    """task moref -> the moref of the object it is running on, for the ones that can say.

    `info.entity` is deliberately not in `TASK_PATHS` and must never be added to it. A
    Content Library sync puts a `ContentLibrary` reference there; pyVmomi's vim25 map has
    no class for that type, and the failure happens while *deserialising the reply* — so
    one such task would take every other task in the same response with it. That is the
    bug `info.entityName` was chosen to route around, and four library syncs disappearing
    from a production Tasks view is what it cost the first time.

    So it is asked for on its own, and a batch that comes back poisoned is retried one
    task at a time: a task nobody can name then costs the others nothing, and answers ""
    for itself.

    Three answers, not two. A task moref mapped to an entity moref was read. Mapped to ""
    it was read and has no entity this client can name — permanent, cache it. *Missing
    from the result* means it was not read at all, which is transient, and the caller must
    ask again rather than remember a "no". Callers cache the first two — a task's entity
    never changes — so this runs once per task rather than once per progress update.
    """
    if not tasks:
        return {}

    from .vsphere import is_transient

    try:
        collected = session.collect_for(tasks, ("info.entity",))
    except Exception as exc:  # noqa: BLE001 - one unnameable entity must not hide the rest
        log.debug(f"reading task entities in one call failed ({exc}) — one at a time")
        collected = {}
        for task in tasks:
            moref = getattr(task, "_moId", "")
            try:
                collected.update(session.collect_for([task], ("info.entity",)))
            except Exception as one:  # noqa: BLE001 - see below
                if is_transient(one):
                    # A dropped socket, not a type nobody can map. Left out of the answer
                    # entirely so the caller asks again, because the two failures need
                    # opposite treatment and telling them apart is the whole reason this
                    # loop exists: caching a transient one as "has no entity" would demote
                    # a running migration to name-matching for as long as it runs, which
                    # is the bug this function was written to fix, arriving by accident.
                    continue
                collected[moref] = {}

    out: dict[str, str] = {}
    for moref, row in collected.items():
        ref = row.get("info.entity")
        out[moref] = getattr(ref, "_moId", "") if ref is not None else ""
    return out


def task_row(state: dict, entity: str = "") -> RunningTask:
    """One collected task, as a row. Keys are the property paths in `TASK_PATHS`."""
    status = str(state.get("info.state", "")) or "queued"
    reason = state.get("info.reason")
    return RunningTask(
        name=(state.get("info.descriptionId") or "").split(".")[-1]
        or state.get("info.name")
        or "?",
        target=(state.get("info.entityName") or "").strip(),
        state=status,
        # A finished task reports no progress; showing 100 is truer than 0.
        progress=100 if status == "success" else (state.get("info.progress") or 0),
        user=reason.userName if isinstance(reason, vim.TaskReasonUser) else "system",
        entity=entity,
        queued=state.get("info.queueTime"),
        started=state.get("info.startTime"),
        completed=state.get("info.completeTime"),
        error=getattr(state.get("info.error"), "msg", "") or "",
        detail=getattr(state.get("info.description"), "message", "") or "",
    )


def recent_tasks(session, limit: int = 40) -> list[RunningTask]:
    """The vCenter's own recent-task list, newest first.

    ``taskManager.recentTask`` is what the vSphere client's Recent Tasks pane shows, and it
    already carries live progress — no polling of individual tasks needed.

    Read through the property collector, asking for the fields a row is built from. Not a
    refinement: reading ``task.info`` whole raised ``KeyError: 'ContentLibrary'`` and lost
    the task entirely. A Content Library sync puts a ``ContentLibrary`` reference in
    ``TaskInfo.entity``; that is a vAPI type and pyVmomi's vim25 map has no class for it,
    so deserialising the *whole* structure fails over one field this app never reads. Four
    library syncs were missing from a production Tasks view for exactly that reason, and
    the watcher that keeps the view live had always asked for paths — so the first paint
    dropped them and nothing afterwards put them back.

    One round trip for every task, too, rather than one each.
    """
    supplied = getattr(session, "tasks", None)
    if supplied is not None:
        return supplied()[:limit]

    manager = session.content.taskManager
    tasks = list(manager.recentTask or [])[-limit:]
    if not tasks:
        return []

    try:
        collected = session.collect_for(tasks, TASK_PATHS)
    except Exception as exc:  # noqa: BLE001 - a pane with no tasks must still draw
        log.warning(f"could not read the recent tasks: {exc}")
        return []

    entities = entity_refs(session, tasks)

    out: list[RunningTask] = []
    for task in tasks:
        # Ordered by `recentTask`, which is oldest first; the collector's dict is not
        # ordered by anything meaningful.
        moref = getattr(task, "_moId", "")
        state = collected.get(moref)
        if state:
            out.append(task_row(state, entities.get(moref, "")))
    out.reverse()
    return out


@dataclass
class ClusterMetrics:
    """Aggregate and per-host figures for one cluster."""

    total_cpu_mhz: float = 0.0
    used_cpu_mhz: float = 0.0
    total_mem_gb: float = 0.0
    consumed_mem_gb: float = 0.0
    active_mem_gb: float = 0.0
    net_kbps: float = 0.0
    hosts: list[tuple[str, Sample, float, float]] = field(default_factory=list)

    @property
    def cpu_pct(self) -> float:
        return (self.used_cpu_mhz / self.total_cpu_mhz * 100) if self.total_cpu_mhz else 0.0

    @property
    def consumed_pct(self) -> float:
        return (self.consumed_mem_gb / self.total_mem_gb * 100) if self.total_mem_gb else 0.0

    @property
    def active_pct(self) -> float:
        return (self.active_mem_gb / self.total_mem_gb * 100) if self.total_mem_gb else 0.0


def cluster_metrics(session, cluster_row: dict) -> ClusterMetrics:
    """Roll a cluster's hosts up, keeping the per-host detail.

    Active and consumed memory are both carried through deliberately: consumed is usually
    far higher, and a cluster that looks full by consumption may be nearly idle by activity.
    """
    from . import inventory

    prefix = cluster_row["path"].rstrip("/") + "/"
    # Sorted by name, not left in whatever order the collector returned: this list is read
    # by comparing one host against another down the column, and a stable order is what
    # makes that possible between refreshes.
    hosts = sorted(
        (
            row
            for row in inventory.rows_for(session, "h")
            if row.get("path", "").startswith(prefix)
        ),
        key=lambda r: r.get("name", "").lower(),
    )
    if not hosts:
        return ClusterMetrics()

    samples = sample_entities(session, [row["obj"] for row in hosts])
    out = ClusterMetrics()

    for row in hosts:
        sample = samples.get(row["moref"], Sample())
        cores = row.get("summary.hardware.numCpuCores", 0) or 0
        mhz = row.get("summary.hardware.cpuMhz", 0) or 0
        capacity_mhz = cores * mhz
        memory_gb = (row.get("summary.hardware.memorySize", 0) or 0) / 1024**3

        # quickStats is the fallback when the counter query came back empty — on a lightly
        # loaded lab the 20-second interval sometimes has no sample yet.
        used_mhz = sample.cpu_mhz or (row.get("summary.quickStats.overallCpuUsage", 0) or 0)
        consumed_gb = sample.mem_consumed_gb or (
            (row.get("summary.quickStats.overallMemoryUsage", 0) or 0) / 1024
        )

        out.total_cpu_mhz += capacity_mhz
        out.used_cpu_mhz += used_mhz
        out.total_mem_gb += memory_gb
        out.consumed_mem_gb += consumed_gb
        out.active_mem_gb += sample.mem_active_gb
        out.net_kbps += sample.net_kbps

        enriched = Sample(
            cpu_pct=(used_mhz / capacity_mhz * 100) if capacity_mhz else 0.0,
            cpu_mhz=used_mhz,
            mem_active_kb=sample.mem_active_kb,
            mem_consumed_kb=consumed_gb * 1024 * 1024,
            mem_shared_kb=sample.mem_shared_kb,
            mem_pct=(consumed_gb / memory_gb * 100) if memory_gb else 0.0,
            net_kbps=sample.net_kbps,
            disk_kbps=sample.disk_kbps,
        )
        out.hosts.append((row.get("name", "?"), enriched, capacity_mhz, memory_gb))

    out.hosts.sort(key=lambda item: item[0].lower())
    return out


# ── pushed task updates ──────────────────────────────────────────────────────


class TaskWatcher:
    """Pushed task updates via ``WaitForUpdatesEx``, instead of polling.

    Polling is both wasteful and lossy. Measured against the test vCenter, a snapshot went
    ``queued → running → 0% → 100% → success`` in 0.6 seconds: a two-second poll would have
    shown the task appear and finish, and none of the progress in between. ``WaitForUpdatesEx``
    blocks server-side until something actually changes and then returns immediately — every
    transition arrived within 0.1 s in the same test.

    Three details make it safe:

    * It runs on its **own** property collector. The mechanism is stateful per collector, so
      sharing the session's would corrupt the batched reads everything else depends on.
    * Updates are **incremental**: ``enter`` carries a full object, ``modify`` only the
      changed fields, so the watcher keeps its own state and applies deltas.
    * :meth:`stop` calls ``CancelWaitForUpdates``, which unblocks the waiting thread rather
      than leaving it parked on the socket until its timeout expires.
    """

    PATHS = list(TASK_PATHS)

    def __init__(self, session, *, wait_seconds: int = 30):
        self.session = session
        self.wait_seconds = wait_seconds
        self._collector = None
        self._filter = None
        self._version = ""
        self._tasks: dict[str, dict] = {}
        self._order: list[str] = []
        # task moref -> the managed object, kept only until its entity has been read, and
        # task moref -> that entity's moref once it has. `info.entity` cannot travel in
        # the filter with the rest — `entity_refs` says why — so it is fetched beside the
        # stream, once per task, and a task that reports no entity is remembered as ""
        # rather than asked about again on every progress update.
        self._pending: dict[str, object] = {}
        self._entity: dict[str, str] = {}
        self._stopped = False

    # ── lifecycle ────────────────────────────────────────────────────────────
    def start(self) -> None:
        content = self.session.content
        self._collector = content.propertyCollector.CreatePropertyCollector()

        traversal = vmodl.query.PropertyCollector.TraversalSpec(
            name="recentTasks", type=vim.TaskManager, path="recentTask", skip=False
        )
        spec = vmodl.query.PropertyCollector.FilterSpec(
            objectSet=[
                vmodl.query.PropertyCollector.ObjectSpec(
                    obj=content.taskManager, skip=False, selectSet=[traversal]
                )
            ],
            propSet=[
                vmodl.query.PropertyCollector.PropertySpec(
                    type=vim.TaskManager, pathSet=["recentTask"]
                ),
                vmodl.query.PropertyCollector.PropertySpec(type=vim.Task, pathSet=self.PATHS),
            ],
        )
        self._filter = self._collector.CreateFilter(spec, partialUpdates=True)
        log.info("task watcher armed — updates are pushed, not polled")

    def stop(self) -> None:
        self._stopped = True
        for call in (
            lambda: self._collector.CancelWaitForUpdates(),
            lambda: self._filter.DestroyPropertyFilter(),
            lambda: self._collector.DestroyPropertyCollector(),
        ):
            # Teardown must never raise: the session may already be gone.
            with contextlib.suppress(Exception):
                call()
        self._collector = self._filter = None

    # ── the blocking wait ────────────────────────────────────────────────────
    def wait(self) -> list[RunningTask] | None:
        """Block until something changes, then return the new task list.

        ``None`` means the wait timed out with nothing to report, or the watcher was
        stopped — the caller simply waits again.
        """
        if self._collector is None or self._stopped:
            return None

        options = vmodl.query.PropertyCollector.WaitOptions(maxWaitSeconds=self.wait_seconds)
        try:
            update = self._collector.WaitForUpdatesEx(version=self._version, options=options)
        except vmodl.fault.RequestCanceled:
            return None  # stop() was called; this is the expected way out
        except Exception as exc:  # noqa: BLE001
            if not self._stopped:
                log.warning(f"task watcher failed: {exc}")
            return None

        if update is None or self._stopped:
            return None
        self._version = update.version

        for filter_update in update.filterSet or []:
            for object_update in filter_update.objectSet or []:
                self._apply(object_update)
        self._name_entities()
        return self.tasks()

    def _name_entities(self) -> None:
        """Read the entity of every task that has appeared since the last wait.

        One extra call per burst of *new* tasks, and none at all while the tasks already
        known are only reporting progress — which is nearly all the traffic a migration
        produces.
        """
        if not self._pending:
            return
        pending, self._pending = self._pending, {}
        found = entity_refs(self.session, list(pending.values()))
        for moref, task in pending.items():
            if moref in found:
                self._entity[moref] = found[moref]
            else:
                # Not read — see `entity_refs`. Back on the queue rather than remembered
                # as nameless, or one unlucky collect would name-match this task for the
                # rest of its life.
                self._pending[moref] = task

    def _apply(self, object_update) -> None:
        moref = object_update.obj._moId
        kind = str(object_update.kind)

        if kind == "leave":
            self._tasks.pop(moref, None)
            self._pending.pop(moref, None)
            self._entity.pop(moref, None)
            if moref in self._order:
                self._order.remove(moref)
            return
        if not isinstance(object_update.obj, vim.Task):
            return  # the TaskManager's own recentTask list; the traversal handles membership

        if kind == "enter":
            self._tasks[moref] = {}
            if moref not in self._order:
                self._order.append(moref)
            if moref not in self._entity:
                self._pending[moref] = object_update.obj

        state = self._tasks.setdefault(moref, {})
        # `modify` carries only what changed, which is the entire point — merge, never replace.
        for change in object_update.changeSet or []:
            state[change.name] = change.val

    def tasks(self) -> list[RunningTask]:
        """Current view of the recent tasks, newest first."""
        out: list[RunningTask] = []
        for moref in self._order:
            state = self._tasks.get(moref)
            if not state:
                continue
            out.append(task_row(state, self._entity.get(moref, "")))
        out.reverse()
        return out
