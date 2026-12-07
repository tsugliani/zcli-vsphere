"""Mutating operations on VMs: power, devices, hardware.

Everything here funnels through :func:`task` so progress, failure and the fault message
are reported the same way regardless of which operation ran.

Two rules earn their keep in this module:

* **Guest operations refuse rather than degrade.** If Tools is not running,
  ``vm shutdown`` fails and says to use ``vm off`` — it never quietly pulls the cord.
* **Portgroup switching branches on the target's type**, never its name. A standard
  portgroup and a distributed portgroup need entirely different backing objects, and
  getting it wrong is a silent no-op.
"""

from __future__ import annotations

import re
import shlex
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

from pyVmomi import vim, vmodl

from .errors import Aborted, Protected, TaskFailed, UsageError, fault_text
from .log import mod

log = mod("ops")

GB = 1024**3


def _task_subject(handle) -> str:
    """``PowerOnVM_Task on zbox-01``, best effort.

    Best effort on purpose: this runs on the failure path as well as the happy one, and a
    log line that raises while describing a task is worse than a vague log line.
    """
    try:
        info = handle.info
        what = info.descriptionId or type(handle).__name__
        who = getattr(info.entityName, "strip", lambda: None)() or info.entityName or "?"
        return f"{what} on {who}"
    except Exception:  # noqa: BLE001 - see above
        return "task"


def task(handle, *, timeout: int = 1800, poll: float = 0.4, quiet: bool = False) -> object:
    """Wait for a vSphere task, translating the outcome into our error family.

    Every mutation in this module funnels through here, which is why the logging lives
    here and not at forty call sites: one line before and one after covers powering on a
    VM, growing a disk, moving a NIC and entering maintenance mode alike, and cannot fall
    out of step with an operation somebody adds later.

    `quiet` is for the tasks whose failure is an *answer*. Searching a datastore for a
    directory that is not there is a question, not an incident — and it printed three red
    ERROR lines through the middle of an upload's progress bar, one per probe, for a
    command that then worked. The exception is raised either way; only the log line drops
    to DEBUG.
    """
    subject = _task_subject(handle)
    started = time.monotonic()
    # DEBUG, not INFO. The completion line below says the same thing plus the outcome and
    # the duration, so at INFO this was one task per two identical-looking lines. Nothing
    # is lost by demoting it: the file sink always records DEBUG, so the "what was it
    # doing when it hung" case — the only case the opening line answers on its own — is
    # still in the file, and is still the first thing you drop the level to find.
    log.debug(f"task {subject} started")
    deadline = started + timeout
    while True:
        state = handle.info.state
        if state == vim.TaskInfo.State.success:
            log.info(f"task {subject} ok in {time.monotonic() - started:.1f}s")
            return handle.info.result
        if state == vim.TaskInfo.State.error:
            fault = handle.info.error
            detail = fault_text(fault)
            say = log.debug if quiet else log.error
            say(f"task {subject} failed after {time.monotonic() - started:.1f}s: {detail}")
            raise TaskFailed(
                handle.info.descriptionId or "task failed",
                detail=detail,
            )
        if time.monotonic() > deadline:
            log.error(f"task {subject} timed out after {timeout}s in state {state}")
            raise TaskFailed(f"timed out after {timeout}s", detail=handle.info.descriptionId)
        time.sleep(poll)


def progress(handle, *, timeout: int = 1800, session=None) -> Iterator[int]:
    """Yield task progress as a percentage, for a live progress bar.

    Pass `session` and a dropped connection is survived rather than reported. A migration
    is minutes of holding one socket open while reading `handle.info` every 0.4s, which is
    exactly the window a load balancer recycles an idle connection in — and the operator
    was told `RemoteDisconnected` about a migration that was running perfectly well on the
    other side.

    Re-attaching, not restarting: `relogin()` logs back in on the *same* stub, so the task
    handle already in hand stays valid and the next `handle.info` reads the same task. That
    distinction is the whole reason this is safe to do here and not by re-running the
    worker — running a relocate again would start a second relocate.
    """
    deadline = time.monotonic() + timeout
    last = -1
    while True:
        try:
            info = handle.info
        except Exception as exc:  # noqa: BLE001 - deciding what it was is the point
            if session is None or not session.recover(exc):
                raise
            log.info("connection was remade; still watching the same task")
            continue
        if info.state == vim.TaskInfo.State.success:
            yield 100
            return
        if info.state == vim.TaskInfo.State.error:
            fault = info.error
            raise TaskFailed(
                info.descriptionId or "task failed",
                detail=fault_text(fault),
            )
        if time.monotonic() > deadline:
            raise TaskFailed(f"timed out after {timeout}s")
        current = info.progress or 0
        if current != last:
            last = current
            yield current
        time.sleep(0.4)


# ── power ────────────────────────────────────────────────────────────────────

POWER_ON = "poweredOn"
POWER_OFF = "poweredOff"


def _tools_running(vm) -> bool:
    guest = vm.guest
    return bool(guest) and guest.toolsRunningStatus == "guestToolsRunning"


def _endpoint(obj) -> str:
    """The host this object's own API calls go to, as pyVmomi's stub records it.

    Read from the object rather than passed in: every power function here takes a managed
    object and nothing else, and threading a session through all of them to answer one
    question would be the sort of change that gets reverted for being noisy.
    """
    host = getattr(getattr(obj, "_stub", None), "host", "") or ""
    return host.rsplit(":", 1)[0].strip().lower() if host else ""


def serves_this_session(vm) -> bool:
    """True when this VM *is* the appliance answering the calls being made about it.

    A vCenter appliance is a VM in its own inventory, so `vm shutdown vcsa` is a perfectly
    well-formed request to end the session making it. It went through: Tools was running,
    so the guest-shutdown refusal did not apply, `ShutdownGuest()` was dispatched, and the
    reply never came because the thing that would have sent it was shutting down. What the
    operator saw was `unhandled RemoteDisconnected`, and what they had was a vCenter that
    stayed off for three days while its hosts kept answering — which reads as an outage,
    not as something a command did.

    Matched on evidence rather than on the name: the endpoint the stub is talking to,
    against the guest hostname and every address Tools reports. A VM merely *called* vcsa
    is somebody else's vCenter and none of this tool's business.
    """
    endpoint = _endpoint(vm)
    if not endpoint:
        return False
    return bool(_endpoint_addresses(endpoint) & _guest_addresses(getattr(vm, "guest", None)))


@lru_cache(maxsize=64)
def _endpoint_addresses(endpoint: str) -> set[str]:
    """The endpoint plus every address it resolves to. No DNS is not evidence either way.

    Cached per endpoint: the actions pane asks this once per guarded row on every repaint,
    and a DNS lookup on each arrow key is a network call spent re-learning a fact that
    does not change within a session.
    """
    known = {endpoint}
    try:
        import socket

        known.update(info[4][0] for info in socket.getaddrinfo(endpoint, None))
    except Exception:  # noqa: BLE001 - no DNS is not evidence either way
        pass
    return known


def _guest_addresses(guest) -> set[str]:
    """Every hostname and IP Tools reports for a VM, for matching against an endpoint."""
    mine = {(getattr(guest, "hostName", "") or "").strip().lower()}
    mine.add((getattr(guest, "ipAddress", "") or "").strip())
    for nic in getattr(guest, "net", None) or []:
        mine.update(address.strip() for address in (nic.ipAddress or []))
    mine.discard("")
    return mine


# Broadcom/VMware management appliances. A revert, a delete or a power operation on one of
# these takes down infrastructure the whole estate leans on, so the tool refuses them the
# way it refuses acting on the vCenter it is connected through.
#
# Detected from the OVF product the appliance was deployed with — the vendor *and* the
# product name — not the VM's display name, which an operator controls and a clone repeats.
# Both signals are required on purpose: `vendor` alone is too broad, and with no override
# to fall back on, a false positive would block legitimate work with no way through. A
# missed appliance is not catastrophic — it lands on the ordinary typed-name confirmation
# instead.
#
# A Photon *guest OS* is a third signal, decided 2026-08-31: the VCF services runtime VMs
# carry no OVF stamp and are still infrastructure VCF cannot lose, and nobody deploys bare
# Photon as a workload — it is Broadcom's appliance OS. This deliberately reverses the
# earlier "Photon is not swept in" restraint, which was written about the OVF *product*
# name and predates those unstamped runtime VMs.
_APPLIANCE_VENDORS = ("vmware", "broadcom")
_APPLIANCE_PRODUCTS = (
    "vcenter", "nsx", "sddc manager", "cloud foundation", "aria", "vrealize", "vrops",
    "site recovery", "vsphere replication", "log insight", "workspace one",
    "identity manager", "data services manager", "hcx", "avi load balancer",
)


def protected_appliance(vm) -> str | None:
    """The management product this VM *is*, when it is one — otherwise ``None``.

    Read from ``config.vAppConfig.product``, the OVF descriptor an appliance is deployed
    with, rather than from the name: the name is the operator's to change and a clone
    carries it unchanged, while the product stamp is the vendor's and says what the guest
    actually is. A Photon guest OS counts on its own — see `_photon_guest`.
    """
    config = getattr(vm, "config", None)
    products = getattr(getattr(config, "vAppConfig", None), "product", None)
    return (_appliance_identity(products)
            or _photon_guest(getattr(config, "guestFullName", None)))


