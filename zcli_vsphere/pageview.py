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
from .objects import human_bytes, icons_on, is_agent, pg_vlan_style, plural, short_host

# What a row's label means when it is not a label. The two surfaces spell these the same
# way in the builders and differently in their printers, which is what the converters are
# for: a blank label is a row that does its own alignment across the full width, and a
# label of one space is a value continued onto another line, sitting under the value above.
BLANK = ""
CONTINUED = " "

# What each page reads *whole* off its managed object, seeded into the read-once wrapper
# by `session.prefetch` before the builders run. Shared for the reason everything in this
# module is: the TUI page had this and the CLI page did not, so `vm info` fetched
# `VirtualMachine.config` eight separate times over the wire for one render — the exact
# disease the wrapper was built to cure, cured on one surface and shipped on the other.
PREFETCH = {
    "vm": ("config", "guest", "summary", "runtime", "layoutEx", "snapshot"),
    "tpl": ("config", "guest", "summary", "runtime", "layoutEx", "snapshot"),
    "h": ("config", "summary", "runtime", "hardware"),
    "va": ("vAppConfig", "summary"),
    "cl": ("configurationEx", "summary"),
    "ds": ("summary", "info"),
}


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


def vsan_cluster_rows(session, obj):
    """A vSAN cluster's status in one glance — health, capacity, resync and disk count.

    The detail behind each line (every check group, every physical disk) is the ``vsan``
    command group; this is the summary the cluster page and ``cluster info`` share, so the
    two surfaces cannot disagree about whether a cluster's storage is healthy. Empty for a
    cluster not running vSAN, and empty — not an error row — when the vSAN service does not
    answer: the section appears only when there is vSAN data to show, so a page read from a
    fixture with no live service does not sprout a section, and `vsan health` is where a
    genuinely unreachable service is reported in full.
    """
    from . import vsan

    if not vsan.is_vsan(obj):
        return []
    try:
        health = vsan.health(session, obj)
        cap = vsan.capacity(session, obj)
        resync = vsan.resync(session, obj)
        disks = vsan.disks(session, obj)
    except Exception as exc:  # noqa: BLE001 - the vSAN service can be down under a live cluster
        log_absent("vSAN status", exc)
        return []

    fullness = theme.state_colour(
        "red" if cap.used_fraction >= 0.85 else
        "yellow" if cap.used_fraction >= 0.75 else "green")
    rows = [("health", health.overall, theme.state_colour(health.overall))]
    # Not the colour alone: the checks that made it not green, each with vCenter's reason.
    # A group name told a reader which light was on; the finding tells them what to do — and
    # `vsan health` prints the same list in full.
    for _group, check in health.attention():
        detail = Text()
        detail.append(check.name, style=theme.state_colour(check.health))
        if check.reason:
            detail.append(f"  {check.reason}", style=theme.MUTED)
        rows.append((CONTINUED, detail, None))
    rows.append(("capacity",
                 f"{human_bytes(cap.used_bytes)} of {human_bytes(cap.total_bytes)} "
                 f"({cap.used_fraction * 100:.0f}%)", fullness))
    rows.append(("resync",
                 "none" if not resync.active else
                 f"{resync.objects} objects, {human_bytes(resync.remaining_bytes)} left",
                 theme.state_colour("green" if not resync.active else "yellow")))
    rows.append(("disks", f"{len(disks.disks)} · {disks.architecture}", None))
    return rows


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
        # vSphere's own value, in words. `vmMonitoringOnly` beside `enabled` on the line
        # above reads as a third state of the same thing; it is a different question —
        # whether HA restarts a guest that has stopped answering, and whether it watches
        # the application inside it as well.
        ("vm monitoring", _VM_MONITORING.get(str(das.vmMonitoring or ""),
                                             str(das.vmMonitoring or "?")), None),
        ("admission control", "enabled" if das.admissionControlEnabled else "disabled",
         theme.state_colour(bool(das.admissionControlEnabled))),
    ]

    policy = das.admissionControlPolicy
    if policy is not None:
        rows.append(("policy", _admission_policy(policy), None))

    defaults = das.defaultVmSettings
    if defaults is not None:
        rows += [
            ("isolation response",
             _spaced(str(defaults.isolationResponse or "none")).lower(), None),
            ("restart priority", str(defaults.restartPriority or "none"), None),
        ]
        # What HA does when a datastore goes away rather than a host: APD is "the storage
        # stopped answering and may come back", PDL is "it is gone". They are configured
        # separately, they are the half of HA that has nothing to do with hosts, and this
        # section did not mention them at all.
        protection = getattr(defaults, "vmComponentProtectionSettings", None)
        for label, attr in (("storage all-paths-down", "vmStorageProtectionForAPD"),
                            ("storage device lost", "vmStorageProtectionForPDL")):
            setting = str(getattr(protection, attr, "") or "")
            if setting and setting != "disabled":
                rows.append((label, _spaced(setting).lower(), None))
    rows.append(("heartbeat datastores",
                 _HEARTBEAT.get(str(das.hBDatastoreCandidatePolicy or ""),
                                str(das.hBDatastoreCandidatePolicy or "?")), None))
    return rows


# The two HA enums whose vSphere spelling says least. Spacing the camel case is not enough
# for either: `all Feasible Ds With User Preference` is not an improvement on the original,
# and `vm Monitoring Only` still does not say what is being monitored.
_VM_MONITORING = {
    "vmMonitoringDisabled": "off",
    "vmMonitoringOnly": "guest heartbeats",
    "vmAndAppMonitoring": "guest heartbeats and application",
}
_HEARTBEAT = {
    "allFeasibleDs": "any the cluster can reach",
    "userSelectedDs": "only the chosen ones",
    "allFeasibleDsWithUserPreference": "the chosen ones first, then any",
}


def _admission_policy(policy) -> str:
    """The admission-control policy in words, not as a pyVmomi class name.

    It read `vim.cluster.FailoverResources  tolerate 1 host failure(s)`, which is wrong
    twice over: the class name leaked through a `replace` that only ever stripped the
    suffix, and the *resources* policy also carries a `failoverLevel` — so the branch
    testing for that attribute first reported the failover level of a policy that reserves
    a percentage, and hid the percentage it actually reserves.

    Percentages before level, therefore, and the level named as what it is when vCenter is
    computing the percentages from it.
    """
    kind = _spaced(type(policy).__name__.rsplit(".", 1)[-1]
                   .replace("AdmissionControlPolicy", "")).lower()
    if hasattr(policy, "cpuFailoverResourcesPercent"):
        detail = (f"reserve {policy.cpuFailoverResourcesPercent}% cpu / "
                  f"{policy.memoryFailoverResourcesPercent}% memory")
        if getattr(policy, "autoComputePercentages", False):
            level = getattr(policy, "failoverLevel", 0) or 0
            detail += f", computed from {plural(level, 'host failure')}"
    elif hasattr(policy, "failoverHosts"):
        names = [getattr(host, "name", "?") for host in (policy.failoverHosts or [])]
        detail = ", ".join(names) or "none named"
    elif hasattr(policy, "failoverLevel"):
        detail = f"tolerate {plural(policy.failoverLevel or 0, 'host failure')}"
    else:
        detail = ""
    return f"{kind}  {detail}".strip()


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
        # What the vSphere Client's Tools card calls it: Tools reports the guest's own
        # name, and it sat in the identity block as `hostname` where a reader looking at
        # the Tools section — the place vCenter shows it — reported it missing.
        ("dns name", row.get("guest.hostName") or theme.DASH, None),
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
                   style=theme.AGE)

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
            ("vlan", row.get("_vlan", theme.DASH),
             pg_vlan_style(row) if row.get("_vlan") else None),
            ("switch", row.get("_switch", theme.DASH), None),
            ("ports", row.get("_ports", theme.DASH), None),
            ("hosts", str(len(row.get("host") or [])), None),
        ]),
    ]


def _yes_no(value) -> tuple[str, str | None]:
    """A boolean as a word and a colour, for a page of settings that are mostly booleans."""
    if value is None:
        return theme.DASH, None
    return ("yes", theme.GREEN) if value else ("no", theme.MUTED)


def vds_blocks(session, row: dict) -> list:
    """The distributed switch page, for both surfaces.

    A switch had three facts on its page — name, port count, host count — which are the
    three a *listing* shows. What an operator opens a switch for is none of them: the
    version it is on and whether it can be upgraded, the MTU every VM on it inherits, the
    uplinks, whether Network I/O Control is on, and which hosts are actually attached.

    Everything here comes off one `config` fetch and one `QueryAvailableDvsSpec`, so the
    page costs two round trips however many portgroups hang off it.
    """
    from . import switches

    detail = switches.vds_detail(session, row)
    product = " ".join(part for part in (detail.product, detail.vendor) if part)

    version = Text(detail.version or theme.DASH, style=theme.INK)
    if detail.upgradable:
        # The same `↑` a host behind on builds carries, and the same meaning. Naming the
        # version is the difference between "there is an upgrade" and knowing whether it is
        # the one you were waiting for.
        version.append(f"  {theme.UP} {detail.newest} available", style=theme.UPDATE)
    elif detail.newest:
        version.append("  newest this vCenter offers", style=theme.MUTED)

    switch = [
        ("version", version, None),
        ("product", product or theme.DASH, None),
        ("status", detail.status or theme.DASH, theme.state_colour(detail.status)),
        ("uuid", detail.uuid or theme.DASH, theme.MOREF),
    ]
    if detail.created is not None:
        switch.append(("created", str(detail.created).split(".")[0], theme.AGE))
    if detail.description:
        switch.append(("description", detail.description, None))
    if detail.contact:
        switch.append(("contact", detail.contact, None))

    nioc, nioc_colour = _yes_no(detail.nioc)
    if detail.nioc and detail.nioc_version:
        nioc = f"{nioc} · {detail.nioc_version}"
    settings = [
        # Amber, as an MTU is everywhere else in this tool — see `hostview.mtu_text`.
        ("mtu", str(detail.mtu or theme.DASH), theme.AMBER if detail.mtu else None),
        ("ports", str(detail.ports), None),
        ("uplinks", ", ".join(detail.uplinks) or theme.DASH,
         theme.DEVICE if detail.uplinks else None),
        ("discovery", (f"{detail.discovery} · {detail.discovery_operation}"
                       if detail.discovery else theme.DASH), None),
        ("network i/o control", nioc, nioc_colour),
    ]
    for label, enabled, interval in detail.health:
        text, colour = _yes_no(enabled)
        if enabled and interval:
            text = f"{text} · every {interval} min"
        settings.append((f"health · {label}", text, colour))

    hosts = []
    for name, status, pnics in detail.hosts:
        line = Text(status or "?", style=theme.state_colour(status))
        if pnics:
            line.append(f"   {', '.join(pnics)}", style=theme.DEVICE)
        hosts.append((short_host(name), line, None))

    return [
        ("SWITCH", switch),
        ("SETTINGS", settings),
        (f"HOSTS ({len(hosts)})", hosts or [("", theme.DASH, None)]),
        *switch_portgroup_block(session, row),
    ]


def vss_blocks(session, row: dict) -> list:
    """The standard switch page: one host's switch, and what that host does with it.

    Deliberately not the distributed page with fields removed. A standard vSwitch has no
    version and cannot be upgraded; what it *does* have, and a distributed switch does not
    show per host, is the security and teaming policy that applies to everything on it —
    which is where the difference between two hosts running "the same" vSwitch shows up.
    """
    detail = row.get("_detail")
    if detail is None:
        return [("SWITCH", [("host", row.get("_host", theme.DASH), None)])]

    free = detail.ports_free
    ports = str(detail.ports)
    if free is not None:
        ports = f"{detail.ports}   {free} free"

    switch = [
        ("host", short_host(detail.host), None),
        ("mtu", str(detail.mtu or theme.DASH), theme.AMBER if detail.mtu else None),
        ("ports", ports, None),
    ]

    uplinks = []
    for uplink in detail.uplinks:
        line = Text(uplink.device, style=theme.DEVICE)
        if uplink.speed_mb:
            line.append(f"   {uplink.speed_mb // 1000} Gb" if uplink.speed_mb >= 1000
                        else f"   {uplink.speed_mb} Mb", style=theme.MUTED)
        if uplink.mac:
            line.append(f"   {uplink.mac}", style=theme.MAC)
        uplinks.append(("", line, None))
    if not uplinks:
        # Not an error and worth saying plainly: an isolated vSwitch is how a lab network
        # with no physical path is built on purpose, and "—" reads as missing data.
        uplinks = [("", Text("no physical uplinks — this switch is internal to the host",
                             style=theme.MUTED), None)]

    security = [(name.replace("_", " "), *_yes_no(value))
                for name, value in detail.security.items()]

    teaming_rows = []
    policy = detail.teaming.get("policy")
    teaming_rows.append(("policy", str(policy or theme.DASH), None))
    for label, key in (("failback", "failback"), ("notify switches", "notify_switches"),
                       ("beacon probing", "check_beacon")):
        teaming_rows.append((label, *_yes_no(detail.teaming.get(key))))
    for label, key in (("active", "active"), ("standby", "standby")):
        nics = detail.teaming.get(key) or []
        if nics:
            teaming_rows.append((label, ", ".join(nics), None))

    blocks = [
        ("SWITCH", switch),
        (f"UPLINKS ({len(detail.uplinks)})", uplinks),
        ("SECURITY", security or [("", theme.DASH, None)]),
        ("TEAMING", teaming_rows),
    ]
    if detail.shaping.get("enabled"):
        blocks.append(("TRAFFIC SHAPING", [
            ("average", f"{detail.shaping['average_kbit']} kbit/s", None),
            ("peak", f"{detail.shaping['peak_kbit']} kbit/s", None),
            ("burst", f"{detail.shaping['burst_kb']} kB", None),
        ]))
    blocks.extend(switch_portgroup_block(session, row))
    return blocks


