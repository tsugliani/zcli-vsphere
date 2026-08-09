"""Moving a running VM to another host in the same vCenter.

The cross-vCenter case shipped first, which left the ordinary one — the migration an
operator performs weekly — reachable only as `vm move --host`. This is the other half:
the candidate hosts, in the order somebody actually considers them, and vCenter's own
verdict on each before anything moves.

**The order is the feature.** A VM's own cluster is where it will almost always go: the
hosts share its storage and its networks, DRS already balances across them, and a move
inside the cluster is the cheap one. So the cluster comes first with its own hosts, and
everything else in the vCenter follows underneath — visible, because sometimes that is
exactly where it has to go, and second, because it usually is not.

**Ask before moving.** `check` runs `CheckMigrate_Task`, the same provisioning checker the
cross-vCenter path uses, which answers per host with vCenter's own errors and warnings.
That turns "the migration failed after four minutes" into "this host cannot take it, and
here is the sentence that says why".

Nothing here decides *for* the operator: a host with errors is still shown, still labelled,
and still refuses to be the target. The judgement is theirs; the facts are ours.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .log import mod

log = mod("vmotion")


@dataclass
class Host:
    """One candidate, with everything the choice turns on."""

    name: str
    moref: str
    obj: object
    current: bool = False
    connected: bool = True
    maintenance: bool = False
    vms: int = 0
    # What the host is already carrying, as percentages. Straight from the same rows the
    # host list is drawn from, through the same two functions, so a host that reads 70%
    # there reads 70% here — two ways of computing "busy" is one way too many.
    cpu_pct: float = 0.0
    mem_pct: float = 0.0
    # What the guests are actually touching, as opposed to what the host has handed out.
    # Filled in by `load`, because unlike the two above it is not in the property
    # collector's answer — it is a performance counter and costs a query.
    active_pct: float = 0.0
    mem_total_kb: float = 0.0
    # Filled in by `check`, per host: vCenter's own sentences.
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checked: bool = False

    @property
    def available(self) -> bool:
        """Whether this host can be chosen at all — before any check has run."""
        return self.connected and not self.maintenance and not self.current

    def note(self) -> str:
        """The verdict, in a few words — the row is a comparison, not a report.

        vCenter's sentences run to a paragraph and a row cut to seventeen columns reads
        "The host does no…", which is worse than useless. `detail` carries the sentence,
        and the pane shows it for the host under the cursor where there is room for it.
        """
        if self.current:
            # Nothing: the row carries a marker instead. "the VM is here" was a sentence
            # in a column of three-word verdicts, and the one row it appeared on is the
            # one an operator is not choosing.
            return ""
        if not self.connected:
            return "not connected"
        if self.maintenance:
            return "in maintenance mode"
        if self.errors:
            return "✗ rejected"
        if self.warnings:
            return "⚠ warning"
        if self.checked:
            return "ok"
        return ""

    def detail(self) -> str:
        """vCenter's own sentence, when there is one."""
        if self.errors:
            return self.errors[0]
        if self.warnings:
            return self.warnings[0]
        return ""


@dataclass
class Group:
    """A cluster, or the standalone hosts, with its candidates."""

    name: str
    moref: str
    current: bool = False
    hosts: list[Host] = field(default_factory=list)


def targets(session, row: dict) -> list[Group]:
    """Every host this VM could move to, its own cluster first.

    Built from the inventory already in hand — the host rows carry their parent and their
    runtime state — so opening the pane costs nothing. Only the check goes to the vCenter.
    """
    from . import inventory

    here = _current_host_ref(row)
    hosts = inventory.rows_for(session, "h")
    clusters = {c["moref"]: c for c in inventory.rows_for(session, "cl")}

    # Which cluster the VM is in, decided by the host it is on rather than by its own
    # resource pool: a VM in a pool still runs on a host, and the host is what moves.
    home = next((h.get("parent") for h in hosts if h["moref"] == here), None)
    home = _ref(home)

    grouped: dict[str, Group] = {}
    for host in hosts:
        parent = _ref(host.get("parent")) or ""
        cluster = clusters.get(parent)
        key = parent or "standalone"
        if key not in grouped:
            grouped[key] = Group(
                # A host outside a cluster has a ComputeResource for a parent, which is
                # an implementation detail rather than something to show.
                name=cluster.get("name", "standalone hosts") if cluster else "standalone hosts",
                moref=key,
                current=bool(home) and parent == home,
            )
        from .objects import _host_cpu_pct, _host_mem_pct

        grouped[key].hosts.append(Host(
            name=host.get("name", "?"),
            moref=host["moref"],
            obj=host.get("obj"),
            current=host["moref"] == here,
            connected=(host.get("runtime.connectionState") or "connected") == "connected",
            maintenance=bool(host.get("runtime.inMaintenanceMode")),
            vms=len(host.get("vm") or []),
            cpu_pct=_host_cpu_pct(host),
            mem_pct=_host_mem_pct(host),
            mem_total_kb=(host.get("summary.hardware.memorySize") or 0) / 1024,
        ))

    groups = sorted(grouped.values(), key=lambda g: (not g.current, g.name.lower()))
    for group in groups:
        group.hosts.sort(key=lambda h: h.name.lower())
    return groups


