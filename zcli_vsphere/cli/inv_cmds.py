"""Read-only inventory commands. One implementation, parameterised by object type."""

from __future__ import annotations

from datetime import UTC, datetime

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, objects, render, theme
from ..objects import TYPES, human_bytes
from .across import across as _across
from .across import report_unreachable as _report_unreachable

SECTION_HELP = "Only these sections, repeatable. `--section ?` lists them."

vm_app = typer.Typer(no_args_is_help=True)
host_app = typer.Typer(no_args_is_help=True)
cluster_app = typer.Typer(no_args_is_help=True)
net_app = typer.Typer(no_args_is_help=True)
alarm_app = typer.Typer(no_args_is_help=True)
ds_app = typer.Typer(no_args_is_help=True)
vapp_app = typer.Typer(no_args_is_help=True)
pool_app = typer.Typer(no_args_is_help=True)


def _list_for(spec_tag: str):
    """Build a `list` command for one type. Every list view shares these flags, which is
    the point of the descriptor table — there is nothing type-specific to write."""

    def command(
        ctx: typer.Context,
        pattern: str = typer.Argument(None, help="Inventory path or glob to scope to."),
        filter_: list[str] = typer.Option(None, "--filter", help="Substring match, repeatable."),
        tag: list[str] = typer.Option(None, "--tag", help="category:tag, ANDed, repeatable."),
        sort: str = typer.Option(None, "--sort", help="Column to sort by."),
        limit: int = typer.Option(0, "--limit"),
        show: list[str] = typer.Option(
            None, "--show",
            help="Extra columns, repeatable. Use --show ? to list what is offered."),
        everywhere: bool = typer.Option(
            False, "--all-envs",
            help="Every registered environment, live. -e a,b names a subset instead. "
                 "Also accepted before the command."),
    ) -> None:
        from . import state_of

        state = state_of(ctx)
        spec = TYPES[spec_tag]
        _check_show(show)
        # Either position means the same thing; neither wins over the other.
        names = (list(state.cfg.environments) if everywhere or state.all_envs
                 else state.env_list())

        def gather(session):
            return _scoped(session, spec_tag, pattern, filter_, tag, show)

        rows, total, unreachable = _across(state, names, gather)

        if sort:
            index = {c.header.lower(): c for c in spec.columns}
            column = index.get(sort.lower())
            if column is None:
                from ..errors import UsageError

                raise UsageError(
                    f"unknown sort column: {sort}",
                    hint="columns: " + ", ".join(c.header.lower() for c in spec.columns),
                )
            rows = sorted(rows, key=column.get)
        if limit:
            rows = rows[:limit]

        render.print_list(
            spec,
            rows,
            long=state.long,
            moref=state.moref,
            as_json=state.as_json,
            tags="_tags" in (rows[0] if rows else {}),
            envs=len(names) > 1,
            summary=_summary(spec_tag, rows, total, filter_, pattern, tag,
                             envs=names if len(names) > 1 else None),
        )
        _report_unreachable(unreachable)

    return command


# Every extra column `--show` offers, and what it costs. One entry today, and the reason
# this is a table rather than a string literal in an `if` is that the option read as
# though there were several — "e.g. tags" — while anything else was silently ignored.
SHOW_COLUMNS = {
    "tags": "vSphere tag labels attached to each object · one extra REST call",
}


def listed(values) -> list[str]:
    """`a,b`, `"a b"` and `-x a -x b` are the same request.

    One splitter for `--show`, `--section` and anything else that takes a set: a comma is
    what anybody types first, and a flag that refuses it teaches nothing — it means
    retyping the line with more flags in it. `--fields` already worked this way, which is
    what made the other two look broken rather than different.
    """
    return [part.strip() for value in (values or [])
            for part in str(value).replace(" ", ",").split(",") if part.strip()]


def _check_show(show: list[str] | None) -> None:
    """Answer `--show ?`, and refuse what is not on offer.

    Ignoring an unknown value is the worst of the three possible behaviours: the command
    succeeds, the column is absent, and nothing says why. `--fields ?` on `find` already
    works this way, so the question mark is the idiom rather than a new one.
    """
    from ..errors import UsageError

    asked = listed(show)
    if "?" in asked:
        out = render.console()
        out.print()
        for name, what in SHOW_COLUMNS.items():
            line = Text(f"  {name:<8}", style="info")
            line.append(what, style="muted")
            out.print(line)
        out.print()
        raise typer.Exit()
    unknown = [value for value in asked if value and value not in SHOW_COLUMNS]
    if unknown:
        raise UsageError(
            f"--show does not offer: {', '.join(unknown)}",
            hint="--show " + " · --show ".join(SHOW_COLUMNS),
        )


def _scoped(session, spec_tag, pattern, filter_, tag, show):
    """One environment's rows, scoped and filtered. Returns the rows and the total seen.

    Lifted out of the command unchanged so that running it against four environments is
    running the same code four times rather than a second implementation that agrees with
    it today.
    """
    rows = inventory.rows_for(session, spec_tag)
    total = len(rows)

    if pattern:
        wanted = {r["moref"] for r in inventory.resolve(session, pattern, spec_tag, many=True)}
        rows = [r for r in rows if r["moref"] in wanted]
    for needle in filter_ or []:
        low = needle.strip().lower()
        rows = [r for r in rows if inventory.matches(session, r, low)]
    if tag:
        # One batched association fetch serves every tag filter, so this costs a
        # single extra REST call no matter how large the inventory is.
        from .. import rest

        client = rest.client_for(session)
        wanted = [client.find_tag(label) for label in tag]
        attached = client.attached_map([r["moref"] for r in rows])
        rows = [
            r for r in rows
            if all(t.id in attached.get(r["moref"], []) for t in wanted)
        ]

    if "tags" in listed(show) or tag:
        from .. import rest

        client = rest.client_for(session)
        attached = client.attached_map([r["moref"] for r in rows])
        known = client.tags()
        for row in rows:
            labels = [known[i].label for i in attached.get(row["moref"], []) if i in known]
            row["_tags"] = " ".join(sorted(labels))
    return rows, total


def _summary(spec_tag: str, rows, total: int, filters, pattern, tags=None,
             envs: list[str] | None = None) -> str:
    spec = TYPES[spec_tag]
    counted = total if len(rows) != total else len(rows)
    noun = spec.label.lower() + ("s" if counted != 1 else "")
    text = f"{len(rows)} of {total} {noun}" if len(rows) != total else f"{len(rows)} {noun}"
    scope = []
    if pattern:
        scope.append(pattern)
    if filters:
        scope.append("filter: " + ", ".join(filters))
    if tags:
        scope.append("tags ANDed: " + ", ".join(tags))
    if envs:
        scope.append(f"{len(envs)} environments: " + ", ".join(envs))
    return text + (" · " + " · ".join(scope) if scope else "")


vm_app.command("list")(_list_for("vm"))
host_app.command("list")(_list_for("h"))
cluster_app.command("list")(_list_for("cl"))
net_app.command("list")(_list_for("pg"))
ds_app.command("list")(_list_for("ds"))
vapp_app.command("list")(_list_for("va"))
pool_app.command("list")(_list_for("rp"))
vm_app.command("templates")(_list_for("tpl"))


# ── info ─────────────────────────────────────────────────────────────────────


