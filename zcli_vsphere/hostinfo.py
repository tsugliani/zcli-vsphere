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

GB = 1024**3


@dataclass
class Pnic:
    device: str
    mac: str
    speed_mb: int | None
    driver: str
    uplink_for: str = ""  # which switch uses it, filled in below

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


@dataclass
class Hba:
    device: str
    model: str
    status: str


@dataclass
class HostDetail:
    pnics: list[Pnic] = field(default_factory=list)
    vmknics: list[Vmknic] = field(default_factory=list)
    switches: list[Switch] = field(default_factory=list)
    hbas: list[Hba] = field(default_factory=list)
    luns: list[Lun] = field(default_factory=list)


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

        for row in inventory.rows_for(session, "pg"):
            obj = row["obj"]
            key = getattr(obj, "key", None)
            if not key:
                continue
            dvpg_names[key] = row.get("name", "")
            dvpg_vlans[key] = _trunk(row.get("_vlan", "—"))
            dvpg_switch[key] = row.get("_switch", "")
            # The uplink portgroup carries the uplinks and is hidden in vCenter's own
            # topology view; showing it among tenant networks is misleading.
            switch = getattr(getattr(obj, "config", None), "distributedVirtualSwitch", None)
            for uplink in (getattr(getattr(switch, "config", None), "uplinkPortgroup", None) or []):
                uplink_keys.add(uplink._moId)
            if getattr(obj, "_moId", "") in uplink_keys:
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

    storage = config.storageDevice
    if storage is not None:
        for hba in storage.hostBusAdapter or []:
            detail.hbas.append(
                Hba(device=hba.device, model=(hba.model or "").strip(),
                    status=getattr(hba, "status", "") or "—")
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
