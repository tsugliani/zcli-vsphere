"""Host services, maintenance mode, and the VMkernel adapter listing."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, render, theme
from .apps import (
    host_app,
)

SECTION_HELP = "Only these sections, repeatable. `--section ?` lists them."


# ── VMkernel adapters ────────────────────────────────────────────────────────
#
# This lived under `datastore` because the only thing that consumed it was `datastore add
# --vmknic`. That was the wrong way round: a VMkernel port is a property of a host, and
# putting the listing beside the one command that reads it hides it from everybody asking
# the question for any other reason — which adapter carries vMotion, which one is on the
# storage VLAN, which host is the odd one out.
#
# It also answered the question it existed for badly. `esxi11  vmk0 vmk1 vmk10 vmk50` is
# four names and no facts: you cannot pick the adapter on the storage subnet from a list
# of adapters, because the subnet is exactly what it does not say.


@host_app.command("vmknics")
def host_vmknics(ctx: typer.Context,
                 hosts: list[str] = typer.Argument(None, help="Hosts. All of them if none "
                                                              "are named.")) -> None:
    """Every host's VMkernel adapters, with the addresses that tell them apart.

    The same rows the host page's VMKERNEL PORTS section shows, across the estate rather
    than one host at a time — which is the form the question takes, since picking an
    adapter means comparing hosts:

        zcli-vsphere host vmknics                     # every host
        zcli-vsphere host vmknics esxi11              # one of them
        zcli-vsphere host vmknics --json | jq '.[].vmknics[] | select(.vlan)'

    Columns are measured across every host in the answer, so the addresses line up down
    the page and an adapter on the wrong subnet is visible without reading a single row.
    """
    from .. import hostinfo, hostview
    from ..errors import fault_text
    from . import state_of
    from .ds_cmds import _host_rows

    state = state_of(ctx)
    session = state.session()
    found = []
    for row in _host_rows(session, hosts):
        try:
            adapters = hostinfo.gather(session, row["obj"]).vmknics
        except Exception as exc:  # noqa: BLE001 - one unreachable host is not the answer
            found.append({"host": row.get("name"), "moref": row.get("moref"),
                          "error": fault_text(exc), "vmknics": []})
            continue
        found.append({"host": row.get("name"), "moref": row.get("moref"),
                      "vmknics": adapters})

    if state.as_json:
        render.print_json([
            {**item, "vmknics": [hostinfo.vmknic_data(vmk) for vmk in item["vmknics"]]}
            for item in found
        ])
        return

    # Measured over the whole answer rather than per host: three hosts drawn one under
    # another with their own column widths step in and out down the page, and the point of
    # the listing is that the addresses can be compared at a glance.
    every = [vmk for item in found for vmk in item["vmknics"]]
    widths = hostview.vmknic_widths(every, full=True)
    device_w = max((len(vmk.device) for vmk in every), default=4) + 2

    out = render.console()
    out.print()
    for item in found:
        out.print(Padding(Text(item["host"] or "?", style="ink"), (0, 0, 0, 2)))
        if item.get("error"):
            out.print(Padding(Text(item["error"], style="crit"), (0, 0, 0, 4)))
        for vmk in item["vmknics"]:
            line = Text(f"{vmk.device:<{device_w}}", style=theme.MAC)
            line.append_text(hostview.vmknic_line(vmk, widths, full=True))
            out.print(Padding(line, (0, 0, 0, 4)))
        if not item["vmknics"] and not item.get("error"):
            out.print(Padding(Text("no VMkernel adapters", style="muted"), (0, 0, 0, 4)))
    from ..objects import plural

    out.print(Padding(Text(f"{plural(len(found), 'host')} · "
                           f"{plural(len(every), 'adapter')}", style="muted"),
                      (1, 0, 1, 2)))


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




# ── advanced settings ────────────────────────────────────────────────────────
#
# `esxcli system settings advanced list` without an ssh session, and the audit it exists
# for: whether the memory-sharing tunables are the same on every host in a cluster, and
# which of the thirteen hundred somebody has moved off its default.
#
# There is no `add` and no `rm`. The catalogue comes from the ESXi build — `UpdateOptions`
# against a key the host does not declare is refused — and nothing removes one. Read, or
# write; those are the two things a setting does.

settings_app = typer.Typer(no_args_is_help=True)
host_app.add_typer(settings_app, name="settings",
                   help="A host's advanced settings (Mem.*, Syslog.*, UserVars.*).")


def _settings_of(state, ref: str, *, fresh: bool = False):
    """`(host object, row, every setting on it)` for one host named on a command line."""
    from .. import settings as settings_mod

    row = inventory.resolve_one(state.session(), ref, "h")
    host = row["obj"]
    return host, row, settings_mod.read(state.session(), host, fresh=fresh)


# How wide a value may be in the listing before it is cut. `Config.Etc.motd` is the whole
# login banner — sixteen lines of it — and left whole it took sixteen rows of the table and
# squeezed DEFAULT and RANGE into `D…` and `0 – …`. One row per setting, and `get` is where
# the whole value lives.
VALUE_MAX = 34


def _one_line(value) -> str:
    """A value as a single line. A newline inside a table cell is a row that is not one."""
    text = str(value)
    return " ⏎ ".join(part.strip() for part in text.splitlines() if part.strip()) \
        if "\n" in text else text


def _value_text(setting, *, cap: int | None = None) -> Text:
    """A setting's current value, in the accent when it is not the default.

    Amber is the palette's role for *a value somebody set*, which is exactly what a changed
    setting is — and it means the changed rows are findable by eye down a listing of a
    thousand without a column that says `changed`.
    """
    shown = _one_line(setting.value) if setting.value != "" else theme.DASH
    if cap and len(shown) > cap:
        shown = shown[:cap - 1] + "…"
    return Text(shown, style="val" if setting.changed else "ink", no_wrap=True)


@settings_app.command("list")
def settings_list(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Host name, path or moref."),
    pattern: str = typer.Option(None, "--filter", "-f",
                                help="Only keys containing this, or matching this glob: "
                                     "`mem`, `Mem.*`, `*.ShareScan*`."),
    changed: bool = typer.Option(False, "--changed",
                                 help="Only what differs from the host's own default."),
) -> None:
    """Every advanced setting on a host, with what it would be if nobody had touched it.

    The default column is the point. A thousand rows of current values answer nothing on
    their own; beside the default they answer the question people actually have, which is
    what somebody changed and whether the hosts in this cluster agree:

        zcli-vsphere host settings list esxi11.zcli-qa.zpod.io
        zcli-vsphere host settings list esxi11 --filter Mem.Share
        zcli-vsphere host settings list esxi11 --changed
        zcli-vsphere --json host settings list esxi11 -f Mem. | jq '.[] | {key, value}'

    Per-logger `Syslog.loggers.*` settings are never counted as changed: their declared
    default is 0, meaning *take the global one*, so all two hundred of them would read as
    modified and bury the fifteen that are.
    """
    from .. import settings as settings_mod
    from . import state_of

    state = state_of(ctx)
    _host, row, every = _settings_of(state, ref)
    rows = settings_mod.matching(every, pattern)
    if changed:
        rows = [item for item in rows if item.changed]

    if state.as_json:
        render.print_json([item.as_json() for item in rows])
        return

    table = render.grid(padding=(0, 2))
    for column in ("KEY", "VALUE", "DEFAULT", "TYPE", "RANGE"):
        table.add_column(Text(column, style="muted"), no_wrap=True)
    for item in rows:
        default = theme.DASH if item.default is None else (
            _one_line(item.default) or theme.DASH)
        table.add_row(
            Text(item.key, style="ink", no_wrap=True),
            _value_text(item, cap=VALUE_MAX),
            Text(default[:VALUE_MAX - 1] + "…" if len(default) > VALUE_MAX else default,
                 style="muted", no_wrap=True),
            Text(item.kind, style="muted"),
            Text(item.range_text or theme.DASH, style="muted", no_wrap=True),
        )

    out = render.console()
    out.print()
    out.print(Padding(table, (0, 0, 0, 2)))
    tally = settings_mod.summarise(rows, len(every))
    line = Text(f"{tally.shown} of {tally.total} settings", style="muted")
    if tally.changed:
        line.append(" · ", style="muted")
        line.append(f"{tally.changed} not the default", style="val")
    if pattern:
        line.append(f" · filter: {pattern}", style="muted")
    out.print(Padding(line, (1, 0, 1, 2)))


@settings_app.command("get")
def settings_get(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Host name, path or moref."),
    key: str = typer.Argument(..., help="Setting key, e.g. Mem.ShareForceSalting."),
) -> None:
    """One setting, with what it may be and what it is for.

    The page a `set` is decided from: the value now, the default, the range or the list of
    permitted values, and vSphere's own sentence about what the setting does.

        zcli-vsphere host settings get esxi11 Mem.ShareForceSalting

    The key is matched without regard to case, and a miss answers with what was close —
    nobody types `Mem.ShareForceSalting` correctly from memory.
    """
    from .. import settings as settings_mod
    from . import state_of

    state = state_of(ctx)
    _host, row, every = _settings_of(state, ref)
    item = settings_mod.one(every, key)

    if state.as_json:
        render.print_json({"host": row.get("name"), **item.as_json()})
        return

    render.sections([("SETTING", [
        ("key", Text(item.key, style="ink")),
        ("value", _value_text(item)),
        ("default", Text(theme.DASH if item.default is None else str(item.default)
                         or theme.DASH, style="muted")),
        ("type", Text(item.kind, style="muted")),
        ("range", Text(item.range_text or theme.DASH, style="muted")),
        ("label", Text(item.label or theme.DASH, style="muted")),
        *_summary_rows(item),
    ])])


def _summary_rows(item) -> list[tuple[str, Text]]:
    """vSphere's own sentence about a setting, wrapped into the value column.

    Wrapped here rather than left to the console: a `Text` long enough to wrap is padded
    once, so its second line starts back at the left margin and reads as a new row. The
    label is empty on every line but the first, which is what a continuation line is.
    """
    import textwrap

    if not item.summary:
        return [("what it does", Text(theme.DASH, style="muted"))]
    width = max(40, render.console().width - 26)
    lines = textwrap.wrap(item.summary, width=width) or [theme.DASH]
    return [("what it does" if index == 0 else "", Text(line, style="muted"))
            for index, line in enumerate(lines)]


@settings_app.command("set")
def settings_set(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Host name, path or moref."),
    key: str = typer.Argument(..., help="Setting key, e.g. Mem.ShareScanTime."),
    value: str = typer.Argument(..., help="The new value. Typed for you from the key's "
                                          "declared type."),
) -> None:
    """Set one advanced setting on one host.

    The value is converted to the type the host declares for that key before it is sent —
    a `long` option handed the string `"60"` is refused by vCenter with a fault that names
    nothing — and a number outside the declared range is refused here, with the range:

        zcli-vsphere host settings set esxi11 Mem.ShareScanTime 90
        zcli-vsphere --dry-run host settings set esxi11 Mem.ShareForceSalting 0

    One key per call, deliberately: `UpdateOptions` takes a list and applies it whole, and
    a batch that fails names the fault rather than which of the keys caused it.

    This changes how a host behaves, and it is not reverted by anything — there is no `rm`
    for an advanced setting. The old value is in the confirmation for that reason: it is
    what you type to put it back.
    """
    from .. import settings as settings_mod
    from . import state_of
    from .ops_cmds import _confirm

    state = state_of(ctx)
    host, row, every = _settings_of(state, ref)
    item = settings_mod.one(every, key)
    wanted = settings_mod.parse(item, value)

    out = render.console()
    if wanted == item.value:
        # Not a failure and not a change: the outcome asked for is the outcome that holds.
        # Said plainly rather than sent to vCenter to be applied as a no-op.
        if state.as_json:
            render.print_json({"host": row.get("name"), "key": item.key,
                               "value": item.value, "changed": False,
                               "result": "already"})
            return
        out.print(Padding(Text(f"{theme.OK} {item.key} is already {item.value}",
                               style="ok"), (1, 0, 1, 2)))
        return

    if state.dry_run:
        if state.as_json:
            render.print_json({"host": row.get("name"), "key": item.key,
                               "from": item.value, "to": wanted, "dry_run": True})
            return
        out.print()
        out.print(Padding(Text(f"would set {item.key} on {row.get('name')}", style="ink"),
                          (0, 0, 0, 2)))
        out.print(Padding(Text(f"{item.value}  →  {wanted}", style="val"), (0, 0, 0, 4)))
        out.print(Padding(Text("nothing was changed", style="muted"), (1, 0, 1, 2)))
        return

    _confirm(state,
             f"CHANGE — {row.get('name')} behaves differently after this",
             [{"name": item.key, "path": f"{item.value}  →  {wanted}"}],
             detail=f"to put it back: zcli-vsphere host settings set {ref} {item.key} "
                    f"{item.value}")
    settings_mod.write(state.session(), host, item, wanted)

    # Read back through the option manager rather than trusting the write: `host.config`
    # is a snapshot taken before this ran, and a value the host quietly clamped is worth
    # seeing now rather than on the next audit.
    after = settings_mod.one(settings_mod.read(state.session(), host, fresh=True), item.key)
    if state.as_json:
        render.print_json({"host": row.get("name"), "key": item.key,
                           "from": item.value, "value": after.value, "changed": True})
        return
    line = Text(f"{theme.OK} {item.key} ", style="ok")
    line.append(f"{item.value} → {after.value}", style="val")
    out.print(Padding(line, (1, 0, 1, 2)))
