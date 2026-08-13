"""Deep host detail: physical NICs, VMkernel ports, switches and storage.

Kept out of the host *list* deliberately. Listing hosts must stay one batched call, but
opening one host is a single object, so fetching its full configuration here costs one call
and lets the detail screen show what vCenter's networking view shows.

Most of the work is normalising vSphere's shapes: uplinks arrive as
``key-vim.host.PhysicalNic-vmnic0``, services as
``management.key-vim.host.VirtualNic-vmk0``, and a VMkernel port on a distributed switch
reports an empty ``portgroup`` with the real value hidden in a port binding.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pyVmomi import vim

from . import telemetry

GB = 1024**3


@dataclass
class Pnic:
    """One physical NIC, with the two versions a firmware bug report starts from."""

    device: str
    mac: str
    speed_mb: int | None
    driver: str
    uplink_for: str = ""  # which switch uses it, filled in below
    driver_version: str = ""
    firmware: str = ""

    @property
    def speed(self) -> str:
        if not self.speed_mb:
            return "down"
        return f"{self.speed_mb // 1000} Gb" if self.speed_mb >= 1000 else f"{self.speed_mb} Mb"


@dataclass
class Vmknic:
    device: str
    address: str
    prefix: str
    mac: str
    mtu: int
    dhcp: bool
    portgroup: str = ""
    switch: str = ""
    services: list[str] = field(default_factory=list)


@dataclass
class Portgroup:
    name: str
    vlan: str
    kind: str  # "std" or "dvpg"


@dataclass
class Switch:
    name: str
    kind: str  # "standard" or "distributed"
    mtu: int | None
    uplinks: list[Pnic] = field(default_factory=list)
    portgroups: list[Portgroup] = field(default_factory=list)


@dataclass
class Lun:
    name: str
    display: str
    gb: float
    ssd: bool | None
    # What the drive actually is, and what it hangs off. The display name is
    # "Local NVMe Disk (eui.3634…)" — the half in brackets repeats the identifier this row
    # is already labelled with, and the half outside it is three words for what `ssd`,
    # `local` and the adapter say precisely.
    vendor: str = ""
    model: str = ""
    local: bool | None = None
    adapter: str = ""
    # The drive's own firmware, which the API calls `revision`. It is what a vendor asks
    # for first when a disk starts logging errors.
    firmware: str = ""
    # What is *on* the device: `vsan`, `vsan cache`, `vmfs6`. Twenty-six rows of identical
    # NVMe drives say nothing about which are claimed and by what, and that is the first
    # thing anybody wants from a storage section — a disk with no tag is a disk with
    # nothing on it, which is equally worth seeing.
    tags: tuple[str, ...] = ()


@dataclass
class Hba:
    device: str
    model: str
    status: str
    driver: str = ""
    # `nvme`, `sata`, `iscsi`, `fc`. An adapter carries no driver *version* — that is not
    # in the API at all, only the driver's name — so the protocol is what this column can
    # honestly add.
    protocol: str = ""
    # How many devices are behind it. The two sections were a list of adapters and a list
    # of disks with nothing joining them, and "which controller is that disk on" is the
    # question a storage section exists to answer.
    devices: int = 0


@dataclass
class HostDetail:
    pnics: list[Pnic] = field(default_factory=list)
    vmknics: list[Vmknic] = field(default_factory=list)
    switches: list[Switch] = field(default_factory=list)
    hbas: list[Hba] = field(default_factory=list)
    luns: list[Lun] = field(default_factory=list)


def _device_claims(config) -> dict[str, list[str]]:
    """Device canonical name -> what is on it: `vsan`, `vsan cache`, `vmfs6`.

    Both answers are already on the host config this page fetched, so this costs nothing:
    the filesystem list names the device each volume extends onto, and the vSAN config
    names the cache and capacity disks of every disk group. Neither is on the device
    itself — a LUN does not say what claimed it, which is why an operator otherwise reads
    twenty-six identical NVMe rows and cannot tell which are in use.
    """
    claims: dict[str, list[str]] = {}

    def add(device: str, tag: str) -> None:
        if not device:
            return
        seen = claims.setdefault(device, [])
        if tag not in seen:
            seen.append(tag)

    volumes = getattr(getattr(config, "fileSystemVolume", None), "mountInfo", None) or []
    for mount in volumes:
        volume = getattr(mount, "volume", None)
        extents = getattr(volume, "extent", None) or []
        if not extents:
            # NFS and the boot bank's vfat volumes extend onto no device — nothing to tag.
            continue
        # `type` is the honest field here and the class name is not: a VMFS-L volume —
        # ESXi's own system partition, named OSDATA-… — is a `VmfsVolume` reporting
        # `OTHER`, and calling it `vmfs6` beside a real datastore would put an operator
        # off looking for the datastore that is not there.
        kind = (getattr(volume, "type", "") or "").upper()
        version = getattr(volume, "majorVersion", None)
        if isinstance(volume, vim.host.VmfsVolume):
            tag = f"vmfs{version}" if kind == "VMFS" else "vmfs-l"
        else:
            tag = (kind or type(volume).__name__.replace("Volume", "")).lower()
        for extent in extents:
            add(getattr(extent, "diskName", ""), tag)

    vsan = getattr(getattr(config, "vsanHostConfig", None), "storageInfo", None)
    for group in (getattr(vsan, "diskMapping", None) or []):
        # The cache disk is named apart from the capacity ones: in a disk group they are
        # the two different jobs, and losing the cache loses the group.
        add(getattr(getattr(group, "ssd", None), "canonicalName", ""), "vsan cache")
        for disk in (getattr(group, "nonSsd", None) or []):
            add(getattr(disk, "canonicalName", ""), "vsan")
    return claims


def _short_key(value: str) -> str:
    """``key-vim.host.PhysicalNic-vmnic0`` -> ``vmnic0``."""
    return value.rsplit("-", 1)[-1] if value else ""


def _trunk(vlan: str) -> str:
    """A full range is a trunk; saying so is clearer than printing 0-4094."""
    return "trunk" if vlan in ("0-4094", "1-4094") else f"vlan {vlan}" if vlan.isdigit() else vlan


def _vlan_text(spec) -> str:
    """Standard portgroups use a bare id; 4095 means trunk."""
    vlan = getattr(spec, "vlanId", None)
    if vlan is None:
        return "—"
    if vlan == 4095:
        return "trunk"
    return f"vlan {vlan}"


def gather(session, host) -> HostDetail:
    """Read one host's full configuration. One object, one round trip."""
    detail = HostDetail()
    # Named for what it costs. `host.config` reads as an attribute and is a full round
    # trip returning the entire HostConfigInfo — every property of it, whether this page
    # draws it or not.
    with telemetry.span("hostinfo.host.config"):
        config = host.config
    if config is None:
        return detail

    network = config.network
    by_device: dict[str, Pnic] = {}

    for pnic in network.pnic or []:
        entry = Pnic(
            device=pnic.device,
            mac=pnic.mac or "—",
            speed_mb=pnic.linkSpeed.speedMb if pnic.linkSpeed else None,
            driver=pnic.driver or "—",
            # The pair every NIC firmware advisory is written against, and the pair nobody
            # can produce without an ssh session — they are on the object already.
            driver_version=(getattr(pnic, "driverVersion", "") or "").strip(),
            firmware=(getattr(pnic, "firmwareVersion", "") or "").strip(),
        )
        detail.pnics.append(entry)
        by_device[pnic.device] = entry

    # Which VMkernel port serves which service (management, vMotion, vSAN…).
    services: dict[str, list[str]] = {}
    manager = getattr(config, "virtualNicManagerInfo", None)
    for net_config in (getattr(manager, "netConfig", None) or []):
        for selected in net_config.selectedVnic or []:
            services.setdefault(_short_key(selected), []).append(net_config.nicType)

    # Distributed portgroup keys resolve through the cached network rows, so no extra call.
    dvpg_names: dict[str, str] = {}
    dvpg_vlans: dict[str, str] = {}
    dvpg_switch: dict[str, str] = {}
    uplink_keys: set[str] = set()
    try:
        from . import inventory

        # Every value here comes from the row. It used to come from the managed object —
        # `obj.key`, then `obj.config.distributedVirtualSwitch`, then that switch's
        # `.config.uplinkPortgroup` — and pyVmomi fetches a property lazily, so each of
        # those reads as an attribute and costs a round trip. Three per portgroup, on a
        # vCenter with thirty-three of them, was 3.4 of the 5.7 seconds a host page took.
        # The collector already crosses the wire for all of it in one call.
        for row in inventory.rows_for(session, "pg"):
            key = row.get("_key")
            if not key:
                continue
            dvpg_names[key] = row.get("name", "")
            dvpg_vlans[key] = _trunk(row.get("_vlan", "—"))
            dvpg_switch[key] = row.get("_switch", "")
            # The uplink portgroup carries the uplinks and is hidden in vCenter's own
            # topology view; showing it among tenant networks is misleading. The switch
            # was being asked which of its portgroups are uplinks; the portgroup already
            # knows, in `config.uplink`, which the same batch collects.
            if row.get("_uplink"):
                uplink_keys.add(key)
    except Exception:  # noqa: BLE001 - names are a nicety; keys still render
        pass

    for vnic in network.vnic or []:
        spec = vnic.spec
        ip = spec.ip
        port = getattr(spec, "distributedVirtualPort", None)
        key = getattr(port, "portgroupKey", None) if port else None
        detail.vmknics.append(
            Vmknic(
                device=vnic.device,
                address=ip.ipAddress or "—",
                prefix=ip.subnetMask or "",
                mac=spec.mac or "—",
                mtu=spec.mtu or 1500,
                dhcp=bool(ip.dhcp),
                # A VMkernel port on a DVS reports an empty `portgroup`; the real one is in
                # the port binding, which is why both are checked.
                portgroup=vnic.portgroup or dvpg_names.get(key or "", key or "—"),
                switch=dvpg_switch.get(key or "", ""),
                services=sorted(services.get(vnic.device, [])),
            )
        )

    # Standard switches and their portgroups.
    std_portgroups: dict[str, list[Portgroup]] = {}
    for portgroup in network.portgroup or []:
        spec = portgroup.spec
        std_portgroups.setdefault(spec.vswitchName or "", []).append(
            Portgroup(name=spec.name, vlan=_vlan_text(spec), kind="std")
        )

    for switch in network.vswitch or []:
        uplinks = [by_device[_short_key(p)] for p in (switch.pnic or []) if _short_key(p) in by_device]
        for uplink in uplinks:
            uplink.uplink_for = switch.name
        detail.switches.append(
            Switch(
                name=switch.name,
                kind="standard",
                mtu=switch.mtu,
                uplinks=uplinks,
                portgroups=sorted(std_portgroups.get(switch.name, []), key=lambda p: p.name),
            )
        )

    # Distributed switches, as this host sees them.
    for proxy in network.proxySwitch or []:
        uplinks = [by_device[_short_key(p)] for p in (proxy.pnic or []) if _short_key(p) in by_device]
        for uplink in uplinks:
            uplink.uplink_for = proxy.dvsName
        portgroups = [
            Portgroup(name=name, vlan=dvpg_vlans.get(key, "—"), kind="dvpg")
            for key, name in dvpg_names.items()
            if dvpg_switch.get(key) == proxy.dvsName and key not in uplink_keys
        ]
        detail.switches.append(
            Switch(
                name=proxy.dvsName,
                kind="distributed",
                mtu=proxy.mtu,
                uplinks=uplinks,
                portgroups=sorted(portgroups, key=lambda p: p.name),
            )
        )

    claims = _device_claims(config)

    storage = config.storageDevice
    if storage is not None:
        # Which adapter each device hangs off, from the topology vCenter already returned
        # with the rest of the storage config. No extra call, and it is the only place the
        # relation exists — a LUN does not name its adapter, the adapter lists its LUNs.
        adapter_of: dict[str, str] = {}
        behind: dict[str, int] = {}
        topology = getattr(storage, "scsiTopology", None)
        for entry in (getattr(topology, "adapter", None) or []):
            # `key-vim.host.PcieHba-vmhba11` -> `vmhba11`
            name = (entry.adapter or "").rsplit("-", 1)[-1]
            for target in (entry.target or []):
                for lun in (target.lun or []):
                    adapter_of[lun.scsiLun] = name
                    behind[name] = behind.get(name, 0) + 1

        for hba in storage.hostBusAdapter or []:
            detail.hbas.append(
                Hba(device=hba.device, model=(hba.model or "").strip(),
                    status=getattr(hba, "status", "") or "—",
                    driver=(getattr(hba, "driver", "") or "").strip(),
                    protocol=(getattr(hba, "storageProtocol", "") or "").strip(),
                    devices=behind.get(hba.device, 0))
            )
        for lun in storage.scsiLun or []:
            capacity = getattr(lun, "capacity", None)
            gb = (capacity.block * capacity.blockSize / GB) if capacity else 0.0
            detail.luns.append(
                Lun(
                    name=(lun.deviceName or "").rsplit("/", 1)[-1],
                    display=(lun.displayName or "").strip(),
                    gb=gb,
                    ssd=getattr(lun, "ssd", None),
                    # The model arrives space-padded to a fixed width, because it comes
                    # off the drive's own inquiry response.
                    vendor=(getattr(lun, "vendor", "") or "").strip(),
                    model=(getattr(lun, "model", "") or "").strip(),
                    local=getattr(lun, "localDisk", None),
                    adapter=adapter_of.get(lun.key, ""),
                    tags=tuple(claims.get(lun.canonicalName or lun.deviceName or "", ())),
                    firmware=(getattr(lun, "revision", "") or "").strip(),
                )
            )

    return detail


