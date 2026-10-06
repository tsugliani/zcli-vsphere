"""A fake session with the fixture inventory from docs/index.html.

Snapshot tests must not need a vCenter, and the TUI's styling must be checkable against
the documented mockups. Both wants are met by a session stand-in that serves the exact
rows the documentation shows.

It satisfies the small surface the read-only screens use: ``cached``, ``path``,
``children``, ``datacenter_name`` and ``env``.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import re
import shlex
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pyVmomi import vim

from .config import Environment
from .metrics import Alarm, RunningTask

DC = "mgmt-domain-dc01"
CLUSTER = "mgmt-domain-cl01"


class _Ref:
    """Stand-in for a managed object reference: only ``_moId`` is ever read."""

    def __init__(self, moid: str):
        self._moId = moid


class _ManagedVM:
    """Stand-in for ``vim.VirtualMachine``, carrying the properties a page reads off one.

    Ten sections of a VM's detail page are gated on ``row["obj"]`` — disks, NICs, the CD
    drive, OVF properties, data sets, flags — and every demo row carried ``None`` there, so
    the fixture drew a VM page with three sections on it and every guard over the other
    seven was a unit test nobody could see the result of. `DATA SETS` and `OVF PROPERTIES`
    shipped invisible to every screenshot the suite takes for exactly this reason.

    A managed object cannot be constructed the way a data object can — it belongs to a
    connection — but nothing here calls a method on it. The readers take attributes, and
    the `isinstance` checks that matter are against the *devices*, which the fixture has
    always built as real `vim` classes. So this is a duck with the right feathers, holding
    real hardware.
    """

    def __init__(self, moid: str, devices: list, *, properties=None, guest=None,
                 power: str = "poweredOn", memory_mb: int = 0,
                 committed: int = 0, uncommitted: int = 0,
                 cpu_mhz: int = 0, max_cpu_mhz: int = 0, active_mb: int = 0,
                 consumed_mb: int = 0, uptime_s: int = 0,
                 name: str = "", parent=None, pool=None, snapshot=None):
        self._moId = moid
        # Identity and placement, which the *acting* commands read off the object before
        # they decide anything: `vm export` names the file after `.name`, and `vm clone`
        # takes `.parent` and `.resourcePool` as the defaults for where the copy goes. A
        # fixture without them could draw every page and dry-run nothing.
        self.name = name
        self.parent = parent
        self.resourcePool = pool
        self.config = vim.vm.ConfigInfo(
            hardware=vim.vm.VirtualHardware(device=list(devices), memoryMB=memory_mb),
            memoryAllocation=vim.ResourceAllocationInfo(reservation=0),
            vAppConfig=(vim.vApp.VmConfigInfo(property=list(properties))
                        if properties else None),
        )
        # `storage.vm_storage` and `metrics.vm_metrics` read these off the object, not off
        # the row — so the guest's own mounted filesystems, the committed/uncommitted split
        # and the whole UTILISATION section were unreachable while `obj` was None. The
        # figures are the row's own, so the page and the list cannot disagree about a VM.
        self.summary = vim.vm.Summary(
            storage=vim.vm.Summary.StorageSummary(
                committed=committed, uncommitted=uncommitted),
            quickStats=vim.vm.Summary.QuickStats(
                overallCpuUsage=cpu_mhz, guestMemoryUsage=active_mb,
                hostMemoryUsage=consumed_mb, uptimeSeconds=uptime_s,
                balloonedMemory=0, swappedMemory=0),
            runtime=vim.vm.RuntimeInfo(powerState=power, maxCpuUsage=max_cpu_mhz),
            config=vim.vm.Summary.ConfigSummary(memorySizeMB=memory_mb),
        )
        self.runtime = vim.vm.RuntimeInfo(powerState=power)
        self.guest = guest
        # A snapshot tree only where a fixture VM is handed one — most carry none, and a
        # page that says "no snapshots" is telling the truth about those. `storage.py` reads
        # it here; `_snapshot_tree` builds the stand-in, its times frozen to `_NOW`.
        self.snapshot = snapshot


class _ManagedVApp:
    """Stand-in for ``vim.VirtualApp``, carrying the entity config a vApp is operated by.

    A vApp's members are not a list of VMs; they are ``vAppConfig.entityConfig`` entries
    with a start order, an action and a Tools wait on each. Everything that acts on a vApp
    reads them — ``vapp on`` prints what it would start before it starts anything — so a
    fixture whose vApps had no managed object could draw the list and dry-run none of the
    six commands that operate on one.
    """

    def __init__(self, moid: str, name: str, members: list, *, waits_for_tools: int = 1):
        self._moId = moid
        self.name = name
        # Ducks rather than `vim.vApp.EntityConfigInfo`: pyVmomi type-checks `key` against
        # `vim.ManagedEntity`, and a fixture cannot construct one of those — the same
        # reason `_ManagedVM` is a duck. The readers take attributes.
        self.vAppConfig = _Duck({
            "entityConfig": [
                _Duck({
                    "key": _Ref(moref), "tag": str(order),
                    "startOrder": order, "startAction": "powerOn",
                    "startDelay": 120 if order == 1 else 0,
                    # The first member is a database in every lab that has one: the rest
                    # wait on it, and this is the flag that says so.
                    "waitingForGuest": order <= waits_for_tools,
                    "stopAction": "guestShutdown", "stopDelay": 120,
                    "destroyWithParent": True,
                })
                for order, moref in enumerate(members, start=1)
            ],
            "product": [], "property": [], "ipAssignment": None, "annotation": "",
        })


class _RefusedRest:
    """Stands in for the REST client and refuses instantly, the way an older vCenter does.

    Deterministic on purpose: the callers all treat a refusal as "this vCenter has no data
    sets", log it once and draw the page without the section, which is exactly what the
    fixture should show — it has no data sets either.
    """

    def request(self, method: str, path: str, **_kw):
        raise RuntimeError("the demo fixture has no REST API")


class _Duck:
    """Whatever a recorded data object was, as something with the same attributes.

    Only for the ones pyVmomi will not rebuild — see `_vim_data`. The readers take
    attributes off these, so attributes are all one needs to be.
    """

    def __init__(self, fields: dict):
        for name, value in fields.items():
            setattr(self, name, value)


class _Mount:
    """Stand-in for ``vim.Datastore.HostMount``.

    A datastore's ``host`` property does not hold host references; it holds mount records,
    with the host on ``.key``. The fixture has to match, or a page that reads ``.key`` works
    against every real vCenter and crashes on the demo — which is exactly what happened.
    """

    def __init__(self, moid: str):
        self.key = _Ref(moid)


def _disk(store: str, vm_name: str, gb: float, unit: int) -> vim.VirtualDisk:
    """A real ``vim.VirtualDisk``, not a stand-in.

    The pages that read one select with ``isinstance(d, vim.VirtualDisk)``, so a duck-typed
    object is invisible to them. Constructing the real class costs nothing — it is a plain
    data object, with no server involved.
    """
    return vim.VirtualDisk(
        key=2000 + unit,
        unitNumber=unit,
        controllerKey=1000,
        capacityInKB=int(gb * 1024 * 1024),
        deviceInfo=vim.Description(label=f"Hard disk {unit + 1}", summary=f"{gb:,.0f} GB"),
        backing=vim.vm.device.VirtualDisk.FlatVer2BackingInfo(
            fileName=f"[{store}] {vm_name}/{vm_name}.vmdk", thinProvisioned=True),
    )


def _nic(index: int, network: str, mac: str = "") -> vim.vm.device.VirtualVmxnet3:
    """A NIC, carrying the address the recording says this guest answers on.

    `mac` is what the estate reported. Without one — an invented environment, or a guest
    whose adapters were not recorded — the address is derived from the index, in VMware's
    own OUI range so that a MAC search still has something to find. The last three bytes
    are mixed rather than sequential: a column of ``00:50:56:00:00:01``, ``:02``, ``:03``
    reads as a fixture, and vCenter assigns from a range that looks nothing like that.
    Deterministic either way, so a screenshot taken twice is the same screenshot.

    Recorded rather than always invented because a MAC is the one piece of hardware a
    *reader* searches for: the website shows the same VM found by address on both surfaces,
    and a synthesised address made those two pictures disagree about what to type.
    """
    seed = (index * 2654435761) & 0xFFFFFF
    mac = mac or f"00:50:56:{(seed >> 16) & 0xFF:02x}:{(seed >> 8) & 0xFF:02x}:{seed & 0xFF:02x}"
    return vim.vm.device.VirtualVmxnet3(
        key=4000 + index,
        macAddress=mac,
        addressType="assigned",
        deviceInfo=vim.Description(label="Network adapter 1", summary=network),
        connectable=vim.vm.device.VirtualDevice.ConnectInfo(connected=True, startConnected=True),
        backing=vim.vm.device.VirtualEthernetCard.NetworkBackingInfo(deviceName=network),
    )


def _vm(name, moref, path, state, cpu, mem_mb, ip, guest, tools="guestToolsRunning",
        host="host-19", domain="cloud.zpod.io"):
    return {
        "moref": moref,
        "name": name,
        "path": path,
        "tag": "vm",
        "runtime.powerState": state,
        "runtime.host": _Ref(host),
        "config.guestFullName": guest,
        "config.hardware.numCPU": cpu,
        "config.hardware.numCoresPerSocket": 1,
        "config.hardware.memoryMB": mem_mb,
        "config.template": False,
        "config.version": "vmx-19",
        "config.firmware": "bios",
        "guest.ipAddress": ip,
        # Names in this fixture are already fully qualified where it matters; appending a
        # domain to one produced "zcore.zcli-qa.zpod.io.zcli-qa.zpod.io".
        # The guest's own idea of its name, which is not always the VM's: workloads here
        # report a different domain, exactly as they do when the naming convention in
        # vCenter and the one in DNS were decided by different teams.
        "guest.hostName": (name if "." in name else f"{name}.{domain}") if ip else None,
        "guest.toolsRunningStatus": tools,
        "guest.toolsVersionStatus2": "guestToolsCurrent",
        "guest.toolsVersion": "12.4.5",
        # Load varies per VM, and deliberately: a fixture where every member of a vApp
        # reads 42% pictures a bar column that answers nothing, which is the whole reason
        # the column exists. Derived from the name so it is stable between runs.
        "summary.quickStats.overallCpuUsage":
            int(cpu * 2400 * _load(name, 3, 74) / 100) if state == "poweredOn" else 0,
        # vCPUs times the host clock — vCenter's own ceiling for a VM, and the
        # denominator the CPU bar divides by.
        "summary.runtime.maxCpuUsage": cpu * 2400,
        "summary.quickStats.guestMemoryUsage":
            int(mem_mb * _load(name, 11, 88) / 100) if state == "poweredOn" else 0,
        # Consumed is what the host handed over and only falls when it needs the memory
        # back, so it sits at or above active — often far above, which is the gap the two
        # bars exist to show.
        "summary.quickStats.hostMemoryUsage":
            int(mem_mb * min(99, _load(name, 11, 88) + 18) / 100) if state == "poweredOn" else 0,
        "summary.storage.committed": 33_400_000_000,
        "summary.storage.uncommitted": 6_600_000_000,
        "config.annotation": "",
    }


def _load(name: str, low: int, high: int) -> int:
    """A stable pseudo-load for a fixture VM, from its name.

    Not random: a fixture that changes between runs makes every snapshot a diff, and the
    numbers in the documentation would stop matching the prose beside them.
    """
    # Times a prime, or three hosts named esxi11/12/13 differ by one percent and the
    # column looks like a rendering artefact rather than three different machines.
    return low + (sum(ord(c) for c in name) * 37) % max(1, high - low)


def _host(name, moref, cpu_pct, mem_pct, vms, maint=False,
          version="8.0.3", build="24022515"):
    """One ESXi host.

    The build is a parameter because an estate where every host runs the same one cannot
    show the update check at all: the interesting states — behind, current, and on an
    older line entirely — only exist side by side.
    """
    cores, mhz = 40, 2500
    mem = 128 * 1024**3
    return {
        "moref": moref,
        "name": name,
        "path": f"/{DC}/host/{CLUSTER}/{name}",
        "tag": "h",
        "runtime.connectionState": "connected",
        "runtime.powerState": "poweredOn",
        "runtime.inMaintenanceMode": maint,
        "summary.hardware.vendor": "Dell Inc.",
        "summary.hardware.model": "PowerEdge R640",
        "summary.hardware.cpuModel": "Xeon Gold 6248",
        "summary.hardware.cpuMhz": mhz,
        "summary.hardware.numCpuCores": cores,
        "summary.hardware.numCpuPkgs": 2,
        "summary.hardware.memorySize": mem,
        "summary.quickStats.overallCpuUsage": int(cores * mhz * cpu_pct / 100),
        "summary.quickStats.overallMemoryUsage": int(mem / 1024**2 * mem_pct / 100),
        "config.product.version": version,
        "config.product.build": build,
        "vm": [None] * vms,
        "datastore": [None, None],
        "network": [None, None],
    }


def _ds(name, moref, kind, cap_gb, free_gb, vms, folder=""):
    return {
        "moref": moref,
        "name": name,
        "path": f"/{DC}/datastore/{folder + '/' if folder else ''}{name}",
        "tag": "ds",
        "summary.type": kind,
        "summary.capacity": int(cap_gb * 1024**3),
        "summary.freeSpace": int(free_gb * 1024**3),
        "summary.uncommitted": 0,
        "summary.accessible": True,
        # False for a local disk, which is what tells a datastore that is meant to be on
        # one host apart from a shared one that is missing from a host.
        "summary.multipleHostAccess": not name.startswith("storageLocal-"),
        "vm": [None] * vms,
        "host": [None, None, None],
    }


def _pg(name, moref, kind, vlan, switch, ports, vms, folder="", switch_ref="",
        uplink=False, hosts=3):
    return {
        "moref": moref,
        "name": name,
        "path": f"/{DC}/network/{folder + '/' if folder else ''}{name}",
        # What puts a portgroup inside its switch rather than beside it in the folder.
        "_switch_ref": switch_ref,
        "tag": "pg",
        "_kind": kind,
        "_vlan": vlan,
        "_switch": switch,
        # config.numPorts, which is a single number. This fixture used to carry "24/128",
        # a shape no vCenter returns — port *usage* needs a FetchDVPorts call per
        # portgroup, so the list cannot show it and the fixture must not pretend it can.
        "_ports": ports,
        "_uplink": uplink,
        "summary.accessible": True,
        "vm": [None] * vms,
        "host": [None] * hosts,
    }


def _folder(name, moref, path):
    return {"moref": moref, "name": name, "path": path, "tag": "f", "childEntity": []}


def _pod(name, moref, path, children, cap_gb, free_gb):
    return {
        "moref": moref, "name": name, "path": path, "tag": "pod",
        "summary.capacity": cap_gb * 1024**3, "summary.freeSpace": free_gb * 1024**3,
        "childEntity": [_Ref(c) for c in children],
        "podStorageDrsEntry.storageDrsConfig.podConfig": None,
    }


def _dvs(name, moref, path):
    return {"moref": moref, "name": name, "path": path, "tag": "vds",
            "summary.numPorts": 128, "config.maxMtu": 9000,
            # The name the collector uses. A switch has no `host` property; its members are
            # on the summary, and the HOSTS column reads them from there.
            "summary.hostMember": [None] * 4}


def _vapp(name, moref, members, state="poweredOn"):
    return {
        "moref": moref, "name": name, "tag": "va",
        "path": f"/{DC}/host/{CLUSTER}/Resources/{name}",
        "_state": state, "vm": [_Ref(m) for m in members],
        "vAppConfig.property": [], "resourcePool": [],
    }


# ── the fixture inventory ────────────────────────────────────────────────────
#
# Shaped after a real service-provider vCenter rather than a two-host lab: nested folders,
# a datastore cluster, distributed switches with their own folders, and vApps that hold
# their VMs. Every screenshot in the docs comes from here, so a feature the fixture cannot
# express is a feature nobody can see.

# ── the estate ───────────────────────────────────────────────────────────────
#
# Recorded from a live vCenter by `tools/record_estate.py` and read back here, rather than
# written out as a literal and kept in step with the lab by hand. The hand-kept version
# drifted the way a second copy always does: it called its estate `cloud` while pointing at
# `vcsa.zcli-qa.zpod.io`, so every picture on the website named one vCenter and showed
# another, and nothing in the suite could tell.
#
# `zcli-qa` is the estate every single-environment picture is taken of. `cloud` is the
# second one, loaded only by the scenarios that are *about* having two — `--all-envs`,
# `-e cloud`, a second root in the tree. `tests/test_estates.py` fails if anything else
# reaches for it.

PRIMARY = "zcli-qa"
SECOND = "cloud"

# Each estate wired once, by name. Filled by `estate_rows` and, for the primary, by the
# module itself below.
_LOADED: dict[str, dict] = {}

# The address each guest answers on, by moref, as the estate reported it. Keyed by moref
# like `DEVICES`, and safe as one table for the same reason: the two estates share host
# morefs and no VM moref, which `tests/test_estates.py` asserts rather than assumes.
MACS: dict[str, str] = {}

# Each VM's `config.files.vmPathName`, as recorded: where its files actually are, which is
# what `datastore files rm` refuses to delete. Filled by `load_estate`.
HOMES: dict[str, str] = {}

# Each host's network config, as recorded: the only place a standard vSwitch is described,
# since vCenter has no managed object for one. Filled by `load_estate`.
#
# Keyed by `(estate, moref)` and not by moref alone, unlike `MACS` and `HOMES`. Those are
# keyed by a *VM* moref and the two recordings share none; the recordings do share host
# morefs — `host-12` is a host in both — so one table keyed by moref gave whichever estate
# loaded last the last word on a host in the other, and the switch pages then differed by
# test order. Under `-n 4` that is four different answers.
HOST_NETWORKS: dict[tuple[str, str], object] = {}
ESTATES = Path(__file__).resolve().parent / "estates"


def estate_file(name: str) -> Path:
    return ESTATES / f"{name}.json"


def _decode(value):
    """One recorded property, back as the object a page reads.

    The four shapes `tools/record_estate.py` writes, in the order it documents them: a
    managed object reference, a member count, a time, and a data object with its type.
    """
    if isinstance(value, list):
        return [_decode(item) for item in value]
    if not isinstance(value, dict):
        return value
    if "$ref" in value:
        return _Ref(value["$ref"])
    if "$count" in value:
        # A count is all the recording carries, because `_wire` derives every real edge
        # from inventory paths — the same reason the fixture never stated them twice.
        return [None] * value["$count"]
    if "$date" in value:
        return datetime.fromisoformat(value["$date"])
    if "$type" in value:
        return _vim_data(value)
    return value


def _vim_data(spec: dict):
    """A recorded pyVmomi data object, rebuilt as its own class.

    Rebuilt rather than handed back as a dict because the pages read these as objects — a
    resource pool's usage is `.overallUsage`, not `["overallUsage"]`. The first recording
    flattened them to their repr and drew an empty resource-pool pane, which is how this
    came to have a test.
    """
    cls = vim
    for part in spec["$type"].removeprefix("vim.").split("."):
        cls = getattr(cls, part)
    fields = {name: _decode(value) for name, value in spec["fields"].items()}
    try:
        return cls(**fields)
    except TypeError:
        # A data object holding a *managed* object cannot be rebuilt strictly: pyVmomi
        # type-checks the field, and a recording has a moref where a live one has a
        # connection. A datastore's mounts are the case that reaches here, and the fixture
        # has always answered it with a duck — `_Mount` is one, written the day a page
        # that reads `.key` crashed against the demo and worked everywhere else.
        return _Duck(fields)


def load_estate(name: str) -> tuple[dict, dict]:
    """One recorded vCenter: its rows, unwired, and the meta block saying what it is.

    The meta block is what the session's environment is built from, so the header names
    the vCenter the pictures actually came from rather than a name typed beside it.
    """
    recorded = json.loads(estate_file(name).read_text())
    rows = {tag: [_managed({key: _decode(value) for key, value in row.items()}, tag)
                  for row in group]
            for tag, group in recorded["rows"].items()}
    MACS.update(recorded.get("macs") or {})
    HOMES.update(recorded.get("homes") or {})
    HOST_NETWORKS.update({(name, moref): _decode(config)
                          for moref, config in (recorded.get("networks") or {}).items()})
    for row in rows.get("ds", []):
        detail = (recorded.get("datastores") or {}).get(row["moref"])
        if detail is not None:
            row["obj"] = _datastore_object(row["moref"], row.get("name", ""), detail,
                                           (recorded.get("files") or {}).get(row["moref"], []))
    adapters = recorded.get("vmknics") or {}
    tunables = recorded.get("settings") or {}
    for row in rows.get("h", []):
        if row["moref"] in adapters or row["moref"] in tunables:
            row["obj"] = _HostSystem(
                row["moref"], row.get("name", ""), adapters.get(row["moref"], []),
                {key: _decode(value)
                 for key, value in (tunables.get(row["moref"]) or {}).items()})
    configured = recorded.get("clusters") or {}
    for row in rows.get("cl", []):
        detail = configured.get(row["moref"])
        if detail is not None:
            row["obj"] = _Cluster(row["moref"], row.get("name", ""),
                                  _decode(detail.get("configurationEx")))
    return _overlay(rows), recorded["meta"]


class _Datastore(vim.Datastore):
    """A datastore reference that also carries what the recording read off the object.

    `mounts` asks the *object* three questions the property collector never answers into a
    row: what the NAS share is, which hosts have it mounted, and what is registered on it.
    A fixture holding only a moref cannot answer any of them, so both storage panes were
    only testable against a hand-built stand-in — which is a stand-in for the one part of
    the estate they are entirely about.

    A subclass rather than a duck, because `ops.recent_events` builds a
    `vim.event.EventFilterSpec.ByEntity` around whatever is on the row and pyVmomi
    type-checks it. This is a real `vim.Datastore` with the three properties shadowed, so
    it satisfies the type check and answers the questions.
    """

    def __init__(self, moid: str, name: str = "", info=None, hosts=(), guests=(),
                 entries=()):
        super().__init__(moid)
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_info", info)
        object.__setattr__(self, "_hosts", list(hosts))
        object.__setattr__(self, "_guests", list(guests))
        object.__setattr__(self, "_browser", _Browser(name, list(entries)))

    @property
    def name(self):
        # Every refusal in `mounts` names the datastore, and a reference does not know
        # what it is called: `name` is a property the server answers, and there is no
        # server here.
        return self._name

    @property
    def info(self):
        return self._info

    @property
    def host(self):
        return self._hosts

    @property
    def vm(self):
        return self._guests

    @property
    def browser(self):
        return self._browser


# The class vCenter answers with per kind, which is what makes `files.kind_of` work against
# the fixture as it does against a vCenter — the fixture must be wrong in the same way or
# it proves nothing.
_FILE_INFO = {
    "folder": vim.host.DatastoreBrowser.FolderInfo,
    "iso": vim.host.DatastoreBrowser.IsoImageInfo,
    "floppy": vim.host.DatastoreBrowser.FloppyImageInfo,
    "disk": vim.host.DatastoreBrowser.VmDiskInfo,
    "vmx": vim.host.DatastoreBrowser.VmConfigInfo,
    "snapshot": vim.host.DatastoreBrowser.VmSnapshotInfo,
    "nvram": vim.host.DatastoreBrowser.VmNvramInfo,
    "log": vim.host.DatastoreBrowser.VmLogInfo,
}


class _FinishedTask:
    """A task that was already done when it was handed over.

    `ops.task` polls `handle.info.state` and returns `handle.info.result`, which is exactly
    two attributes — so a fixture that has the answer already can hand one of these back
    and every caller behaves as it does against a vCenter. The datastore browser is the
    first thing here to need it: `SearchDatastore_Task` is a task, and the fixture's answer
    is a recording.
    """

    def __init__(self, result, subject: str):
        self.info = _Duck({
            "state": vim.TaskInfo.State.success,
            "result": result,
            "error": None,
            "descriptionId": "host.DatastoreBrowser.search",
            "entityName": subject,
            "name": "SearchDatastore_Task",
            "progress": 100,
        })


class _Browser:
    """The recorded contents of one datastore, answering the searches the browser answers.

    `datastore files list` reads `HostDatastoreBrowser`, which no property collector
    answers for — so without this the fixture could draw a datastore's capacity and nothing
    about what is on it, and the command a reader runs straight after an upload would have
    no picture at all. The entries come from `tools/record_estate.py`, capped per datastore
    and reported when they are capped.
    """

    def __init__(self, store: str, entries: list[dict]):
        self._store = store
        self._entries = entries

    def _rows(self, path: str) -> list[dict]:
        """Everything directly inside `path` — one level, the way one search answers."""
        depth = path.count("/") + 1 if path else 0
        return [entry for entry in self._entries
                if entry["path"].startswith(f"{path}/" if path else "")
                and entry["path"].count("/") == depth]

    def _result(self, path: str):
        from . import files

        rows = []
        for entry in self._rows(path):
            info = _FILE_INFO.get(entry["kind"], vim.host.DatastoreBrowser.FileInfo)()
            info.path = entry["path"].rsplit("/", 1)[-1]
            info.fileSize = entry["size"]
            if entry.get("friendly"):
                info.friendlyName = entry["friendly"]
            if entry.get("modified"):
                info.modification = datetime.fromisoformat(entry["modified"])
            rows.append(info)
        return vim.host.DatastoreBrowser.SearchResults(
            folderPath=files.DsPath(self._store, path).vsphere, file=rows)

    def SearchDatastore_Task(self, datastorePath: str, searchSpec=None):  # noqa: N802
        from . import files

        where = files.DsPath.parse(datastorePath)
        if where.path and not any(entry["path"] == where.path for entry in self._entries):
            raise vim.fault.FileNotFound(file=datastorePath)
        return _FinishedTask(self._result(where.path), self._store)

    def SearchDatastoreSubFolders_Task(self, datastorePath: str, searchSpec=None):  # noqa: N802
        from . import files

        where = files.DsPath.parse(datastorePath)
        under = [entry for entry in self._entries
                 if not where.path or entry["path"].startswith(f"{where.path}/")
                 or entry["path"] == where.path]
        folders = [where.path] + [entry["path"] for entry in under
                                  if entry["kind"] == "folder"]
        return _FinishedTask([self._result(folder) for folder in folders], self._store)


class _HostSystem(vim.HostSystem):
    """A host reference that also carries its VMkernel adapters.

    `mounts.vmknics` reads `config.network.vnic` off the object to offer "bind this mount
    to an adapter", and a reference carries no `config` — so the wizard's adapter step was
    only ever testable against a stand-in for the thing it is about. A subclass for the
    same reason `_Datastore` is one: this still has to satisfy pyVmomi where a host is
    handed to a spec.
    """

    def __init__(self, moid: str, name: str = "", vmknics=(), settings=None):
        super().__init__(moid)
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_config", _HostConfig(vmknics, settings))

    @property
    def name(self):
        return self._name

    @property
    def config(self):
        return self._config


class _Cluster(vim.ClusterComputeResource):
    """A cluster reference that also carries how it is configured.

    `configurationEx` is not a property this tool collects — it is read off the object, and
    both the DRS and the HA block read it through one prefetch. A reference has none, so
    the fixture's cluster page said `not available` twice, in the two sections that sit
    directly under UTILISATION. A subclass for the same reason `_Datastore` is one: this is
    still handed to pyVmomi where a cluster is expected.
    """

    def __init__(self, moid: str, name: str = "", configuration=None):
        super().__init__(moid)
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_configuration", configuration)
        object.__setattr__(self, "_heartbeat", [])

    @property
    def name(self):
        return self._name

    @property
    def configurationEx(self):  # noqa: N802 - vSphere's own spelling
        return self._configuration

    def set_heartbeat(self, datastore_morefs, host_morefs) -> None:
        """The datastores HA picked to heartbeat on, for `RetrieveDasAdvancedRuntimeInfo`.

        A real vCenter answers *which* from a runtime call, not a property, so a recording
        cannot capture it — the fixture fills it in from the estate's own shared datastores so
        `cluster vsphere-ha info` has a heartbeat section to draw."""
        object.__setattr__(self, "_heartbeat",
                           [(_Ref(ds), [_Ref(h) for h in host_morefs]) for ds in datastore_morefs])

    def RetrieveDasAdvancedRuntimeInfo(self):  # noqa: N802 - vSphere's own spelling
        info = [_Duck({"datastore": ds, "hosts": list(hosts)}) for ds, hosts in self._heartbeat]
        return _Duck({"heartbeatDatastoreInfo": info, "dasHostInfo": None})


class _HostConfig:
    def __init__(self, vmknics, settings=None):
        self.network = _HostNetwork(vmknics)
        # The two lists `settings.of` joins. Empty rather than absent when a recording has
        # none: the join reads them with `getattr(..., None) or []`, and a fixture that
        # raises where a host returns nothing is a fixture that tests the wrong thing.
        self.option = list((settings or {}).get("option") or [])
        self.optionDef = list((settings or {}).get("optionDef") or [])


class _HostNetwork:
    def __init__(self, vmknics):
        self.vnic = [_Vnic(device) for device in vmknics]


class _Vnic:
    def __init__(self, device: str):
        self.device = device


class _RegisteredVM:
    """What `registered_on` reads off a VM: its name, and whether it is a template."""

    def __init__(self, name: str, template: bool):
        self.name = name
        self.config = _VMConfig(template)


class _VMConfig:
    def __init__(self, template: bool):
        self.template = template


def _datastore_object(moref: str, name: str, detail: dict, entries: list[dict] | None = None):
    """One recorded datastore, as the object the storage panes read."""
    nas = detail.get("nas")
    info = None
    if nas:
        info = vim.host.NasDatastoreInfo(
            name=name,
            # No `accessMode`: this pyVmomi's `NasVolume` has no such field, which is why
            # `mounts.share_of` reads it through a `getattr` default and every share this
            # tool sees is read-write. The recording carries what it found, so the day the
            # field exists the answer is already here.
            nas=vim.host.NasVolume(
                name=name, remoteHost=nas.get("server", ""),
                remotePath=nas.get("folder", ""), type=nas.get("type", "NFS")))
    return _Datastore(
        moref, name=name, info=info,
        hosts=[_Mount(host) for host in detail.get("hosts") or []],
        guests=[_RegisteredVM(vm["name"], vm.get("template", False))
                for vm in detail.get("vms") or []],
        entries=entries or [])


def _managed(row: dict, tag: str) -> dict:
    """One row, with a managed object of the *right type* where the recording has a moref.

    pyVmomi builds a managed object reference client-side — `vim.HostSystem("host-12")` is
    a real `vim.ManagedEntity` with no connection behind it — and it type-checks the ones
    it is handed. `ops.recent_events` builds a `vim.event.EventFilterSpec.ByEntity` around
    whatever `row["obj"]` is, so a stand-in that is merely duck-shaped is refused before
    the fixture's own event manager is ever reached: the host events pane drew `events
    unavailable: For "entity" expected type vim.ManagedEntity, but got _Ref`, and the
    snapshot of it was committed with the error in the picture.

    The old literal avoided this by carrying no `obj` at all outside `vm` and `tpl`, which
    meant every pane gated on one was dark. A typed reference is the better answer: the
    panes run, and the code under test is the code that runs against a real vCenter.
    """
    from .objects import TYPES

    spec = TYPES.get(tag)
    moref = row.get("moref")
    vim_type = getattr(spec, "vim_type", None) if spec else None
    if moref and vim_type is not None and isinstance(row.get("obj"), _Ref):
        with contextlib.suppress(Exception):
            row["obj"] = vim_type(moref)
    return row


def _pressured(stats):
    """The root pool's own figures, with the ballooning a busy pool would be showing.

    A copy rather than an edit: the root pool's page is drawn from the real numbers, and
    only the overlaid child says the host has started taking memory back.
    """
    if stats is None:
        return None
    return _Duck({**{name: getattr(stats, name, None)
                     for name in ("overallUsage", "maxUsage", "reservationUsed",
                                  "reservationUsedForVm", "unreservedForPool",
                                  "unreservedForVm", "guestMemoryUsage",
                                  "hostMemoryUsage", "overallCpuUsage")},
                  # What the guests are asking for, as against what they are getting.
                  # vCenter reports it on a pool and the lab's root pool does not carry
                  # it, so the pane's `demand` line had nothing to draw.
                  "overallCpuDemand": 21400,
                  "balloonedMemory": 2048, "swappedMemory": 512})


def _overlay(rows: dict) -> dict:
    """A recorded estate, unchanged. Nothing is added to it.

    There used to be seven additions here — a datastore cluster, a standard-switch
    portgroup, a local datastore, a child resource pool, a host held a build back, a host
    in maintenance, a guest with its Tools stopped — each one a shape the lab does not hold
    and a pane therefore could not draw. Each was defensible on its own and the set was
    wrong, because of where these pictures end up: the website answers a question on both
    surfaces at once, the TUI half from this fixture and the CLI half from the vCenter
    itself. An estate with objects in it that the vCenter does not have makes those two
    halves disagree, and a reader who checks is right and the page is wrong. `storageLocal-
    esxi11` was on seven pages beside a CLI capture that correctly showed two datastores.

    What the lab has is what the pictures show. A pane with nothing to draw is telling the
    truth about this estate, and a shape worth demonstrating is one to build in the lab.
    """
    return rows




# Virtual hardware per VM, filled in by _wire and served by DemoSession.collect_for — the
# same shape the real scoped collector returns.
DEVICES: dict[str, list] = {}


def _guest_info(row: dict) -> vim.vm.GuestInfo:
    """What VMware Tools reports, as the object a page reads rather than as row keys.

    The rows have carried `guest.hostName` and the rest since the fixture was written, and
    every page that wants them off the *object* — the guest's mounted filesystems, the
    Tools version block — saw nothing, because `obj` was `None`. Built from the same row
    keys so the two cannot disagree.
    """
    running = row.get("guest.toolsRunningStatus") == "guestToolsRunning"
    address = row.get("guest.ipAddress")
    mounts = []
    if running:
        # Two filesystems, one of them nearly full on a third of the estate: a usage bar
        # that is always green is a bar nobody reads.
        seed = sum(ord(c) for c in row.get("name", "")) % 3
        for path, gb, used in (("/", 40, 0.55 + seed * 0.15), ("/var/log", 20, 0.31)):
            mounts.append(vim.vm.GuestInfo.DiskInfo(
                diskPath=path, capacity=int(gb * 1024**3),
                freeSpace=int(gb * 1024**3 * (1 - min(used, 0.97)))))
    return vim.vm.GuestInfo(
        guestFamily=row.get("_guest_family") or "linuxGuest",
        guestFullName=row.get("config.guestFullName") or "",
        hostName=row.get("guest.hostName"),
        ipAddress=address,
        toolsRunningStatus=row.get("guest.toolsRunningStatus"),
        toolsVersionStatus2=row.get("guest.toolsVersionStatus2"),
        toolsVersion=row.get("guest.toolsVersion"),
        disk=mounts,
        net=([vim.vm.GuestInfo.NicInfo(ipAddress=[address], connected=True)]
             if address else []),
    )


def _cdrom(iso_for: str | None, *, client: bool = False,
          key: int = 3000, label: str = "CD/DVD drive 1") -> vim.vm.device.VirtualCdrom:
    """A CD drive: an ISO on one VM in four, a connected client device on that same VM, and
    empty on the rest.

    Three states worth a picture, and each answers a different question the tool now makes:

    * an **attached ISO** on a *shared* datastore, which travels with a vMotion — so the page
      does *not* warn it pins the VM, and a maintenance evacuation does *not* flag it as
      un-migratable. The false alarms `ops.cdrom_pin_note` and `hostinfo._cdrom_strands` exist
      to avoid.
    * a **connected client device**, which genuinely pins the VM to this host (the drive
      belongs to whoever had the console open) — so it *does* warn, and the evacuation *does*
      list it as one that cannot move. The one blocker the pre-flight has to show.
    * an **empty** drive, connected to nothing.
    """
    if client:
        backing = vim.vm.device.VirtualCdrom.RemotePassthroughBackingInfo(deviceName="")
        connected = True
    elif iso_for is not None:
        backing = vim.vm.device.VirtualCdrom.IsoBackingInfo(
            fileName="[NFS-01] iso/debian-12.11.0-amd64-netinst.iso")
        connected = True
    else:
        backing = vim.vm.device.VirtualCdrom.RemotePassthroughBackingInfo(deviceName="")
        connected = False
    return vim.vm.device.VirtualCdrom(
        key=key,
        deviceInfo=vim.Description(label=label, summary=""),
        backing=backing,
        connectable=vim.vm.device.VirtualDevice.ConnectInfo(
            connected=connected, startConnected=connected, allowGuestControl=True),
    )


def _ovf_properties(vm_name: str) -> list:
    """The OVF properties an appliance was deployed with, as vCenter holds them.

    A password is among them on purpose: the page withholds one, and a section that never
    carries a secret cannot show that it does.
    """
    short = vm_name.split(".")[0]
    values = (
        ("guestinfo.hostname", short, "Hostname"),
        ("guestinfo.ipaddress", "", "IP Address"),
        ("guestinfo.gateway", "10.60.20.1", "Default Gateway"),
        ("guestinfo.dns", "10.60.10.2", "DNS Servers"),
        ("guestinfo.password", "hunter2", "Root Password"),
    )
    return [vim.vApp.PropertyInfo(key=index, id=key, value=value, label=label,
                                  type="password" if "password" in key else "string",
                                  userConfigurable=True)
            for index, (key, value, label) in enumerate(values)]


def _by_path(rows: dict[str, list[dict]], tags) -> dict[str, dict]:
    return {r["path"]: r for tag in tags for r in rows.get(tag, []) if r.get("path")}


def _wire(rows: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Join the fixture up the way a real collector hands it back.

    The rows were written independently, with member lists as ``[None] * count`` — enough to
    render a number, never enough to follow. Navigation needs real references, so they are
    derived here from what the fixture already states: an inventory path names the container,
    ``runtime.host`` names the host. Derived rather than restated, because a second
    hand-maintained copy of these edges would disagree with the first inside a week — and
    because a count that comes from the same list the page lists cannot contradict it, which
    is exactly how "hosts attached: 4" ended up above an empty list on a real vCenter.
    """
    containers = _by_path(rows, ("f", "pod", "vds", "cl", "dc", "va", "rp"))
    datacenter = rows["dc"][0]

    for tag, group in rows.items():
        for row in group:
            path = row.get("path", "")
            if not path or tag == "dc":
                continue
            parent = containers.get(path.rsplit("/", 1)[0])
            # A datacenter's root folders — /vm, /host and the rest — are not rows here, so
            # anything directly inside one lands on the datacenter itself. That is also what
            # the explorer shows, since it hides those folders.
            row["parent"] = _Ref((parent or datacenter)["moref"])

    guests = rows["vm"] + rows["tpl"]
    hosts = rows["h"]

    for host in hosts:
        host["vm"] = [_Ref(g["moref"]) for g in guests
                      if (g.get("runtime.host") or _Ref(""))._moId == host["moref"]]
    rows["cl"][0]["host"] = [_Ref(h["moref"]) for h in hosts]
    rows["cl"][0]["resourcePool"] = _Ref(rows["rp"][0]["moref"])
    # What the cluster shares, as vCenter reports it: a ClusterComputeResource carries
    # both, and without them a cluster page reaches its hosts and its VMs but not the
    # storage or the networks underneath them.
    rows["cl"][0]["datastore"] = [_Ref(d["moref"]) for d in rows["ds"]]
    rows["cl"][0]["network"] = [_Ref(n["moref"]) for n in rows["pg"]]

    # Where things land, derived from what the estate has rather than from the four
    # datastore names this fixture used to invent. The busiest datastore and portgroup in
    # the recording are where that vCenter actually runs its VMs, and they are read here —
    # *before* the membership lists are cleared below, which is while the recorded counts
    # are still on the rows to be read.
    #
    # They were read after. `max` over six empty lists returns the first row, so the whole
    # fixture's storage hung on the order the recording happened to be written in, and a
    # recording written in a different order moved eighteen VMs from the vSAN datastore to
    # an NFS share — with nothing in the estate having changed.
    shared = [d for d in rows["ds"] if d.get("summary.multipleHostAccess")] or rows["ds"]
    ssds = shared
    # The datastores HA would pick to heartbeat on: a couple of shared, non-vSAN ones — HA
    # heartbeats over the vSAN network on a vSAN cluster, not its datastore — so the fixture's
    # `cluster vsphere-ha info` draws the heartbeat section a real cluster does.
    cluster_obj = rows["cl"][0].get("obj")
    if isinstance(cluster_obj, _Cluster):
        candidates = [d for d in shared if d.get("summary.type") != "vsan"] or shared
        cluster_obj.set_heartbeat([d["moref"] for d in candidates[:2]],
                                  [h["moref"] for h in hosts])
    workload_nets = [n for n in rows["pg"] if not n.get("_uplink")] or rows["pg"]
    busiest_store = max(rows["ds"], key=lambda d: len(d.get("vm") or []))
    mgmt_net = max(rows["pg"], key=lambda n: len(n.get("vm") or []))

    for store in rows["ds"]:
        store["vm"] = []
    for net in rows["pg"]:
        net["vm"] = []
    # A template share, if this estate has one that is not where everything else lives.
    by_type = {d.get("summary.type"): d for d in rows["ds"]}
    template_store = next((d for kind, d in by_type.items()
                           if kind != busiest_store.get("summary.type")), busiest_store)

    # Placement by what the object is, so the picture is plausible and identical on every
    # run: templates on the NFS share, workloads spread across the SSD cluster and the
    # customer vRack, everything else on vSAN and the management network.
    for index, guest in enumerate(guests):
        workload = "/Workloads/" in guest.get("path", "")
        if guest.get("config.template"):
            store, net = template_store, mgmt_net
        elif workload:
            store, net = ssds[index % len(ssds)], workload_nets[index % len(workload_nets)]
        else:
            store, net = busiest_store, mgmt_net
        store["vm"].append(_Ref(guest["moref"]))
        net["vm"].append(_Ref(guest["moref"]))

        # A disk sized from the storage figure the row already reports, so the datastore
        # page's totals and the VM page's own agree. Every fourth VM gets a second disk on
        # a different store: a VM straddling datastores is a real case with its own line on
        # the datastore page, and a fixture where it never happens cannot show it.
        # Sized from the memory the row already states rather than one constant for every
        # VM: thirteen rows all reading "31 GB here" looks like a fixture, and the point of
        # this one is to look like a vCenter. The storage figures are then rewritten from
        # the disk, so the VM page and the datastore page cannot disagree.
        gb = round(20 + guest.get("config.hardware.memoryMB", 2048) / 1024 * 6)
        disks = [_disk(store["name"], guest["name"], gb, 0)]
        total = gb
        if index % 4 == 3:
            elsewhere = ssds[(index + 1) % len(ssds)]
            disks.append(_disk(elsewhere["name"], guest["name"], 100, 1))
            elsewhere["vm"].append(_Ref(guest["moref"]))
            total += 100
        # The one-in-four VM gets both an ISO (shared, so it travels) and a connected client
        # device (which pins it here) — the two the evacuation pre-flight must tell apart.
        cdroms = ([_cdrom(guest["name"]),
                   _cdrom(None, client=True, key=3001, label="CD/DVD drive 2")]
                  if index % 4 == 0 else [_cdrom(None)])
        DEVICES[guest["moref"]] = [
            *disks, _nic(index + 1, net["name"], MACS.get(guest["moref"], "")), *cdroms]
        guest["summary.storage.committed"] = int(total * 1024**3 * 0.62)
        guest["summary.storage.uncommitted"] = int(total * 1024**3 * 0.38)
        # The managed object the detail page's device sections are gated on. Attached here
        # rather than in `_vm` because the devices are built here, and a VM object holding
        # somebody else's hardware is the one mistake this fixture must not make.
        guest["obj"] = _ManagedVM(
            guest["moref"], DEVICES[guest["moref"]],
            name=guest["name"], parent=guest.get("parent"),
            properties=_ovf_properties(guest["name"]) if index % 3 == 0 else None,
            guest=_guest_info(guest),
            power=guest.get("runtime.powerState", "poweredOn"),
            memory_mb=int(guest.get("config.hardware.memoryMB") or 0),
            committed=guest["summary.storage.committed"],
            uncommitted=guest["summary.storage.uncommitted"],
            cpu_mhz=int(guest.get("summary.quickStats.overallCpuUsage") or 0),
            max_cpu_mhz=int(guest.get("summary.runtime.maxCpuUsage") or 0),
            active_mb=int(guest.get("summary.quickStats.guestMemoryUsage") or 0),
            consumed_mb=int(guest.get("summary.quickStats.hostMemoryUsage") or 0),
            # Deterministic, and different per VM: a column of identical uptimes reads as
            # a fixture, and uptime is one of the two figures an operator checks first.
            uptime_s=(sum(ord(c) for c in guest["name"]) % 900) * 3600,
            # One VM carries a snapshot tree so the read commands have something to read;
            # zbox-03 rather than zbox-35, which the detail captures and `vm info` use, so
            # those stay a VM with no snapshots.
            snapshot=_snapshot_tree() if guest["name"] == "zbox-03" else None,
        )

    # A template is what a deploy reads its OVF properties from, so it carries them and a
    # workload does not: a VM deployed from an OVA keeps its answers, but the *questions*
    # live on the template. Without this the deploy wizard read an object with an empty
    # vApp config and drew no OVF section at all — which is what happened the moment these
    # rows gained a managed object, because the code falls back to the catalog only when
    # there is no object to ask.
    for template in rows.get("tpl", []):
        template["obj"] = _ManagedVM(
            template["moref"], DEVICES.get(template["moref"], []),
            name=template["name"], parent=template.get("parent"),
            properties=_ovf_properties(template["name"]),
            guest=_guest_info(template),
            power=template.get("runtime.powerState", "poweredOff"),
            memory_mb=int(template.get("config.hardware.memoryMB") or 0),
        )

    # A datastore cluster's VM count, from the members this fixture has just placed VMs
    # on. Recorded as well — the live enrichment puts it on the row — but the recording is
    # of a vCenter whose VMs are somewhere else than the ones here: `_wire` invents the
    # placement, and a cluster row saying two above three VMs in its own DATASTORES
    # section is the fixture contradicting itself.
    for pod in rows.get("pod", []):
        pod["_vms"] = sum(len(d.get("vm") or []) for d in rows["ds"]
                          if d.get("_cluster") == pod.get("name"))

    every_host = [_Ref(h["moref"]) for h in hosts]
    for store in rows["ds"]:
        # A local datastore is mounted by exactly one host, and its name says which.
        local = store["name"].startswith("storageLocal-")
        owner = [h for h in hosts if h["name"].startswith(store["name"].removeprefix("storageLocal-"))]
        mounted = [owner[0]] if local and owner else hosts
        # One shared datastore missing from one host: the placement trap the ATTACHED
        # block exists to show, and a fixture without one proves nothing about it.
        if len(shared) > 1 and store["moref"] == shared[-1]["moref"]:
            mounted = hosts[:-1]
        store["host"] = [_Mount(h["moref"]) for h in mounted]
    for net in rows["pg"]:
        # Every host sees a distributed portgroup; a standard one exists only on the hosts
        # it was defined on, which is the case the HOSTS column is there to expose.
        count = len(net.get("host") or every_host)
        net["host"] = list(every_host) if net["_kind"] == "dvpg" else every_host[:count]
    for switch in rows["vds"]:
        switch["summary.hostMember"] = list(every_host)

    # A vApp's members, from the paths its guests already carry. The recording states a
    # count, and the literal this replaced stated the list a second time — but a VM inside
    # a vApp names it in its inventory path exactly the way every other container is
    # named, so the membership is already here and derived like all the rest.
    for vapp in rows["va"]:
        vapp["vm"] = [_Ref(g["moref"]) for g in guests
                      if g.get("path", "").rsplit("/", 1)[0] == vapp["path"]]

    in_vapp = {ref._moId for vapp in rows["va"] for ref in vapp["vm"]}
    rows["rp"][0]["vm"] = [_Ref(g["moref"]) for g in rows["vm"] if g["moref"] not in in_vapp]
    rows["rp"][0]["resourcePool"] = [_Ref(v["moref"]) for v in rows["va"]]
    for vapp in rows["va"]:
        vapp["resourcePool"] = []
        vapp["obj"] = _ManagedVApp(vapp["moref"], vapp["name"],
                                   [ref._moId for ref in vapp["vm"]])

    # The pool a clone lands in unless one is named. One pool holds this fixture, which is
    # what a flat cluster looks like, so every VM points at it.
    pool = _Ref(rows["rp"][0]["moref"])
    for guest in rows["vm"]:
        if guest.get("obj") is not None:
            guest["obj"].resourcePool = pool

    for folder in rows["f"]:
        folder["childEntity"] = [
            _Ref(r["moref"]) for group in rows.values() for r in group
            if (r.get("parent") or _Ref(""))._moId == folder["moref"]
        ]
    return rows


# One fixed clock for every timestamp in the fixture: a screenshot taken twice has to be
# the same screenshot.
_NOW = datetime(2026, 7, 28, 11, 6, 25)


def _snapshot_tree():
    """A small, deterministic snapshot tree for one fixture VM, times frozen to `_NOW`.

    A base, a branch off it taken with memory, and the branch tip current — enough for the
    reads to exercise every field: an id, a path more than one deep, a parent, a child, the
    current marker, and a with-memory node. The `snapshot` on each node is a bare reference,
    only ever compared against `currentSnapshot`, which is what `storage._walk_tree` does.
    """
    def node(name, sid, days, ref, kids, *, memory=False, desc=""):
        return _Duck({
            # Aware UTC, as vSphere hands a snapshot's createTime over — `age_days`
            # subtracts it from an aware `now()`, and a naive one cannot be subtracted.
            "name": name, "id": sid,
            "createTime": (_NOW - timedelta(days=days)).replace(tzinfo=UTC),
            "state": "poweredOn" if memory else "poweredOff",
            "description": desc, "quiesced": False, "snapshot": ref,
            "childSnapshotList": kids,
        })

    base, before, after = _Ref("snapshot-1"), _Ref("snapshot-2"), _Ref("snapshot-3")
    tip = node("after upgrade", 3, 9, after, [], desc="after the 9.1 upgrade")
    branch = node("before upgrade", 2, 12, before, [tip], memory=True)
    root = node("base install", 1, 31, base, [branch])
    return _Duck({"currentSnapshot": after, "rootSnapshotList": [root]})


ROWS, ESTATE = load_estate(PRIMARY)
ROWS = _wire(ROWS)
DC, CLUSTER = ROWS["dc"][0]["name"], ROWS["cl"][0]["name"]
# The primary's rows, under the name a session asks for them by, so `estate_rows` hands
# back this table rather than wiring a second copy of the same estate.
_LOADED[PRIMARY] = ROWS



@dataclass(frozen=True)
class _About:
    """The part of vCenter's ``AboutInfo`` anything in this codebase reads.

    Named exactly as pyVmomi names it, camelCase and all: a fixture that renames the
    fields is a fixture that passes while the real path fails.
    """

    name: str = "VMware vCenter Server"
    fullName: str = "VMware vCenter Server 8.0.3 build-24022515"  # noqa: N815
    version: str = "8.0.3"
    build: str = "24022515"
    apiVersion: str = "8.0.3.0"  # noqa: N815
    osType: str = "linux-x64"  # noqa: N815
    # Fixed, so what is filed under a vCenter's identity — protected objects, guest logins —
    # lands in the same place on every run of the fixture.
    instanceUuid: str = "7f3c2a9e-5d41-4b8a-9c6e-zcli-qa-demo"  # noqa: N815


# The root of the inventory. pyVmomi calls it `group-d1` and names it "Datacenters"; the
# vSphere client labels it with the vCenter's hostname, which is why an alarm on it looks
# like an alarm on the vCenter.
# Who this estate says it is. Events, tasks and acknowledgements used to name
# `administrator@cloud.zpod.io` on a vCenter reached as `vcsa.zcli-qa.zpod.io` — the same
# copy-and-paste that made the header name one estate and show another.
ACCOUNT = ESTATE["user"]

ROOT_FOLDER = _Ref("group-d1")


class _Event:
    """One recorded event, shaped as pyVmomi hands it back.

    The class *name* is the event type — `recent_events` reads `type(event).__name__` —
    so the fixture builds a class per type rather than carrying a type field, which is
    what a real vCenter does and what the pane colours on.
    """

    # vCenter numbers events, and `ops._history` reads that number: the newest page and
    # the paged read below it overlap, and `key` is what tells one event from the same
    # event seen twice. The fixture had none, so every event that appeared in both was
    # listed twice the moment the fixture grew a `latestPage` to overlap with.
    _next_key = itertools.count(1)

    def __init__(self, message: str, user: str, minutes: int):
        self.key = next(_Event._next_key)
        self.fullFormattedMessage = message  # noqa: N815 - pyVmomi's own spelling
        self.userName = user  # noqa: N815
        self.createdTime = _NOW - timedelta(minutes=minutes)  # noqa: N815


def _event_type(name: str):
    return type(name, (_Event,), {})


# A plausible hour on a vCenter, including the long ones. A login records the account, the
# address it came from and the API it arrived on — the events worth reading are the ones
# that do not fit on a line, which is why they were the ones being cut.
EVENTS = [
    _event_type("UserLoginSessionEvent")(
        f"User {ACCOUNT}@10.60.10.44 logged in as VMware vim-java 1.0; "
        "session 52a1c0de-9f3b-4a7c-8e21-6d5f0b2c9a11 established over the vSphere API",
        ACCOUNT, 3),
    _event_type("VmPoweredOnEvent")(
        f"zbox-03 on esxi11.zcli-qa.zpod.io in {DC} is powered on", ACCOUNT, 9),
    _event_type("AlarmStatusChangedEvent")(
        "Alarm 'Certificate Status' on vcsa.zcli-qa.zpod.io changed from Green to Red",
        "system", 18),
    _event_type("DrsVmMigratedEvent")(
        "DRS migrated zbox-03 from esxi12.zcli-qa.zpod.io to esxi11.zcli-qa.zpod.io in "
        f"cluster {CLUSTER} in {DC}", "system", 34),
    _event_type("TaskEvent")("Task: Deploy OVF template", ACCOUNT, 51),
    _event_type("VmReconfiguredEvent")(
        f"Reconfigured zbox-04 on esxi13.zcli-qa.zpod.io in {DC}. "
        "Modified: config.hardware.memoryMB: 4096 -> 8192", ACCOUNT, 67),
]


# What a real `latestPage` holds. vCenter fills it with the most recent events at
# creation; `ops.EVENT_PAGE` is the size the paged reads below it use.
EVENT_PAGE = 10


class _Collector:
    """``CreateCollectorForEvents`` hands one of these back."""

    def __init__(self, events):
        self._events = events
        self._at = 0

    @property
    def latestPage(self):  # noqa: N802 - pyVmomi's own spelling
        """The newest events, which is what a real collector hands over without being asked.

        The fixture had no `latestPage`, so every read through `ops._history` raised, was
        caught, logged `could not read the newest events`, and fell through to the paged
        path. The answer still arrived — which is why nothing failed — but demo mode
        exercised the degraded branch and never the ordinary one, and a warning on every
        events pane is a warning nobody reads.
        """
        return list(self._events[-EVENT_PAGE:])

    def ResetCollector(self) -> None:  # noqa: N802 - pyVmomi's own spelling
        """To the newest end, which is where the real one goes and where reading starts."""
        self._at = len(self._events)

    def RewindCollector(self) -> None:  # noqa: N802
        self._at = 0

    def ReadPreviousEvents(self, limit: int):  # noqa: N802
        """Backwards from the newest, as a real collector does.

        Two things this fixture got wrong in turn, each of which made a real bug
        invisible: it returned the first `limit` events on every call, which hid a paged
        read repeating its first page; and it only knew how to read *forwards*, which is
        the call that returns an object's oldest history rather than its newest.
        """
        page = list(self._events[max(0, self._at - limit):self._at])
        self._at -= len(page)
        return page

    def ReadNextEvents(self, limit: int):  # noqa: N802
        page = list(self._events[self._at:self._at + limit])
        self._at += len(page)
        return page

    def DestroyCollector(self) -> None:  # noqa: N802
        pass


class _EventManager:
    def CreateCollectorForEvents(self, _spec):  # noqa: N802
        return _Collector(EVENTS)


@dataclass(frozen=True)
class _PerfManager:
    """``content.perfManager``, with no counters defined.

    `metrics._counter_ids` walks `perfCounter` to resolve names to ids and gives up when it
    resolves none, so an empty list means "this vCenter reports no throughput counters" —
    which is the truth about a fixture with no performance history behind it. The section
    still draws: CPU, memory and uptime come from `quickStats`, which the VM object here
    does carry. Before this existed the whole UTILISATION block was one red line reading
    `counters unavailable: 'NoneType' object has no attribute 'overallCpuUsage'`.
    """

    perfCounter: list = field(default_factory=list)  # noqa: N815 - pyVmomi's own spelling


class _ProvisioningChecker:
    """``content.vmProvisioningChecker`` — the manager the vMotion panes ask about each
    candidate host before the list settles. The fixture answers every check clean, so the
    pane shows its candidates as *examined* rather than erroring on a manager the recording
    does not carry (``'_Content' object has no attribute 'vmProvisioningChecker'``)."""

    def CheckMigrate_Task(self, vm=None, host=None, testType=None):  # noqa: N802, N803
        return _FinishedTask([], getattr(host, "_moId", "host"))


# ── guest operations ─────────────────────────────────────────────────────────
#
# What VMware Tools answers from *inside* a guest: its processes, a command, its files. None
# of it is a property a collector returns, so none of it is in the recording — and a fixture
# that could not answer `vm guest ps` would leave the three guest panes with nothing to draw
# and the JSON contract with nothing to record. The guest is the lab's own: every zbox runs
# open-vm-tools as root with the password `lab_setup.py` sets through the OVF, so that is the
# one login this accepts. Everything is seeded from the VM's name, as `_guest_info` seeds its
# filesystems, so two sessions agree and no two VMs read as the same machine.

GUEST_USER = "root"
GUEST_PASSWORD = "VMware1!"  # tools/lab_setup.py ROOT_PASSWORD — the lab's own guest login

# A zbox's daemons. The first eight are on every guest; the rest join by seed so the counts
# differ across the estate.
_DAEMONS = (
    (1, "systemd", "root", "/sbin/init"),
    (312, "systemd-journal", "root", "/lib/systemd/systemd-journald"),
    (498, "systemd-udevd", "root", "/lib/systemd/systemd-udevd"),
    (612, "sshd", "root", "sshd: /usr/sbin/sshd -D [listener] 0 of 10-100 startups"),
    (640, "cron", "root", "/usr/sbin/cron -f"),
    (655, "rsyslogd", "root", "/usr/sbin/rsyslogd -n -iNONE"),
    # Within the first eight, which every guest gets: the one hot process, so a picture of
    # a process list has a red row and the default order has something to put first.
    (1204, "zbox-tui", "zbox", "/usr/local/bin/zbox-tui --serve --listen 0.0.0.0:8080 "
                               "--config /etc/zbox/tui.yaml --log-level info --workers 4"),
    (987, "vmtoolsd", "root", "/usr/bin/vmtoolsd"),
    (702, "dhclient", "root", "/sbin/dhclient -4 -v -i -pf /run/dhclient.ens192.pid ens192"),
    (1337, "agetty", "root", "/sbin/agetty -o -p -- \\u --noclear tty1 linux"),
    (2048, "nginx", "root", "nginx: master process /usr/sbin/nginx -g daemon on;"),
    (2051, "nginx", "www-data", "nginx: worker process"),
)

# What `ps` says each daemon costs, `(cpu %, memory %)`, by name — and by name and owner
# where two share a name. Deterministic, so the picture and the sort are the same every run.
_USAGE: dict[tuple[str, str], tuple[float, float]] = {
    ("systemd", ""): (0.0, 0.3), ("systemd-journal", ""): (0.1, 1.2),
    ("systemd-udevd", ""): (0.0, 0.5), ("sshd", ""): (0.0, 0.4), ("cron", ""): (0.0, 0.1),
    ("rsyslogd", ""): (0.2, 0.6), ("dhclient", ""): (0.0, 0.3), ("vmtoolsd", ""): (1.4, 0.9),
    ("zbox-tui", ""): (93.7, 41.2), ("agetty", ""): (0.0, 0.1),
    ("nginx", "root"): (0.3, 0.8), ("nginx", "www-data"): (12.5, 2.1),
}

# The tree every guest starts with: `(kind, size, mode, symlink target)`. Small on purpose —
# a picture of a directory, not a filesystem.
_TREE: dict[str, tuple[str, int, int, str | None]] = {
    "/": ("directory", 4096, 0o755, None),
    "/etc": ("directory", 4096, 0o755, None),
    "/etc/hostname": ("file", 0, 0o644, None),       # sized from the hostname below
    "/etc/hosts": ("file", 221, 0o644, None),
    "/etc/os-release": ("file", 386, 0o644, None),
    "/etc/localtime": ("symlink", 33, 0o777, "/usr/share/zoneinfo/Etc/UTC"),
    "/home": ("directory", 4096, 0o755, None),
    "/home/zbox": ("directory", 4096, 0o750, None),
    "/home/zbox/.bashrc": ("file", 3526, 0o644, None),
    "/root": ("directory", 4096, 0o700, None),
    "/tmp": ("directory", 4096, 0o1777, None),
    "/var": ("directory", 4096, 0o755, None),
    "/var/log": ("directory", 4096, 0o775, None),
    "/var/log/apt": ("directory", 4096, 0o755, None),
    "/var/log/journal": ("directory", 4096, 0o2755, None),
    "/var/log/auth.log": ("file", 0, 0o640, None),   # sized by seed below
    "/var/log/dpkg.log": ("file", 48213, 0o644, None),
    "/var/log/syslog": ("file", 0, 0o640, None),     # sized by seed below
}

_OS_RELEASE = (
    'PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nNAME="Debian GNU/Linux"\n'
    'VERSION_ID="12"\nVERSION="12 (bookworm)"\nVERSION_CODENAME=bookworm\nID=debian\n'
    'HOME_URL="https://www.debian.org/"\nSUPPORT_URL="https://www.debian.org/support"\n'
    'BUG_REPORT_URL="https://bugs.debian.org/"\n'
)

# What the shell says to the commands a reader is likely to try. `sleep` never finishes,
# so a timeout has something to time out on. Anything else is echoed back with exit 0.
# The shape `guest.shell_line` builds for a captured run: the command in a subshell, the
# redirect on the subshell.
_REDIRECT = re.compile(r"^\(\s*(?P<command>.*?)\s*\)\s*>(?P<file>\S+)\s+2>&1$")


def _guest_root(path: str) -> str:
    return path if path == "/" else path.rstrip("/")


class _GuestState:
    """One guest's processes and files, mutated by what the fixture is asked to do."""

    def __init__(self, vm):
        name = getattr(vm, "name", "") or ""
        guest = getattr(vm, "guest", None)
        self.hostname = getattr(guest, "hostName", None) or name
        seed = sum(ord(c) for c in name) % 5
        uptime = timedelta(seconds=(sum(ord(c) for c in name) % 900) * 3600)
        boot = _NOW - uptime
        self.processes: dict[int, vim.vm.guest.ProcessManager.ProcessInfo] = {}
        for index, (pid, proc, owner, line) in enumerate(_DAEMONS[: 8 + seed]):
            self.processes[pid] = vim.vm.guest.ProcessManager.ProcessInfo(
                name=proc, pid=pid, owner=owner, cmdLine=line,
                startTime=boot + timedelta(seconds=index * 2))
        # Programs this fixture was asked to start: pid → (output, exit code, polls left).
        # `None` polls means it never ends.
        self.started: dict[int, tuple[bytes, int, int | None]] = {}
        self.next_pid = 4200 + seed * 7
        self.tree: dict[str, tuple[str, int, int, str | None]] = dict(_TREE)
        kind, _, mode, target = self.tree["/etc/hostname"]
        self.tree["/etc/hostname"] = (kind, len(self.hostname) + 1, mode, target)
        for path, base in (("/var/log/auth.log", 41 * 1024), ("/var/log/syslog", 1945 * 1024)):
            kind, _, mode, target = self.tree[path]
            self.tree[path] = (kind, base + seed * 7331, mode, target)
        self.content: dict[str, bytes] = {
            "/etc/hostname": f"{self.hostname}\n".encode(),
            "/etc/os-release": _OS_RELEASE.encode(),
        }
        # A file with real text is as big as its text: a transfer that says 386 bytes and
        # delivers 267 is a progress bar that stops at 69%.
        for path, data in self.content.items():
            kind, _, mode, target = self.tree[path]
            self.tree[path] = (kind, len(data), mode, target)
        self.modified = _NOW - timedelta(hours=3 + seed, minutes=17)

    def read(self, path: str) -> bytes:
        """A file's bytes: the real text where there is one, filler of the right size else."""
        if path in self.content:
            return self.content[path]
        _kind, size, _mode, _target = self.tree[path]
        line = f"zcli demo {path}\n".encode()
        return (line * (size // len(line) + 1))[:size]

    def info(self, path: str) -> vim.vm.guest.FileManager.FileInfo:
        kind, size, mode, target = self.tree[path]
        return vim.vm.guest.FileManager.FileInfo(
            path=path.rsplit("/", 1)[-1] or "/", type=kind, size=size,
            attributes=vim.vm.guest.FileManager.PosixFileAttributes(
                ownerId=1000 if path.startswith("/home/zbox") else 0,
                groupId=1000 if path.startswith("/home/zbox") else 0,
                permissions=mode, modificationTime=self.modified,
                accessTime=self.modified, symlinkTarget=target))

    def children(self, path: str) -> list[str]:
        prefix = "/" if path == "/" else path + "/"
        return sorted(p for p in self.tree
                      if p.startswith(prefix) and p != path and "/" not in p[len(prefix):])

    def answer(self, command: str) -> tuple[bytes, int, int | None]:
        """`(output, exit code, polls before it ends)` for a shell line."""
        words = command.split()
        head = words[0] if words else ""
        if head == "ps":
            # What `guest.USAGE_COMMAND` asks: pid, CPU share, memory share, no header. The
            # fixture's own TUI is the one hot process — a picture of a process list wants
            # a red row — and nginx's worker the one warm one; the daemons idle.
            return "".join(
                f"{pid:>7} {cpu:>5.1f} {mem:>5.1f}\n"
                for pid, (cpu, mem) in ((pid, _USAGE.get((proc.name, proc.owner),
                                                          _USAGE.get((proc.name, ""), (0.0, 0.2))))
                                        for pid, proc in sorted(self.processes.items()))
            ).encode(), 0, 1
        if head == "uname":
            return (f"Linux {self.hostname} 6.1.0-18-amd64 #1 SMP PREEMPT_DYNAMIC "
                    f"Debian 6.1.76-1 (2024-02-01) x86_64 GNU/Linux\n".encode(), 0, 1)
        if head == "hostname":
            return f"{self.hostname}\n".encode(), 0, 1
        if head == "id":
            return b"uid=0(root) gid=0(root) groups=0(root)\n", 0, 1
        if head == "false":
            return b"", 1, 1
        if head == "exit" and len(words) > 1 and words[1].isdigit():
            return b"", int(words[1]), 1
        if head == "sleep":
            return b"", 0, None
        if head == "cat" and len(words) > 1 and words[1] in self.tree:
            return self.read(words[1]), 0, 1
        if head == "ls" and len(words) > 1 and words[1] in self.tree:
            return "".join(f"{p.rsplit('/', 1)[-1]}\n" for p in self.children(words[1])).encode(), 0, 1
        return f"{command}\n".encode(), 0, 1


class _GuestOps:
    """``content.guestOperationsManager`` and its three managers, answering for every guest
    in the estate that has Tools running, with the lab's own login and no other."""

    def __init__(self):
        self._states: dict[str, _GuestState] = {}
        self._transfers: dict[str, tuple[_GuestState, str]] = {}
        self._tokens = itertools.count(1)
        self.processManager = _GuestProcessManager(self)  # noqa: N815 - pyVmomi's spelling
        self.fileManager = _GuestFileManager(self)  # noqa: N815
        self.authManager = _GuestAuthManager(self)  # noqa: N815

    def state(self, vm, auth) -> _GuestState:
        guest = getattr(vm, "guest", None)
        if getattr(guest, "toolsRunningStatus", None) != "guestToolsRunning":
            raise vim.fault.GuestOperationsUnavailable()
        if (getattr(auth, "username", None), getattr(auth, "password", None)) != (GUEST_USER, GUEST_PASSWORD):
            raise vim.fault.InvalidGuestLogin()
        key = getattr(vm, "_moId", None) or getattr(vm, "name", "")
        if key not in self._states:
            self._states[key] = _GuestState(vm)
        return self._states[key]

    def transfer(self, state: _GuestState, path: str) -> str:
        token = f"demo-{next(self._tokens)}"
        self._transfers[token] = (state, path)
        return f"https://*/guestFile?id={token}&token={token}"

    def _at(self, url: str) -> tuple[_GuestState, str]:
        token = url.rsplit("token=", 1)[-1]
        return self._transfers[token]

    def read(self, url: str) -> bytes:
        state, path = self._at(url)
        return state.read(path)

    def write(self, url: str, data: bytes) -> None:
        state, path = self._at(url)
        kind, _size, mode, target = state.tree.get(path, ("file", 0, 0o644, None))
        state.tree[path] = (kind, len(data), mode, target)
        state.content[path] = data


class _GuestAuthManager:
    def __init__(self, ops: _GuestOps):
        self._ops = ops

    def ValidateCredentialsInGuest(self, vm, auth):  # noqa: N802
        self._ops.state(vm, auth)


class _GuestProcessManager:
    def __init__(self, ops: _GuestOps):
        self._ops = ops

    def ListProcessesInGuest(self, vm, auth, pids=None):  # noqa: N802
        state = self._ops.state(vm, auth)
        wanted = set(pids) if pids else None
        rows = []
        for pid, info in list(state.processes.items()):
            if wanted is not None and pid not in wanted:
                continue
            pending = state.started.get(pid)
            if pending is not None and info.endTime is None:
                output, code, polls = pending
                if polls is not None:
                    if polls <= 0:
                        info.endTime = _NOW + timedelta(seconds=1)
                        info.exitCode = code
                    else:
                        state.started[pid] = (output, code, polls - 1)
            rows.append(info)
        return rows

    def StartProgramInGuest(self, vm, auth, spec):  # noqa: N802
        state = self._ops.state(vm, auth)
        words = shlex.split(spec.arguments or "")
        line = words[-1] if words else ""
        capture = None
        redirected = _REDIRECT.match(line)
        if redirected:
            line, capture = redirected["command"], redirected["file"]
        output, code, polls = state.answer(line)
        if capture is not None:
            if capture not in state.tree:
                raise vim.fault.FileNotFound(file=capture)
            kind, _size, mode, target = state.tree[capture]
            state.tree[capture] = (kind, len(output), mode, target)
            state.content[capture] = output
        pid = state.next_pid
        state.next_pid += 1
        state.processes[pid] = vim.vm.guest.ProcessManager.ProcessInfo(
            name=spec.programPath.rsplit("/", 1)[-1], pid=pid, owner=auth.username,
            cmdLine=f"{spec.programPath} {spec.arguments}", startTime=_NOW)
        state.started[pid] = (output, code, polls)
        return pid

    def TerminateProcessInGuest(self, vm, auth, pid):  # noqa: N802
        state = self._ops.state(vm, auth)
        if pid not in state.processes:
            raise vim.fault.GuestProcessNotFound(pid=pid)
        if pid == 1:
            raise vim.fault.GuestPermissionDenied()
        del state.processes[pid]
        state.started.pop(pid, None)


class _GuestFileManager:
    def __init__(self, ops: _GuestOps):
        self._ops = ops

    def ListFilesInGuest(self, vm, auth, filePath, index=None, maxResults=None,  # noqa: N802, N803
                         matchPattern=None):  # noqa: N803
        state = self._ops.state(vm, auth)
        path = _guest_root(filePath)
        if path not in state.tree:
            raise vim.fault.FileNotFound(file=filePath)
        if state.tree[path][0] != "directory":
            return vim.vm.guest.FileManager.ListFileInfo(files=[state.info(path)], remaining=0)
        rows = [state.info(child) for child in state.children(path)]
        for name in (".", ".."):
            rows.insert(0, vim.vm.guest.FileManager.FileInfo(
                path=name, type="directory", size=4096,
                attributes=vim.vm.guest.FileManager.PosixFileAttributes(
                    ownerId=0, groupId=0, permissions=0o755, modificationTime=state.modified)))
        if matchPattern:
            rows = [row for row in rows if re.search(matchPattern, row.path)]
        start = int(index or 0)
        stop = start + int(maxResults) if maxResults else len(rows)
        page = rows[start:stop]
        return vim.vm.guest.FileManager.ListFileInfo(
            files=page, remaining=max(0, len(rows) - start - len(page)))

    def MakeDirectoryInGuest(self, vm, auth, directoryPath, createParentDirectories=False):  # noqa: N802, N803
        state = self._ops.state(vm, auth)
        path = _guest_root(directoryPath)
        if path in state.tree:
            raise vim.fault.FileAlreadyExists(file=directoryPath)
        parent = path.rsplit("/", 1)[0] or "/"
        if parent not in state.tree:
            if not createParentDirectories:
                raise vim.fault.FileNotFound(file=parent)
            self.MakeDirectoryInGuest(vm, auth, parent, True)
        state.tree[path] = ("directory", 4096, 0o755, None)

    def DeleteFileInGuest(self, vm, auth, filePath):  # noqa: N802, N803
        state = self._ops.state(vm, auth)
        path = _guest_root(filePath)
        if path not in state.tree:
            raise vim.fault.FileNotFound(file=filePath)
        if state.tree[path][0] == "directory":
            raise vim.fault.NotAFile(file=filePath)
        del state.tree[path]
        state.content.pop(path, None)

    def DeleteDirectoryInGuest(self, vm, auth, directoryPath, recursive=False):  # noqa: N802, N803
        state = self._ops.state(vm, auth)
        path = _guest_root(directoryPath)
        if path not in state.tree:
            raise vim.fault.FileNotFound(file=directoryPath)
        if state.tree[path][0] != "directory":
            raise vim.fault.NotADirectory(file=directoryPath)
        inside = [p for p in state.tree if p.startswith(path + "/")]
        if inside and not recursive:
            raise vim.fault.DirectoryNotEmpty(file=directoryPath)
        for gone in (*inside, path):
            del state.tree[gone]
            state.content.pop(gone, None)

    def MoveFileInGuest(self, vm, auth, srcFilePath, dstFilePath, overwrite=False):  # noqa: N802, N803
        state = self._ops.state(vm, auth)
        src, dst = _guest_root(srcFilePath), _guest_root(dstFilePath)
        if src not in state.tree:
            raise vim.fault.FileNotFound(file=srcFilePath)
        if dst in state.tree and not overwrite:
            raise vim.fault.FileAlreadyExists(file=dstFilePath)
        state.tree[dst] = state.tree.pop(src)
        if src in state.content:
            state.content[dst] = state.content.pop(src)

    def MoveDirectoryInGuest(self, vm, auth, srcDirectoryPath, dstDirectoryPath):  # noqa: N802, N803
        state = self._ops.state(vm, auth)
        src, dst = _guest_root(srcDirectoryPath), _guest_root(dstDirectoryPath)
        if src not in state.tree:
            raise vim.fault.FileNotFound(file=srcDirectoryPath)
        if dst in state.tree:
            raise vim.fault.FileAlreadyExists(file=dstDirectoryPath)
        for path in [p for p in state.tree if p == src or p.startswith(src + "/")]:
            moved = dst + path[len(src):]
            state.tree[moved] = state.tree.pop(path)
            if path in state.content:
                state.content[moved] = state.content.pop(path)

    def CreateTemporaryFileInGuest(self, vm, auth, prefix="", suffix="", directoryPath=None):  # noqa: N802, N803
        state = self._ops.state(vm, auth)
        where = _guest_root(directoryPath or "/tmp")
        path = f"{where}/{prefix}{state.next_pid:04d}{suffix}"
        state.tree[path] = ("file", 0, 0o600, None)
        state.content[path] = b""
        return path

    def InitiateFileTransferFromGuest(self, vm, auth, guestFilePath):  # noqa: N802, N803
        state = self._ops.state(vm, auth)
        path = _guest_root(guestFilePath)
        if path not in state.tree:
            raise vim.fault.FileNotFound(file=guestFilePath)
        if state.tree[path][0] == "directory":
            raise vim.fault.NotAFile(file=guestFilePath)
        return vim.vm.guest.FileManager.FileTransferInformation(
            url=self._ops.transfer(state, path), size=state.tree[path][1],
            attributes=state.info(path).attributes)

    def InitiateFileTransferToGuest(self, vm, auth, guestFilePath, fileAttributes,  # noqa: N802, N803
                                    fileSize, overwrite=False):  # noqa: N803
        state = self._ops.state(vm, auth)
        path = _guest_root(guestFilePath)
        parent = path.rsplit("/", 1)[0] or "/"
        if parent not in state.tree:
            raise vim.fault.FileNotFound(file=parent)
        if path in state.tree and not overwrite:
            raise vim.fault.FileAlreadyExists(file=guestFilePath)
        return self._ops.transfer(state, path)


class _DemoGuestHttp:
    """The transfer leg, in memory: what `guest._transport` reads off the session so a test
    never opens a socket. Reads come from the tree, writes go into it."""

    def __init__(self, ops: _GuestOps):
        self._ops = ops

    def fetch(self, url: str, *, limit: int) -> tuple[bytes, bool]:
        data = self._ops.read(url)
        return data[:limit], len(data) > limit

    def fetch_to(self, url: str, path: Path, on_chunk, cancel=None) -> int:
        data = self._ops.read(url)
        path.write_bytes(data)
        on_chunk(len(data))
        return len(data)

    def put(self, url: str, local: Path, size: int, on_chunk, cancel=None) -> None:
        self._ops.write(url, local.read_bytes())
        on_chunk(size)


@dataclass(frozen=True)
class _Content:
    """``session.content`` — what a fixture is actually asked for."""

    about: _About = field(default_factory=_About)
    rootFolder: _Ref = ROOT_FOLDER  # noqa: N815 - pyVmomi's own spelling
    eventManager: _EventManager = field(default_factory=_EventManager)  # noqa: N815
    perfManager: _PerfManager = field(default_factory=_PerfManager)  # noqa: N815
    vmProvisioningChecker: _ProvisioningChecker = field(  # noqa: N815
        default_factory=_ProvisioningChecker)
    guestOperationsManager: _GuestOps = field(default_factory=_GuestOps)  # noqa: N815


def _renumber(value, offset: int):
    """Rewrite every moref inside a fixture value by a fixed offset.

    Walks the value rather than naming the fields: morefs hide in ``runtime.host``, in the
    ``vm`` and ``host`` lists, in ``parent`` and in ``_switch_ref``, and a rewrite that
    misses one produces exactly the bug this exists to catch — a child pointing at a parent
    in the other estate.
    """
    if isinstance(value, _Ref):
        return _Ref(_shift(value._moId, offset))
    if isinstance(value, list):
        return [_renumber(item, offset) for item in value]
    return value


def _shift(moref: str, offset: int) -> str:
    """``host-20`` → ``host-1020``, keeping the type prefix a moref is recognised by."""
    head, _, tail = moref.rpartition("-")
    if not head or not tail:
        return moref
    letters = "".join(c for c in tail if c.isalpha())
    digits = "".join(c for c in tail if c.isdigit())
    return f"{head}-{letters}{int(digits) + offset}" if digits else moref


def estate_rows(name: str) -> dict | None:
    """The wired rows of a recorded estate, or None if this name has no recording.

    Two estates are recorded: `zcli-qa`, which every single-environment picture is taken
    of, and `cloud`, which is loaded only where having a second vCenter is the point. Any
    other name — the `lab` and `vcf910` a snapshot invents to test two roots in one tree —
    has no file and falls back to a renumbered copy of the primary below.
    """
    if name not in _LOADED:
        if not estate_file(name).exists():
            return None
        rows, _meta = load_estate(name)
        _LOADED[name] = _wire(rows)
    return _LOADED[name]


def environment_for(name: str) -> Environment:
    """The environment a recorded estate says it is.

    Built from the recording rather than written out beside it: the header naming `cloud`
    over `vcsa.zcli-qa.zpod.io` for eight releases is what a second copy of an identity
    costs, and there is no second copy now.
    """
    meta = ESTATE if name == PRIMARY else json.loads(estate_file(name).read_text())["meta"]
    return Environment(name=meta["env"], host=meta["host"], user=meta["user"],
                       insecure=True, api_version=meta["api_version"])


@dataclass
class DemoSession:
    env: Environment = field(default_factory=lambda: environment_for(PRIMARY))
    latency_ms: int = 31
    built: dict = field(default_factory=dict)
    content: _Content = field(default_factory=_Content)
    # No SOAP endpoint behind this session, so nothing can be pushed to it. The task pane
    # reads this rather than discovering it by having CreatePropertyCollector explode.
    supports_updates: bool = False

    def prefetch(self, obj, props: tuple[str, ...] = ()):
        """The same read-once wrapper the real session hands back.

        A fixture with no wire has nothing to save, and it returns the wrapper anyway: the
        snapshots then exercise the object every page actually renders from, rather than a
        second shape that only the tests ever see.
        """
        from .vsphere import Cached

        return Cached(obj) if obj is not None else None

    def cached(self, tag: str, builder=None) -> list[dict]:
        """Rows for a type, or whatever a caller builds under a key this fixture has none for.

        The second half matters: the MAC index is not an object type, and a cache that
        silently returned nothing for it made a search that works against every real vCenter
        find nothing here — with no error to explain why.

        Rows are copied per session. A real ``Session`` builds its own dicts, so two of them
        never share a row; this fixture handed both the same objects out of a module-level
        table, and anything written onto a row by one session was read back by the other.
        Two fixture sessions have to be two vCenters or they cannot test being two. Their
        morefs stay identical on purpose — two estates that number their objects the same
        way is the worst case for one leaking into the other, and the thing worth testing.
        """
        if tag in ROWS:
            return self.built.setdefault(f"rows:{tag}", self._rows_for(tag))
        if builder is None:
            return []
        return self.built.setdefault(tag, builder())

    def _rows_for(self, tag: str) -> list[dict]:
        """This session's own copy of the fixture rows.

        A real ``Session`` builds its own dicts, so two of them never share a row; this
        fixture handed both the same objects out of a module-level table, and anything one
        session wrote onto a row the other read back.

        A session for an environment with no recording also gets its *own* morefs and
        its own datacenter name. Two fixture vCenters that number their objects identically
        cannot detect one estate's index being used for the other — every lookup happens to
        succeed against the wrong data — which is precisely the fault that shipped: a
        cluster in the second vCenter was checked for children against the first vCenter's
        index, found none, was drawn as a leaf, and everything under it disappeared.
        """
        recorded = estate_rows(self.env.name)
        if recorded is not None:
            # This session's own vCenter, recorded from the real one. Copied per session
            # for the same reason the renumbered rows below are: a real `Session` builds
            # its own dicts, and two of them never share a row.
            return [dict(row) for row in recorded.get(tag, [])]

        offset = self._offset
        if not offset:
            return [dict(row) for row in ROWS[tag]]

        name = self.env.name
        out = []
        for row in ROWS[tag]:
            copy = {key: _renumber(value, offset) for key, value in row.items()}
            copy["moref"] = _shift(row["moref"], offset)
            if isinstance(row.get("path"), str):
                copy["path"] = row["path"].replace(DC, f"{name}-dc01")
            if isinstance(row.get("_switch_ref"), str):
                copy["_switch_ref"] = _shift(row["_switch_ref"], offset)
            if tag == "dc":
                copy["name"] = f"{name}-dc01"
            out.append(copy)
        return out

    @property
    def _offset(self) -> int:
        """Zero for the primary estate; stable per name for anything invented.

        Only reached by a name with no recording of its own — the `lab` and `vcf910` a
        snapshot conjures to put two roots in one tree. A recorded second estate has
        genuinely different morefs, which is a better test of estate isolation than a
        shift of one thousand ever was.
        """
        if self.env.name == PRIMARY:
            return 0
        return 1000 * (1 + sum(ord(c) for c in self.env.name) % 9)

    def collect_many(self, wants) -> dict:
        """The batched spelling of `collect`, one want at a time against the recording.

        `prime` never reaches this — `cached` answers first on a fixture — so what it
        serves is the contract: the same method surface the real session offers, with
        `collect`'s own refusal for anything that should be going through ``ROWS``.
        """
        return {want: self.collect(want[0], want[1]) for want in wants}

    def collect(self, _vim_type, props, *_args, **_kw) -> list[dict]:
        """The unscoped collector, for the one caller that needs every VM's hardware.

        Only ``config.hardware.device`` is served: anything else reaching this method is a
        view that should be going through ``ROWS``, and returning empty rows for it would
        hide that rather than show it.
        """
        if tuple(props) == ("name", "config.files"):
            # What `files.vm_homes` asks of every VM, so the delete guard can be proved
            # against the recording rather than only against a lab.
            return [
                {"moref": row["moref"], "obj": _Ref(row["moref"]),
                 "name": row.get("name", ""),
                 "config.files": _Duck({"vmPathName": HOMES[row["moref"]]})}
                for row in self._rows_for("vm") + self._rows_for("tpl")
                if row["moref"] in HOMES
            ]
        if tuple(props) == ("name", "config.network"):
            # What `switches.standard_switches` asks of every host. Served from the
            # recording rather than synthesised: a standard vSwitch is a stanza in a host's
            # network config, and rebuilding it as its own class is what lets the same
            # parsing code run here as against a vCenter.
            #
            # Keyed by *name* onto this session's own host rows, not by the moref the
            # recording carries: a second fixture vCenter renumbers every moref, and a
            # switch row built from the recording's numbering gave two sessions the same
            # synthetic moref — which the search pane, keyed on it, refused as a duplicate.
            hosts = self._rows_for("h")
            configs = [HOST_NETWORKS.get((self.env.name, row["moref"])) for row in hosts]
            if not any(config is not None for config in configs):
                # An environment with no recording of its own: the primary estate,
                # renumbered and renamed, so its hosts carry the same switches under
                # different identifiers. Paired by position, which is the only
                # correspondence between them there is.
                configs = [HOST_NETWORKS.get((PRIMARY, row["moref"]))
                           for row in ROWS.get("h", [])]
            return [
                {"moref": host["moref"], "obj": _Ref(host["moref"]),
                 "name": host.get("name", ""), "config.network": config}
                for host, config in zip(hosts, configs, strict=False)
                if config is not None
            ]
        if tuple(props) != ("config.hardware.device",):
            raise NotImplementedError(f"the demo has no collector for {props}")
        return [
            {"moref": moref, "obj": _Ref(moref), "config.hardware.device": devices}
            for moref, devices in DEVICES.items()
        ]

    # No REST client, ever. `rest.client_for` builds one on first use from `session.env`,
    # and this fixture carries a real `Environment` — so the moment the demo VMs gained a
    # managed object, the data-set section stopped being skipped and started making a live
    # call to a real vCenter from a test. It was answered differently depending on the
    # network, which made two screenshots flaky: a picture that sometimes had a section in
    # it and sometimes did not. A fixture that reaches the network is not a fixture.
    _rest = property(lambda self: _RefusedRest())

    # The guest file-transfer leg, answered from the fixture's own tree — the seam
    # `guest._transport` reads, for the same reason `_rest` is refused: a fixture that
    # reaches the network is not a fixture.
    _guest_http = property(lambda self: _DemoGuestHttp(self.content.guestOperationsManager))

    def keep_alive(self, every: float = 600.0) -> None:
        """Nothing to keep alive: there is no session behind this one.

        Present because the app calls it on mount, and a fixture that does not implement
        what the real session offers fails every TUI test at once — which is exactly what
        happened when it was added.
        """

    def recover(self, _exc) -> bool:
        """Nothing here can expire, so nothing is ever recovered."""
        return False

    def relogin(self) -> None:
        """There is no session to take back."""

    def by_path(self, wanted: str) -> list[str]:
        """Morefs whose inventory path matches, globs included.

        The same rule the real session uses, over the fixture's own paths. Missing until a
        test compared the two interfaces: resolving a path or a glob — which is what makes
        a destructive command safe to scope — simply found nothing here.
        """
        import fnmatch

        wanted = wanted.rstrip("/")
        paths = {row["moref"]: row["path"] for rows in ROWS.values() for row in rows}
        if any(ch in wanted for ch in "*?["):
            return [ref for ref, path in paths.items() if fnmatch.fnmatchcase(path, wanted)]
        return [ref for ref, path in paths.items() if path == wanted]

    def retrying(self, call):
        """Reads cannot fail from expiry here, so this is just the call."""
        return call()

    def collect_for(self, objs, _props) -> dict[str, dict]:
        """The scoped collector: hardware for exactly these objects, in one call.

        These rows carry no managed objects — deliberately, because giving them one that is
        not a real ``vim.VirtualMachine`` makes every page that reaches through it fail in a
        new way. So a caller with nothing to hand gets everything the fixture knows, and the
        page picks out the VMs it asked about by moref exactly as it does for real.
        """
        # The fixture obeys the same rule the real session does, or it cannot be used to
        # test that rule: a first paint inside `inventory.cache_only()` gets nothing here
        # either. This is what `test_the_first_paint_of_a_detail_page_touches_no_wire`
        # watches, and the demo answering when a vCenter would not is the fixture proving
        # a property the app does not have.
        from . import inventory

        if inventory.only_cached():
            return {}

        morefs = [obj._moId for obj in objs] or list(DEVICES)
        wanted = tuple(_props or ("config.hardware.device",))
        rows = {row["moref"]: row for group in ROWS.values() for row in group}
        answer: dict[str, dict] = {}
        for moref in morefs:
            row = rows.get(moref, {})
            # Whatever was asked for, from the row that has it — a caller that wants names
            # and power states used to be handed hardware and fall back to "?" for every
            # object, which is a fixture answering a question it was not asked.
            found = {prop: row[prop] for prop in wanted if prop in row}
            if "name" in wanted and "name" in row:
                found["name"] = row["name"]
            if "config.hardware.device" in wanted or not found:
                found.setdefault("config.hardware.device", DEVICES.get(moref, []))
            answer[moref] = found
        return answer

    def invalidate(self, tag: str | None = None) -> None:
        return None

    def path(self, ref: str) -> str:
        for rows in ROWS.values():
            for row in rows:
                if row["moref"] == ref:
                    return row["path"]
        return ""

    def paths(self) -> dict[str, str]:
        return {r["moref"]: r["path"] for rows in ROWS.values() for r in rows}

    def children(self, ref: str) -> list[str]:
        return []

    def datacenter_name(self) -> str:
        """This session's own datacenter, never whichever estate was loaded most recently.

        Read from the rows rather than from a module-level name. The name *was* module
        level, and the second estate to load renamed the first one's under every session
        that already held it.
        """
        recorded = estate_rows(self.env.name)
        if recorded and recorded.get("dc"):
            return recorded["dc"][0]["name"]
        # An environment with no recording gets a renumbered copy of the primary, and
        # `_rows_for` renames its datacenter to match. Same rule, same answer.
        return f"{self.env.name}-dc01" if self._offset else DC

    def alarms(self) -> list:
        return list(ALARMS)

    def tasks(self) -> list:
        return list(TASKS)

# Alarms and tasks for the fixture session: enough shape to catch a layout regression in
# both panes — every severity, and a task in each state including one that failed.


def _alarm(name, severity, entity, entity_type, minutes, acked_by="", entity_ref=None):
    return Alarm(
        name=name, severity=severity, entity=entity, entity_type=entity_type,
        entity_ref=entity_ref,
        time=_NOW - timedelta(minutes=minutes),
        acknowledged=bool(acked_by), acknowledged_by=acked_by,
        key=f"alarm-{name}-{entity}",
    )


ALARMS = [
    _alarm("Host connection and power state", "critical", "esxi13.zcli-qa.zpod.io", "HostSystem", 4),
    _alarm("Datastore usage on disk", "warning", "NFS-01", "Datastore", 37),
    _alarm("Virtual machine memory usage", "warning", "vcfops", "VirtualMachine", 96,
           acked_by=ACCOUNT),
    _alarm("Host hardware sensor state", "unknown", "esxi12.zcli-qa.zpod.io", "HostSystem", 210),
    # On the vCenter itself, not on anything inside it. The fixture had none, which is why
    # nothing noticed that a vCenter-level alarm appeared in the Alarms view and on no page
    # — certificate expiry is the real one, and it is the kind nobody sees coming.
    # Named as the API names it, not as the client displays it: a real vCenter answers
    # "Datacenters" here, and a fixture that said the hostname made a test pass on a match
    # that never fires against a real one.
    # A provider vCenter's hostname, which is what fixed column widths keep losing:
    # 26 characters against a guessed 21. The fixture's own name is short enough to hide
    # the problem, which is why it did.
    _alarm("Certificate Status", "critical", "vcsa.zpod-dc01.example", "Folder", 18,
           entity_ref=ROOT_FOLDER),
]


def _entity_of(tag: str, target: str) -> str:
    """The moref of the fixture object a task is running on.

    Looked up rather than written down, so a task cannot name an object this fixture does
    not have. It used to: every task here named something invented, which read fine in the
    Tasks pane — that column is text — and meant the explorer's marker had nothing to match
    on but the name. The tag matters because `zbox-13.6` is deliberately two objects here.
    """
    for row in ROWS.get(tag, []):
        if row["name"] == target:
            return row["moref"]
    raise AssertionError(f"the fixture has no {tag} called {target!r} for a task to run on")


def _task(name, target, state, progress, minutes, user=ACCOUNT, error="",
          tag="vm"):
    started = _NOW - timedelta(minutes=minutes)
    # A task that has not finished is measured against now, and this fixture's now is
    # frozen — the same reason every other timestamp here is. Without it the duration of a
    # running task grows by a day every day and no screenshot is ever the same twice.
    live = state in ("running", "queued")
    return RunningTask(
        name=name, target=target, state=state, progress=progress, user=user,
        entity=_entity_of(tag, target),
        queued=started, started=started,
        completed=None if live else started + timedelta(seconds=40),
        error=error,
        now=_NOW if live else None,
    )


# Every task runs on something this fixture actually has, and carries that object's moref.
# The first two are the pair worth having: `zbox-13.6` is a template *and* a VM here, and a
# clone's task belongs to the source it is reading. Matched on the name, both rows would
# carry the spinner — which is the fault `RunningTask.entity` exists to prevent, now
# reproducible from the fixture rather than only from a hand-built test.
TASKS = [
    _task("cloneVM", "zbox-13.6", "running", 62, 2, tag="tpl"),
    _task("importVApp", "zbox-lab", "running", 8, 14, tag="va"),
    _task("createSnapshot", "zbox-35", "queued", 0, 1),
    _task("powerOn", "zbox-36", "success", 100, 3),
    _task("relocateVM", "zbox-03", "error", 0, 9, error="insufficient disk space"),
    # The two rows that share a name: a task on one of them has to be told from a task on
    # the other by its moref, which is the case the explorer's marker got wrong.
    _task("reconfigVM", "zbox-duplicate", "running", 45, 14, user="system"),
]
