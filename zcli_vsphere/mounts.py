"""Mounting NFS datastores on hosts, and adding new ones.

The one storage operation an operator does by hand often enough to want it here: a share
exists, or is about to, and some of the hosts in a cluster can see it and some cannot. In
the vSphere client that is a wizard per host or a wizard with a host list; here it is a
list of the hosts that do *not* have it, and a mount runs against each one.

**Removing one is guarded rather than refused.** It used to be refused outright, and the
reasons were good ones: unmounting a datastore with a running VM on it is not recoverable
from this side of the API, the consequences land on machines nobody was looking at, and the
operation reads identically to the one that is safe right up until it is not. What changed
is that all three are answerable — so they are answered, in `removable`, before anything is
asked of a host:

* **NFS only.** A VMFS datastore is a LUN and removing it is a different operation with
  different consequences; refusing here is not a limitation, it is the tool declining to
  make two things look like one.
* **Nothing registered on it.** Not "nothing running" — *nothing registered*: a powered-off
  VM and a template are as unrecoverable as a running one, and the check names what it
  found rather than saying no.
* **Both surfaces confirm**, and the confirmation names the datastore and the hosts, since
  "are you sure" answers a question nobody asked.

What remains one-way is the operation itself, which is why the check runs against the
datastore rather than the host: a share that is mounted on four hosts and holds a VM is
unsafe to remove from *any* of them, including the three the VM is not registered on.

Two shapes of the same operation:

* **Mount an existing datastore elsewhere.** The NAS details are read off the datastore
  itself — server, path, protocol, access mode — so the mount on the second host is the
  same mount as the first by construction rather than by somebody retyping it.
* **Add a new one.** The details come from the operator, and the same code runs.

Each mount is a *synchronous* call rather than a task, which is why the progress in both
surfaces is per host rather than a percentage: `CreateNasDatastore` either returns a
datastore or raises, and it takes a few seconds to decide. They run in parallel because
four hosts mounting the same share have nothing to say to each other, and one host with a
firewall in the way should not hold up the other three for its full timeout.
"""

from __future__ import annotations

import concurrent.futures
from collections.abc import Callable
from dataclasses import dataclass, field

from pyVmomi import vim

from .errors import UsageError, fault_text
from .log import mod

log = mod("mounts")

# What removing a datastore from its hosts does, in the words both surfaces confirm with —
# see `ops.CONSEQUENCE` for why the sentence lives here and nowhere else.
REMOVE_CONSEQUENCE = "nothing is registered on it — mounting the share again is the only way back"

# What vSphere calls the two protocols on the wire. The client says "NFS 3" and "NFS 4.1".
NFS3 = "NFS"
NFS41 = "NFS41"

# Mounting four hosts at once is four independent conversations; the cap is here so an
# estate-wide mount does not open forty sockets at once.
LANES = 4


@dataclass(frozen=True)
class Share:
    """An NFS share, as much of it as vSphere needs to mount one.

    `name` is the datastore name — what the inventory calls it — and is deliberately
    separate from the path on the server, because the two are different decisions and
    conflating them is how a datastore ends up called `/FILER/STORAGE01/NFS-02`.
    """

    name: str
    server: str
    folder: str
    nfs41: bool = False
    read_only: bool = False
    # The VMkernel adapter to bind the mount to. Empty means "let ESXi route it", which is
    # what the client does when the box is unticked.
    vmknic: str = ""
    # nConnect: more than one TCP connection per share. Zero leaves it to ESXi.
    connections: int = 0

    @property
    def protocol(self) -> str:
        return NFS41 if self.nfs41 else NFS3

    def spec(self) -> vim.host.NasVolume.Specification:
        """The VMODL spec for one host's `CreateNasDatastore`."""
        spec = vim.host.NasVolume.Specification(
            remoteHost=self.server,
            remotePath=self.folder,
            localPath=self.name,
            accessMode=("readOnly" if self.read_only else "readWrite"),
            type=self.protocol,
        )
        if self.nfs41:
            # 4.1 carries its servers as a list — that is its multipathing — and the
            # single `remoteHost` is ignored for it.
            spec.remoteHostNames = [self.server]
            spec.securityType = vim.host.NasVolume.SecurityType.AUTH_SYS
        if self.vmknic:
            spec.vmknicToBind = self.vmknic
            spec.vmknicBound = True
        if self.connections:
            spec.connections = self.connections
        return spec

    def as_json(self) -> dict:
        return {"name": self.name, "server": self.server, "folder": self.folder,
                "protocol": self.protocol, "read_only": self.read_only,
                "vmknic": self.vmknic or None,
                "connections": self.connections or None}


