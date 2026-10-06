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
            line = Text(f"{vmk.device:<{device_w}}", style=theme.DEVICE)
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


def _service_op(verb: str, doc: str, *, guarded: bool):
    """One command per verb. `guarded` is whether the registry lists it: stopping or
    restarting a service takes something away from the host, starting and the two policy
    verbs do not. The calls are named in the body rather than handed in as a function, so
    the sweep that reads each command for what it reaches can see them."""

    def command(
        ctx: typer.Context,
        ref: str = typer.Argument(..., help="Host name, path or moref."),
        service: str = typer.Argument(None, help="Service key, e.g. TSM-SSH. Defaults to SSH."),
    ) -> None:
        from .. import ops
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, "h")
        if guarded:
            ops.refuse_protected_rows([row], f"service {verb}")
        if state.dry_run:
            from .ops_cmds import _dry_run

            _dry_run(state, f"{verb} the {service or ops.SSH_SERVICE} service", [row])
            return
        host = row["obj"]
        if verb == "start":
            message = ops.service_start(host, service)
        elif verb == "stop":
            message = ops.service_stop(host, service)
        elif verb == "restart":
            message = ops.service_restart(host, service)
        else:
            message = ops.service_set_policy(host, "on" if verb == "enable" else "off", service)
        if state.as_json:
            render.print_json({"host": host.name, "result": message})
            return
        render.console().print(
            Padding(Text(f"{theme.OK} {message}", style="ok"), (1, 0, 1, 2))
        )

    command.__doc__ = doc
    return command


service_app.command("start")(_service_op("start", "Start a service now.", guarded=False))
service_app.command("stop")(_service_op("stop", "Stop a service now.", guarded=True))
service_app.command("restart")(_service_op(
    "restart", "Restart a service, starting it if it was stopped.", guarded=True))
service_app.command("enable")(_service_op(
    "enable", "Make the service start with the host (policy on).", guarded=False))
service_app.command("disable")(_service_op(
    "disable", "Stop the service starting with the host (policy off).", guarded=False))


# ── host maintenance ─────────────────────────────────────────────────────────
#
# The TUI has had this on `m` and `x` since the host page existed; it was missing here,
# which is the sort of gap the parity rule is for. Both surfaces call ops.maintenance.

maint_app = typer.Typer(no_args_is_help=True)
host_app.add_typer(maint_app, name="maintenance",
                   help="Enter or leave maintenance mode.")


def _maintenance_done(state, host, message: str) -> None:
    if state.as_json:
        render.print_json({"host": host.name, "result": message})
        return
    render.console().print(
        Padding(Text(f"{theme.OK} {host.name} {message}", style="ok"), (1, 0, 1, 2))
    )


# Two commands rather than one closure over `enter`: the guard, the dry run and the
# confirmation are read off each command's own body by the sweeps in tests/, and only
# entering has all three. Leaving is the direction the estate wants — no guard, no prompt.
@maint_app.command("enter")
def maint_enter(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Host name, path or moref."),
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
) -> None:
    """Enter maintenance mode. vCenter evacuates the running VMs first, so on a cluster
    without DRS this waits until the host is empty."""
    from .. import ops
    from . import state_of
    from .ops_cmds import _confirm, _dry_run

    state = state_of(ctx)
    row = inventory.resolve_one(state.session(), ref, "h")
    ops.refuse_protected_rows([row], "maintenance")
    if state.dry_run:
        _dry_run(state, "enter maintenance mode", [row])
        return
    _confirm(state, f"enter maintenance: {ops.CONSEQUENCE['maintenance']}", [row], yes=yes)
    _maintenance_done(state, row["obj"], ops.maintenance(row["obj"], True))


@maint_app.command("exit")
def maint_exit(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Host name, path or moref."),
) -> None:
    """Leave maintenance mode."""
    from .. import ops
    from . import state_of
    from .ops_cmds import _dry_run

    state = state_of(ctx)
    row = inventory.resolve_one(state.session(), ref, "h")
    if state.dry_run:
        _dry_run(state, "exit maintenance mode", [row])
        return
    _maintenance_done(state, row["obj"], ops.maintenance(row["obj"], False))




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


