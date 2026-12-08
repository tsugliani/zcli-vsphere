"""vApp (``vim.VirtualApp``) operations, and OVF export for VMs and vApps.

A vApp is a resource pool that knows its contents are a system: stop actions,
shared properties, one power switch. vCenter drives the sequencing, so these functions
report the order rather than reimplementing it.

Export is the mirror image of :mod:`zcli_vsphere.importer` — the same lease lifecycle, in
reverse — with one rule that must hold: **the power-state guard runs before the lease is
created**, so a refusal costs nothing instead of appearing 40 GB into a transfer.
"""

from __future__ import annotations

import contextlib
import tarfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import httpx
from pyVmomi import vim

from .errors import Aborted, TaskFailed, UsageError
from .importer import _Keepalive
from .log import mod
from .ops import POWER_OFF, POWER_ON, task

log = mod("vapp")

# What each power verb does to the members, in the words both surfaces confirm with — see
# `ops.CONSEQUENCE` for why the sentence lives here and nowhere else.
CONSEQUENCE: dict[str, str] = {
    "power on": "starts every member, in the vApp's own order",
    "shutdown": "shuts every member down, in the vApp order",
    "power off": "immediate — ignores stop order and stop actions",
    "suspend": "suspends every member — they stop serving",
    "restart": "restarts every member, in the vApp order",
}

CHUNK = 1024 * 1024
TIMEOUT = httpx.Timeout(30.0, read=300.0, write=300.0)

STOP_ACTIONS = ("powerOff", "guestShutdown", "suspend", "none")
START_ACTIONS = ("powerOn", "none")
# The words a person types, and the words vSphere takes. They are not the same words, and
# `vapp ip` sent the first set for as long as it existed: every invocation came back with
# *A specified parameter was not correct: ipAssignment.ipAllocationPolicy* and the command
# had never once worked. Nothing caught it because nothing ran it against a vCenter — the
# recorded estate accepts an enum it has no opinion about.
#
# The typed spelling stays the short one: `--policy fixed` reads better than
# `--policy fixedPolicy`, and vSphere's own suffix is noise on a command line. Both are
# accepted, because a value copied out of the API docs should not be a usage error.
IP_POLICIES = ("dhcp", "transient", "fixed", "fixedAllocated")
IP_POLICY_VALUES = {policy: f"{policy}Policy" for policy in IP_POLICIES}


@dataclass
class Entity:
    """One member of a vApp, with its place in the start order."""

    name: str
    moref: str
    order: int
    start_action: str
    start_delay: int
    wait_for_tools: bool
    stop_action: str
    stop_delay: int
    destroy_with_parent: bool
    power_state: str = ""


def members(session, vapp) -> list[Entity]:
    """The vApp's entity config, resolved to names and sorted by start group."""
    config = vapp.vAppConfig
    entries = list(config.entityConfig or []) if config else []

    # Name and power state for every member, in one call. Read off the entities instead —
    # `target.name`, then `target.runtime` — they cost a round trip each, so a vApp of ten
    # VMs made fifteen and took most of a second to draw a list it already had the
    # references for.
    facts: dict[str, dict] = {}
    targets = [entry.key for entry in entries if entry.key is not None]
    if targets:
        try:
            facts = session.collect_for(targets, ("name", "runtime.powerState"))
        except Exception:  # noqa: BLE001 - fall back to per-entity reads rather than nothing
            facts = {}

    out: list[Entity] = []
    for entry in entries:
        target = entry.key
        known = facts.get(getattr(target, "_moId", ""))
        if known:
            name = known.get("name", "?")
            state = known.get("runtime.powerState", "") or ""
        else:
            try:
                name = target.name
                state = (getattr(target.runtime, "powerState", "")
                         if hasattr(target, "runtime") else "")
            except Exception:  # noqa: BLE001 - a stale entity must not break the listing
                name, state = "?", ""
        out.append(
            Entity(
                name=name,
                moref=target._moId,
                order=entry.startOrder or 0,
                start_action=entry.startAction or "none",
                start_delay=entry.startDelay or 0,
                wait_for_tools=bool(entry.waitingForGuest),
                stop_action=entry.stopAction or "none",
                stop_delay=entry.stopDelay or 0,
                destroy_with_parent=bool(entry.destroyWithParent),
                power_state=state,
            )
        )
    out.sort(key=lambda e: (e.order, e.name.lower()))
    return out


# How long a vApp power call waits out the operation before it. Seen on vCenter 8.0.3:
# `PowerOnVApp_Task` reports success and the vApp still refuses the next power call with
# `VAppTaskInProgress` for about two seconds, so `vapp on && vapp suspend` failed where a
# person typing the two never would. Long enough for that tail; short enough that a vApp
# genuinely busy with somebody else's operation still says so.
SETTLE = 30.0


def _vapp_task(start) -> None:
    """Run one vApp power call, waiting out `VAppTaskInProgress` and nothing else.

    Every other fault — and this one, once `SETTLE` is spent — is raised as it was. The
    attempts that may be retried are quiet, so a call that succeeds on its second try does
    not leave an ERROR line behind it.
    """
    deadline = time.monotonic() + SETTLE
    while True:
        handle = None
        try:
            handle = start()
            task(handle, quiet=True)
            return
        except (TaskFailed, vim.fault.VAppTaskInProgress) as exc:
            fault = handle.info.error if handle is not None else exc
            if (isinstance(fault, vim.fault.VAppTaskInProgress)
                    and time.monotonic() < deadline):
                log.debug("vApp busy with its previous operation; trying again")
                time.sleep(1.0)
                continue
            log.error(f"vApp power call failed: {getattr(fault, 'msg', '') or exc}")
            raise


