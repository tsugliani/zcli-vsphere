"""Cross-vCenter vMotion: what the source VM is, where it is going, and whether it can.

One `RelocateVM_Task` does the work. Everything here is about the two hard parts around it:
describing the source VM completely enough that an operator can map it, and asking vCenter
whether the move is possible *before* anything is copied.

Three rules shaped this module.

**Every managed object in the spec belongs to the destination.** The folder, the pool, the
host, the datastores and the networks are all resolved in the destination session, never the
VM's own. `ops.relocate` resolves them locally, which is correct for a move inside one
vCenter and is exactly what cannot be reused here.

**A matching name is not a matching network.** Both sides of a lab pair routinely have a
`VM Network` on a `DSwitch`, with the same VLAN, backed by entirely different subnets — the
migration succeeds and the guest comes up with no path to anything. Names are offered as a
convenience and are never applied on the operator's behalf; `network_warnings` says what is
known about each pairing so the person choosing can see what they are choosing.

**Ask before moving.** `check` runs `CheckRelocate_Task`, which validates the whole spec
without copying a byte, and returns vCenter's own faults. It is not a nicety: on the first
VM tried at random it reported an inaccessible network and an unmet hardware requirement,
both of which would have failed the migration midway.
"""

from __future__ import annotations

import hashlib
import socket
import ssl
from dataclasses import dataclass, field

from pyVmomi import vim

from .errors import UsageError, fault_text
from .log import mod
from .ops import task

log = mod("xvmotion")


def consequence(source, env_name: str) -> str:
    """What a cross-vCenter migration does, in the words both surfaces confirm with — see
    `ops.CONSEQUENCE` for why the sentence lives here and nowhere else."""
    return f"moves {source.total_gb:.0f} GB and re-registers the VM on {env_name}"


# ── the destination ──────────────────────────────────────────────────────────


def thumbprint(host: str, port: int = 443) -> str:
    """The SHA-1 of the destination's certificate, as `ServiceLocator` wants it.

    Fetched from the socket rather than from the session, because it is needed before any
    decision to connect and because pyVmomi does not keep it. Verification is deliberately
    off for the fetch: this reads the certificate the destination is presenting in order to
    pin it, which is the one operation that cannot require it to already be trusted.
    """
    context = ssl._create_unverified_context()  # noqa: S323 - see the docstring
    with (socket.create_connection((host, port), timeout=10) as raw,
          context.wrap_socket(raw, server_hostname=host) as tls):
        der = tls.getpeercert(binary_form=True)
    return ":".join(f"{byte:02X}" for byte in hashlib.sha1(der).digest())  # noqa: S324


def service_locator(session, env) -> vim.ServiceLocator:
    """The destination vCenter, as the source vCenter needs to be told about it.

    The credential is the destination's username and password. That is not a shortcut —
    `ServiceLocator` accepts `NamePassword` or a SAML assertion and nothing else, and a
    clone ticket is neither: `AcquireCloneTicket` issues a ticket for cloning a session back
    to the vCenter that issued it, and offering one here is refused with *incorrect user
    name or password*. The SAML route wants a signed Hold-of-Key assertion from the
    destination's STS and applies to vCenters sharing one SSO domain, which detached estates
    do not.

    So the source vCenter is given the destination's password over TLS — the same thing the
    vSphere client does when it prompts for it in this flow. The wizard says so in the open
    rather than doing it quietly.
    """
    if not env.password:
        raise UsageError(
            f"{env.name} has no stored password",
            detail="the source vCenter must authenticate to the destination on your behalf",
            hint=f"zcli-vsphere env edit {env.name}",
        )
    return vim.ServiceLocator(
        instanceUuid=session.content.about.instanceUuid,
        url=f"https://{env.host}:{env.port}/sdk",
        sslThumbprint=thumbprint(env.host, env.port),
        credential=vim.ServiceLocator.NamePassword(
            username=env.user, password=env.password
        ),
    )


# ── what is being moved ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class Nic:
    """One NIC and the network it is on now."""

    label: str
    mac: str
    network: str
    kind: str  # dvpg | std | other
    connected: bool
    # What the guest currently answers on, when Tools is running. Not decoration: it is
    # the only evidence available about which subnet the workload actually lives in, and
    # comparing it to the destination's is what catches a same-named network that is not
    # the same network.
    address: str = ""