@dataclass
class Mounted:
    """What happened on one host."""

    host: str
    ok: bool = False
    detail: str = ""
    moref: str = ""

    def as_json(self) -> dict:
        return {"host": self.host, "mounted": self.ok, "detail": self.detail or None,
                "moref": self.moref or None}


@dataclass
class Plan:
    """A share, and the hosts it is going onto — with a vmknic each where they differ."""

    share: Share
    hosts: list = field(default_factory=list)
    # host moref -> vmknic, for the "one adapter per host" case. Empty means the share's
    # own vmknic applies to all of them.
    per_host: dict = field(default_factory=dict)

    def share_for(self, row: dict) -> Share:
        chosen = self.per_host.get(row.get("moref", ""))
        if chosen is None or chosen == self.share.vmknic:
            return self.share
        from dataclasses import replace

        return replace(self.share, vmknic=chosen)


def share_of(datastore) -> Share:
    """Read an existing NFS datastore's own details, to mount it somewhere else.

    Read rather than retyped: the second host has to mount *the same share*, and a wizard
    that asks the operator to type the server again is a wizard that will one day be given
    a different one and produce two datastores with one name.
    """
    info = getattr(datastore, "info", None)
    nas = getattr(info, "nas", None)
    if nas is None:
        raise UsageError(f"{datastore.name} is not an NFS datastore",
                         detail="only NAS datastores can be mounted on another host from "
                                "here — VMFS is a LUN, and mounting it is a rescan",
                         hint="zcli-vsphere ds info <name> shows the type")
    return Share(
        name=datastore.name,
        server=(getattr(nas, "remoteHost", "") or ""),
        folder=(getattr(nas, "remotePath", "") or ""),
        nfs41=(getattr(nas, "type", NFS3) or NFS3).upper() == NFS41,
        # `accessMode` on the volume is what this host mounted it as; a second host
        # mounting the same share read-write when the first is read-only is a difference
        # nobody asked for.
        read_only=(getattr(nas, "accessMode", "readWrite") == "readOnly"),
    )


def vmknics(host) -> list[str]:
    """The VMkernel adapters on a host, in the order the host *names* them.

    Not the order ESXi returns them in, which put `vmk2` first on a lab host, and not the
    order an alphabet gives, which puts `vmk10` between `vmk1` and `vmk2`. The wizard's
    adapter step is a list to pick from and the host page is a list to read; both are the
    same eleven names and they should be in the same order in both.
    """
    from .hostinfo import device_order

    try:
        return sorted((nic.device for nic in host.config.network.vnic), key=device_order)
    except Exception as exc:  # noqa: BLE001 - a host that cannot say has none to offer
        log.debug(f"no vmknics from {getattr(host, 'name', '?')}: {exc}")
        return []


def mounted_on(datastore) -> set[str]:
    """The morefs of the hosts that already have it."""
    found = set()
    for mount in getattr(datastore, "host", None) or []:
        key = getattr(mount, "key", None)
        if key is not None:
            found.add(key._moId)
    return found


def hosts_without(session, datastore, rows: list[dict] | None = None) -> list[dict]:
    """Every host in this vCenter that does not have this datastore.

    The answer to the question the pane is opened to ask. A host that is disconnected or
    in maintenance is still listed — being in maintenance does not stop a mount, and a
    host that cannot answer is exactly the one somebody wants to see in the list rather
    than silently omitted.
    """
    from . import inventory

    if rows is None:
        rows = inventory.rows_for(session, "h")
    already = mounted_on(datastore)
    return [row for row in rows if row.get("moref") not in already]