def _appliance_identity(products) -> str | None:
    """The management product named by a list of OVF ``ProductInfo``, or ``None``.

    Split from `protected_appliance` so the per-VM guard and the estate-wide `protected_in`
    listing decide by exactly the same rule — vendor *and* product name — rather than each
    growing its own copy that drifts from the other.
    """
    for product in products or []:
        name = (getattr(product, "name", "") or "").strip()
        vendor = (getattr(product, "vendor", "") or "").strip()
        if (any(v in vendor.lower() for v in _APPLIANCE_VENDORS)
                and any(p in name.lower() for p in _APPLIANCE_PRODUCTS)):
            return f"{name} ({vendor})" if vendor else name
    return None


def _photon_guest(guest_full_name) -> str | None:
    """The guest OS name when it is Photon — Broadcom's appliance OS — otherwise ``None``.

    The signal for infrastructure that ships without an OVF stamp: the VCF services
    runtime VMs are critical to VCF and carry none, and their guest — `VMware Photon OS`
    — is not an OS anybody deploys as a workload. `Photon CRX` (the vCLS agents) matches
    too, and should: they run the cluster's own services. `config.guestFullName` is what
    the VM was *configured* as, which a clone repeats and an operator rarely touches —
    weaker than the vendor's OVF stamp, stronger than the display name.
    """
    name = (guest_full_name or "").strip()
    return name if "photon" in name.lower() else None


# The verbs `refuse_if_protected` stops, named for the listing so a reader learns what
# "protected" costs them without running one and reading the refusal.
PROTECTED_VERBS = ("power off", "shutdown", "restart", "reset", "hardware upgrade",
                   "destroy", "snapshot revert", "snapshot rm", "disk grow", "NIC change",
                   "guest run", "guest kill", "guest file rm/mv/upload")

# What each operation does, in the words both surfaces confirm with. One sentence per verb,
# here rather than in either surface: design/tui.md §zcli_confirm and design/cli.md
# §zcli_prompt both require the *same words* on both — two descriptions of one operation
# are two levels of alarm for one thing — and the TUI's actions and the CLI's prompts had
# each drifted into their own for a release. Read by `tui/actions.py` and `cli/ops_cmds.py`;
# the vApp, datastore, template and environment sentences live beside their own modules.
CONSEQUENCE: dict[str, str] = {
    "power on": "starts the guest, and anything it serves",
    "shutdown": "asks the guest to shut down",
    "restart": "asks the guest to reboot",
    "power off": "pulls the cord — the guest is not asked to shut down",
    "reset": "hard reset, like the button",
    "hardware upgrade": "an upgraded VM will not run on an older host, and the change cannot "
                        "be undone from here",
    "maintenance": "evacuates or refuses depending on DRS",
}

# The impacting verbs per object type — what a declared "block-all" entry blocks and what the
# audit prints. Reads and the additive verbs (`on`, `mount`, `snapshot create`, `exit`
# maintenance) never appear, because a protected object stays recoverable. The verbs match
# the CLI subcommands a reader would type. See AGENTS.md §8b.
IMPACTING: dict[str, tuple[str, ...]] = {
    "vm": ("off", "shutdown", "restart", "reset", "hw upgrade", "rm", "snapshot revert",
           "snapshot rm", "disk grow", "disk add", "net", "move", "xvmotion",
           # Inside the guest, over Tools. A command or a kill can take the appliance down
           # from within; an upload with `--force` replaces a file a service runs from; a
           # delete or a rename is the same thing by another route. The reads stay open, and
           # so does `mkdir` — an empty directory takes nothing down.
           "guest run", "guest kill", "guest files rm", "guest files mv", "guest files upload"),
    # `restart` and `stop` named a host reboot and shutdown this tool has never had; the
    # verbs here are the ones a reader can type. Stopping or restarting a service is what
    # takes a host's SSH or shell away, and a setting changes how it behaves — `start`,
    # `enable` and `exit` maintenance stay open.
    "host": ("maintenance", "service stop", "service restart", "settings"),
    "ds": ("unmount", "rm"),
    "pg": ("rm", "edit"),
    # Every way a vApp's members go down at once, and the destroy. `on` stays open.
    "vapp": ("off", "shutdown", "suspend", "restart", "rm"),
    "folder": ("rm",),
    "template": ("edit", "rm"),
    # Disabling HA drops the cluster's failover protection, and a reset drops it for the
    # length of the reconfigure; enabling it and reading it never do, so they stay open.
    "cluster": ("vsphere-ha disable", "vsphere-ha reset"),
}

# The operator's declared list for the vCenter this process is connected to, moref -> entry.
# Set by the session on connect (`set_declared`) and read by the guard — a module global
# rather than threaded through every ops function, the same shape as the endpoint-address
# cache above, because a process talks to one vCenter at a time and `--all-envs` sets it per
# environment. See AGENTS.md §8b.
_DECLARED: dict[str, Any] = {}


def set_declared(entries: dict[str, Any]) -> None:
    """Replace the declared-protection lookup for the currently connected vCenter."""
    global _DECLARED
    _DECLARED = dict(entries or {})


def declared_protection(moref: str) -> Any:
    """The declared entry protecting this moref in the current vCenter, or ``None``."""
    return _DECLARED.get(moref) if moref else None


def protected_in(session, rows: list[dict]) -> list[dict]:
    """Every protected object among these VM rows — what the tool will not touch, and why.

    One batched read of two properties across the whole set, the way `snapshots_across`
    reads trees: the OVF product each was deployed with, and the guest addresses that say
    whether it is the vCenter this session is talking through. The decision is then the
    same one the guard makes at the point of action — `serves_this_session` and
    `_appliance_identity` — so the list cannot promise a protection the guard does not keep,
    or miss one it does.
    """
    objs = [row["obj"] for row in rows if row.get("obj") is not None]
    if not objs:
        return []
    try:
        collected = session.collect_for(objs, ("guest", "config.vAppConfig.product"))
    except Exception as exc:  # noqa: BLE001 - a listing survives a vCenter that will not say
        log.warning(f"could not read appliance product info: {exc!r}")
        collected = {}

    endpoint = _endpoint(objs[0])
    known = _endpoint_addresses(endpoint) if endpoint else set()

    found: list[dict] = []
    for row in rows:
        moref = row.get("moref")
        state = collected.get(moref, {})
        base = {"name": row.get("name"), "moref": moref, "path": row.get("path")}
        if known and (known & _guest_addresses(state.get("guest"))):
            found.append({**base, "reason": "this session's vCenter", "product": None,
                          "source": "recognised"})
            continue
        identity = (_appliance_identity(state.get("config.vAppConfig.product"))
                    or _photon_guest(row.get("config.guestFullName")))
        if identity:
            found.append({**base, "reason": "management appliance", "product": identity,
                          "source": "recognised"})
            continue
        entry = declared_protection(moref)
        if entry:
            found.append({**base, "reason": "declared", "product": None,
                          "source": "declared", "verbs": list(entry.verbs),
                          "note": entry.note})
    return found


def protection_of(row: dict) -> str | None:
    """Why this row is protected — or ``None``. Decided from what a listing collected.

    The row-shaped twin of the guard, for the surfaces that *say* rather than act: the
    page's flags chip and the actions pane. It reads the collected OVF stamp and matches
    the collected guest addresses against the stub's endpoint, so drawing it costs no
    call — which also means a VM collected without its stamp shows no chip while the
    guard at the point of action, which reads the object, still refuses. The two may
    disagree only in that direction: this one saying less than the guard enforces, never
    promising a protection the guard does not keep.
    """
    if _is_session_vcenter_row(row):
        return "this session's vCenter"
    recognised = (_appliance_identity(row.get("config.vAppConfig.product"))
                  or _photon_guest(row.get("config.guestFullName")))
    if recognised:
        return recognised
    entry = declared_protection(row.get("moref", ""))
    if entry:
        added = getattr(entry, "added", None)
        return f"Added: {added.date().isoformat()}" if added is not None else "declared"
    return None


def _is_session_vcenter_row(row: dict) -> bool:
    """Whether this row is the vCenter the session connects through — from what a listing
    collected, matching the stub's endpoint against the guest addresses on the row."""
    obj = row.get("obj")
    endpoint = _endpoint(obj) if obj is not None else ""
    if not endpoint:
        return False
    mine = {(row.get("guest.hostName") or "").strip().lower(),
            (row.get("guest.ipAddress") or "").strip()}
    mine.discard("")
    return bool(mine & _endpoint_addresses(endpoint))


def _session_vcenter_refusal(name: str, moref: str, what: str) -> Protected:
    return Protected(
        name, verb=what, moref=moref,
        reason="this session's vCenter — the call would end the session carrying it out",
        guidance="do it from the ESXi host that runs it",
    )


def _appliance_refusal(name: str, moref: str, appliance: str, what: str) -> Protected:
    return Protected(
        name, verb=what, moref=moref,
        reason=f"management appliance — {appliance}",
        guidance="do it from the vSphere Client or the appliance's own tooling",
    )


def _declared_refusal(name: str, moref: str, entry: Any, what: str) -> Protected:
    added = getattr(entry, "added", None)
    when = added.date().isoformat() if added is not None else ""
    return Protected(
        name, verb=what, moref=moref,
        reason=f"Object was protected on {when}" if when else "Object was protected",
        lift=f"zcli-vsphere protected rm {name}",
    )


def refuse_protected_rows(rows: list[dict], what: str) -> None:
    """Refuse *before* the ceremony, from rows a command already holds.

    The guard inside each ops function still stands — it reads the live object and is the
    one that must not miss — but it fires after the confirmation, which had an operator
    type a name and answer a prompt only to be refused. This is the same decision made
    from the collected rows, raised before anything is asked, with the same words.
    """
    for row in rows:
        name, moref = row.get("name", "?"), row.get("moref", "")
        # The source, decided directly rather than parsed back out of the display label —
        # the chip's text is `Added: <date>` for a declared object now, which is for reading,
        # not for branching on.
        if _is_session_vcenter_row(row):
            raise _session_vcenter_refusal(name, moref, what)
        recognised = (_appliance_identity(row.get("config.vAppConfig.product"))
                      or _photon_guest(row.get("config.guestFullName")))
        if recognised:
            raise _appliance_refusal(name, moref, recognised, what)
        entry = declared_protection(moref)
        if entry:
            raise _declared_refusal(name, moref, entry, what)