def _identity(session, row: dict) -> list[tuple[str, Text]]:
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
        ("IDS", _identity(session, row) + [render.kv("uuid", row.get("config.uuid", theme.DASH))]),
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
    except Exception:  # noqa: BLE001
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
        except Exception:  # noqa: BLE001 - a section that cannot be read is absent, not fatal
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
        except Exception:  # noqa: BLE001 - counters never break a payload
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
        except Exception:  # noqa: BLE001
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
        except Exception:  # noqa: BLE001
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
        except Exception:  # noqa: BLE001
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
    except Exception:  # noqa: BLE001 - a section that cannot be read is absent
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
    except Exception:  # noqa: BLE001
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
    except Exception:  # noqa: BLE001 - counters never break a payload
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
        built = _pick_sections(blocks(row, session) + [("IDS", _identity(session, row))],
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
    except Exception:  # noqa: BLE001
        return []
    if not plan.peers:
        return [render.kv("evacuation", "no other host in this cluster", "warn")]

    rows = [
        render.kv("vms to move", f"{plan.running} running"
                                 + (f" · {plan.stopped} off" if plan.stopped else "")),
        render.kv("memory", f"{plan.memory_needed / 1024:.0f} GB needed · "
                            f"{plan.memory_free / 1024:.0f} GB free on {plan.peers} other "
                            f"host{'s' if plan.peers != 1 else ''}"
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
    except Exception:  # noqa: BLE001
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
    except Exception:  # noqa: BLE001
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
    return [
        (
            "NETWORK",
            [
                render.kv("type", row.get("_kind", "std")),
                render.kv("vlan", row.get("_vlan", theme.DASH)),
                render.kv("switch", row.get("_switch", theme.DASH)),
                render.kv("ports", row.get("_ports", theme.DASH)),
            ],
        ),
        (
            "ATTACHED",
            [
                render.kv("vms", str(len(row.get("vm") or []))),
                render.kv("hosts", str(len(row.get("host") or []))),
            ],
        ),
        *_attached_vm_block(session, row),
    ]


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
    except Exception:  # noqa: BLE001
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
    entities = row.get("vAppConfig.entityConfig") or []
    order = sorted(entities, key=lambda e: (e.startOrder or 0))
    rows = [
        (
            "" if i else "order",
            Text(f"{e.startOrder or 0}  ")
            + Text(session.path(e.key._moId).rsplit("/", 1)[-1], style="ink")
            + Text(f"   start {e.startAction or '-'} · stop {e.stopAction or '-'}", style="muted"),
        )
        for i, e in enumerate(order)
    ]
    from .. import pageview

    vms = pageview.attached_vms(session, row)
    return [
        ("STATE", [render.kv("power", row.get("_state", "?"))]),
        (f"VIRTUAL MACHINES ({len(vms)})",
         _vapp_member_rows(row, session) or _vm_list_rows(vms)),
        ("START ORDER", rows),
        (
            "PROPERTIES",
            [render.kv("count", str(len(row.get("vAppConfig.property") or [])))],
        ),
    ]


host_app.command("info")(_info_for("h", _host_blocks))
ds_app.command("info")(_info_for("ds", _ds_blocks))


# ── mounting ─────────────────────────────────────────────────────────────────


def _host_rows(session, wanted: list[str] | None, *, missing_from=None) -> list[dict]:
    """The hosts named, or every host that is missing this datastore.

    Named hosts are resolved rather than matched on the string, so `esxi11` reaches
    `esxi11.cloud.zpod.io` the way it does everywhere else in this tool.
    """
    from .. import mounts
    from ..errors import NotFound

    if wanted:
        rows = inventory.rows_for(session, "h")
        found = []
        for name in wanted:
            try:
                found.append(inventory.resolve_one(session, name, "h"))
                continue
            except NotFound:
                # `esxi12` for `esxi12.cloud.zpod.io`: a host's name is its FQDN and
                # nobody types the domain when every host in the cluster shares it. Only
                # when it is unambiguous — two hosts starting the same way is a question,
                # not a guess.
                short = [row for row in rows
                         if row.get("name", "").split(".", 1)[0] == name.strip()]
                if len(short) != 1:
                    raise
                found.append(short[0])
        return found
    if missing_from is not None:
        return mounts.hosts_without(session, missing_from)
    return inventory.rows_for(session, "h")


def _mount_plan(state, out, share, rows: list[dict], per_host: dict | None = None) -> None:
    """What a mount *would* do, for `--dry-run`.

    Worth having on exactly these two commands: a mount is additive and reversible only
    from the client, and the two ways to get it wrong — a folder with a typo and an adapter
    on the wrong subnet — both look identical until every host has answered. This is the
    cheap way to read it back, and it is the only form of these commands a screenshot may
    be taken of.
    """
    if state.as_json:
        render.print_json({"dry_run": True, **share.as_json(),
                           "hosts": [{"name": row.get("name"), "moref": row.get("moref"),
                                      "vmknic": (per_host or {}).get(row.get("moref", ""))
                                      or share.vmknic or None}
                                     for row in rows]})
        return

    out.print()
    out.print(Padding(Text("would mount ", style="muted")
                      + Text(share.name, style=f"bold {theme.INK}"), (0, 0, 1, 2)))
    for label, value, style in (
            ("server", f"{share.server}:{share.folder}", theme.INK),
            ("protocol", share.protocol, theme.VERSION),
            ("access", "read-only" if share.read_only else "read-write", theme.INK)):
        line = Text("    ")
        line.append(f"{label:<10}", style="muted")
        line.append(value, style=style)
        out.print(line)
    out.print()
    width = max([len(row.get("name", "")) for row in rows] or [10])
    for row in rows:
        line = Text("    ")
        line.append(f"{row.get('name', '?'):<{width + 2}}", style="ink")
        adapter = (per_host or {}).get(row.get("moref", "")) or share.vmknic
        line.append(f"via {adapter}" if adapter else "any adapter", style=theme.MAC)
        out.print(line)
    out.print(Padding(
        Text(f"{len(rows)} host(s) · nothing was changed", style="muted"), (1, 0, 1, 2)))


def _mount_report(out, share, rows: list[dict], results: list) -> int:
    """One line per host, and the tally. Returns how many failed."""
    out.print()
    out.print(Padding(
        Text("mounting ", style="muted") + Text(share.name, style=f"bold {theme.INK}")
        + Text(f"  {share.server}:{share.folder}", style=theme.MUTED)
        + Text(f"  {share.protocol}", style=theme.VERSION)
        + (Text(f"  via {share.vmknic}", style=theme.MAC) if share.vmknic else Text("")),
        (0, 0, 1, 2)))

    width = max([len(r.get("name", "")) for r in rows] or [10])
    failed = 0
    for outcome in results:
        line = Text("  ")
        line.append(f"{outcome.host:<{width + 2}}", style="ink")
        if outcome.ok:
            line.append(f"{theme.OK} ", style="ok")
            line.append(outcome.detail or "mounted", style="ok")
        else:
            failed += 1
            line.append(f"{theme.FAIL} ", style="crit")
            # The host's own words, not a code: this is the whole reason the operator ran
            # it here rather than in the client.
            line.append(outcome.detail or "failed", style="crit")
        out.print(line)
    return failed


@ds_app.command("mount")
def ds_mount(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="The datastore to mount elsewhere."),
    hosts: list[str] = typer.Argument(None, help="Hosts to mount it on. Every host that "
                                                 "does not have it if none are named."),
    vmknic: str = typer.Option(None, "--vmknic",
                               help="Bind the mount to this VMkernel adapter."),
) -> None:
    """Mount an existing NFS datastore on hosts that do not have it.

    The share's details — server, path, protocol, access mode — are read off the datastore
    itself rather than asked for again, so the second host mounts *the same share* as the
    first by construction. With no hosts named it goes to every host in the environment
    that is missing it, which is the question this command exists to answer.

    There is no unmount, here or anywhere in this tool: a datastore with a running VM on it
    is not recoverable from this side of the API, and the operation reads identically to
    the safe one right up until it does not.
    """
    from .. import mounts
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    session = state.session()
    row = inventory.resolve_one(session, ref, "ds")
    share = mounts.share_of(row["obj"])
    if vmknic:
        from dataclasses import replace

        share = replace(share, vmknic=vmknic)

    targets = _host_rows(session, hosts, missing_from=row["obj"])
    if not targets:
        if state.as_json:
            render.print_json({"datastore": share.name, "results": []})
            return
        out.print()
        out.print(Padding(Text(f"every host already has {share.name}", style="ok"),
                          (0, 0, 1, 2)))
        return

    if state.dry_run:
        _mount_plan(state, out, share, targets)
        return

    plan = mounts.Plan(share=share, hosts=targets)
    with render.working(f"mounting {share.name} on {len(targets)} hosts",
                        quiet=state.as_json):
        results = mounts.mount(plan)

    if state.as_json:
        render.print_json({**share.as_json(),
                           "results": [item.as_json() for item in results]})
        return

    failed = _mount_report(out, share, targets, results)
    _mount_tail(out, results, failed)


def _mount_tail(out, results, failed: int) -> None:
    note = Text("  ")
    ok = len(results) - failed
    note.append(f"{ok} mounted", style="ok" if ok else "muted")
    if failed:
        note.append(f" · {failed} failed", style="crit")
    out.print(Padding(note, (1, 0, 1, 0)))
    if failed:
        from ..errors import Partial

        raise Partial(f"{failed} of {len(results)} hosts did not mount it")


@ds_app.command("add")
def ds_add(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="What the datastore will be called."),
    server: str = typer.Option(..., "--server", help="The NFS server."),
    folder: str = typer.Option(..., "--folder", help="The exported path on it."),
    hosts: list[str] = typer.Argument(None, help="Hosts to mount it on. Every host in the "
                                                 "environment if none are named."),
    nfs41: bool = typer.Option(False, "--nfs41", help="NFS 4.1 instead of NFS 3."),
    read_only: bool = typer.Option(False, "--read-only", help="Mount read-only."),
    vmknic: str = typer.Option(None, "--vmknic",
                               help="Bind the mount to this VMkernel adapter. "
                                    "`host=vmk1` repeated names one per host."),
    connections: int = typer.Option(0, "--connections",
                                    help="nConnect: TCP connections per share."),
) -> None:
    """Add an NFS datastore and mount it on hosts.

    The same call as `ds mount`, with the share described rather than read off an existing
    datastore — vSphere has no notion of "a datastore that exists but is mounted nowhere",
    so adding one *is* mounting it on the first host.
    """
    from .. import mounts
    from ..errors import UsageError
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    session = state.session()

    share = mounts.Share(name=name, server=server, folder=folder, nfs41=nfs41,
                         read_only=read_only, vmknic=(vmknic or "") if vmknic and
                         "=" not in (vmknic or "") else "",
                         connections=connections)
    targets = _host_rows(session, hosts)
    if not targets:
        raise UsageError("no hosts in this environment to mount it on")

    # `--vmknic host=vmk1` names one adapter per host; a bare `--vmknic vmk1` is all of
    # them. The two spellings exist because a cluster whose hosts number their adapters
    # differently is the ordinary case, not the exotic one.
    per_host: dict = {}
    if vmknic and "=" in vmknic:
        for pair in vmknic.split(","):
            host_name, _, adapter = pair.partition("=")
            match = next((r for r in targets
                          if r.get("name", "").startswith(host_name.strip())), None)
            if match is None:
                raise UsageError(f"{host_name.strip()} is not one of the hosts named")
            per_host[match["moref"]] = adapter.strip()

    if state.dry_run:
        _mount_plan(state, out, share, targets, per_host)
        return

    plan = mounts.Plan(share=share, hosts=targets, per_host=per_host)
    with render.working(f"mounting {share.name} on {len(targets)} hosts",
                        quiet=state.as_json):
        results = mounts.mount(plan)

    if state.as_json:
        render.print_json({**share.as_json(),
                           "results": [item.as_json() for item in results]})
        return

    failed = _mount_report(out, share, targets, results)
    _mount_tail(out, results, failed)


@ds_app.command("vmknics")
def ds_vmknics(ctx: typer.Context,
               hosts: list[str] = typer.Argument(None, help="Hosts. All of them if none "
                                                            "are named.")) -> None:
    """Which VMkernel adapters each host has, for binding a mount to one."""
    from .. import mounts
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    rows = _host_rows(session, hosts)
    found = [{"host": row.get("name"), "moref": row.get("moref"),
              "vmknics": mounts.vmknics(row["obj"])} for row in rows]

    if state.as_json:
        render.print_json(found)
        return

    out = render.console()
    out.print()
    width = max([len(item["host"] or "") for item in found] or [10])
    for item in found:
        line = Text("  ")
        line.append(f"{item['host']:<{width + 2}}", style="ink")
        line.append("  ".join(item["vmknics"]) or theme.DASH, style=theme.MAC)
        out.print(line)
    out.print(Padding(Text(f"  {len(found)} hosts", style="muted"), (1, 0, 1, 0)))
net_app.command("info")(_info_for("pg", _net_blocks))
cluster_app.command("info")(_info_for("cl", _cluster_blocks))
vapp_app.command("info")(_info_for("va", _vapp_blocks))


# ── ls / find ────────────────────────────────────────────────────────────────


def ls_cmd(
    ctx: typer.Context,
    path: str = typer.Argument("/", help="Inventory path to list."),
) -> None:
    """Walk one level of the inventory path tree."""
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    rows = inventory.ls(session, path)

    if state.as_json:
        render.print_json(
            [
                {"type": r["tag"], "name": r.get("name"), "path": r["path"],
                 "moref": r["moref"]}
                for r in rows
            ]
        )
        return

    out = render.console()
    out.print()
    for row in rows:
        line = Text("  ")
        if state.moref:
            line.append(f"{row['moref']:<14}", style="muted")
        line.append_text(objects.marker(row["tag"]))
        line.append(row["path"] if not state.long else row.get("name", ""))
        if row["tag"] in ("f", "dc") and row.get("childEntity") is not None:
            line.append(f"   {len(row['childEntity'])} children", style="muted")
        elif row.get("runtime.powerState"):
            glyph, style = theme.power_glyph(row["runtime.powerState"])
            line.append("   ")
            line.append(f"{glyph} {'on' if row['runtime.powerState'] == 'poweredOn' else 'off'}",
                        style=style)
        out.print(line)
    noun = "entry" if len(rows) == 1 else "entries"
    out.print(Padding(Text(f"{len(rows)} {noun}", style="muted"), (1, 0, 1, 2)))


def related_cmd(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Name, inventory path or moref."),
    type_: str = typer.Option(None, "--type", help="Type tag, when a name is ambiguous."),
) -> None:
    """Objects reachable from one object, grouped by type.

    The CLI half of the TUI's `v`: from a VM, the host running it, the datastores its disks
    sit on and the portgroups its NICs are in; from a vApp, its members. Answers the question
    a support call actually asks — "what else is involved here" — without a walk through the
    inventory.
    """
    from .. import related
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    row = inventory.resolve_one(session, ref, type_)
    groups = related.related(session, row)

    if state.as_json:
        render.print_json({
            "object": {"type": row["tag"], "name": row.get("name"), "moref": row["moref"],
                       "path": row["path"]},
            "related": [
                {"type": tag, "name": r.get("name"), "moref": r["moref"], "path": r["path"]}
                for tag, rows in groups for r in rows
            ],
        })
        return

    out = render.console()
    out.print()
    if not groups:
        out.print(Padding(Text("nothing related to this object", style="muted"), (0, 0, 1, 2)))
        return
    for tag, rows in groups:
        spec = TYPES.get(tag)
        head = Text("  ")
        head.append_text(objects.marker(tag))
        head.append(f"{spec.plural if spec else tag.upper()}", style="head")
        head.append(f"   {len(rows)}", style="muted")
        out.print(head)
        for related_row in rows:
            line = Text("    ")
            line.append_text(objects.marker(tag))
            line.append(f"{related_row.get('name', ''):<32.31}")
            line.append(related_row["path"], style="muted")
            out.print(line)
    total = sum(len(rows) for _tag, rows in groups)
    out.print(Padding(Text(f"{total} related to {row.get('name', '?')}", style="muted"),
                      (1, 0, 1, 2)))


def find_cmd(
    ctx: typer.Context,
    pattern: str = typer.Argument("", help="Substring to search for."),
    type_: str = typer.Option(None, "--type", help="Restrict to one type tag."),
    fields_: str = typer.Option(
        None, "--fields",
        help="Comma-separated columns to show. Needs --type: fields belong to a type. "
             "Use --fields ? to list what this type offers.",
    ),
    sort: str = typer.Option(None, "--sort", help="Field to sort by. Prefix with - to reverse."),
    everywhere: bool = typer.Option(
        False, "--all-envs",
        help="Every registered environment, live. -e a,b names a subset instead. "
             "Also accepted before the command. An environment that will not answer "
             "falls back to its cached index.",
    ),
) -> None:
    """Search every object type, grouped by type.

    With ``--type`` it becomes a table you shape: ``--fields`` chooses the columns and
    ``--sort`` orders them, the same two controls the TUI's Search view offers on Ctrl+F.
    """
    from .. import fields as field_table
    from ..errors import UsageError
    from . import state_of

    state = state_of(ctx)
    tags = (type_,) if type_ else None
    # Either position means the same thing, as on the list views: `--all-envs find vcsa`
    # and `find vcsa --all-envs` are one request, and `find` declaring its own copy is
    # what made the first of those silently search one environment.
    names = (list(state.cfg.environments) if everywhere or state.all_envs
             else state.env_list())

    def gather(session):
        found = inventory.search(session, pattern, tags)
        flat = [row for rows in found.values() for row in rows]
        return flat, len(flat)

    rows, _total, unreachable = _across(state, names, gather)
    # An environment that would not answer still has its index on disk, and a photograph
    # of it is worth more than a silence: the age travels with every row so nobody reads
    # a two-day-old answer as a live one.
    rows += _from_indexes([name for name, _why in unreachable], pattern, type_)
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row.get("tag", "?"), []).append(row)

    if fields_ and not type_:
        raise UsageError("--fields needs --type: objects of different types share no fields")

    if fields_ == "?":
        offered = field_table.available(type_ or "", rows)
        render.console().print(Padding(
            Text("\n".join(label for _key, label in offered), style="info"), (1, 0, 1, 2)))
        return

    # Without --fields this is the flat grouped listing it has always been.
    if not fields_ and not sort:
        _find_grouped(state, grouped, envs=len(names) > 1)
        _report_unreachable([(name, f"{why} — searched its index instead")
                             for name, why in unreachable])
        return

    keys = field_table.parse_keys(fields_, type_ or "", rows) if fields_ \
        else field_table.default_keys(type_ or "")
    sort_key = keys[0]
    reverse = False
    if sort:
        reverse = sort.startswith("-")
        sort_key = field_table.parse_keys(sort.lstrip("-"), type_ or "", rows)[0]
    rows = field_table.sorted_rows(rows, sort_key, type_ or "", reverse=reverse)

    if state.as_json:
        render.print_json([field_table.as_json(r, keys, type_ or "") for r in rows])
        return

    widths = field_table.widths(rows, keys, type_ or "")
    out = render.console()
    out.print()
    header = Text("  ")
    for key, width in zip(keys, widths, strict=True):
        header.append(f"{field_table.heading(type_ or '', key)[:width]:<{width + 2}}",
                      style="table.header")
    out.print(header)
    for row in rows:
        line = Text("  ")
        for key, width in zip(keys, widths, strict=True):
            line.append(f"{field_table.value(row, key, type_ or '')[:width]:<{width + 2}}")
        out.print(line)
    noun = "object" if len(rows) == 1 else "objects"
    out.print(Padding(Text(f"{len(rows)} {noun}", style="muted"), (1, 0, 1, 2)))


