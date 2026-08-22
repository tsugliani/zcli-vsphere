"""Every detail page, drawn and as JSON.

`info` for eight object types and the payload `--json` returns for each — one subject, in
one file, because they are two renderings of the same page and a section added to one has
to appear in the other. A test compares them per type and fails when it does not.

Split out of `inv_cmds.py`, which was 3,664 lines covering nine subjects. The section
markers it used to carry are the seams this follows."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, objects, render, theme
from ..log import absent as log_absent
from ..objects import TYPES, human_bytes
from .apps import (
    cluster_app,
    ds_app,
    host_app,
    net_app,
    pool_app,
    vapp_app,
    vm_app,
)
from .inv_cmds import listed

SECTION_HELP = "Only these sections, repeatable. `--section ?` lists them."


# ── info ─────────────────────────────────────────────────────────────────────


def _identity(row: dict) -> list[tuple[str, Text]]:
    """Both identifiers, always. A power user pastes a moref into a REST call or a
    support ticket, so it is never hidden behind a flag."""
    return [
        render.kv("path", row.get("path", "")),
        render.kv("moref", row.get("moref", "")),
    ]


@vm_app.command("info")
def vm_info(
    ctx: typer.Context,
    ref: str,
    section: list[str] = typer.Option(None, "--section", "-s", help=SECTION_HELP),
) -> None:
    """Everything about one VM, in fixed sections."""
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    row = inventory.resolve_one(session, ref, "vm")
    spec = TYPES["vm"]
    blocks = _pick_sections(_vm_blocks(row, session), section)

    if state.as_json:
        payload = render.json_row(spec, row)
        payload["uuid"] = row.get("config.uuid")
        payload["instanceUuid"] = row.get("config.instanceUuid")
        payload["annotation"] = row.get("config.annotation")
        payload["sections"] = _sections_payload(session, row, blocks)
        render.print_json(payload)
        return

    glyph, style = theme.power_glyph(row.get("runtime.powerState", ""))
    state_text = {
        "poweredOn": "powered on",
        "poweredOff": "powered off",
        "suspended": "suspended",
    }.get(row.get("runtime.powerState", ""), "unknown")

    out = render.console()
    subtitle = Text(f"{glyph} {state_text}", style=style)
    subtitle.append(f"        {row.get('path', '')}", style="muted")
    out.print()
    out.print(Padding(render.panel(row.get("name", "?"), subtitle), (0, 0, 0, 2)))
    render.sections(blocks)


def _vm_blocks(row: dict, session) -> list:
    """Every section the VM page has, in the page's order.

    Reported as a rule after the host: the page is the source of truth for how much is
    known about an object and the CLI has to carry all of it, because the CLI is the
    surface you can diff between two VMs and feed to something else.
    """
    from .. import pageview

    vm = row.get("obj")
    cpu = row.get("config.hardware.numCPU", 0)
    cores = row.get("config.hardware.numCoresPerSocket", 1)
    memory_mb = row.get("config.hardware.memoryMB", 0)
    host = row.get("runtime.host")
    host_name = session.path(host._moId).rsplit("/", 1)[-1] if host else theme.DASH

    return [
        (
            "IDENTITY",
            _vm_flag_rows(session, row) + [
                render.kv("guest os", row.get("config.guestFullName", theme.DASH)),
                render.kv("hostname", row.get("guest.hostName", theme.DASH)),
                render.kv("ip", row.get("guest.ipAddress", theme.DASH)),
                render.kv(
                    "firmware",
                    f"{row.get('config.firmware', '?')} · hardware {row.get('config.version', '?')}",
                ),
                render.kv("annotation", (row.get("config.annotation") or "").split("\n")[0]),
            ],
        ),
        ("UTILISATION", _vm_utilisation_rows(session, row)),
        ("VMWARE TOOLS", [(label or None, _as_cli_text(value, style))
                          for label, value, style in pageview.tools_rows(row, vm)]),
        (
            "PLACEMENT",
            [
                render.kv("host", host_name),
                render.kv("folder", row.get("path", "").rsplit("/", 1)[0]),
            ],
        ),
        # What the VM *has*, not what it is using: the bars were here as well as in
        # UTILISATION two sections above, saying the same thing twice from the same
        # counters — and the second telling was the rougher one, against a nominal
        # 2 GHz per vCPU rather than the host's real clock.
        (
            "RESOURCES",
            [
                render.kv("cpu", f"{cpu} vCPU · {cores} core/socket"),
                render.kv("memory", f"{memory_mb / 1024:.0f} GB" if memory_mb >= 1024
                          else f"{memory_mb} MB"),
                render.kv(
                    "hot-add",
                    f"cpu {'enabled' if row.get('config.cpuHotAddEnabled') else 'disabled'}"
                    f" · memory {'enabled' if row.get('config.memoryHotAddEnabled') else 'disabled'}",
                ),
            ],
        ),
        ("NETWORK", _vm_nic_rows(session, vm)),
        ("STORAGE", _vm_storage_rows(session, row) + _vm_cdrom_rows(row)),
        ("GUEST FILESYSTEMS", _vm_mount_rows(session, row)),
        ("OVF PROPERTIES", _vm_property_rows(vm)),
        ("IDS", _identity(row) + [render.kv("uuid", row.get("config.uuid", theme.DASH))]),
    ]


def _vm_utilisation_rows(session, row: dict) -> list:
    """Live counters for one VM, as percentages of its own allocation.

    A powered-off VM reports zeroes, and a row of empty bars reads as idle rather than
    off — so it says nothing at all, exactly as the page does.
    """
    from .. import metrics
    from ..errors import fault_text

    vm = row.get("obj")
    if vm is None or row.get("runtime.powerState") != "poweredOn":
        return []
    try:
        live = metrics.vm_metrics(session, vm)
    except Exception as exc:  # noqa: BLE001 - counters must never break a page
        return [render.kv("counters", f"unavailable: {fault_text(exc)}", "muted")]

    cells = _cli_bar_cells(30)

    def bar(pct, detail, flat=False):
        return (Text(f"{theme.bar_pct(pct, cells)}  ",
                     style=theme.CYAN if flat else theme.gradient(pct))
                + Text(detail, style="muted"))

    return [
        ("cpu", bar(live.cpu_pct,
                    f"{live.cpu_mhz / 1000:.2f} / {live.cpu_max_mhz / 1000:.2f} GHz")),
        ("mem active", bar(live.active_pct,
                           f"{live.active_mb / 1024:.1f} / {live.total_mb / 1024:.1f} GB")),
        ("mem consumed", bar(live.consumed_pct,
                             f"{live.consumed_mb / 1024:.1f} / {live.total_mb / 1024:.1f} GB"
                             " on the host", flat=True)),
    ]


def _vm_nic_rows(session, vm) -> list:
    """The VM's network cards, the way the page lists them: where, how, and connected."""
    from .. import ops

    if vm is None:
        return []
    try:
        cards = list(ops.nics(vm))
    except Exception as exc:  # noqa: BLE001
        return [render.kv("error", str(exc), "crit")]
    width = min(max((len(ops.network_name(session, d)) for d in cards), default=18) + 2, 34)
    out = []
    for device in cards:
        connected = bool(device.connectable and device.connectable.connected)
        line = Text(f"{ops.network_name(session, device):<{width}}", style=theme.INK)
        line.append(f"{ops.backing_kind(device):<6}", style="muted")
        line.append(f"{device.macAddress or theme.DASH:<19}", style=theme.MAC)
        line.append("connected" if connected else "disconnected",
                    style="ok" if connected else "warn")
        out.append((ops.nic_label(device), line))
    return out


def _vm_property_rows(vm) -> list:
    """The OVF properties a VM was deployed with. A password is never printed."""
    from .. import ops

    if vm is None:
        return []
    try:
        properties = ops.vapp_properties(vm)
    except Exception as exc:  # noqa: BLE001
        log_absent("vm property rows", exc)
        return []
    return [render.kv(key, "(withheld)" if "password" in key.lower() else (value or theme.DASH))
            for key, value, _label in properties]


def _pct(used, total) -> float:
    return (used / total * 100) if total else 0.0