def power_on(vapp) -> str:
    """``PowerOnVApp_Task`` — vCenter honours the start order and delays."""
    _vapp_task(vapp.PowerOnVApp_Task)
    return "poweredOn"


def shutdown(vapp) -> str:
    """Graceful, ordered stop: reverse group order, honouring each member's stop action."""
    _vapp_task(lambda: vapp.PowerOffVApp_Task(force=False))
    return "poweredOff"


def power_off(vapp) -> str:
    """Immediate stop. Ignores stop order and stop actions — hence the confirmation."""
    _vapp_task(lambda: vapp.PowerOffVApp_Task(force=True))
    return "poweredOff"


def suspend(vapp) -> str:
    _vapp_task(vapp.SuspendVApp_Task)
    return "suspended"


def restart(vapp) -> str:
    shutdown(vapp)
    power_on(vapp)
    return "restarted"


def state_of(session, vapp) -> str:
    """A vApp has no single power state; derive one from its members.

    ``partial`` is a real and common condition, and hiding it behind "on" or "off" would
    misrepresent a lab that came up wrong.
    """
    states = [e.power_state for e in members(session, vapp) if e.power_state]
    if not states:
        return "empty"
    if all(s == POWER_ON for s in states):
        return POWER_ON
    if all(s == POWER_OFF for s in states):
        return POWER_OFF
    return "partial"


def set_ip_policy(vapp, policy: str, protocol: str = "IPv4") -> str:
    """Set the allocation policy, in the spelling vSphere actually takes.

    See `IP_POLICY_VALUES`: what a person types is `fixed`, what the API wants is
    `fixedPolicy`, and sending the first is a refusal rather than a no-op.
    """
    wanted = IP_POLICY_VALUES.get(policy, policy)
    if wanted not in IP_POLICY_VALUES.values():
        raise UsageError(f"unknown IP policy: {policy}", hint="one of: " + ", ".join(IP_POLICIES))
    spec = vim.vApp.VAppConfigSpec(
        ipAssignment=vim.vApp.IPAssignmentInfo(ipAllocationPolicy=wanted, ipProtocol=protocol)
    )
    vapp.UpdateVAppConfig(spec=spec)
    return f"{policy} · {protocol}"


def properties(vapp) -> list[tuple[str, str | None, str, str | None]]:
    """(key, value, type, label) for the vApp's own properties."""
    config = vapp.vAppConfig
    if config is None:
        return []
    return [(p.id, p.value, p.type or "string", p.label) for p in (config.property or [])]


def set_properties(vapp, values: dict[str, str]) -> list[str]:
    config = vapp.vAppConfig
    by_id = {p.id: p for p in (config.property or [])} if config else {}
    specs, changed = [], []
    for key, value in values.items():
        prop = by_id.get(key)
        if prop is None:
            raise UsageError(
                f"this vApp has no property {key}",
                detail="present: " + ", ".join(sorted(by_id)),
            )
        specs.append(
            vim.vApp.PropertySpec(
                operation=vim.option.ArrayUpdateSpec.Operation.edit,
                info=vim.vApp.PropertyInfo(key=prop.key, id=prop.id, value=value),
            )
        )
        changed.append(key)
    vapp.UpdateVAppConfig(spec=vim.vApp.VAppConfigSpec(property=specs))
    return changed


def create(name: str, pool, folder) -> object:
    """Create an empty vApp with unlimited, expandable allocation."""
    unlimited = vim.ResourceAllocationInfo(
        reservation=0, limit=-1, expandableReservation=True,
        shares=vim.SharesInfo(level=vim.SharesInfo.Level.normal),
    )
    spec = vim.ResourceConfigSpec(cpuAllocation=unlimited, memoryAllocation=unlimited)
    return pool.CreateVApp(name=name, resSpec=spec, configSpec=vim.vApp.VAppConfigSpec(),
                           vmFolder=folder)


def add_members(vapp, vms: list) -> str:
    """A vApp is a resource pool, so joining one is a pool move rather than a new API."""
    vapp.MoveIntoResourcePool(list(vms))
    return f"{len(vms)} moved in"


def remove_members(pool, vms: list) -> str:
    """Move VMs out to a plain resource pool. Never destroys anything."""
    pool.MoveIntoResourcePool(list(vms))
    return f"{len(vms)} moved out"


def clone(vapp, name: str, target_pool, folder, *, datastore=None, host=None) -> object:
    """Copy a vApp, its members and its own configuration.

    `CloneSpec` is not `VirtualMachineCloneSpec` and does not hold a `RelocateSpec`: its
    `location` **is** the datastore, and the host sits beside it. Built the other way, this
    raised `TypeError: For "location" expected type vim.Datastore, but got
    vim.vm.RelocateSpec` before a single call left the machine — so `vapp clone` had never
    worked, and nothing said so because nothing had run it against a vCenter.

    `provisioning` is a string (`thin`, `thick`, `sameAsSource`), not a list. Left unset,
    which means the same as the source.
    """
    if datastore is None:
        # vCenter requires somewhere to put it, and `location` is not optional. The
        # source's own datastore is the answer that needs no flag — but a vApp with no
        # members has none, and the fault for that is a `TypeError` about a required field,
        # which says nothing to the person who typed the command.
        datastore = next((store for store in (getattr(vapp, "datastore", None) or [])), None)
    if datastore is None:
        raise UsageError(
            f"{getattr(vapp, 'name', 'this vApp')} has no datastore of its own to copy to",
            detail="an empty vApp is a container: there is nothing on a datastore yet, so "
                   "vCenter cannot infer where the copy goes",
            hint="name one with --datastore")
    spec = vim.vApp.CloneSpec(location=datastore, host=host, vmFolder=folder)
    return task(vapp.CloneVApp_Task(name=name, target=target_pool, spec=spec))