def switch_portgroup_block(session, row: dict) -> list:
    """The portgroups on a switch, for either kind, in the shape both pages use.

    Each line carries its own name rather than putting it in the label column: a portgroup
    called `mgmt-domain-cl01-vds01-pg-vm-mgmt` is thirty-three cells and the label column
    stops at twenty-six, so the name ran straight into the kind beside it. Measured over
    the names this switch actually has, which is the rule the rest of the tool follows.

    The VLAN is spelled and coloured by the same two functions the network listing uses —
    `untagged` for zero, blue for a trunk, violet for an id — because a VLAN that reads one
    way in a list and another on a page is two answers to one question.
    """
    from . import render, switches
    from .objects import pg_vlan, pg_vlan_style

    found = switches.portgroups_of(session, row)
    width = render.pad_column([item.get("name", "?") for item in found], minimum=12)
    rows = []
    for portgroup in found:
        kind = "uplink" if portgroup.get("_uplink") else portgroup.get("_kind", "std")
        vms = len(portgroup.get("vm") or [])
        line = Text(f"{portgroup.get('name', '?'):<{width}}", style=theme.INK)
        line.append(f"{kind:<8}", style=theme.MUTED)
        line.append("vlan ", style=theme.MUTED)
        line.append(f"{pg_vlan(portgroup):<10}", style=pg_vlan_style(portgroup))
        if vms:
            line.append(f"  {plural(vms, 'vm')}", style=theme.MUTED)
        rows.append(("", line, None))
    return [(f"PORTGROUPS ({len(found)})", rows or [("", theme.DASH, None)])]


def vapp_blocks(session, row: dict) -> list:
    """The vApp page's shared sections.

    One, for now. The start order was the other, and it is gone from both surfaces along
    with the commands that read and set it: a group number, a power mark, two actions and
    two delays per member is a level of detail nothing here needed. vCenter still honours
    the order a vApp declares — `PowerOnVApp_Task` does that — and this tool no longer
    reports on it.
    """
    return [("STATE", [("power", row.get("_state", "?"), None)])]


def ds_blocks(session, row: dict, *, bar_cells: int) -> list:
    """The datastore page's first two sections, for both surfaces.

    `bar_cells` is the one thing the two disagree about and the one thing that is layout:
    the page measures the pane it is drawn in, the command line measures the terminal. What
    goes in the row — a gradient bar and the percentage beside it — is the same decision on
    both, and it was written twice.

    Two rows come from whichever surface was right. `uncommitted` was on the command line
    only, and thin provisioning is exactly the number a datastore page is read for. The
    host *names* were on the page only: a count answers "is it shared", the names answer
    "why can that VM not start there", which is the question people arrive with — and the
    gap list answers the one nobody asks until it bites, which is which host in the cluster
    cannot see it.
    """
    from . import theme

    capacity = row.get("summary.capacity", 0)
    free = row.get("summary.freeSpace", 0)
    pct = ((capacity - free) / capacity * 100) if capacity else 0
    accessible = row.get("summary.accessible")
    # The datastore cluster this one is in, where it is in one. Not a column on the list —
    # sixteen cells for a field most estates leave empty pushed the usage bar off an
    # 80-column terminal — and not nothing either: whether a share is placed by Storage DRS
    # or by hand is the first thing that decides what you may do to it.
    cluster = [("cluster", row.get("_cluster") or "", None)] if row.get("_cluster") else []
    return [
        ("CAPACITY", [
            ("type", row.get("summary.type", "?"), None),
            *cluster,
            ("capacity", human_bytes(capacity), None),
            # Coloured by how much is left rather than flat: green at the top, amber
            # around half, orange from a quarter down, red at the last twentieth. A flat
            # green said "good" about a share with two gigabytes on it, and the muted grey
            # that replaced it said nothing at all.
            ("free", human_bytes(free), theme.free_space(100 - pct if capacity else None)),
            # Gradient rather than three buckets: 79% and 81% are not meaningfully
            # different, and a hard jump at the boundary implies they are.
            ("used", f"{theme.bar(pct, bar_cells)} {pct:.0f}%", theme.gradient(pct)),
            ("uncommitted", human_bytes(row.get("summary.uncommitted")), None),
        ]),
        ("ATTACHED", _ds_hosts(session, row) + _ds_gaps(session, row) + [
            ("accessible", "yes" if accessible else "no",
             theme.state_colour(accessible)),
        ]),
    ]


def _ds_hosts(session, row: dict) -> list:
    """Which hosts can see this datastore, by name.

    A count answers "is it shared"; the names answer "why can that VM not start
    there", which is the question people actually arrive with.
    """
    from . import inventory

    mounts = row.get("host") or []
    if not mounts:
        return [("hosts", theme.DASH, theme.MUTED)]
    try:
        names = {r["moref"]: r.get("name", "?")
                 for r in inventory.rows_for(session, "h")}
    except Exception as exc:  # noqa: BLE001
        log_absent("ds hosts", exc)
        names = {}

    rows = [("hosts", str(len(mounts)), None)]
    ordered = sorted(mounts, key=lambda m: names.get(getattr(m.key, "_moId", ""), ""))
    # Measured over the hosts that have it: a fully qualified host name is longer than
    # thirty on plenty of estates, and it ran into the word that says whether the mount is
    # accessible — which is the only reason this line has two columns.
    host_col = max([30, *(len(names.get(getattr(m.key, "_moId", ""), "?")) + 2
                          for m in ordered)])
    for index, mount in enumerate(ordered):
        name = names.get(getattr(mount.key, "_moId", ""), "?")
        state = getattr(getattr(mount, "mountInfo", None), "accessible", None)
        line = Text(f"{name:<{host_col}}", style=theme.INK)
        if state is not None:
            line.append("mounted" if state else "not accessible",
                        style=theme.state_colour("connected" if state else "disconnected"))
        rows.append((CONTINUED if index else "attached to", line, None))
    return rows

def _ds_gaps(session, row: dict) -> list:
    """Hosts in the same cluster that cannot see this datastore.

    A datastore mounted on three hosts of four is a placement trap: everything works
    until HA or DRS puts a VM on the fourth. vCenter shows the mounts and leaves the
    subtraction to you.
    """
    from . import inventory

    if not row.get("summary.multipleHostAccess"):
        # A local disk is on one host by design. Reporting "1 of 4 hosts" about it is
        # a false alarm, and a check that cries wolf is one nobody reads.
        return []

    mounted = {getattr(getattr(mount, "key", None), "_moId", None)
               for mount in (row.get("host") or [])}
    try:
        hosts = inventory.rows_for(session, "h")
        clusters = inventory.rows_for(session, "cl")
    except Exception as exc:  # noqa: BLE001
        log_absent("ds gaps", exc)
        return []

    out = []
    for cluster in clusters:
        prefix = cluster.get("path", "").rstrip("/") + "/"
        members = [h for h in hosts if h.get("path", "").startswith(prefix)]
        if not members:
            continue
        missing = [h for h in members if h["moref"] not in mounted]
        # Only where it is a gap rather than a decision: a datastore no host in the
        # cluster mounts is another cluster's storage, not a misconfiguration here.
        if missing and len(missing) < len(members):
            line = Text(f"{len(members) - len(missing)} of {len(members)} hosts",
                        style=theme.ORANGE)
            line.append(f" in {cluster.get('name', '?')} — not on ", style=theme.MUTED)
            line.append(", ".join(short_host(h.get("name", "")) for h in missing[:4]),
                        style=theme.ORANGE)
            out.append(("mounted on", line, None))
    return out

def ds_breakdown(session, row: dict, *, bar_cells: int) -> list:
    """What is using this datastore, by what the space actually is — for both surfaces.

    vSphere reports usage as one number. This takes it apart from the VMs' own file
    layouts — the same classification each VM page makes — because the categories an
    operator can act on are not vSAN's internal ones: a snapshot can be deleted, a swap
    file cannot, and "not attributable to a VM" is its own answer.

    The command line gains the two sentences under the bars. Both were on the page only,
    and both answer a question the figures raise and do not settle: whether a VM on two
    datastores has been counted twice, and what the leftover is. A decomposition that
    does not add up is read as a bug in the tool until something says otherwise.
    """
    from . import storage as storage_info

    refs = {getattr(v, "_moId", None) for v in (row.get("vm") or [])}
    if not refs:
        return [("WHERE THE SPACE WENT", [])]
    try:
        vms = [v for v in inventory.rows_for(session, "vm") if v["moref"] in refs]
        breakdown = storage_info.datastore_breakdown(session, row, vms)
    except Exception as exc:  # noqa: BLE001 - the capacity block above still stands
        log_absent("ds breakdown rows", exc)
        return [("WHERE THE SPACE WENT", [])]

    parts = breakdown.parts()
    if not parts or not breakdown.used:
        return [("WHERE THE SPACE WENT", [])]

    rows = []
    for label, size, part in parts:
        pct = size / breakdown.used * 100
        line = Text(theme.bar(pct, bar_cells), style=theme.STORAGE_PART[part])
        line.append(f" {human_bytes(size)}", style=theme.INK)
        line.append(f"  {pct:.0f}%", style=theme.MUTED)
        rows.append((label, line, None))

    rows.append((CONTINUED,
                 Text(f"{breakdown.vms} VMs read · a VM's files are counted where they "
                      f"live, so one spanning two datastores is not counted twice",
                      style=theme.MUTED), None))
    if breakdown.unattributed:
        rows.append((CONTINUED,
                     Text("what is left is vSAN's own objects, templates, and anything "
                          "this datastore does not list as a VM", style=theme.MUTED),
                     None))
    return [("WHERE THE SPACE WENT", rows)]


def _vsan_cluster(session, row: dict) -> tuple[dict | None, bool]:
    """The cluster backing this vSAN datastore, and whether it runs ESA.

    Three copies of this search existed — one in each surface's vSAN block and a third in
    the TUI's `_vsan_esa`, which is how the architecture could be read one way for the
    heading and another for the rows.
    """
    if row.get("summary.type") != "vsan":
        return None, False
    try:
        clusters = inventory.rows_for(session, "cl")
    except Exception as exc:  # noqa: BLE001
        log_absent("vsan cluster", exc)
        return None, False
    for cluster in clusters:
        config = getattr(cluster.get("obj"), "configurationEx", None)
        vsan = getattr(config, "vsanConfigInfo", None)
        if vsan is not None and vsan.enabled:
            return cluster, bool(getattr(vsan, "vsanEsaEnabled", False))
    return None, False


def vsan_blocks(session, row: dict, *, bar_cells: int, width: int = 0,
                settings=None, expanded: bool = False) -> list:
    """The vSAN section of a datastore page, for both surfaces.

    Deduplication and compression savings and the health check catalogue live in the vSAN
    Management API, which `vsan capacity` and `vsan health` read; this page names those
    commands rather than repeating them, and names what no command reads yet.

    The command line had the health half and none of the rest, so it gains: which cluster
    this datastore belongs to, whether auto-claim and checksum are on, the master node,
    which node sees what when the cluster is partitioned, what a resync means for taking a
    host out, what the raw capacity figure does *not* include, the sentence naming the
    limit above — and the per-host disk-balance table, which is the one thing on this page
    that predicts a write failure before it happens. It loses nothing: every row it had is
    here, in the page's wording, which said more in all four cases.

    `width` and `settings` are the balance table's layout: how many cells the row content
    has after the surface's own indent, and the operator's bar-width setting. `expanded`
    opens the per-disk-group lines — `b` on the page, `--long` on the command line.
    """

    cluster, esa = _vsan_cluster(session, row)
    if cluster is None:
        return [("VSAN", [])]

    config = getattr(cluster.get("obj"), "configurationEx", None)
    vsan = getattr(config, "vsanConfigInfo", None)
    default = getattr(vsan, "defaultConfig", None)
    rows = [
        ("cluster", cluster.get("name", "?"), None),
        ("architecture", "ESA (express storage)" if esa else "OSA (original)", None),
        ("enabled", "yes", theme.GREEN),
        ("auto-claim disks",
         "yes" if getattr(default, "autoClaimStorage", False) else "no", None),
    ]
    checksum = getattr(default, "checksumEnabled", None)
    if checksum is not None:
        rows.append(("checksum", "yes" if checksum else "no",
                     theme.state_colour(bool(checksum))))

    rows += _vsan_health_rows(session, cluster, esa=esa, bar_cells=bar_cells)
    # Where the rest of the answer is, and what is not read at all. This denied the vSAN
    # Management API for a release after `vsan health` and `vsan capacity` started reading
    # it — a page sending an operator to the vSphere client for two things one command away.
    rows.append((
        CONTINUED,
        Text("health checks: vsan health · dedup savings: vsan capacity · "
             "per-object placement and compliance: not read", style=theme.MUTED),
        None,
    ))
    rows += _vsan_balance_rows(session, cluster, esa=esa, width=width,
                               settings=settings, expanded=expanded)
    return [("VSAN", rows)]