def _hosts_named(session, ref: str) -> list[dict]:
    """Every host one argument names.

    Four spellings, because "apply this to the cluster" is the question people actually
    have and a shell loop over hostnames typed by hand is the answer nobody should need:

    - a host — `esxi11`, or its full name, or a moref;
    - a **cluster** — every host in it, matched on the inventory path rather than on the
      cluster's `host` property, because that property is a list of managed objects and the
      path is a string this tool already builds for every row;
    - a **glob** — `esxi1*`, against the full name and the short one both, since `esxi11`
      and `esxi11.lab.example.com` are the same host to everybody except a matcher;
    - a **comma-separated list** of any of those, the spelling `-e cloud,timetest` already
      uses in this tool.

    Deduplicated by moref and kept in the order named, so a cluster and one of its hosts in
    the same argument is not that host twice.
    """
    import fnmatch

    from ..errors import UsageError

    found: dict[str, dict] = {}
    for part in (piece.strip() for piece in ref.split(",")):
        if not part:
            continue
        if any(char in part for char in "*?["):
            wanted = part.lower()
            matched = [row for row in inventory.rows_for(session, "h")
                       if fnmatch.fnmatch(row.get("name", "").lower(), wanted)
                       or fnmatch.fnmatch(row.get("name", "").split(".", 1)[0].lower(),
                                          wanted)]
            if not matched:
                raise UsageError(f"no host matches {part!r}",
                                 hint="zcli-vsphere host list")
            for row in matched:
                found.setdefault(row["moref"], row)
            continue
        try:
            row = inventory.resolve_one(session, part, "h")
        except Exception:                      # noqa: BLE001 - a cluster is the other answer
            row = None
        if row is not None:
            found.setdefault(row["moref"], row)
            continue
        cluster = inventory.resolve_one(session, part, "cl")
        under = f"{cluster['path'].rstrip('/')}/"
        members = [item for item in inventory.rows_for(session, "h")
                   if str(item.get("path", "")).startswith(under)]
        if not members:
            raise UsageError(f"{cluster['name']} has no hosts in it")
        for item in members:
            found.setdefault(item["moref"], item)
    if not found:
        raise UsageError(f"{ref!r} names no host")
    return list(found.values())


def _settings_of(state, ref: str, *, fresh: bool = False):
    """`(host object, row, every setting on it)` for one host named on a command line."""
    from .. import settings as settings_mod

    row = inventory.resolve_one(state.session(), ref, "h")
    host = row["obj"]
    return host, row, settings_mod.read(state.session(), host, fresh=fresh)


def _one_line(value) -> str:
    """A value as a single line. A newline inside a table cell is a row that is not one."""
    text = str(value)
    return " ⏎ ".join(part.strip() for part in text.splitlines() if part.strip()) \
        if "\n" in text else text


def _value_text(setting) -> Text:
    """A setting's current value, in the accent when it is not the default.

    Amber is the palette's role for *a value somebody set*, which is exactly what a changed
    setting is — and it means the changed rows are findable by eye down a listing of a
    thousand without a column that says `changed`.
    """
    shown = _one_line(setting.value) if setting.value != "" else theme.DASH
    return Text(shown, style="val" if setting.changed else "ink", no_wrap=True)


@settings_app.command("list")
def settings_list(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="A host, a cluster — every host in it — a glob, "
                                        "or a comma-separated list of any of those."),
    pattern: str = typer.Option(None, "--filter", "-f",
                                help="Only keys containing this, or matching this glob: "
                                     "`mem`, `Mem.*`, `*.ShareScan*`. Several, "
                                     "comma-separated, are a union: "
                                     "`Mem.ShareForceSalting, Mem.AllocGuestLargePage`."),
    changed: bool = typer.Option(False, "--changed",
                                 help="Only what differs from the host's own default."),
) -> None:
    """Every advanced setting on a host, with what it would be if nobody had touched it.

    The default column is the point. A thousand rows of current values answer nothing on
    their own; beside the default they answer the question people actually have, which is
    what somebody changed — and naming a **cluster** answers the other half, which is
    whether the hosts in it agree:

        zcli-vsphere host settings list esxi11.zcli-qa.zpod.io
        zcli-vsphere host settings list mgmt-domain-cl01 --filter Mem.Share
        zcli-vsphere host settings list mgmt-domain-cl01 -f "Mem.ShareForceSalting, Mem.AllocGuestLargePage"
        zcli-vsphere host settings list mgmt-domain-cl01 --changed
        zcli-vsphere --json host settings list 'esxi1*' -f Mem. | jq -r '"\\(.host) \\(.key)=\\(.value)"'

    Per-logger `Syslog.loggers.*` settings are never counted as changed: their declared
    default is 0, meaning *take the global one*, so all two hundred of them would read as
    modified and bury the fifteen that are.

    Across more than one host, every row carries a `host` field in `--json` — the rule the
    `env` field follows when a run spans more than one vCenter, and for the same reason: a
    row from three hosts is not identifiable without it.
    """
    from .. import settings as settings_mod
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    hosts = _hosts_named(session, ref)
    several = len(hosts) > 1

    answers = []
    for row in hosts:
        every = settings_mod.read(session, row["obj"])
        shown = settings_mod.matching(every, pattern)
        if changed:
            shown = [item for item in shown if item.changed]
        answers.append((row, every, shown))

    if state.as_json:
        render.print_json([
            ({"host": row.get("name")} if several else {}) | item.as_json()
            for row, _every, shown in answers for item in shown
        ])
        return

    out = render.console()
    out.print()
    for row, every, shown in answers:
        if several:
            out.print(Padding(Text(row.get("name") or "?", style="ink"), (0, 0, 0, 2)))
        out.print(Padding(_settings_table(shown), (0, 0, 0, 4 if several else 2)))
        tally = settings_mod.summarise(shown, len(every))
        line = Text(f"{tally.shown} of {tally.total} settings", style="muted")
        if tally.changed:
            line.append(" · ", style="muted")
            line.append(f"{tally.changed} not the default", style="val")
        if pattern:
            line.append(f" · filter: {pattern}", style="muted")
        out.print(Padding(line, (1, 0, 1, 4 if several else 2)))
    if several:
        _disagreements(out, answers)


