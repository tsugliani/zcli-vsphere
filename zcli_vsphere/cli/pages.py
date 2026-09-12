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

from .. import inventory, log, objects, render, theme
from ..log import absent as log_absent
from ..objects import TYPES, human_bytes
from .apps import (
    cluster_app,
    ds_app,
    ds_cluster_app,
    host_app,
    net_app,
    pool_app,
    vapp_app,
    vds_app,
    vm_app,
    vss_app,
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
    """Everything about one VM, in fixed sections.

    `--section` narrows it, and `--section ?` says what there is to narrow to. Every
    section is also a command of its own — `vm storage zbox-01` is `vm info zbox-01 -s
    storage`, down to the byte — for the ones you reach for often enough to want a name.
    """
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    row = _prefetched(session, inventory.resolve_one(session, ref, "vm"), "vm")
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


def _attached_iso(vm) -> str | None:
    """The datastore path of the ISO in the first CD drive that has one.

    Attached, not *connected* — the two differ and the answer here is the first. The page's
    `flags` chip asks the other question, because a connected ISO is why a VM will not
    vMotion; a powered-off VM's `connectable.connected` is false and its ISO is still
    attached, which is exactly the state a machine reading this back after
    `vm hw iso` finds itself in.
    """
    from pyVmomi import vim as _vim

    from .. import ops

    if vm is None:
        return None
    for device in ops.cdroms(vm):
        backing = getattr(device, "backing", None)
        if isinstance(backing, _vim.vm.device.VirtualCdrom.IsoBackingInfo):
            return backing.fileName or None
    return None


def _vm_blocks(row: dict, session) -> list:
    """The VM page, from `pageview`, plus `IDS` — which is the page's `^Y` pane, printed
    inline because a terminal has no pane to open.

    The three widths are the terminal's: nothing here has a pane to measure, so the prose
    never gives way and each bar takes what its own line leaves. The storage reading is
    memoised for the length of the page, which it was not — `flags`, `STORAGE` and
    `GUEST FILESYSTEMS` each asked vCenter for it separately, three round trips for one
    answer.
    """
    import functools

    from .. import pageview
    from .. import storage as storage_info

    vm = row.get("obj")
    read = functools.cache(lambda: storage_info.vm_storage(session, vm))
    layout = pageview.VmLayout(
        utilisation=lambda long, _short: (long, _cli_bar_cells(30)),
        storage_bar=lambda figures: _cli_bar_cells(len(figures) + 8),
        # The bar gets what the row has left: the path column, the percentage and the
        # widest figure are what share the line with it. `width + 10` was a reserve that
        # counted neither the percentage nor the figures.
        mounts=lambda width, long, _short: (
            long, _cli_bar_cells(width + pageview.PCT_CELL
                                 + max((len(value) for value in long.values()), default=0))),
        # What a full-width row has after the indent and the label column, which is what
        # `_cli_spare` already measures.
        row_width=_cli_spare(0),
    )
    return [
        *_as_kv(pageview.vm_blocks(session, row, vm=vm, read=read, layout=layout)),
        ("IDS", _identity(row) + [render.kv("uuid", row.get("config.uuid", theme.DASH))]),
    ]


def _vm_utilisation_block(session, row: dict) -> list:
    """UTILISATION, from `pageview`. The terminal has one width and no pane to measure, so
    the figures never give way and the bar is sized from what is left of the line."""
    from .. import pageview

    return _as_kv(pageview.vm_utilisation(
        session, row, vm=row.get("obj"),
        layout=lambda long, _short: (long, _cli_bar_cells(30))))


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


def _as_number(value):
    """A digits-only string as an int, anything else untouched.

    vSphere is inconsistent about this — a tools build comes back as `12448` from one type
    and `"12448"` from another, and a switch's build is the string `"00000"` — and a
    payload that reports the same fact as two types is one a script has to guess about.
    """
    text = str(value) if value is not None else ""
    return int(text) if text.strip().lstrip("-").isdigit() else value


def _vm_list_data(vms: list[dict]) -> list[dict]:
    """The VMs attached to something, as records rather than as a drawn column."""
    return [
        {
            "name": vm.get("name"),
            "moref": vm.get("moref"),
            "path": vm.get("path"),
            "power_state": vm.get("runtime.powerState"),
            "ip_address": vm.get("guest.ipAddress"),
            "num_cpu": vm.get("config.hardware.numCPU"),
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
            "num_hosts": len(row.get("host") or []),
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
            # The page draws this as a chip — `CDROM · debian.iso`, loudly, because it is
            # why the VM will not vMotion — and the payload said nothing at all. A script
            # that has just run `datastore files upload` and `vm hw iso` has no other way
            # to read back what it attached.
            "iso": _attached_iso(vm),
        },
        "placement": {
            "host": session.path(host._moId).rsplit("/", 1)[-1] if host else None,
            "host_moref": getattr(host, "_moId", None),
            "folder": row.get("path", "").rsplit("/", 1)[0] or None,
        },
        "resources": {
            "cpu": {
                "num_cpu": row.get("config.hardware.numCPU"),
                "num_cores_per_socket": row.get("config.hardware.numCoresPerSocket"),
                "overall_cpu_usage_mhz": row.get("summary.quickStats.overallCpuUsage"),
                "hot_add": bool(row.get("config.cpuHotAddEnabled")),
            },
            "memory": {
                "configured_memory_mb": memory_mb or None,
                "guest_memory_usage_mb": row.get("summary.quickStats.guestMemoryUsage"),
                "hot_add": bool(row.get("config.memoryHotAddEnabled")),
            },
        },
        "vmware-tools": {
            # vCenter's own enum values, not the words the page decodes them into: a
            # script testing for `guestToolsNeedUpgrade` should not have to match on the
            # English for it.
            "status": row.get("guest.toolsRunningStatus"),
            # vCenter answers with the build number as a string on a template and as an
            # int on a running VM — the same field, two types, which is exactly what a
            # payload must not hand a script.
            "version": _as_number(row.get("guest.toolsVersion")),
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
                "cpu": {"cpu_usage_percent": round(live.cpu_pct, 1), "cpu_usage_mhz": live.cpu_mhz,
                        "max_cpu_mhz": live.cpu_max_mhz},
                "memory": {
                    "active_memory_mb": live.active_mb, "consumed_memory_mb": live.consumed_mb,
                    "total_memory_mb": live.total_mb,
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
            "num_cpu_pkgs": row.get("summary.hardware.numCpuPkgs"),
            "num_cpu_cores": row.get("summary.hardware.numCpuCores"),
            "cpu_mhz": row.get("summary.hardware.cpuMhz"),
            "memory_size_bytes": row.get("summary.hardware.memorySize"),
        },
        "load": {
            "vms": len(row.get("vm") or []),
            "datastores": len(row.get("datastore") or []),
            "networks": len(row.get("network") or []),
            "overall_cpu_usage_mhz": row.get("summary.quickStats.overallCpuUsage"),
            "overall_memory_usage_mb": row.get("summary.quickStats.overallMemoryUsage"),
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
    # Shared with `host vmknics`, which serves the same records estate-wide: a field added
    # to the port that reached one payload and not the other is exactly the drift the two
    # surfaces are arranged to prevent.
    out["vmkernel-ports"] = [hostinfo.vmknic_data(vmk) for vmk in detail.vmknics]
    # The changed ones, as the page shows — but every field of each, because a payload is
    # built from values and a script auditing a fleet wants the range and the type it may
    # write back into. The whole catalogue is `host settings list --json`.
    out["advanced-settings"] = [item.as_json() for item in detail.settings if item.changed]
    out["storage-adapters"] = [
        {
            "device": hba.device, "driver": hba.driver, "protocol": hba.protocol or None,
            "model": hba.model, "status": hba.status, "devices": hba.devices,
        }
        for hba in detail.hbas
    ]
    out["storage-devices"] = [
        {
            "id": lun.name, "display": lun.display, "capacity_bytes": round(lun.gb * 1024**3),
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
            "num_hosts": _summary_of(row, "numHosts"),
            "num_effective_hosts": _summary_of(row, "numEffectiveHosts"),
            "cpu_mhz": _summary_of(row, "totalCpu"),
            "memory_size_bytes": _summary_of(row, "totalMemory"),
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
            "cpu": {"cpu_usage_percent": round(live.cpu_pct, 1),
                    "used_cpu_mhz": round(live.used_cpu_mhz),
                    "total_cpu_mhz": round(live.total_cpu_mhz)},
            "memory": {"consumed_memory_mb": round(live.consumed_mem_gb * 1024),
                       "active_memory_mb": round(live.active_mem_gb * 1024),
                       "total_memory_mb": round(live.total_mem_gb * 1024),
                       "consumed_percent": round(live.consumed_pct, 1),
                       "active_percent": round(live.active_pct, 1)},
            "network_kbps": round(live.net_kbps, 1),
        }

    hosts = pageview.cluster_hosts(session, row)
    out["per-host"] = [
        {
            "name": host.get("name"),
            "moref": host.get("moref"),
            "overall_cpu_usage_mhz": host.get("summary.quickStats.overallCpuUsage"),
            "cpu_capacity_mhz": (host.get("summary.hardware.cpuMhz") or 0)
            * (host.get("summary.hardware.numCpuCores") or 0) or None,
            "overall_memory_usage_mb": host.get("summary.quickStats.overallMemoryUsage"),
            "memory_size_bytes": host.get("summary.hardware.memorySize"),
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
            "num_hosts": len(row.get("host") or []),
        },
        "virtual-machines": _vm_list_data(pageview.attached_vms(session, row)),
    }


def _allocation_data(allocation, unit: str) -> dict:
    """A CPU or memory allocation, as the four numbers vSphere holds. `unit` is `mhz` for a
    CPU allocation and `mb` for a memory one — the reservation and limit carry it in their
    key, as `reservation_mhz`/`limit_mb`, so the payload states the unit vСenter used."""
    if allocation is None:
        return {}
    shares = getattr(allocation, "shares", None)
    limit = getattr(allocation, "limit", None)
    return {
        f"reservation_{unit}": getattr(allocation, "reservation", None),
        "expandable": bool(getattr(allocation, "expandableReservation", False)),
        # `null`, not `-1` and not the word: unlimited is the absence of a limit.
        f"limit_{unit}": None if limit is None or limit < 0 else limit,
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
            **_allocation_data(row.get("config.cpuAllocation"), "mhz"),
            "overall_cpu_usage_mhz": getattr(quick, "overallCpuUsage", None),
            "overall_cpu_demand_mhz": getattr(quick, "overallCpuDemand", None),
            "reservation_used_mhz": getattr(cpu_runtime, "reservationUsed", None),
            "unreserved_for_vm_mhz": getattr(cpu_runtime, "unreservedForVm", None),
            "max_usage_mhz": getattr(cpu_runtime, "maxUsage", None),
        },
        "memory": {
            **_allocation_data(row.get("config.memoryAllocation"), "mb"),
            "configured_memory_mb": row.get("summary.configuredMemoryMB"),
            "guest_memory_usage_mb": getattr(quick, "guestMemoryUsage", None),
            "host_memory_usage_mb": getattr(quick, "hostMemoryUsage", None),
            "reservation_used_bytes": getattr(mem_runtime, "reservationUsed", None),
            "unreserved_for_vm_bytes": getattr(mem_runtime, "unreservedForVm", None),
            "max_usage_bytes": getattr(mem_runtime, "maxUsage", None),
            "ballooned_memory_mb": getattr(quick, "balloonedMemory", None),
            "swapped_memory_mb": getattr(quick, "swappedMemory", None),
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
    """A vApp's sections, in values.

    No `start-order`: the payload carried the whole `entityConfig` — a group number, both
    actions and both delays per member — for a section that no longer exists on either
    surface. vCenter still runs the members in the order the vApp declares; this tool has
    stopped reading it back.
    """
    from .. import pageview

    obj = row.get("obj")
    config = getattr(obj, "vAppConfig", None) if obj is not None else None
    by_moref = {vm.get("moref"): vm for vm in pageview.attached_vms(session, row)}

    return {
        "state": {"power": row.get("_state") or row.get("summary.vAppState")},
        "virtual-machines": _vm_list_data(list(by_moref.values())),
        "properties": [
            {"key": prop.id, "value": prop.value, "label": prop.label,
             "description": prop.description}
            for prop in (getattr(config, "property", None) or [])
        ],
    }

def _pod_data(session, row: dict) -> dict:
    """A datastore cluster's sections, in values.

    The last type whose payload was the drawing: `"used": "█░░░ 1%"` and a `lines` list of
    members with their bars in them.
    """
    from .. import inventory

    capacity = row.get("summary.capacity", 0) or 0
    free = row.get("summary.freeSpace", 0) or 0
    config = row.get("podStorageDrsEntry.storageDrsConfig.podConfig")
    members = [item for item in inventory.rows_for(session, "ds")
               if item.get("_cluster") == row.get("name")]
    return {
        "capacity": {
            "datastores": len(members),
            "capacity_bytes": capacity,
            "free_bytes": free,
            "used_bytes": capacity - free,
            "used_percent": round((capacity - free) / capacity * 100, 1) if capacity else 0,
        },
        "storage-drs": {
            "enabled": bool(getattr(config, "enabled", False)) if config else None,
            "automation": str(getattr(config, "defaultVmBehavior", "") or "") or None,
            "keep_vmdks_together": (bool(getattr(config, "defaultIntraVmAffinity", False))
                                    if config else None),
            "io_load_balancing": (bool(getattr(getattr(config, "ioLoadBalanceConfig", None),
                                               "enabled", False)) if config else None),
        },
        "datastores": [
            {
                "name": item.get("name"),
                "moref": item.get("moref"),
                "path": item.get("path"),
                "type": item.get("summary.type"),
                "capacity_bytes": item.get("summary.capacity"),
                "free_bytes": item.get("summary.freeSpace"),
                "vms": len(item.get("vm") or []),
            }
            for item in members
        ],
    }


def _switch_portgroups_data(session, row: dict) -> list[dict]:
    """The portgroups on either kind of switch, as records."""
    from .. import switches
    from ..objects import pg_vlan_raw

    return [
        {
            "name": item.get("name"),
            "moref": item.get("moref"),
            "path": item.get("path"),
            "kind": "uplink" if item.get("_uplink") else item.get("_kind"),
            "vlan": pg_vlan_raw(item),
            "ports": (int(item["_ports"]) if str(item.get("_ports", "")).isdigit()
                      else None),
            "num_hosts": len(item.get("host") or []),
            "vms": len(item.get("vm") or []),
        }
        for item in switches.portgroups_of(session, row)
    ]


def _vds_data(session, row: dict) -> dict:
    """A distributed switch's sections, in values.

    Every one of these was a rendered string a moment ago — the version carried the `↑` and
    the sentence beside it, the health checks were `no · every 0 min`, and the hosts were a
    column of names joined to their pnics. A script reading that has to parse a drawing.
    """
    from .. import switches

    detail = switches.vds_detail(session, row)
    return {
        "switch": {
            "version": detail.version or None,
            "newest_version": detail.newest or None,
            "upgrade_available": detail.upgradable,
            "product": detail.product or None,
            "vendor": detail.vendor or None,
            "build": _as_number(detail.build) or None,
            "uuid": detail.uuid or None,
            "status": detail.status or None,
            "created": detail.created.isoformat() if detail.created else None,
            "description": detail.description or None,
            "contact": detail.contact or None,
        },
        "settings": {
            "mtu": detail.mtu,
            "ports": detail.ports,
            "uplinks": list(detail.uplinks),
            "discovery": {"protocol": detail.discovery or None,
                          "operation": detail.discovery_operation or None},
            "network_io_control": {"enabled": detail.nioc,
                                   "version": detail.nioc_version or None},
            "health_checks": [
                {"check": name, "enabled": enabled, "interval_minutes": interval or None}
                for name, enabled, interval in detail.health
            ],
        },
        "hosts": [
            {"name": name, "status": status, "pnics": list(pnics)}
            for name, status, pnics in detail.hosts
        ],
        "portgroups": _switch_portgroups_data(session, row),
    }


def _vss_data(session, row: dict) -> dict:
    """A standard switch's sections, in values. `"ports": "6400   6380 free"` was two
    numbers in one string, which is exactly the shape a payload must not have."""
    detail = row.get("_detail")
    if detail is None:
        return {"switch": {"host": row.get("_host")}}
    return {
        "switch": {
            "host": detail.host,
            "host_moref": detail.host_moref,
            "mtu": detail.mtu,
            "ports": detail.ports,
            "ports_free": detail.ports_free,
        },
        "uplinks": [
            {"device": uplink.device, "speed_mb": uplink.speed_mb, "mac": uplink.mac or None}
            for uplink in detail.uplinks
        ],
        "security": dict(detail.security),
        "teaming": dict(detail.teaming),
        "traffic-shaping": dict(detail.shaping),
        "portgroups": _switch_portgroups_data(session, row),
    }


# Types whose `--json` sections are built from values. The rest still come from the
# printed rows, which is what this is replacing, one type at a time.
SECTION_DATA = {
    "ds": _ds_data,
    "vm": _vm_data,
    # A template draws the VM's page and so drew the VM's payload — from the *text*, since
    # nothing claimed the tag.
    "tpl": _vm_data,
    "h": _host_data,
    "cl": _cluster_data,
    "pg": _net_data,
    "rp": _pool_data,
    "va": _vapp_data,
    "pod": _pod_data,
    "vds": _vds_data,
    "vss": _vss_data,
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


def _prefetched(session, row: dict, tag: str) -> dict:
    """The page's row, its managed object wrapped to read each property once.

    The detail pane has done this since the wrapper existed; this page did not, which is
    how `vm info` came to fetch `VirtualMachine.config` eight separate times over the
    wire for one render. What each type reads whole is `pageview.PREFETCH`, one table
    for both surfaces. A session with no `prefetch` — a test's stand-in — gets the row
    untouched, and so does a type no page reads whole properties from.
    """
    from .. import pageview

    props = pageview.PREFETCH.get(row.get("tag") or tag, ())
    obj = row.get("obj")
    if obj is None or not props or not hasattr(session, "prefetch"):
        return row
    return {**row, "obj": session.prefetch(obj, props)}


def _info_for(tag: str, blocks):
    def command(
        ctx: typer.Context,
        ref: str,
        section: list[str] = typer.Option(None, "--section", "-s", help=SECTION_HELP),
    ) -> None:
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _prefetched(session, inventory.resolve_one(session, ref, tag), tag)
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

    command.__doc__ = _INFO_DOC.format(what=TYPES[tag].label.lower())
    return command


# Written once and formatted per type, because six of the seven `info` commands came from
# one factory and so had no help at all — `host info --help` printed its two options and
# nothing about what it was for.
_INFO_DOC = """Everything about one {what}, in fixed sections.

    `--section` narrows it, and `--section ?` says what there is to narrow to. Every
    section is also a command of its own — `host load esxi11` is `host info esxi11 -s
    load`, down to the byte — for the ones you reach for often enough to want a name.
    """


def _evacuation_rows(session, row: dict) -> list:
    """The same pre-flight the host page shows, from the same function."""
    from .. import pageview

    return [(label, value) for label, value in
            _as_kv([("", pageview.evacuation_rows(session, row))])[0][1]]

def _host_blocks(row: dict, session):
    """The host page. Its first three sections come from `pageview`, which is where the
    TUI gets the same three — including the release name and the available-update rows,
    which this surface printed a bare version string instead of."""
    from .. import pageview

    return [
        *_as_kv(pageview.host_blocks(session, row, bar_cells=_cli_bar_cells(12))),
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
            for title, rows in hostview.config_blocks(detail, nics_expanded=long,
                                                  width=render.console().width - 4)]


def _ds_blocks(row: dict, session):
    """The datastore page. Its first four sections come from `pageview`, which is where the
    TUI gets the same four; every bar's width is this surface's business, and so is what
    `--long` means here — on the vSAN table it opens the per-disk-group lines the page
    opens with `b`."""
    from .. import config, pageview

    return [
        *_as_kv(pageview.ds_blocks(session, row, bar_cells=_cli_bar_cells(12))),
        *_as_kv(pageview.ds_breakdown(session, row, bar_cells=_cli_bar_cells(16))),
        *_as_kv(pageview.vsan_blocks(
            session, row, bar_cells=_cli_bar_cells(24),
            width=render.console().width - 4, settings=config.settings(),
            expanded=bool(getattr(session, "_zcli_long", False)))),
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
    rows = _as_kv([("", pageview.vm_list_rows(
        vms, width=render.console().width - 4))])[0][1]
    return [(f"VIRTUAL MACHINES ({len(vms)})",
             rows or [(None, Text("nothing attached", style="muted"))])]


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
    from .. import pageview

    def spelled(label):
        # `" "` → `""`: a value continued onto another line, which this printer marks with
        # an empty label. `""` → `None`: a row that does its own alignment across the full
        # width, which this printer marks with no label at all. The two surfaces read the
        # same two markers in opposite ways, so the translation lives here rather than in
        # the builders, where it would have to be remembered every time.
        if label == pageview.CONTINUED:
            return ""
        return label or None

    return [(title, [(spelled(label), _as_cli_text(value, style))
                     for label, value, style in rows])
            for title, rows in blocks]


def _cluster_live_blocks(row: dict, session) -> list:
    """Utilisation, the per-host table, the VMs, and the DRS and HA configuration.

    Everything the cluster page shows and `cluster info` did not. UTILISATION and PER HOST
    come from `pageview` now; the DRS and HA rows come from the same decoder, so the two
    surfaces cannot drift into disagreeing about what a cluster is set to.
    """
    from .. import config, pageview

    utilisation, per_host = _as_kv(pageview.cluster_load(
        session, row, bar_cells=_cli_bar_cells(24),
        width=render.console().width - 4, settings=config.settings()))

    vms, agents = pageview.cluster_vm_rows(session, row,
                                           width=render.console().width - 4)
    heading = f"VIRTUAL MACHINES ({len(vms)})"
    if agents:
        heading += f"   {agents} agent VMs hidden"

    obj = row.get("obj")
    setup = [] if obj is None else [
        ("DRS", [(label or None, _as_cli_text(value, style))
                 for label, value, style in pageview.drs_rows(obj)]),
        ("HIGH AVAILABILITY", [(label or None, _as_cli_text(value, style))
                               for label, value, style in pageview.ha_rows(obj)]),
    ]
    if obj is not None:
        vsan_rows = pageview.vsan_cluster_rows(session, obj)
        if vsan_rows:
            setup.append(("VSAN", [(label or None, _as_cli_text(value, style))
                                   for label, value, style in vsan_rows]))
    # Capacity, utilisation, DRS, HA, per host, VMs — the same order as the page, and for
    # the same reason: how the cluster is set up belongs beside what it is doing, not
    # under a list of every VM in it.
    return [utilisation, *setup, per_host, (heading, _as_kv([("", vms)])[0][1])]


def _as_cli_text(value, style) -> Text:
    """A page row's value, as text the CLI can print. The page's colours are hex and Rich
    takes them as readily as it takes this console's named styles."""
    if isinstance(value, Text):
        return value
    return Text(str(value), style=style or "")


def _cluster_blocks(row: dict, session):
    from .. import pageview

    # No SERVICES block. It said `drs: fullyAutomated` and `ha: on` — the first row of each
    # of the two sections that now sit a few lines below it, in a section of its own, on the
    # one surface that had it. Two lines of screen for something said again immediately and
    # in more detail.
    return [
        *_as_kv(pageview.cluster_capacity(row)),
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


def _vapp_blocks(row: dict, session):
    """The vApp page. Its sections come from `pageview`, which is where the TUI gets them.

    No start order: the section is gone from both surfaces, and so is the command that
    was its subject. vCenter still honours the order a vApp declares — that is
    `PowerOnVApp_Task`'s job — this tool simply does not read it back or offer to set it.
    """
    from .. import config, pageview

    (state,) = _as_kv(pageview.vapp_blocks(session, row))
    members, count = pageview.vapp_member_rows(
        session, row, width=render.console().width - 4, settings=config.settings())
    return [
        state,
        (f"VIRTUAL MACHINES ({count})", _as_kv([("", members)])[0][1]),
        (
            "PROPERTIES",
            [render.kv("count", str(len(row.get("vAppConfig.property") or [])))],
        ),
    ]


_host_info = _info_for("h", _host_blocks)
_ds_info = _info_for("ds", _ds_blocks)
host_app.command("info")(_host_info)
ds_app.command("info")(_ds_info)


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
    blocks.append((f"VIRTUAL MACHINES ({len(vms)})", _as_kv([("", pageview.vm_list_rows(
        vms, width=render.console().width - 4))])[0][1]))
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
                      # The same box the TUI draws, from the same place. This was a
                      # literal here and `theme.OK` there, so the two surfaces printed
                      # different marks for one field and neither test noticed.
                      + (f"   [{theme.CHECK}] expandable" if expandable else "")),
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


_pool_info = _info_for("rp", _pool_blocks)
pool_app.command("info")(_pool_info)


def _pod_blocks(row: dict, session):
    """The datastore cluster page — every section of it from `pageview`, which is where
    the TUI gets the same three. Only the bar budget is this surface's, and it is the
    terminal rather than a pane."""
    from .. import pageview

    return _as_kv(pageview.pod_blocks(session, row,
                                      width=render.console().width - 4,
                                      cells_for=_cli_bar_cells))


_pod_info = _info_for("pod", _pod_blocks)
ds_cluster_app.command("info")(_pod_info)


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


def _vm_storage_rows(session, row) -> list:
    """STORAGE's totals, from `pageview`. The terminal has no pane to measure, so the bar
    takes what the line leaves once the figures beside it have had their cells."""
    from .. import pageview
    from .. import storage as storage_info

    return _as_kv([("", pageview.vm_storage_rows(
        session, row, vm=row.get("obj"),
        read=lambda: storage_info.vm_storage(session, row["obj"]),
        cells_for=lambda figures: _cli_bar_cells(len(figures) + 8)))])[0][1]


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


def _vds_blocks(row: dict, session):
    """The distributed switch page. Sections from `pageview`, so the pane draws the same."""
    from .. import pageview

    return _as_kv(pageview.vds_blocks(session, row))


def _vss_blocks(row: dict, session):
    """The standard switch page — a different set of sections, on purpose: see
    `pageview.vss_blocks`."""
    from .. import pageview

    return _as_kv(pageview.vss_blocks(session, row))


_net_info = _info_for("pg", _net_blocks)
_vds_info = _info_for("vds", _vds_blocks)
_vss_info = _info_for("vss", _vss_blocks)
_cluster_info = _info_for("cl", _cluster_blocks)
_vapp_info = _info_for("va", _vapp_blocks)
net_app.command("info")(_net_info)
vds_app.command("info")(_vds_info)
vss_app.command("info")(_vss_info)
cluster_app.command("info")(_cluster_info)
vapp_app.command("info")(_vapp_info)


# ── a command per section ────────────────────────────────────────────────────
#
# `host esxi11 -s load` is the spelling somebody types the second time; the first time
# they want `host load esxi11`, because that is how every other verb on the group reads.
# So every section a page can draw is also a command, and it is the *same* command:
# `info` with `--section` already bound, so the two cannot print different things.
#
# The names are asked of the builders rather than listed here. A list would be right on
# the day it was written and wrong the first time a section is added — which is the
# failure this file has had twice already, once for the host's five configuration
# sections and once for the cluster's DRS and HA rows.


class _Blank:
    """An object that answers every attribute with `None`.

    Stands in for a managed object while the sections are being *named*. Several builders
    put their block behind `if row.get("obj") is not None` — the host's five configuration
    sections and the cluster's DRS and HA rows are all gated that way — so probing with no
    object at all names only the sections that survive a missing one.
    """

    def __getattr__(self, name):  # noqa: D105 - the whole class is the docstring
        return None


class _ProbeSession:
    """A session with one row of every type, parented onto the object being probed.

    Enough for the builders that ask *what is inside this* — a pool's nested pools and
    vApps are a section only when there are some — and no more: nothing here reaches a
    vCenter, and a builder that wants more than this raises and is skipped.
    """

    env = _Blank()

    def cached(self, tag: str, builder=None) -> list[dict]:
        import types

        return [{"tag": tag, "name": "probe", "moref": f"{tag}-probe",
                 "path": f"/probe/{tag}", "obj": _Blank(),
                 "parent": types.SimpleNamespace(_moId=_PROBE_MOREF)}]

    def collect(self, *_args, **_kwargs) -> list[dict]:
        return []


_PROBE_MOREF = "probe-1"


def _probe_sections(tag: str, blocks) -> list[str]:
    """Every section this type's page can name, asked of the builder that draws them.

    Twice, because no single probe reaches all of them: with a blank managed object the
    gated sections build, and without one the builders that dereference it — the VM page
    reads `guestFamily` off the guest — get through instead. The union in first-seen order
    is the answer, and a probe that raises contributes nothing rather than taking the
    command line down with it.

    Whether this stays complete is not left to reading: a guard walks the real fixture and
    fails if a page draws a section with no command behind it.
    """
    names: list[str] = []
    # Silenced: a builder records every section it could not read, which is the right thing
    # to do for a reader waiting on that page and is a dozen lines of noise on stderr when
    # nothing is being drawn and only the headings are wanted.
    with log.quiet():
        for obj, session in ((_Blank(), _ProbeSession()), (None, None)):
            row = {"tag": tag, "name": "probe", "moref": _PROBE_MOREF, "path": "/probe",
                   "obj": obj, "config.cpuAllocation": obj, "config.memoryAllocation": obj}
            try:
                built = blocks(row, session)
            except Exception:  # noqa: BLE001 - a probe that fails names nothing
                continue
            for name in _section_names(built):
                if name and name not in names:
                    names.append(name)
    # `_info_for` appends it to every type; `_vm_blocks` carries its own.
    if "ids" not in names:
        names.append("ids")
    return names


def _section_cmd(info, name: str):
    """`info` with `--section` bound to one section, as a command of its own.

    Built from `info`'s own signature rather than retyped, the way `activity_cmds` binds
    `--type`: a flag added to `info` tomorrow is on all sixty of these the same day, and
    the output cannot drift from `info -s <section>` because it *is* that call.
    """
    import functools
    import inspect

    signature = inspect.signature(info)
    kept = [p for pname, p in signature.parameters.items() if pname != "section"]

    @functools.wraps(info)
    def one(*args, **kwargs):
        return info(*args, section=[name], **kwargs)

    one.__signature__ = signature.replace(parameters=kept)
    one.__doc__ = f"The {name.replace('-', ' ').upper()} section, the same as `info -s {name}`."
    # Set after `wraps`, which copies `info`'s own `__dict__` over the top. The mark is how
    # the guard tells a section command from a command that happens to be hidden.
    one.__zcli_section__ = name
    return one


# Every type with an `info`, the group it hangs off, and the builder its sections come
# from. One table, so a type added here gets its section commands with it.
PAGES = {
    "vm": (vm_app, vm_info, _vm_blocks),
    "h": (host_app, _host_info, _host_blocks),
    "ds": (ds_app, _ds_info, _ds_blocks),
    "pod": (ds_cluster_app, _pod_info, _pod_blocks),
    "cl": (cluster_app, _cluster_info, _cluster_blocks),
    "pg": (net_app, _net_info, _net_blocks),
    "vds": (vds_app, _vds_info, _vds_blocks),
    "vss": (vss_app, _vss_info, _vss_blocks),
    "rp": (pool_app, _pool_info, _pool_blocks),
    "va": (vapp_app, _vapp_info, _vapp_blocks),
}


def section_names(tag: str) -> list[str]:
    """The sections `tag`'s page can draw, by name. Public because the guards read it."""
    return _probe_sections(tag, PAGES[tag][2])


def register_sections() -> None:
    """Register the section commands, hidden.

    Hidden because there are sixty of them and `--help` has ten useful lines: a group
    whose listing is buried under `guest-filesystems` and `where-the-space-went` is worse
    at the job `--help` has. They are named in `info`'s own help instead, which is where
    somebody reading about sections already is.

    Called after every other command is registered rather than at import, so a section
    whose name is already a verb on that group can be seen and left alone — a section
    command must never take a name away from something that acts.
    """
    for tag, (group, info, _blocks) in PAGES.items():
        taken = {command.name for command in group.registered_commands}
        taken |= {sub.name for sub in group.registered_groups}
        for name in section_names(tag):
            if name in taken:
                log.mod("cli").debug(f"section {name!r} on {tag} is already a command")
                continue
            group.command(name, hidden=True)(_section_cmd(info, name))