def _vsan_health_rows(session, cluster: dict, *, esa: bool, bar_cells: int) -> list:
    """What you watch during maintenance: are all the nodes there, and is it rebuilding.

    A vSAN partition is the condition that halves your availability while every VM keeps
    running, so the membership check is stated even when it passes — a silent check is one
    nobody knows is being made.
    """
    from . import storage as storage_info

    try:
        status = storage_info.vsan_status(session, cluster_hosts(session, cluster), esa=esa)
    except Exception as exc:  # noqa: BLE001 - the rest of the page is still worth showing
        log_absent("vsan health rows", exc)
        return []
    if not status.nodes:
        return []

    rows = []
    line = Text(plural(len(status.nodes), "node"), style=theme.INK)
    unhealthy = [n for n in status.nodes if n.health != "healthy"]
    if unhealthy:
        line.append(f" · {len(unhealthy)} not healthy: "
                    + ", ".join(f"{n.host} ({n.health})" for n in unhealthy[:3]),
                    style=theme.RED)
    else:
        line.append("   all healthy", style=theme.GREEN)
    master = next((n.host for n in status.nodes if n.state == "master"), "")
    if master:
        line.append(f" · master {short_host(master)}", style=theme.MUTED)
    rows.append(("nodes", line, None))

    if status.partitioned:
        seen = ", ".join(f"{short_host(n.host)} sees {n.members}" for n in status.nodes)
        rows.append(("partition",
                     Text(f"{theme.WARN} nodes disagree about membership — {seen}",
                          style=theme.RED), None))
    else:
        rows.append(("partition",
                     Text(f"{theme.OK} every node sees all {len(status.nodes)}",
                          style=theme.GREEN), None))

    if status.resync_objects:
        resync = Text(plural(status.resync_objects, "object"), style=theme.ORANGE)
        if status.resync_bytes:
            resync.append(f" · {human_bytes(status.resync_bytes)} left", style=theme.ORANGE)
        resync.append("   a host taken out now would rebuild twice", style=theme.MUTED)
        rows.append(("resyncing", resync, None))
    else:
        rows.append(("resyncing",
                     Text(f"{theme.OK} nothing — safe to take a host out",
                          style=theme.GREEN), None))

    if status.capacity:
        bar = Text(theme.bar(status.used_pct, bar_cells),
                   style=theme.gradient(status.used_pct))
        bar.append(f" {human_bytes(status.used)} of {human_bytes(status.capacity)}",
                   style=theme.INK)
        bar.append(f"  {status.used_pct:.0f}%", style=theme.MUTED)
        rows.append(("raw capacity", bar, None))
        rows.append((CONTINUED,
                     Text(f"across {plural(status.disks, 'capacity device')} · "
                          f"{human_bytes(status.free)} free — before the policy's "
                          f"replicas, which is what a VM's own figures already "
                          f"account for", style=theme.MUTED), None))
    return rows


# The balance table's column budget. Named widths rather than numbers in a format string:
# this is the one table on either surface that has overrun its pane twice, both times
# because a column was added to the header and not to the sum.
_BAL_LABEL, _BAL_PCT, _BAL_DISKS, _BAL_PTS = 22, 7, 7, 6
_BAL_SPREAD, _BAL_UUID = 15, 11


def _vsan_balance_rows(session, cluster: dict, *, esa: bool, width: int,
                       settings=None, expanded: bool = False) -> list:
    """Per-host capacity usage, and how evenly it sits across that host's disks.

    The host figure alone hides the thing that bites: a rebuild targets a *disk*, so one
    device at 90% while its neighbours sit at 30% refuses writes long before the host
    looks full. vSAN health calls the gap disk balance and flags it at 30%.
    """
    from . import storage as storage_info

    if width <= 0:
        return []
    # Nothing to draw on a detail page's first paint: this reads every host's vSAN
    # configuration through `collect_for`, which answers nothing inside `cache_only` — so
    # the call was a round trip's worth of intent on the UI thread and a table nobody got.
    # The second pass, on a worker, is what fills this in.
    if inventory.only_cached():
        return []
    try:
        balance = storage_info.vsan_disk_balance(session, cluster_hosts(session, cluster))
    except Exception as exc:  # noqa: BLE001 - the rest of the page is still worth showing
        log_absent("vsan balance rows", exc)
        return []
    if not balance:
        return []

    # These rows carry no label and take the full width, so the space left is smaller than
    # it looks — and a wrapped bar is worse than a short one. The optional columns give way
    # before the bar does. `width` is what the surface has after its own indent; the two
    # cells here are this table's.
    available = width - 2 - _BAL_LABEL - _BAL_PCT - _BAL_DISKS - _BAL_PTS
    show_spread = available - _BAL_SPREAD >= 10
    show_uuid = show_spread and available - _BAL_SPREAD - _BAL_UUID >= 12
    spent = (_BAL_SPREAD if show_spread else 0) + (_BAL_UUID if show_uuid else 0)
    bar_width = theme.bar_cells(available - spent, settings)

    # ESA claims every device into one pool per host; only OSA has disk groups, and a
    # column headed for the wrong architecture is a column that teaches the wrong thing.
    grouping = "STORAGE POOL" if esa else "DISK GROUP"
    header = (f"{f'HOST / {grouping}':<{_BAL_LABEL}}{'USED':<{bar_width + _BAL_PCT}}"
              f"{'DISKS':<{_BAL_DISKS}}")
    header += "SPREAD ACROSS DISKS" if show_spread else "SPREAD"
    rows = [(BLANK, Text(""), None), (BLANK, Text("  " + header, style=theme.MUTED), None)]
    for entry in balance:
        # A disclosure triangle on the row, not just a hint in the heading: a hint tells
        # you a key exists, a triangle tells you *this line* has more behind it.
        mark = "▾" if expanded else "▸"
        rows.append((BLANK, _balance_line(
            f"{mark} {short_host(entry.host)}", entry, indent=2, bold=True,
            width=bar_width, spread=show_spread), None))
        if not expanded:
            continue
        # The group is the unit that fails and rebuilds; the disk is where the spread the
        # collapsed row summarised actually lives. Expanding shows both — a group header only
        # where there is more than one (OSA), then every capacity disk under it, fullest
        # first, so the 55% device beside its 21% neighbour is a line, not a range.
        multi = len(entry.group_list) > 1
        for number, group in enumerate(entry.group_list, start=1):
            if multi:
                # The uuid, not the device name: four identical drives in a host share a
                # model and even a serial suffix, so only the group uuid is unique.
                rows.append((BLANK, _balance_line(
                    f"group {number}", group, indent=6, width=bar_width, spread=show_spread,
                    note=group.uuid[:8] if show_uuid else ""), None))
            for disk in sorted(group.disk_list, key=lambda d: -d.pct):
                rows.append((BLANK, _disk_balance_line(
                    disk, indent=10 if multi else 6, width=bar_width), None))
    return rows


def _disk_balance_line(disk, *, indent: int, width: int) -> Text:
    """One capacity disk's fill in the expanded balance view — its name, a bar, a percent."""
    pad = " " * indent
    name = theme.elide(disk.name, 24 - indent - 1)
    line = Text(f"{pad}{name:<{24 - indent}}", style=theme.MUTED)
    line.append_text(theme.bar_text(disk.pct, width, theme.gradient(disk.pct)))
    line.append(f"{disk.pct:>4.0f}%  ", style=theme.gradient(disk.pct))
    return line


def _balance_line(label: str, entry, *, indent: int, width: int, bold: bool = False,
                  note: str = "", spread: bool = True) -> Text:
    """One row of the balance table — a host or one of its disk groups."""
    pad = " " * indent
    line = Text(f"{pad}{label:<{24 - indent}}", style=theme.INK if bold else theme.MUTED)
    # Eighth-block resolution: every disk group on a healthy cluster sits between 16% and
    # 35%, and a whole-cell bar draws all of them the same.
    line.append_text(theme.bar_text(entry.pct, width, theme.gradient(entry.pct)))
    line.append(f"{entry.pct:>4.0f}%  ", style=theme.gradient(entry.pct))
    line.append(f"{entry.disks:<7}", style=theme.MUTED)
    if spread:
        line.append(f"{entry.low:>3.0f}% → {entry.high:>3.0f}%   ", style=theme.MUTED)
    # 30 points is where vSAN health raises it; 15 is where it is worth a look.
    colour = (theme.GREEN if entry.spread < 15
              else theme.ORANGE if entry.spread < 30 else theme.RED)
    line.append(f"{entry.spread:>2.0f} pts", style=colour)
    if note:
        line.append(f"   {note}", style=theme.LINE)
    return line


def update_rows(update, feed, *, hint=None) -> list:
    """The update block, for either page that shows one.

    One renderer for both because it is one question — an operator should not have to
    notice which kind of thing they are looking at to read the answer. It answers that one
    question and stops: which releases, published when, and where to read about them is a
    second subject, and it has a pane of its own now (`x` then `u`).

    `hint` is that pane's keys, which only one of the two surfaces has. It is passed in
    rather than built here: a keyboard affordance printed into a command's output is an
    instruction nobody in that context can follow.
    """
    from . import lifecycle

    colour = theme.UPDATE if update else theme.MUTED
    out: list = []
    for label, value in lifecycle.lines(update, feed):
        if label == "update" and update:
            line = Text(f"{theme.UP} {value}", style=colour)
            if hint is not None:
                # The hint sits on the row it applies to, and names the keys that get
                # there: the pane is reached through the actions list like everything else.
                line.append_text(hint)
            out.append((label, line, None))
            continue
        out.append((label, value, colour if label in ("update", "released") else None))

    return out
def version_line(version, build, feed, prefix: str = "") -> Text:
    """The version row: what is running, and what that release is called.

    The name goes in parentheses and in the muted grey, because it is a gloss on the build
    number rather than a second fact — `8.0.3 build 24674346` and `vCenter Server 8.0 U3e`
    are one thing said twice, and rendering them at equal weight reads as two.

    One function for both pages. The two rows were assembled separately and would have
    gained the name separately, which is how two pages answering one question drift into
    two answers.
    """
    from . import lifecycle

    line = Text(f"{prefix}{version}   build {build}".strip(), style=theme.INK)
    named = lifecycle.running(feed, build)
    if named:
        line.append(f"   ({named.name})", style=theme.MUTED)
    return line
def host_update_rows(row: dict, *, hint=None) -> list:
    """The update block under a host's version."""
    from . import lifecycle

    feed = lifecycle.cached("esxi")
    return update_rows(lifecycle.for_host(feed, row), feed, hint=hint)


def host_blocks(session, row: dict, *, bar_cells: int, hint=None) -> list:
    """A host's first three sections, for both surfaces.

    Each side had something the other did not, and both are kept:

    * the page's **version row** names the release a build number belongs to — `8.0.3
      build 24414501` and `ESXi 8.0 Update 3c` are one thing said twice — and carries the
      available-update rows under it. The command line printed the bare version, so the
      surface you would use to compare two hosts was the one that could not tell you
      either was behind.
    * the command line's **LOAD** counted datastores and networks; the page drew CPU and
      memory. A count of datastores answers "why can this VM not start here" and the bars
      answer "should anything else start here", and both belong on a host page.
    """
    from . import lifecycle, theme
    from .objects import uptime_text

    feed = lifecycle.cached("esxi")
    connection = row.get("runtime.connectionState")
    maintenance = row.get("runtime.inMaintenanceMode")
    load = _host_load_rows(session, row, bar_cells=bar_cells)
    return [
        ("STATE", [
            ("connection", connection or "?", theme.state_colour(connection)),
            ("maintenance", "yes" if maintenance else "no",
             theme.WARNING if maintenance else theme.MUTED),
            # Collected for years — `runtime.bootTime` was in the property list — and
            # drawn nowhere, on the page an operator opens *because* something rebooted.
            ("uptime", uptime_text(row.get("summary.quickStats.uptime")), None),
            *_ha_role_rows(row),
            ("version", version_line(row.get("config.product.version", "?"),
                                     row.get("config.product.build", "?"),
                                     feed, prefix="ESXi "), None),
            *host_update_rows(row, hint=hint),
        ]),
        ("HARDWARE", [
            ("model", f"{row.get('summary.hardware.vendor', '')} "
                      f"{row.get('summary.hardware.model', '')}".strip(), None),
            ("cpu", f"{row.get('summary.hardware.numCpuPkgs', 0)} × "
                    f"{row.get('summary.hardware.cpuModel', '?')}", None),
            ("cores", f"{row.get('summary.hardware.numCpuCores', 0)} @ "
                      f"{row.get('summary.hardware.cpuMhz', 0)} MHz", None),
            ("memory", human_bytes(row.get("summary.hardware.memorySize")), None),
        ]),
        ("LOAD", [
            *load,
            ("vms", str(len(row.get("vm") or [])), None),
            ("datastores", str(len(row.get("datastore") or [])), None),
            ("networks", str(len(row.get("network") or [])), None),
        ]),
    ]


def _host_load_rows(session, row: dict, *, bar_cells: int) -> list:
    """What this host is using, as a bar and as the figures behind it.

    The figures were in the cluster's per-host table — `75%  96G`, twice on every row — and
    a table read by comparing hosts down a column wants the percentage; the gigabytes are
    what you open *this* page for. So they moved here, and the two pages now say the same
    two things in the same two words.

    `mem active` is a performance counter rather than a property, so it is one query and it
    is not made on a page's first paint: the row appears when the second pass fills the
    page in, which is the same contract every other counter on every other page has.
    """
    from . import inventory, metrics, theme
    from .objects import _host_cpu_pct, _host_mem_pct

    cores = row.get("summary.hardware.numCpuCores", 0) or 0
    mhz = row.get("summary.hardware.cpuMhz", 0) or 0
    total_mhz = cores * mhz
    used_mhz = row.get("summary.quickStats.overallCpuUsage", 0) or 0
    total_gb = (row.get("summary.hardware.memorySize", 0) or 0) / 1024**3
    consumed_gb = (row.get("summary.quickStats.overallMemoryUsage", 0) or 0) / 1024

    def line(pct: float, figures: str):
        return (Text(f"{theme.bar_pct(pct, bar_cells)}  ", style=theme.gradient(pct))
                + Text(figures, style=theme.MUTED))

    rows = [
        ("cpu", line(_host_cpu_pct(row),
                     f"{used_mhz / 1000:.1f} / {total_mhz / 1000:.0f} GHz"), None),
        ("mem consumed", line(_host_mem_pct(row),
                              f"{consumed_gb:.0f} / {total_gb:.0f} GB"), None),
    ]

    obj = row.get("obj")
    if obj is None or inventory.only_cached():
        return rows
    try:
        sample = metrics.sample_entities(session, [obj]).get(row.get("moref", ""))
    except Exception as exc:  # noqa: BLE001 - the rest of the page is still worth showing
        log_absent("host memory counters", exc)
        return rows
    if sample is None or not total_gb:
        return rows
    active_gb = sample.mem_active_kb / 1024**2
    rows.append(("mem active", line(active_gb / total_gb * 100,
                                    f"{active_gb:.0f} / {total_gb:.0f} GB"), None))
    return rows