def destroy(session, vapp, *, keep_vms: bool = False, relocate_pool=None) -> dict:
    """Destroy a vApp and the VMs in it, or only its container.

    ``Destroy_Task`` takes a member with it only where vCenter's own
    ``destroyWithParent`` flag says so — and that flag is **false** for a VM moved into a
    vApp after the fact, which is how every vApp this tool builds is built. So `vapp rm`
    used to relocate the members out and remove an empty container, while its confirmation
    said *this can destroy several running VMs*. The command and the outcome have to agree,
    and the one worth keeping is the one the operator asked for: `rm` removes the vApp and
    what is in it.

    The flag is set rather than the VMs destroyed one by one, so the destroy is still
    vCenter's single task over the whole container — and `--keep-vms` is the way to keep
    them, which is what it is for.
    """
    from pyVmomi import vim

    entities = members(session, vapp)
    kept: list[str] = []

    if keep_vms:
        if relocate_pool is None:
            raise UsageError("--keep-vms needs a destination", hint="--pool NAME")
        objects = list(vapp.vm)
        if objects:
            relocate_pool.MoveIntoResourcePool(objects)
        kept = [e.name for e in entities]
        task(vapp.Destroy_Task())
        return {"destroyed": [], "kept": kept, "container": True}

    surviving = [entity for entity in entities if not entity.destroy_with_parent]
    if surviving:
        # Say so to vCenter rather than working around it: the flag is what `Destroy_Task`
        # reads, and a VM destroyed by hand first would leave the vApp half empty if the
        # destroy then failed.
        wanted = {entity.moref for entity in surviving}
        spec = vim.vApp.VAppConfigSpec(entityConfig=[
            vim.vApp.EntityConfigInfo(key=vm, destroyWithParent=True)
            for vm in vapp.vm if vm._moId in wanted
        ])
        log.info(f"{vapp.name}: {len(spec.entityConfig)} member(s) marked to go with it")
        vapp.UpdateVAppConfig(spec=spec)

    doomed = [entity.name for entity in entities]
    task(vapp.Destroy_Task())
    return {"destroyed": doomed, "kept": kept, "container": True}


# ── OVF export ───────────────────────────────────────────────────────────────


@dataclass
class FileProgress:
    """One file's own transfer, for the child bar beside the global one.

    ``total`` is the file's size when the host declared it in a ``Content-Length`` — some
    hosts do for a disk export and some do not — and 0 when it did not. A finished file
    reads 100 whether or not its size was ever known; an unfinished one with no declared
    size has no meaningful percentage and its bar pulses rather than sitting at a false 0.
    """

    name: str
    total: int = 0
    sent: int = 0
    started: float = field(default_factory=time.monotonic)
    done: bool = False

    @property
    def percent(self) -> float:
        if self.done:
            return 100.0
        return min(100.0, self.sent / self.total * 100) if self.total else 0.0

    @property
    def known(self) -> bool:
        """Whether a real percentage exists — a declared size, or simply finished."""
        return self.done or self.total > 0

    @property
    def rate(self) -> float:
        elapsed = time.monotonic() - self.started
        return self.sent / elapsed if elapsed > 0.5 else 0.0


@dataclass
class ExportProgress:
    total: int = 0
    sent: int = 0
    item: str = ""
    # How many files the export will transfer, known from the lease before any starts —
    # the denominator for the global bar. Set by `export`.
    file_count: int = 0
    # The files in the lease's own order — disk-0, disk-1, …, nvram — so the child rows can
    # be drawn in that order rather than in the arbitrary order concurrent transfers start
    # and finish. Set by `export` before any transfer begins.
    planned: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)
    # One entry per file being transferred, keyed by its archive filename. Several are in
    # flight at once under `--max-concurrent`, so the aggregate below and these are both
    # written from worker threads — `advance` takes the lock, and the properties read a
    # single int each, which is atomic enough for a progress bar.
    files: dict[str, FileProgress] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    @property
    def percent(self) -> float:
        # Weighted by files, not bytes: a thin disk streamed with no Content-Length has no
        # byte denominator, so a byte-based bar sat at zero even as gigabytes moved and
        # disks finished. Each file contributes its own fraction — a full 1 once done — so
        # the global bar advances as disks complete and reaches 100 when the last does.
        count = self.file_count or len(self.files)
        if not count:
            return 0.0
        done = sum(fp.percent / 100 for fp in self.files.values())
        return min(100.0, done / count * 100)

    @property
    def rate(self) -> float:
        elapsed = time.monotonic() - self.started
        return self.sent / elapsed if elapsed > 0.5 else 0.0

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started

    def start_file(self, name: str, total: int) -> FileProgress:
        with self._lock:
            fp = FileProgress(name=name, total=total)
            self.files[name] = fp
            self.total += total
            self.item = name
            return fp

    def advance(self, fp: FileProgress, sent: int) -> None:
        with self._lock:
            fp.sent += sent
            self.sent += sent

    def finish_file(self, fp: FileProgress) -> None:
        with self._lock:
            fp.done = True