@dataclass
class Registered:
    """What is on a datastore, and therefore why it cannot be removed."""

    vms: list[str] = field(default_factory=list)
    templates: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.vms or self.templates)

    def sentence(self) -> str:
        """What is in the way, named. A count is not enough to act on."""
        parts = []
        if self.vms:
            parts.append(f"{len(self.vms)} VM(s): {', '.join(sorted(self.vms)[:4])}"
                         + (" …" if len(self.vms) > 4 else ""))
        if self.templates:
            parts.append(f"{len(self.templates)} template(s): "
                         + ", ".join(sorted(self.templates)[:4])
                         + (" …" if len(self.templates) > 4 else ""))
        return " and ".join(parts)


def registered_on(datastore) -> Registered:
    """Every VM and template registered on this datastore, whatever their power state.

    Powered off is not safe. A registered VM keeps its files here, and a datastore removed
    from under it leaves an inventory entry pointing at nothing — recoverable only by
    remounting the share and only if somebody remembers what it was called.
    """
    found = Registered()
    for vm in getattr(datastore, "vm", None) or []:
        try:
            name = vm.name
            template = bool(vm.config.template)
        except Exception as exc:  # noqa: BLE001 - a VM that will not answer still counts
            log.debug(f"could not read a VM on {getattr(datastore, 'name', '?')}: {exc}")
            found.vms.append("(a VM that would not answer)")
            continue
        (found.templates if template else found.vms).append(name)
    return found


def removable(datastore) -> Registered:
    """Raise unless this datastore can be removed from a host. Returns what it found.

    Both surfaces call this before they offer the operation, and again before they run it:
    a pane that checked when it opened is a pane that checked before somebody went to
    lunch.
    """
    info = getattr(datastore, "info", None)
    if getattr(info, "nas", None) is None:
        raise UsageError(
            f"{datastore.name} is not an NFS datastore",
            detail="removing a VMFS datastore is a different operation on a LUN, with "
                   "different consequences, and this is not it",
            hint="zcli-vsphere datastore info <name> shows the type")

    found = registered_on(datastore)
    if found:
        raise UsageError(
            f"{datastore.name} still has {found.sentence()}",
            detail="a registered VM or template keeps its files on the datastore, and an "
                   "inventory entry pointing at a share that is gone is recoverable only "
                   "by remounting it under the same name",
            hint="move them off with `vm move --datastore <other>` first")
    return found


def _remove_one(row: dict, name: str) -> Mounted:
    host = row.get("obj")
    result = Mounted(host=row.get("name", "?"))
    if host is None:
        result.detail = "no host object"
        return result
    try:
        system = host.configManager.datastoreSystem
        target = next((d for d in system.datastore if d.name == name), None)
        if target is None:
            # The outcome asked for is the outcome that already holds, as with a mount
            # that finds the share already there.
            result.ok = True
            result.detail = "not mounted here"
            return result
        system.RemoveDatastore(datastore=target)
    except Exception as exc:  # noqa: BLE001 - every fault here belongs on the screen
        result.detail = fault_text(exc)
        log.warning(f"{result.host}: {name} was not removed: {result.detail}")
        return result
    result.ok = True
    log.info(f"{result.host}: removed {name}")
    return result


def remove(datastore, hosts: list[dict],
           report: Callable[[Mounted], None] | None = None) -> list[Mounted]:
    """Remove an NFS datastore from these hosts, having checked that it is safe to.

    The check is against the *datastore*, not the hosts named: a share holding a VM is
    unsafe to remove anywhere, including from the hosts the VM is not registered on, and a
    caller that has already checked still gets checked here. This is the last place before
    the API call, and it is the one that runs whichever surface asked.
    """
    if not hosts:
        raise UsageError("no hosts selected",
                         hint="name the hosts, or none for every host that has it")
    removable(datastore)

    name = datastore.name
    results: dict[str, Mounted] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=LANES) as pool:
        running = {pool.submit(_remove_one, row, name): row for row in hosts}
        for done in concurrent.futures.as_completed(running):
            row = running[done]
            try:
                outcome = done.result()
            except Exception as exc:  # noqa: BLE001 - a worker must not take the pane down
                outcome = Mounted(host=row.get("name", "?"), detail=fault_text(exc))
            results[row.get("moref", outcome.host)] = outcome
            if report is not None:
                report(outcome)

    return [results.get(row.get("moref", ""), Mounted(host=row.get("name", "?")))
            for row in hosts]