@dataclass(frozen=True)
class Disk:
    """One virtual disk and where it lives now."""

    key: int
    label: str
    gb: float
    datastore: str
    thin: bool
    filename: str


@dataclass
class Source:
    """Everything about the VM that the operator has to map or check.

    Collected in one place because the wizard's first phase is "here is what you are
    moving" — and because half of these are blockers rather than decorations. A physical
    RDM, a shared bus, a connected CD-ROM and a passthrough device each stop the migration
    for a different reason, and finding out which after the copy started is the outcome this
    exists to avoid.
    """

    name: str = ""
    moref: str = ""
    power_state: str = ""
    guest: str = ""
    hardware_version: str = ""
    cpus: int = 0
    memory_mb: int = 0
    cpu_model: str = ""
    host: str = ""
    # The folder it lives in now, so the recap can put it beside the one it is going to.
    folder: str = ""
    nics: list[Nic] = field(default_factory=list)
    disks: list[Disk] = field(default_factory=list)
    total_gb: float = 0.0
    snapshots: int = 0
    # Reasons this may not move at all, in the operator's words.
    blockers: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def describe(session, row: dict) -> Source:
    """Read the source VM completely, once."""
    from . import ops

    vm = row.get("obj")
    out = Source(
        name=row.get("name", "?"),
        moref=row.get("moref", ""),
        power_state=row.get("runtime.powerState", ""),
        guest=row.get("config.guestFullName", ""),
        hardware_version=row.get("config.version", ""),
        cpus=row.get("config.hardware.numCPU", 0) or 0,
        memory_mb=row.get("config.hardware.memoryMB", 0) or 0,
    )
    path = row.get("path", "")
    out.folder = path.rsplit("/", 1)[0] if "/" in path else ""
    host_ref = row.get("runtime.host")
    if host_ref is not None:
        out.host = session.path(getattr(host_ref, "_moId", "")).rsplit("/", 1)[-1]
    if vm is None:
        out.blockers.append("this row carries no managed object — reconnect and retry")
        return out

    # The guest's addresses, by MAC, so each NIC can be shown with the address it answers
    # on rather than with the VM's single primary address.
    by_mac: dict[str, str] = {}
    guest = getattr(vm, "guest", None)
    for entry in (getattr(guest, "net", None) or []):
        for address in (getattr(getattr(entry, "ipConfig", None), "ipAddress", None) or []):
            if entry.macAddress and ":" not in address.ipAddress:  # IPv4 only
                by_mac.setdefault(entry.macAddress, address.ipAddress)

    cards = ops.nics(vm)
    for device in cards:
        address = by_mac.get(device.macAddress or "", "")
        # `guest.net` is the per-NIC truth and it is not always there: a guest whose
        # networking has just broken — which is exactly the case this feature has to be
        # careful about — often still reports a primary address while reporting no
        # per-adapter detail at all. With one NIC there is no ambiguity to resolve.
        if not address and len(cards) == 1:
            address = row.get("guest.ipAddress") or ""
        out.nics.append(Nic(
            label=ops.nic_label(device),
            mac=device.macAddress or "—",
            network=ops.network_name(session, device),
            kind=ops.backing_kind(device),
            connected=bool(device.connectable and device.connectable.connected),
            address=address if ":" not in address else "",
        ))

    for device in ops.disks(vm):
        backing = device.backing
        filename = getattr(backing, "fileName", "") or ""
        store = filename.split("]")[0].lstrip("[") if "]" in filename else "?"
        gb = (device.capacityInKB or 0) * 1024 / 1024**3
        out.disks.append(Disk(
            key=device.key,
            label=ops.disk_label(device),
            gb=gb,
            datastore=store,
            thin=bool(getattr(backing, "thinProvisioned", False)),
            filename=filename,
        ))
        out.total_gb += gb
        # A physical-mode RDM cannot be relocated to another datastore; a virtual one can,
        # and becomes a normal disk. Worth different words.
        mode = getattr(backing, "compatibilityMode", None)
        if mode == "physicalMode":
            out.blockers.append(f"{ops.disk_label(device)} is a physical-mode RDM")
        elif mode == "virtualMode":
            out.notes.append(f"{ops.disk_label(device)} is a virtual-mode RDM and will "
                             "become a normal disk")
        if getattr(backing, "sharing", None) not in (None, "sharingNone"):
            out.blockers.append(f"{ops.disk_label(device)} is a multi-writer shared disk")

    for device in ops.cdroms(vm):
        what, connected = ops.cdrom_attachment(device)
        if connected and what:
            out.blockers.append(f"a CD-ROM is connected to {what.rsplit('/', 1)[-1]}")

    try:
        out.snapshots = len(ops.snapshot_tree(vm))
    except Exception:  # noqa: BLE001 - a snapshot read must not stop the description
        out.snapshots = 0
    if out.snapshots:
        out.notes.append(f"{out.snapshots} snapshot(s) travel with the VM")

    # Devices that pin a VM to its hardware. vCenter would refuse anyway; saying which
    # device beats reading `FeatureRequirementsNotMet`.
    for device in getattr(getattr(vm, "config", None), "hardware", None).device or []:
        kind = type(device).__name__
        if "PciPassthrough" in kind or "PrecisionClock" in kind or "Vmxnet3Vrdma" in kind:
            out.blockers.append(f"{kind} cannot cross a vCenter boundary")
    if getattr(getattr(vm, "config", None), "keyId", None) is not None:
        out.blockers.append("the VM is encrypted — the destination needs the same key provider")

    return out