def export_guard(session, entity, *, is_vapp: bool) -> list[str]:
    """Check power state **before** any lease exists.

    vSphere rejects OVF export for a running VM, and for a vApp with any running member.
    Discovering that after a lease and a gigabyte is the failure this function prevents.
    Returns the names that are still on, so the caller can name them.
    """
    if is_vapp:
        return [e.name for e in members(session, entity) if e.power_state == POWER_ON]
    return [entity.name] if entity.runtime.powerState == POWER_ON else []


# Media sitting *in* a removable drive: the ISO in a CD-ROM, the image in a floppy. That
# is the entire scope of `--no-images` — something somebody mounted, which the machine does
# not need to boot and which an appliance OVA should not be shipping.
#
# Everything else the lease offers is part of the machine and always travels, whether or
# not this code recognises it. **`.nvram` above all**: on a UEFI machine that file *is* the
# firmware state — the boot entries, the boot order, the Secure Boot keys — and a VM that
# arrives without it does not boot. It is not media and there is no flag that drops it.
#
# The list is what may be *left out*, never what may be kept, so a file kind nobody here
# has seen ends up in the archive rather than missing from it.
DRIVE_MEDIA = (".iso", ".img")


def _is_drive_media(device) -> bool:
    """Something mounted in a drive, by the name the lease gives the file.

    A disk is never this — `device.disk` says so before the suffix is looked at — so the
    only files that can match are the ones a CD-ROM or a floppy is holding.
    """
    return (not device.disk
            and Path(urlparse(device.url).path).suffix.lower() in DRIVE_MEDIA)


# vCenter's export dialog offers three advanced checkboxes, all off by default, and these
# are their API names: what `CreateDescriptorParams.exportOption` accepts. Identity that
# normally stays behind ("Include BIOS UUID", "Include MAC addresses") and the raw
# `extraConfig` rows ("Include extra configuration") travel only when asked for — an OVA
# is a machine to be copied, and copies sharing a BIOS UUID or a MAC is the classic way
# two of them fight.
EXPORT_OPTIONS = {"uuid": "Include BIOS UUID", "mac": "Include MAC addresses",
                  "extraconfig": "Include extra configuration"}