def _from_indexes(names: list[str], pattern: str, type_: str | None) -> list[dict]:
    """The cached index of each named environment, as rows the listing can print.

    Read from disk, never from the network — which is the point: this is what is left when
    a vCenter will not answer. An index is a photograph, and one taken two days ago is
    worth having and worth knowing about, so the age comes with it.
    """
    if not names:
        return []
    from .. import index as index_mod

    out = []
    for name in names:
        hits, _unindexed = index_mod.everywhere(
            pattern, only=[name], tags=(type_,) if type_ else None)
        for row in hits:
            out.append({**row, "_env": name, "_indexed": row.get("_age", "")})
    return out


def _find_grouped(state, grouped: dict, *, envs: bool = False) -> None:
    """The default listing: every type, grouped, one line each."""
    if state.as_json:
        render.print_json(
            [
                {"type": t, "name": r.get("name"), "path": r["path"], "moref": r["moref"],
                 **({"env": r["_env"]} if r.get("_env") else {})}
                for t, rows in grouped.items()
                for r in rows
            ]
        )
        return

    out = render.console()
    out.print()
    total = 0
    # Which vCenter a hit came from, when there is more than one to have come from. Three
    # VMs called `vcsa` on three lines with no environment on them is not a search result,
    # it is a riddle.
    width = max([4, *(len(row.get("_env", "")) for rows in grouped.values()
                      for row in rows)]) if envs else 0
    for tag, rows in grouped.items():
        total += len(rows)
        for row in rows:
            line = Text("  ")
            if envs:
                line.append(f"{row.get('_env', ''):<{width + 2}}", style="accent")
            line.append_text(objects.marker(tag))
            # Truncate one cell shorter than the field is wide, so a full-length name
            # keeps a gutter instead of touching the power glyph beside it.
            line.append(f"{row.get('name', ''):<28.27}")
            if row.get("runtime.powerState"):
                glyph, style = theme.power_glyph(row["runtime.powerState"])
                line.append(f"{glyph} ", style=style)
            line.append(row["path"], style="muted")
            # An answer that came from a photograph says so, and says how old it is.
            if row.get("_indexed"):
                line.append(f"   from its index, {row['_indexed']}", style="warn")
            out.print(line)
    # "1 matches in 1 groups" is what a format string writes and nobody says. The count
    # is the last thing read on the screen and it should not be the one thing on it that
    # looks unfinished.
    groups = len(grouped)
    summary = (f"{total} match{'es' if total != 1 else ''} "
               f"in {groups} group{'s' if groups != 1 else ''}")
    out.print(Padding(Text(summary, style="muted"), (1, 0, 1, 2)))


# ── host services ────────────────────────────────────────────────────────────
#
# Mirrors ``govc host.service <op> KEY``, driven through ``ServiceSystem`` rather than a
# shell on the host.

service_app = typer.Typer(no_args_is_help=True)
host_app.add_typer(service_app, name="service", help="Host services (SSH, shell, ntpd).")