def _settings_table(rows):
    """The table both the one-host and the several-host listings draw.

    No width is named here, and that is the fix rather than an omission. There was a
    `VALUE_MAX = 34`, which cut `/vmfs/volumes/6a04fffe-…` on a terminal with eighty cells
    to spare — a path an operator was about to paste. Then there was arithmetic to size the
    columns by hand, which was worse: `render.grid` treats a declared width as a *floor*,
    so the number meant to cap the value column became the one thing guaranteeing it.

    Every column is measured from its own cells. The value column is the exception, and
    only because one value in the catalogue has no natural limit: `Config.Etc.motd` is the
    login banner, five hundred characters of it, and left to compete it takes the whole
    terminal and the *key* column gets trimmed — which is the row's identity giving way to
    a banner. So the value is given a **ceiling**, computed from what the other four leave:
    a number from the terminal and the data rather than one written here, and on a wide
    terminal it is wide enough that nothing is cut at all.
    """
    console = render.console()
    spare = console.width - 5 * 4 - sum(
        max([len(str(text)) for text in column] + [len(header)])
        for header, column in (
            ("KEY", [item.key for item in rows]),
            ("DEFAULT", [theme.DASH if item.default is None
                         else (_one_line(item.default) or theme.DASH) for item in rows]),
            ("TYPE", [item.kind for item in rows]),
            ("RANGE", [item.range_text or theme.DASH for item in rows]),
        ))

    table = render.grid(padding=(0, 2))
    for column in ("KEY", "VALUE", "DEFAULT", "TYPE", "RANGE"):
        # `max_width`, never `width`: `render.grid` turns a declared width into a *floor*,
        # so the number meant to cap this column would have been the one thing guaranteeing
        # it. A floor of twelve, because a terminal too narrow to leave anything should
        # still show the beginning of a value rather than none of it.
        table.add_column(Text(column, style="muted"), no_wrap=True,
                         max_width=max(12, spare) if column == "VALUE" else None)
    for item in rows:
        default = theme.DASH if item.default is None else (
            _one_line(item.default) or theme.DASH)
        table.add_row(
            Text(item.key, style="ink", no_wrap=True),
            Text(_one_line(item.value) if item.value != "" else theme.DASH,
                 style="val" if item.changed else "ink",
                 no_wrap=True, overflow="ellipsis"),
            Text(default, style="muted", no_wrap=True, overflow="ellipsis"),
            Text(item.kind, style="muted"),
            Text(item.range_text or theme.DASH, style="muted", no_wrap=True),
        )
    return table