def export(
    session,
    entity,
    destination: Path,
    *,
    is_vapp: bool = False,
    fmt: str | None = None,
    images: bool = True,
    include: tuple[str, ...] = (),
    max_concurrent: int = 4,
    on_progress: Callable[[ExportProgress], None] | None = None,
) -> dict:
    """Export to a single ``.ova`` or an OVF directory.

    The form is inferred from ``destination``: a path ending ``.ova`` produces one tar, a
    directory produces ``.ovf`` + disks + ``.mf``. A manifest with SHA-256 per file is
    always written so the artefact verifies on re-import.

    ``images=False`` leaves out **what is mounted in a removable drive, and nothing else**
    — the ISO in a CD-ROM, the image in a floppy — and empties the drive that held it.
    ovftool spells it ``--noImageFiles`` and govc spells it ``-i=false``, which is its
    default. Disks, NVRAM and every other file the lease offers travel either way.

    ``include`` names the advanced options from vCenter's own export dialog — see
    ``EXPORT_OPTIONS``. Nothing by default, which is also vCenter's default.

    ``max_concurrent`` is how many files transfer at once, the way the vSphere Client
    exports several disks in parallel. It is bounded by the number of files, so a
    single-disk VM transfers serially whatever this is; a multi-disk one overlaps its
    disks, which wins where a per-connection QoS cap makes one stream slower than several.

    **Disk space.** The OVA form transiently needs about the archive size *plus the disks
    in flight*: each disk is streamed to a temporary file beside the archive and then
    copied into the tar, because a tar member has to exist as a file before it can be
    added. Serially that is the largest single disk; with ``max_concurrent`` disks in
    flight it is up to that many at once. The OVF *directory* form (a directory
    destination, or ``fmt="ovf"``) writes each disk straight to its final file and needs
    no extra space — the form to reach for on a very large VM with a tight local disk.

    It is *not* simply skipping the download: a drive whose image is missing from the
    archive is what the descriptor calls `vmware.cdrom.iso` with nothing to point at, and
    vCenter resolves that on import to the source's own datastore path. So the drive comes
    back as a client device, which is what an appliance OVA ships with anyway.
    """
    import hashlib

    running = export_guard(session, entity, is_vapp=is_vapp)
    if running:
        raise UsageError(
            f"{'these members are' if len(running) > 1 else 'this is'} powered on: "
            + ", ".join(running),
            detail="OVF export requires everything to be powered off",
            hint="add --shutdown, or power it off first",
        )

    as_ova = (fmt or ("ova" if destination.suffix.lower() == ".ova" else "ovf")) == "ova"
    # Whether the archive was already there, so a failure removes what this run wrote and
    # nothing else. Read before the lease, because after it there is a file either way.
    existed = destination.exists()
    lease = entity.ExportVApp() if is_vapp else entity.ExportVm()
    _await_lease(lease)

    name = destination.stem if as_ova else destination.name
    progress = ExportProgress()
    written: list[tuple[str, int, str]] = []  # (filename, size, sha256)
    # Every file this run puts on disk, so an abort can remove exactly them — hoisted here
    # so it is in scope for the cleanup even if the interrupt lands before the plan is
    # built. For an OVA these are the per-disk temp files beside the archive; for an OVF
    # directory they are the final files in it.
    plan: list[tuple[object, str]] = []

    # The importer's keepalive, pointed the other way: a daemon thread ticks
    # `HttpNfcLeaseProgress` every 10 seconds whatever the transfer is doing. The
    # per-chunk tick it replaces went quiet exactly when the transfer did — a stalled
    # stream, or the minutes `tar.add` spends copying a large disk into the archive —
    # and vCenter drops an idle lease at 300 s, which on a very large VM is precisely
    # the export this exists for. It also stops the download loop paying one SOAP round
    # trip per megabyte, which is what the inline tick cost.
    keepalive = _Keepalive(lease, progress)
    keepalive.start()

    try:
        info = lease.info
        # No capacity-based seed: the global bar's denominator is the sum of the sizes each
        # file's own transfer declares, accumulated in `progress.start_file`. Seeding it
        # with `totalDiskCapacityInKB` — provisioned, not streamed — is what pinned the bar
        # at 2% on a thin disk for the whole export.

        if as_ova:
            destination.parent.mkdir(parents=True, exist_ok=True)
            tar = tarfile.open(destination, "w")  # noqa: SIM115 - closed in finally
            # The tar is a single append stream and not thread-safe: several disks download
            # at once, but each is added under this lock, one at a time. The add is local
            # and quick; the download is the part that overlaps.
            tar_lock: threading.Lock | None = threading.Lock()
        else:
            destination.mkdir(parents=True, exist_ok=True)
            tar = None
            tar_lock = None

        try:
            # Every device the lease offers, not only the disks. A CD-ROM with an ISO
            # attached is offered here too — `disk=False`, a `fileSize`, a URL ending
            # `.iso` — and skipping it does not leave the drive empty: `CreateDescriptor`
            # writes `<rasd:ResourceSubType>vmware.cdrom.iso</rasd:ResourceSubType>` with
            # no `HostResource` beside it, which on import resolves to the *source's*
            # backing path and fails with `File ds:///vmfs/volumes/…/_deviceImage-0.iso
            # was not found`. Fetched and declared, the same drive comes out as
            # `<rasd:HostResource>ovf:/file/file1</rasd:HostResource>` against a file
            # inside the archive, which is what makes the OVA self-contained.
            skipped_images = 0
            seen: set[str] = set()
            for index, device in enumerate(info.deviceUrl):
                if not images and _is_drive_media(device):
                    # Not fetched, not declared, and the drive is emptied below. Counted,
                    # because "918 MB smaller than you asked for" is a thing the result
                    # should be able to say.
                    skipped_images += 1
                    continue
                if device.disk:
                    filename = f"{name}-{Path(device.targetId or device.key).name}"
                    if not filename.endswith(".vmdk"):
                        filename += ".vmdk"
                else:
                    # Named for what it is and numbered by its place in the lease, because
                    # a device file has no `targetId` — vCenter calls this one `disk-1.iso`
                    # over the wire, which is a name no reader of the archive would guess.
                    suffix = Path(urlparse(device.url).path).suffix or ".iso"
                    filename = f"{name}-file{index}{suffix}"
                # Unique within the archive, by lease position when it is not already: a
                # vApp leases every member's disks at once and vCenter numbers them per VM,
                # so two members both offer `disk-0`. The same filename is the same temp
                # path, and one worker's cleanup deletes the disk another is still packing —
                # an OVA one member short, or a crash on the missing file.
                if filename in seen:
                    stem, dot, ext = filename.rpartition(".")
                    filename = f"{stem}-{index}.{ext}" if dot else f"{filename}-{index}"
                seen.add(filename)
                plan.append((device, filename))

            # The global bar's denominator, and the row order — both known before any
            # transfer starts, so the child bars draw disk-0, disk-1, … however the
            # concurrent transfers race.
            progress.file_count = len(plan)
            progress.planned = [filename for _device, filename in plan]

            # Set when the export is giving up — a Ctrl+C or a disk that failed — so a
            # worker between chunks stops rather than streaming a disk nobody will keep.
            cancel = threading.Event()

            def fetch_one(device, filename):
                size, digest = _fetch(session, device.url, filename, destination, tar,
                                      progress, on_progress, tar_lock=tar_lock, cancel=cancel)
                return device.key, filename, size, digest

            # Bounded by the file count: one disk is one stream however high this is.
            workers = max(1, min(max_concurrent, len(plan)))
            done: dict[str, tuple[str, int, str]] = {}
            if workers == 1:
                for device, filename in plan:
                    key, fn, size, digest = fetch_one(device, filename)
                    done[key] = (fn, size, digest)
            else:
                done = _parallel_fetch(plan, fetch_one, workers, cancel, lease)

            # Reassembled in the lease's own order, not the order they finished: the
            # descriptor and the manifest must read the same every run, whatever the
            # network did to the race.
            transferred = [(device, done[device.key][0], done[device.key][1])
                           for device, _f in plan]
            written = [(done[device.key][0], done[device.key][1], done[device.key][2])
                       for device, _f in plan]

            disks = [d for d, _f, _s in transferred if d.disk]
            capacities = dict(zip([d.key for d in disks], _disk_capacities(entity, disks),
                                  strict=False))
            ovf_files = [
                # A capacity belongs to a disk and to nothing else: an `OvfFile` for an ISO
                # carries its size and its device, and vCenter fills in the rest.
                vim.OvfManager.OvfFile(deviceId=device.key, path=filename, size=size,
                                       capacity=capacities[device.key], populatedSize=size)
                if device.disk else
                vim.OvfManager.OvfFile(deviceId=device.key, path=filename, size=size)
                for device, filename, size in transferred
            ]
            descriptor = session.content.ovfManager.CreateDescriptor(
                obj=entity,
                cdp=vim.OvfManager.CreateDescriptorParams(
                    ovfFiles=ovf_files, name=name,
                    # Only what was asked for; an empty list is vCenter's own default.
                    exportOption=list(include),
                ),
            )
            if descriptor.error:
                raise TaskFailed(
                    "CreateDescriptor failed",
                    detail="; ".join(getattr(e, "msg", str(e)) for e in descriptor.error),
                )
            ovf_bytes = _empty_drives(_network_names(descriptor.ovfDescriptor, entity),
                                      skipped_images).encode()
            digest = hashlib.sha256(ovf_bytes).hexdigest()
            _write(f"{name}.ovf", ovf_bytes, destination, tar)
            written.insert(0, (f"{name}.ovf", len(ovf_bytes), digest))

            manifest = "".join(f"SHA256({f})= {d}\n" for f, _s, d in written).encode()
            _write(f"{name}.mf", manifest, destination, tar)
            # Record it too: the archive was always correct, but the returned file list
            # omitted the manifest, so nothing downstream could confirm it existed.
            written.append((f"{name}.mf", len(manifest), hashlib.sha256(manifest).hexdigest()))

            # The bar's total was disk *capacity*, and a thin disk transfers far less —
            # which is why vCenter's own dialog also ends in single digits. Done is done:
            # the total becomes what actually moved, and the bar reads 100.
            progress.total = progress.sent
            progress.item = "done"
            if on_progress:
                on_progress(progress)

            keepalive.stop()
            lease.HttpNfcLeaseComplete()
        finally:
            if tar is not None:
                tar.close()
    except BaseException:
        keepalive.stop()
        _abort(lease)
        # Everything this run wrote, gone — a half-read export leaves nothing useless on
        # disk. For an OVA that is the archive itself (the right name and suffix over a
        # truncated tar is the trap this began as) *and* the per-disk temp files beside it,
        # which a Ctrl+C leaves behind when a worker is abandoned mid-copy. For an OVF
        # directory it is the descriptor, the manifest and every disk file in it, and the
        # directory too when this run is what created it — but never a directory or a file
        # that was there first.
        _remove_partial(destination, name, plan, as_ova=as_ova, existed=existed)
        raise

    return {
        "format": "ova" if as_ova else "ovf",
        "path": str(destination),
        "files": [{"name": f, "bytes": s} for f, s, _ in written],
        "bytes": sum(s for _f, s, _d in written),
        "images_left_out": skipped_images,
        "seconds": round(time.monotonic() - progress.started, 1),
    }