# ── the plan ─────────────────────────────────────────────────────────────────


@dataclass
class Plan:
    """A described source, a chosen destination, and the mapping between them."""

    source: Source
    vm: object                      # the source managed object
    env_name: str = ""              # destination environment
    source_env: str = ""            # where it is now, for the recap's left-hand column
    session: object = None          # destination session
    env: object = None              # destination Environment
    folder: object = None
    pool: object = None
    host: object = None
    datastore: object = None
    # source network name -> destination portgroup row
    networks: dict[str, dict] = field(default_factory=dict)

    @property
    def ready(self) -> tuple[bool, list[str]]:
        """Whether the plan can be turned into a spec, and what is missing if not."""
        missing = []
        if self.session is None:
            missing.append("a destination environment")
        if self.pool is None:
            missing.append("a resource pool or cluster")
        if self.folder is None:
            missing.append("a folder")
        if self.datastore is None:
            missing.append("a datastore")
        for nic in self.source.nics:
            if nic.network not in self.networks:
                missing.append(f"a network for {nic.label} ({nic.network})")
        return (not missing, missing)


def occupants(session, network_row: dict, limit: int = 40) -> list[str]:
    """The IPv4 addresses of VMs already on a destination network.

    The only way to learn what subnet is actually behind a portgroup without leaving
    vSphere: ask what its current residents answer on. Approximate by nature — a network
    can carry more than one subnet, and a quiet one carries none — which is why it is
    reported as evidence rather than asserted as fact.

    Read from the *portgroup's* `vm` list rather than by scanning every VM for its
    networks: the VM collector does not fetch `network` at all, so the scan matched
    nothing and returned an empty list that looked like a quiet network.
    """
    from . import inventory

    members = {getattr(ref, "_moId", None) for ref in (network_row.get("vm") or [])}
    if not members:
        return []
    found: list[str] = []
    for row in inventory.rows_for(session, "vm"):
        if row.get("moref") not in members:
            continue
        address = row.get("guest.ipAddress") or ""
        if address and ":" not in address:
            found.append(address)
        if len(found) >= limit:
            break
    return found


def _prefix(address: str) -> str:
    """`10.60.208.50` -> `10.60.208.` — a /24-shaped guess, which is what this can honestly do."""
    parts = address.split(".")
    return ".".join(parts[:3]) + "." if len(parts) == 4 else ""