def _section_names(blocks) -> list[str]:
    """A section's name for the command line: its heading, as something typeable.

    `VIRTUAL MACHINES (44)` becomes `virtual-machines` — the count is a fact about today,
    not part of a name. Not the first word either: a host has both `STORAGE ADAPTERS` and
    `STORAGE DEVICES`, and two sections answering to `storage` is a filter that cannot be
    used for the one thing anybody would filter a host's storage for.
    """
    return [str(title).split("(")[0].strip().lower().replace(" ", "-")
            for title, _ in blocks]


def _pick_sections(blocks, wanted: list[str] | None):
    """Filter the blocks to what was asked for, or explain what there was to ask for."""
    from ..errors import UsageError

    names = _section_names(blocks)
    if not wanted:
        return blocks
    wanted = listed(wanted)
    if any(item.strip() in ("?", "list") for item in wanted):
        raise UsageError("sections on this object: " + ", ".join(names))
    chosen: list[str] = []
    for item in wanted:
        key = item.strip().lower().replace(" ", "-")
        if key in names:
            chosen.append(key)
            continue
        # An unambiguous prefix is the name: `-s vmk` is not worth refusing, and `-s
        # storage` on a host is worth refusing rather than guessing which of the two.
        near = [name for name in names if name.startswith(key)]
        if len(near) == 1:
            chosen.append(near[0])
        elif near:
            raise UsageError(f"{item!r} matches {' and '.join(near)} — say which")
        else:
            raise UsageError(
                f"no section {item!r} on this object — there is: " + ", ".join(names))
    picked = [block for block, name in zip(blocks, names, strict=True) if name in chosen]
    # A section that was asked for by name prints even when it is empty. Unasked-for empty
    # sections are dropped — a host with no vApps should not have a heading about them —
    # but silence in answer to a direct question is indistinguishable from a command that
    # did not work, and the reader has no way to tell which they got.
    return [(title, rows or [(None, Text("nothing to report", style="muted"))])
            for title, rows in picked]


# ── the machine form of a page ───────────────────────────────────────────────
#
# `--json` used to serialise the *printed* sections: the same rows the page draws, with
# their bars, their box-drawing and their joined strings. `"used": "█░░░░░░░░░  18%"` is a
# picture of a number, and a program reading it has to parse a drawing.
#
# So a type that has been converted builds its payload from the same sources the display
# rows come from — the collected row, the batched reads, the shared pageview helpers — and
# never from the text. Types not yet converted fall through to the old behaviour rather
# than losing their sections; `SECTION_DATA` is the list of the ones that have.


def _vm_list_data(vms: list[dict]) -> list[dict]:
    """The VMs attached to something, as records rather than as a drawn column."""
    return [
        {
            "name": vm.get("name"),
            "moref": vm.get("moref"),
            "path": vm.get("path"),
            "power": vm.get("runtime.powerState"),
            "ip": vm.get("guest.ipAddress"),
            "cpu": vm.get("config.hardware.numCPU"),
            "memory_mb": vm.get("config.hardware.memoryMB"),
        }
        for vm in vms
    ]


def _ds_data(session, row: dict) -> dict:
    """A datastore's sections, in values."""
    from .. import inventory, pageview
    from .. import storage as storage_info

    capacity = row.get("summary.capacity") or 0
    free = row.get("summary.freeSpace") or 0
    used = capacity - free
    out: dict = {
        "capacity": {
            "type": row.get("summary.type"),
            "capacity_bytes": capacity or None,
            "free_bytes": free or None,
            "used_bytes": used or None,
            "used_percent": round(used / capacity * 100, 1) if capacity else None,
            "uncommitted_bytes": row.get("summary.uncommitted"),
        },
        "attached": {
            "vms": len(row.get("vm") or []),
            "hosts": len(row.get("host") or []),
            "accessible": bool(row.get("summary.accessible")),
        },
    }

    refs = {getattr(v, "_moId", None) for v in (row.get("vm") or [])}
    if refs:
        try:
            vms = [v for v in inventory.rows_for(session, "vm") if v["moref"] in refs]
            breakdown = storage_info.datastore_breakdown(session, row, vms)
        except Exception as exc:  # noqa: BLE001 - a section that cannot be read is absent, not fatal
            log_absent("ds data", exc)
            breakdown = None
        if breakdown is not None:
            out["where-the-space-went"] = {
                "virtual_disks_bytes": breakdown.disks,
                "snapshots_bytes": breakdown.snapshots,
                "swap_bytes": breakdown.swap,
                "logs_config_bytes": breakdown.other,
                "unattributed_bytes": max(0, breakdown.used - breakdown.attributed),
                "used_bytes": breakdown.used,
                "vms_counted": breakdown.vms,
            }

    out["virtual-machines"] = _vm_list_data(pageview.attached_vms(session, row))
    return out


def _vm_data(session, row: dict) -> dict:
    """A VM's sections, in values.

    Every figure here is read from the same place the printed row reads it — the collected
    properties, `metrics.vm_metrics`, `storage.vm_storage`, `ops.nics` — so the two forms
    cannot disagree about a number. What they no longer share is the *formatting*: bytes
    stay bytes, a percentage is a number, and a bar is a thing a terminal draws rather than
    a thing an API returns.
    """
    from .. import metrics, ops, pageview
    from .. import storage as storage_info

    vm = row.get("obj")
    host = row.get("runtime.host")
    memory_mb = row.get("config.hardware.memoryMB") or 0
    out: dict = {
        "identity": {
            "guest_os": row.get("config.guestFullName"),
            "hostname": row.get("guest.hostName"),
            "ip": row.get("guest.ipAddress"),
            "firmware": row.get("config.firmware"),
            "hardware_version": row.get("config.version"),
            "power": row.get("runtime.powerState"),
            "annotation": row.get("config.annotation") or None,
            "template": bool(row.get("config.template")),
        },
        "placement": {
            "host": session.path(host._moId).rsplit("/", 1)[-1] if host else None,
            "host_moref": getattr(host, "_moId", None),
            "folder": row.get("path", "").rsplit("/", 1)[0] or None,
        },
        "resources": {
            "cpu": {
                "vcpu": row.get("config.hardware.numCPU"),
                "cores_per_socket": row.get("config.hardware.numCoresPerSocket"),
                "usage_mhz": row.get("summary.quickStats.overallCpuUsage"),
                "hot_add": bool(row.get("config.cpuHotAddEnabled")),
            },
            "memory": {
                "configured_mb": memory_mb or None,
                "active_mb": row.get("summary.quickStats.guestMemoryUsage"),
                "hot_add": bool(row.get("config.memoryHotAddEnabled")),
            },
        },
        "vmware-tools": {
            # vCenter's own enum values, not the words the page decodes them into: a
            # script testing for `guestToolsNeedUpgrade` should not have to match on the
            # English for it.
            "status": row.get("guest.toolsRunningStatus"),
            "version": row.get("guest.toolsVersion"),
            "version_status": row.get("guest.toolsVersionStatus2"),
            "family": getattr(getattr(vm, "guest", None), "guestFamily", None),
            "guest_operations": row.get("guest.toolsRunningStatus") == "guestToolsRunning",
            # `(address, where)` from the shared reader, split into the two things it is:
            # `10.0.0.4/24` on `VM Network`, rather than one string with spaces in it.
            "addresses": [
                {"address": address, "on": where or None}
                for address, where in pageview.guest_addresses(
                    getattr(vm, "guest", None))
            ],
        },
    }

    if row.get("runtime.powerState") == "poweredOn" and vm is not None:
        try:
            live = metrics.vm_metrics(session, vm)
        except Exception as exc:  # noqa: BLE001 - counters never break a payload
            log_absent("vm data", exc)
            live = None
        if live is not None:
            out["utilisation"] = {
                "cpu": {"percent": round(live.cpu_pct, 1), "mhz": live.cpu_mhz,
                        "max_mhz": live.cpu_max_mhz},
                "memory": {
                    "active_mb": live.active_mb, "consumed_mb": live.consumed_mb,
                    "total_mb": live.total_mb,
                    "active_percent": round(live.active_pct, 1),
                    "consumed_percent": round(live.consumed_pct, 1),
                },
            }

    if vm is not None:
        try:
            cards = list(ops.nics(vm))
        except Exception as exc:  # noqa: BLE001
            log_absent("vm data", exc)
            cards = []
        out["network"] = [
            {
                "label": ops.nic_label(device),
                "network": ops.network_name(session, device),
                "backing": ops.backing_kind(device),
                "mac": device.macAddress,
                "connected": bool(device.connectable and device.connectable.connected),
            }
            for device in cards
        ]

        try:
            info = storage_info.vm_storage(session, vm)
        except Exception as exc:  # noqa: BLE001
            log_absent("vm data", exc)
            info = None
        if info is not None:
            out["storage"] = {
                "configured_bytes": info.configured,
                "committed_bytes": info.committed,
                "uncommitted_bytes": info.uncommitted,
                "disk_bytes": info.disk_bytes,
                "swap_bytes": info.swap_bytes,
                "snapshot_bytes": info.snapshot_bytes,
                "other_bytes": info.other_bytes,
                "measured": info.layout_read,
                "policy": ({"name": info.policy.name, "rules": dict(info.policy.rules)}
                           if info.policy else None),
            }
            out["guest-filesystems"] = [
                {"mount": mount.path, "capacity_bytes": mount.capacity,
                 "free_bytes": mount.free, "used_bytes": mount.used,
                 "used_percent": round(mount.used / mount.capacity * 100, 1)
                 if mount.capacity else None}
                for mount in info.mounts
            ]

        try:
            properties = ops.vapp_properties(vm)
        except Exception as exc:  # noqa: BLE001
            log_absent("vm data", exc)
            properties = []
        if properties:
            out["ovf-properties"] = {
                key: ("(withheld)" if "password" in key.lower() else value)
                for key, value, _label in properties
            }

    return out