def topology(switches: list[Switch]) -> list[tuple[str, str]]:
    """Render the switch topology as (text, style-hint) lines.

    The shape vCenter's networking view conveys, in text::

        [DSwitch] distributed · mtu 1700
          VM Network   vlan 0  ──┐
          zpod-mgmt    vlan 10 ──┼── vmnic0  10 Gb
          zpod-trunk   trunk   ──┘   vmnic1  10 Gb

    Portgroups fan in on the left, the switch is the junction, uplinks leave on the right.
    """
    lines: list[tuple[str, str]] = []

    for switch in switches:
        header = f"[{switch.name}] {switch.kind}"
        if switch.mtu:
            header += f" · mtu {switch.mtu}"
        lines.append((header, "head"))

        groups = switch.portgroups
        uplinks = switch.uplinks

        if not groups and not uplinks:
            lines.append(("  (nothing attached on this host)", "muted"))
            lines.append(("", "line"))
            continue

        name_width = max([len(p.name) for p in groups] + [12])
        vlan_width = max([len(p.vlan) for p in groups] + [6])
        # The trunk leaves from the middle of the bracket, so it reads as one bus rather
        # than as a line attached to one particular portgroup.
        junction = (len(groups) - 1) // 2

        # Uplinks branch from the junction row, not from the top: the trunk has to appear
        # to leave the bus at the point the portgroups fan into it.
        rows = max(len(groups), junction + len(uplinks))

        for index in range(rows):
            if index < len(groups):
                group = groups[index]
                left = f"  {group.name:<{name_width}}  {group.vlan:<{vlan_width}}"
                if len(groups) == 1:
                    joint = "──"
                elif index == junction:
                    joint = "─┤"
                elif index == 0:
                    joint = "─┐"
                elif index == len(groups) - 1:
                    joint = "─┘"
                else:
                    joint = " │"
            else:
                left = " " * (2 + name_width + 2 + vlan_width)
                # The bracket continues past the last portgroup while uplinks remain.
                joint = " │" if index < len(groups) else "  "

            uplink_row = index - junction
            if 0 <= uplink_row < len(uplinks):
                uplink = uplinks[uplink_row]
                if len(uplinks) == 1:
                    stem = "───"
                elif uplink_row == 0:
                    stem = "──┬"
                elif uplink_row == len(uplinks) - 1:
                    stem = "  └"
                else:
                    stem = "  ├"
                right = f"{stem} {uplink.device}  {uplink.speed}"
            else:
                right = ""

            lines.append((f"{left} {joint}{right}".rstrip(), "line"))

        if not uplinks:
            lines.append(("  (no uplinks on this host)", "muted"))
        lines.append(("", "line"))

    return lines


