"""One environment's whole state, gathered in a single pass — what `env report` composes.

`env report` reads what the per-object commands read — alarms, host and vSAN health,
datastore and cluster load, snapshots, recent tasks — and assembles them into one overview a
person can glance at or a script can consume. Every query it makes already backs another
command, so the numbers cannot disagree with the command a reader would check them against;
this module is the assembly, not a second source of truth.

The rule the report is built on is the one the vSAN health work established: a line that is
not nominal carries the finding that made it so. A `Finding` is never a bare colour — it
names the subject and the reason, because a report that only says "3 warnings" sends the
reader back to the client to find out what they were, which is the work the report exists to
save.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

# A datastore this full, or a cluster this busy on either resource, is called out; a
# snapshot older than the warn age is a debt worth naming, and past the critical age it is a
# problem — the same seven and ninety days `snapshot_cmds._age_style` colours by.
DS_FULL_PCT = 85.0
DS_CRITICAL_PCT = 95.0
DS_OVERCOMMIT = 1.5        # provisioned past this multiple of capacity is worth a warning
DS_OVERCOMMIT_CRIT = 2.0   # and past this, the thin gamble is a critical one
CLUSTER_BUSY_PCT = 85.0
SNAPSHOT_STALE_DAYS = 7    # 7–15 days: counted in one line, not named
SNAPSHOT_WARN_DAYS = 15    # past this a snapshot is a debt worth naming on its own
SNAPSHOT_CRIT_DAYS = 30    # and past this it is critical


@dataclass
class Finding:
    """One thing that is not nominal, and the reason it is not."""

    severity: str   # critical | warning | info
    category: str   # alarm | host | vsan | capacity | snapshot | task
    subject: str
    reason: str
    age_days: int = 0        # a snapshot finding's age, for the display to colour
    size: int | None = None  # and its size


@dataclass
class Usage:
    """A used-of-total pair: bytes for a datastore, MHz or GB for a cluster resource."""

    name: str
    used: float
    total: float
    kind: str = ""            # a datastore's type, for the ones that carry one
    provisioned: float = 0.0  # a datastore's used + thin-provisioning headroom

    @property
    def percent(self) -> float:
        return (self.used / self.total * 100) if self.total else 0.0

    @property
    def overcommit(self) -> float:
        """Provisioned over capacity: past 1.0 the thin disks cannot all grow without the
        datastore filling — the storage consolidation an operator watches."""
        return (self.provisioned / self.total) if self.total else 0.0


# The order datastore kinds are shown in, shared before local: a reader scans down from the
# storage everything depends on to the disk that is only one host's problem.
DS_KIND_ORDER = ["vSAN", "NFS", "VMFS (shared)", "VMFS (local)", "VVOL"]


def _ds_kind(row: dict) -> str:
    """A datastore's kind, grouped the way an operator thinks about them: vSAN, NFS, shared
    VMFS (the iSCSI/FC LUNs) and local VMFS are different failure domains, and `summary.type`
    plus vCenter's own "is this shared" flag is enough to tell them apart."""
    kind = (row.get("summary.type") or "").upper()
    if kind == "VSAN":
        return "vSAN"
    if kind.startswith("NFS"):
        return "NFS"
    if kind == "VMFS":
        return "VMFS (shared)" if row.get("summary.multipleHostAccess") else "VMFS (local)"
    if kind == "VVOL":
        return "VVOL"
    return row.get("summary.type") or "other"


@dataclass
class NodeUsage:
    """A cluster or a host: CPU (MHz), memory (GB) consumed and active, and children below.

    ``vms``/``vcpus``/``pcores`` are a cluster's density — running VMs, their vCPUs, and the
    physical cores under them — and ``consolidation`` is the vCPU:pCPU ratio a vSphere admin
    reads to know how packed a cluster is. A host leaves them zero.
    """

    name: str
    cpu: Usage       # MHz
    memory: Usage    # GB consumed
    active: Usage | None = None   # GB active, where the counter answered
    hosts: list[NodeUsage] = field(default_factory=list)
    vms: int = 0
    vcpus: int = 0
    pcores: int = 0
    vmem_mb: int = 0     # VM allocated memory
    pmem_mb: int = 0     # physical memory
    shared_gb: float = 0.0   # memory shared across VMs by TPS — a host reading, summed on a cluster

    @property
    def cpu_consolidation(self) -> float:
        return (self.vcpus / self.pcores) if self.pcores else 0.0

    @property
    def mem_consolidation(self) -> float:
        return (self.vmem_mb / self.pmem_mb) if self.pmem_mb else 0.0


@dataclass
class NetworkUsage:
    """A portgroup and how many VMs are connected to it — what "most used" means here."""

    name: str
    vms: int


@dataclass
class Snapshots:
    total: int = 0
    total_bytes: int = 0
    oldest_days: int = 0
    oldest_vm: str = ""