@service_app.command("list")
def service_list(ctx: typer.Context, ref: str) -> None:
    """List a host's services, with whether each comes back by itself after a reboot."""
    from .. import ops
    from . import state_of

    state = state_of(ctx)
    host = inventory.resolve_one(state.session(), ref, "h")["obj"]
    rows = sorted(ops.services(host), key=lambda s: s.key.lower())

    if state.as_json:
        render.print_json([
            {"key": s.key, "label": s.label, "running": s.running,
             "policy": s.policy, "enabled": s.enabled, "required": s.required}
            for s in rows
        ])
        return

    table = render.grid(padding=(0, 1))
    for column in ("KEY", "LABEL", "STATE", "POLICY"):
        table.add_column(Text(column, style="muted"))
    for svc in rows:
        table.add_row(
            Text(svc.key, style="bold" if svc.key == ops.SSH_SERVICE else ""),
            # Not `[:36]`: a hand-cut value is a truncation the terminal's width has no
            # say in, which is the fault this listing had everywhere else.
            Text(svc.label, style="muted"),
            Text("running" if svc.running else "stopped",
                 style="ok" if svc.running else "muted"),
            Text(f"{svc.policy}", style="ok" if svc.enabled else "muted"),
        )
    out = render.console()
    out.print()
    out.print(Padding(table, (0, 0, 1, 2)))


def _service_op(run, doc: str):
    def command(
        ctx: typer.Context,
        ref: str = typer.Argument(..., help="Host name, path or moref."),
        service: str = typer.Argument(None, help="Service key, e.g. TSM-SSH. Defaults to SSH."),
    ) -> None:
        from .. import ops
        from . import state_of

        state = state_of(ctx)
        host = inventory.resolve_one(state.session(), ref, "h")["obj"]
        message = run(ops, host, service)
        if state.as_json:
            render.print_json({"host": host.name, "result": message})
            return
        render.console().print(
            Padding(Text(f"{theme.OK} {message}", style="ok"), (1, 0, 1, 2))
        )

    command.__doc__ = doc
    return command


service_app.command("start")(_service_op(
    lambda ops, host, svc: ops.service_start(host, svc), "Start a service now."))
service_app.command("stop")(_service_op(
    lambda ops, host, svc: ops.service_stop(host, svc), "Stop a service now."))
service_app.command("restart")(_service_op(
    lambda ops, host, svc: ops.service_restart(host, svc),
    "Restart a service, starting it if it was stopped."))
service_app.command("enable")(_service_op(
    lambda ops, host, svc: ops.service_set_policy(host, "on", svc),
    "Make the service start with the host (policy on)."))
service_app.command("disable")(_service_op(
    lambda ops, host, svc: ops.service_set_policy(host, "off", svc),
    "Stop the service starting with the host (policy off)."))


# ── host maintenance ─────────────────────────────────────────────────────────
#
# The TUI has had this on `m` and `x` since the host page existed; it was missing here,
# which is the sort of gap the parity rule is for. Both surfaces call ops.maintenance.

maint_app = typer.Typer(no_args_is_help=True)
host_app.add_typer(maint_app, name="maintenance",
                   help="Enter or leave maintenance mode.")


def _maint_op(enter: bool, doc: str):
    def command(
        ctx: typer.Context,
        ref: str = typer.Argument(..., help="Host name, path or moref."),
    ) -> None:
        from .. import ops
        from . import state_of

        state = state_of(ctx)
        host = inventory.resolve_one(state.session(), ref, "h")["obj"]
        message = ops.maintenance(host, enter)
        if state.as_json:
            render.print_json({"host": host.name, "result": message})
            return
        render.console().print(
            Padding(Text(f"{theme.OK} {host.name} {message}", style="ok"), (1, 0, 1, 2))
        )

    command.__doc__ = doc
    return command


maint_app.command("enter")(_maint_op(
    True, "Enter maintenance mode. vCenter evacuates the running VMs first, so on a "
          "cluster without DRS this waits until the host is empty."))
maint_app.command("exit")(_maint_op(False, "Leave maintenance mode."))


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
        except Exception:  # noqa: BLE001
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
    except Exception:  # noqa: BLE001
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


# ── alarms ───────────────────────────────────────────────────────────────────


def _alarms(state, pattern: str = "", *, everywhere: bool = False) -> list:
    """Triggered alarms, across every environment the run covers.

    `--all-envs` and `-e "a, b"` mean here what they mean on the listings. They meant
    nothing: this asked `state.session()` for one vCenter and the flag went to the floor,
    so `alarm list --all-envs` answered about whichever vCenter was the default — the one
    place where "which of my vCenters is unhappy" is the whole question.
    """
    from .. import metrics
    from .across import across, report_unreachable

    names = state.env_names(everywhere)

    def gather(session):
        # `all_alarms` scans the estate, so a vCenter that answers its login and nothing
        # else lands here rather than in `across`'s connection handling.
        found = list(metrics.all_alarms(session))
        if names and len(names) > 1:
            for alarm in found:
                alarm.env = session.env.name
        return found, len(found)

    alarms, _total, unreachable = across(state, names, gather)
    report_unreachable(unreachable)
    if not pattern:
        return alarms
    needle = pattern.lower()
    return [a for a in alarms
            if needle in a.name.lower() or needle in a.entity.lower()
            or needle == a.key.lower()]


@alarm_app.command("list")
def alarm_list(
    ctx: typer.Context,
    pattern: str = typer.Argument("", help="Filter by alarm name, object or key."),
    acknowledged: bool = typer.Option(True, "--acknowledged/--unacknowledged",
                                      help="Include alarms somebody has already accepted."),
    everywhere: bool = typer.Option(False, "--all-envs",
                                    help="Every registered environment. Accepted before "
                                         "the command too."),
) -> None:
    """Every triggered alarm, worst first — on this vCenter or on every one."""
    from . import state_of

    state = state_of(ctx)
    alarms = [a for a in _alarms(state, pattern, everywhere=everywhere)
              if acknowledged or not a.acknowledged]

    if state.as_json:
        render.print_json([
            {"key": a.key, "name": a.name, "severity": a.severity, "object": a.entity,
             "type": a.entity_type, "acknowledged": a.acknowledged,
             "acknowledged_by": a.acknowledged_by,
             "time": a.time.isoformat() if a.time else None,
             **({"env": a.env} if getattr(a, "env", "") else {})}
            for a in alarms
        ])
        return

    out = render.console()
    out.print()
    width = max((len(getattr(a, "env", "") or "") for a in alarms), default=0)
    for alarm in alarms:
        line = Text("  ")
        if width:
            line.append(f"{getattr(alarm, 'env', '') or '':<{width + 2}}", style="accent")
        line.append(f"{alarm.severity:<9}",
                    style={"critical": "crit", "warning": "warn"}.get(alarm.severity, "muted"))
        line.append(f"{alarm.name[:38]:<40}", style="muted" if alarm.acknowledged else "ink")
        line.append(f"{alarm.entity[:22]:<24}", style="muted")
        line.append(alarm.key, style="info")
        if alarm.acknowledged:
            line.append(f"   acknowledged by {alarm.acknowledged_by or '?'}", style="muted")
        out.print(line)
    out.print(Padding(Text(f"{len(alarms)} triggered", style="muted"), (1, 0, 1, 2)))


def _report(line: str, note: str = "") -> None:
    out = render.console()
    out.print()
    text = Text(f"  {line}", style="ok")
    if note:
        text.append(f"   {note}", style="muted")
    out.print(text)
    out.print()


def _one_alarm(state, ref: str):
    from ..errors import NotFound, UsageError

    matches = _alarms(state, ref)
    if not matches:
        raise NotFound(f"no triggered alarm matches {ref!r}",
                       hint="zcli-vsphere alarm list")
    if len(matches) > 1:
        # The same rule the object resolver follows: name every candidate, do nothing.
        lines = "\n".join(f"    {a.key}  {a.name} on {a.entity}" for a in matches[:8])
        raise UsageError(f"{ref!r} matches {len(matches)} alarms:\n{lines}",
                         hint="use the key")
    return matches[0]


@alarm_app.command("ack")
def alarm_ack(ctx: typer.Context, ref: str = typer.Argument(..., help="Alarm key or name.")) -> None:
    """Acknowledge a triggered alarm: it stays red, and records who accepted it."""
    from .. import ops
    from . import state_of

    state = state_of(ctx)
    alarm = _one_alarm(state, ref)
    message = ops.acknowledge_alarm(state.session(), alarm)
    _report(f"{theme.OK} {message}", f"on {alarm.entity}")


@alarm_app.command("clear")
def alarm_clear(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Alarm key or name — picks the kind to clear."),
    yes: bool = typer.Option(False, "-y", "--yes"),
) -> None:
    """Clear the event-triggered alarms of one kind.

    vSphere has no per-alarm reset. `AlarmManager` acknowledges one alarm and clears by
    *filter* — status, entity type, trigger type — so this takes an alarm to say which
    kind you mean and then clears all of them. It lists what it will clear first.

    Only the event-triggered ones: a metric alarm is re-evaluated within seconds and comes
    straight back, so clearing it achieves nothing but a flicker and hides that the
    condition is still true.
    """
    import typer as _typer

    from .. import ops
    from ..errors import Aborted
    from . import state_of

    state = state_of(ctx)
    alarm = _one_alarm(state, ref)
    also = ops.clears_with(alarm, _alarms(state))

    out = render.console()
    out.print()
    out.print(Padding(Text(f"{theme.WARN} this clears by kind, not by row — "
                           f"{len(also)} alarm(s):", style="warn"), (0, 0, 1, 2)))
    for other in also[:12]:
        out.print(Text(f"    {other.severity:<9}", style="muted")
                  + Text(f"{other.name[:40]:<42}", style="ink")
                  + Text(other.entity, style="muted"))
    if not (yes or state.yes) and not _typer.confirm(f"\n  Clear {len(also)} alarm(s)?",
                                                     default=False):
        raise Aborted("cancelled by the operator")

    message = ops.clear_alarms(state.session(), alarm)
    _report(f"{theme.OK} {message}",
            "metric alarms are not touched: vCenter re-evaluates those itself")