def _ha_role_rows(row: dict) -> list:
    """What HA has this host doing, where HA is on.

    The cluster's own HA block cannot say who the primary is — vCenter reports the role per
    host — so the host page is the only place the question has an answer, and the per-host
    table's mark is the same fact read from the same property.
    """
    from . import theme
    from .objects import HA_ROLES, ha_marker

    mark, why = ha_marker(row)
    if not mark:
        return []
    ordinary = mark in {glyph for glyph, _word in HA_ROLES.values()}
    return [("ha", f"{why}  {mark}", None if ordinary else theme.ORANGE)]


def cluster_capacity(row: dict) -> list:
    """What a cluster is, in four numbers, for both surfaces.

    The two read the same four properties from *different shapes* — the page off the
    `summary` managed object, the command line off the flattened row — which is how one of
    them came to carry `evc` and the other did not, and would have made a shared builder
    that read only one of them print zeros on the other surface.
    """
    from . import theme

    def prop(name: str, default=None):
        """`summary.numHosts`, whether the row flattened it or kept the object."""
        flat = row.get(f"summary.{name}")
        if flat is not None:
            return flat
        return getattr(row.get("summary"), name, default)

    memory = prop("totalMemory", 0) or 0
    return [("CAPACITY", [
        ("hosts", str(prop("numHosts", 0) or 0), None),
        ("cpu", f"{(prop('totalCpu', 0) or 0) / 1000:.0f} GHz total", None),
        ("memory", f"{human_bytes(memory)} total" if memory else theme.DASH, None),
        ("evc", prop("currentEVCModeKey") or theme.DASH, None),
    ])]


# What a storage policy's rules are coloured by. A table built once, at import, so the
# roles are resolved when a palette has been chosen rather than before.
POLICY_COLOURS = {"ftt": "AMBER", "raid": "BLUE", "plain": "MUTED", "warn": "ORANGE"}

GB = 1024**3


@dataclass
class VmLayout:
    """The three measurements only the surface drawing a VM page can make.

    Three and not one, because three of its sections put a bar beside prose and the prose
    is what gives way first — so the width of the bar cannot be decided until the figures
    are, and the figures are decided differently on a pane that was measured and on a
    terminal that was not.

    * `utilisation(long, short)` -> `(figures, cells)`
    * `storage_bar(figures)` -> `cells`
    * `mounts(width, long, short)` -> `(figures, cells)`, keyed by mount path
    """

    utilisation: object
    storage_bar: object
    mounts: object
    # What a full-width row has to draw in, after the indent and the label column. The
    # three callbacks above measure a bar against its figures; this is for the two blocks
    # that lay out *columns of text* — the disks and the guest's filesystems — where the
    # thing that gives way is a path, and where it gives way from is the decision.
    row_width: int = 0


def _vm_host_name(session, row: dict) -> str:
    """The full name of the host this VM is on, from the inventory cache."""
    ref = row.get("runtime.host")
    if ref is None:
        return ""
    try:
        hosts = {r["moref"]: r.get("name", "")
                 for r in inventory.rows_for(session, "h")}
    except Exception as exc:  # noqa: BLE001
        log_absent("vm host name", exc)
        return ""
    return hosts.get(getattr(ref, "_moId", None), "")


def vm_flag_rows(row: dict, vm, read) -> list:
    """What is unusual about this VM, before anything else about it.

    A snapshot nobody remembers taking, a CD device pinning the VM to one host, a question
    the VM is blocked on. Each is invisible in every list and each turns a routine
    operation into an incident — so they go at the top of the page rather than in the
    section they technically belong to.

    Both surfaces had these three; the command line drew its own chips by hand, with its
    own padding and its own colour names, which is two chip renderers for one idea.
    """
    from .hostview import chips

    out: list[tuple[str, str]] = []
    try:
        info = read()
    except Exception as exc:  # noqa: BLE001 - a flag that cannot be read is not an error
        log_absent("vm flag rows", exc)
        info = None

    # First, because it outranks the others: the guard refuses eight verbs on this VM,
    # and until this chip existed the only places that said so were `vm protected` and
    # the refusal itself — after the operator had already picked the action.
    guard = ops.protection_of(row)
    if guard:
        shield = f"{theme.SHIELD_GLYPH}  " if icons_on() else ""
        out.append((f"{shield}PROTECTED · {guard}", theme.SHIELD))

    if info is not None and info.snapshots:
        oldest = max(snapshot.age_days for snapshot in info.snapshots)
        # Age is the warning, not the snapshot: one taken this morning is a backup, one
        # from last year is a datastore leak nobody is watching.
        colour = (theme.RED if oldest > 90 else
                  theme.ORANGE if oldest > 7 else theme.SNAPSHOT)
        out.append((f"{plural(len(info.snapshots), 'SNAPSHOT').upper()} · {oldest}d", colour))

    for device in _cdroms(vm):
        what, connected = ops.cdrom_attachment(device)
        if what and connected:
            # Loud on purpose: this is why the VM will not vMotion.
            out.append((f"CDROM · {what.rsplit('/', 1)[-1]}", theme.AMBER))

    if row.get("runtime.question") is not None:
        out.append(("BLOCKED ON A QUESTION", theme.RED))

    return [("flags", chips(out), None)] if out else []


def _cdroms(vm) -> list:
    if vm is None:
        return []
    try:
        return list(ops.cdroms(vm))
    except Exception as exc:  # noqa: BLE001
        log_absent("cdroms", exc)
        return []


def _datastore_sharing(session) -> dict[str, bool | None]:
    """Datastore name → ``summary.multipleHostAccess``, for the CD pin warning.

    A connected ISO only pins a VM to its host when its datastore is *local*; on a share
    every host mounts, it travels with a vMotion. So the warning needs to know which each
    datastore is, and that is one batched read of the inventory, cached like every other."""
    from . import inventory

    try:
        return {r.get("name", ""): r.get("summary.multipleHostAccess")
                for r in inventory.rows_for(session, "ds")}
    except Exception as exc:  # noqa: BLE001
        log_absent("datastore sharing", exc)
        return {}


def vm_cdrom_rows(session, vm) -> list:
    """One row per CD device that is attached to something."""
    attached = []
    needs_sharing = False
    for index, device in enumerate(_cdroms(vm), start=1):
        what, connected = ops.cdrom_attachment(device)
        if not what:
            continue
        attached.append((index, device, what, connected))
        # An ISO carries a datastore path (`[NFS-05] …`); a client or host device does not.
        # Only a connected ISO needs the sharing read, so most VMs — no CD, or a client
        # device — never pay a round trip for a warning they cannot earn.
        if connected and "]" in what:
            needs_sharing = True
    datastores = _datastore_sharing(session) if needs_sharing else {}
    out = []
    for index, device, what, connected in attached:
        line = Text(what if connected else f"{what} (disconnected)",
                    style=theme.AMBER if connected else theme.MUTED)
        note = ops.cdrom_pin_note(device, datastores) if connected else ""
        if note:
            line.append(f"   {note}", style=theme.MUTED)
        out.append((f"cdrom{index}", line, None))
    return out


def vm_nic_rows(session, vm) -> list:
    """The VM's network cards: where, how, and connected."""
    if vm is None:
        return []
    try:
        cards = list(ops.nics(vm))
    except Exception as exc:  # noqa: BLE001 - a partial view beats an empty page
        return [("error", Text(str(exc), style=theme.RED), None)]
    # Measured, like everywhere else, and *not* capped: the cap at 34 meant a name of 33
    # or more was padded to exactly its own length and ran straight into the backing type
    # — the fault the measurement had been added to fix, back at the cap.
    width = max((len(ops.network_name(session, d)) for d in cards), default=18) + 2
    out = []
    for device in cards:
        connected = bool(device.connectable and device.connectable.connected)
        line = Text(f"{ops.network_name(session, device):<{width}}", style=theme.INK)
        line.append(f"{ops.backing_kind(device):<6}", style=theme.MUTED)
        line.append(f"{device.macAddress or theme.DASH:<19}", style=theme.MAC)
        line.append("connected" if connected else "disconnected",
                    style=theme.state_colour("connected" if connected else "disconnected"))
        out.append((ops.nic_label(device), line, None))
    return out


# `  100 GB  thin  ` — the fixed head of a disk row, before the datastore and the file.
DISK_HEAD = 7 + len(" GB  ") + 7
# The path is the give-way column, but it never disappears: the filename at its end is
# what tells nine disks in one vSAN directory apart, so it keeps at least this many cells.
PATH_FLOOR = 20


def vm_disk_rows(vm, row_width: int = 0, disk_policies: dict | None = None) -> list:
    """One row per virtual disk: how big, how provisioned, its policy, and where it lives.

    The datastore matters because one VM's disks can live on several, and that is
    invisible from a single "committed" figure — which is all the command line had.

    Both text columns are measured and both give way, because neither is bounded: a
    datastore name is whatever somebody typed and a vSAN path is a 36-character object
    uuid and a filename. `{store:<18}` pads to eighteen and does nothing at twenty-six, so
    a VM on `mgmt-domain-cl01-ds-vsan01` printed the store and the path as one word — and
    the row was then long enough to wrap, which put the join at the start of a line where
    it read as a second column. The path gives way from the *left*: the file at the end is
    what tells nine disks in one vSAN directory apart.
    """
    if vm is None:
        return []
    try:
        disks = list(ops.disks(vm))
    except Exception as exc:  # noqa: BLE001
        log_absent("vm disk rows", exc)
        return []

    def parts(device) -> tuple[str, str]:
        filename = getattr(device.backing, "fileName", "") or ""
        # "[NFS-01] vm/vm.vmdk"
        store = filename.split("]")[0].lstrip("[") if "]" in filename else theme.DASH
        return store, (filename.split("] ")[-1] if "] " in filename else "")

    # The policy column, and only where SPBM answered for a disk: a datastore with no
    # policies, or an account that cannot reach SPBM, leaves the disks exactly as they were.
    # It sits before the datastore because it is the thing "mixed policies" in the maximum
    # above is pointing at, and the path — which gives way anyway — is furthest right.
    disk_policies = disk_policies or {}
    show_policy = any(disk_policies.get(device.key) for device in disks)
    named = [parts(device) for device in disks]

    # Both text columns are measured to their longest value and shown in full whenever the
    # row has the cells — a fixed cap truncated `mgmt-domain-cl01-vsan-default` on a wide
    # terminal that had room to spare, which the design forbids. They give way only under
    # pressure, and the path gives way first: elided from the left down to a floor, because
    # the filename at its end is what tells nine disks in one vSAN directory apart. Only
    # when the pane cannot hold both names even then do the names give way — store before
    # policy — rather than the row wrapping onto a line where the wrap reads as a column.
    room = row_width or 96
    policy_col = (max((len(disk_policies[device.key].name) for device in disks
                       if disk_policies.get(device.key)), default=0) + 2) if show_policy else 0
    store_col = max((len(store) for store, _path in named), default=0) + 2

    over = DISK_HEAD + policy_col + store_col + PATH_FLOOR - room
    if over > 0:
        give = min(over, max(0, store_col - 4))  # store keeps a stub; the path already gave
        store_col -= give
        over -= give
    if over > 0 and policy_col:
        policy_col = max(0, policy_col - over)
    path_col = max(PATH_FLOOR, room - DISK_HEAD - store_col - policy_col)

    out = []
    for device, (store, path) in zip(disks, named, strict=True):
        thin = getattr(device.backing, "thinProvisioned", False)
        line = Text(f"{device.capacityInKB * 1024 / GB:>7.0f} GB  ", style=theme.DISK)
        line.append(f"{'thin' if thin else 'thick':<7}", style=theme.MUTED)
        if show_policy:
            policy = disk_policies.get(device.key)
            line.append(f"{theme.elide(policy.name if policy else theme.DASH, policy_col - 2):<{policy_col}}",
                        style=theme.INK if policy else theme.MUTED)
        line.append(f"{theme.elide(store, store_col - 2):<{store_col}}",
                    style=theme.DATASTORE_NAME)
        line.append(theme.elide_left(path, path_col), style=theme.MUTED)
        out.append((ops.disk_label(device), line, None))
    return out


def vm_property_rows(vm) -> list:
    """The OVF properties a VM was deployed with. A password is never printed."""
    if vm is None:
        return []
    try:
        properties = ops.vapp_properties(vm)
    except Exception as exc:  # noqa: BLE001
        log_absent("vm property rows", exc)
        return []
    return [(key, "(withheld)" if "password" in key.lower() else (value or theme.DASH), None)
            for key, value, _label in properties]


