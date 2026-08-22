"""Which objects belong on an object's page — for both surfaces.

The detail page and `… info` answer the same questions about an object, and the first of
them is always *what is in here*: the VMs on a datastore, the pools inside a pool, the
members of a vApp, the VMs in a cluster. That selection is data, not layout, and it was
written twice — which is how the CLI came to show four sections where the page showed
nine, and how the two could have disagreed about which VMs a network carries without
anybody noticing.

Selection lives here; each surface still draws it its own way, because a pane that scrolls
and a terminal that wraps do not want the same columns. Nothing here imports Textual.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass

from rich.text import Text

from . import inventory, ops, theme
from .log import absent as log_absent
from .objects import is_agent


def _spaced(name: str) -> str:
    """`VmToHostAntiAffinityRuleViolation` -> `Vm To Host Anti Affinity Rule Violation`."""
    return re.sub(r"(?<!^)(?=[A-Z])", " ", name)


def address_silence(vm, tools_running: bool) -> tuple[str, str | None]:
    """Why there are no addresses to show, in the terms the operator can act on.

    Three different situations that look identical as a blank line: nobody to ask, nobody
    listening, and nothing to say. The last one is the interesting case — a VM with a
    connected adapter whose guest reports no interface at all is a guest whose networking
    did not come up, and that is worth seeing on the page rather than discovering later.
    """
    if not tools_running:
        return "unknown — VMware Tools is not running", theme.MUTED
    try:
        adapters = list(ops.nics(vm))
    except Exception as exc:  # noqa: BLE001 - the page must not die for a device list
        log_absent("address silence", exc)
        adapters = []
    if not adapters:
        return "none — this VM has no network adapter", theme.MUTED
    if not any(bool(d.connectable and d.connectable.connected) for d in adapters):
        return "none — every adapter is disconnected", theme.ORANGE
    return "none reported by the guest — interface down, or waiting on DHCP", theme.ORANGE


def guest_addresses(guest) -> list[tuple[str, str]]:
    """Every address VMware Tools reports, with the interface it is on.

    Two sources, because guests differ: `ipConfig` carries the prefix length and the
    state, and is what a modern open-vm-tools fills in — but a guest that reports only
    the flat `ipAddress` list had nothing on screen at all, which is the report this
    exists for. The flat list is read as a fallback per NIC rather than as a replacement,
    so nothing is shown twice.

    `guest.ipAddress` is appended last when it is in neither: vCenter picks a primary from
    what Tools sent, and an address it knows about that no NIC claimed is worth showing
    rather than dropping on a technicality.
    """
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    for nic in (getattr(guest, "net", None) or []):
        where = nic.network or nic.macAddress or ""
        configured = [(f"{a.ipAddress}/{a.prefixLength}", a.ipAddress)
                      for a in (nic.ipConfig.ipAddress if nic.ipConfig else [])]
        if not configured:
            configured = [(address, address) for address in (nic.ipAddress or [])]
        for shown, bare in configured:
            if bare in seen:
                continue
            seen.add(bare)
            out.append((shown, where))

    primary = getattr(guest, "ipAddress", None)
    if primary and primary not in seen:
        out.append((primary, ""))
    return out


def _named(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: r.get("name", "").lower())


def attached_vms(session, row: dict) -> list[dict]:
    """The VMs and templates a datastore or network carries.

    Resolved through the inventory cache rather than by touching each reference: the row
    already holds the morefs, and the cache already holds the rows.
    """
    refs = {getattr(ref, "_moId", None) for ref in (row.get("vm") or [])}
    refs.discard(None)
    if not refs:
        return []
    try:
        rows = [r for r in inventory.rows_for(session, "vm") if r["moref"] in refs]
        rows += [r for r in inventory.rows_for(session, "tpl") if r["moref"] in refs]
    except Exception as exc:  # noqa: BLE001 - the rest of the page is still worth showing
        log_absent("attached vms", exc)
        return []
    return _named(rows)


def children_of(session, row: dict, tag: str) -> list[dict]:
    """Objects of one type whose parent is this one."""
    me = row.get("moref")
    try:
        rows = inventory.rows_for(session, tag)
    except Exception as exc:  # noqa: BLE001
        log_absent("children of", exc)
        return []
    return _named([child for child in rows
                   if getattr(child.get("parent"), "_moId", None) == me])


def cluster_vms(session, row: dict) -> tuple[list[dict], int]:
    """Every VM in a cluster, and how many agent VMs were left out.

    Hidden but not silently: the count goes in the heading, because "5 VMs" under a
    vCenter that says 7 is a discrepancy the reader has to explain to themselves.
    """
    prefix = row.get("path", "").rstrip("/") + "/"
    try:
        hosts = {r["moref"] for r in inventory.rows_for(session, "h")
                 if r.get("path", "").startswith(prefix)}
        everything = [r for r in inventory.rows_for(session, "vm")
                      if r.get("runtime.host") is not None
                      and r["runtime.host"]._moId in hosts]
    except Exception as exc:  # noqa: BLE001
        log_absent("cluster vms", exc)
        return [], 0
    rows = [r for r in everything if not is_agent(r)]
    return _named(rows), len(everything) - len(rows)


def cluster_hosts(session, row: dict) -> list[dict]:
    """The hosts in a cluster, by path rather than by a live read."""
    prefix = row.get("path", "").rstrip("/") + "/"
    try:
        return _named([r for r in inventory.rows_for(session, "h")
                       if r.get("path", "").startswith(prefix)])
    except Exception as exc:  # noqa: BLE001
        log_absent("cluster hosts", exc)
        return []


def drs_rows(obj):
    """DRS configuration as vCenter stores it, decoded."""
    config = getattr(obj, "configurationEx", None)
    drs = getattr(config, "drsConfig", None)
    if drs is None:
        return [("", Text("not available", style=theme.MUTED), None)]

    enabled = bool(drs.enabled)
    rows = [
        ("enabled", "yes" if enabled else "no", theme.state_colour(enabled)),
    ]
    if enabled:
        behaviour = str(drs.defaultVmBehavior or "")
        rows += [
            ("automation", behaviour, theme.GREEN if behaviour == "fullyAutomated"
             else theme.ORANGE),
            # 1 is most conservative, 5 most aggressive — the number alone means little.
            ("migration threshold", f"{drs.vmotionRate} of 5 "
             f"({'conservative' if drs.vmotionRate <= 2 else 'aggressive' if drs.vmotionRate >= 4 else 'moderate'})",
             None),
            ("vm overrides", str(len(getattr(config, "drsVmConfig", None) or [])), None),
            ("rules", str(len(getattr(config, "rule", None) or [])), None),
        ]
        proactive = getattr(config, "proactiveDrsConfig", None)
        if proactive is not None:
            rows.append(("predictive drs", "yes" if proactive.enabled else "no",
                         theme.state_colour(proactive.enabled)))
        rows += drs_faults(obj)
    return rows


def drs_faults(obj):
    """VMs DRS wanted to move and could not, and moves it is waiting to be told to make.

    The reason is a fault class name — `VmToHostAntiAffinityRuleViolation` — which is
    unreadable and precise, so it is spaced into words rather than translated into
    something friendlier and wronger.
    """
    rows = []
    for fault in (getattr(obj, "drsFault", None) or []):
        for entry in (fault.faultsByVm or []):
            name = getattr(entry.vm, "name", None) or "?"
            reasons = ", ".join(_spaced(type(f).__name__) for f in (entry.fault or []))
            line = Text(f"{name}  ", style=theme.INK)
            line.append(reasons or "no reason given", style=theme.ORANGE)
            rows.append(("cannot move", line, None))

    pending = getattr(obj, "recommendation", None) or []
    if pending:
        # Fully automated DRS applies these itself, so a standing recommendation means
        # somebody has to press something.
        first = pending[0]
        line = Text(f"{len(pending)} waiting", style=theme.AMBER)
        line.append(f"   {getattr(first, 'reasonText', '') or first.type}",
                    style=theme.MUTED)
        rows.append(("recommendations", line, None))
    return rows


def ha_rows(obj):
    """HA configuration, including the admission-control policy in words.

    Reads the same `configurationEx` the DRS block does, and through the same cache:
    two blocks asking one cluster for one property cost one round trip, not two.
    """
    config = getattr(obj, "configurationEx", None)
    das = getattr(config, "dasConfig", None)
    if das is None:
        return [("", Text("not available", style=theme.MUTED), None)]

    enabled = bool(das.enabled)
    rows = [("enabled", "yes" if enabled else "no", theme.state_colour(enabled))]
    if not enabled:
        return rows

    rows += [
        ("host monitoring", str(das.hostMonitoring or "?"),
         theme.state_colour(str(das.hostMonitoring or "").replace("Enabled", "enabled"))),
        ("vm monitoring", str(das.vmMonitoring or "?"), None),
        ("admission control", "enabled" if das.admissionControlEnabled else "disabled",
         theme.state_colour(bool(das.admissionControlEnabled))),
    ]

    policy = das.admissionControlPolicy
    if policy is not None:
        name = type(policy).__name__.replace("ClusterFailures", "").replace("AdmissionControlPolicy", "")
        detail = ""
        if hasattr(policy, "failoverLevel"):
            detail = f"tolerate {policy.failoverLevel} host failure(s)"
        elif hasattr(policy, "cpuFailoverResourcesPercent"):
            detail = (f"reserve {policy.cpuFailoverResourcesPercent}% cpu / "
                      f"{policy.memoryFailoverResourcesPercent}% memory")
        rows.append(("policy", f"{name}  {detail}".strip(), None))

    defaults = das.defaultVmSettings
    if defaults is not None:
        rows += [
            ("isolation response", str(defaults.isolationResponse or "none"), None),
            ("restart priority", str(defaults.restartPriority or "none"), None),
        ]
    rows.append(("heartbeat datastores",
                 str(das.hBDatastoreCandidatePolicy or "?"), None))
    return rows


def tools_rows(row: dict, vm, *, continued: str = " ") -> list:
    """What VMware Tools reports, as its own block.

    Three separate facts — is it running, which build, is that build current — that an
    operator reads before deciding whether a guest shutdown or a keystroke injection will
    work at all, plus every address the guest admits to. Shared, because a CLI that
    decoded `guestToolsSupportedOld` differently from the page would be worse than one
    that did not decode it.

    `continued` is what labels a wrapped address row: the page uses a space, the command
    line has its own continuation convention.
    """
    tools = row.get("guest.toolsRunningStatus", "")
    # VMware Tools deserves its own block: three separate facts (is it running, which
    # build, is that build current) that an operator reads before deciding whether a
    # guest shutdown or a keystroke injection will work at all.
    running = {
        "guestToolsRunning": ("running", theme.GREEN),
        "guestToolsNotRunning": ("not running", theme.ORANGE),
        "guestToolsExecutingScripts": ("executing scripts", theme.CYAN),
    }.get(tools, (tools or "unknown", theme.MUTED))

    currency = {
        "guestToolsCurrent": ("current", theme.GREEN),
        "guestToolsNeedUpgrade": ("upgrade available", theme.ORANGE),
        "guestToolsSupportedOld": ("old but supported", theme.ORANGE),
        "guestToolsSupportedNew": ("newer than the host", theme.CYAN),
        "guestToolsTooOld": ("unsupported — too old", theme.RED),
        "guestToolsTooNew": ("unsupported — too new", theme.RED),
        "guestToolsBlacklisted": ("blacklisted", theme.RED),
        "guestToolsUnmanaged": ("unmanaged (open-vm-tools)", theme.MUTED),
        "guestToolsNotInstalled": ("not installed", theme.ORANGE),
    }.get(row.get("guest.toolsVersionStatus2") or "", (theme.DASH, theme.MUTED))

    version = row.get("guest.toolsVersion")
    tools_block = [
        ("status", running[0], running[1]),
        ("version", str(version) if version else theme.DASH, None),
        ("currency", currency[0], currency[1]),
        (
            "guest ops",
            "available" if tools == "guestToolsRunning" else "unavailable",
            theme.GREEN if tools == "guestToolsRunning" else theme.MUTED,
        ),
    ]
    if vm is not None:
        guest = vm.guest
        found = guest_addresses(guest)
        if not found:
            # An empty section reads as a fault in this tool — it was reported as
            # one. Silence is never the answer: either the guest cannot be asked, or
            # it was asked and had nothing to say, and those are different problems.
            why, colour = address_silence(vm, tools == "guestToolsRunning")
            tools_block.append(("addresses", why, colour))
        for index, (address, where) in enumerate(found):
            line = Text(address, style=theme.IP)
            if where:
                # Which NIC it is on, in the muted grey: on a VM with two legs the
                # addresses are the answer and the interface is what makes them
                # actionable — which one to ssh to, which one the firewall sees.
                line.append(f"   {where}", style=theme.MUTED)
            tools_block.append(
                ("addresses" if index == 0 else continued, line, None)
            )
        if guest.guestFamily:
            tools_block.insert(3, ("family", guest.guestFamily, None))
    return tools_block



# How a moment is written, everywhere either surface writes one: month, day, and the time.
#
# Reported against `tasks`, which printed `19:56` and nothing else: a vCenter's history is
# mostly its own scheduled work, so the answer read as the same two rows over and over —
# the HCL validation and the signature update, one pair per day. They were four different
# days, and the column that would have said so was not there.
STAMP = "%m-%d %H:%M:%S"


def stamp(when) -> str:
    """`08-19 04:30:12`, or blanks of the same width when there is no timestamp.

    Blanks rather than a dash, so a row with no time still lines its columns up with the
    rows above it — which is the only reason the width is worth pinning.
    """
    from datetime import datetime

    width = len(datetime(2000, 12, 31, 23, 59, 59).strftime(STAMP))
    return f"{when:{STAMP}}" if when else " " * width


EVENT_INDENT_TIME = 16


def event_matches(item: dict, query: str) -> bool:
    """Filter on what is on screen: the message, who did it, and what kind it was."""
    if not query:
        return True
    haystack = " ".join(str(item.get(key) or "") for key in ("message", "user", "type"))
    return query in haystack.lower()


def event_lines(items: list[dict], width: int, query: str = "") -> Text:
    """The events, wrapped rather than cut.

    At module level so it can be checked without a running app, like every other renderer
    here. The message used to be truncated at ninety characters — a number with no
    relation to the pane it was drawn in — which cut exactly the vCenter events that are
    worth reading, since those are the long ones: a login records the account, the source
    address and the API it came in on, and all three were past the cut.

    `query` marks what the filter matched. Marked after the block is built rather than
    while it is: a match is found wherever it lands — in the message, in the account, in
    both — without every append site having to know about it. A match broken across a wrap
    is marked on the fragments that survive the break; textwrap breaks on whitespace, so
    that only happens to a query containing a space.
    """
    out = Text()
    if not items:
        out.append(" nothing recorded for this object\n", style=theme.MUTED)
        return out

    # No user column. It was sized to the accounts present, and vCenter's own service
    # accounts are named `vpxd-extension-3f2b1c9a-…` — one of those in a set of forty
    # events took a third of the pane away from every message in it, to repeat something
    # the message says anyway: vCenter writes the account into the text it formats.
    indent = EVENT_INDENT_TIME
    room = max(24, width - indent - 2)
    for item in items:
        when = item.get("time")
        out.append(f" {when:%m-%d %H:%M:%S}  " if when else " " * EVENT_INDENT_TIME,
                   style=theme.MUTED)

        message = " ".join((item.get("message") or "").split())
        # An error event is the one you opened this pane for.
        error = "error" in (item.get("type") or "").lower() or "fail" in message.lower()
        style = theme.RED if error else theme.INK
        wrapped = textwrap.wrap(message, room) or [""]
        out.append(f"{wrapped[0]}\n", style=style)
        for line in wrapped[1:]:
            # Continuations line up under the message, not under the timestamp: the left
            # two columns are the index and a wrapped line that starts in them reads as a
            # new event with no time and no user.
            out.append(" " * indent, style=theme.MUTED)
            out.append(f"{line}\n", style=style)

    if query:
        out.highlight_words([query], theme.MATCH, case_sensitive=False)
    return out


@dataclass(frozen=True)
class Nic:
    """One virtual NIC, as both surfaces describe it."""

    label: str          # nic0, nic1 — what every command here calls it
    mac: str
    network: str        # the portgroup it is on now
    kind: str           # std | dvpg | other
    connected: bool
    device: object = None


def vm_nics(session, vm) -> list[Nic]:
    """The VM's NICs, resolved to names rather than backing objects.

    Shared because both surfaces answer the same question — which network is this leg on —
    and a NIC list that disagreed between the pane and the command line would be worse
    than either of them alone.
    """
    if vm is None:
        return []
    out = []
    for device in ops.nics(vm):
        connectable = getattr(device, "connectable", None)
        out.append(Nic(
            label=ops.nic_label(device),
            mac=device.macAddress or "—",
            network=ops.network_name(session, device),
            kind=ops.backing_kind(device),
            connected=bool(connectable and connectable.connected),
            device=device,
        ))
    return out


def reachable_networks(session, row: dict) -> list[dict]:
    """The portgroups this VM could be moved onto: the ones its host can see.

    Not every network in the vCenter. A portgroup on a switch this host is not attached to
    is accepted by `ReconfigVM_Task` and then does nothing useful — the VM ends up on a
    network with no uplink — so the list an operator picks from is the host's own, which
    is the same list vCenter would validate against.
    """
    host = row.get("runtime.host")
    if host is None:
        return []
    try:
        hosts = {r["moref"]: r for r in inventory.rows_for(session, "h")}
    except Exception as exc:  # noqa: BLE001
        log_absent("reachable networks", exc)
        return []
    entry = hosts.get(getattr(host, "_moId", ""))
    refs = {getattr(ref, "_moId", None) for ref in (entry.get("network") if entry else []) or []}
    refs.discard(None)
    if not refs:
        return []
    try:
        # Uplink portgroups are on every host's network list and are never somewhere a VM
        # goes: they carry the switch's own uplinks. vCenter accepts the reconfigure and
        # the guest ends up on a network that cannot reach anything.
        return _named([net for net in inventory.rows_for(session, "pg")
                       if net["moref"] in refs and not net.get("_uplink")])
    except Exception as exc:  # noqa: BLE001
        log_absent("reachable networks", exc)
        return []


# ── the pages themselves ─────────────────────────────────────────────────────
#
# One builder per object type, for both surfaces. They return the shape the TUI already
# used — `(SECTION, [(label, value, style), …])` — because it is the richer of the two:
# the CLI's `render.kv` pair is a triple with the style thrown away, and converting that
# direction is one line, where the other direction is a guess.
#
# The rule for what belongs here: a *section* is data — which rows, in which order, with
# what in them — and that is the same question on both surfaces. How wide the bar is, how
# the heading is drawn, whether a list expands on `space`: that is layout, and it stays
# with the surface. `hostview.config_blocks` has worked this way since the host page
# gained its nine sections, and this is that pattern applied to the rest.


def net_blocks(session, row: dict) -> list:
    """The portgroup page: what it is, and what is on it.

    The two surfaces disagreed about where the host count goes — the CLI had an ATTACHED
    section with `vms` and `hosts`, the page put `hosts` in NETWORK and answered "which
    VMs" with the list rather than a number. The page was right: a count of VMs is not an
    answer when the list is one section further down.
    """
    return [
        ("NETWORK", [
            ("type", row.get("_kind", "std"), None),
            ("vlan", row.get("_vlan", theme.DASH), None),
            ("switch", row.get("_switch", theme.DASH), None),
            ("ports", row.get("_ports", theme.DASH), None),
            ("hosts", str(len(row.get("host") or [])), None),
        ]),
    ]


def vapp_blocks(session, row: dict) -> list:
    """The vApp page: what state it is in, and the order it starts in.

    The start order was built twice from two different sources — the command line read
    `vAppConfig.entityConfig` and resolved each key to a path, the page read
    `vapps.members()` and had each member's *power state*. The page was right: the order
    matters because of what is running, and a list of names in order does not say which of
    them is up.

    No "members" count: it counted `vAppConfig` entries, so an account that cannot read
    the live object showed `0` above a list of four VMs. The section heading says how many.
    """
    from . import theme, vapps

    obj = row.get("obj")
    members = vapps.members(session, obj) if obj is not None else []
    # Measured, not guessed: the page hard-coded 24 cells for the name, which is fine for
    # `zbox13one` and runs `esxi11.netboot.zpodfactory.io` straight into the next word.
    # Merging the two surfaces is what showed it — the command line meets longer names.
    width = max((len(entity.name) for entity in members), default=0) + 2
    order = []
    for entity in members:
        glyph, style = theme.power_glyph(entity.power_state)
        # Both actions. The page showed only `stop`, and "what happens when this vApp is
        # powered on" is the question the *start* order is named after.
        order.append((f"group {entity.order}",
                      f"{glyph} {entity.name:<{width}}"
                      f"start {entity.start_action} · stop {entity.stop_action}",
                      theme.hexed(style)))
    return [
        ("STATE", [("power", row.get("_state", "?"), None)]),
        ("START ORDER", order),
    ]


# ── what is worth copying ────────────────────────────────────────────────────
# Lifted out of `DetailScreen`, where it was a method: the three list screens all wanted
# this answer and all three got it by constructing a detail Screen and calling a private
# method on it — a 2,557-line widget built to compute a list of strings from a row and a
# session. Here it is a function over exactly those two things, and the CLI can have it.

def copyables(session, row: dict) -> list[tuple[str, str]]:
    """Values worth putting on the clipboard, most useful first.

    Ordered by what you actually reach for: an address before a moref, because one goes
    into an SSH command and the other into a script you are already editing.
    """
    items: list[tuple[str, str]] = []
    tag = row["tag"]

    if tag in ("vm", "tpl"):
        items += _vm_copyables(row)
    elif tag == "h":
        items += _host_copyables(session, row)
    elif tag == "ds":
        items.append(("url", getattr(row.get("summary"), "url", "") or ""))

    # What is worth copying about an available update, and the two products differ.
    # vCenter publishes a release-notes URL; ESXi publishes none and publishes instead
    # the image profile and the patch identifier — which are the better answer anyway,
    # because they are strings you type into `esxcli software profile update` and a
    # baseline rather than a page you read.
    items += _update_copyables(row)

    items += [
        ("name", row.get("name", "")),
        ("path", row.get("path", "")),
        ("moref", row.get("moref", "")),
    ]
    # A blank value is worse than a missing row: it copies nothing and says it copied.
    seen: set[str] = set()
    out = []
    for label, value in items:
        value = str(value or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        out.append((label, value))
    return out


def _update_copyables(row: dict):
    """The clipboard entries for this page's available update, if it has one."""
    from . import lifecycle

    tag = row["tag"]
    if tag == "h":
        feed = lifecycle.cached("esxi")
        update = lifecycle.for_host(feed, row)
    elif tag == "vc":
        feed = lifecycle.cached("vcenter")
        update = lifecycle.newer(feed, row.get("about.version", ""),
                                 row.get("about.build"))
    else:
        return []
    return lifecycle.copyables(update)