def _empty_drives(xml: str, skipped: int) -> str:
    """Say the drives are empty, for an export that left their images behind.

    Two words, and they are the whole difference between an OVA that imports and one that
    does not. `CreateDescriptor` describes the machine it was given, so a VM with an ISO
    mounted comes out as `vmware.cdrom.iso` whether or not the file is in the archive —
    and an image the archive does not carry is the fault this option exists beside.
    `remotepassthrough` is a client device: no file, nothing for an import to resolve, and
    what an appliance OVA ships with.
    """
    if not skipped:
        return xml
    return (xml.replace("vmware.cdrom.iso", "vmware.cdrom.remotepassthrough")
               .replace("vmware.floppy.image", "vmware.floppy.remotedevice"))


def _network_names(xml: str, entity) -> str:
    """Name the networks the way a person — and an import — would: by name, not moref.

    vCenter 8 writes a distributed portgroup into the descriptor by its managed-object id,
    so an export from it declared `dvportgroup-21`, a name no import can map without being
    told, and `template sync` stopped on "no network chosen for 'dvportgroup-21'". vCenter
    9.1 writes the portgroup's name; this makes 8 do the same.

    Only a moref whose name is unique among the entity's networks is replaced: two
    portgroups called `VM Network` on two switches would otherwise become one network
    declared twice, which is a broken descriptor rather than an unhelpful one.
    """
    import re
    from collections import Counter
    from xml.sax.saxutils import escape

    networks = [(getattr(n, "_moId", ""), getattr(n, "name", ""))
                for n in (getattr(entity, "network", None) or [])]
    taken = Counter(name for _moref, name in networks)
    for moref, name in networks:
        if not moref or not name or moref == name or taken[name] > 1:
            continue
        # Bounded on both sides, so `dvportgroup-2` does not rewrite `dvportgroup-21`.
        xml = re.sub(rf"(?<![\w-]){re.escape(moref)}(?![\w-])",
                     lambda _m, n=name: escape(n, {'"': "&quot;"}), xml)
    return xml


