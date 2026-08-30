"""Switches: the distributed ones vCenter holds, and the standard ones each host does.

A portgroup hangs off a switch, and until now this tool had the switch as a *string* in a
column. The distributed one at least had an object — with three facts on its page, none of
them the ones anybody opens a switch for — and the standard one had nothing at all, because
vCenter has no managed object for it: a standard vSwitch lives in one host's network config
and exists as many times as there are hosts.

So both are objects here, and they are deliberately not the same object:

* **A distributed switch** is one thing across every host that joins it. Its version is a
  fact about the switch, it can be *upgraded*, and the settings an operator reads — MTU,
  discovery protocol, network I/O control, health checks — are set once and apply
  everywhere. Its page answers "what is this switch, and is it current".
* **A standard vSwitch** is per host, has no version, cannot be upgraded, and its settings
  — security policy, teaming, uplinks — are that host's alone. Two hosts can disagree, and
  the disagreement is the bug. Its page answers "what does *this host* do".

The rows for the standard ones are synthesised, the way `inventory.vcenter_row` synthesises
the vCenter: one collector call for every host's network config, and a row per host and
switch. Their moref is `vss-<host moref>-<name>`, which is not a managed object reference
and never reaches vCenter — it is an identifier for the row, so a page can be opened and a
portgroup can point at its parent.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pyVmomi import vim

from .log import mod

log = mod("switches")

# What a synthetic switch row's moref starts with. Anything reading a moref off a row and
# handing it to vCenter must not meet one of these, which is what the prefix is for.
VSS = "vss-"


def vswitch_moref(host_moref: str, name: str) -> str:
    return f"{VSS}{host_moref}-{name}"


def is_synthetic(moref: str) -> bool:
    return str(moref).startswith(VSS)


# ── standard switches ────────────────────────────────────────────────────────


@dataclass
class Uplink:
    device: str
    speed_mb: int | None = None
    mac: str = ""


@dataclass
class StandardSwitch:
    """One host's copy of one standard vSwitch."""

    name: str
    host: str
    host_moref: str
    mtu: int | None = None
    ports: int = 0
    ports_free: int | None = None
    uplinks: list[Uplink] = field(default_factory=list)
    portgroups: list[tuple[str, str]] = field(default_factory=list)   # (name, vlan)
    security: dict[str, bool | None] = field(default_factory=dict)
    teaming: dict[str, object] = field(default_factory=dict)
    shaping: dict[str, object] = field(default_factory=dict)

    @property
    def moref(self) -> str:
        return vswitch_moref(self.host_moref, self.name)


def _vlan_text(vlan_id) -> str:
    from . import theme

    if vlan_id in (None, ""):
        return theme.DASH
    if vlan_id == 0:
        return "untagged"
    if vlan_id == 4095:
        return "trunk"
    return str(vlan_id)


def _security(policy) -> dict[str, bool | None]:
    security = getattr(policy, "security", None)
    return {
        "promiscuous": getattr(security, "allowPromiscuous", None),
        "mac_changes": getattr(security, "macChanges", None),
        "forged_transmits": getattr(security, "forgedTransmits", None),
    }


def _teaming(policy) -> dict[str, object]:
    teaming = getattr(policy, "nicTeaming", None)
    failure = getattr(teaming, "failureCriteria", None)
    order = getattr(teaming, "nicOrder", None)
    return {
        "policy": getattr(teaming, "policy", None),
        "failback": (None if getattr(teaming, "rollingOrder", None) is None
                     else not teaming.rollingOrder),
        "notify_switches": getattr(teaming, "notifySwitches", None),
        "check_beacon": getattr(failure, "checkBeacon", None),
        "active": list(getattr(order, "activeNic", None) or []),
        "standby": list(getattr(order, "standbyNic", None) or []),
    }


def _shaping(policy) -> dict[str, object]:
    shaping = getattr(policy, "shapingPolicy", None)
    if shaping is None or not getattr(shaping, "enabled", False):
        return {"enabled": False}
    return {
        "enabled": True,
        "average_kbit": getattr(shaping, "averageBandwidth", 0) // 1000,
        "peak_kbit": getattr(shaping, "peakBandwidth", 0) // 1000,
        "burst_kb": getattr(shaping, "burstSize", 0) // 1024,
    }


def _short(key: str) -> str:
    """`key-vim.host.PhysicalNic-vmnic0` → `vmnic0`."""
    return str(key).rsplit("-", 1)[-1]