def network_warnings(plan: Plan) -> list[tuple[str, str]]:
    """What is worth knowing about each network pairing, as (nic, warning).

    The important one is the pairing that looks safest. Two estates commonly both have a
    `VM Network` on a `DSwitch` — the same name, often the same VLAN id — carrying entirely
    different subnets. The migration succeeds and the guest comes up unreachable, and
    nothing on either screen said anything was odd. A name match is a coincidence worth
    pointing at, not a reassurance.

    Proven on the first real migration this tool performed: `xvtest-01` moved from a
    `VM Network` carrying 10.60.208.0/26 to a `VM Network` carrying 10.60.60.0/26, both on
    a `DSwitch`, both VLAN 0. vCenter raised nothing, the migration succeeded, and the
    guest arrived still holding 10.60.208.50 — an address that means nothing on the network
    it had just been attached to.
    """
    out: list[tuple[str, str]] = []
    for nic in plan.source.nics:
        chosen = plan.networks.get(nic.network)
        if chosen is None:
            continue
        if chosen.get("name") == nic.network:
            out.append((nic.label,
                        "same name on both sides — that is a coincidence, not a route. "
                        "Check the subnet and gateway behind it."))

        # The evidence, where there is any: what the guest answers on now against what the
        # destination network's residents answer on.
        if plan.session is None:
            continue
        if not nic.address:
            # Silence would read as "checked and fine". It was not checked.
            out.append((nic.label,
                        "the guest is not reporting an address, so its subnet cannot be "
                        "compared with the destination's — check it yourself"))
            continue

        here = _prefix(nic.address)
        prefixes = [_prefix(a) for a in occupants(plan.session, chosen)]
        counts: dict[str, int] = {}
        for prefix in prefixes:
            if prefix:
                counts[prefix] = counts.get(prefix, 0) + 1
        if not counts:
            continue

        # The *prevailing* subnet, not merely whether the guest's appears at all. Membership
        # was the first test and it failed exactly when it mattered: migrating a second VM
        # an hour after the first, the first was already sitting on the destination network
        # still holding its old address, which put the wrong prefix into the evidence and
        # silenced the warning for the second.
        common, share = max(counts.items(), key=lambda pair: pair[1])
        if here != common:
            mine = counts.get(here, 0)
            out.append((nic.label,
                        f"the guest holds {nic.address}; {share} of "
                        f"{sum(counts.values())} VMs on {chosen.get('name')} are on "
                        f"{common}x"
                        + (f" and {mine} on {here}x" if mine else "")
                        + " — expect it to arrive with an address that does not belong "
                          "there until it renews"))
        vlan = str(chosen.get("_vlan", "") or "")
        if vlan and vlan not in ("0", "—"):
            out.append((nic.label, f"destination VLAN {vlan}"))
        if chosen.get("_uplink"):
            out.append((nic.label, "this is an uplink portgroup and cannot hold a VM"))
    return out


def build_spec(plan: Plan) -> vim.vm.RelocateSpec:
    """The `RelocateSpec` for this plan, with every reference in the destination."""
    ok, missing = plan.ready
    if not ok:
        raise UsageError("the migration is not fully mapped",
                         detail="still needed: " + ", ".join(missing))

    spec = vim.vm.RelocateSpec(
        service=service_locator(plan.session, plan.env),
        folder=plan.folder,
        pool=plan.pool,
        datastore=plan.datastore,
    )
    if plan.host is not None:
        spec.host = plan.host

    # Every disk to the chosen datastore. Named per disk rather than relying on the
    # spec-wide default, so a VM whose disks are spread over several datastores lands
    # somewhere predictable instead of somewhere inherited.
    spec.disk = [
        vim.vm.RelocateSpec.DiskLocator(diskId=disk.key, datastore=plan.datastore)
        for disk in plan.source.disks
    ]

    spec.deviceChange = [_nic_change(plan, nic) for nic in plan.source.nics]
    return spec


def _nic_change(plan: Plan, nic: Nic) -> vim.vm.device.VirtualDeviceSpec:
    """Re-back one NIC onto its destination network.

    The backing is chosen from the *target* portgroup's type, not the source NIC's — a DVPG
    needs the switch UUID and the portgroup key, a standard portgroup needs a device name,
    and building the wrong one is accepted by vCenter and then quietly does nothing. The
    same rule `ops.set_network` follows, for the same reason.
    """
    from . import ops

    device = ops.find_nic(plan.vm, nic.label)
    target = plan.networks[nic.network]["obj"]

    if isinstance(target, vim.dvs.DistributedVirtualPortgroup):
        device.backing = vim.vm.device.VirtualEthernetCard.DistributedVirtualPortBackingInfo(
            port=vim.dvs.PortConnection(
                switchUuid=target.config.distributedVirtualSwitch.uuid,
                portgroupKey=target.key,
            )
        )
    else:
        device.backing = vim.vm.device.VirtualEthernetCard.NetworkBackingInfo(
            deviceName=getattr(target, "name", ""), network=target
        )
    return vim.vm.device.VirtualDeviceSpec(
        operation=vim.vm.device.VirtualDeviceSpec.Operation.edit, device=device
    )