def _host_data(session, row: dict) -> dict:
    """A host's sections, in values.

    The nine sections a host page draws are already built from records — `hostinfo.gather`
    returns switches, NICs, VMkernel ports, adapters and devices as objects, and the
    printed rows are those objects laid out in columns. So this returns the objects, and
    the topology stops being a drawing of boxes and lines: a switch has uplinks and
    portgroups, and whoever reads it can put them wherever they like.
    """
    from .. import hostinfo

    out: dict = {
        "state": {
            "connection": row.get("runtime.connectionState"),
            "in_maintenance": bool(row.get("runtime.inMaintenanceMode")),
            "power": row.get("runtime.powerState"),
            "version": row.get("config.product.version"),
            # vCenter reports a build as a string; it is a number and every comparison
            # anybody makes with it is numeric.
            "build": int(row["config.product.build"])
            if str(row.get("config.product.build", "")).isdigit() else None,
        },
        "hardware": {
            "vendor": row.get("summary.hardware.vendor"),
            "model": row.get("summary.hardware.model"),
            "cpu_model": row.get("summary.hardware.cpuModel"),
            "cpu_packages": row.get("summary.hardware.numCpuPkgs"),
            "cpu_cores": row.get("summary.hardware.numCpuCores"),
            "cpu_mhz": row.get("summary.hardware.cpuMhz"),
            "memory_bytes": row.get("summary.hardware.memorySize"),
        },
        "load": {
            "vms": len(row.get("vm") or []),
            "datastores": len(row.get("datastore") or []),
            "networks": len(row.get("network") or []),
            "cpu_usage_mhz": row.get("summary.quickStats.overallCpuUsage"),
            "memory_usage_mb": row.get("summary.quickStats.overallMemoryUsage"),
        },
    }
    try:
        plan = hostinfo.evacuation(session, row)
    except Exception as exc:  # noqa: BLE001 - a section that cannot be read is absent
        log_absent("host data", exc)
        plan = None
    if plan is not None:
        out["evacuation"] = {
            "vms_running": plan.running,
            "vms_off": plan.stopped,
            "memory_needed_mb": plan.memory_needed,
            "memory_free_mb": plan.memory_free,
            "peer_hosts": plan.peers,
            "fits": plan.fits,
            "blocked": [{"vm": name, "reason": why} for name, why in plan.blocked],
        }

    obj = row.get("obj")
    if obj is None:
        return out
    try:
        detail = hostinfo.gather(session, obj)
    except Exception as exc:  # noqa: BLE001
        log_absent("host data", exc)
        return out

    out["network-topology"] = [
        {
            "switch": switch.name,
            "kind": switch.kind,
            "mtu": switch.mtu,
            "uplinks": [{"device": nic.device, "speed_mb": nic.speed_mb}
                        for nic in switch.uplinks],
            "portgroups": [{"name": pg.name, "vlan": pg.vlan, "kind": pg.kind}
                           for pg in switch.portgroups],
        }
        for switch in detail.switches
    ]
    out["physical-nics"] = [
        {
            "device": nic.device, "mac": nic.mac, "speed_mb": nic.speed_mb,
            "driver": nic.driver, "driver_version": nic.driver_version or None,
            "firmware": nic.firmware or None, "uplink_for": nic.uplink_for or None,
            "model": nic.model or None, "vendor": nic.vendor or None,
        }
        for nic in detail.pnics
    ]
    out["vmkernel-ports"] = [
        {
            "device": vmk.device, "address": vmk.address, "prefix": vmk.prefix,
            "mac": vmk.mac, "mtu": vmk.mtu, "dhcp": vmk.dhcp,
            "portgroup": vmk.portgroup or None, "switch": vmk.switch or None,
            "services": list(vmk.services),
        }
        for vmk in detail.vmknics
    ]
    out["storage-adapters"] = [
        {
            "device": hba.device, "driver": hba.driver, "protocol": hba.protocol or None,
            "model": hba.model, "status": hba.status, "devices": hba.devices,
        }
        for hba in detail.hbas
    ]
    out["storage-devices"] = [
        {
            "id": lun.name, "display": lun.display, "capacity_gb": round(lun.gb, 1),
            "ssd": lun.ssd, "local": lun.local, "vendor": lun.vendor or None,
            "model": lun.model or None, "adapter": lun.adapter or None,
            "firmware": lun.firmware or None, "partitions": lun.partitions,
            "claimed_by": list(lun.tags),
        }
        for lun in detail.luns
    ]
    return out

def _summary_of(row: dict, attr: str):
    """One field off an already-fetched `summary` object, or `None`."""
    return getattr(row.get("summary"), attr, None)


def _cluster_data(session, row: dict) -> dict:
    """A cluster's sections, in values."""
    from .. import metrics, pageview

    obj = row.get("obj")
    config = getattr(obj, "configurationEx", None) if obj is not None else None
    drs = getattr(config, "drsConfig", None)
    das = getattr(config, "dasConfig", None)
    defaults = getattr(das, "defaultVmSettings", None) if das is not None else None

    out: dict = {
        # Off the `summary` object rather than by dotted path: `currentEVCModeKey` is
        # rejected as a property path on 8.0.3, so the whole summary is collected and read
        # locally — which the printed section did not do, and is why `capacity` showed a
        # cluster with no hosts and no CPU.
        "capacity": {
            "hosts": _summary_of(row, "numHosts"),
            "hosts_effective": _summary_of(row, "numEffectiveHosts"),
            "cpu_mhz": _summary_of(row, "totalCpu"),
            "memory_bytes": _summary_of(row, "totalMemory"),
        },
        "services": {
            "drs_enabled": bool(row.get("configuration.drsConfig.enabled")),
            "drs_automation": row.get("configuration.drsConfig.defaultVmBehavior"),
            "ha_enabled": bool(row.get("configuration.dasConfig.enabled")),
            "evc_mode": _summary_of(row, "currentEVCModeKey"),
        },
    }

    if drs is not None:
        out["drs"] = {
            "enabled": bool(drs.enabled),
            "automation": str(drs.defaultVmBehavior or "") or None,
            "migration_threshold": drs.vmotionRate,
            "vm_overrides": len(getattr(config, "drsVmConfig", None) or []),
            "rules": len(getattr(config, "rule", None) or []),
            "predictive": bool(getattr(drs, "enableVmBehaviorOverrides", False)),
        }
    if das is not None:
        out["high-availability"] = {
            "enabled": bool(das.enabled),
            "host_monitoring": str(das.hostMonitoring or "") or None,
            "vm_monitoring": str(das.vmMonitoring or "") or None,
            "admission_control": bool(das.admissionControlEnabled),
            "isolation_response": (str(defaults.isolationResponse or "") or None
                                   if defaults is not None else None),
            "restart_priority": (str(defaults.restartPriority or "") or None
                                 if defaults is not None else None),
            "heartbeat_datastores": str(
                getattr(das, "hBDatastoreCandidatePolicy", "") or "") or None,
        }

    try:
        live = metrics.cluster_metrics(session, row) if obj is not None else None
    except Exception as exc:  # noqa: BLE001 - counters never break a payload
        log_absent("cluster data", exc)
        live = None
    if live is not None:
        out["utilisation"] = {
            "cpu": {"percent": round(live.cpu_pct, 1),
                    "used_mhz": round(live.used_cpu_mhz),
                    "total_mhz": round(live.total_cpu_mhz)},
            "memory": {"consumed_gb": round(live.consumed_mem_gb, 1),
                       "active_gb": round(live.active_mem_gb, 1),
                       "total_gb": round(live.total_mem_gb, 1),
                       "consumed_percent": round(live.consumed_pct, 1),
                       "active_percent": round(live.active_pct, 1)},
            "network_kbps": round(live.net_kbps, 1),
        }

    hosts = pageview.cluster_hosts(session, row)
    out["per-host"] = [
        {
            "name": host.get("name"),
            "moref": host.get("moref"),
            "cpu_usage_mhz": host.get("summary.quickStats.overallCpuUsage"),
            "cpu_capacity_mhz": (host.get("summary.hardware.cpuMhz") or 0)
            * (host.get("summary.hardware.numCpuCores") or 0) or None,
            "memory_usage_mb": host.get("summary.quickStats.overallMemoryUsage"),
            "memory_bytes": host.get("summary.hardware.memorySize"),
        }
        for host in hosts
    ]
    vms, hidden = pageview.cluster_vms(session, row)
    out["virtual-machines"] = _vm_list_data(vms)
    if hidden:
        out["virtual-machines-hidden"] = hidden
    return out