def refuse_if_protected(vm, what: str) -> None:
    """Refuse an impacting action on infrastructure the estate cannot afford to lose.

    Three cases, one rule — a management appliance or an object the operator declared
    off-limits is not something this tool will be the thing that took down:

    * **the vCenter this session connects through** — the request and the appliance that
      would carry it out are the same one, so there is no safe way through this session.
    * **any other Broadcom/VMware management appliance** — recognised from its OVF product
      stamp; a reflex `revert` or `off` on the wrong row is an outage.
    * **any object on the operator's declared list** — added with `protected add`, off-limits
      until `protected rm` lifts it.

    All three are absolute: no `-y` skips them. See AGENTS.md §8b.
    """
    name = getattr(vm, "name", "?")
    moref = getattr(vm, "_moId", "") or ""
    if serves_this_session(vm):
        raise _session_vcenter_refusal(name, moref, what)
    appliance = protected_appliance(vm)
    if appliance:
        raise _appliance_refusal(name, moref, appliance, what)
    entry = declared_protection(moref)
    if entry:
        raise _declared_refusal(name, moref, entry, what)


def power_on(vm) -> str:
    if vm.runtime.powerState == POWER_ON:
        return "already on"
    task(vm.PowerOnVM_Task())
    return "poweredOn"


def power_off(vm) -> str:
    """Hard power off — the equivalent of pulling the cord."""
    refuse_if_protected(vm, "hard power off")
    if vm.runtime.powerState == POWER_OFF:
        return "already off"
    task(vm.PowerOffVM_Task())
    return "poweredOff"


def shutdown(vm, *, wait: int = 300) -> str:
    """Graceful guest shutdown. Refuses without Tools rather than falling back to hard."""
    refuse_if_protected(vm, "guest shutdown")
    if vm.runtime.powerState == POWER_OFF:
        return "already off"
    if not _tools_running(vm):
        raise UsageError(
            f"{vm.name} has no running VMware Tools",
            detail="a guest shutdown needs Tools to receive the request",
            hint=f"zcli-vsphere vm off {vm.name}  (hard power off)",
        )
    vm.ShutdownGuest()
    deadline = time.monotonic() + wait
    while vm.runtime.powerState != POWER_OFF:
        if time.monotonic() > deadline:
            raise TaskFailed(
                f"{vm.name} did not shut down within {wait}s",
                hint=f"zcli-vsphere vm off {vm.name}",
            )
        time.sleep(1)
    return "poweredOff"


def restart(vm) -> str:
    """Graceful guest reboot. Same refusal as shutdown."""
    refuse_if_protected(vm, "guest reboot")
    if vm.runtime.powerState != POWER_ON:
        raise UsageError(f"{vm.name} is not powered on")
    if not _tools_running(vm):
        raise UsageError(
            f"{vm.name} has no running VMware Tools",
            hint=f"zcli-vsphere vm reset {vm.name}  (hard reset)",
        )
    vm.RebootGuest()
    return "reboot requested"


# ── snapshots ────────────────────────────────────────────────────────────────
#
# The reading half lives in `storage.py`; this is the acting half, and it is deliberately
# two verbs. There is no `revert`: reverting is unrecoverable, it takes everything written
# since the snapshot with it, and a terminal is unusually good at doing something to the
# object you did not mean. Taking one and removing one are both survivable — a snapshot
# taken by mistake costs disk, and a snapshot removed by mistake costs the ability to go
# back, which is why *that* one is guarded rather than merely confirmed.


def take_snapshot(vm, name: str, *, description: str = "", memory: bool = False,
                  quiesce: bool = False) -> str:
    """Take a snapshot. `memory` captures RAM, `quiesce` asks Tools to still the disk.

    The two options are not interchangeable and neither is free:

    * **memory** writes the guest's RAM beside the disks — a 64 GB VM writes 64 GB — and
      makes the snapshot resumable rather than crash-consistent. Only meaningful on a
      running VM, and vSphere ignores it on one that is off.
    * **quiesce** asks VMware Tools to flush the guest's filesystems first, so what is on
      disk is a filesystem rather than the state after a power cut. It needs Tools, and it
      is refused rather than silently skipped when they are not there.
    """
    if memory and vm.runtime.powerState != POWER_ON:
        raise UsageError(
            f"{vm.name} is not running, so there is no memory to capture",
            hint=f"zcli-vsphere vm snapshot create {vm.name} {name!r}   (without --memory)")
    if quiesce and not _tools_running(vm):
        raise UsageError(
            f"{vm.name} has no running VMware Tools",
            detail="quiescing asks the guest to flush its filesystems; without Tools "
                   "nothing hears the request and the result is a crash-consistent copy "
                   "wearing a name that says otherwise",
            hint=f"zcli-vsphere vm snapshot create {vm.name} {name!r}   (without --quiesce)")
    task(vm.CreateSnapshot_Task(name=name, description=description,
                                memory=bool(memory), quiesce=bool(quiesce)))
    return name


def remove_snapshot(node, *, children: bool = False) -> str:
    """Remove one snapshot, or it and everything under it.

    `consolidate=True` because the delta this leaves behind is the whole cost of having
    taken it: a removal that does not consolidate leaves the redo log on the datastore and
    a VM that needs a separate operation nobody remembers to run.
    """
    task(node.snapshot.RemoveSnapshot_Task(removeChildren=bool(children), consolidate=True))
    return "removed with its children" if children else "removed"


def revert_snapshot(node) -> str:
    """Revert the VM to a snapshot: its disks, and its memory where the snapshot has it.

    Everything written since the snapshot is discarded and there is no undo — the caller is
    expected to have made that plain and asked for it. `suppressPowerOn` is left at its
    default, so the VM comes back in the power state the snapshot was taken in: a snapshot
    taken with memory resumes running from where it was, a disk-only one lands powered off.
    """
    task(node.snapshot.RevertToSnapshot_Task())
    return "reverted"


def reset(vm) -> str:
    refuse_if_protected(vm, "reset")
    if vm.runtime.powerState != POWER_ON:
        raise UsageError(f"{vm.name} is not powered on")
    task(vm.ResetVM_Task())
    return "reset"

def wait_for_ip(vm, *, timeout: int = 300) -> str | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        address = vm.guest.ipAddress if vm.guest else None
        if address:
            return address
        time.sleep(2)
    return None


# ── snapshots ───────────────────────────────────────────────────────────────
#
# Read-only, deliberately. Creating, reverting and deleting snapshots were removed from
# both surfaces: a revert or a delete destroys state nothing else recovers, and neither a
# keystroke in a list nor a one-line command is a big enough gesture for that. What remains
# is the count, which `vm rm` uses to say what a destroy is about to take with it.
# ── snapshots ────────────────────────────────────────────────────────────────



def snapshot_tree(vm) -> list[tuple[int, object, bool]]:
    """Flatten the snapshot tree to (depth, node, is_current) in display order."""
    info = vm.snapshot
    if info is None:
        return []
    current = info.currentSnapshot
    out: list[tuple[int, object, bool]] = []

    def walk(nodes, depth: int) -> None:
        for node in nodes:
            out.append((depth, node, current is not None and node.snapshot == current))
            walk(node.childSnapshotList or [], depth + 1)

    walk(info.rootSnapshotList or [], 0)
    return out





def snapshot_count(vm) -> tuple[int, int]:
    """(count, total bytes). Size is per-snapshot ``dataSize`` summed over the tree."""
    nodes = snapshot_tree(vm)
    total = 0
    for _, node, _ in nodes:
        # Not every vSphere version populates dataSize; absent is 0 rather than a crash.
        total += getattr(node, "dataSize", 0) or 0
    return len(nodes), total


# ── devices ──────────────────────────────────────────────────────────────────


def devices(vm, kind: type) -> list:
    return [d for d in vm.config.hardware.device if isinstance(d, kind)]


def cdroms(vm) -> list:
    return devices(vm, vim.vm.device.VirtualCdrom)


def cdrom_attachment(device) -> tuple[str, bool]:
    """``(what it is attached to, whether it is connected)``.

    The second value is only whether the device is connected — not whether it pins the VM.
    That call is `cdrom_pin_note`'s, because a mounted ISO pins nothing when its datastore
    is shared, and only the datastore knows. A connected client or host device does pin, and
    the client-device case is worse: the drive belongs to whichever workstation had the
    console open.
    """
    backing = getattr(device, "backing", None)
    connected = bool(device.connectable and device.connectable.connected)
    if isinstance(backing, vim.vm.device.VirtualCdrom.IsoBackingInfo):
        return (backing.fileName or "iso"), connected
    if isinstance(backing, vim.vm.device.VirtualCdrom.RemotePassthroughBackingInfo):
        return ("client device" if connected else ""), connected
    if isinstance(backing, vim.vm.device.VirtualCdrom.AtapiBackingInfo):
        return (getattr(backing, "deviceName", "") or "host device"), connected
    if isinstance(backing, vim.vm.device.VirtualCdrom.PassthroughBackingInfo):
        return (getattr(backing, "deviceName", "") or "host passthrough"), connected
    return "", connected