def _activity(state, reader, limit: int, ref: str, type_: str, everywhere: bool, kind: str):
    """`events` and `tasks`, across whichever environments the run covers.

    Both refused `-e "cloud, timetest"` outright and ignored `--all-envs`, which on the two
    commands whose whole subject is *what has been happening* is the wrong half of the
    estate to answer about. One environment behaves exactly as before, including its
    exceptions; several is a warning per vCenter that will not answer and an `env` on every
    row, because "who powered that off" is a question about a named vCenter.

    A named object is resolved per environment: the same VM name exists in four labs, and
    an object one of them does not have is skipped rather than ending the run.
    """
    from .across import across, report_unreachable

    names = state.env_names(everywhere)
    several = len(names) > 1

    def gather(session):
        entity = None
        if ref:
            try:
                entity = inventory.resolve_one(session, ref, type_)["obj"]
            except Exception:  # noqa: BLE001 - not here is not an error across four
                if several:
                    return [], 0
                raise
        found = reader(session, entity, limit)
        if several:
            for item in found:
                item["env"] = session.env.name
        return found, len(found)

    rows, _total, unreachable = across(state, names, gather)
    report_unreachable(unreachable)
    # Newest first across the set, then the printer turns it round: a merged answer sorted
    # per environment would interleave two histories in blocks rather than in order.
    rows.sort(key=lambda item: (item.get("time") or item.get("start")
                                or item.get("queued") or _EPOCH_TEXT), reverse=True)
    return rows[:limit] if several else rows


# The floor for sorting a merged history: an item with no timestamp goes last rather than
# raising when it meets one that has a date.
_EPOCH_TEXT = datetime(1970, 1, 1, tzinfo=UTC)


def events_cmd(
    ctx: typer.Context,
    ref: str = typer.Argument(None, help="Any object: VM, host, cluster, datastore…"),
    type_: str = typer.Option(None, "--type", help="Restrict the lookup to one type tag."),
    limit: int = typer.Option(20, "-n", "--limit"),
    everywhere: bool = typer.Option(False, "--all-envs",
                                    help="Every registered environment. Accepted before "
                                         "the command too."),
) -> None:
    """What vCenter has recorded lately, for one object or the whole environment.

    The same list the TUI shows on `e`. Scoped to the object itself rather than its
    children: a cluster's own events are about the cluster, and four hundred VM power-ons
    underneath would bury them.
    """
    from .. import ops
    from . import state_of
    from .ops_cmds import _print_activity

    state = state_of(ctx)
    _print_activity(state, _activity(state, ops.recent_events, limit, ref, type_,
                                     everywhere, "event"), kind="event")


def _since(text: str) -> datetime:
    """`2h`, `30m`, `7d`, or a date. What "lately" means, said out loud.

    Relative first, because that is how the question arrives — *what ran in the last two
    hours* — and an absolute date for the times somebody is reconciling against a ticket.
    """
    from datetime import timedelta

    from ..errors import UsageError

    text = (text or "").strip().lower()
    units = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
    if text and text[-1] in units and text[:-1].replace(".", "", 1).isdigit():
        return datetime.now(UTC) - timedelta(**{units[text[-1]]: float(text[:-1])})
    for shape in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, shape).replace(tzinfo=UTC)
        except ValueError:
            continue
    raise UsageError(f"cannot read {text!r} as a time",
                     detail="relative: 30m, 2h, 7d, 1w — or a date: 2026-08-21, "
                            "2026-08-21 14:00",
                     hint="zcli-vsphere task --since 2h")


def _matches(item: dict, *, user: str, name: str, message: str,
             since=None, until=None) -> bool:
    """Whether one task passes the filters. Every filter is a substring, case-insensitive.

    Substring rather than glob or regex: the questions these answer are "what did *root*
    do", "what *snapshot* work ran", "which one mentions *NFS-05*" — and every one of them
    is typed from memory of half a name.
    """
    import re as _re

    def has(value, wanted: str) -> bool:
        if not wanted:
            return True
        text = str(value or "")
        # A slash-wrapped pattern is a regular expression: the escape hatch, for when a
        # substring is not enough and the alternative is piping into grep and losing the
        # colours and the columns.
        if len(wanted) > 1 and wanted.startswith("/") and wanted.endswith("/"):
            return bool(_re.search(wanted[1:-1], text, _re.IGNORECASE))
        return wanted.lower() in text.lower()

    when = item.get("start") or item.get("queued")
    if since is not None and (when is None or when < since):
        return False
    if until is not None and (when is None or when > until):
        return False
    return (has(item.get("user"), user)
            and has(item.get("name"), name)
            and has(f"{item.get('error') or ''} {item.get('target') or ''}", message))


def tasks_cmd(
    ctx: typer.Context,
    ref: str = typer.Argument(None, help="Any object: VM, host, cluster, datastore…"),
    type_: str = typer.Option(None, "--type", help="Restrict the lookup to one type tag."),
    limit: int = typer.Option(20, "-n", "--limit"),
    user: str = typer.Option(None, "--user",
                             help="Only tasks this account ran. Substring: `root`, "
                                  "`administrator`."),
    name: str = typer.Option(None, "--name",
                             help="Only tasks whose name matches: `snapshot`, `PowerOn`. "
                                  "Wrap in slashes for a regular expression."),
    message: str = typer.Option(None, "--message",
                                help="Only tasks whose target or error mentions this."),
    since: str = typer.Option(None, "--since",
                              help="Only tasks since then: 30m, 2h, 7d, 1w, or a date."),
    until: str = typer.Option(None, "--until", help="Only tasks before then. Same shapes."),
    everywhere: bool = typer.Option(False, "--all-envs",
                                    help="Every registered environment. Accepted before "
                                         "the command too."),
) -> None:
    """What vCenter has been doing lately, for one object or the whole environment.

    The twin of `event`, and it was not one: tasks lived under `vm` while events lived at
    the top level, so the same question — *what happened to this* — was asked two
    different ways depending on which half of the answer you wanted. `vm task` still works
    and runs this same code.

    The filters are what turns a wall of history into an answer:

        zcli-vsphere task --user root --since 2h
        zcli-vsphere task --name snapshot --since 7d --all-envs
        zcli-vsphere task --message NFS-05
        zcli-vsphere task --name /(?i)poweroff|reset/ --since 1w

    Each is a case-insensitive substring, or a regular expression when wrapped in slashes.
    They are applied after the history is read, so `-n` is how many tasks are *read* and
    the filters decide how many of them you see — raise it when a filter comes back thin.
    """
    from .. import ops
    from . import state_of
    from .ops_cmds import _print_activity

    state = state_of(ctx)
    items = _activity(state, ops.recent_tasks, limit, ref, type_, everywhere, "task")
    if any((user, name, message, since, until)):
        window = (_since(since) if since else None, _since(until) if until else None)
        items = [item for item in items
                 if _matches(item, user=user or "", name=name or "",
                             message=message or "", since=window[0], until=window[1])]
    _print_activity(state, items, kind="task")


def _ssh_cmd(tag: str):
    def command(ctx: typer.Context,
                ref: str = typer.Argument(..., help="Name, path or moref."),
                print_only: bool = typer.Option(False, "--print",
                                                help="Print the command instead of running it.")) -> None:
        """Open an SSH session to this object.

        Replaces this process rather than wrapping it, so the session behaves exactly as
        if you had typed it: your keys, your agent, your escape sequences, your exit code.
        """
        import os
        import shutil

        from .. import ops
        from ..errors import UsageError
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, tag)
        line, why = ops.ssh_target(row)
        if not line:
            raise UsageError(why or "nothing to connect to")
        if print_only or state.as_json:
            if state.as_json:
                render.print_json({"command": line})
            else:
                render.console().print(line)
            return
        if shutil.which("ssh") is None:
            raise UsageError("ssh is not on PATH")
        parts = line.split()
        os.execvp(parts[0], parts)

    return command


# ── snapshots, read-only ─────────────────────────────────────────────────────
#
# Read-only on purpose, and stated here so nobody adds the other half by reflex: there is
# no create, no revert, no delete, on either surface. A revert on the wrong VM is
# unrecoverable and takes everything written since with it, and the one thing a terminal
# tool is unusually good at is doing something to the object you did not mean.
#
# What is missing from an estate is the *reading*: which VMs are carrying snapshots,
# how old, how deep, and which node is current. That is a question nobody can answer from
# the vSphere client without opening VMs one at a time.

snap_app = typer.Typer(no_args_is_help=True)
vm_app.add_typer(snap_app, name="snapshot",
                 help="Read a VM's snapshots: the tree, and what it is costing.")


def _snapshot_targets(session, refs: list[str] | None):
    """The VM rows to read: the ones named, or every VM in the environment."""
    if refs:
        return [inventory.resolve_one(session, ref, "vm") for ref in refs]
    return inventory.rows_for(session, "vm")


def _chain_depth(snapshots) -> int:
    return max((snap.depth for snap in snapshots), default=-1) + 1


def _snapshot_summary(row: dict, snapshots: list) -> dict:
    """One VM's snapshot state, as values. The shape `--json` returns."""
    oldest = max((snap.age_days for snap in snapshots), default=0)
    current = next((snap for snap in snapshots if snap.current), None)
    return {
        "vm": row.get("name"),
        "moref": row.get("moref"),
        "path": row.get("path"),
        "snapshots": len(snapshots),
        "depth": _chain_depth(snapshots),
        "oldest_days": oldest,
        "current": current.name if current else None,
        "with_memory": sum(1 for snap in snapshots if snap.has_memory),
    }


def _age_style(days: int) -> str:
    """A snapshot is a debt: a week is a note, three months is a problem."""
    return "crit" if days > 90 else "warn" if days > 7 else "muted"