def _net_data(session, row: dict) -> dict:
    """A network's sections, in values."""
    from .. import pageview

    return {
        "network": {
            "kind": row.get("_kind") or row.get("tag"),
            # A number where it is one, the trunk range where it is not, `null` for no
            # tagging at all — which is what vSphere's zero means. Same rule as the list.
            "vlan": objects.pg_vlan_raw(row),
            "switch": row.get("_switch"),
            "ports": int(row["_ports"]) if str(row.get("_ports", "")).isdigit() else None,
        },
        "attached": {
            "vms": len(row.get("vm") or []),
            "hosts": len(row.get("host") or []),
        },
        "virtual-machines": _vm_list_data(pageview.attached_vms(session, row)),
    }


def _allocation_data(allocation) -> dict:
    """A CPU or memory allocation, as the four numbers vSphere holds."""
    if allocation is None:
        return {}
    shares = getattr(allocation, "shares", None)
    limit = getattr(allocation, "limit", None)
    return {
        "reservation": getattr(allocation, "reservation", None),
        "expandable": bool(getattr(allocation, "expandableReservation", False)),
        # `null`, not `-1` and not the word: unlimited is the absence of a limit.
        "limit": None if limit is None or limit < 0 else limit,
        "shares": ({"level": str(getattr(shares, "level", "") or ""),
                    "shares": getattr(shares, "shares", None)} if shares is not None
                   else None),
    }


def _pool_data(session, row: dict) -> dict:
    """A resource pool's sections, in values. Units are vSphere's: MHz and MB."""
    from .. import pageview

    quick = row.get("summary.quickStats")
    # Reserved and unreserved live on `runtime.cpu` / `runtime.memory`, not on quickStats —
    # the same two objects the printed block reads. In vSphere's own units: MHz for CPU,
    # bytes for the memory runtime, MB for the quickStats beside it.
    cpu_runtime = row.get("runtime.cpu")
    mem_runtime = row.get("runtime.memory")
    out: dict = {
        "cpu": {
            **_allocation_data(row.get("config.cpuAllocation")),
            "usage_mhz": getattr(quick, "overallCpuUsage", None),
            "demand_mhz": getattr(quick, "overallCpuDemand", None),
            "reserved_mhz": getattr(cpu_runtime, "reservationUsed", None),
            "unreserved_mhz": getattr(cpu_runtime, "unreservedForVm", None),
            "max_usage_mhz": getattr(cpu_runtime, "maxUsage", None),
        },
        "memory": {
            **_allocation_data(row.get("config.memoryAllocation")),
            "configured_mb": row.get("summary.configuredMemoryMB"),
            "guest_usage_mb": getattr(quick, "guestMemoryUsage", None),
            "host_usage_mb": getattr(quick, "hostMemoryUsage", None),
            "reserved_bytes": getattr(mem_runtime, "reservationUsed", None),
            "unreserved_bytes": getattr(mem_runtime, "unreservedForVm", None),
            "max_usage_bytes": getattr(mem_runtime, "maxUsage", None),
            "ballooned_mb": getattr(quick, "balloonedMemory", None),
            "swapped_mb": getattr(quick, "swappedMemory", None),
        },
        "pools-and-vapps": [
            {"name": child.get("name"), "type": child.get("tag"),
             "moref": child.get("moref"), "path": child.get("path")}
            for tag in ("rp", "va")
            for child in pageview.children_of(session, row, tag)
        ],
        "virtual-machines": _vm_list_data(pageview.attached_vms(session, row)),
    }
    return out


def _vapp_data(session, row: dict) -> dict:
    """A vApp's sections, in values — including the start order, which is a list."""
    from .. import pageview

    obj = row.get("obj")
    config = getattr(obj, "vAppConfig", None) if obj is not None else None
    entities = list(getattr(config, "entityConfig", None) or [])
    by_moref = {vm.get("moref"): vm for vm in pageview.attached_vms(session, row)}

    order = []
    for entity in sorted(entities, key=lambda e: (e.startOrder or 0)):
        moref = getattr(entity.key, "_moId", None)
        vm = by_moref.get(moref, {})
        order.append({
            "order": entity.startOrder,
            "vm": vm.get("name"),
            "moref": moref,
            "start_action": entity.startAction,
            "stop_action": entity.stopAction,
            "start_delay": entity.startDelay,
            "stop_delay": entity.stopDelay,
        })

    return {
        "state": {"power": row.get("_state") or row.get("summary.vAppState")},
        "virtual-machines": _vm_list_data(list(by_moref.values())),
        "start-order": order,
        "properties": [
            {"key": prop.id, "value": prop.value, "label": prop.label,
             "description": prop.description}
            for prop in (getattr(config, "property", None) or [])
        ],
    }

# Types whose `--json` sections are built from values. The rest still come from the
# printed rows, which is what this is replacing, one type at a time.
SECTION_DATA = {
    "ds": _ds_data,
    "vm": _vm_data,
    "h": _host_data,
    "cl": _cluster_data,
    "pg": _net_data,
    "rp": _pool_data,
    "va": _vapp_data,
}


def _sections_payload(session, row: dict, blocks) -> dict:
    builder = SECTION_DATA.get(row.get("tag"))
    if builder is None:
        return _sections_json(blocks)
    data = builder(session, row)
    # `ids` is the same on every type and is the one section that was already values.
    data["ids"] = {key: row.get(key) for key in ("path", "moref") if row.get(key)}
    # And `--section` still selects: the blocks that survived the filter say which sections
    # were asked for, and the payload is cut to them. Without this a converted type
    # answered `-s capacity --json` with everything it had, which is the one thing
    # `--section` exists to stop.
    wanted = [_section_key(title) for title, _rows in blocks]
    return {key: value for key, value in data.items() if key in wanted} or data


def _section_key(title) -> str:
    """`WHERE THE SPACE WENT` -> `where-the-space-went`, the key both forms use."""
    return str(title).split("(")[0].strip().lower().replace(" ", "-")