def cdrom_pin_note(device, datastores: dict[str, bool | None] | None = None) -> str:
    """The migration warning a *connected* CD device earns, or "" when it earns none.

    The blanket "pins this VM to its host" was wrong for the common case. An ISO on a
    datastore every host can reach travels with a vMotion — it pins nothing — so only a
    *local* datastore, mounted by a single host, pins the VM there. A client device pins it
    to whichever workstation has the console open; a host's own drive pins it to that host.

    `datastores` maps a datastore name to its ``summary.multipleHostAccess``. An ISO whose
    datastore is shared, or one we cannot see, earns no warning: silence beats a false claim,
    which is the whole point of not saying "pinned" about a share every host mounts.
    """
    backing = getattr(device, "backing", None)
    if not (device.connectable and device.connectable.connected):
        return ""
    if isinstance(backing, vim.vm.device.VirtualCdrom.IsoBackingInfo):
        name = (backing.fileName or "").split("]")[0].lstrip("[")
        shared = (datastores or {}).get(name)
        # Only a datastore we can confirm is local (mounted by one host) pins the VM.
        return "pins this VM to its host" if shared is False else ""
    if isinstance(backing, vim.vm.device.VirtualCdrom.RemotePassthroughBackingInfo):
        return "pins this VM to the console's workstation"
    if isinstance(backing, (vim.vm.device.VirtualCdrom.AtapiBackingInfo,
                            vim.vm.device.VirtualCdrom.PassthroughBackingInfo)):
        return "pins this VM to its host"
    return ""


def nics(vm) -> list:
    return devices(vm, vim.vm.device.VirtualEthernetCard)


def disks(vm) -> list:
    return devices(vm, vim.vm.device.VirtualDisk)


def nic_label(device) -> str:
    """``Network adapter 1`` -> ``nic0``, so the label matches what the docs show."""
    label = device.deviceInfo.label
    digits = "".join(ch for ch in label if ch.isdigit())
    return f"nic{int(digits) - 1}" if digits else label


def disk_label(device) -> str:
    label = device.deviceInfo.label
    digits = "".join(ch for ch in label if ch.isdigit())
    return f"disk{digits}" if digits else label


def cdrom_label(device) -> str:
    """``CD/DVD drive 1`` -> ``cdrom1``, matching the `disk1` form beside it."""
    digits = "".join(ch for ch in device.deviceInfo.label if ch.isdigit())
    return f"cdrom{digits}" if digits else "cdrom"


def find_nic(vm, name: str):
    for device in nics(vm):
        if name in (nic_label(device), device.deviceInfo.label):
            return device
    raise UsageError(
        f"{vm.name} has no NIC {name}",
        detail="present: " + ", ".join(nic_label(d) for d in nics(vm)),
    )


def find_disk(vm, name: str):
    for device in disks(vm):
        if name in (disk_label(device), device.deviceInfo.label):
            return device
    raise UsageError(
        f"{vm.name} has no disk {name}",
        detail="present: " + ", ".join(disk_label(d) for d in disks(vm)),
    )


def network_name(session, device) -> str:
    """Resolve a NIC's current network, whichever backing type it uses."""
    backing = device.backing
    if isinstance(backing, vim.vm.device.VirtualEthernetCard.NetworkBackingInfo):
        return backing.deviceName or (
            session.path(backing.network._moId).rsplit("/", 1)[-1] if backing.network else "?"
        )
    if isinstance(
        backing, vim.vm.device.VirtualEthernetCard.DistributedVirtualPortBackingInfo
    ):
        key = backing.port.portgroupKey
        for row in session.collect(vim.dvs.DistributedVirtualPortgroup, ("name", "key")):
            if row.get("key") == key:
                return row.get("name", key)
        return key
    return type(backing).__name__


def backing_kind(device) -> str:
    backing = device.backing
    if isinstance(
        backing, vim.vm.device.VirtualEthernetCard.DistributedVirtualPortBackingInfo
    ):
        return "dvpg"
    if isinstance(backing, vim.vm.device.VirtualEthernetCard.NetworkBackingInfo):
        return "std"
    return "other"


def _reconfigure(vm, spec: vim.vm.ConfigSpec) -> None:
    try:
        task(vm.ReconfigVM_Task(spec))
    except vmodl.MethodFault as exc:
        raise TaskFailed("ReconfigVM_Task failed", detail=getattr(exc, "msg", str(exc))) from exc


# ── cluster vSphere HA ───────────────────────────────────────────────────────


def cluster_ha_enabled(cluster) -> bool:
    """Whether vSphere HA is on, read from the cluster's live configuration."""
    das = getattr(getattr(cluster, "configurationEx", None), "dasConfig", None)
    return bool(getattr(das, "enabled", False))


def start_cluster_ha(cluster, enabled: bool):
    """Begin turning vSphere HA on or off, and return the task handle without waiting.

    The caller waits — so it can watch the hosts re-elect a master while the reconfigure
    runs. ``modify=True`` is a **partial** reconfigure: a spec that sets one field leaves
    every other HA parameter — admission control, host and VM monitoring, the failover
    policy — exactly as it was. Sending a whole ``DasConfigInfo`` would reset those to the
    spec's own defaults, which is the silent damage this narrow spec avoids, and the reason
    enable/disable can promise they change nothing but the switch.
    """
    spec = vim.cluster.ConfigSpecEx()
    spec.dasConfig = vim.cluster.DasConfigInfo(enabled=enabled)
    try:
        return cluster.ReconfigureComputeResource_Task(spec, modify=True)
    except vmodl.MethodFault as exc:
        raise TaskFailed("ReconfigureComputeResource_Task failed",
                         detail=getattr(exc, "msg", str(exc))) from exc


def set_cluster_ha(cluster, enabled: bool) -> None:
    """Turn vSphere HA on or off and wait for the reconfigure task — the host election that
    follows is the caller's to watch."""
    task(start_cluster_ha(cluster, enabled))


def set_network(session, vm, nic: str, network_obj, *, connect: bool | None = None) -> dict:
    """Move a NIC to another network.

    The backing object is chosen from the **target network's type**. A DVPG needs a
    ``DistributedVirtualPortBackingInfo`` carrying the switch UUID and portgroup key; a
    standard portgroup needs a ``NetworkBackingInfo`` with a device name. Building the
    wrong one is accepted by vCenter and then does nothing, which is the classic silent
    failure this function exists to prevent.
    """
    # Guarded like the power verbs: moving an appliance's leg to another portgroup — or
    # a vCenter's, this session's own network path — is an outage with a smaller keystroke.
    refuse_if_protected(vm, "NIC change")
    device = find_nic(vm, nic)
    was = backing_kind(device)

    if isinstance(network_obj, vim.dvs.DistributedVirtualPortgroup):
        switch_uuid = network_obj.config.distributedVirtualSwitch.uuid
        backing = vim.vm.device.VirtualEthernetCard.DistributedVirtualPortBackingInfo(
            port=vim.dvs.PortConnection(
                switchUuid=switch_uuid, portgroupKey=network_obj.key
            )
        )
        now, detail = "dvpg", f"switch {switch_uuid[:11]}… · portgroupKey {network_obj.key}"
    else:
        backing = vim.vm.device.VirtualEthernetCard.NetworkBackingInfo(
            deviceName=network_obj.name, network=network_obj
        )
        now, detail = "std", f"deviceName {network_obj.name}"

    device.backing = backing
    if connect is not None:
        device.connectable = vim.vm.device.VirtualDevice.ConnectInfo(
            connected=connect, startConnected=connect, allowGuestControl=True
        )

    change = vim.vm.device.VirtualDeviceSpec(
        operation=vim.vm.device.VirtualDeviceSpec.Operation.edit, device=device
    )
    _reconfigure(vm, vim.vm.ConfigSpec(deviceChange=[change]))
    log.info(f"{vm.name} {nic} {was} → {now} {network_obj.name}")
    return {"nic": nic, "was": was, "now": now, "detail": detail, "network": network_obj.name}


def set_nic_connected(vm, nic: str, connected: bool) -> str:
    # Disconnecting a management appliance's NIC is a power-off as far as the estate is
    # concerned, and connecting one is half of the same edit — one guard for the pair.
    refuse_if_protected(vm, "NIC change")
    device = find_nic(vm, nic)
    device.connectable = vim.vm.device.VirtualDevice.ConnectInfo(
        connected=connected, startConnected=connected, allowGuestControl=True
    )
    change = vim.vm.device.VirtualDeviceSpec(
        operation=vim.vm.device.VirtualDeviceSpec.Operation.edit, device=device
    )
    _reconfigure(vm, vim.vm.ConfigSpec(deviceChange=[change]))
    return "connected" if connected else "disconnected"


def grow_disk(vm, name: str, new_gb: float) -> dict:
    """Grow a disk. Shrinking is refused: vSphere has no safe shrink, and attempting it
    corrupts the guest filesystem."""
    # An appliance's disks are the vendor's layout, not spare room: growing one is a
    # reconfigure of infrastructure, and it is done from the appliance's own tooling.
    refuse_if_protected(vm, "disk grow")
    device = find_disk(vm, name)
    current_kb = device.capacityInKB
    new_kb = int(new_gb * GB / 1024)

    if new_kb < current_kb:
        raise UsageError(
            f"cannot shrink {name}: {current_kb / (1024 * 1024):.0f} GB → {new_gb:g} GB",
            detail="vSphere has no safe shrink operation",
        )
    if new_kb == current_kb:
        return {"disk": name, "from_gb": current_kb / (1024 * 1024), "to_gb": new_gb,
                "changed": False}

    device.capacityInKB = new_kb
    change = vim.vm.device.VirtualDeviceSpec(
        operation=vim.vm.device.VirtualDeviceSpec.Operation.edit, device=device
    )
    _reconfigure(vm, vim.vm.ConfigSpec(deviceChange=[change]))
    return {
        "disk": name,
        "from_gb": current_kb / (1024 * 1024),
        "to_gb": new_gb,
        "changed": True,
    }