@dataclass
class Overview:
    """Everything `env report` knows about one environment."""

    env: str = ""
    vcenter: str = ""
    version: str = ""
    build: str = ""
    reachable: bool = True
    error: str = ""
    hosts: int = 0
    clusters: int = 0
    vms_on: int = 0
    vms_off: int = 0
    datastores: int = 0
    templates: int = 0
    running_tasks: int = 0
    snapshots: Snapshots = field(default_factory=Snapshots)
    findings: list[Finding] = field(default_factory=list)
    cluster_usage: list[NodeUsage] = field(default_factory=list)
    datastore_usage: list[Usage] = field(default_factory=list)
    networks: list[NetworkUsage] = field(default_factory=list)

    @property
    def attention(self) -> list[Finding]:
        """The findings a reader has to look at — worst first, then grouped by kind."""
        rank = {"critical": 0, "warning": 1, "info": 2}
        return sorted(self.findings,
                      key=lambda f: (rank.get(f.severity, 3), f.category, f.subject))


_SEVERITY = {"red": "critical", "yellow": "warning"}


def overview(session, env: str = "", *,
             progress: Callable[[str], None] = lambda _label: None) -> Overview:
    """Read one environment end to end, in a single pass.

    ``progress`` is called with a short label as each section is read, so a caller's spinner
    can say what it is waiting on — the report makes many round trips and a still cursor
    reads as a hang. Each section is guarded: a counter the vCenter will not answer is a
    missing section, not a failed report.
    """
    from . import inventory, metrics, storage, vsan
    from .log import absent as log_absent
    from .objects import human_bytes

    out = Overview(env=env)
    about = getattr(session.content, "about", None)
    out.vcenter = getattr(session.env, "host", "") or ""
    out.version = getattr(about, "version", "") or ""
    out.build = str(getattr(about, "build", "") or "")

    progress("inventory")
    hosts = inventory.rows_for(session, "h")
    clusters = inventory.rows_for(session, "cl")
    vms = inventory.rows_for(session, "vm")
    datastores = inventory.rows_for(session, "ds")
    out.hosts = len(hosts)
    out.clusters = len(clusters)
    out.datastores = len(datastores)
    out.templates = len(inventory.rows_for(session, "tpl"))
    out.vms_on = sum(1 for vm in vms if vm.get("runtime.powerState") == "poweredOn")
    out.vms_off = len(vms) - out.vms_on

    progress("alarms")
    try:
        for alarm in metrics.all_alarms(session):
            severity = _SEVERITY.get(alarm.severity, alarm.severity)
            if severity in ("critical", "warning"):
                out.findings.append(Finding(severity, "alarm", alarm.entity, alarm.name))
    except Exception as exc:  # noqa: BLE001 - one section missing is not a failed report
        log_absent("report alarms", exc)

    for host in hosts:
        state = host.get("runtime.connectionState", "")
        if state and state != "connected":
            out.findings.append(Finding("critical", "host", host["name"], f"host is {state}"))
        elif host.get("runtime.inMaintenanceMode"):
            out.findings.append(Finding("warning", "host", host["name"],
                                        "in maintenance mode"))

    progress("vSAN health")
    for cluster in clusters:
        obj = cluster.get("obj")
        if obj is None or not vsan.is_vsan(obj):
            continue
        try:
            health = vsan.health(session, obj)
        except Exception as exc:  # noqa: BLE001 - the vSAN service can be down under a live cluster
            log_absent("report vsan", exc)
            continue
        for _group, check in health.attention():
            out.findings.append(Finding(_SEVERITY.get(check.health, "info"), "vsan",
                                        f"{cluster['name']} · {check.name}", check.reason))

    for datastore in datastores:
        capacity = datastore.get("summary.capacity") or 0
        free = datastore.get("summary.freeSpace") or 0
        if not capacity:
            continue
        provisioned = (capacity - free) + (datastore.get("summary.uncommitted") or 0)
        usage = Usage(datastore["name"], capacity - free, capacity,
                      _ds_kind(datastore), provisioned)
        out.datastore_usage.append(usage)
        if usage.percent >= DS_FULL_PCT:
            out.findings.append(Finding(
                "critical" if usage.percent >= DS_CRITICAL_PCT else "warning",
                "capacity", datastore["name"], f"datastore {usage.percent:.0f}% full"))
        if usage.overcommit >= DS_OVERCOMMIT:
            out.findings.append(Finding(
                "critical" if usage.overcommit >= DS_OVERCOMMIT_CRIT else "warning",
                "capacity", datastore["name"],
                f"over-provisioned {usage.overcommit:.1f}:1 — thin disks can outgrow it"))
    # Grouped by kind in a fixed order, then fullest first within each kind.
    rank = {kind: index for index, kind in enumerate(DS_KIND_ORDER)}
    out.datastore_usage.sort(key=lambda u: (rank.get(u.kind, len(rank)), -u.percent))

    progress("cluster load")
    for cluster in clusters:
        try:
            live = metrics.cluster_metrics(session, cluster)
        except Exception as exc:  # noqa: BLE001 - counters can be absent under a live cluster
            log_absent("report cluster metrics", exc)
            continue
        if not live.total_mem_gb:
            continue
        children = [
            NodeUsage(name,
                      Usage(name, sample.cpu_mhz, capacity_mhz),
                      Usage(name, sample.mem_consumed_gb, memory_gb),
                      Usage(name, sample.mem_active_gb, memory_gb),
                      shared_gb=sample.mem_shared_gb)
            for name, sample, capacity_mhz, memory_gb in live.hosts]
        # Density: running vCPUs over the physical cores of this cluster's hosts. A VM is on
        # the cluster when its host is (`runtime.host` is a HostSystem, matched by moref).
        prefix = cluster.get("path", "").rstrip("/") + "/"
        cluster_hosts = {h["moref"] for h in hosts
                         if h.get("path", "").startswith(prefix)}
        pcores = sum(h.get("summary.hardware.numCpuCores", 0) or 0
                     for h in hosts if h["moref"] in cluster_hosts)
        pmem_mb = sum((h.get("summary.hardware.memorySize", 0) or 0)
                      for h in hosts if h["moref"] in cluster_hosts) // (1024 * 1024)
        running = [vm for vm in vms
                   if vm.get("runtime.powerState") == "poweredOn"
                   and getattr(vm.get("runtime.host"), "_moId", None) in cluster_hosts]
        out.cluster_usage.append(NodeUsage(
            cluster["name"],
            Usage(cluster["name"], live.used_cpu_mhz, live.total_cpu_mhz),
            Usage(cluster["name"], live.consumed_mem_gb, live.total_mem_gb),
            Usage(cluster["name"], live.active_mem_gb, live.total_mem_gb),
            children,
            vms=len(running),
            vcpus=sum(vm.get("config.hardware.numCPU", 0) or 0 for vm in running),
            pcores=pcores,
            vmem_mb=sum(vm.get("config.hardware.memoryMB", 0) or 0 for vm in running),
            pmem_mb=pmem_mb,
            shared_gb=sum(child.shared_gb for child in children)))
        if live.cpu_pct >= CLUSTER_BUSY_PCT:
            out.findings.append(Finding("warning", "capacity", cluster["name"],
                                        f"cluster CPU {live.cpu_pct:.0f}%"))
        if live.consumed_pct >= CLUSTER_BUSY_PCT:
            out.findings.append(Finding("warning", "capacity", cluster["name"],
                                        f"cluster memory {live.consumed_pct:.0f}%"))

    progress("snapshots")
    try:
        # The estate sweep is cheap and says which VMs carry snapshots; the sizes then cost
        # a file-layout read per such VM, paid only for the few that have one.
        carrying = storage.snapshots_across(session, vms)
        flat = []
        for vm in vms:
            if vm["moref"] not in carrying:
                continue
            try:
                sized = storage.snapshots(vm["obj"])
            except Exception as exc:  # noqa: BLE001 - one VM's layout is not the report
                log_absent("snapshot sizes", exc)
                sized = carrying[vm["moref"]]
            flat.extend((vm, snap) for snap in sized)
        out.snapshots.total = len(flat)
        out.snapshots.total_bytes = sum(snap.size or 0 for _vm, snap in flat)
        if flat:
            vm, snap = max(flat, key=lambda pair: pair[1].age_days)
            out.snapshots.oldest_days = snap.age_days
            out.snapshots.oldest_vm = vm["name"]
        # Past 15 days a snapshot is named on its own, with its age and size — the debt an
        # old snapshot actually is — critical past 30; the 7–15 day ones are one line so a lab
        # of fresh snapshots does not bury the year-old one.
        stale = 0
        for vm, snap in flat:
            age = snap.age_days
            if age >= SNAPSHOT_WARN_DAYS:
                size = f" · {human_bytes(snap.size)}" if snap.size else ""
                out.findings.append(Finding(
                    "critical" if age >= SNAPSHOT_CRIT_DAYS else "warning",
                    "snapshot", vm["name"], f"snapshot {age}d old{size}",
                    age_days=age, size=snap.size))
            elif age >= SNAPSHOT_STALE_DAYS:
                stale += 1
        if stale:
            out.findings.append(Finding(
                "warning", "snapshot", f"{stale} VM(s)",
                f"snapshots {SNAPSHOT_STALE_DAYS}–{SNAPSHOT_WARN_DAYS} days old"))
    except Exception as exc:  # noqa: BLE001 - snapshots are one section of many
        log_absent("report snapshots", exc)

    progress("tasks")
    try:
        tasks = metrics.recent_tasks(session)
        out.running_tasks = sum(1 for task in tasks if task.state == "running")
        for task in tasks:
            if task.state == "error":
                out.findings.append(Finding("warning", "task", task.target or task.name,
                                            f"{task.name} failed: {task.error}".rstrip(": ")))
    except Exception as exc:  # noqa: BLE001 - the task list is one section of many
        log_absent("report tasks", exc)

    progress("networks")
    try:
        portgroups = inventory.rows_for(session, "pg")
        connected = [NetworkUsage(pg.get("name", "?"), len(pg.get("vm") or []))
                     for pg in portgroups]
        # Busiest first, and only the ones carrying a VM: an empty portgroup is not "used".
        out.networks = sorted((net for net in connected if net.vms), key=lambda net: -net.vms)
    except Exception as exc:  # noqa: BLE001 - one section of many
        log_absent("report networks", exc)

    return out