def hosts_with(session, datastore, rows: list[dict] | None = None) -> list[dict]:
    """Every host that has this datastore — the list a removal is chosen from."""
    from . import inventory

    if rows is None:
        rows = inventory.rows_for(session, "h")
    already = mounted_on(datastore)
    return [row for row in rows if row.get("moref") in already]


def _mount_one(row: dict, share: Share) -> Mounted:
    host = row.get("obj")
    name = row.get("name", "?")
    result = Mounted(host=name)
    if host is None:
        result.detail = "no host object"
        return result
    try:
        system = host.configManager.datastoreSystem
        datastore = system.CreateNasDatastore(spec=share.spec())
    except vim.fault.AlreadyExists:
        # Not a failure: the outcome asked for is the outcome that already holds. Said
        # plainly rather than reported as an error nobody needs to act on. This is the
        # fault for *this share, under another name* — the host already has the export.
        result.ok = True
        result.detail = "already mounted"
        return result
    except vim.fault.DuplicateName:
        # And this is the fault for *this name*, which is two different situations wearing
        # one word. Mounting `NFS-05` on a host that already has `NFS-05` from the same
        # server and path is the outcome asked for, and was reported as a failure — *The
        # name 'NFS-05' already exists* — because only the fault above was handled. A name
        # taken by a **different** share is a real conflict and stays one: silently
        # accepting it would tell an operator their share is mounted when another one is.
        existing = next((item for item in system.datastore if item.name == share.name), None)
        nas = getattr(getattr(existing, "info", None), "nas", None)
        if nas and nas.remoteHost == share.server and nas.remotePath == share.folder:
            result.ok = True
            result.detail = "already mounted"
        else:
            result.detail = (f"the name {share.name} is taken on this host by "
                             + (f"{nas.remoteHost}:{nas.remotePath}" if nas
                                else "another datastore"))
            log.warning(f"{name}: {result.detail}")
        return result
    except Exception as exc:  # noqa: BLE001 - every fault here belongs on the operator's screen
        result.detail = fault_text(exc)
        log.warning(f"{name}: {share.name} did not mount: {result.detail}")
        return result
    result.ok = True
    result.moref = getattr(datastore, "_moId", "")
    log.info(f"{name}: mounted {share.name} from {share.server}:{share.folder}")
    return result


def mount(plan: Plan, report: Callable[[Mounted], None] | None = None) -> list[Mounted]:
    """Mount the share on every host in the plan, in parallel, reporting as each lands.

    `report` is called from a worker thread as each host finishes — both surfaces draw a
    line per host and want it the moment it changes, not at the end. Order of the returned
    list follows the plan rather than the finishing order, because that is the order the
    operator chose the hosts in.
    """
    if not plan.hosts:
        raise UsageError("no hosts selected", hint="pick at least one host to mount on")

    results: dict[str, Mounted] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=LANES) as pool:
        running = {
            pool.submit(_mount_one, row, plan.share_for(row)): row
            for row in plan.hosts
        }
        for done in concurrent.futures.as_completed(running):
            row = running[done]
            try:
                outcome = done.result()
            except Exception as exc:  # noqa: BLE001 - a worker must not take the pane down
                outcome = Mounted(host=row.get("name", "?"), detail=fault_text(exc))
            results[row.get("moref", outcome.host)] = outcome
            if report is not None:
                report(outcome)

    return [results.get(row.get("moref", ""), Mounted(host=row.get("name", "?")))
            for row in plan.hosts]


__all__ = ["NFS3", "NFS41", "Mounted", "Plan", "Registered", "Share", "hosts_with",
           "hosts_without", "mount", "registered_on", "remove", "removable", "share_of",
           "vmknics"]