def standard_switches(session) -> list[StandardSwitch]:
    """Every standard vSwitch on every host, one entry per host and switch.

    One collector call for all of them — the same batching `_standard_portgroups` uses —
    because a per-host read is what makes a network view slow on an estate with fifty
    hosts, and this is asked for on every listing.
    """
    try:
        hosts = session.collect(vim.HostSystem, ("name", "config.network"))
    except Exception as exc:  # noqa: BLE001 - an account without host config still lists
        log.debug(f"standard switches unavailable: {exc}")
        return []

    found: list[StandardSwitch] = []
    for host in hosts:
        network = host.get("config.network")
        if network is None:
            continue
        speeds = {nic.device: (nic.linkSpeed.speedMb if nic.linkSpeed else None,
                               nic.mac or "")
                  for nic in (network.pnic or [])}
        groups: dict[str, list[tuple[str, str]]] = {}
        for portgroup in network.portgroup or []:
            spec = getattr(portgroup, "spec", None)
            if spec is None:
                continue
            groups.setdefault(spec.vswitchName or "", []).append(
                (spec.name, _vlan_text(getattr(spec, "vlanId", None))))

        for switch in network.vswitch or []:
            policy = getattr(getattr(switch, "spec", None), "policy", None)
            found.append(StandardSwitch(
                name=switch.name,
                host=host.get("name", "?"),
                host_moref=host.get("moref", ""),
                mtu=getattr(switch, "mtu", None),
                ports=getattr(switch, "numPorts", 0) or 0,
                ports_free=getattr(switch, "numPortsAvailable", None),
                uplinks=[Uplink(device=_short(pnic), speed_mb=speeds.get(_short(pnic), (None, ""))[0],
                                mac=speeds.get(_short(pnic), (None, ""))[1])
                         for pnic in (switch.pnic or [])],
                portgroups=sorted(groups.get(switch.name, [])),
                security=_security(policy),
                teaming=_teaming(policy),
                shaping=_shaping(policy),
            ))
    return found


def rows(session) -> list[dict]:
    """The synthetic rows the `vss` object type lists.

    A row per host and switch, because that is what a standard vSwitch *is*. The two hosts
    running `vSwitch0` are running two switches that happen to share a name, and a view
    that merges them is a view that cannot show the case where they disagree.
    """
    out: list[dict] = []
    for switch in standard_switches(session):
        out.append({
            "moref": switch.moref,
            "name": switch.name,
            # The host's own path with the switch on the end. A standard vSwitch has no
            # inventory path of its own — this says where it is in the only terms vSphere
            # has for it, and it is what `ls` and the explorer show.
            "path": f"{session.path(switch.host_moref)}/{switch.name}",
            "tag": "vss",
            "obj": None,
            # The network view lists switches beside the portgroups on them, through the
            # portgroup's own columns: without this the TYPE column asked a switch what
            # kind of portgroup it was and answered `std`.
            "_kind": "vss",
            "_host": switch.host,
            "_host_moref": switch.host_moref,
            "_mtu": switch.mtu,
            "_ports": switch.ports,
            "_ports_free": switch.ports_free,
            "_uplinks": [uplink.device for uplink in switch.uplinks],
            "_portgroups": [name for name, _vlan in switch.portgroups],
            "_detail": switch,
        })
    return sorted(out, key=lambda row: (row["_host"], row["name"]))


# ── distributed switches ─────────────────────────────────────────────────────


@dataclass
class VdsDetail:
    """Everything a distributed switch's page shows, read in one fetch of `config`."""

    name: str
    version: str = ""
    product: str = ""
    vendor: str = ""
    build: str = ""
    newest: str = ""
    uuid: str = ""
    created: object = None
    status: str = ""
    mtu: int | None = None
    ports: int = 0
    uplinks: list[str] = field(default_factory=list)
    discovery: str = ""
    discovery_operation: str = ""
    nioc: bool | None = None
    nioc_version: str = ""
    health: list[tuple[str, bool, int]] = field(default_factory=list)
    hosts: list[tuple[str, str, list[str]]] = field(default_factory=list)
    portgroups: list[tuple[str, str, str, int]] = field(default_factory=list)
    contact: str = ""
    description: str = ""

    @property
    def upgradable(self) -> bool:
        """Whether vCenter offers a version newer than the one the switch is on."""
        return bool(self.newest and _version_key(self.newest) > _version_key(self.version))