def _sections_json(blocks) -> dict:
    """The same sections, as data.

    A screen is not a scripting interface: the reason the CLI carries everything the page
    does is so it can be diffed between two hosts and grepped in a pipeline. Labelled rows
    become an object; the rows that carry their own identifier — a storage device, a line
    of switch topology — become a list under `lines`, because inventing a key for them
    would be inventing a field vCenter does not have.
    """
    out: dict = {}
    for title, rows in blocks:
        fields: dict = {}
        lines: list[str] = []
        for row in rows:
            label, value = row[0], row[1]
            text = value.plain if hasattr(value, "plain") else str(value)
            if label is not None and str(label).strip():
                fields[str(label).strip()] = text.strip()
            else:
                lines.append(text.rstrip())
        entry: dict = dict(fields)
        if lines:
            entry["lines"] = lines
        out[_section_key(title)] = entry
    return out


def _info_for(tag: str, blocks):
    def command(
        ctx: typer.Context,
        ref: str,
        section: list[str] = typer.Option(None, "--section", "-s", help=SECTION_HELP),
    ) -> None:
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, tag)
        spec = TYPES[tag]
        built = _pick_sections(blocks(row, session) + [("IDS", _identity(row))],
                               section)
        if state.as_json:
            render.print_json({**render.json_row(spec, row),
                               "sections": _sections_payload(session, row, built)})
            return
        out = render.console()
        out.print()
        out.print(Padding(render.panel(row.get("name", "?"), row.get("path", "")), (0, 0, 0, 2)))
        render.sections(built)

    return command


def _evacuation_rows(session, row: dict) -> list:
    """The same pre-flight the host page shows: what maintenance mode would involve."""
    from .. import hostinfo

    try:
        plan = hostinfo.evacuation(session, row)
    except Exception as exc:  # noqa: BLE001
        log_absent("evacuation rows", exc)
        return []
    if not plan.peers:
        return [render.kv("evacuation", "no other host in this cluster", "warn")]

    rows = [
        render.kv("vms to move", f"{plan.running} running"
                                 + (f" · {plan.stopped} off" if plan.stopped else "")),
        render.kv("memory", f"{plan.memory_needed / 1024:.0f} GB needed · "
                            f"{plan.memory_free / 1024:.0f} GB free on {plan.peers} other "
                            f"host{'' if plan.peers == 1 else 's'}"
                            + ("" if plan.fits else "   will not fit"),
                  "" if plan.fits else "crit"),
    ]
    if not plan.blocked:
        rows.append(render.kv("blocked", f"{theme.OK} nothing stops these VMs moving", "ok"))
        return rows
    rows.append(render.kv("blocked", f"{len(plan.blocked)} cannot move", "crit"))
    for name, why in plan.blocked[:8]:
        rows.append(("", Text(f"{name[:30]:<32}", style="ink") + Text(why, style="warn")))
    return rows


def _host_blocks(row: dict, session):
    hardware = (
        f"{row.get('summary.hardware.vendor', '?')} {row.get('summary.hardware.model', '?')}"
    )
    cores = row.get("summary.hardware.numCpuCores", 0)
    packages = row.get("summary.hardware.numCpuPkgs", 0)
    return [
        (
            "STATE",
            [
                render.kv(
                    "connection",
                    row.get("runtime.connectionState", "?"),
                    style="ok" if row.get("runtime.connectionState") == "connected" else "crit",
                ),
                render.kv(
                    "maintenance",
                    "yes" if row.get("runtime.inMaintenanceMode") else "no",
                    style="warn" if row.get("runtime.inMaintenanceMode") else "muted",
                ),
                render.kv(
                    "version",
                    f"ESXi {row.get('config.product.version', '?')} build {row.get('config.product.build', '?')}",
                ),
            ],
        ),
        (
            "HARDWARE",
            [
                render.kv("model", hardware),
                render.kv("cpu", f"{packages} × {row.get('summary.hardware.cpuModel', '?')}"),
                render.kv("cores", f"{cores} cores @ {row.get('summary.hardware.cpuMhz', 0)} MHz"),
                render.kv("memory", human_bytes(row.get("summary.hardware.memorySize"))),
            ],
        ),
        (
            "LOAD",
            [
                render.kv("vms", str(len(row.get("vm") or []))),
                render.kv("datastores", str(len(row.get("datastore") or []))),
                render.kv("networks", str(len(row.get("network") or []))),
            ],
        ),
        ("EVACUATION", _evacuation_rows(session, row)),
        *_host_config_blocks(session, row),
    ]


def _host_config_blocks(session, row: dict) -> list:
    """Network and storage, from the same function the host page draws.

    Reported: `host info` showed four short blocks where the page shows nine. The page had
    the topology, the physical NICs, the VMkernel ports and both storage sections; the CLI
    — the surface you would actually use to compare two hosts — had none of them.
    """
    from .. import hostinfo, hostview
    from ..errors import fault_text

    obj = row.get("obj")
    if obj is None:
        return []
    try:
        detail = hostinfo.gather(session, obj)
    except Exception as exc:  # noqa: BLE001 - a partial page beats no page
        return [("CONFIGURATION", [render.kv("error", fault_text(exc), "crit")])]
    # An empty label means the line carries its own identifier; `None` tells the printer
    # to put it flush against the section rather than under the label column, which is
    # eighteen cells a storage device has better uses for.
    # `--long` is what this flag means everywhere else: the same answer with the column
    # that did not fit. Here it is the NIC's own model name, which is longer than the
    # address, the link, the driver and both versions together. Read off the session the
    # run is already carrying rather than threaded through six builders that do not care.
    long = bool(getattr(session, "_zcli_long", False))
    return [(title, [(label or None, text) for label, text, _ in rows])
            for title, rows in hostview.config_blocks(detail, nics_expanded=long)]


def _breakdown_rows(session, row: dict) -> list:
    """The same decomposition the datastore page shows, from one batched read."""
    from .. import inventory
    from .. import storage as storage_info

    refs = {getattr(v, "_moId", None) for v in (row.get("vm") or [])}
    if not refs:
        return []
    try:
        vms = [v for v in inventory.rows_for(session, "vm") if v["moref"] in refs]
        breakdown = storage_info.datastore_breakdown(session, row, vms)
    except Exception as exc:  # noqa: BLE001
        log_absent("breakdown rows", exc)
        return []
    if not breakdown.used:
        return []

    rows = []
    for label, size, part in breakdown.parts():
        pct = size / breakdown.used * 100
        rows.append((label, Text(theme.bar(pct, objects.bar_cells()),
                                 style=theme.STORAGE_PART[part])
                     + Text(f" {human_bytes(size)}  {pct:.0f}%", style="muted")))
    return rows


def _vsan_rows(session, row: dict) -> list:
    """Health, membership, resync and raw capacity — the same four the pane shows."""
    from .. import inventory
    from .. import storage as storage_info

    if row.get("summary.type") != "vsan":
        return []
    esa = False
    hosts: list = []
    for cluster in inventory.rows_for(session, "cl"):
        config = getattr(cluster.get("obj"), "configurationEx", None)
        vsan = getattr(config, "vsanConfigInfo", None)
        if vsan is None or not vsan.enabled:
            continue
        esa = bool(getattr(vsan, "vsanEsaEnabled", False))
        prefix = cluster.get("path", "").rstrip("/") + "/"
        hosts = [h for h in inventory.rows_for(session, "h")
                 if h.get("path", "").startswith(prefix)]
        break
    if not hosts:
        return []

    try:
        status = storage_info.vsan_status(session, hosts, esa=esa)
    except Exception as exc:  # noqa: BLE001
        log_absent("vsan rows", exc)
        return []
    if not status.nodes:
        return []

    unhealthy = [n for n in status.nodes if n.health != "healthy"]
    rows = [
        render.kv("architecture", "ESA (express storage)" if esa else "OSA (original)"),
        render.kv("nodes", f"{len(status.nodes)}" + ("   all healthy" if not unhealthy else
                  "   " + ", ".join(f"{n.host} ({n.health})" for n in unhealthy[:3])),
                  "ok" if not unhealthy else "crit"),
        render.kv("partition",
                  f"{theme.WARN} nodes disagree about membership" if status.partitioned
                  else f"{theme.OK} every node sees all {len(status.nodes)}",
                  "crit" if status.partitioned else "ok"),
        render.kv("resyncing",
                  (f"{status.resync_objects} objects · "
                   f"{human_bytes(status.resync_bytes)} left") if status.resync_objects
                  else f"{theme.OK} nothing — safe to take a host out",
                  "warn" if status.resync_objects else "ok"),
    ]
    if status.capacity:
        rows.append(("raw capacity",
                     Text(theme.bar(status.used_pct, objects.bar_cells()),
                          style=theme.gradient(status.used_pct))
                     + Text(f" {human_bytes(status.used)} of "
                            f"{human_bytes(status.capacity)}  {status.used_pct:.0f}%",
                            style="muted")))
    return rows