def vm_dataset_rows(session, row: dict, vm, row_width: int = 0) -> list:
    """The vSphere Data Sets on a VM, read-only.

    Data sets are key/value data on the VM's vCenter object that VMware Tools reads from
    inside the guest over the hypervisor backdoor — no route, no port, no credential. They
    were driven from the command line only, deliberately: the feature exists to be used by
    something that is not a person, and a form to fill in is the wrong shape for that.

    *Listing* them is a different question, and it is the one a page is for. A VM with a
    data set on it is configured by something you cannot see from anywhere else on this
    page, and "there is something here" is exactly what a detail page owes a reader. No
    actions, no editing: `vm guest` is where they are written.

    The guest's access is on every row because it is the one thing about a data set that
    fails in the direction of looking like success — a set written at `NONE` reads back
    correctly from vCenter and is refused every entry inside the guest.

    Gated on `vm`, like the OVF properties above it: this is a REST call, and the page's
    first paint is the content that costs no round trip.
    """
    if vm is None or session is None:
        return []
    moref = row.get("moref")
    if not moref:
        return []
    try:
        from . import datasets

        found = datasets.sets(session, moref)
    except Exception as exc:  # noqa: BLE001 - a VM page is worth showing without them
        # Older vCenters have no data sets at all, and a VM too old for them answers with a
        # fault. Neither is a page failure, and neither is worth a row saying so.
        log_absent("vm data sets", exc)
        return []
    if not found:
        return []

    blind = set(datasets.guest_blind(found))
    rows: list = []
    budget = DATASET_VALUES_READ
    for data_set in found:
        summary = Text()
        summary.append(plural(len(data_set.keys), "key"), style=theme.INK)
        summary.append(f"  ·  {human_bytes(data_set.used)}", style=theme.MUTED)
        summary.append("  ·  guest ", style=theme.MUTED)
        summary.append(data_set.guest.lower().replace("_", " "),
                       style=theme.AMBER if data_set.name in blind else theme.GREEN)
        rows.append((data_set.name, summary, None))
        if data_set.description:
            # A continuation line, which is what a blank label means here — the
            # description is prose about the row above rather than a value of its own.
            rows.append((BLANK, Text(f"  {data_set.description}", style=theme.MUTED), None))
        entry_rows, budget = _dataset_entry_rows(session, moref, data_set, budget, row_width)
        rows.extend(entry_rows)

    if blind:
        rows.append((BLANK, Text(""), None))
        rows.append((BLANK, Text(
            f"  {theme.WARN} the guest cannot read "
            f"{', '.join(sorted(blind))} — access is set to none", style=theme.AMBER), None))
    return rows


# What a data set's content costs to draw. The keys arrive with the set — `datasets.sets`
# already asks for them, and a name with no keys under it is a row saying a number instead
# of saying the thing. Each *value* is its own GET, because the API has no batch read, so
# the page spends a fixed number of them and says plainly where it stopped rather than
# turning one keystroke into forty round trips on a VM somebody has been scripting against.
DATASET_KEYS_SHOWN = 8       # per data set, before the rest become a count
DATASET_VALUES_READ = 24     # per page: one GET each
DATASET_VALUE_WIDTH = 52     # the fallback value width when the pane's is not measured


def _dataset_entry_rows(session, moref: str, data_set, budget: int,
                        row_width: int = 0) -> tuple[list, int]:
    """One row per key: the key, and its value where there was budget left to read it.

    Returns the rows and what remains of the budget, which is per *page* rather than per
    set — twelve sets of four keys is the same forty-eight round trips as one set of
    forty-eight, and the reader looking at the top of the section cares about neither.
    """
    if not data_set.keys:
        return [], budget

    shown = data_set.keys[:DATASET_KEYS_SHOWN]
    width = max(len(key) for key in shown) + 2
    # The value fills what the pane leaves after the four-cell indent and the key column,
    # cut only at that edge — a wide terminal shows more of it, a narrow one less. With no
    # measured width (a direct call, offline) the recorded default stands in.
    value_cap = max(24, row_width - 4 - width) if row_width else DATASET_VALUE_WIDTH
    rows: list = []
    for key in shown:
        line = Text(f"    {key:<{width}}", style=theme.MUTED)
        if budget > 0:
            budget -= 1
            try:
                value = datasets_value(session, moref, data_set.name, key)
            except Exception as exc:  # noqa: BLE001 - one unreadable key is not a page
                log_absent(f"data set {data_set.name}/{key}", exc)
                value = None
            if value is None:
                line.append("—", style=theme.LINE)
            else:
                line.append(_one_line(value, value_cap), style=theme.INK)
        else:
            # The key is free and the value is not, so the key is still worth drawing:
            # knowing `magic_token` is set is most of what the section is for.
            line.append("…", style=theme.LINE)
        rows.append((BLANK, line, None))

    left = len(data_set.keys) - len(shown)
    if left:
        rows.append((BLANK, Text(
            f"    {left} more — zcli-vsphere vm guest get-all <vm> -d {data_set.name}",
            style=theme.MUTED), None))
    return rows, budget


def datasets_value(session, moref: str, name: str, key: str) -> str:
    """One entry's value. Its own function so a test can watch what the page reads."""
    from . import datasets

    return datasets.get(session, moref, name, key)


def _one_line(value: str, width: int) -> str:
    """A value as one line of a table: newlines collapsed, cut where it will not fit.

    Data sets hold whatever a script put in them, which on this lab includes a PEM block.
    A page that renders that faithfully is a page with a certificate down the middle of it.
    """
    flat = " ".join(str(value).split())
    if len(flat) <= width:
        return flat
    return flat[: max(1, width - 1)].rstrip() + "…"


def vm_mount_rows(read, layout, row_width: int = 0) -> list:
    """The only storage percentage on a VM page that means anything: what the guest reports.

    Everything else there is an allocation figure. This is usage.

    The page's shape won. The command line put the mount path in the *label* column, which
    is measured across the whole page and capped — so one `/var/log/journal` widened every
    row on the page and was then cut anyway. Here the path is inside the line, which is
    what the full-width row is for. The command line also gains the two sentences that
    tell the empty case apart: a guest with no Tools and a guest whose Tools reports
    nothing are different problems.
    """
    try:
        info = read()
    except Exception as exc:  # noqa: BLE001
        log_absent("vm mount rows", exc)
        return []

    if not info.mounts:
        if info.tools_running:
            return [(BLANK, Text("Tools is running but reports no filesystems",
                                 style=theme.MUTED), None)]
        return [(BLANK, Text("needs VMware Tools", style=theme.MUTED), None)]

    # As wide as the paths are, up to what the row has left after everything that is not
    # the path: a bar at its floor, the percentage, and the longest figure. A third of the
    # row was a guess, and on a 163-column terminal it cut ninety-character Kubernetes
    # mounts at forty with two thirds of the line empty beside them.
    #
    # Cut from the left, because the end of a mount path is what tells them apart: cutting
    # from the right drew eleven rows all reading `/var/lib/kubelet/plugin`, which is a
    # column of one value where the reader needed eleven.
    room = row_width or 96
    figure_room = max(len(f"{human_bytes(m.used)} used of {human_bytes(m.capacity)}")
                      for m in info.mounts)
    budget = room - theme.BAR_MIN - PCT_CELL - figure_room - 1
    width = min(max(len(m.path) for m in info.mounts) + 1, max(24, budget))
    figures, cells = layout(
        width,
        {m.path: f"{human_bytes(m.used)} used of {human_bytes(m.capacity)}"
         for m in info.mounts},
        {m.path: f"{human_bytes(m.used)} / {human_bytes(m.capacity)}"
         for m in info.mounts},
    )
    rows = []
    for mount in sorted(info.mounts, key=lambda m: m.path):
        line = Text(f"{theme.elide_left(mount.path, width - 1):<{width}}", style=theme.INK)
        line.append(f"{theme.bar_pct(mount.pct, cells)}  ", style=theme.gradient(mount.pct))
        line.append(figures[mount.path], style=theme.MUTED)
        rows.append((BLANK, line, None))
    return rows


def vm_blocks(session, row: dict, *, vm, read, layout: VmLayout) -> list:
    """Every section of a VM page that both surfaces show, in the page's order.

    The largest of the thirteen pairs, and the one where each surface had most of what the
    other was missing. What the command line gains:

    * the **state** row — power, and the host it is running on, which is the first thing
      you look for and was in the panel's subtitle in words and nowhere as a fact;
    * every **disk**, by size, provisioning and *datastore*. A VM's disks can live on
      several, and that is invisible from the single `committed` figure it printed;
    * the **guest filesystem** rows in the page's shape, with the path inside the line
      rather than in the label column — which is measured across the whole page and
      capped, so one long mount path widened every row and was cut anyway — and the two
      sentences that tell "no Tools" apart from "Tools reports nothing";
    * `flags` drawn by the one chip renderer instead of its own.

    What the page gains:

    * **PLACEMENT** — the host's full name and the folder. The page's title is the icon,
      the name and the type; neither of these was anywhere on it, and the full name is
      what goes into an SSH command where `short_host` does not;
    * the **annotation**, which is where an estate keeps the answer to "what is this for".

    The `hardware` row is the page's spelling — `vmx-19 · bios` under one label — rather
    than the command line's `bios · hardware vmx-19` under `firmware`. One row carrying two
    facts wants the shorter form; `--json` is unaffected, since a VM's payload is built
    from values rather than from these rows.

    `IDS` stays on the command line alone. It is the page's `^Y` pane, and a pane is what a
    terminal does not have.
    """
    cpu = row.get("config.hardware.numCPU", 0)
    cores = row.get("config.hardware.numCoresPerSocket", 1)
    memory = row.get("config.hardware.memoryMB", 0)
    glyph, style = theme.power_glyph(row.get("runtime.powerState", ""))

    host_name = _vm_host_name(session, row)
    state = f"{glyph} {row.get('runtime.powerState', '?')}"
    if host_name:
        state += f" ({short_host(host_name)})"

    identity = vm_flag_rows(row, vm, read) + [
        ("state", state, theme.hexed(style)),
        ("guest os", row.get("config.guestFullName") or theme.DASH, None),
        ("ip", row.get("guest.ipAddress") or theme.DASH,
         theme.IP if row.get("guest.ipAddress") else theme.MUTED),
        ("hardware", f"{row.get('config.version', '?')} · {row.get('config.firmware', '?')}",
         None),
        ("annotation", (row.get("config.annotation") or "").split("\n")[0], None),
    ]

    disk_policies: dict = {}
    if vm is not None:
        from . import storage
        _home, disk_policies = storage.vm_and_disk_policies(session, vm)
    disks = vm_disk_rows(vm, layout.row_width, disk_policies)
    (_utilisation, utilisation), = vm_utilisation(session, row, vm=vm,
                                                  layout=layout.utilisation)
    return [
        ("IDENTITY", identity),
        ("UTILISATION", utilisation),
        ("VMWARE TOOLS", tools_rows(row, vm)),
        ("PLACEMENT", [
            ("host", host_name or theme.DASH, None),
            ("folder", row.get("path", "").rsplit("/", 1)[0], None),
        ]),
        # What the VM *has*, not what it is using: the bars were here as well as in
        # UTILISATION two sections above, saying the same thing twice from the same
        # counters — and the second telling was the rougher one, against a nominal 2 GHz
        # per vCPU rather than the host's real clock.
        ("RESOURCES", [
            ("cpu", f"{cpu} vCPU · {cores} core/socket", None),
            ("memory", f"{memory / 1024:.0f} GB" if memory >= 1024 else f"{memory} MB",
             None),
            ("hot-add",
             f"cpu {'enabled' if row.get('config.cpuHotAddEnabled') else 'disabled'}"
             f" · memory {'enabled' if row.get('config.memoryHotAddEnabled') else 'disabled'}",
             None),
        ]),
        ("NETWORK", vm_nic_rows(session, vm)),
        # A blank line between the totals and the disks that make them up: they are two
        # different readings, and running them together invites reading a per-disk size as
        # if it were one of the figures above.
        ("STORAGE",
         vm_storage_rows(session, row, vm=vm, read=read,
                         cells_for=layout.storage_bar)
         + ([(BLANK, Text(""), None)] if disks else []) + disks + vm_cdrom_rows(session, vm)),
        ("GUEST FILESYSTEMS", vm_mount_rows(read, layout.mounts, layout.row_width)),
        ("OVF PROPERTIES", vm_property_rows(vm)),
        ("DATA SETS", vm_dataset_rows(session, row, vm, layout.row_width)),
    ]


def _disk_note(vm) -> str:
    """"across 2 disks, both thin" — the fact the three figures follow from."""
    if vm is None:
        return ""
    try:
        disks = list(ops.disks(vm))
    except Exception as exc:  # noqa: BLE001
        log_absent("disk note", exc)
        return ""
    if not disks:
        return ""
    thin = sum(1 for d in disks if getattr(d.backing, "thinProvisioned", False))
    noun = "disk" if len(disks) == 1 else "disks"
    if thin == len(disks):
        shape = "thin" if len(disks) == 1 else "all thin"
    elif not thin:
        shape = "thick" if len(disks) == 1 else "all thick"
    else:
        shape = f"{thin} thin, {len(disks) - thin} thick"
    return f"across {len(disks)} {noun}, {shape}"