def add_disk(vm, size_gb: float, *, thin: bool = True, datastore=None) -> str:
    """Add a disk, creating a SCSI controller first if the VM has none.

    A freshly-created VM legitimately has no controller. Refusing would be technically
    correct and useless, so one is added in the same reconfigure.
    """
    changes = []
    controllers = devices(vm, vim.vm.device.VirtualSCSIController)

    if controllers:
        controller_key = controllers[0].key
        used = {d.unitNumber for d in disks(vm) if d.controllerKey == controller_key}
        added_controller = False
    else:
        # A negative key is the pyvmomi convention for "new device in this same spec",
        # which is what lets the disk reference a controller that does not exist yet.
        controller_key = -100
        controller = vim.vm.device.ParaVirtualSCSIController(
            key=controller_key, busNumber=0, sharedBus="noSharing"
        )
        changes.append(
            vim.vm.device.VirtualDeviceSpec(
                operation=vim.vm.device.VirtualDeviceSpec.Operation.add, device=controller
            )
        )
        used, added_controller = set(), True

    unit = next(n for n in range(16) if n != 7 and n not in used)  # unit 7 is reserved

    backing = vim.vm.device.VirtualDisk.FlatVer2BackingInfo(
        diskMode="persistent", thinProvisioned=thin
    )
    if datastore is not None:
        backing.datastore = datastore

    disk = vim.vm.device.VirtualDisk(
        backing=backing,
        capacityInKB=int(size_gb * GB / 1024),
        controllerKey=controller_key,
        unitNumber=unit,
    )
    changes.append(
        vim.vm.device.VirtualDeviceSpec(
            operation=vim.vm.device.VirtualDeviceSpec.Operation.add,
            fileOperation=vim.vm.device.VirtualDeviceSpec.FileOperation.create,
            device=disk,
        )
    )
    _reconfigure(vm, vim.vm.ConfigSpec(deviceChange=changes))
    note = f"added {size_gb:g} GB {'thin' if thin else 'thick'} on unit {unit}"
    return note + " (with a new SCSI controller)" if added_controller else note


def add_nic(vm, network_obj, *, kind: str = "vmxnet3") -> str:
    card_types = {
        "vmxnet3": vim.vm.device.VirtualVmxnet3,
        "e1000e": vim.vm.device.VirtualE1000e,
        "e1000": vim.vm.device.VirtualE1000,
    }
    if kind not in card_types:
        raise UsageError(f"unknown NIC type: {kind}", hint="one of: " + ", ".join(card_types))

    card = card_types[kind]()
    if isinstance(network_obj, vim.dvs.DistributedVirtualPortgroup):
        card.backing = vim.vm.device.VirtualEthernetCard.DistributedVirtualPortBackingInfo(
            port=vim.dvs.PortConnection(
                switchUuid=network_obj.config.distributedVirtualSwitch.uuid,
                portgroupKey=network_obj.key,
            )
        )
    else:
        card.backing = vim.vm.device.VirtualEthernetCard.NetworkBackingInfo(
            deviceName=network_obj.name, network=network_obj
        )
    card.connectable = vim.vm.device.VirtualDevice.ConnectInfo(
        connected=True, startConnected=True, allowGuestControl=True
    )

    change = vim.vm.device.VirtualDeviceSpec(
        operation=vim.vm.device.VirtualDeviceSpec.Operation.add, device=card
    )
    _reconfigure(vm, vim.vm.ConfigSpec(deviceChange=[change]))
    return f"added {kind} on {network_obj.name}"


# ── hardware ─────────────────────────────────────────────────────────────────


def set_hardware(vm, *, cpu: int | None = None, memory_mb: int | None = None,
                 nested_hv: bool | None = None) -> list[dict]:
    """Change CPU, memory and nested hardware virtualization, one at a time so a hot-add
    limitation on one does not block the others. Returns what happened per field, including
    what was deferred and why."""
    results: list[dict] = []
    powered_on = vm.runtime.powerState == POWER_ON
    config = vm.config

    # "Expose hardware assisted virtualization to the guest OS": a hypervisor in the guest
    # (nested ESXi, KVM on Talos) needs it, and vSphere only changes it with the VM off.
    current_hv = bool(getattr(config, "nestedHVEnabled", False))
    if nested_hv is not None and nested_hv != current_hv:
        if vm.runtime.powerState != POWER_OFF:
            results.append({"field": "nested-hv", "applied": False, "from": current_hv,
                            "to": nested_hv, "reason": "changes only while off"})
        else:
            _reconfigure(vm, vim.vm.ConfigSpec(nestedHVEnabled=nested_hv))
            results.append({"field": "nested-hv", "applied": True, "from": current_hv,
                            "to": nested_hv})

    for field, value, hot_add, current in (
        ("cpu", cpu, config.cpuHotAddEnabled, config.hardware.numCPU),
        ("memory", memory_mb, config.memoryHotAddEnabled, config.hardware.memoryMB),
    ):
        if value is None or value == current:
            continue
        # Reducing CPU or memory always needs a power cycle, regardless of hot-add.
        needs_off = powered_on and (not hot_add or value < current)
        if needs_off:
            results.append(
                {"field": field, "applied": False, "from": current, "to": value,
                 "reason": "hot-add disabled" if not hot_add else "cannot reduce while on"}
            )
            continue
        spec = vim.vm.ConfigSpec()
        if field == "cpu":
            spec.numCPUs = value
        else:
            spec.memoryMB = value
        _reconfigure(vm, spec)
        results.append({"field": field, "applied": True, "from": current, "to": value})
    return results


def hardware_version(vm) -> int:
    """`vmx-21` as 21. `0` when the VM cannot say, which is not a number to compare."""
    raw = getattr(vm.config, "version", "") or ""
    digits = raw.rsplit("-", 1)[-1]
    return int(digits) if digits.isdigit() else 0


def upgrade_hardware(vm, *, version: str | None = None) -> str:
    """Raise a VM's virtual hardware version. Refuses while it is powered on.

    The version an operator actually wants is almost always "the newest this host can
    run", which is what vCenter does when asked for none — so `version` is the exception
    rather than the argument.

    This exists because it was missing, and the gap had teeth: vSphere Data Sets need
    hardware 20 or newer, and a VM cloned from a template built in 2019 arrives at 14. The
    feature is present on the vCenter, present on the host, and refused on the VM, and the
    tool that reported the refusal could not fix it.

    Refuses on a running VM rather than scheduling the upgrade for the next power cycle.
    `ScheduledHardwareUpgradeInfo` would make this succeed now and change the machine
    later, which is a thing to have asked for explicitly and never a thing to do because a
    command was typed at the wrong time.
    """
    refuse_if_protected(vm, "hardware upgrade")
    was = getattr(vm.config, "version", "") or "unknown"
    if vm.runtime.powerState != POWER_OFF:
        raise UsageError(
            f"{vm.name} is powered on",
            detail="virtual hardware is upgraded while the machine is off",
            hint=f"zcli-vsphere vm off {vm.name}  (or shutdown, with Tools)",
        )
    if version and not re.fullmatch(r"vmx-\d+", version):
        raise UsageError(f"not a hardware version: {version}",
                         hint="vmx-21, or omit it for the newest the host supports")
    if version and hardware_version(vm) >= int(version.rsplit("-", 1)[-1]):
        return f"already {was}"

    task(vm.UpgradeVM_Task(version=version) if version else vm.UpgradeVM_Task())
    now = getattr(vm.config, "version", "") or "unknown"
    return f"{was} → {now}"


def _free_ide_slot(vm):
    """An IDE controller with a slot free, and the unit number of that slot.

    IDE is what a CD drive hangs off on every VM this tool will meet, and each controller
    takes two devices. Returns `(None, None)` when both controllers are full, which is a
    real VM with two CD drives already and not a case worth inventing a SATA controller for.
    """
    controllers = devices(vm, vim.vm.device.VirtualIDEController)
    for controller in controllers:
        used = {getattr(device, "unitNumber", None)
                for device in vm.config.hardware.device
                if getattr(device, "controllerKey", None) == controller.key}
        for unit in (0, 1):
            if unit not in used:
                return controller, unit
    return None, None


def _add_cdrom(vm, path: str) -> str:
    """Give a VM a CD drive with the ISO already in it.

    The docstring of `mount_iso` promised this for a year and the code refused instead —
    *add one in the vSphere client first*, which is the sentence this tool exists to avoid
    printing. A VM created from a minimal spec has no CD drive, and so does every appliance
    somebody wants to hand a driver ISO to.
    """
    controller, unit = _free_ide_slot(vm)
    if controller is None:
        raise UsageError(f"{vm.name} has no free IDE slot for a CD drive",
                         detail="both IDE controllers are full")
    if vm.runtime.powerState == POWER_ON:
        # Adding an IDE device to a running VM is refused by the host rather than by us,
        # and the refusal names an error code. Say the actionable thing instead.
        raise UsageError(f"{vm.name} has no CD drive and is powered on",
                         detail="a CD drive can only be added while the VM is off",
                         hint=f"zcli-vsphere vm off {vm.name} -y")
    cdrom = vim.vm.device.VirtualCdrom(
        key=-1,
        controllerKey=controller.key,
        unitNumber=unit,
        backing=vim.vm.device.VirtualCdrom.IsoBackingInfo(fileName=path),
        connectable=vim.vm.device.VirtualDevice.ConnectInfo(
            connected=True, startConnected=True, allowGuestControl=True),
    )
    change = vim.vm.device.VirtualDeviceSpec(
        operation=vim.vm.device.VirtualDeviceSpec.Operation.add, device=cdrom)
    _reconfigure(vm, vim.vm.ConfigSpec(deviceChange=[change]))
    return f"added a CD drive and mounted {path}"