def _vm_list_rows(rows: list[dict]) -> list:
    """A list of VMs, the way both surfaces list them: power, name, address, size.

    The page draws these with bars where it has room; on a terminal the same facts are the
    figures themselves. What matters for the two to agree is that the *set* is the same
    and every VM carries the same fields, which is what the parity test checks.
    """
    if not rows:
        return []
    width = min(max((len(r.get("name", "")) for r in rows), default=20) + 1, 44)
    out = []
    for vm in rows:
        glyph, style = theme.power_glyph(vm.get("runtime.powerState", ""))
        line = Text(f"{glyph} ", style=theme.hexed(style))
        line.append(f"{vm.get('name', '')[:width]:<{width}}", style=theme.INK)
        address = vm.get("guest.ipAddress")
        line.append(f"{address or theme.DASH:<16}",
                    style=theme.IP if address else theme.MUTED)
        line.append(f"{vm.get('config.hardware.numCPU', 0):>3} vCPU  ", style=theme.MUTED)
        memory = vm.get("config.hardware.memoryMB") or 0
        line.append(f"{memory / 1024:>5.0f} GB", style=theme.MUTED)
        out.append((None, line))
    return out


def _ds_blocks(row: dict, session):
    capacity = row.get("summary.capacity", 0)
    free = row.get("summary.freeSpace", 0)
    pct = ((capacity - free) / capacity * 100) if capacity else 0
    return [
        (
            "CAPACITY",
            [
                render.kv("type", row.get("summary.type", "?")),
                render.kv("capacity", human_bytes(capacity)),
                render.kv("free", human_bytes(free), style="ok"),
                (
                    # The width the operator set, and the gradient — the page's TUI twin
                    # has drawn it that way all along, while this one had ten hard-coded
                    # cells and three buckets. 79% and 81% are not meaningfully different,
                    # and a hard jump at the boundary implies they are.
                    "used",
                    Text(theme.bar(pct, _cli_bar_cells(12)), style=theme.gradient(pct))
                    + Text(f"  {pct:.0f}%", style="muted"),
                ),
                render.kv("uncommitted", human_bytes(row.get("summary.uncommitted"))),
            ],
        ),
        (
            "ATTACHED",
            [
                render.kv("vms", str(len(row.get("vm") or []))),
                render.kv("hosts", str(len(row.get("host") or []))),
                render.kv(
                    "accessible",
                    "yes" if row.get("summary.accessible") else "no",
                    style="ok" if row.get("summary.accessible") else "crit",
                ),
            ],
        ),
        ("WHERE THE SPACE WENT", _breakdown_rows(session, row)),
        ("VSAN", _vsan_rows(session, row)),
        *_attached_vm_block(session, row),
    ]


def _attached_vm_block(session, row: dict) -> list:
    """The VMs a datastore or network carries, by name — the page's last section.

    "31 VMs" answers nothing useful; which thirty-one is the actual question, and it was
    the question only the page could answer.
    """
    from .. import pageview

    vms = pageview.attached_vms(session, row)
    # The same words the page uses when there are none: two surfaces describing the same
    # emptiness differently is the small end of the same problem.
    rows = _vm_list_rows(vms) or [(None, Text("nothing attached", style="muted"))]
    return [(f"VIRTUAL MACHINES ({len(vms)})", rows)]


def _net_blocks(row: dict, session):
    """The portgroup page. The sections come from `pageview`, which is where both
    surfaces get them; this converts the triples to the pairs the CLI printer takes."""
    from .. import pageview

    return [
        *_as_kv(pageview.net_blocks(session, row)),
        *_attached_vm_block(session, row),
    ]


def _as_kv(blocks: list) -> list:
    """A shared `(label, value, style)` block as the `(label, Text)` pairs the CLI prints.

    One line, in one direction, which is why the shared builders return the richer shape:
    a style thrown away is recoverable from nowhere. An empty label means the line carries
    its own identifier, which is what `hostview.config_blocks` has meant by it since the
    host page was merged.
    """
    return [(title, [(label or None, _as_cli_text(value, style))
                     for label, value, style in rows])
            for title, rows in blocks]


def _cluster_live_blocks(row: dict, session) -> list:
    """Utilisation, the per-host table, the VMs, and the DRS and HA configuration.

    Everything the cluster page shows and `cluster info` did not. The metrics come from
    the same roll-up the page uses and the DRS and HA rows from the same decoder, so the
    two surfaces cannot drift into disagreeing about what a cluster is set to.
    """
    from .. import metrics, pageview

    blocks: list = []
    try:
        live = metrics.cluster_metrics(session, row)
    except Exception as exc:  # noqa: BLE001
        blocks.append(("UTILISATION", [render.kv("error", str(exc), "crit")]))
        live = None

    if live is not None and live.total_mem_gb:
        cells = _cli_bar_cells(24)
        blocks.append((
            "UTILISATION",
            [
                ("cpu", Text(f"{theme.bar_pct(live.cpu_pct, cells)}  ",
                             style=theme.gradient(live.cpu_pct))
                 + Text(f"{live.used_cpu_mhz / 1000:.1f} / {live.total_cpu_mhz / 1000:.0f} GHz",
                        style="muted")),
                ("mem consumed", Text(f"{theme.bar_pct(live.consumed_pct, cells)}  ",
                                      style=theme.gradient(live.consumed_pct))
                 + Text(f"{live.consumed_mem_gb:.0f} / {live.total_mem_gb:.0f} GB",
                        style="muted")),
                ("mem active", Text(f"{theme.bar_pct(live.active_pct, cells)}  ",
                                    style=theme.gradient(live.active_pct))
                 + Text(f"{live.active_mem_gb:.0f} / {live.total_mem_gb:.0f} GB",
                        style="muted")),
                render.kv("network", f"{live.net_kbps / 1024:.1f} MB/s across the cluster"),
            ],
        ))
        width = max([8] + [len(name) for name, *_ in live.hosts])
        blocks.append((
            "PER HOST",
            [(None,
              Text(f"{name[:width]:<{width + 2}}", style=theme.INK)
              + Text(f"{sample.cpu_pct:>3.0f}% cpu   ", style=theme.gradient(sample.cpu_pct))
              + Text(f"{sample.mem_consumed_gb:>5.0f} GB consumed   ", style="muted")
              + Text(f"{sample.mem_active_gb:>5.0f} GB active", style="muted"))
             for name, sample, _capacity, _memory_gb in live.hosts],
        ))

    vms, agents = pageview.cluster_vms(session, row)
    heading = f"VIRTUAL MACHINES ({len(vms)})"
    if agents:
        heading += f"   {agents} agent VMs hidden"
    blocks.append((heading, _vm_list_rows(vms)))

    obj = row.get("obj")
    if obj is not None:
        blocks.append(("DRS", [(label or None, _as_cli_text(value, style))
                               for label, value, style in pageview.drs_rows(obj)]))
        blocks.append(("HIGH AVAILABILITY",
                       [(label or None, _as_cli_text(value, style))
                        for label, value, style in pageview.ha_rows(obj)]))
    return blocks


def _as_cli_text(value, style) -> Text:
    """A page row's value, as text the CLI can print. The page's colours are hex and Rich
    takes them as readily as it takes this console's named styles."""
    if isinstance(value, Text):
        return value
    return Text(str(value), style=style or "")


def _cluster_blocks(row: dict, session):
    return [
        (
            "CAPACITY",
            [
                render.kv("hosts", str(row.get("summary.numHosts", 0))),
                render.kv("cpu", f"{row.get('summary.totalCpu', 0) / 1000:.0f} GHz"),
                render.kv("memory", human_bytes(row.get("summary.totalMemory"))),
            ],
        ),
        (
            "SERVICES",
            [
                render.kv(
                    "drs",
                    str(row.get("configuration.drsConfig.defaultVmBehavior", "off"))
                    if row.get("configuration.drsConfig.enabled")
                    else "off",
                ),
                render.kv("ha", "on" if row.get("configuration.dasConfig.enabled") else "off"),
                render.kv("evc", row.get("summary.currentEVCModeKey") or theme.DASH),
            ],
        ),
        *_cluster_live_blocks(row, session),
    ]