# ── asking first ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Finding:
    """One thing vCenter said about the proposed move.

    `message` is the fault's own summary and is usually generic — *the target host does
    not support the virtual machine's current hardware requirements* names nothing an
    operator can act on. The specific sentence is in `faultMessage`, and it is the whole
    reason to look: for that same fault it reads *the destination virtual switch version
    (VDS 9.1.0) is different than the minimum required (VDS 8.0.3)*, which is an answer.
    """

    severity: str   # error | warning
    kind: str       # the fault's class name, which is often the searchable part
    message: str
    # vCenter's specific sentences, and the feature requirements behind them.
    detail: tuple[str, ...] = ()
    # Which candidate hosts it applies to. The check answers per host, so a fault about
    # the VM arrives once per host and one about a particular host arrives once — the
    # difference is worth showing rather than deduplicating away.
    hosts: tuple[str, ...] = ()


def check(src_session, plan: Plan) -> list[Finding]:
    """Ask vCenter whether this move would work. Copies nothing.

    `CheckRelocate_Task` runs the whole compatibility path — networks, datastores, host
    capability, licensing — and answers with the faults it would have raised. This is the
    phase that turns "it failed after twenty minutes" into "it will not work, here is why".
    """
    spec = build_spec(plan)
    checker = src_session.content.vmProvisioningChecker
    result = task(checker.CheckRelocate_Task(vm=plan.vm, spec=spec))

    # Grouped rather than deduplicated. `CheckRelocate_Task` answers per candidate host,
    # so one fault about the VM arrives once per host; collapsing them to one line loses
    # which hosts it applies to, and keeping them all reads as ten problems.
    names = _host_names(plan.session)
    grouped: dict[tuple, list[str]] = {}
    for entry in (result or []):
        for severity in ("error", "warning"):
            for fault in (getattr(entry, severity, None) or []):
                inner = getattr(fault, "fault", None) or fault
                mark = (severity, _fault_kind(fault), fault_text(fault), _detail(inner))
                where = getattr(inner, "host", None)
                grouped.setdefault(mark, [])
                name = names.get(getattr(where, "_moId", ""), "") if where is not None else ""
                if name and name not in grouped[mark]:
                    grouped[mark].append(name)

    out = [Finding(severity, kind, message, detail, tuple(hosts))
           for (severity, kind, message, detail), hosts in grouped.items()]
    log.info(f"pre-flight for {plan.source.name} → {plan.env_name}: "
             f"{sum(1 for f in out if f.severity == 'error')} error(s), "
             f"{sum(1 for f in out if f.severity == 'warning')} warning(s)")
    return out


def _fault_kind(fault) -> str:
    inner = getattr(fault, "fault", None) or fault
    return type(inner).__name__.rsplit(".", 1)[-1]


def _detail(fault) -> tuple[str, ...]:
    """The sentences worth reading, out of a fault whose summary says nothing.

    `faultMessage` carries vCenter's localised, specific explanation — the one that names
    the two switch versions rather than saying a requirement was not met. `featureRequirement`
    names the capability itself, which is what a support ticket quotes.
    """
    lines: list[str] = []
    for message in (getattr(fault, "faultMessage", None) or []):
        text = (getattr(message, "message", "") or "").strip()
        if text and text not in lines:
            lines.append(text)
    for requirement in (getattr(fault, "featureRequirement", None) or []):
        name = getattr(requirement, "featureName", "") or getattr(requirement, "key", "")
        value = getattr(requirement, "value", "")
        entry = f"requires {name}" + (f" = {value}" if value else "")
        if entry not in lines:
            lines.append(entry)
    return tuple(lines)


def _host_names(session) -> dict[str, str]:
    """moref -> name for the destination's hosts, so a fault can say where it applies."""
    from . import inventory

    try:
        return {row["moref"]: row.get("name", "") for row in inventory.rows_for(session, "h")}
    except Exception:  # noqa: BLE001 - a finding without a host name is still a finding
        return {}


def migrate(plan: Plan, *, priority: str = "defaultPriority"):
    """Start the move. Returns the task handle so a caller can follow its progress."""
    spec = build_spec(plan)
    log.info(f"xvMotion {plan.source.name}: {plan.source.host} → {plan.env_name} "
             f"({len(plan.source.disks)} disk(s), {plan.source.total_gb:.0f} GB)")
    return plan.vm.RelocateVM_Task(spec=spec, priority=priority)