def _refuse_unreachable_iso(vm, path: str) -> None:
    """Check the host running this VM can see the ISO's datastore, and say so if not.

    vCenter's own answer is *Invalid configuration for device '0'. Provided backing file is
    not accessible from host* — which names neither the file, nor the datastore, nor the
    host, and reads like a corrupt ISO rather than a datastore that is mounted on two hosts
    out of three. This is the case an operator meets the first time they upload to a share
    the cluster is not fully mounted on, and the fix is one command away.
    """
    if not path.startswith("["):
        return
    store = path[1:].partition("]")[0].strip()
    host = getattr(getattr(vm, "runtime", None), "host", None)
    if host is None or not store:
        return
    try:
        mounted = {ds.name for ds in host.datastore or []}
    except Exception:  # noqa: BLE001 - a host that will not answer is not a refusal
        return
    if store in mounted:
        return
    raise UsageError(
        f"{store} is not mounted on {host.name}",
        detail=f"{vm.name} runs there, and a CD drive is backed by a file the *host* opens",
        hint=f"zcli-vsphere datastore mount {store} {host.name}",
    )


def mount_iso(vm, path: str) -> str:
    """Mount a datastore ISO on the first CD device, adding one if absent."""
    _refuse_unreachable_iso(vm, path)
    cdroms = devices(vm, vim.vm.device.VirtualCdrom)
    if not cdroms:
        return _add_cdrom(vm, path)
    cdrom = cdroms[0]
    cdrom.backing = vim.vm.device.VirtualCdrom.IsoBackingInfo(fileName=path)
    cdrom.connectable = vim.vm.device.VirtualDevice.ConnectInfo(
        connected=True, startConnected=True, allowGuestControl=True
    )
    change = vim.vm.device.VirtualDeviceSpec(
        operation=vim.vm.device.VirtualDeviceSpec.Operation.edit, device=cdrom
    )
    _reconfigure(vm, vim.vm.ConfigSpec(deviceChange=[change]))
    return f"mounted {path}"


def eject_iso(vm) -> str:
    cdroms = devices(vm, vim.vm.device.VirtualCdrom)
    if not cdroms:
        raise UsageError(f"{vm.name} has no CD/DVD device")
    cdrom = cdroms[0]
    cdrom.backing = vim.vm.device.VirtualCdrom.RemotePassthroughBackingInfo(
        deviceName="", exclusive=False
    )
    cdrom.connectable = vim.vm.device.VirtualDevice.ConnectInfo(
        connected=False, startConnected=False, allowGuestControl=True
    )
    change = vim.vm.device.VirtualDeviceSpec(
        operation=vim.vm.device.VirtualDeviceSpec.Operation.edit, device=cdrom
    )
    _reconfigure(vm, vim.vm.ConfigSpec(deviceChange=[change]))
    return "ejected"


# ── vApp / OVF properties on a live VM ───────────────────────────────────────


def vapp_properties(vm) -> list[tuple[str, str | None, str | None]]:
    """(key, value, label) for each vApp property on a VM."""
    config = vm.config.vAppConfig
    if config is None:
        return []
    return [(p.id, p.value, p.label) for p in (config.property or [])]


def vapp_property_types(vm) -> dict[str, str]:
    """id -> declared type.

    Worth having separately because vCenter may *promote* a type on import: a descriptor
    declaring ``type="string"`` for a key containing "password" comes back as
    ``type="password"``, and vSphere then withholds that value on every read.
    """
    config = vm.config.vAppConfig
    if config is None:
        return {}
    return {p.id: (p.type or "string") for p in (config.property or [])}


def set_vapp_properties(vm, values: dict[str, str]) -> list[str]:
    """Edit vApp property values in one reconfigure.

    Each property is addressed by its numeric ``key``, not its id — pyvmomi requires the
    key, and getting this wrong silently edits nothing.
    """
    config = vm.config.vAppConfig
    if config is None:
        raise UsageError(f"{vm.name} has no vApp configuration")

    by_id = {p.id: p for p in (config.property or [])}
    specs = []
    changed = []
    for key, value in values.items():
        prop = by_id.get(key)
        if prop is None:
            raise UsageError(
                f"{vm.name} has no vApp property {key}",
                detail="present: " + ", ".join(sorted(by_id)),
            )
        specs.append(
            vim.vApp.PropertySpec(
                operation=vim.option.ArrayUpdateSpec.Operation.edit,
                info=vim.vApp.PropertyInfo(key=prop.key, id=prop.id, value=value),
            )
        )
        changed.append(key)

    spec = vim.vm.ConfigSpec(vAppConfig=vim.vApp.VmConfigSpec(property=specs))
    _reconfigure(vm, spec)
    return changed


# ── placement and lifecycle ──────────────────────────────────────────────────


def relocate(vm, *, host=None, datastore=None, pool=None) -> str:
    spec = vim.vm.RelocateSpec()
    what = []
    if host is not None:
        spec.host = host
        what.append(f"host {host.name}")
    if datastore is not None:
        spec.datastore = datastore
        what.append(f"datastore {datastore.name}")
    if pool is not None:
        spec.pool = pool
        what.append("pool")
    if not what:
        raise UsageError("nothing to relocate", hint="give --host, --datastore or --pool")
    task(vm.RelocateVM_Task(spec))
    return "moved to " + " · ".join(what)


def move_to_folder(vm, folder) -> str:
    task(folder.MoveIntoFolder_Task([vm]))
    return f"moved to {folder.name}"


def clone(vm, name: str, folder, *, pool=None, datastore=None, host=None,
          power_on: bool = False, linked: bool = False) -> object:
    location = vim.vm.RelocateSpec()
    if pool is not None:
        location.pool = pool
    if datastore is not None:
        location.datastore = datastore
    if host is not None:
        location.host = host
    if linked:
        # A linked clone keeps its base disks in the source, which is why deleting the
        # source afterwards is refused elsewhere.
        location.diskMoveType = "createNewChildDiskBacking"

    spec = vim.vm.CloneSpec(location=location, powerOn=power_on, template=False)
    return task(vm.CloneVM_Task(folder=folder, name=name, spec=spec))


def destroy(vm) -> str:
    refuse_if_protected(vm, "destroy")
    if vm.runtime.powerState == POWER_ON:
        task(vm.PowerOffVM_Task())
    task(vm.Destroy_Task())
    return "destroyed"

# ── tasks and events ─────────────────────────────────────────────────────────

# vCenter's ceiling for one ReadNextEvents call. Asking for more is not clamped by the
# server — it is refused outright, with `InvalidArgument: maxCount`, which is how
# `events -n 4000` died. The collector keeps its position between reads, so more than a
# thousand is a paged read rather than an unsupported one.
EVENT_PAGE = 1000

# The same ceiling applies to `ReadPreviousTasks`.
TASK_PAGE = EVENT_PAGE


def _history(collector, read_previous, limit: int, page_size: int,
             what: str) -> tuple[list, bool]:
    """The newest `limit` items a history collector holds, newest first.

    Two sources, and using only the second is the bug this exists to prevent. A collector
    keeps its most recent items in `latestPage` — newest first, ten of them by default —
    and the scroll position `ResetCollector` sets is *below* that page, so
    `ReadPrevious…` returns what came before it and never the page itself.

    For events that gap is a few seconds and nobody noticed for months. For tasks it is
    however long ten tasks take, which on a vCenter that mostly runs its own scheduled
    jobs is the better part of a week: `tasks -n 8` answered with four days of nightly
    HCL validations and signature updates, and the power-ons somebody had just done were
    not in it. A per-object listing was worse — every task a VM had was inside the page
    that was being skipped, so `vm tasks <ref>` said "no recent tasks" about a VM that had
    been vMotioned the day before.

    Both reads are guarded, and not out of superstition. pyVmomi deserialises a page
    whole, and vCenter puts types in it that pyVmomi has no class for: a vMotion writes
    `HostVMotionManagerVMotionResult` into the task result, a Content Library sync writes
    a `ContentLibrary` reference, and either raises `KeyError` from inside the SOAP parser
    — on the newest pyVmomi there is, so this is not a version to upgrade past. One such
    item must cost the items around it, not the whole answer.
    """
    items: list = []
    seen: set = set()
    degraded = False

    def take(candidates) -> None:
        for item in candidates:
            if len(items) >= limit:
                return
            key = getattr(item, "key", None)
            if key is not None and key in seen:
                continue          # the boundary can shift between two calls
            if key is not None:
                seen.add(key)
            items.append(item)

    try:
        take(list(collector.latestPage or []))
    except Exception as exc:  # noqa: BLE001 - a page this cannot read must not cost the rest
        degraded = True
        log.warning(f"could not read the newest {what}: {exc!r}")

    if len(items) >= limit:
        return items, degraded

    try:
        collector.ResetCollector()
        while len(items) < limit:
            page = read_previous(min(page_size, limit - len(items))) or []
            if not page:
                # No more history. Asking again returns the same empty answer forever, so
                # this ends the loop rather than retrying it.
                break
            take(page)
    except Exception as exc:  # noqa: BLE001 - same reason, one page down
        degraded = True
        log.warning(f"stopped reading {what} after {len(items)}: {exc!r}")

    return items, degraded