def _disagreements(out, answers) -> None:
    """The line that makes a cluster listing worth reading: where the hosts differ.

    Comparing them by eye down three tables is the work this command exists to remove — a
    setting that is 0 on two hosts and 1 on the third is the whole finding, and it is one
    row in the middle of a page of rows that agree.
    """
    by_key: dict[str, dict[str, object]] = {}
    for row, _every, shown in answers:
        for item in shown:
            by_key.setdefault(item.key, {})[row.get("name") or "?"] = item.value
    odd = {key: values for key, values in by_key.items()
           if len(set(map(str, values.values()))) > 1 or len(values) < len(answers)}
    if not odd:
        out.print(Padding(Text(f"{theme.OK} every host agrees on all of these",
                               style="ok"), (0, 0, 1, 2)))
        return
    out.print(Padding(Text(f"{theme.WARN} {len(odd)} setting(s) the hosts do not agree on",
                           style="warn"), (0, 0, 0, 2)))
    for key, values in sorted(odd.items()):
        line = Text(f"{key}  ", style="ink")
        line.append(" · ".join(f"{name.split('.', 1)[0]}={value}"
                               for name, value in sorted(values.items())), style="val")
        out.print(Padding(line, (0, 0, 0, 4)))
    out.print()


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
    ref: str = typer.Argument(..., help="A host, a cluster — every host in it — a glob, "
                                        "or a comma-separated list of any of those."),
    key: str = typer.Argument(None, help="Setting key, e.g. Mem.ShareScanTime. Omit when "
                                         "using --set."),
    value: str = typer.Argument(None, help="The new value. Typed for you from the key's "
                                           "declared type."),
    pairs: list[str] = typer.Option(None, "--set", metavar="KEY=VALUE",
                                    help="A key and its value, repeatable — set several in "
                                         "one form: `--set Mem.ShareForceSalting=2 --set "
                                         "Mem.AllocGuestLargePage=1`."),
) -> None:
    """Set one or several advanced settings, on one host or on every host in a cluster.

    Each value is converted to the type the host declares for that key before it is sent —
    a `long` option handed the string `"60"` is refused by vCenter with a fault that names
    nothing — and a number outside the declared range is refused here, with the range:

        zcli-vsphere host settings set esxi11 Mem.ShareScanTime 90
        zcli-vsphere host settings set mgmt-domain-cl01 Mem.ShareForceSalting 0
        zcli-vsphere host settings set mgmt-domain-cl01 --set Mem.ShareForceSalting=2 --set Mem.AllocGuestLargePage=1
        zcli-vsphere --dry-run host settings set 'esxi1*' Mem.AllocGuestLargePage 0

    One key is the positional `KEY VALUE`; several are `--set KEY=VALUE`, repeated — the
    two forms do not mix in one call. A cluster is the shape this is usually wanted in: a
    memory tunable applied to one host of three is a cluster whose hosts behave differently
    under pressure, which is worse than not having applied it at all.

    One key at a time, and one host at a time on the wire: `UpdateOptions` takes a list and
    applies it whole, so a batch that fails names the fault rather than which key caused
    it. A key or a host that refuses is reported and the rest still run — the exit code is
    7 when some of them landed, which is the code for *partly*.

    Settings already at the value asked for are said and not written. This changes how a
    host behaves and nothing reverts it — there is no `rm` for an advanced setting — so the
    old values are in the confirmation: they are what you type to put it back.
    """
    from .. import settings as settings_mod
    from ..errors import Partial, UsageError
    from . import state_of
    from .ops_cmds import _confirm

    # Resolve the (key, value) pairs from whichever form was used — never both, never
    # neither. A key without a value, or a `--set` with no `=`, is caught here rather than
    # sent to the host as a nonsense option.
    if pairs and (key is not None or value is not None):
        raise UsageError("use the positional KEY VALUE or --set, not both",
                         hint="one key: `set REF KEY VALUE` · several: `--set K=V --set K2=V2`")
    if pairs:
        wanted_pairs: list[tuple[str, str]] = []
        for pair in pairs:
            if "=" not in pair:
                raise UsageError(f"expected KEY=VALUE, got {pair!r}",
                                 hint="--set Mem.ShareForceSalting=2")
            k, _, v = pair.partition("=")
            if not k.strip():
                raise UsageError(f"no key in {pair!r}", hint="--set KEY=VALUE")
            wanted_pairs.append((k.strip(), v))
    elif key is not None and value is not None:
        wanted_pairs = [(key, value)]
    else:
        raise UsageError("give a key and a value",
                         hint="`set REF KEY VALUE`, or `set REF --set K=V --set K2=V2`")

    state = state_of(ctx)
    session = state.session()
    hosts = _hosts_named(session, ref)
    # `settings` is in the registry: a declared host is refused before the plan is read
    # off it, and a cluster that holds one is refused whole rather than applied to the
    # rest — three hosts behaving differently is the outcome the command exists to avoid.
    from .. import ops

    ops.refuse_protected_rows(hosts, "settings")
    several = len(hosts) > 1

    plan, already = [], []
    for row in hosts:
        # One read per host, reused for every key — not one read per (host, key).
        every = settings_mod.read(session, row["obj"])
        for k, v in wanted_pairs:
            item = settings_mod.one(every, k)
            target = settings_mod.parse(item, v)
            (already if target == item.value else plan).append((row, item, target))

    out = render.console()

    def answer(payload: list[dict]):
        render.print_json(payload if several else payload[0])

    if not plan:
        # The outcome asked for is the outcome that holds, on every host named. Said
        # plainly rather than sent to vCenter to be applied as a no-op.
        if state.as_json:
            answer([{"host": row.get("name"), "key": item.key, "value": item.value,
                     "changed": False, "result": "already"} for row, item, _w in already])
            return
        for row, item, _wanted in already:
            out.print(Padding(Text(f"{theme.OK} {row.get('name')}: {item.key} is already "
                                   f"{item.value}", style="ok"), (0, 0, 0, 2)))
        out.print()
        return

    # The distinct keys and hosts in the plan, for the counts and for whether a row needs
    # to name its key — one key reads fine without it, several do not.
    keys = list(dict.fromkeys(item.key for _r, item, _w in plan))
    host_names = list(dict.fromkeys(row.get("name", "?") for row, _i, _w in plan))
    show_key = len(keys) > 1

    def revert_hint() -> str:
        """The command that puts it back. One key keeps the positional form; several use
        `--set`, taking each key's old value from the first host that is changing it."""
        if len(keys) == 1:
            return f"{keys[0]} {plan[0][1].value}"
        first_old = {}
        for _row, item, _wanted in plan:
            first_old.setdefault(item.key, item.value)
        return " ".join(f"--set {k}={v}" for k, v in first_old.items())

    if state.dry_run:
        if state.as_json:
            answer([{"host": row.get("name"), "key": item.key, "from": item.value,
                     "to": wanted, "dry_run": True} for row, item, wanted in plan])
            return
        out.print()
        head = (f"would set {keys[0]} on {len(host_names)} host(s)" if len(keys) == 1
                else f"would set {len(keys)} setting(s) across {len(host_names)} host(s)")
        out.print(Padding(Text(head, style="ink"), (0, 0, 0, 2)))
        # Measured over the names about to be printed, not a number picked here: a host
        # called `esxi-mgmt-04.datacenter.example.com` ran straight into the value beside
        # it everywhere this codebase guessed at a width.
        width = render.pad_column([row.get("name", "?") for row, _i, _w in plan + already],
                                  minimum=20)
        for row, item, wanted in plan:
            line = Text(f"{row.get('name', '?'):<{width}}", style="ink")
            if show_key:
                line.append(f"{item.key}  ", style="muted")
            line.append(f"{item.value}  →  {wanted}", style="val")
            out.print(Padding(line, (0, 0, 0, 4)))
        for row, item, _wanted in already:
            line = Text(f"{row.get('name', '?'):<{width}}", style="muted")
            if show_key:
                line.append(f"{item.key}  ", style="muted")
            line.append(f"already {item.value}", style="muted")
            out.print(Padding(line, (0, 0, 0, 4)))
        out.print(Padding(Text("nothing was changed", style="muted"), (1, 0, 1, 2)))
        return

    _confirm(state,
             f"CHANGE — {len(host_names)} host(s) behave differently after this",
             [{"name": row.get("name", "?"), "path": f"{item.key}  {item.value}  →  {wanted}"}
              for row, item, wanted in plan],
             detail=f"to put it back: zcli-vsphere host settings set {ref} {revert_hint()}")

    from ..errors import fault_text

    results, failed = [], []
    for row, item, wanted in plan:
        try:
            settings_mod.write(session, row["obj"], item, wanted)
        except Exception as exc:  # noqa: BLE001 - one host refusing is not the answer
            failed.append(f"{row.get('name')} ({item.key})" if show_key
                          else row.get("name"))
            results.append({"host": row.get("name"), "key": item.key,
                            "from": item.value, "value": item.value, "changed": False,
                            "error": fault_text(exc)})
            continue
        # Read back through the option manager rather than trusting the write:
        # `host.config` is a snapshot taken before this ran, and a value the host quietly
        # clamped is worth seeing now rather than on the next audit.
        #
        # A read-back that fails is *not* a write that failed, and reporting it as one
        # would tell an operator to redo something that already happened. It is reported
        # as written-but-unconfirmed, and `confirmed` says which in the payload.
        try:
            after = settings_mod.one(
                settings_mod.read(session, row["obj"], fresh=True), item.key).value
            confirmed = True
        except Exception:  # noqa: BLE001 - see above
            after, confirmed = wanted, False
        results.append({"host": row.get("name"), "key": item.key, "from": item.value,
                        "value": after, "changed": True, "confirmed": confirmed})

    if state.as_json:
        answer(results + [{"host": row.get("name"), "key": item.key, "value": item.value,
                           "changed": False, "result": "already"}
                          for row, item, _w in already])
    else:
        out.print()
        for result in results:
            if result.get("error"):
                where = f"{result['host']}: {result['key']} " if show_key \
                    else f"{result['host']}: "
                line = Text(f"{theme.FAIL} {where}", style="crit")
                line.append(result["error"], style="crit")
            else:
                line = Text(f"{theme.OK} {result['host']}: {result['key']} ", style="ok")
                line.append(f"{result['from']} → {result['value']}", style="val")
                if not result.get("confirmed", True):
                    line.append("  sent, not read back", style="muted")
            out.print(Padding(line, (0, 0, 0, 2)))
        for row, item, _wanted in already:
            out.print(Padding(Text(f"{theme.OK} {row.get('name')}: {item.key} is already "
                                   f"{item.value}", style="ok"), (0, 0, 0, 2)))
        out.print()

    if failed:
        unit = "changes" if show_key else "hosts"
        raise Partial(f"{len(failed)} of {len(plan)} {unit} did not take it",
                      detail=", ".join(name or "?" for name in failed))