@snap_app.command("list")
def snapshot_list(
    ctx: typer.Context,
    refs: list[str] = typer.Argument(None, help="VMs to read. Every VM if none are named."),
    everywhere: bool = typer.Option(False, "--all-envs",
                                    help="Every registered environment. Accepted before "
                                         "the command too."),
    days: int = typer.Option(0, "--older-than", help="Only VMs whose oldest is older."),
) -> None:
    """Which VMs are carrying snapshots, how many, how old and how deep.

    One batched read of the whole environment: the snapshot tree is a collectable
    property, so a hundred VMs cost one call rather than a hundred. Sizes are not — they
    come out of `layoutEx`, which is heavy — so they live on `snapshot tree` for one VM.
    """
    from .. import storage as storage_info
    from . import state_of
    from .across import across, report_unreachable

    state = state_of(ctx)
    out = render.console()
    names = state.env_names(everywhere)

    def gather(session):
        rows = _snapshot_targets(session, refs)
        trees = storage_info.snapshots_across(session, rows)
        found = [_snapshot_summary(row, trees[row["moref"]])
                 for row in rows if row["moref"] in trees]
        found = [item for item in found if item["oldest_days"] >= days]
        found.sort(key=lambda item: (-item["oldest_days"], item["vm"] or ""))
        return found, len(rows)

    rows, scanned, unreachable = across(state, names, gather)
    report_unreachable(unreachable)

    if state.as_json:
        render.print_json(rows)
        return

    out.print()
    if not rows:
        where = "these vCenters" if len(names) > 1 else "this vCenter"
        note = f" older than {days} days" if days else ""
        out.print(Padding(Text(f"no snapshots{note} on {where}", style="muted"),
                          (0, 0, 1, 2)))
        return

    width = max(len(str(item.get("_env") or "")) for item in rows) if len(names) > 1 else 0
    for item in rows:
        line = Text("  ")
        if width:
            line.append(f"{item.get('_env', ''):<{width + 2}}", style="accent")
        line.append_text(objects.marker("vm"))
        line.append(f"{item['vm'] or '?':<32.31}", style="ink")
        line.append(f"{item['snapshots']:>3} ", style=theme.SNAPSHOT)
        line.append(f"{'snapshot' if item['snapshots'] == 1 else 'snapshots':<10}",
                    style="muted")
        line.append(f"oldest {item['oldest_days']:>4}d  ", style=_age_style(item["oldest_days"]))
        line.append(f"depth {item['depth']}  ", style="muted")
        if item["with_memory"]:
            line.append(f"{item['with_memory']} with memory  ", style="muted")
        line.append(f"current: {item['current'] or theme.DASH}", style="muted")
        out.print(line)

    carrying = len(rows)
    worst = max(item["oldest_days"] for item in rows)
    note = Text(f"  {carrying} of {scanned} VM{'' if scanned == 1 else 's'} carrying "
                f"snapshots", style="muted")
    note.append(f" · oldest {worst} days", style=_age_style(worst))
    if len(names) > 1:
        note.append(f" · {len(names)} environments: {', '.join(names)}", style="muted")
    out.print(Padding(note, (1, 0, 1, 0)))


def _tree_payload(row: dict, info) -> dict:
    """One VM's tree, as values — the shape `--json` returns for each VM."""
    return {
        **_snapshot_summary(row, info.snapshots),
        "total_bytes": info.snapshot_bytes or None,
        "tree": [
            {
                "name": snap.name,
                "description": snap.description or None,
                "created": snap.created.isoformat() if snap.created else None,
                "age_days": snap.age_days,
                "depth": snap.depth,
                "size_bytes": snap.size,
                "with_memory": snap.has_memory,
                "quiesced": snap.quiesced,
                "current": snap.current,
            }
            for snap in info.snapshots
        ],
    }


@snap_app.command("tree")
def snapshot_tree(
    ctx: typer.Context,
    ref: str = typer.Argument(None, help="A VM. Every VM carrying snapshots if absent."),
    everywhere: bool = typer.Option(False, "--all-envs",
                                    help="Every registered environment. Accepted before "
                                         "the command too."),
) -> None:
    """Snapshot trees, with sizes and the current node marked.

    One VM when you name one, every VM carrying snapshots when you do not — and across
    environments with `--all-envs` or `-e "cloud, vcf910400"`, because "where are the
    snapshots" is an estate-wide question and answering it one vCenter at a time is what
    the flag exists to avoid.

    The sizes come from each VM's file layout, which is a read per VM rather than one for
    the estate: `snapshot list` is the cheap sweep, and this is the one that costs
    something. On a linear chain the nth redo log belongs to the nth snapshot; on a
    branched tree it does not, and those are left unsized rather than attributed to the
    wrong branch.
    """
    from .. import storage as storage_info
    from ..errors import NotFound
    from . import state_of
    from .across import across, report_unreachable

    state = state_of(ctx)
    out = render.console()
    names = state.env_names(everywhere)
    several = len(names) > 1

    def gather(session):
        try:
            rows = _snapshot_targets(session, [ref] if ref else None)
        except NotFound:
            # A name that is not in *this* vCenter is not an error across four of them.
            if several:
                return [], 0
            raise
        # The estate sweep first, so the per-VM file-layout read only happens for VMs that
        # actually carry something. A named VM skips it: one read is cheaper than a sweep,
        # and the answer for a VM with no snapshots is a tree saying so.
        carrying = {} if ref else storage_info.snapshots_across(session, rows)
        found = []
        for row in rows:
            if not ref and row["moref"] not in carrying:
                continue
            info = storage_info.vm_storage(session, row["obj"])
            if info.snapshots or ref:
                found.append({"row": row, "info": info})
        return found, len(found)

    found, _total, unreachable = across(state, names, gather)
    report_unreachable(unreachable)

    if state.as_json:
        render.print_json([
            {**_tree_payload(item["row"], item["info"]),
             **({"env": item["_env"]} if item.get("_env") else {})}
            for item in found
        ])
        return

    out.print()
    if not found or not any(item["info"].snapshots for item in found):
        where = "these vCenters" if several else "this vCenter"
        subject = f"{ref} has" if ref else f"nothing on {where} has"
        out.print(Padding(Text(f"{subject} snapshots", style="muted"), (0, 0, 1, 2)))
        return

    total_bytes = 0
    oldest = 0
    for index, item in enumerate(found):
        row, info = item["row"], item["info"]
        if not info.snapshots:
            continue
        if index:
            out.print()
        head = Text("  ")
        head.append_text(objects.marker("vm"))
        head.append(row.get("name", "?"), style=f"bold {theme.INK}")
        if item.get("_env"):
            head.append(f"   {item['_env']}", style=theme.AMBER)
        out.print(head)
        out.print(_snapshot_tree_text(info.snapshots))
        total_bytes += info.snapshot_bytes or 0
        oldest = max(oldest, max(snap.age_days for snap in info.snapshots))

    drawn = [item for item in found if item["info"].snapshots]
    note = Text(f"  {storage_info.plural(len(drawn), 'VM')} carrying "
                f"{sum(len(item['info'].snapshots) for item in drawn)} snapshots",
                style="muted")
    if total_bytes:
        note.append(f" · {human_bytes(total_bytes)}", style=theme.SNAPSHOT)
    note.append(" · oldest ", style="muted")
    note.append(f"{oldest} days", style=_age_style(oldest))
    if several:
        note.append(f" · {len(names)} environments: {', '.join(names)}", style="muted")
    out.print(Padding(note, (1, 0, 1, 0)))


def _snapshot_shape(snapshots: list) -> list[str]:
    """The `├─`/`└─` prefix for each row, from the depths the walk recorded.

    A snapshot chain is the one place in this tool where the shape *is* the information:
    two children of one parent mean a branch somebody made deliberately, and a list sorted
    by date hides that completely. The flattened tree is depth-first, so a node is the last
    of its parent when the next node at its own depth does not exist before a shallower one
    — and the vertical bars above it are the ancestors that are *not* last.
    """
    last_at: list[bool] = []
    out: list[str] = []
    for index, snap in enumerate(snapshots):
        last = True
        for other in snapshots[index + 1:]:
            if other.depth < snap.depth:
                break
            if other.depth == snap.depth:
                last = False
                break
        del last_at[snap.depth:]
        last_at.append(last)
        # One column per ancestor, a bar where that ancestor still has children coming.
        # Indexed by *depth*: the bar above `post-upgrade` belongs to `pre-upgrade`, its
        # own parent, and reading the root's flag instead drew the branch as a straight
        # line — which is the one thing this drawing exists to show.
        bars = "".join("   " if last_at[level] else "│  " for level in range(snap.depth))
        out.append(bars + ("└─ " if last else "├─ "))
    return out


def _snapshot_tree_text(snapshots: list) -> Text:
    """The tree as a tree, one line per snapshot."""
    out = Text()
    shape = _snapshot_shape(snapshots)
    # The prefix and the name share one column, so everything after them lines up however
    # deep the tree goes: a date that moves three cells right per level is a column you
    # cannot read down.
    width = max((len(prefix) + len(snap.name) for snap, prefix
                 in zip(snapshots, shape, strict=True)), default=20)
    width = min(max(width, 24), 46)
    for snap, prefix in zip(snapshots, shape, strict=True):
        out.append("  " + prefix, style=theme.LINE)
        room = max(8, width - len(prefix))
        # Padded one wider than it truncates, so a name of exactly the column width still
        # has a gap after it: `VM Snapshot 8/26/2025, 12:26:52 PM← current` was one row of
        # this, and it is the third time this fault has been written in this codebase.
        out.append(f"{snap.name:<{room + 1}.{room}}",
                   style=f"bold {theme.INK}" if snap.current else theme.MUTED)
        out.append("← current  " if snap.current else "           ", style=theme.AMBER)
        out.append(f"{snap.created:%Y-%m-%d %H:%M}  " if snap.created else " " * 18,
                   style=theme.MUTED)
        out.append(f"{snap.age_days:>4}d  ", style=_age_style(snap.age_days))
        out.append(f"{human_bytes(snap.size) if snap.size else theme.DASH:>9}  ",
                   style=theme.SNAPSHOT if snap.size else theme.MUTED)
        out.append("with memory" if snap.has_memory else "disk only", style=theme.MUTED)
        if snap.quiesced:
            out.append("  quiesced", style=theme.MUTED)
        out.append("\n")
        if snap.description:
            out.append("  " + prefix.replace("└─ ", "   ").replace("├─ ", "│  "),
                       style=theme.LINE)
            out.append(f"  {snap.description}\n", style=theme.MUTED)
    return out