def recent_tasks(session, entity=None, limit: int = 20) -> list[dict]:
    manager = session.content.taskManager
    spec = vim.TaskFilterSpec()
    if entity is not None:
        spec.entity = vim.TaskFilterSpec.ByEntity(
            # `self`, not `self_` — the same enum spelling that broke every per-object
            # event query broke every per-object task query beside it.
            entity=entity, recursion=vim.TaskFilterSpec.RecursionOption.self
        )
    collector = manager.CreateCollectorForTasks(spec)
    try:
        infos, degraded = _history(collector, collector.ReadPreviousTasks, limit,
                                   TASK_PAGE, "tasks")
        out = []
        for info in infos:
            out.append(
                {
                    "name": (info.descriptionId or "").split(".")[-1],
                    "target": (info.entityName or "").strip(),
                    "state": str(info.state),
                    "user": info.reason.userName
                    if isinstance(info.reason, vim.TaskReasonUser)
                    else "system",
                    "queued": info.queueTime,
                    "start": info.startTime,
                    "end": info.completeTime,
                    # Through `fault_text`, not `msg`: a failed mount's `msg` is "An
                    # error occurred during host configuration: ." with the reason in a
                    # field beside it, and a task listing that shows the template is a
                    # listing that says a task failed and not why.
                    "error": fault_text(info.error) if info.error else None,
                }
            )
        if degraded:
            # A page pyVmomi could not read cost whatever was in it, and on a per-object
            # listing that is often the whole answer: every task `xvtest-02` had sat in
            # the one page that carried its vMotion result. So the same question is asked
            # of `taskManager.recentTask` instead, through the property collector with the
            # fields a row needs named — which is how the TUI's pane has always read tasks
            # and why it never hit this. Older history stays lost; the warning above says
            # so, and what is recent comes back.
            out.extend(_recent_task_rows(session, entity, limit))
        seen: set = set()
        unique = []
        for item in out:
            key = (item["name"], item["target"], _task_when(item))
            if key in seen:
                continue
            seen.add(key)
            unique.append(item)
        # Newest first, sorted rather than assumed: the latest page and the pages behind
        # it each carry their own order, and a paged read of either is not promised to
        # arrive in one.
        unique.sort(key=lambda item: _task_when(item) or _EPOCH, reverse=True)
        return unique[:limit]
    finally:
        collector.DestroyCollector()


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _recent_task_rows(session, entity, limit: int) -> list[dict]:
    """`taskManager.recentTask`, as `recent_tasks` shapes its rows.

    The fallback for a history page that cannot be deserialised. Scoped to the object when
    one was named — by moref, and by name only for a task that could not report one, since
    two VMs in two folders are allowed to share a name and asking about one of them should
    not answer with both. `metrics.entity_refs` is what makes the moref available without
    putting `info.entity` back beside the fields a row renders.
    """
    from . import metrics

    try:
        rows = metrics.recent_tasks(session, limit=limit)
    except Exception as exc:  # noqa: BLE001 - the fallback must not raise either
        log.warning(f"could not read the recent tasks: {exc!r}")
        return []

    def shaped(row) -> dict:
        return {
            "name": row.name,
            "target": row.target,
            "state": row.state,
            "user": row.user,
            "queued": row.queued,
            "start": row.started,
            "end": row.completed,
            "error": row.error or None,
        }

    # No object named is the whole list, and it is worth its own line: folding it into the
    # match below meant an `entity` that reports no moref widened the filter to everything
    # rather than falling back to the name, which is the opposite of what the caller asked.
    if entity is None:
        return [shaped(row) for row in rows]

    wanted = getattr(entity, "_moId", "")
    named = getattr(entity, "name", None)
    return [shaped(row) for row in rows
            if (row.entity == wanted if row.entity and wanted else row.target == named)]


def _task_when(item: dict):
    """When a task happened: it started, or failing that it was queued.

    A task that never started still has a queue time, and dropping it to the bottom of the
    list would hide exactly the ones worth looking at.
    """
    when = item.get("start") or item.get("queued")
    if when is not None and when.tzinfo is None:
        return when.replace(tzinfo=UTC)
    return when


def recent_events(session, entity=None, limit: int = 20) -> list[dict]:
    manager = session.content.eventManager
    spec = vim.event.EventFilterSpec()
    if entity is not None:
        # `self`, not `self_`: pyVmomi keeps vSphere's own spelling for this enum even
        # though it shadows the keyword, and the trailing underscore raised an
        # AttributeError for every per-object query — which is every one the TUI makes.
        spec.entity = vim.event.EventFilterSpec.ByEntity(
            entity=entity, recursion=vim.event.EventFilterSpec.RecursionOption.self
        )
    collector = manager.CreateCollectorForEvents(spec)
    try:
        # The newest page first and then backwards — see `_history`. This used to be
        # `ResetCollector` + `ReadPreviousEvents` alone, which silently dropped the ten
        # most recent events of every answer; before that it was `RewindCollector` +
        # `ReadNextEvents`, which read from the oldest end and answered about last July.
        raw, _degraded = _history(collector, collector.ReadPreviousEvents, limit,
                                  EVENT_PAGE, "events")
        out = [
            {
                "type": type(event).__name__,
                "time": event.createdTime,
                "user": event.userName or "system",
                "message": (event.fullFormattedMessage or "").strip(),
            }
            for event in raw
        ]
        # Newest first, sorted rather than assumed. A page arrives in its own order and
        # the pages themselves walk backwards, so no single reverse orders the whole set.
        out.sort(key=lambda item: (item["time"] is not None, item["time"]), reverse=True)
        return out
    finally:
        collector.DestroyCollector()


# ── console ──────────────────────────────────────────────────────────────────


def console_url(session, vm) -> dict:
    """The console link, and the VM's own page in the vSphere Client.

    There used to be a third: `webconsole.html`, the HTML5 console. It never opened. The
    client answers *Input is required* to it — with every parameter present and the
    thumbprint right, and from a browser already holding a vSphere session — because that
    page expects state a link cannot carry. A link that does not work is worse than a
    missing one: it looks like the feature.

    What replaces it is the page you would have navigated to by hand: `/ui/app/vm;nav=h/…`
    with the VM's moref and the vCenter's instance UUID. It is a plain deep link, it works
    from any browser that can log in, and the console is one click away once you are there.
    """
    ticket = session.content.sessionManager.AcquireCloneTicket()
    # The ticket logs VMRC in by *cloning this session*, so it dies the moment this
    # session logs out — which the CLI does at process exit, and which turned every
    # printed vmrc link into a credentials prompt. Marked here, honoured in
    # `vsphere.close`: a session that issued a ticket is left for vCenter's idle timeout
    # to reap instead of being logged out, so the link works when it is pasted.
    session.holds_live_ticket = True
    host = session.env.host
    moref = vm._moId
    guid = session.content.about.instanceUuid
    return {
        "vmrc": f"vmrc://clone:{ticket}@{host}/?moid={moref}",
        "ui": (f"https://{host}/ui/app/vm;nav=h/"
               f"urn:vmomi:VirtualMachine:{moref}:{guid}/summary"),
    }


def screenshot(session, vm) -> tuple[str, bytes]:
    """Capture the console. Returns (datastore path, PNG bytes).

    The datastore copy is always removed, including when the download fails — a debug
    aid should not leave litter behind.
    """
    if vm.runtime.powerState != POWER_ON:
        raise UsageError(f"{vm.name} is powered off — there is nothing to capture")

    ds_path = task(vm.CreateScreenshot_Task())
    try:
        return ds_path, _download_datastore_file(session, vm, str(ds_path))
    finally:
        try:
            manager = session.content.fileManager
            datacenter = _datacenter_of(session, vm)
            task(manager.DeleteDatastoreFile_Task(str(ds_path), datacenter))
        except Exception as exc:  # noqa: BLE001 - cleanup must not mask the real result
            log.warning(f"could not remove {ds_path}: {exc}")


def _datacenter_of(session, entity):
    cursor = entity
    while cursor is not None and not isinstance(cursor, vim.Datacenter):
        # A VM inside a vApp has no parent, only parentVApp.
        cursor = getattr(cursor, "parent", None) or getattr(cursor, "parentVApp", None)
    if cursor is None:
        raise TaskFailed("could not find the datacenter for this object")
    return cursor


def _download_datastore_file(session, vm, ds_path: str) -> bytes:
    """Fetch a file over the datastore HTTP endpoint, authenticated by the session cookie."""
    import httpx

    # "[datastore] folder/file.png" -> ("datastore", "folder/file.png")
    if not ds_path.startswith("["):
        raise TaskFailed(f"unexpected datastore path: {ds_path}")
    store, _, relative = ds_path[1:].partition("] ")
    datacenter = _datacenter_of(session, vm)

    cookie = session.si._stub.cookie
    url = f"https://{session.env.host}/folder/{relative}"
    params = {"dcPath": datacenter.name, "dsName": store}
    headers = {"Cookie": cookie}

    with httpx.Client(verify=not session.env.insecure, timeout=60.0) as client:
        response = client.get(url, params=params, headers=headers)
        if response.status_code != 200:
            raise TaskFailed(
                f"could not download {ds_path}",
                detail=f"HTTP {response.status_code} from the datastore endpoint",
            )
        return response.content


# ── bulk helper ──────────────────────────────────────────────────────────────