# ── esxcli, over the SOAP API ─────────────────────────────────────────────────
#
# The host shell without an ssh session: the same `esxcli` namespaces, reached through the
# SOAP endpoint the tool is already logged in to rather than a second credential and a port
# nobody opened. `get`/`list` fan out over a cluster the way `host settings list` does —
# "is this the same on every host" is the question — and anything that changes a host names
# exactly one, because a firewall rule set on two of three hosts is the split-brain this
# tool exists to make visible, not cause.


def _esxcli_line(namespace: list[str], verb: str, options) -> str:
    """The esxcli command reconstructed as a person typed it, for a plan or a heading."""
    parts = [*namespace, verb]
    for name, value in options:
        parts.append(f"--{name}={value}" if value != "true" else f"--{name}")
    return " ".join(parts)


@host_app.command("esxcli", context_settings={"ignore_unknown_options": True})
def host_esxcli(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="A host, a cluster — every host in it — a glob, "
                                        "or a comma-separated list. A change (any verb but "
                                        "get/list) must name exactly one host."),
    command: list[str] = typer.Argument(None, help="The esxcli command. Put it after `--` so "
                                                   "its own flags are passed through: "
                                                   "`-- system version get`. Stop at a "
                                                   "namespace to see what is under it."),
) -> None:
    """Run a host's esxcli, over the SOAP API, without opening an ssh session.

    Every esxcli command is a method on the host, dispatched through the same connection
    the rest of the tool uses — so it answers on a host with ssh disabled, and a
    `get`/`list` against a **cluster** reads every host in it, which is the shape the
    question usually takes:

        zcli-vsphere host esxcli esxi11 -- system version get
        zcli-vsphere host esxcli mgmt-domain-cl01 -- network ip interface ipv4 get
        zcli-vsphere --json host esxcli esxi11 -- storage core adapter list | jq '.[].Device'

    Stop short of a command and it lists what is under that namespace, the way the shell's
    own esxcli does — so you can find a command without knowing it in advance:

        zcli-vsphere host esxcli esxi11                 # the top-level namespaces
        zcli-vsphere host esxcli esxi11 -- network      # what network holds

    Put the command after `--`: everything past it is handed to esxcli verbatim, its own
    `--options` included (`… -- system module parameters list --module vmkusb`), rather
    than parsed as flags to this tool.

    A verb other than `get` or `list` may change the host, so it is confirmed first and it
    may name only one host — `--dry-run` resolves and prints the call without sending it.
    esxcli's own errors (a bad option) come back as the fault the host gave, not a stack
    trace.
    """
    from .. import esxcli
    from ..errors import Partial, UsageError
    from . import state_of
    from .ops_cmds import _confirm

    state = state_of(ctx)
    session = state.session()
    hosts = _hosts_named(session, ref)
    several = len(hosts) > 1

    tokens = list(command or [])
    path = []
    for token in tokens:
        if token.startswith("-"):
            break
        path.append(token)

    # Nothing, or a namespace with no verb: there is nothing to run, so show what is there.
    # The tree is the same on every host, so one host answers for the browse.
    if len(path) < 2:
        _esxcli_browse(state, session, hosts[0], path)
        return

    namespace, verb, options = esxcli.split_command(tokens)
    read = esxcli.is_read(verb)
    line = _esxcli_line(namespace, verb, options)

    # A change may name only one host: a firewall rule set on two of three is the
    # split-brain this tool exists to make visible, not cause. The refusal comes *before* the
    # dry run, not after — `--dry-run` over a cluster used to print a tidy plan for an
    # operation the real command refuses, exit 0 where the real one exits 2, which is exactly
    # the fault the dry-run sweep exists to catch. It is decided on `several` alone, without
    # the host's command tree, because the fixture has no esxcli and a dry run must not need
    # one; a namespace like `network ip` over a cluster is refused here too, and browsed by
    # naming a single host.
    if not read and several:
        raise UsageError(f"{verb!r} may change the host — name one, not {len(hosts)}",
                         hint="a get/list may target a cluster; a change may not")

    # A dry run names the call it would send and stops before the host — for a read as much
    # as a change. A read reaching the host under `--dry-run` was the exception to the flag's
    # one promise, that it does not touch what it is pointed at; the change dry run already
    # stopped here, and it works against a fixture with no esxcli because it needs no tree.
    if state.dry_run:
        _esxcli_dry_run(state, line, hosts)
        return

    if not read:
        # One host from here. `network ip` is a namespace rather than a change, told apart
        # from a real verb by the host's own command tree — the real path takes it, the dry
        # run above does not.
        tree = esxcli.command_tree(session, hosts[0]["obj"])
        if not esxcli.is_command(tree, path):
            _esxcli_browse(state, session, hosts[0], path)
            return
        _confirm(state, f"RUN — esxcli {line} changes {hosts[0].get('name')}",
                 [{"name": hosts[0].get("name", "?"), "path": f"esxcli {line}"}])
        data = esxcli.run(session, hosts[0]["obj"], namespace, verb, options)
        _esxcli_emit(state, [{"host": hosts[0].get("name"), "result": data}], line, several=False)
        return

    # A read fans out. The first host doubles as the discovery probe: a get/list of a
    # namespace that does not exist comes back "unknown", and the listing is more use than
    # the error. One host lets its failure propagate — reported once, with the esxcli exit
    # code; several collect, because a failure on the second must not hide the first.
    results, failed = [], []
    for index, row in enumerate(hosts):
        try:
            data = esxcli.run(session, row["obj"], namespace, verb, options)
        except esxcli.EsxcliError as exc:
            if exc.unknown and index == 0:
                _esxcli_browse(state, session, hosts[0], path)
                return
            if not several:
                raise
            failed.append(row.get("name"))
            results.append({"host": row.get("name"), "error": exc.detail or exc.message})
            continue
        results.append({"host": row.get("name"), "result": data})

    _esxcli_emit(state, results, line, several=several)
    if failed:
        raise Partial(f"{len(failed)} of {len(hosts)} hosts did not answer",
                      detail=", ".join(name or "?" for name in failed))