@snap_app.command("info")
def snapshot_info(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Name, inventory path or moref."),
    name: str = typer.Argument(None, help="A snapshot by name. The current one if absent."),
) -> None:
    """Everything about one snapshot: when, how big, memory, quiesced, where in the tree."""
    from .. import storage as storage_info
    from ..errors import NotFound
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    row = inventory.resolve_one(session, ref, "vm")
    info = storage_info.vm_storage(session, row["obj"])
    snapshots = info.snapshots

    if not snapshots:
        raise NotFound(f"{row.get('name', '?')} has no snapshots")

    if name:
        matches = [snap for snap in snapshots if snap.name == name]
        if not matches:
            raise NotFound(
                f'no snapshot named "{name}" on {row.get("name", "?")}',
                near=[snap.name for snap in snapshots][:6],
            )
        snap = matches[0]
    else:
        snap = next((s for s in snapshots if s.current), snapshots[-1])

    parent = next((other for other in reversed(snapshots[:snapshots.index(snap)])
                   if other.depth == snap.depth - 1), None)
    children = [other.name for other in snapshots[snapshots.index(snap) + 1:]
                if other.depth == snap.depth + 1
                and all(between.depth > snap.depth
                        for between in snapshots[snapshots.index(snap) + 1:
                                                 snapshots.index(other)])]

    payload = {
        "vm": row.get("name"),
        "name": snap.name,
        "description": snap.description or None,
        "created": snap.created.isoformat() if snap.created else None,
        "age_days": snap.age_days,
        "depth": snap.depth,
        "size_bytes": snap.size,
        "with_memory": snap.has_memory,
        "quiesced": snap.quiesced,
        "current": snap.current,
        "parent": parent.name if parent else None,
        "children": children,
    }
    if state.as_json:
        render.print_json(payload)
        return

    out = render.console()
    out.print()
    out.print(Padding(render.panel(snap.name, f"{row.get('name', '?')} · snapshot"),
                      (0, 0, 0, 2)))
    rows = [
        render.kv("vm", row.get("name", "?")),
        render.kv("taken", f"{snap.created:%Y-%m-%d %H:%M}" if snap.created else theme.DASH),
        ("age", Text(f"{snap.age_days} days", style=_age_style(snap.age_days))),
        render.kv("size", human_bytes(snap.size) if snap.size
                  else "not attributable on a branched tree"),
        render.kv("memory", "captured" if snap.has_memory else "disk only"),
        render.kv("quiesced", "yes" if snap.quiesced else "no"),
        render.kv("current", "yes" if snap.current else "no"),
        render.kv("parent", parent.name if parent else "none — this is a root"),
        render.kv("children", ", ".join(children) if children else "none — this is a leaf"),
    ]
    if snap.description:
        rows.insert(1, render.kv("description", snap.description))
    # `sections` prints; printing what it returns puts a `None` under the block.
    render.sections([("SNAPSHOT", rows)])
    out.print()


vm_app.command("ssh")(_ssh_cmd("vm"))
host_app.command("ssh")(_ssh_cmd("h"))


def _find_elsewhere(state, pattern: str, type_: str | None) -> None:
    """The same search, against every other environment's cached index.

    Read from disk, never from the network: answering live would mean logging into four
    vCenters before the first letter had finished being typed. The age of each answer is
    shown because an index is a photograph, and one taken two days ago is worth having and
    worth knowing about.
    """
    from .. import index as index_mod

    hits, unindexed = index_mod.everywhere(
        pattern, exclude=state.env_name or "", tags=(type_,) if type_ else None
    )
    out = render.console()
    if hits:
        out.print(Padding(Text("elsewhere", style="sect"), (1, 0, 0, 2)))
        for row in hits:
            line = Text("  ")
            line.append(f"{row['_env']:<12}", style="accent")
            line.append(f"{row.get('tag', ''):<5}", style="head")
            line.append(f"{row.get('name', ''):<28.27}")
            line.append(f"{row.get('path', '')}", style="muted")
            line.append(f"   {row['_age']}", style="muted")
            out.print(line)
    if unindexed:
        out.print(Padding(
            Text(f"{theme.WARN} not indexed: {', '.join(unindexed)} — "
                 f"zcli-vsphere -e NAME index", style="warn"), (1, 0, 0, 2)))
    elif not hits:
        out.print(Padding(Text("nothing elsewhere", style="muted"), (1, 0, 0, 2)))


def _index_counts(rows: list[dict]) -> list[tuple[str, int]]:
    """How many of each type an index holds, from the top of the inventory down.

    Asked for: "explain what we are indexing while doing it". `27 objects` says nothing
    about whether the datastores made it in — and a type this account cannot see is
    skipped silently by the builder, so the breakdown is also how you find out.

    Ordered by the hierarchy rather than by count: the vCenter, then its datacenters, then
    compute, then the things a workload sits on, then the workload. Sorting by size put a
    datacenter under a folder because a vCenter happened to have more folders, which reads
    as an ordering that means something and does not.
    """
    counts: dict[str, int] = {}
    for row in rows:
        tag = row.get("tag") or "?"
        counts[tag] = counts.get(tag, 0) + 1
    order = objects.hierarchy_order()
    return sorted(counts.items(),
                  key=lambda pair: (order.index(pair[0]) if pair[0] in order else 99,
                                    pair[0]))


def _index_tree(rows: list[dict], indent: str = "    ") -> Text:
    """What an index holds, as a tree under the environment that holds it.

    One line per type, biggest first, each in the colour that type wears everywhere else
    in this tool — so a reader who knows the explorer's green for a VM does not have to
    read the word. The counts line up in a column of their own: `51` and `1` in a run of
    prose are two numbers you have to hunt for, and hunting for numbers is the whole
    reason this listing exists.
    """
    counts = _index_counts(rows)
    if not counts:
        return Text()

    def named(tag: str, count: int) -> str:
        spec = TYPES.get(tag)
        if spec is None:
            return tag
        return (spec.label if count == 1 else spec.plural).lower()

    # Measured on the labels that are actually drawn: sizing on the plurals put
    # `distributed switch` — the singular, two characters shorter — out of line with the
    # column it sits in.
    width = max(len(named(tag, count)) for tag, count in counts)
    # The same marker the explorer draws — icon or three coloured letters, whichever the
    # operator has set on F10 — so a type looks the same wherever this tool mentions it.
    # A bare line of trunk between the heading and the first branch: the tree needs room
    # to breathe under the environment's name, and a blank line alone would cut the two
    # apart rather than space them.
    out = Text(f"{indent}│\n", style=theme.LINE)
    for index, (tag, count) in enumerate(counts):
        spec = TYPES.get(tag)
        label = named(tag, count)
        last = index == len(counts) - 1
        out.append(f"{indent}{'└' if last else '├'}─ ", style=theme.LINE)
        out.append_text(objects.marker(tag))
        out.append(f"{label:<{width}}", style=objects.tint(spec.colour if spec else ""))
        out.append(f"   {count:>4}\n", style=theme.MUTED)
    return out


# What the index is, said where somebody is already looking at it. The F10 setting
# explains the staleness and `--help` explains the flags; neither is on screen at the
# moment you run this, and "37 objects · 17h ago" answers none of the questions a reader
# has about a file they did not know existed.


def _index_preamble(width: int):
    """The three things worth knowing about the index, above the listing.

    A two-column grid rather than a paragraph: the wrapped half of "what it is" was landing
    back under the label, which reads as a fourth entry with no name. The commands stay in
    the amber every key in this tool wears — a block of uniform grey is one nobody reads.
    """
    grid = render.grid(padding=(0, 2), show_header=False)
    grid.add_column(width=13, style=theme.CYAN, no_wrap=True)
    grid.add_column(width=max(40, min(width, 104) - 20), overflow="fold")

    what = Text("a local copy of what each vCenter holds — names, paths, morefs and the "
                "addresses a search matches on.", style=theme.MUTED)

    reads = Text()
    reads.append("Ctrl+K", style=theme.AMBER)
    reads.append(" and ", style=theme.MUTED)
    reads.append("find --all-envs", style=theme.AMBER)
    reads.append(", to answer about the vCenters you are not connected to — four "
                 "environments for the cost of one connection.", style=theme.MUTED)

    costs = Text("one inventory read, when you run ", style=theme.MUTED)
    costs.append("index refresh", style=theme.AMBER)
    costs.append(". Nothing is fetched behind your back, no credential is stored, and "
                 "nothing is in it that you cannot already see on screen — every answer "
                 "served from it carries its age.", style=theme.MUTED)

    grid.add_row("what it is", what)
    grid.add_row("what reads it", reads)
    grid.add_row("what it costs", costs)
    return grid


def _index_heading(name: str, rows: list[dict], age: str = "", *,
                   stale: bool = False, mark: str = "") -> Text:
    """`cloud   37 objects · 16h ago`, with the tree hanging below it."""
    line = Text("  ")
    if mark:
        line.append(f"{mark} ", style="ok")
    line.append(f"{name}", style=f"bold {theme.INK}")
    line.append(f"   {len(rows)} object{'' if len(rows) == 1 else 's'}", style=theme.MUTED)
    if age:
        line.append(" · ", style=theme.LINE)
        line.append(age, style=theme.ORANGE if stale else theme.MUTED)
    return line


index_app = typer.Typer(no_args_is_help=True)