def apply_to_many(rows: list[dict], action: Callable[[dict], str]) -> tuple[list, list]:
    """Run an action over several objects, never stopping at the first failure.

    Returns (successes, failures) so the caller can report a tally and choose exit 7 for
    a partial result — a script has to be able to tell all-good from some-failed.
    """
    good: list[tuple[dict, str]] = []
    bad: list[tuple[dict, Exception]] = []
    for row in rows:
        try:
            good.append((row, action(row)))
        except Aborted:
            raise
        except Exception as exc:  # noqa: BLE001 - collected and reported per item
            bad.append((row, exc))
    return good, bad


# ── host services ────────────────────────────────────────────────────────────
#
# ESXi service keys are not their labels: SSH is `TSM-SSH`, the shell is `TSM`. govc takes
# the key, so this does too, with `ssh` accepted as the obvious alias.

SSH_SERVICE = "TSM-SSH"

# Policy is what "enabled" actually means on a host: whether the service comes back after a
# reboot. Starting a service without setting it leaves SSH off again after maintenance.
POLICIES = {
    "on": "start and stop with host",
    "off": "start and stop manually",
    "automatic": "start and stop with port usage",
}

ALIASES = {"ssh": SSH_SERVICE, "shell": "TSM", "ntp": "ntpd", "sshd": SSH_SERVICE}


@dataclass
class Service:
    key: str
    label: str
    running: bool
    policy: str
    required: bool = False

    @property
    def enabled(self) -> bool:
        """Enabled means "comes back by itself", which is the policy, not the state."""
        return self.policy in ("on", "automatic")


def _service_system(host):
    system = getattr(host.configManager, "serviceSystem", None)
    if system is None:
        raise UsageError(f"{host.name} exposes no service manager")
    return system


def maintenance(host, enter: bool) -> str:
    """Put a host into maintenance mode, or take it out.

    ``timeout=0`` waits as long as it takes. Entering is not instant and not always
    possible: vCenter evacuates the running VMs first, which DRS does automatically on a
    cluster with it enabled and nobody does on one without — there the task simply waits
    until the host is empty. That is the server's decision to make, and reporting a timeout
    as a failure would be wrong.
    """
    if enter:
        task(host.EnterMaintenanceMode_Task(timeout=0))
        return "in maintenance mode"
    task(host.ExitMaintenanceMode_Task(timeout=0))
    return "left maintenance mode"


def services(host) -> list[Service]:
    """Every service the host knows about, running or not."""
    info = _service_system(host).serviceInfo
    return [
        Service(
            key=svc.key,
            label=(svc.label or svc.key).strip(),
            running=bool(svc.running),
            policy=str(svc.policy or "off"),
            required=bool(svc.required),
        )
        for svc in (info.service or [])
    ]


def service_key(name: str | None) -> str:
    """Accept a govc-style key or a friendly alias; default to SSH."""
    if not name:
        return SSH_SERVICE
    return ALIASES.get(name.lower(), name)


def find_service(host, name: str | None = None) -> Service:
    key = service_key(name)
    for svc in services(host):
        if svc.key == key:
            return svc
    raise UsageError(
        f"{host.name} has no service {key}",
        hint="zcli-vsphere host service list " + host.name,
    )


def service_start(host, name: str | None = None) -> str:
    svc = find_service(host, name)
    if svc.running:
        return f"{svc.key} is already running"
    _service_system(host).StartService(id=svc.key)
    return f"{svc.key} started"


def service_stop(host, name: str | None = None) -> str:
    svc = find_service(host, name)
    if not svc.running:
        return f"{svc.key} is already stopped"
    _service_system(host).StopService(id=svc.key)
    return f"{svc.key} stopped"


def service_restart(host, name: str | None = None) -> str:
    svc = find_service(host, name)
    # Restarting a stopped service is a start, and ESXi reports a confusing fault for it.
    if not svc.running:
        _service_system(host).StartService(id=svc.key)
        return f"{svc.key} was stopped — started it"
    _service_system(host).RestartService(id=svc.key)
    return f"{svc.key} restarted"


def service_set_policy(host, policy: str, name: str | None = None) -> str:
    if policy not in POLICIES:
        raise UsageError(
            f"unknown policy {policy}", hint="one of: " + ", ".join(POLICIES)
        )
    svc = find_service(host, name)
    _service_system(host).UpdateServicePolicy(id=svc.key, policy=policy)
    return f"{svc.key} policy is now {policy} ({POLICIES[policy]})"


# ── alarms ───────────────────────────────────────────────────────────────────


def acknowledge_alarm(session, alarm) -> str:
    """Stop an alarm nagging without pretending it is fixed.

    Acknowledging leaves the alarm red and records who accepted it, which is the honest
    thing to do while you work on the cause: the alarm pane dims it rather than hiding it.
    """
    if alarm.alarm_ref is None or alarm.entity_ref is None:
        raise UsageError("this alarm carries no reference to act on")
    session.si.content.alarmManager.AcknowledgeAlarm(alarm=alarm.alarm_ref, entity=alarm.entity_ref)
    return f"acknowledged {alarm.name} on {alarm.entity}"


def clear_filter(alarm) -> object:
    """The narrowest ``ClearTriggeredAlarms`` filter that would include this alarm.

    vSphere has no per-alarm reset. ``AlarmManager`` offers ``AcknowledgeAlarm``, which
    takes one alarm, and ``ClearTriggeredAlarms``, which takes a filter of status, entity
    type and trigger type and clears everything matching it across the whole vCenter.
    There is no entity field: "reset this one" is not a thing the API can be asked for.

    So the narrowest filter that still contains the selected alarm is what a caller gets,
    and it is the caller's job to say out loud how much it will clear.
    """
    status = {"critical": "red", "warning": "yellow"}.get(alarm.severity, "yellow")
    entity = {"HostSystem": "entityTypeHost",
              "VirtualMachine": "entityTypeVm"}.get(alarm.entity_type, "entityTypeAll")
    return vim.alarm.AlarmFilterSpec(
        status=[status],
        typeEntity=entity,
        # Only the event-triggered ones. A metric alarm is re-evaluated by vCenter within
        # seconds and comes straight back, so clearing it achieves nothing but a flicker —
        # and sweeping it up with the rest hides that the condition is still true.
        typeTrigger="triggerTypeEvent",
    )


def clears_with(alarm, alarms: list) -> list:
    """Every alarm the filter for this one would also clear.

    Shown before the operation runs, because the operation is not the one the button
    appears to offer: it clears by kind, not by row.
    """
    status = {"critical": "red", "warning": "yellow"}.get(alarm.severity, "yellow")
    entity_type = alarm.entity_type
    return [
        other for other in alarms
        if {"critical": "red", "warning": "yellow"}.get(other.severity, "yellow") == status
        and (entity_type not in ("HostSystem", "VirtualMachine")
             or other.entity_type == entity_type)
    ]


def clear_alarms(session, alarm) -> str:
    """Clear the event-triggered alarms of this alarm's kind.

    Not a reset of one alarm — vSphere cannot do that. See :func:`clear_filter`.
    """
    if alarm.alarm_ref is None or alarm.entity_ref is None:
        raise UsageError("this alarm carries no reference to act on")
    session.si.content.alarmManager.ClearTriggeredAlarms(clear_filter(alarm))
    return f"cleared event-triggered {alarm.severity} alarms of this kind"


# ── shell hand-off ───────────────────────────────────────────────────────────


def ssh_address(row: dict) -> tuple[str, str, str]:
    """``(address, default user, why not)`` for an SSH session to this object.

    The default user is a suggestion, not an assumption: root for a host, because ESXi has
    no other interactive account worth guessing at, and blank for a VM, because the guest
    is somebody else's machine and inventing a username there is how you get a failed
    login and a locked account. Either way, the caller is expected to let the operator see
    and confirm it rather than sending it straight to ssh.

    The address comes from the guest tools where they are running and from the object's
    name otherwise — a name that resolves is the common case, and one that does not is a
    DNS problem the operator would rather see than have papered over.
    """
    tag = row.get("tag")
    if tag == "h":
        name = row.get("name") or ""
        return name, "root", "" if name else "this host has no name"
    if tag in ("vm", "tpl"):
        if row.get("runtime.powerState") != "poweredOn":
            return "", "", "the VM is not running"
        target = row.get("guest.ipAddress") or row.get("guest.hostName") or ""
        if not target:
            return "", "", "no address — VMware Tools is not reporting one"
        return target, "", ""
    return "", "", "only hosts and VMs can be reached over ssh"


def ssh_argv(row: dict, user: str | None = None) -> tuple[list[str], str]:
    """``(argv, why not)`` for an SSH session to this object.

    A list of arguments rather than a command line, because both surfaces used to build a
    string and split it again — and `split()` is not the inverse of a shell. A username
    with a space in it became two arguments, which to ssh is a host followed by a *remote
    command*: a connection to a machine nobody named, running something nobody typed.

    ``user`` is the override — the CLI's ``--user``, the TUI's prompt. ``None`` means take
    the default from :func:`ssh_address`, which is the same value the TUI prefills its box
    with, so the flag and the box cannot drift apart: root for a host, and for a VM
    nothing, leaving ssh its own default rather than inventing an account in somebody
    else's guest.
    """
    address, default_user, why = ssh_address(row)
    if not address:
        return [], why
    who = default_user if user is None else user
    return ["ssh", f"{who}@{address}" if who else address], ""


def ssh_target(row: dict, user: str | None = None) -> tuple[str, str]:
    """``(command, why not)`` for an SSH session to this object, as a line to read.

    What ``--print`` prints and what ``--json`` carries. Quoted with :func:`shlex.join`
    off the same argv that is executed, so the line shown and the session opened cannot
    describe two different things.
    """
    argv, why = ssh_argv(row, user)
    return (shlex.join(argv) if argv else ""), why