# ── evacuation ───────────────────────────────────────────────────────────────


@dataclass
class Evacuation:
    """What entering maintenance mode on this host would involve."""

    running: int = 0
    stopped: int = 0
    memory_needed: int = 0  # MB, the running VMs' configured memory
    memory_free: int = 0  # MB, on the rest of the cluster
    peers: int = 0
    blocked: list = field(default_factory=list)  # (vm name, why it cannot move)

    @property
    def fits(self) -> bool:
        return self.memory_free >= self.memory_needed


def evacuation(session, host: dict) -> Evacuation:
    """A pre-flight for maintenance mode, from properties already collected.

    vCenter will tell you a VM cannot be migrated at the moment it fails to migrate it,
    with the host half evacuated and DRS retrying. The three reasons that account for
    almost all of it are knowable in advance: a CD device pinning the VM to this host,
    a disk on storage no other host mounts, and a portgroup no other host has.

    Not a compatibility check — that is vCenter's job and it does it properly. This is the
    list of things you would rather know before you start.
    """
    from . import inventory, ops

    out = Evacuation()
    prefix = ""
    for cluster in inventory.rows_for(session, "cl"):
        if host.get("path", "").startswith(cluster.get("path", "").rstrip("/") + "/"):
            prefix = cluster.get("path", "").rstrip("/") + "/"
            break

    peers = [h for h in inventory.rows_for(session, "h")
             if h["moref"] != host["moref"] and h.get("path", "").startswith(prefix)
             and prefix and not h.get("runtime.inMaintenanceMode")]
    out.peers = len(peers)
    for peer in peers:
        total = (peer.get("summary.hardware.memorySize") or 0) / 1024**2
        used = peer.get("summary.quickStats.overallMemoryUsage") or 0
        out.memory_free += int(max(0, total - used))

    # What the peers can offer, by name: a portgroup or a datastore this host has and
    # they do not is what strands a VM.
    peer_networks = {ref for peer in peers for ref in _refs(peer.get("network"))}
    peer_stores = {ref for peer in peers for ref in _refs(peer.get("datastore"))}

    on_this_host = [vm for vm in inventory.rows_for(session, "vm")
                    if getattr(vm.get("runtime.host"), "_moId", None) == host["moref"]]

    # Device lists for every running VM on the host, in one call. `ops.cdroms(vm)` reads
    # `vm.config.hardware.device`, which pyVmomi fetches lazily — a round trip per VM,
    # 40 ms each, serial, while the page is blank. A host running thirty VMs paid a second
    # and a half for a question the collector answers for all of them at once.
    running = [vm["obj"] for vm in on_this_host
               if vm.get("runtime.powerState") == "poweredOn" and vm.get("obj") is not None]
    devices: dict[str, list] = {}
    if running:
        try:
            with telemetry.span("evacuation.devices") as here:
                here.items = len(running)
                fetched = session.collect_for(running, ("config.hardware.device",))
            devices = {ref: (row.get("config.hardware.device") or [])
                       for ref, row in fetched.items()}
        except Exception:  # noqa: BLE001 - fall back to per-VM reads rather than no answer
            devices = {}

    for vm in on_this_host:
        if vm.get("runtime.powerState") != "poweredOn":
            out.stopped += 1
            continue
        out.running += 1
        out.memory_needed += vm.get("config.hardware.memoryMB") or 0

        why = _stranded(session, vm, peer_networks, peer_stores, ops,
                        devices.get(vm["moref"]))
        if why:
            out.blocked.append((vm.get("name", "?"), why))
    return out