def vm_snapshot_rows(info) -> list:
    """The tree as it is read here: when each was taken, how old, and what it is holding.

    The reading side, drawn the same on the VM's detail page and in `vm info -s snapshots`.
    Creating, removing and reverting are command-line verbs (`vm snapshot create/rm/revert`),
    each guarded by its cost — this pane does not offer them, because a snapshot operation on
    the wrong VM is unrecoverable and has no business being two keystrokes away.

    The page's version of this won: it elides a long snapshot name where the command line
    cut it mid-word, it pads the date column when a snapshot has no date so the ages stay
    in a column, and it says `quiesced` — which is the difference between a snapshot the
    guest's filesystem is consistent in and one it is not.
    """
    if info is None or not info.snapshots:
        return []

    oldest = max(snapshot.age_days for snapshot in info.snapshots)
    head = Text(human_bytes(info.snapshot_bytes), style=theme.SNAPSHOT)
    head.append(f"   {plural(len(info.snapshots), 'snapshot')}", style=theme.MUTED)
    head.append(f" · oldest {oldest} days",
                style=theme.RED if oldest > 90 else
                theme.ORANGE if oldest > 7 else theme.MUTED)
    rows = [("snapshots", head, None)]

    # Measured over the names, and over the indent as well, so a child's date lands under
    # its parent's — the arithmetic `render.tree_column` does for the trees. It was a
    # hard 33, which is one character short of vCenter's own default name
    # (`VM Snapshot 8/26/2025, 12:26:52 PM`), so the commonest snapshot in any vCenter
    # was the one that printed cut.
    name_col = max([35, *(2 * s.depth + len(s.name) + 2 for s in info.snapshots)])
    # The id, bare and in the identifier colour, the same as `snapshot tree` — this is the
    # one shown here that `rm` and `revert` take, so reading it off the VM's page is one
    # copy-paste from acting on it. Bare, not `#7`: `#` opens a shell comment.
    id_w = max((len(str(s.snapshot_id)) for s in info.snapshots), default=1)

    for snapshot in info.snapshots:
        line = Text("  " * snapshot.depth)
        line.append(f"{theme.CURSOR if snapshot.current else ' '} ", style=theme.AMBER)
        line.append(f"{snapshot.name:<{name_col - 2 * snapshot.depth}}",
                    style=theme.INK if snapshot.current else theme.MUTED)
        line.append(f"{snapshot.snapshot_id:<{id_w + 2}}", style=theme.MOREF)
        when = snapshot.created
        line.append(f"{when:%Y-%m-%d %H:%M}  " if when else " " * 18, style=theme.AGE)
        line.append(f"{snapshot.age_days:>4}d  ", style=theme.snapshot_age_colour(snapshot.age_days))
        if snapshot.size is not None:
            line.append(f"{human_bytes(snapshot.size):>9}  ", style=theme.SNAPSHOT)
        # With memory is the difference between a revert that resumes and one that boots,
        # and it is the difference between a small file and one the size of RAM.
        line.append("with memory" if snapshot.has_memory else "disk only", style=theme.MUTED)
        if snapshot.quiesced:
            line.append("  quiesced", style=theme.MUTED)
        rows.append((CONTINUED, line, None))
    return rows


def _vm_raid_rows(session, row: dict, info) -> list:
    """What the disks cost the datastore, and what that buys.

    The question this answers is "is my data safe", and on vSAN it was answerable from
    this page only when the storage policy spelled the answer out. ESA's auto-policy does
    not: its single rule says the cluster decides, so the page showed a policy name and no
    protection at all.

    What the cluster decided is *measurable* where every disk is thick — the object is
    fully allocated, so what it occupies over what it was given is the factor — and a
    factor names a scheme. The cluster's host count settles the one ambiguity in the
    table: 1.5× is RAID-5 (2+1) on three hosts and RAID-6 (4+2) on six, and a cluster of
    three cannot be running the second.
    """
    from . import theme

    factor = info.measured_factor
    if factor <= 1.02:
        # Nothing to measure. Say what the policy delegated rather than leaving a name
        # with no protection beside it — this is the case an operator is *most* likely to
        # be asking about, because the policy that says least is the one that reads worst.
        policy = getattr(info, "policy", None)
        if policy is not None and policy.auto_managed:
            return [(CONTINUED,
                     Text("vSAN chooses the level and FTT per object; what it chose is "
                          "measurable here only on thick disks", style=theme.MUTED), None)]
        return []

    hosts = _vm_cluster_hosts(session, row)
    line = Text(human_bytes(info.disk_bytes), style=theme.DISK)
    line.append(f"   {factor:.2f}× the allocation", style=theme.MUTED)
    rows = [("on the datastore", line, None)]

    schemes = info.schemes(hosts)
    if schemes:
        answer = Text(" or ".join(scheme for scheme, _survives in schemes), style=theme.INK)
        # What it survives is the half of this an operator is actually asking for, and it
        # is the same for every scheme a factor can be.
        answer.append(f"   {schemes[0][1]}", style=theme.GREEN)
        if len(schemes) == 1:
            answer.append("   measured, not stated by the policy", style=theme.MUTED)
        rows.append((CONTINUED, answer, None))
    else:
        rows.append((CONTINUED,
                     Text("no scheme in this tool's table costs that — "
                          "read the object's placement in the vSphere client",
                          style=theme.MUTED), None))
    return rows


def _vm_cluster_hosts(session, row: dict) -> int:
    """How many hosts the VM's cluster has, or 0. Cached like everything else here."""
    from . import inventory

    try:
        host_ref = row.get("runtime.host")
        if host_ref is None:
            return 0
        hosts = inventory.rows_for(session, "h")
        here = next((h for h in hosts if h["moref"] == getattr(host_ref, "_moId", "")), None)
        if here is None:
            return 0
        cluster_path = here.get("path", "").rsplit("/", 1)[0] + "/"
        return sum(1 for h in hosts if h.get("path", "").startswith(cluster_path))
    except Exception as exc:  # noqa: BLE001 - the count only narrows a list of schemes
        log_absent("vm cluster hosts", exc)
        return 0


def vm_storage_rows(session, row: dict, *, vm, read, cells_for) -> list:
    """What the VM occupies, on one axis, with each number named for what it is.

    The page used to show ``committed / (committed + uncommitted)`` as a percentage bar.
    That is not a usage figure: for any thick-provisioned VM it sits near 100% and turns
    red, and on vSAN the committed side silently includes every replica the policy demands.
    A 50 GB disk reporting "96% of 106 GB" told nobody anything.

    Three figures replace it, and thin provisioning is precisely the case where they
    differ: what the guest was promised, what the datastore has actually handed over, and
    what it would owe if every thin disk filled. They are three points on one axis, so they
    are drawn on one — a bar filled to what is written, with the other two marked where
    they fall.

    Each side had something the other did not. The command line gains the page's disk note
    — "across 2 disks, all thin", which is the fact the three figures follow from — the
    page's snapshot tree, and the policy's rules as chips rather than a sentence with
    interpuncts in it. The page gains the command line's fallback: a row built from cached
    properties with no live object shows the committed figure rather than nothing, which is
    what the first paint of a page has to work with.

    `read()` hands back the storage reading; the page has one cached per page build and the
    command line does not. `cells_for(figures)` is the bar's width, measured against the
    figures beside it, which is the only part of this that is layout.
    """
    from .errors import fault_text
    from .hostview import chips

    try:
        info = read()
    except Exception as exc:  # noqa: BLE001 - a page still stands without its storage
        if vm is None:
            # Nothing live to ask. The collected properties still carry a committed
            # figure, and one number beats an apology.
            return [("committed", human_bytes(row.get("summary.storage.committed")), None)]
        return [(BLANK, Text(f"storage unreadable: {fault_text(exc)}",
                             style=theme.MUTED), None)]

    ceiling = info.ceiling
    pct = info.written_pct

    allocated = Text(human_bytes(info.configured), style=theme.DISK)
    note = _disk_note(vm)
    if note:
        allocated.append(f"   {note}", style=theme.MUTED)
    rows = [("allocated", allocated, None)]
    rows += _vm_raid_rows(session, row, info)

    # The disks and nothing else. The swap object is not disk usage by any reading an
    # operator means, and on a VM with more memory than disk it is the majority of every
    # other figure vSphere reports — so it gets its own line below.
    figures = f"{human_bytes(info.written)} of {human_bytes(info.configured)}"
    # The bar keeps the usage gradient: its colour answers "how full", which is a different
    # question from "which part of the VM is this" — that is what the figures below are
    # coloured for.
    bar = Text(theme.bar(pct, cells_for(figures)), style=theme.gradient(pct))
    bar.append(f" {figures}", style=theme.INK)
    bar.append(f"  {pct:.0f}%", style=theme.MUTED)
    rows.append(("written", bar, None))

    if info.swap:
        swap = Text(human_bytes(info.swap), style=theme.SWAP)
        swap.append("   memory that is not reserved, while the VM runs", style=theme.MUTED)
        rows.append(("swap", swap, None))

    terms = info.ceiling_terms()
    if len(terms) > 1 or ceiling > info.configured * 1.01:
        # Where the maximum comes from, rather than a caret pointing at it: the figure is
        # mostly the swap object for any VM with more memory than disk, and a mark on the
        # axis said "this is how far the disks could grow", which it is not.
        sum_line = Text()
        for index, (what, amount, part) in enumerate(terms):
            if index:
                sum_line.append("  +  ", style=theme.MUTED)
            colour = theme.STORAGE_PART[part]
            sum_line.append(human_bytes(amount), style=colour)
            sum_line.append(f" {what}", style=colour)
        sum_line.append("  =  ", style=theme.MUTED)
        sum_line.append(human_bytes(ceiling), style=theme.AMBER)
        rows.append(("maximum", sum_line, None))

    rows += vm_snapshot_rows(info)

    if info.policy:
        rows.append(("policy", Text(info.policy.name, style=theme.INK), None))
        tags = info.policy.tags()
        if tags:
            # The rules on their own line as chips: the name is what the policy is called,
            # these are what it does, and running them into one sentence made the reader
            # parse a line they should be able to scan.
            rows.append((CONTINUED,
                         chips([(text, theme.role(POLICY_COLOURS[kind]))
                                for text, kind in tags]), None))
    return rows


def _rate(kbps: float) -> str:
    """Throughput in the unit that shows it. A busy-enough guest doing 10 KB/s reads as
    ``0.01 MB/s``, which is indistinguishable from idle at a glance."""
    if kbps >= 1024:
        return f"{kbps / 1024:.2f} MB/s"
    return f"{kbps:.0f} KB/s"