def _esxcli_dry_run(state, line: str, hosts) -> None:
    """`--dry-run`: the wire call this would send, and the hosts, changing nothing."""
    if state.as_json:
        render.print_json({"command": line, "hosts": [row.get("name") for row in hosts],
                           "dry_run": True})
        return
    out = render.console()
    out.print()
    out.print(Padding(Text(f"would run  esxcli {line}", style="ink"), (0, 0, 0, 2)))
    for row in hosts:
        out.print(Padding(Text(row.get("name") or "?", style="muted"), (0, 0, 0, 4)))
    out.print(Padding(Text("nothing was run", style="muted"), (1, 0, 1, 2)))


def _esxcli_emit(state, results, line: str, *, several: bool) -> None:
    """The results of a run — a table or fields per host, or the same shape as JSON."""
    if state.as_json:
        payload = []
        for item in results:
            entry = {"host": item["host"], "command": line}
            entry["error" if "error" in item else "result"] = item.get("error", item.get("result"))
            payload.append(entry)
        render.print_json(payload if several else payload[0])
        return
    out = render.console()
    out.print()
    for item in results:
        if several:
            out.print(Padding(Text(item["host"] or "?", style="ink"), (0, 0, 0, 2)))
        if item.get("error"):
            out.print(Padding(Text(f"{theme.FAIL} {item['error']}", style="crit"),
                              (0, 0, 0, 4 if several else 2)))
        else:
            _esxcli_print(out, item["result"], indent=4 if several else 2)
    out.print()