def _refs(value) -> set:
    if not value:
        return set()
    return {getattr(item, "_moId", None) for item in value} - {None}


def _stranded(session, vm, peer_networks: set, peer_stores: set, ops,
              hardware: list | None = None) -> str:
    """Why this VM could not move, in the fewest words that name the fix.

    `hardware` is the device list if it was collected in the batch above. None means it
    was not — a collector that failed, or a caller that has none — and the device is read
    from the managed object, which is what this always did and costs a round trip.
    """
    obj = vm.get("obj")
    if hardware is not None:
        from pyVmomi import vim as _vim

        cdroms = [d for d in hardware if isinstance(d, _vim.vm.device.VirtualCdrom)]
        for device in cdroms:
            what, connected = ops.cdrom_attachment(device)
            if connected:
                return f"connected {what.rsplit('/', 1)[-1][:28]}"
    elif obj is not None:
        try:
            for device in ops.cdroms(obj):
                what, connected = ops.cdrom_attachment(device)
                if connected:
                    return f"connected {what.rsplit('/', 1)[-1][:28]}"
        except Exception:  # noqa: BLE001 - a device we cannot read is not a blocker
            pass

    stores = _refs(vm.get("datastore"))
    if stores and not stores <= peer_stores:
        missing = stores - peer_stores
        names = _names(session, "ds", missing)
        return f"disks on {names}"

    networks = _refs(vm.get("network"))
    if networks and not networks <= peer_networks:
        names = _names(session, "pg", networks - peer_networks)
        return f"network {names} is not on the other hosts"
    return ""


def _names(session, tag: str, refs: set) -> str:
    from . import inventory

    by_ref = {row["moref"]: row.get("name", "?") for row in inventory.rows_for(session, tag)}
    return ", ".join(sorted(by_ref.get(ref, ref) for ref in refs)[:3])