def _cli_spare(reserved: int) -> int:
    """Cells a detail line has left for bars: the terminal minus what shares the line.

    Raw, not passed through ``theme.bar_cells`` — that applies the operator's fixed-width
    setting, which answers "how wide should one bar be" and not "will three of them fit".
    Asking the wrong one of those made a three-column table appear on a terminal that
    could not hold it.
    """
    return max(0, render.console().width - 4 - 14 - reserved)


def _cli_bar_cells(reserved: int) -> int:
    """One bar's width for a detail line, clamped by the same bounds and the same setting
    as everywhere else, so a fixed width set on F10 holds here too."""
    from .. import config

    return theme.bar_cells(_cli_spare(reserved), config.settings())


def _vapp_member_rows(row: dict, session) -> list:
    """The vApp's VMs with a CPU and a memory bar each — what the TUI page shows, from the
    same two helpers, because "which member is working" is the question either way."""
    refs = {getattr(v, "_moId", "") for v in (row.get("vm") or [])}
    if not refs:
        return []
    try:
        rows = [r for r in inventory.rows_for(session, "vm") if r["moref"] in refs]
    except Exception as exc:  # noqa: BLE001
        log_absent("vapp member rows", exc)
        return []

    rows.sort(key=lambda r: r.get("name", "").lower())
    width = min(max((len(r.get("name", "")) for r in rows), default=20) + 1, 40)
    # The bars share what is left after the names and the figures — the same arithmetic
    # render._size_bars does for a table. Consumed is the one that goes when there is not
    # room for three: it is the steady state, and the pair that answers "is this member
    # working" is CPU and active.
    from .. import config

    # The glyph and the name in front, the vCPU count and the memory size behind; what is
    # left is shared between the bars, each of which carries its own "  100%" — the seven
    # cells the first version divided the room without subtracting, which is how a
    # three-bar row wrapped on a 130-column terminal.
    figures = 7
    spare = _cli_spare(2 + width + len("   16 vCPU   128 GB"))
    columns = 3 if spare >= 3 * (theme.BAR_MIN + figures) else 2
    cells = theme.bar_cells(spare // columns - figures, config.settings())

    names = ["CPU", "MEM ACTIVE", "MEM CONSUMED"][:columns]
    head = Text(" " * (width + 2), style="muted")
    for name in names:
        head.append(f"{name:<{cells + figures}}", style="muted")
    out = [("", head)]
    for vm in rows:
        cpu, mem = objects.vm_cpu_pct(vm), objects.vm_mem_pct(vm)
        glyph, style = theme.power_glyph(vm.get("runtime.powerState", ""))
        line = Text(f"{glyph} ", style=style)
        line.append(f"{vm.get('name', '')[:width - 1]:<{width}}", style="ink")
        line.append(theme.bar(cpu, cells), style=theme.gradient(cpu))
        line.append(f"{cpu:>4.0f}%  ", style="muted")
        line.append(theme.bar(mem, cells), style=theme.gradient(mem))
        line.append(f"{mem:>4.0f}%  ", style="muted")
        if columns > 2:
            # Flat, like the TUI: a VM consuming all of its configured memory is normal,
            # and a column that is always red stops meaning anything.
            consumed = objects.vm_consumed_pct(vm)
            line.append(theme.bar(consumed, cells), style="info")
            line.append(f"{consumed:>4.0f}%  ", style="muted")
        line.append(f"{vm.get('config.hardware.numCPU', 0):>3} vCPU", style="muted")
        memory = vm.get("config.hardware.memoryMB", 0) or 0
        size = f"{memory / 1024:.0f} GB" if memory >= 1024 else f"{memory:.0f} MB"
        line.append(f"{size:>9}", style="muted")
        out.append(("", line))
    return out


def _vapp_blocks(row: dict, session):
    """The vApp page. STATE and START ORDER come from `pageview`, which is where the TUI
    gets the same two — including each member's power state, which this surface built out
    of `vAppConfig` and did not have."""
    from .. import pageview

    state, start_order = _as_kv(pageview.vapp_blocks(session, row))
    vms = pageview.attached_vms(session, row)
    return [
        state,
        (f"VIRTUAL MACHINES ({len(vms)})",
         _vapp_member_rows(row, session) or _vm_list_rows(vms)),
        start_order,
        (
            "PROPERTIES",
            [render.kv("count", str(len(row.get("vAppConfig.property") or [])))],
        ),
    ]


host_app.command("info")(_info_for("h", _host_blocks))
ds_app.command("info")(_info_for("ds", _ds_blocks))


def _pool_children_blocks(session, row: dict) -> list:
    """What sits inside a pool: the nested pools and vApps, then the VMs.

    A pool is its two allocations *and* what is drawn against them; the CLI had only the
    allocations, which is the half you cannot act on.
    """
    from .. import pageview

    pools = (pageview.children_of(session, row, "rp")
             + pageview.children_of(session, row, "va"))
    vms = pageview.children_of(session, row, "vm")
    blocks = []
    if pools:
        blocks.append((f"POOLS AND VAPPS ({len(pools)})",
                       [(None, Text(child.get("name", "?"), style=theme.INK))
                        for child in pools]))
    blocks.append((f"VIRTUAL MACHINES ({len(vms)})", _vm_list_rows(vms)))
    return blocks


def _pool_blocks(row: dict, session) -> list:
    """A resource pool's two allocations, and what is drawn against them.

    Reservation is a floor and limit a ceiling; a pool with neither is doing nothing, which
    is worth saying rather than leaving as two dashes.
    """
    from ..objects import mb_limit, mhz_limit, shares_text

    blocks = []
    for name, allocation, usage, mhz in (
        ("CPU", row.get("config.cpuAllocation"), row.get("runtime.cpu"), True),
        ("MEMORY", row.get("config.memoryAllocation"), row.get("runtime.memory"), False),
    ):
        if allocation is None:
            continue
        reservation = getattr(allocation, "reservation", 0) or 0
        shown = (mhz_limit(type("A", (), {"limit": reservation, "shares": None})())
                 if mhz else mb_limit(type("A", (), {"limit": reservation, "shares": None})()))
        expandable = getattr(allocation, "expandableReservation", False)
        rows = [
            render.kv("shares", shares_text(allocation)),
            render.kv("reservation",
                      ("none" if not reservation else shown)
                      + ("   [x] expandable" if expandable else "")),
            render.kv("limit", mhz_limit(allocation) if mhz else mb_limit(allocation)),
        ]
        configured = row.get("summary.configuredMemoryMB")
        if configured and not mhz:
            rows.append(render.kv("configured", f"{configured / 1024:.0f} GB"))

        def amount(value, *, mhz: bool = mhz) -> str:
            # Bound as a default: closing over the loop variable would make both blocks
            # use whichever unit the loop ended on.
            if value is None:
                return "—"
            return f"{value / 1000:.1f} GHz" if mhz else f"{value / 1024**3:.0f} GB"

        if usage is not None:
            reserved, free = (getattr(usage, "reservationUsed", None),
                              getattr(usage, "unreservedForVm", None))
            if reserved is not None and free is not None:
                rows.append(render.kv("reserved",
                                      f"{amount(reserved)}   {amount(free)} unreserved"))
            used, ceiling = (getattr(usage, "overallUsage", None),
                             getattr(usage, "maxUsage", None))
            if used is not None and ceiling:
                # Runtime memory arrives in bytes where the allocation was MB.
                text = (f"{used / 1000:.1f} / {ceiling / 1000:.0f} GHz" if mhz
                        else f"{used / 1024**3:.0f} / {ceiling / 1024**3:.0f} GB")
                rows.append(render.kv("in use", text))

        stats = row.get("summary.quickStats")
        if stats is not None and mhz:
            demand = getattr(stats, "overallCpuDemand", None)
            if demand is not None:
                rows.append(render.kv("demand", f"{demand / 1000:.1f} GHz"))
        elif stats is not None:
            guest, host = (getattr(stats, "guestMemoryUsage", None),
                           getattr(stats, "hostMemoryUsage", None))
            if guest is not None and host is not None:
                rows.append(render.kv(
                    "consumed",
                    f"{guest / 1024:.0f} GB in the guests · {host / 1024:.0f} GB on the hosts"))
            parts = []
            if getattr(stats, "balloonedMemory", 0):
                parts.append(f"{stats.balloonedMemory:,.0f} MB ballooned")
            if getattr(stats, "swappedMemory", 0):
                parts.append(f"{stats.swappedMemory:,.0f} MB swapped")
            if parts:
                rows.append(render.kv("pressure", "   ".join(parts)))
        blocks.append((name, rows))
    return blocks + _pool_children_blocks(session, row)


pool_app.command("info")(_info_for("rp", _pool_blocks))


def _vm_flag_rows(session, row) -> list:
    """What is unusual about this VM, before anything else about it.

    The same three the TUI puts at the top of the page: a snapshot nobody remembers, a CD
    device pinning the VM to one host, a question it is blocked on. Each is invisible in
    every list and each turns a routine operation into an incident.
    """
    from .. import ops
    from .. import storage as storage_info

    parts: list[tuple[str, str]] = []
    obj = row.get("obj")
    if obj is not None:
        try:
            info = storage_info.vm_storage(session, obj)
        except Exception as exc:  # noqa: BLE001
            log_absent("vm flag rows", exc)
            info = None
        if info is not None and info.snapshots:
            oldest = max(s.age_days for s in info.snapshots)
            colour = ("crit" if oldest > 90 else "warn" if oldest > 7 else theme.SNAPSHOT)
            parts.append((f"{storage_info.plural(len(info.snapshots), 'SNAPSHOT').upper()} "
                          f"· {oldest}d", colour))
        for device in ops.cdroms(obj):
            what, connected = ops.cdrom_attachment(device)
            if what and connected:
                parts.append((f"CDROM · {what.rsplit('/', 1)[-1]}", "accent"))
    if row.get("runtime.question") is not None:
        parts.append(("BLOCKED ON A QUESTION", "crit"))

    if not parts:
        return []
    line = Text()
    for index, (label, colour) in enumerate(parts):
        if index:
            line.append(" ")
        line.append(f" {label} ", style=f"{colour} on {theme.LINE}")
    return [("flags", line)]


def _vm_cdrom_rows(row: dict) -> list:
    """One row per CD device that is attached to something."""
    from .. import ops

    obj = row.get("obj")
    if obj is None:
        return []
    out = []
    for index, device in enumerate(ops.cdroms(obj), start=1):
        what, connected = ops.cdrom_attachment(device)
        if not what:
            continue
        line = Text(what if connected else f"{what} (disconnected)",
                    style="accent" if connected else "muted")
        if connected:
            line.append("   pins this VM to its host", style="muted")
        out.append((f"cdrom{index}", line))
    return out


def _vm_snapshot_rows(info) -> list:
    """The tree, read-only. No create, revert or delete on either surface: a snapshot
    operation on the wrong VM is unrecoverable."""
    from .. import storage as storage_info

    if info is None or not info.snapshots:
        return []
    oldest = max(s.age_days for s in info.snapshots)
    head = Text(human_bytes(info.snapshot_bytes), style=theme.SNAPSHOT)
    head.append(f"   {storage_info.plural(len(info.snapshots), 'snapshot')}", style="muted")
    head.append(f" · oldest {oldest} days",
                style="crit" if oldest > 90 else "warn" if oldest > 7 else "muted")
    rows = [("snapshots", head)]
    for snapshot in info.snapshots:
        line = Text("  " * snapshot.depth)
        line.append(f"{theme.CURSOR if snapshot.current else ' '} ", style="accent")
        line.append(f"{snapshot.name[:33]:<35}", style="ink" if snapshot.current else "muted")
        line.append(f"{snapshot.created:%Y-%m-%d %H:%M}  " if snapshot.created else "",
                    style="muted")
        line.append(f"{snapshot.age_days:>4}d  ",
                    style="crit" if snapshot.age_days > 90 else
                    "warn" if snapshot.age_days > 7 else "muted")
        if snapshot.size is not None:
            line.append(f"{human_bytes(snapshot.size):>9}  ", style=theme.SNAPSHOT)
        line.append("with memory" if snapshot.has_memory else "disk only", style="muted")
        rows.append(("", line))
    return rows


def _vm_storage_rows(session, row) -> list:
    """The same three named quantities the TUI shows, for the same reason.

    "Committed" alone invites the reading that a 50 GB VM is using 102 GB of disk by
    mistake, when it is the replica count its storage policy asks for.
    """
    from .. import storage as storage_info

    obj = row.get("obj")
    if obj is None:
        return [render.kv("committed", human_bytes(row.get("summary.storage.committed")))]

    try:
        info = storage_info.vm_storage(session, obj)
    except Exception:  # noqa: BLE001
        return [render.kv("committed", human_bytes(row.get("summary.storage.committed")))]

    ceiling = info.ceiling
    pct = info.written_pct
    figures = f"{human_bytes(info.written)} of {human_bytes(info.configured)}"
    cells = _cli_bar_cells(len(figures) + 8)

    bar = Text()
    bar.append(theme.bar(pct, cells), style=theme.gradient(pct))
    bar.append(f" {figures}", style="ink")
    bar.append(f"  {pct:.0f}%", style="muted")

    # The disks and nothing else; swap is not disk usage and gets its own line.
    rows = [
        ("allocated", Text(human_bytes(info.configured), style=theme.DISK)),
        ("written", bar),
    ]
    if info.swap:
        swap = Text(human_bytes(info.swap), style=theme.SWAP)
        swap.append("   memory that is not reserved, while the VM runs", style="muted")
        rows.append(("swap", swap))
    terms = info.ceiling_terms()
    if len(terms) > 1 or ceiling > info.configured * 1.01:
        # Where the maximum comes from. Without it, three thin disks totalling 28 GB
        # reporting 104 GB reads as a bug rather than as a swap file.
        sum_line = Text()
        for index, (what, amount, part) in enumerate(terms):
            if index:
                sum_line.append("  +  ", style="muted")
            colour = theme.STORAGE_PART[part]
            sum_line.append(human_bytes(amount), style=colour)
            sum_line.append(f" {what}", style=colour)
        sum_line.append("  =  ", style="muted")
        sum_line.append(human_bytes(ceiling), style="accent")
        rows.append(("maximum", sum_line))
    rows += _vm_snapshot_rows(info)
    if info.policy:
        # Name and rules on separate lines for the same reason the TUI puts the rules in
        # chips: one is what the policy is called, the others are what it does.
        rows.append(render.kv("policy", info.policy.name))
        tags = info.policy.tags()
        if tags:
            rows.append(render.kv("", "  ·  ".join(text for text, _kind in tags), "muted"))
    return rows


def _vm_mount_rows(session, row) -> list:
    """Guest filesystem usage — the one storage percentage that is real."""
    from .. import storage as storage_info

    obj = row.get("obj")
    if obj is None:
        return []
    try:
        info = storage_info.vm_storage(session, obj)
    except Exception as exc:  # noqa: BLE001
        log_absent("vm mount rows", exc)
        return []
    if not info.mounts:
        return [] if not info.tools_running else [render.kv("", "no filesystems reported")]

    # The same bar as every other section on this page: the operator's width from F10, and
    # the usage gradient. This one was drawn at a hard-coded ten cells in no colour at all
    # — on the one percentage on the page that is a real measurement rather than an
    # allocation, so it was the smallest and greyest picture of the most meaningful number.
    cells = _cli_bar_cells(34)
    return [
        render.kv(
            mount.path,
            Text(f"{theme.bar_pct(mount.pct, cells)}   ", style=theme.gradient(mount.pct))
            + Text(f"{human_bytes(mount.used)} used of {human_bytes(mount.capacity)}",
                   style="muted"),
        )
        for mount in sorted(info.mounts, key=lambda m: m.path)
    ]


net_app.command("info")(_info_for("pg", _net_blocks))
cluster_app.command("info")(_info_for("cl", _cluster_blocks))
vapp_app.command("info")(_info_for("va", _vapp_blocks))