def _ref(value) -> str:
    """A parent as a moref string, whether it arrived as one or as an object."""
    if value is None:
        return ""
    return getattr(value, "_moId", None) or str(value).rsplit(":", 1)[-1].strip("'")


def _current_host_ref(row: dict) -> str:
    """Where the VM is now. From the row when it is there, from the object otherwise."""
    known = row.get("runtime.host")
    if known is not None:
        return _ref(known)
    obj = row.get("obj")
    host = getattr(getattr(obj, "runtime", None), "host", None)
    return _ref(host) if host is not None else ""


def load(session, hosts: list[Host]) -> list[Host]:
    """Live active memory for every candidate, in one query.

    Consumed memory says how much the host has handed out; active says how much the guests
    are actually touching. They diverge widely — a host at 90% consumed and 30% active has
    room, and one at 60% consumed and 55% active has much less — and the difference is
    exactly what decides whether a destination can take another VM.

    A performance counter rather than a property, so it is not in the collector's answer
    and costs a `QueryPerf`. One, for all the hosts, the same rule the property collector
    follows.
    """
    from . import metrics

    wanted = [h for h in hosts if h.obj is not None]
    if not wanted:
        return hosts
    try:
        samples = metrics.sample_entities(session, [h.obj for h in wanted])
    except Exception as exc:  # noqa: BLE001 - a nicety, not a blocker
        # An account without the performance privilege, or a vCenter that will not answer,
        # must not cost the operator the host list. The bar reads zero and the two
        # numbers that come from properties are still there.
        log.warning(f"active memory unavailable: {exc}")
        return hosts
    for host in wanted:
        sample = samples.get(host.moref)
        if sample is None or not host.mem_total_kb:
            continue
        host.active_pct = min(100.0, sample.mem_active_kb / host.mem_total_kb * 100)
    return hosts


def check(session, vm, hosts: list[Host]) -> list[Host]:
    """Ask vCenter about each candidate, and write the answer onto it.

    One `CheckMigrate_Task` per host rather than one for all of them: the checker takes a
    single host, and a pane that greyed out every candidate because one call failed would
    be worse than one that asks three times.
    """
    from pyVmomi import vmodl

    from .ops import task

    checker = session.content.vmProvisioningChecker
    for host in hosts:
        if not host.available or host.obj is None:
            continue
        try:
            results = task(checker.CheckMigrate_Task(
                vm=vm, host=host.obj, testType=["hostTests", "datastoreTests",
                                                "networkTests", "resourcePoolTests"]))
        except vmodl.MethodFault as exc:
            # The check refusing is itself an answer, and the operator should see it
            # rather than a host that looks unexamined.
            host.errors = [getattr(exc, "msg", None) or type(exc).__name__]
            host.checked = True
            continue
        host.errors = [_sentence(f) for r in (results or []) for f in (r.error or [])]
        host.warnings = [_sentence(f) for r in (results or []) for f in (r.warning or [])]
        host.checked = True
        log.debug(f"check {host.name}: {len(host.errors)} errors, {len(host.warnings)} warnings")
    return hosts


def _sentence(fault) -> str:
    """vCenter's own words for a fault, falling back to its type when it has none."""
    text = (getattr(fault, "msg", "") or "").strip()
    return text or type(fault).__name__


def migrate(vm, host: Host, *, priority: str = "defaultPriority"):
    """Start the move. Returns the task, so the caller decides how to wait.

    `MigrateVM_Task` rather than `RelocateVM_Task`: this is a compute-only move within one
    vCenter, and the narrower call is the one that says so — no relocate spec to fill in
    wrongly, and vCenter picks the resource pool from the host.
    """
    log.info(f"vmotion {getattr(vm, 'name', '?')} -> {host.name}")
    return vm.MigrateVM_Task(host=host.obj, priority=priority)