def _parallel_fetch(plan, fetch_one, workers, cancel, lease) -> dict:
    """Run ``fetch_one`` over ``plan`` on daemon threads, ``workers`` at a time.

    Daemon threads on purpose, not a ``ThreadPoolExecutor``: a worker on Ctrl+C is parked
    in a socket read that will not return, and the executor's threads are non-daemon, so
    the interpreter's own shutdown joined them and hung — a second Ctrl+C then escaped as a
    ``KeyboardInterrupt`` out of that join. Daemon threads are abandoned when the process
    exits, which is exactly right for an export nobody is keeping.

    The main thread waits on them with a short timed join rather than a plain one, because
    a plain join holds the ``KeyboardInterrupt`` until the thread returns — the interrupt
    has to reach *here* to abort the lease. On the way out, whatever the reason, the lease
    is aborted (which drops the connections and lets a stuck read fail) and ``cancel`` is
    set (which stops a worker that is between chunks); the first worker error is re-raised
    once the threads are done, in the lease's order the caller reassembles anyway.
    """
    from queue import Empty, Queue

    work: Queue = Queue()
    for item in plan:
        work.put(item)

    results: dict[str, tuple[str, int, str]] = {}
    first_error: list[BaseException] = []
    guard = threading.Lock()

    def worker() -> None:
        while not cancel.is_set():
            try:
                device, filename = work.get_nowait()
            except Empty:
                return
            try:
                key, fname, size, digest = fetch_one(device, filename)
            except BaseException as exc:  # noqa: BLE001 - recorded and re-raised in order
                with guard:
                    if not first_error:
                        first_error.append(exc)
                cancel.set()
                return
            with guard:
                results[key] = (fname, size, digest)

    threads = [threading.Thread(target=worker, name=f"export-{i}", daemon=True)
               for i in range(workers)]
    for thread in threads:
        thread.start()

    try:
        while any(thread.is_alive() for thread in threads):
            for thread in threads:
                thread.join(0.2)
    except BaseException:
        # Ctrl+C landed here, in the interruptible join. Stop the workers and drop the
        # lease so their reads fail; the threads are daemon, so a read that will not fail
        # cannot hold the process open past this.
        cancel.set()
        with contextlib.suppress(Exception):
            _abort(lease)
        raise

    if first_error:
        raise first_error[0]
    return results


def _fetch(session, url, filename, destination, tar, progress, on_progress, *,
           tar_lock=None, cancel=None):
    """Stream one disk out of the lease, hashing as it goes.

    No lease in sight, deliberately: the keepalive thread in `export` owns every tick,
    so this loop spends its time on bytes rather than on a SOAP round trip per chunk.

    Called from a worker thread under ``--max-concurrent``; ``progress`` is shared and
    thread-safe, and ``tar_lock`` serialises the one non-thread-safe step — appending to
    the single tar stream — while the downloads overlap. ``cancel`` is an event checked
    each chunk, so a worker gives up promptly when the export is abandoned.
    """
    import hashlib

    digest = hashlib.sha256()
    url = url.replace("*", session.env.host)
    headers = {"Cookie": session.si._stub.cookie}
    total = 0

    staging = destination if tar is None else Path(tar.name).parent
    staging.mkdir(parents=True, exist_ok=True)
    temporary = staging / filename

    try:
        # The host presents its own certificate for the NFC leg, as on import.
        with (
            httpx.Client(verify=False, timeout=TIMEOUT) as client,
            client.stream("GET", url, headers=headers) as response,
        ):
            if response.status_code != 200:
                raise TaskFailed(
                    f"export of {filename} was refused",
                    detail=f"HTTP {response.status_code} {response.text.strip()[:160]}",
                )
            # The host declares the disk's transfer size here, which is what gives the
            # child bar a denominator — the aggregate `totalDiskCapacityInKB` cannot, it
            # is the disks' *capacity*, not what a thin one actually streams.
            declared = int(response.headers.get("content-length") or 0)
            file_progress = progress.start_file(filename, declared)
            with temporary.open("wb") as handle:
                for chunk in response.iter_bytes(CHUNK):
                    if cancel is not None and cancel.is_set():
                        raise Aborted("export cancelled")
                    handle.write(chunk)
                    digest.update(chunk)
                    total += len(chunk)
                    progress.advance(file_progress, len(chunk))
                    if on_progress:
                        on_progress(progress)
            progress.finish_file(file_progress)

        if tar is not None:
            # For the OVA form the temp file exists only to be copied into the tar; a disk
            # that made it into the archive does not also need to sit beside it. Under the
            # lock, because a tar is one append stream and several of these run at once.
            with (tar_lock or contextlib.nullcontext()):
                tar.add(temporary, arcname=filename)
            temporary.unlink()
    except BaseException:
        # A stream that died mid-disk leaves a partial temp file beside the archive. The
        # OVA form's temp is this run's alone and always goes; the OVF form's temp *is* the
        # output file, and a truncated one under the final name is the trap the OVA path
        # already guards against, so it goes too.
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)
        raise
    return total, digest.hexdigest()


def _write(filename: str, payload: bytes, destination: Path, tar) -> None:
    if tar is None:
        (destination / filename).write_bytes(payload)
        return
    import io

    info = tarfile.TarInfo(filename)
    info.size = len(payload)
    tar.addfile(info, io.BytesIO(payload))