def _esxcli_browse(state, session, host_row, path: list[str]) -> None:
    """What is under a namespace, the way the shell's esxcli lists it when you stop short.

    The tree comes from the host itself, so a token that names nothing is walked back to
    the deepest namespace that does — a mistyped verb still shows the commands beside it
    rather than an error with nothing in it.
    """
    from .. import esxcli

    tree = esxcli.command_tree(session, host_row["obj"])
    known = esxcli.longest_known_prefix(tree, path)
    missing = path[len(known):]
    namespaces, commands = esxcli.browse(tree, known)

    if state.as_json:
        payload = {"host": host_row.get("name"), "namespace": " ".join(known),
                   "namespaces": namespaces,
                   "commands": [{"name": name, "description": desc} for name, desc in commands]}
        if missing:
            payload["unknown"] = " ".join(path)
        render.print_json(payload)
        return

    out = render.console()
    out.print()
    where = " ".join(known) or "(top level)"
    out.print(Padding(Text(f"esxcli {where}  ·  {host_row.get('name')}", style="ink"), (0, 0, 0, 2)))
    if missing:
        out.print(Padding(Text(f"{theme.WARN} no such command: {' '.join(path)}", style="warn"),
                          (0, 0, 0, 2)))
    if namespaces:
        out.print(Padding(Text("NAMESPACES", style="sect"), (1, 0, 0, 2)))
        width = max(len(name) for name in namespaces) + 2
        per_row = max(1, (render.console().width - 6) // width)
        grid = render.grid(padding=(0, 2))
        for _ in range(per_row):
            grid.add_column(no_wrap=True)
        for start in range(0, len(namespaces), per_row):
            chunk = namespaces[start:start + per_row]
            grid.add_row(*[Text(name, style="ink") for name in chunk]
                         + [Text("")] * (per_row - len(chunk)))
        out.print(Padding(grid, (0, 0, 0, 4)))
    if commands:
        out.print(Padding(Text("COMMANDS", style="sect"), (1, 0, 0, 2)))
        grid = render.grid(padding=(0, 2))
        grid.add_column(no_wrap=True)
        grid.add_column(overflow="ellipsis")
        for name, desc in commands:
            grid.add_row(Text(name, style="ink"), Text(desc or theme.DASH, style="muted"))
        out.print(Padding(grid, (0, 0, 0, 4)))
    if not namespaces and not commands:
        out.print(Padding(Text("nothing here", style="muted"), (1, 0, 0, 2)))
    if commands:
        example = " ".join([*known, commands[0][0]])
    elif namespaces:
        example = " ".join([*known, namespaces[0], "…"])
    else:
        example = " ".join(known)
    out.print(Padding(Text(f"run one:  zcli-vsphere host esxcli {host_row.get('name')} "
                           f"-- {example}", style="muted"), (1, 0, 1, 2)))


# Fields an esxcli record tends to be identified by, best first. Used as the heading of a
# per-record block, the way `storage core device list` leads each device with its id.
_ESXCLI_ID_FIELDS = ("Device", "UID", "Name", "Adapter", "HBAName", "Key", "Interface",
                     "VMKernelName", "Module", "Path", "Namespace", "Id", "Slot")


def _esxcli_print(out, data, *, indent: int) -> None:
    """An esxcli result on the terminal, laid out the way esxcli itself would.

    The shape follows the data, and the layout follows what fits. One structure — a `get`,
    or a single-row `list` — is a block of aligned `field  value` lines. Several rows are a
    table *only while the table fits the terminal*; the moment it would not, each row
    becomes its own block instead, because `storage core device list` is forty-four fields
    wide and a table of it is a wall of `…`. That is the choice esxcli makes too: a wide
    record is listed down the page, a narrow one across it. `--json` carries the data
    without any of this.
    """
    if isinstance(data, list) and data and all(isinstance(item, dict) for item in data):
        if len(data) == 1:
            _esxcli_fields(out, data[0], indent)
            return
        keys = _esxcli_columns(data)
        if _esxcli_table_fits(out, data, keys, indent):
            _esxcli_table(out, data, keys, indent)
        else:
            _esxcli_records(out, data, indent)
    elif isinstance(data, dict):
        _esxcli_fields(out, data, indent)
    elif isinstance(data, list) and data:
        for item in data:
            out.print(Padding(Text(_one_line(item), style="ink"), (0, 0, 0, indent)))
    else:
        shown = theme.DASH if data in (None, "") else _one_line(data)
        out.print(Padding(Text(shown, style="ink"), (0, 0, 0, indent)))


def _esxcli_columns(data: list[dict]) -> list[str]:
    """Every field the rows carry, in first-seen order."""
    keys: list[str] = []
    for item in data:
        keys.extend(key for key in item if key not in keys)
    return keys


def _esxcli_table_fits(out, data: list[dict], keys: list[str], indent: int) -> bool:
    """Whether the untruncated table is narrower than the terminal — the one question that
    decides table against blocks, measured rather than guessed."""
    total = indent
    for key in keys:
        cells = (len(_one_line(item.get(key, ""))) for item in data)
        total += max(len(key), max(cells, default=0)) + 2
    return total <= out.width


def _esxcli_table(out, data: list[dict], keys: list[str], indent: int) -> None:
    table = render.grid(padding=(0, 2))
    for key in keys:
        table.add_column(Text(key, style="muted"), no_wrap=True, overflow="ellipsis")
    for item in data:
        table.add_row(*[Text(_one_line(item.get(key, theme.DASH)), style="ink")
                        for key in keys])
    out.print(Padding(table, (0, 0, 0, indent)))


def _esxcli_fields(out, row: dict, indent: int) -> None:
    """One record as aligned `field  value` lines. The value column folds rather than
    truncates, so nothing is lost to the width — the whole point of dropping the table."""
    grid = render.grid(padding=(0, 2))
    grid.add_column(no_wrap=True, style="muted")
    grid.add_column(overflow="fold")
    for key, value in row.items():
        shown = _one_line(value) if value not in (None, "") else theme.DASH
        grid.add_row(key, Text(shown, style="ink"))
    out.print(Padding(grid, (0, 0, 0, indent)))


def _esxcli_records(out, data: list[dict], indent: int) -> None:
    """Each row as its own block, led by whatever field identifies it — the layout esxcli
    falls back to when a record is too wide to be a line."""
    for index, row in enumerate(data):
        head_key = next((key for key in _ESXCLI_ID_FIELDS if row.get(key)), None)
        header = str(row[head_key]) if head_key else f"#{index + 1}"
        out.print(Padding(Text(header, style="ink"), (0 if index == 0 else 1, 0, 0, indent)))
        body = {key: value for key, value in row.items() if key != head_key}
        _esxcli_fields(out, body, indent + 3)