def vm_utilisation(session, row: dict, *, vm, layout) -> list:
    """Live CPU, memory, storage and throughput for one VM, for both surfaces.

    Each bar is a percentage of that VM's *own* allocation, which is the only reading that
    means anything here: 80% of two vCPUs and 80% of thirty-two are the same colour and
    the same problem. A powered-off VM reports zeroes, and a row of empty bars reads as
    "idle" rather than "off", so it says nothing at all.

    The command line had the three bars and stopped there. It gains **throughput** — the
    network and disk rates and the storage latency, which is the number that says whether
    the storage is coping — **pressure**, which appears only when the host is ballooning or
    swapping this guest, and **uptime**. Those are the rows you go looking for when the
    three bars have told you something is wrong, and they were on one surface only.

    `layout(long, short)` is the one thing that is layout here, and it is two decisions
    that cannot be separated: given the two forms of the figures it returns the form to
    print *and* how many cells the bar gets, because the prose has to give way before the
    bar does and the bar cannot be measured until the prose is settled. The command line
    always has the long form and a bar sized from the terminal; the page measures its pane.
    """
    from . import metrics
    from .errors import fault_text

    if vm is None or row.get("runtime.powerState") != "poweredOn":
        return [("UTILISATION", [])]
    try:
        live = metrics.vm_metrics(session, vm)
    except Exception as exc:  # noqa: BLE001 - counters must never break a page
        return [("UTILISATION", [(BLANK, Text(
            f"counters unavailable: {fault_text(exc)}", style=theme.MUTED), None)])]

    consumed = f"{live.consumed_mb / 1024:.1f} / {live.total_mb / 1024:.1f} GB"
    head = [
        f"{live.cpu_mhz / 1000:.2f} / {live.cpu_max_mhz / 1000:.2f} GHz",
        f"{live.active_mb / 1024:.1f} / {live.total_mb / 1024:.1f} GB",
    ]
    # The three figures are one shape — `used / total GB` — and nothing trails the third.
    # It carried "on the host" for a while, a gloss on a number that can exceed 100%; the
    # flat bar already says this one is not on the gradient, and a sentence on one line
    # of three made the block read as two kinds of row. Asked for: make it consistent.
    figures, cells = layout([*head, consumed], [*head, consumed])

    def bar(label, pct, detail, flat=False):
        # `flat` opts out of the usage gradient. A VM consuming all of its configured
        # memory is the normal steady state, not a warning — the same argument as the task
        # progress bar. Red that is always on stops meaning anything. The real
        # memory-pressure signals here are active%, ballooning and swapping.
        colour = theme.CYAN if flat else theme.gradient(pct)
        line = Text(f"{theme.bar_pct(pct, cells)}  ", style=colour)
        line.append(detail, style=theme.MUTED)
        return (label, line, None)

    out = [
        bar("cpu", live.cpu_pct, figures[0]),
        bar("mem active", live.active_pct, figures[1]),
        bar("mem consumed", live.consumed_pct, figures[2], flat=True),
    ]

    throughput = Text()
    throughput.append(f"net {_rate(live.net_kbps):<11}", style=theme.RATE)
    throughput.append(f"disk r {_rate(live.disk_read_kbps):<11}", style=theme.RATE)
    throughput.append(f"w {_rate(live.disk_write_kbps):<11}", style=theme.RATE)
    if live.latency_ms:
        # Latency is the number that says whether the storage is coping. Thresholds are
        # the usual ones: 20 ms is where guests start noticing.
        colour = (theme.GREEN if live.latency_ms < 10
                  else theme.ORANGE if live.latency_ms < 20 else theme.RED)
        throughput.append(f"{live.latency_ms:.0f} ms", style=colour)
    out.append(("throughput", throughput, None))

    # Ballooning or swapping means the host is under memory pressure and taking it out on
    # this guest. Silence is the normal case, so these rows only appear when they have
    # something to say.
    if live.balloon_mb or live.swapped_mb:
        pressure = Text()
        pressure.append(f"balloon {live.balloon_mb:,.0f} MB", style=theme.ORANGE)
        pressure.append(f"   swapped {live.swapped_mb:,.0f} MB",
                        style=theme.RED if live.swapped_mb else theme.MUTED)
        out.append(("pressure", pressure, None))

    if live.uptime_s:
        days, rest = divmod(live.uptime_s, 86400)
        hours, minutes = divmod(rest // 60, 60)
        uptime = f"{days}d {hours}h {minutes}m" if days else f"{hours}h {minutes}m"
        out.append(("uptime", Text(uptime, style=theme.INK), None))
    return [("UTILISATION", out)]


def vm_head(vm: dict, width: int = 26) -> Text:
    """One VM's first three columns: power, name, address.

    Every VM listing on either surface starts with these — a datastore's, a portgroup's, a
    vApp's, a cluster's, and the command line's plain one — and each had written them out.
    The columns after them are what the listings are actually *for* and differ; these do
    not, and lining them up regardless of how long a name is is the whole job.
    """
    glyph, style = theme.power_glyph(vm.get("runtime.powerState", ""))
    line = Text(f"{glyph} ", style=theme.hexed(style))
    # The width is a floor. It was `name[:width - 1]` padded to `width`, which is the
    # shape that cuts: a column sized to what fits and every value trimmed to reach it.
    # A name longer than the column pushes the address right on its own row instead —
    # and since every caller measures the column over all its rows, that only happens
    # when the pane itself has run out, which is the pane's business rather than ours.
    line.append(f"{vm.get('name', ''):<{width - 1}} ", style=theme.INK)
    address = vm.get("guest.ipAddress")
    line.append(f"{address or theme.DASH:<16}", style=theme.IP if address else theme.MUTED)
    return line


def vm_size(vm: dict) -> str:
    """A VM's memory, in the unit it is legible in.

    A 160 MB vCLS agent reading "0 GB" looks like missing data rather than a small VM. The
    page had this rule and the command line printed `{mb / 1024:.0f} GB` regardless, so
    every agent VM in a cluster listing was a zero.
    """
    memory = vm.get("config.hardware.memoryMB", 0) or 0
    return f"{memory / 1024:.0f} GB" if memory >= 1024 else f"{memory:.0f} MB"


def vm_list_rows(rows: list[dict], *, width: int, hosts: dict | None = None) -> list:
    """A list of VMs: power, name, address, vCPU, size, and where it is running.

    The columns give way from the right as the width falls, and the name never does: the
    host is in the table above it on a cluster page, and what an operator arrives here
    knowing is a name. The name column is measured against the names in it rather than cut
    at a number somebody picked — `vcfinstaller.vcf910latest.zpod.io` was cut at
    twenty-five characters on a pane with room for all of it.

    Two copies of this existed with the same columns and neither of the same rules: the
    command line's cut the name at a fixed 44, never dropped a column, printed every size
    in gigabytes, and had no host column at all. It gains all four.
    """
    if not rows:
        return []
    hosts = hosts or {}
    # No cap. `NAME_MAX` is the *listing* column's floor, chosen against one environment;
    # applied here as a ceiling it cut the one column this docstring promises never gives
    # way. The budget below is what gives way — a longer name spends the width, and vCPU,
    # then size, then the host column drop off the right in that order.
    name_col = max([0] + [len(r.get("name", "")) for r in rows]) + 2
    host_col = max([0] + [len(h) for h in hosts.values()])
    budget = width - name_col
    show_host = bool(hosts) and budget >= 16 + 9 + 9 + host_col
    show_size = budget >= 16 + 9 + 9
    show_cpu = budget >= 16 + 9

    out = []
    for vm in sorted(rows, key=lambda r: r.get("name", "").lower()):
        line = vm_head(vm, name_col)
        if show_cpu:
            line.append(f"{vm.get('config.hardware.numCPU', 0):>3} vCPU  ", style=theme.MUTED)
        if show_size:
            line.append(f"{vm_size(vm):>7}  ", style=theme.MUTED)
        if show_host:
            line.append(hosts.get(getattr(vm.get("runtime.host"), "_moId", ""), ""),
                        style=theme.MUTED)
        out.append((BLANK, line, None))
    return out


def vapp_member_rows(session, row: dict, *, width: int, settings=None) -> tuple[list, int]:
    """The VMs inside this vApp, with a bar each for CPU and memory where they fit.

    A vApp is a handful of VMs that were deployed together and are read together: "which
    member is working" is the question you open one to answer, and a column of percentages
    makes you do the comparison yourself. Falls back to the plain sizes on a narrow pane,
    the same way the cluster's per-host table does.

    Consumed goes third of the three: it is the steady state, and the pair that answers
    the question is CPU and active. It is drawn flat rather than on the usage gradient,
    because a VM consuming all of its configured memory is normal and a column that is
    always red stops meaning anything.

    The command line gains the **address** column — the same three columns every other VM
    listing on either surface starts with — and the `SIZE` heading over the two figures at
    the end, which it drew unlabelled.

    Returns ``(rows, member count)``.
    """
    from .objects import vm_consumed_pct, vm_cpu_pct, vm_mem_pct

    refs = {getattr(v, "_moId", "") for v in (row.get("vm") or [])}
    if not refs:
        return [(BLANK, Text("no VMs in this vApp", style=theme.MUTED), None)], 0
    try:
        rows = [r for r in inventory.rows_for(session, "vm") if r["moref"] in refs]
    except Exception as exc:  # noqa: BLE001
        log_absent("vapp member rows", exc)
        return [], 0

    rows.sort(key=lambda r: r.get("name", "").lower())
    # Measured, uncapped: the gauges below are sized from whatever is left, and drop from
    # three to two to none as a long name spends the row. A cut member name would be the
    # worse trade — the names are why you opened the vApp.
    name_col = max((len(r.get("name", "")) for r in rows), default=20) + 1

    # What `vm_head` draws before the bars start: the power glyph, the name, and the
    # address column. Measured from the same numbers rather than guessed, because a header
    # that is two cells out is worse than no header.
    prefix = 2 + name_col + 16
    # The two figures at the end, measured from the format that draws them rather than
    # counted by hand: a hand count of 15 was two short of the 17 cells `  2 vCPU     4 GB`
    # takes, so at 120 columns `vapp info` wrapped every member's `GB` onto a line of its
    # own and the `SIZE` heading sat two cells left of the figures under it.
    figures = len(f"{0:>3} vCPU  {'':>7}")
    spare = width - prefix - figures
    # Three bars where they fit, two where they do not, none on a narrow pane.
    columns = 3 if spare >= 3 * (theme.BAR_MIN + PCT_CELL) else 2
    cells = theme.bar_cells(spare // columns - PCT_CELL, settings)
    gauges = spare >= 2 * (theme.BAR_MIN + PCT_CELL)

    out = []
    if gauges:
        head = Text(" " * prefix)
        for name in ["CPU", "MEM ACTIVE", "MEM CONSUMED"][:columns]:
            head.append(f"{name:<{cells + PCT_CELL}}", style=theme.MUTED)
        head.append(f"{'SIZE':>{figures}}", style=theme.MUTED)
        out.append((BLANK, head, None))

    for vm in rows:
        line = vm_head(vm, name_col)
        if gauges:
            line.append(bar_cell(vm_cpu_pct(vm), bar_width=cells, pad=cells + PCT_CELL))
            line.append(bar_cell(vm_mem_pct(vm), bar_width=cells, pad=cells + PCT_CELL))
        if gauges and columns > 2:
            line.append(bar_cell(vm_consumed_pct(vm), bar_width=cells,
                                 pad=cells + PCT_CELL, colour=theme.CYAN))
        line.append(f"{vm.get('config.hardware.numCPU', 0):>3} vCPU  ", style=theme.MUTED)
        line.append(f"{vm_size(vm):>7}", style=theme.MUTED)
        out.append((BLANK, line, None))
    return out, len(rows)


def cluster_vm_rows(session, row: dict, *, width: int) -> tuple[list, int]:
    """Every VM in the cluster, by name, with the host it is running on.

    The per-host table answers "how loaded is each host"; this answers "what is in here",
    which is the other half of opening a cluster. Sorted by name rather than grouped by
    host, because you arrive knowing a VM name far more often than you arrive knowing
    which host it landed on.

    Returns ``(rows, hidden agent count)``.
    """
    prefix = row.get("path", "").rstrip("/") + "/"
    try:
        hosts = {r["moref"]: short_host(r.get("name", ""))
                 for r in inventory.rows_for(session, "h")
                 if r.get("path", "").startswith(prefix)}
    except Exception as exc:  # noqa: BLE001 - the rest of the page is still worth showing
        log_absent("cluster vm rows", exc)
        return [], 0
    rows, agents = cluster_vms(session, row)
    return vm_list_rows(rows, width=width, hosts=hosts), agents


# "  62%  " between a bar and the figures that follow it.
PCT_CELL = 7
# Everything in a per-host cell that is not the bar: the percentage and its gutter, plus
# the "123G" a memory cell carries. Column width is one of these plus the bar.
CPU_FIGURES = 6
# A memory cell is its bar and its percentage, and nothing else. The gigabytes were here —
# `75%  96G` per host, twice per row — and they are on the *host's* page now: the question
# a cluster's table answers is which host is fuller than its neighbours, and that is a
# percentage. The absolute figure is what you open one host to read.
MEM_FIGURES = CPU_FIGURES
NET_COL = 9
# `5d`, `22h`, `365d`, right-aligned under its own heading.
UPTIME_COL = 5


def _load_pct(part: float, whole: float) -> float:
    return 0.0 if not whole else max(0.0, min(100.0, part / whole * 100))


def bar_cell(pct: float, suffix: str = "", bar_width: int = 6, pad: int = 0,
             colour: str = "") -> Text:
    """A bar and its percentage as a fixed-width table cell, with no label of its own.

    Used where a column header names the metric, so repeating it on every row would be
    thirteen wasted cells per host and one more thing between the eye and the numbers.

    ``colour`` opts out of the usage gradient, for a column where a high number is the
    normal state rather than a warning — consumed memory being the case that matters.
    """
    out = Text()
    # Three digits is all a percentage needs, and the cell it saves becomes the gutter
    # between this column and the next.
    out.append(theme.bar_pct(pct, bar_width), style=colour or theme.gradient(pct))
    if suffix:
        out.append(f" {suffix:>4}", style=theme.MUTED)
    if pad:
        out.append(" " * max(1, pad - out.cell_len))
    return out


def _gauge(label: str, pct: float, suffix: str = "", width: int = 6) -> Text:
    """One labelled bar, coloured by the shared usage gradient.

    Three of these sit side by side on a host row, so it is deliberately narrow: the
    comparison being made is between hosts down the column, not between metrics across it.
    """
    out = Text(f"{label} ", style=theme.MUTED)
    out.append(theme.bar_pct(pct, width), style=theme.gradient(pct))
    if suffix:
        out.append(f" {suffix:>4}", style=theme.MUTED)
    out.append("  ")
    return out


def host_table_fit(hosts, *, width: int, settings=None) -> tuple[int, int, bool]:
    """`(bar cells, the width the one-line table needs, whether it fits)`.

    Three bars share a host row, so the space is split three ways before the setting and
    the bounds are applied — otherwise each bar would claim the whole pane.
    """
    offset = 3 + max([14] + [_cells(name) for name, *_ in hosts]) + 2
    fixed = NET_COL + UPTIME_COL + CPU_FIGURES + 2 * MEM_FIGURES
    share = (width - offset - fixed) // 3
    cells = theme.bar_cells(share, settings)
    needed = offset + fixed + 3 * cells
    return cells, needed, width >= needed


def _host_rows(hosts, cells: int) -> list:
    """One row per host: HOST · CPU · MEM CONSUMED · MEM ACTIVE · NET · UP.

    Uptime is a column with a heading over it, at the end where the eye lands after the
    numbers. It rode beside the host's name for one release — untitled, which is how it
    was reported — because a column costs cells the three bars did not have; the cells came
    from `MB/s`, said once under the table instead of on every row.
    """
    cpu_col, mem_col = cells + CPU_FIGURES, cells + MEM_FIGURES
    header = Text(
        f"{'CPU':<{cpu_col}}{'MEM CONSUMED':<{mem_col}}{'MEM ACTIVE':<{mem_col}}"
        f"{'NET':<{NET_COL}}{'UP':>{UPTIME_COL}}",
        style=theme.MUTED,
    )
    rows = [("HOST", header, None)]
    for name, sample, consumed_pct, active_pct, mark, uptime in hosts:
        line = bar_cell(sample.cpu_pct, bar_width=cells, pad=cpu_col)
        line.append(bar_cell(consumed_pct, bar_width=cells, pad=mem_col))
        line.append(bar_cell(active_pct, bar_width=cells, pad=mem_col))
        line.append(f"{f'{sample.net_kbps / 1024:.1f} MB/s':<{NET_COL}}", style=theme.RATE)
        line.append(f"{uptime:>{UPTIME_COL}}", style=theme.MUTED)
        rows.append((_label(mark, name), line, None))
    return rows


def _cells(label) -> int:
    """How wide a label is, whether it was written as text or as a coloured `Text`."""
    return label.cell_len if isinstance(label, Text) else len(str(label))


# The ink for each HA mark lives in `objects`, beside the marks themselves, because the
# cluster listing's HA column draws from the same table. Read through the module rather
# than copied here: two of these would be one release away from disagreeing about what a
# secondary looks like.


def _label(mark: str, name: str) -> Text:
    """`esxi13(*)` — the host, and what HA has it doing.

    The mark rides in the label column rather than a column of its own: it is one cell and
    it belongs to the name, and a column headed `HA` holding one character per host is
    three wasted cells and a heading that has to be explained anyway. The label column is
    measured from its longest entry and has a floor of fourteen, so on ordinary host names
    the mark is free.
    """
    from .objects import HA_INK

    out = Text(name, style=theme.MUTED)
    if mark:
        out.append("(", style=theme.MUTED)
        out.append(mark, style=theme.role(HA_INK.get(mark, "MUTED")))
        out.append(")", style=theme.MUTED)
    return out


def _host_rows_narrow(hosts) -> list:
    """The same four metrics over two lines, for a pane too narrow for the table.

    The continuation is indented two cells rather than aligned under the value column:
    matching that column costs sixteen more and puts the line straight back off the edge.
    What has to line up is the same metric down the column, host against host.
    """
    rows = []
    for name, sample, consumed_pct, active_pct, mark, uptime in hosts:
        first = _gauge("cpu", sample.cpu_pct, width=5)
        first.append(f"net {sample.net_kbps / 1024:>5.1f} MB/s", style=theme.RATE)
        first.append(f"   up {uptime}", style=theme.MUTED)

        second = Text("  ")
        second.append(_gauge("cons", consumed_pct, f"{sample.mem_consumed_gb:.0f}G", width=5))
        second.append(_gauge("act", active_pct, f"{sample.mem_active_gb:.0f}G", width=5))

        rows.append((_label(mark, name), first, None))
        rows.append((BLANK, second, None))
    return rows


def cluster_load(session, row: dict, *, bar_cells: int, width: int, settings=None) -> list:
    """UTILISATION and PER HOST — what a cluster is doing, for both surfaces.

    Both read the same roll-up. What differed was how much of it reached the reader.

    The command line printed four rows and then a flat list of hosts — a name, a CPU
    percentage and two GB figures. It gains:

    * the sentence under the four rows. `consumed` and `active` are the pair this section
      exists for and the gap between them is the answer; two figures in a column and no
      word about what separates them is a reading exercise;
    * the per-host **table**, with a header naming its columns, a **bar** in each — the
      whole point of the pair is a gap, and a gap is something you should be able to *see*
      — and the **network** column, which it did not have at all;
    * the note that says the percentages are of each host's own memory, not of the
      cluster's, which is the misreading the column invites.

    It also loses one thing worth naming: its host figures were absolute GB and are now
    percentages with the GB beside them. Comparing four hosts by arithmetic is what the
    bars are there to stop.

    `width` is what the surface has for a full-width row; the table gives way to a
    two-line form when it genuinely will not fit, because a wrapped row is worse than a
    deliberate second line.
    """
    from . import metrics

    try:
        live = metrics.cluster_metrics(session, row)
    except Exception as exc:  # noqa: BLE001 - a page is still worth drawing without its counters
        return [("UTILISATION", [("error", Text(str(exc), style=theme.RED), None)]),
                ("PER HOST", [])]
    if not live.total_mem_gb:
        return [("UTILISATION", []), ("PER HOST", [])]

    usage = [
        ("cpu",
         Text(f"{theme.bar_pct(live.cpu_pct, bar_cells)}  ",
              style=theme.gradient(live.cpu_pct))
         + Text(f"{live.used_cpu_mhz / 1000:.1f} / {live.total_cpu_mhz / 1000:.0f} GHz",
                style=theme.MUTED), None),
        ("mem consumed",
         Text(f"{theme.bar_pct(live.consumed_pct, bar_cells)}  ",
              style=theme.gradient(live.consumed_pct))
         + Text(f"{live.consumed_mem_gb:.0f} / {live.total_mem_gb:.0f} GB",
                style=theme.MUTED), None),
        ("mem active",
         Text(f"{theme.bar_pct(live.active_pct, bar_cells)}  ",
              style=theme.gradient(live.active_pct))
         + Text(f"{live.active_mem_gb:.0f} / {live.total_mem_gb:.0f} GB",
                style=theme.MUTED), None),
        ("network", f"{live.net_kbps / 1024:.1f} MB/s across the cluster", None),
        (BLANK,
         Text("consumed is what hosts handed out; active is what guests are touching "
              "— a wide gap means reclaimable memory", style=theme.MUTED), None),
    ]

    # HA's own view of each host, and how long it has been up. Both are on the host row
    # the metrics were rolled up from; the roll-up carries neither, so they are matched
    # back by name from the same cached read `cluster_hosts` does.
    from .objects import ha_marker, uptime_short

    facts = {r.get("name", ""): r for r in cluster_hosts(session, row)}

    # Every host in a cluster shares a domain, so the short name is what distinguishes
    # them — and those cells are what the gauges need.
    hosts = []
    for name, sample, _capacity, memory_gb in live.hosts:
        fact = facts.get(name, {})
        mark, _why = ha_marker(fact)
        hosts.append((
            short_host(name), sample,
            _load_pct(sample.mem_consumed_gb, memory_gb),
            _load_pct(sample.mem_active_gb, memory_gb),
            mark, uptime_short(fact.get("summary.quickStats.uptime")),
        ))
    cells, _needed, one_line = host_table_fit(hosts, width=width, settings=settings)
    per_host = _host_rows(hosts, cells) if one_line else _host_rows_narrow(hosts)
    per_host.append((BLANK,
                     Text(f"% of each host's own memory · total {live.total_mem_gb:.0f} GB",
                          style=theme.MUTED), None))
    per_host += _ha_legend(hosts)
    return [("UTILISATION", usage), ("PER HOST", per_host)]


def _ha_legend(hosts) -> list:
    """What the mark in front of a host's name means, and only where there is one.

    Under the table rather than in a column header, because it explains one cell and a
    header explaining a cell is a header the reader has to hold. Muted, like the line above
    it: the marks are for glancing at, and a legend that competes with them for attention
    has made the table harder to read rather than easier.
    """
    marks = {mark for *_rest, mark, _uptime in hosts if mark}
    said: list[tuple[str, str]] = [
        (mark, word) for mark, word in (("*", "HA primary"), ("-", "secondary"))
        if mark in marks]
    if "!" in marks:
        said.append(("!", "not participating — see the host"))
    if not said:
        return []

    from .objects import HA_INK

    line = Text()
    for mark, word in said:
        if line:
            line.append(" · ", style=theme.MUTED)
        # The mark in the ink it is drawn in on the rows above, which is what makes this a
        # legend rather than a sentence about one.
        line.append(mark, style=theme.role(HA_INK.get(mark, "MUTED")))
        line.append(f" {word}", style=theme.MUTED)
    return [(BLANK, line, None)]


def evacuation_rows(session, row: dict) -> list:
    """What entering maintenance mode would involve, before you ask for it.

    vCenter tells you a VM cannot be migrated at the moment it fails to migrate it, with
    the host half evacuated and DRS retrying. The reasons that account for almost all of it
    are knowable in advance, which is what this reads.

    Written twice, and the two had drifted into different sentences for the same facts —
    one said "no other host in this cluster", the other added "to move anything to"; one
    noted that powered-off VMs stay registered and the other did not; one elided a long VM
    name and the other cut it. The page's wording won everywhere it said more.
    """
    from . import hostinfo, theme

    try:
        plan = hostinfo.evacuation(session, row)
    except Exception as exc:  # noqa: BLE001 - a pre-flight that fails is not an error page
        log_absent("evacuation rows", exc)
        return []
    if not plan.peers:
        return [(BLANK, Text("no other host in this cluster to move anything to",
                             style=theme.ORANGE), None)]

    vms = Text(f"{plan.running} running", style=theme.INK)
    if plan.stopped:
        vms.append(f" · {plan.stopped} off", style=theme.MUTED)
        vms.append("   powered-off VMs stay registered here", style=theme.MUTED)
    rows = [("vms to move", vms, None)]

    memory = Text(f"{plan.memory_needed / 1024:.0f} GB", style=theme.INK)
    memory.append(f" needed · {plan.memory_free / 1024:.0f} GB free on "
                  f"{plural(plan.peers, 'other host')}", style=theme.MUTED)
    if not plan.fits:
        memory.append("   will not fit", style=theme.RED)
    rows.append(("memory", memory, theme.GREEN if plan.fits else None))

    if not plan.blocked:
        rows.append(("blocked", Text(f"{theme.OK} nothing stops these VMs moving",
                                     style=theme.GREEN), None))
        return rows

    rows.append(("blocked", Text(f"{len(plan.blocked)} cannot move", style=theme.RED), None))
    # Eight rows at most, with the count above saying how many there are — but each name
    # whole. Which VM is blocked is the answer; a cut name is a riddle beside a reason.
    shown = plan.blocked[:8]
    name_col = max([32, *(len(name) + 2 for name, _why in shown)])
    for name, why in shown:
        line = Text(f"{name:<{name_col}}", style=theme.INK)
        line.append(why, style=theme.ORANGE)
        rows.append((CONTINUED, line, None))
    return rows


# ── datastore clusters ───────────────────────────────────────────────────────
# The page was on the screen only: the TUI drew a datastore cluster's capacity, its Storage
# DRS configuration and its members, and `info` had no answer for the type at all. The
# sections are here for the same reason every other type's are — so the two surfaces cannot
# describe one object differently — and the fitting is passed in, because that is the one
# part they genuinely disagree about.

# The indent a page row is drawn at, on both surfaces. Sized here so a block that budgets
# its own width does not have to import a TUI module to find out.
ROW_INDENT = 3


def pod_blocks(session, row: dict, *, width: int, cells_for) -> list:
    """A datastore cluster: what it holds, how full it is, and how SDRS treats it.

    `cells_for(reserved)` is the surface's bar budget — the pane on one, the terminal on
    the other — exactly as `vm_storage_rows` takes it. Everything else is the same
    decision on both, and it was written on one.
    """
    capacity = row.get("summary.capacity", 0) or 0
    free = row.get("summary.freeSpace", 0) or 0
    pct = ((capacity - free) / capacity * 100) if capacity else 0

    children = row.get("childEntity") or []
    # Membership by the name each datastore already carries, not by resolving the pod's
    # `childEntity` refs. The two agree, and this one also holds in the recording the
    # pictures are taken from: a list of managed objects is recorded as its length, so the
    # page went looking for three datastores, matched none of them, and drew no members at
    # all — for as long as the fixture has had a datastore cluster in it.
    try:
        stores = [r for r in inventory.rows_for(session, "ds")
                  if r.get("_cluster") == row.get("name")]
    except Exception as exc:  # noqa: BLE001 - a page without its members still draws
        log_absent("datastore cluster members", exc)
        stores = []

    short = {r.get("name", "?"): "{} / {}".format(
        human_bytes(r.get("summary.freeSpace", 0) or 0),
        human_bytes(r.get("summary.capacity", 0) or 0)) for r in stores}
    long = {r.get("name", "?"): "{} free of {}".format(
        human_bytes(r.get("summary.freeSpace", 0) or 0),
        human_bytes(r.get("summary.capacity", 0) or 0)) for r in stores}

    def cells_beside(label_width: int, values) -> int:
        longest = max((len(str(value)) for value in values), default=0)
        return cells_for(ROW_INDENT + label_width + PCT_CELL + longest)

    # Measured like the other name columns, then capped so a minimum bar and the compact
    # figures still fit: a fixed 27 put this line four cells past the pane on an 80-column
    # terminal, where the datastore names happen to be long.
    room = width - ROW_INDENT - PCT_CELL - theme.BAR_MIN - max(
        (len(f) for f in short.values()), default=0)
    name_width = max(12, min(max((len(n) for n in short), default=0) + 1, room))

    # The readable figures, or the compact ones when they cost the bar.
    figures = long if cells_beside(name_width, long.values()) > theme.BAR_MIN else short
    cells = cells_beside(name_width, figures.values())

    members = []
    for store in sorted(stores, key=lambda r: r.get("name", "").lower()):
        store_capacity = store.get("summary.capacity", 0) or 0
        store_free = store.get("summary.freeSpace", 0) or 0
        used = ((store_capacity - store_free) / store_capacity * 100) if store_capacity else 0
        line = Text(f"{theme.elide(store.get('name', '?'), name_width - 1):<{name_width}}",
                    style=theme.INK)
        line.append(f"{theme.bar_pct(used, cells)}  ", style=theme.gradient(used))
        line.append(figures[store.get("name", "?")], style=theme.MUTED)
        members.append(("", line, None))

    return [
        ("CAPACITY", [
            ("datastores", str(len(children)), None),
            ("capacity", human_bytes(capacity), None),
            ("free", human_bytes(free),
             theme.free_space((free / capacity * 100) if capacity else None)),
            ("used", f"{theme.bar(pct, cells_for(BARE_ROW_RESERVE))} {pct:.0f}%",
             theme.gradient(pct)),
        ]),
        ("STORAGE DRS", pod_sdrs_rows(row)),
        (f"DATASTORES ({len(members)})", members),
    ]


# A page row with a label column and a percentage after the bar, and nothing else on it.
BARE_ROW_RESERVE = ROW_INDENT + 16 + len(" 100%")


def pod_sdrs_rows(row: dict) -> list:
    """Storage DRS configuration — the reason this is a cluster and not a folder."""
    config = row.get("podStorageDrsEntry.storageDrsConfig.podConfig")
    if config is None:
        return [("", Text("not available", style=theme.MUTED), None)]

    enabled = bool(getattr(config, "enabled", False))
    rows = [("enabled", "yes" if enabled else "no", theme.state_colour(enabled))]
    if not enabled:
        return rows

    behaviour = str(getattr(config, "defaultVmBehavior", "") or "?")
    space = getattr(config, "spaceLoadBalanceConfig", None)
    io_config = getattr(config, "ioLoadBalanceConfig", None)
    rows += [
        ("automation", behaviour,
         theme.GREEN if behaviour == "automated" else theme.ORANGE),
        ("keep vmdks together",
         "yes" if getattr(config, "defaultIntraVmAffinity", False) else "no", None),
        ("io load balancing",
         "yes" if getattr(config, "ioLoadBalanceEnabled", False) else "no",
         theme.state_colour(bool(getattr(config, "ioLoadBalanceEnabled", False)))),
    ]
    if space is not None:
        threshold = getattr(space, "spaceUtilizationThreshold", None)
        if threshold is not None:
            rows.append(("space threshold", f"{threshold}% used before it moves things",
                         None))
    if io_config is not None:
        latency = getattr(io_config, "ioLatencyThreshold", None)
        if latency is not None:
            rows.append(("io latency threshold", f"{latency} ms", None))
    return rows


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
        ("dns name", row.get("guest.hostName", "")),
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