def _disk_capacities(entity, device_urls) -> list[int]:
    """The declared capacity of each disk the lease is about to export, in bytes.

    This is the whole of a bug worth writing down. `CreateDescriptor` takes the file list
    *from us* and writes what we hand it straight into the descriptor — so
    `OvfFile(capacity=0)`, which is what this passed, produced
    `<Disk ovf:capacity="0" …>`. vCenter then rejects its own output on the way back in:

        CreateImportSpec rejected this OVA
        Line 9: Invalid value '0' for attribute 'capacity' on element 'Disk'

    Every OVA this tool exported was unimportable, by anything, and nothing said so until
    somebody tried to sync one back. Exporting worked, the file was complete, the manifest
    checksummed — and the one number that makes it a *template* was zero.

    Matched by the moref in the lease's own key rather than by position across the whole
    list, because a vApp export leases the disks of several VMs at once and position alone
    would give one member's capacity to another's disk. Within one VM the order is the
    device order, which is the order the lease lists them in.

    The key is not the same shape for the two kinds of export, and reading it as though it
    were is how a vApp came out with a zero after the single-VM case was fixed::

        /vm-320/ParaVirtualSCSIController0:0                 a VM
        /resgroup-v368/vm-370/VirtualLsiLogicController0:0    a member of a vApp

    Taking the first segment gave `resgroup-v368` for every member, which matches nothing,
    so both disks fell back to the first member's — and the second one, which that member
    does not have, was `0`. So the moref is looked for **among the members we know**, last
    segment first, which is right for either shape and for a vApp inside a vApp.
    """
    from pyVmomi import vim as _vim

    members = list(getattr(entity, "vm", None) or [entity])
    by_moref: dict[str, list] = {}
    for member in members:
        hardware = getattr(getattr(member, "config", None), "hardware", None)
        by_moref[member._moId] = [
            device for device in (getattr(hardware, "device", None) or [])
            if isinstance(device, _vim.vm.device.VirtualDisk)
        ]

    # Every member's disks in member order, for the last resort below.
    flattened = [disk for disks in by_moref.values() for disk in disks]

    seen: dict[str, int] = {}
    out: list[int] = []
    for position, url in enumerate(device_urls):
        segments = [part for part in str(url.key).split("/") if part]
        moref = next((part for part in reversed(segments) if part in by_moref), "")
        index = seen.get(moref, 0)
        seen[moref] = index + 1
        if moref:
            disks = by_moref[moref]
        else:
            # A key shape nobody here has seen. Position across the whole list is what this
            # function exists to avoid, so it is the fallback rather than the rule, and it
            # says so — a wrong capacity is an OVA that imports and is wrong, which is
            # worse to find than one that does not import at all.
            log.warning(f"export: no member matches {url.key!r}; sizing that disk by "
                        "position, which is only right if the lease is in member order")
            disks, index = flattened, position
        disk = disks[index] if index < len(disks) else None
        # `capacityInBytes` is the modern field and `capacityInKB` the one every build has;
        # zero from both is what this function exists to stop shipping.
        capacity = (getattr(disk, "capacityInBytes", None)
                    or (getattr(disk, "capacityInKB", 0) or 0) * 1024)
        out.append(int(capacity))
    return out


def _await_lease(lease, *, timeout: int = 300) -> None:
    deadline = time.monotonic() + timeout
    while True:
        state = lease.state
        if state == vim.HttpNfcLease.State.ready:
            return
        if state == vim.HttpNfcLease.State.error:
            raise TaskFailed("the export lease failed",
                             detail=getattr(lease.error, "msg", str(lease.error)))
        if time.monotonic() > deadline:
            raise TaskFailed(f"the lease was not ready within {timeout}s")
        time.sleep(0.5)


def _remove_partial(destination: Path, name: str, plan, *, as_ova: bool,
                    existed: bool) -> None:
    """Delete what an aborted export left on disk, and only that.

    The per-disk files are named from ``plan`` rather than globbed, so nothing that merely
    shares a prefix is touched. Unlinking a file a daemon worker still holds open is fine
    on POSIX — the name goes now and the worker's writes fall into the void, which is what
    an abandoned transfer should do; a platform that refuses is caught and left alone.
    """
    if as_ova:
        staging = destination.parent
        victims = [staging / filename for _device, filename in plan]
        if not existed:
            victims.append(destination)
    else:
        victims = [destination / filename for _device, filename in plan]
        victims += [destination / f"{name}.ovf", destination / f"{name}.mf"]

    for path in victims:
        with contextlib.suppress(OSError):
            path.unlink(missing_ok=True)

    # The output directory too, but only if this run is what created it and it is now empty.
    if not as_ova and not existed:
        with contextlib.suppress(OSError):
            destination.rmdir()


def _abort(lease) -> None:
    try:
        if lease.state in (vim.HttpNfcLease.State.ready, vim.HttpNfcLease.State.initializing):
            lease.HttpNfcLeaseAbort()
    except Exception as exc:  # noqa: BLE001
        log.debug(f"export lease abort failed: {exc}")


def shutdown_for_export(session, entity, *, is_vapp: bool) -> list[str]:
    """Power off whatever is running, returning what was stopped so it can be restored."""
    from . import ops

    if is_vapp:
        stopped = [e.name for e in members(session, entity) if e.power_state == POWER_ON]
        if stopped:
            shutdown(entity)
        return stopped
    if entity.runtime.powerState == POWER_ON:
        try:
            ops.shutdown(entity)
        except UsageError:
            # No Tools: a hard power off is the only way to reach a consistent disk state,
            # and the caller explicitly asked for --shutdown.
            ops.power_off(entity)
        return [entity.name]
    return []


def restore_power(session, entity, stopped: list[str], *, is_vapp: bool) -> None:
    if not stopped:
        return
    if is_vapp:
        power_on(entity)
        return
    from . import ops

    ops.power_on(entity)


def confirm_by_name(expected: str, given: str | None) -> None:
    """Name-typing confirmation, for the one command that can destroy several running VMs."""
    if given != expected:
        raise Aborted(
            "the name did not match",
            detail=f"expected {expected!r}, got {given!r}",
        )