@index_app.command("list")
def index_list(ctx: typer.Context) -> None:
    """What each environment's index holds, and how old it is."""
    from .. import index as index_mod
    from ..config import load as load_config
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    entries = {name: index_mod.load(name) for name in load_config().environments}

    if state.as_json:
        render.print_json([
            {
                "env": name,
                "objects": len(entry.rows) if entry.written else 0,
                "written": entry.written or None,
                "age_seconds": round(entry.age) if entry.written else None,
                "indexed": bool(entry.written),
                "by_type": dict(_index_counts(entry.rows)) if entry.written else {},
            }
            for name, entry in entries.items()
        ])
        return

    out.print()
    out.print(Padding(_index_preamble(out.width), (0, 0, 1, 2)))
    # Against the operator's own staleness setting — the one F10 explains — rather than a
    # number chosen here, so "stale" means the same thing in both surfaces.
    from .. import config as config_mod

    ttl = config_mod.settings().index_ttl_minutes * 60
    for index, (name, entry) in enumerate(entries.items()):
        if index:
            out.print()
        if not entry.written:
            line = Text("  ")
            line.append(name, style=f"bold {theme.INK}")
            line.append("   never indexed", style="warn")
            line.append("   zcli-vsphere index refresh", style=theme.MUTED)
            out.print(line)
            continue
        out.print(_index_heading(name, entry.rows, entry.age_text(),
                                 stale=not entry.fresh(ttl)))
        out.print(_index_tree(entry.rows), end="")
    stale = sum(1 for entry in entries.values() if entry.written and not entry.fresh(ttl))
    note = f"{len(entries)} environment{'' if len(entries) == 1 else 's'}"
    if stale:
        note += f" · {stale} stale — zcli-vsphere index refresh --all-envs"
    out.print(Padding(Text(note, style="muted"), (1, 0, 1, 2)))


@index_app.command("refresh")
def index_refresh(
    ctx: typer.Context,
    everywhere: bool = typer.Option(False, "--all-envs",
                                    help="Index every registered environment in one run. "
                                         "Accepted before the command too."),
) -> None:
    """Write the search index for this environment, or for every one.

    One inventory read per vCenter, stored beside the config: names, paths, morefs and the
    addresses a search matches on — no credentials, nothing you cannot already see on
    screen. It is what `Ctrl+K` searches for the vCenters you are *not* connected to, and
    what `find --all-envs` falls back to when one will not answer.

    Says what went in, by type: `27 objects · 14 virtual machines · 4 hosts …`. A type the
    account cannot see is skipped rather than failing, so the breakdown is also the check.
    """
    from .. import index as index_mod
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    names = state.env_names(everywhere)

    written = []
    failed = []
    for name in names or [None]:
        try:
            session = state.session(name) if name else state.session()
            entry = index_mod.refresh(session, session.env.name)
        except Exception as exc:  # noqa: BLE001 - one vCenter must not end the run
            from ..errors import ZcliError

            failed.append((name, exc.message if isinstance(exc, ZcliError) else str(exc)))
            continue
        written.append((session.env.name, entry))

    if state.as_json:
        render.print_json({
            "indexed": [
                {"env": name, "objects": len(entry.rows),
                 "by_type": dict(_index_counts(entry.rows))}
                for name, entry in written
            ],
            "failed": [{"env": name, "error": why} for name, why in failed],
        })
        if failed:
            raise typer.Exit(3)
        return

    out.print()
    for index, (name, entry) in enumerate(written):
        if index:
            out.print()
        out.print(_index_heading(name, entry.rows, mark=theme.OK))
        out.print(_index_tree(entry.rows), end="")
    for name, why in failed:
        line = Text("  ")
        line.append(f"{theme.FAIL} ", style="crit")
        line.append(f"{name:<14}", style="ink")
        line.append(why, style="crit")
        out.print(line)
    out.print(Padding(Text(f"{len(written)} of {len(written) + len(failed)} indexed",
                           style="muted"), (1, 0, 1, 2)))
    if failed:
        raise typer.Exit(3)


def inspect_cmd(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Name, inventory path or moref."),
    type_: str = typer.Option(None, "--type", help="Type tag, when a name is ambiguous."),
    path: str = typer.Option(
        None, "--path",
        help="Descend into one property: --path config.hardware, or config.hardware.device.0."),
    methods: bool = typer.Option(False, "--methods", help="List the operations instead."),
    schema: bool = typer.Option(
        False, "--schema", help="The type only: no vCenter is contacted for values."),
) -> None:
    """What a managed object really is: its VMODL type, properties and methods.

    Every other view here is curated — the fields worth reading, named the way an operator
    says them. This is the raw object, for the case those cannot serve: what a property is
    actually called, what type it holds, which privilege it needs, and what vCenter has in
    it right now.

    Values come back in one batched read, and a property vCenter refuses is shown as
    refused rather than left blank — the difference between "unset" and "you may not read
    this" is most of the reason to look.
    """
    from .. import inspection
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    row = inventory.resolve_one(session, ref, type_)
    obj = inspection.object_of(session, row)
    if obj is None:
        from ..errors import UsageError

        raise UsageError(f"{row.get('name', ref)} has no managed object to inspect")
    info = inspection.describe(obj)

    if methods:
        _inspect_methods(state, row, info)
        return

    values, refused = ({}, {})
    if not schema:
        with render.working(f"reading {len(info.props)} properties", quiet=state.as_json):
            values, refused = inspection.read(session, obj, [p.name for p in info.props])

    if path:
        _inspect_path(state, row, info, values, refused, path)
        return

    nodes = [
        inspection.Node(label=prop.name, type_name=prop.type_name,
                        value=values.get(prop.name), refused=refused.get(prop.name))
        for prop in info.props
    ]
    if state.as_json:
        render.print_json({
            "object": {"name": row.get("name"), "moref": row["moref"], "path": row["path"]},
            "type": _type_json(info),
            "properties": [
                {"name": prop.name, "type": prop.type_name, "optional": prop.optional,
                 "privilege": prop.privilege, "set": node.value is not None,
                 "refused": node.refused, "value": node.preview()}
                for prop, node in zip(info.props, nodes, strict=True)
            ],
        })
        return

    _inspect_header(row, info)
    _inspect_nodes(nodes, [p.optional for p in info.props])
    render.console().print(Padding(Text(
        f"{len(info.props)} properties · {len(info.methods)} methods · "
        f"--path NAME to descend · --methods for the operations", style="muted"), (1, 0, 1, 2)))


def _type_json(info) -> dict:
    return {"name": info.name, "wsdl": info.wsdl, "version": info.version,
            "inherits": info.bases}


def _inspect_header(row: dict, info) -> None:
    out = render.console()
    out.print()
    subtitle = Text(info.name, style="ink")
    subtitle.append(f"  {row['moref']}", style="muted")
    if info.bases:
        subtitle.append("   ← " + " ← ".join(info.bases), style="muted")
    out.print(Padding(render.panel(row.get("name", "?"), subtitle), (0, 0, 0, 2)))


def _inspect_nodes(nodes, optional: list[bool] | None = None) -> None:
    """One line per field: what it is called and could hold, then what is in it.

    Two columns rather than three. The declared type rides with the name it belongs to —
    `rootFolder(Folder)` — because a column of its own is a column's worth of space taken
    from the values, which are the part being read. A trailing `?` marks an optional
    property, so an empty one can be told from a missing one.
    """
    out = render.console()
    heads = [f"{n.label}({n.type_name}{'?' if optional and optional[i] else ''})"
             for i, n in enumerate(nodes)]
    # Capped: one fully-qualified VMODL type name should not push every value on the
    # page off to the right. A longer head keeps its name and takes its value with it.
    width = min(52, max([len(h) for h in heads] + [8]))
    out.print()
    for node, name in zip(nodes, heads, strict=True):
        line = Text("  ")
        # A field that is set reads as ink, an unset optional as muted: the shape of the
        # object is visible down the left edge without reading a single value.
        style = "crit" if node.refused else ("ink" if node.value is not None else "muted")
        line.append(node.label, style=style)
        line.append(name[len(node.label):], style="muted")
        line.append(" " * max(2, width - len(name) + 2))
        line.append(node.preview(), style="warn" if node.refused else "info")
        if node.container:
            line.append("  ›", style="muted")
        out.print(line)


def _inspect_path(state, row, info, values, refused, path: str) -> None:
    """Descend into one property. Free: the batched read already brought the subtree back."""
    from .. import inspection
    from ..errors import UsageError

    head = path.split(".")[0]
    if head not in values:
        why = refused.get(head)
        raise UsageError(
            f"{head} is {'refused: ' + why if why else 'not set on this object'}",
            hint=f"zcli-vsphere inspect {row.get('name', row['moref'])}",
        )
    value, problem = inspection.walk(values[head], path.split(".", 1)[1] if "." in path else "")
    if problem:
        raise UsageError(f"{path}: {problem}",
                         hint=f"zcli-vsphere inspect {row.get('name', row['moref'])}")

    nodes = inspection.children(value)
    if state.as_json:
        render.print_json({
            "object": {"name": row.get("name"), "moref": row["moref"]},
            "path": path,
            "type": inspection.type_name(type(value)),
            "value": inspection.preview(value),
            "fields": [{"name": n.label, "type": n.type_name, "value": n.preview()}
                       for n in nodes],
        })
        return

    out = render.console()
    out.print()
    title = Text(f"  {row.get('name', '?')}", style="bold")
    title.append(f" · {path}", style="info")
    title.append(f"   {inspection.type_name(type(value))}", style="muted")
    out.print(title)
    if not nodes:
        out.print(Padding(Text(inspection.preview(value), style="ink"), (1, 0, 1, 2)))
        return
    _inspect_nodes(nodes)
    out.print(Padding(Text(f"{len(nodes)} fields set · --path {path}.NAME to go deeper",
                           style="muted"), (1, 0, 1, 2)))


def _inspect_methods(state, row, info) -> None:
    """The operations, with the signature vCenter checks and the privilege it wants."""
    if state.as_json:
        render.print_json({
            "object": {"name": row.get("name"), "moref": row["moref"]},
            "type": _type_json(info),
            "methods": [
                {"name": m.name, "signature": m.signature(), "result": m.result,
                 "privilege": m.privilege,
                 "params": [{"name": p.name, "type": p.type_name, "optional": p.optional}
                            for p in m.params]}
                for m in info.methods
            ],
        })
        return

    _inspect_header(row, info)
    out = render.console()
    out.print()
    for method in info.methods:
        line = Text("  ")
        line.append(method.signature(), style="ink")
        if method.privilege:
            line.append(f"   needs {method.privilege}", style="muted")
        out.print(line)
    out.print(Padding(Text(f"{len(info.methods)} methods", style="muted"), (1, 0, 1, 2)))