def _version_key(version: str) -> tuple[int, ...]:
    parts = []
    for piece in str(version or "").split("."):
        digits = "".join(ch for ch in piece if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def newest_version(session) -> str:
    """The highest distributed-switch version this vCenter offers.

    `QueryAvailableDvsSpec(recommended=True)` is the same list the client's *New
    Distributed Switch* wizard offers, newest last. Comparing the switch's own version with
    the top of it is exactly the question "is an upgrade available", answered by the thing
    that would perform it — rather than by a table of versions written into this tool that
    would be wrong the next time vSphere ships one.

    A vCenter that will not answer is not an error: the page simply does not claim an
    upgrade is available.
    """
    try:
        manager = session.content.dvSwitchManager
        specs = manager.QueryAvailableDvsSpec(recommended=True) or []
    except Exception as exc:  # noqa: BLE001 - the page works without it
        log.debug(f"available switch versions unavailable: {exc}")
        return ""
    versions = [str(getattr(spec, "version", "") or "") for spec in specs]
    return max(versions, key=_version_key, default="")


def _health(config) -> list[tuple[str, bool, int]]:
    named = {
        "VlanMtuHealthCheckConfig": "vlan/mtu",
        "TeamingHealthCheckConfig": "teaming",
    }
    out = []
    for check in getattr(config, "healthCheckConfig", None) or []:
        label = named.get(type(check).__name__.rsplit(".", 1)[-1],
                          type(check).__name__.rsplit(".", 1)[-1])
        out.append((label, bool(getattr(check, "enable", False)),
                    int(getattr(check, "interval", 0) or 0)))
    return out


def vds_detail(session, row: dict) -> VdsDetail:
    """One distributed switch, read off the object rather than the row.

    Everything here is on `config`, which is a single fetch — so a page costs one round
    trip and a listing costs none, which is why the *list* columns come from the row's
    collected properties and this does not.
    """
    detail = VdsDetail(name=row.get("name", "?"))
    switch = row.get("obj")
    # The row's own `config`, because the listing collects it: the page costs no fetch at
    # all where the row came from a collector, and the fixture — whose rows carry a
    # recorded `config` and whose `obj` is a bare reference — answers the same way a
    # vCenter does.
    config = row.get("config") or getattr(switch, "config", None)
    if config is None:
        return detail
    product = getattr(config, "productInfo", None)
    detail.version = getattr(product, "version", "") or ""
    detail.product = getattr(product, "name", "") or ""
    detail.vendor = getattr(product, "vendor", "") or ""
    detail.build = str(getattr(product, "build", "") or "")
    detail.newest = newest_version(session)
    detail.uuid = getattr(config, "uuid", "") or ""
    detail.created = getattr(config, "createTime", None)
    detail.status = str(row.get("overallStatus")
                        or getattr(switch, "overallStatus", "") or "")
    detail.mtu = getattr(config, "maxMtu", None)
    detail.ports = int(row.get("summary.numPorts")
                       or getattr(getattr(switch, "summary", None), "numPorts", 0) or 0)
    detail.uplinks = sorted(
        getattr(getattr(config, "uplinkPortPolicy", None), "uplinkPortName", None) or [])
    discovery = getattr(config, "linkDiscoveryProtocolConfig", None)
    detail.discovery = str(getattr(discovery, "protocol", "") or "")
    detail.discovery_operation = str(getattr(discovery, "operation", "") or "")
    detail.nioc = getattr(config, "networkResourceManagementEnabled", None)
    detail.nioc_version = str(getattr(config, "networkResourceControlVersion", "") or "")
    detail.health = _health(config)
    detail.contact = str(getattr(getattr(config, "contact", None), "contact", "") or "")
    detail.description = str(getattr(config, "description", "") or "")

    for member in getattr(config, "host", None) or []:
        host = getattr(getattr(member, "config", None), "host", None)
        backing = getattr(getattr(member, "config", None), "backing", None)
        pnics = [str(getattr(spec, "pnicDevice", "") or "")
                 for spec in (getattr(backing, "pnicSpec", None) or [])]
        detail.hosts.append((getattr(host, "name", "?") if host else "?",
                             str(getattr(member, "status", "") or ""), pnics))
    detail.hosts.sort()
    return detail


def portgroups_of(session, row: dict) -> list[dict]:
    """The portgroup *rows* on a switch, sorted by name.

    Rows rather than tuples, because what a page draws for a VLAN — the word `untagged`,
    the colour a trunk gets — is decided by `objects.pg_vlan` and `objects.pg_vlan_style`,
    and a tuple of strings would be a second place that decides it differently.

    Read from the inventory rather than off the switch: the rows are already collected and
    an uplink portgroup is already marked. Works for both kinds of switch — see
    `portgroup_children` for how a standard one is matched.
    """
    from . import inventory

    found = portgroup_children(row, inventory.rows_for(session, "pg"))
    return sorted(found, key=lambda item: item.get("name", "").lower())


def portgroup_children(switch: dict, pg_rows: list[dict]) -> list[dict]:
    """The portgroups drawn under one switch row — the one matcher every tree shares.

    A distributed portgroup is matched by its `_switch_ref`. A standard one is matched by
    switch **name and host**: a standard switch exists once per host, vSphere folds the
    per-host copies of a portgroup into one object carrying the hosts it is on, and
    `_switch_ref` names only one of them — the first, whichever `objects.first_switch`
    happened to pick. Matching on that alone drew a portgroup on three hosts under only the
    first; matching on name-and-host draws it under every host's copy of the switch it is
    actually on, which is what the host count says and what `network list --tree`, `ls
    --tree` and the TUI's network lens all need to agree on.
    """
    if switch.get("tag") == "vss":
        host = switch.get("_host_moref")
        return [pg for pg in pg_rows
                if pg.get("_kind") == "std"
                and pg.get("_switch") == switch.get("name")
                and host in {getattr(h, "_moId", h) for h in (pg.get("host") or [])}]
    ref = switch.get("moref", "")
    return [pg for pg in pg_rows if pg.get("_switch_ref") == ref]


__all__ = ["VdsDetail", "StandardSwitch", "Uplink", "VSS", "vds_detail", "is_synthetic",
           "newest_version", "portgroup_children", "portgroups_of", "rows",
           "standard_switches", "vswitch_moref"]
