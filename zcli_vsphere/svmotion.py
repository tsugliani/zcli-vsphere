"""Where a VM's disks could go, and what moving them would cost.

The storage twin of `vmotion`, and deliberately the same shape: the candidates, in the
order they are actually considered, each with the one number that decides it — whether the
datastore has room — and vCenter's own verdict where it has one.

Three things make this a different question from a host vMotion:

* **The candidates are the datastores the VM's host can see.** A datastore mounted on
  three hosts of a four-host cluster is not a candidate for a VM on the fourth, and
  offering it produces a failure four minutes into a copy rather than a refusal now.
* **Space is the whole decision.** A host vMotion is about load; this is about whether
  what the VM occupies fits in what the datastore has left, with the thin/thick difference
  mattering more than anything else on the screen.
* **It takes minutes.** vCenter reports real progress for a relocate, which is why both
  surfaces draw a bar rather than a word.

Nothing here moves anything. `ops.relocate` does that, and the pane calls it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .errors import UsageError, fault_text
from .log import mod

log = mod("svmotion")

# What vCenter says when a datastore has room but not much of it. A move that leaves a
# datastore under this is not refused — it is somebody's decision — but it is said out
# loud, because the datastore that fills up is rarely the one anybody was watching.
TIGHT_PCT = 90.0


@dataclass
class Target:
    """One datastore this VM's disks could be moved to."""

    name: str
    moref: str
    kind: str = ""
    capacity: int = 0
    free: int = 0
    current: bool = False       # the VM is already here
    verdict: str = ""           # vCenter's own sentence when it refuses
    checked: bool = False

    @property
    def used_pct(self) -> float:
        if not self.capacity:
            return 0.0
        return (self.capacity - self.free) / self.capacity * 100

    def after(self, moving: int) -> float:
        """What the datastore would be at once this VM's disks land on it."""
        if not self.capacity:
            return 0.0
        return min(100.0, (self.capacity - self.free + moving) / self.capacity * 100)

    def fits(self, moving: int) -> bool:
        return self.free >= moving

    @property
    def available(self) -> bool:
        return not self.current and not self.verdict

    def as_json(self, moving: int = 0) -> dict:
        return {
            "name": self.name, "moref": self.moref, "type": self.kind or None,
            "capacity_bytes": self.capacity or None, "free_bytes": self.free or None,
            "used_pct": round(self.used_pct, 1),
            "after_pct": round(self.after(moving), 1) if moving else None,
            "fits": self.fits(moving) if moving else None,
            "current": self.current,
            "refused": self.verdict or None,
        }


@dataclass
class Plan:
    """What is being moved, and where it could go."""

    vm: str = ""
    moving: int = 0             # bytes the VM's disks occupy
    targets: list[Target] = field(default_factory=list)

    @property
    def usable(self) -> list[Target]:
        return [target for target in self.targets if target.available]


def occupied(vm) -> int:
    """How much this VM's disks actually occupy, which is what has to fit.

    `summary.storage.committed` rather than provisioned: a thin 200 GB disk with 8 GB
    written moves 8 GB, and refusing the move because 200 would not fit is refusing on a
    number that is not true today. Uncommitted is what it *may* grow into, and the target's
    own free space is checked again by vCenter at the moment it lands.
    """
    summary = getattr(vm, "summary", None)
    storage = getattr(summary, "storage", None)
    return int(getattr(storage, "committed", 0) or 0)


def _host_of(vm):
    runtime = getattr(vm, "runtime", None)
    return getattr(runtime, "host", None)


def targets(session, row: dict) -> Plan:
    """Every datastore the VM's host can see, the one it is on marked, biggest free first.

    Ordered by free space rather than by name: the question is where there is room, and a
    list sorted alphabetically makes the reader do the sorting.

    *Can see* is the whole of it. A datastore the host has not mounted was listed and
    greyed for a while, on the argument that "why is NFS-09 not in this list" is a question
    worth answering on screen. It is a question somebody asks once, and the price was a
    list where the rows that could not be chosen outnumbered the ones that could on any
    estate with more than one cluster — a chooser is read by looking for what to pick, and
    every unpickable row in it is read first and discarded. They are not candidates, so
    they are not in the list of candidates.
    """
    from . import inventory

    vm = row.get("obj")
    if vm is None:
        raise UsageError("no VM to move")

    plan = Plan(vm=row.get("name", "?"), moving=occupied(vm))
    host = _host_of(vm)
    visible = {getattr(datastore, "_moId", "") for datastore in (
        getattr(host, "datastore", None) or [])}
    here = {getattr(datastore, "_moId", "") for datastore in (
        getattr(vm, "datastore", None) or [])}

    for candidate in inventory.rows_for(session, "ds"):
        moref = candidate.get("moref", "")
        # `not visible` is a host that reported no datastores at all — nothing is known
        # rather than nothing is mounted, and hiding the whole list on that would be
        # answering a question nobody could then ask.
        if visible and moref not in visible:
            continue
        capacity = int(candidate.get("summary.capacity") or 0)
        free = int(candidate.get("summary.freeSpace") or 0)
        plan.targets.append(Target(
            name=candidate.get("name", "?"),
            moref=moref,
            kind=str(candidate.get("summary.type") or ""),
            capacity=capacity,
            free=free,
            current=moref in here,
        ))

    plan.targets.sort(key=lambda target: (target.current, -target.free))
    return plan


def check(session, vm, plan: Plan) -> Plan:
    """Ask vCenter whether each candidate would actually take this VM.

    The same pre-flight the host vMotion pane runs, on the other axis: `CheckRelocate_Task`
    per datastore. It is the difference between a refusal now and a failure four minutes
    into a copy — and vCenter's own sentence is better than any guess this tool could make
    about why.
    """
    from pyVmomi import vim

    from . import ops

    manager = getattr(session.content, "vmProvisioningChecker", None)
    if manager is None:
        return plan

    for target in plan.targets:
        if target.current:
            continue
        spec = vim.vm.RelocateSpec(datastore=_managed(session, target.moref))
        try:
            result = ops.task(manager.CheckRelocate_Task(vm=vm, spec=spec))
        except Exception as exc:  # noqa: BLE001 - a refusal is an answer, not a failure
            target.verdict = fault_text(exc)
            target.checked = True
            continue
        target.checked = True
        for entry in (result or []):
            faults = list(getattr(entry, "error", None) or [])
            if faults:
                target.verdict = _sentence(faults[0])
                break
    return plan


def _managed(session, moref: str):
    """The datastore managed object for a moref, without a second inventory read."""
    from pyVmomi import vim

    return vim.Datastore(moref, session.si._stub)


def _sentence(fault) -> str:
    """A check fault as one line."""
    inner = getattr(fault, "fault", None)
    return fault_text(inner if inner is not None else fault)


def move(vm, target: Target, *, priority: str = "defaultPriority"):
    """Start the relocate and hand back the task, for the caller to follow.

    Returned rather than waited on: a storage vMotion is minutes, vCenter reports real
    progress for it, and both surfaces draw that progress.
    """
    from pyVmomi import vim

    spec = vim.vm.RelocateSpec(datastore=_managed_from(vm, target.moref))
    log.info(f"relocating {vm.name} to {target.name}")
    return vm.RelocateVM_Task(spec=spec, priority=priority)


def _managed_from(vm, moref: str):
    from pyVmomi import vim

    return vim.Datastore(moref, vm._stub)


__all__ = ["TIGHT_PCT", "Plan", "Target", "check", "move", "targets"]