def _vm_copyables(row: dict):
    items = [
        ("ip address", row.get("guest.ipAddress", "")),
        ("hostname", row.get("guest.hostName", "")),
    ]
    vm = row.get("obj")
    if vm is None:
        return items

    try:
        guest = vm.guest
        for nic in guest.net or []:
            for address in (nic.ipConfig.ipAddress if nic.ipConfig else []):
                items.append(("address", f"{address.ipAddress}/{address.prefixLength}"))
            if nic.macAddress:
                items.append(("mac", nic.macAddress))
    except Exception as exc:  # noqa: BLE001 - a guest without Tools still has the rest
        log_absent("vm copyables", exc)
        pass

    try:
        for device in ops.nics(vm):
            if device.macAddress:
                items.append(("nic mac", device.macAddress))
    except Exception as exc:  # noqa: BLE001
        log_absent("vm copyables", exc)
        pass

    items.append(("uuid", row.get("config.uuid", "")))
    return items


def _host_copyables(session, row: dict):
    from . import hostinfo

    items = [("name", row.get("name", ""))]
    host = row.get("obj")
    if host is None:
        return items
    try:
        detail = hostinfo.gather(session, host)
    except Exception as exc:  # noqa: BLE001
        log_absent("host copyables", exc)
        return items

    for vmk in detail.vmknics:
        # The management port is the one you were looking for nine times out of ten.
        label = f"{vmk.device} ip" + (" (management)" if "management" in vmk.services else "")
        items.append((label, vmk.address))
        items.append((f"{vmk.device} mac", vmk.mac))
    for pnic in detail.pnics:
        items.append((f"{pnic.device} mac", pnic.mac))
    return items
