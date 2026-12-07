"""Mutating VM commands: power, network, disk, hardware, lifecycle.

Every command that can act on several objects goes through :func:`_targets`, so a name, a
path, a moref, a glob and ``--filter`` all behave identically everywhere — and every
destructive one confirms unless ``-y``.
"""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import config, inventory, objects, ops, render, theme
from ..errors import Aborted, Partial, UsageError
from ..objects import folder_root, human_bytes, plural
from . import activity_cmds

GB = 1024**3


def _targets(state, refs: list[str], filter_: list[str] | None = None, tag: str = "vm") -> list[dict]:
    """Resolve what a command should act on. Accepts several refs and/or a filter."""
    session = state.session()
    rows: list[dict] = []
    seen: set[str] = set()

    for ref in refs or []:
        for row in inventory.resolve(session, ref, tag, many=True):
            if row["moref"] not in seen:
                seen.add(row["moref"])
                rows.append(row)

    for needle in filter_ or []:
        low = needle.strip().lower()
        for row in inventory.rows_for(session, tag):
            # The same rule the list views use. Matching differently here would mean
            # `vm list --filter X` and `vm off --filter X` could act on different sets,
            # which for a power operation is the worst possible surprise.
            if inventory.matches(session, row, low) and row["moref"] not in seen:
                seen.add(row["moref"])
                rows.append(row)

    if not rows:
        raise UsageError("no objects matched", hint="give a name, path, glob or --filter")
    return rows


def _confirm(state, question: str, rows: list[dict], detail: str = "",
             *, yes: bool = False, destructive: bool = False) -> None:
    """The CLI's `zcli_confirm`: the consequence, what it happens to, one question.

    `destructive` is what `vm rm` passes and nothing else: red is spent on the one that
    does not come back, so the amber on every other confirmation still means something.
    """
    if state.yes or yes:
        return
    out = render.console()
    out.print()
    out.print(Padding(Text(f"{theme.WARN} {question}", style="crit" if destructive else "warn"),
                      (0, 0, 1, 2)))
    # Measured over the rows about to be printed: a name longer than the column ran
    # straight into the path beside it, and every object in this list is named by
    # somebody else.
    width = render.pad_column([row.get("name", "?") for row in rows], minimum=28)
    for row in rows:
        line = Text("    ")
        line.append(f"{row.get('name', '?'):<{width}}", style="bold")
        line.append(row.get("path", ""), style="muted")
        out.print(line)
    if detail:
        out.print(Padding(Text(detail, style="muted"), (1, 0, 0, 4)))
    out.print()
    if not typer.confirm(f"  Continue with {len(rows)} object(s)?", default=False):
        raise Aborted("cancelled by the operator")


def _bulk(state, rows, action):
    """Run an action over rows behind a spinner.

    Every one of these waits on a vCenter task — a power operation, a reconfigure, a
    relocate, a device edit — and none can report a percentage, so a bar would be a lie.
    Wrapping the one function they all funnel through means no verb can be added later
    that silently waits without saying so.
    """
    noun = f"{len(rows)} object" + ("" if len(rows) == 1 else "s")
    with render.working(f"waiting for vCenter · {noun}", quiet=state.as_json or state.quiet):
        return ops.apply_to_many(rows, action)


def preflight_lines(findings, advice) -> list[Text]:
    """What a pre-flight prints, in the order it matters.

    The network advice comes first and vCenter's verdict second, because vCenter has
    nothing to say about the network question and it is the failure an operator is most
    likely to actually meet: the migration succeeds and the guest cannot reach anything.

    At module level because this was wired into the command by an edit whose anchor missed,
    and nothing noticed — the pre-flight printed a clean bill on a migration that was about
    to strand a guest on the wrong subnet.
    """
    out: list[Text] = []
    for nic, note in advice:
        line = Text(f"  {'network':<9}", style=theme.ORANGE)
        line.append(f"{nic}  ", style=theme.INK)
        line.append(note, style=theme.MUTED)
        out.append(line)
    for finding in findings:
        colour = theme.RED if finding.severity == "error" else theme.ORANGE
        line = Text(f"  {finding.severity:<9}", style=colour)
        line.append(f"{finding.kind}  ", style=theme.INK)
        line.append(finding.message, style=theme.MUTED)
        out.append(line)
        # vCenter's specific sentence, which is the one that names what is actually wrong.
        for text in getattr(finding, "detail", ()):
            out.append(Text(f"           {text}", style=theme.CYAN))
        if getattr(finding, "hosts", ()):
            out.append(Text(f"           on {', '.join(finding.hosts)}", style=theme.MUTED))
    if not findings:
        out.append(Text(f"  {theme.OK} nothing raised against this plan", style=theme.GREEN))
    return out


def _report(state, results: tuple[list, list], verb: str) -> None:
    """One reporting shape for every bulk-capable operation."""
    good, bad = results
    out = render.console()

    if state.as_json:
        render.print_json(
            {
                "action": verb,
                "ok": [{"name": r.get("name"), "moref": r.get("moref"), "result": text}
                       for r, text in good],
                "failed": [{"name": r.get("name"), "moref": r.get("moref"), "error": text}
                           for r, text in bad],
            }
        )
    else:
        out.print()
        # One column over both lists, so the outcomes line up with each other.
        width = render.pad_column(
            [row.get("name", "?") for row, _ in good] + [row.get("name", "?") for row, _ in bad],
            minimum=26)
        for row, text in good:
            line = Text("  ")
            line.append(theme.OK, style="ok")
            line.append(f" {row.get('name', '?'):<{width}}", style="bold")
            line.append(text, style="muted")
            out.print(line)
        for row, exc in bad if (good or len(bad) > 1) else []:
            line = Text("  ")
            line.append(theme.FAIL, style="crit")
            line.append(f" {row.get('name', '?'):<{width}}", style="bold")
            line.append(getattr(exc, "message", None) or str(exc), style="crit")
            out.print(line)
        # A single failure re-raises below and prints its own block; a tally saying
        # "0 ok · 1 failed" above it is just noise.
        if good or len(bad) > 1:
            tally = f"{len(good)} ok"
            if bad:
                tally += f" · {len(bad)} failed"
            out.print(Padding(Text(tally, style="muted"), (1, 0, 1, 2)))

    # Partial success is its own exit code so a script can tell the three cases apart.
    if bad and good:
        raise Partial(f"{len(bad)} of {len(good) + len(bad)} failed")
    if len(bad) == 1:
        # One target, one failure: re-raise the original so its own message, detail and
        # hint reach the operator instead of a generic wrapper.
        raise bad[0][1]
    if bad:
        raise UsageError(f"all {len(bad)} operations failed")


def register(vm_app: typer.Typer) -> None:
    """Attach the mutating commands. Called from the CLI package to keep imports flat."""

    # ── power ────────────────────────────────────────────────────────────────
    def _power(verb: str, fn, *, guarded: bool = True):
        def command(
            ctx: typer.Context,
            refs: list[str] = typer.Argument(None, help="Name, path, moref or glob."),
            filter_: list[str] = typer.Option(None, "--filter"),
            yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
        ) -> None:
            from . import state_of

            state = state_of(ctx)
            rows = _targets(state, refs, filter_)
            # Before the dry run and the confirmation both: a glob that swept up a
            # management appliance should be refused here, not after the operator answered
            # a prompt — and a dry run that plans a verb the guard will always refuse is a
            # plan for something that cannot happen. The ops call still refuses from the
            # live object, for the row this screening could not read.
            if guarded:
                ops.refuse_protected_rows(rows, verb)
            if state.dry_run:
                _dry_run(state, verb, rows)
                return
            # Every power verb asks, the gentle ones included, in the sentence the TUI's
            # pane confirms with. `on`, `shutdown` and `restart` ran unasked for a release:
            # a guest shutdown is polite to the operating system and abrupt to whoever is
            # using what it serves, and the design has said so on both surfaces all along.
            _confirm(state, f"{verb}: {ops.CONSEQUENCE[verb]}", rows, yes=yes)
            _report(state, _bulk(state, rows, lambda r: fn(r["obj"])), verb)

        command.__doc__ = f"{verb.capitalize()} one or more VMs."
        return command

    # `on` is the one power verb the guard leaves alone: starting an appliance is the
    # direction the estate wants.
    vm_app.command("on")(_power("power on", ops.power_on, guarded=False))
    vm_app.command("shutdown")(_power("shutdown", ops.shutdown))
    vm_app.command("restart")(_power("restart", ops.restart))
    vm_app.command("off")(_power("power off", ops.power_off))
    vm_app.command("reset")(_power("reset", ops.reset))

    # ── network ──────────────────────────────────────────────────────────────
    net_app = typer.Typer(no_args_is_help=True)
    vm_app.add_typer(net_app, name="net", help="VM network adapters.")

    @net_app.command("targets")
    def net_targets(ctx: typer.Context, ref: str) -> None:
        """Which portgroups this VM could be moved onto.

        The ones its *host* can see, not every network in the vCenter: a portgroup on a
        switch this host is not attached to is accepted by `ReconfigVM_Task` and then
        leaves the guest on a network with no uplink. Uplink portgroups are left out for
        the same reason — vCenter takes them and nothing works afterwards.

        The same list the TUI's `x` `n` pane offers, from the same function, so the two
        cannot come to disagree about where a VM may go.
        """
        from .. import pageview
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")
        targets = pageview.reachable_networks(session, row)
        current = {nic.network for nic in pageview.vm_nics(session, row.get("obj"))}

        if state.as_json:
            render.print_json([
                {"name": net.get("name"), "moref": net.get("moref"),
                 "kind": net.get("_kind", "std"), "vlan": net.get("_vlan"),
                 "switch": net.get("_switch"), "current": net.get("name") in current}
                for net in targets
            ])
            return

        out = render.console()
        out.print()
        if not targets:
            out.print(Padding(Text("no portgroup on this VM's host is available",
                                   style="muted"), (0, 0, 1, 2)))
            return
        # The same table `vm net list` became: floors measured over the rows, and the grid
        # owns the gaps and the terminal's width. Hand-padded fields cut the name at a
        # constant forty as if it ended there, and ran a trunk's `vlan 0-4094` into the
        # switch name at a guessed ten.
        grid = render.grid()
        grid.add_column("NAME", width=render.pad_column([n.get("name", "?") for n in targets],
                                                        minimum=len("NAME")))
        grid.add_column("TYPE", width=4)
        grid.add_column("VLAN", width=4)
        grid.add_column("SWITCH", width=6)
        grid.add_column("", width=1)
        for net in targets:
            vlan = net.get("_vlan")
            grid.add_row(
                Text(net.get("name", "?"), style="ink"),
                Text(net.get("_kind", "std"), style="muted"),
                # Through the one function that knows a trunk from an id from `mixed`.
                Text(f"vlan {vlan}" if vlan else "",
                     style=objects.pg_vlan_style(net) if vlan else "muted"),
                Text(str(net.get("_switch", "")), style="muted"),
                # Where a NIC is now: the mark every chooser uses, on both surfaces — the
                # arrow back at the row, in amber (design/README.md). This printed a green
                # sentence while the pane drew the arrow, and the one fact had two shapes.
                Text("←" if net.get("name") in current else "", style="accent"),
            )
        out.print(Padding(grid, (0, 0, 0, 2)))
        out.print(Padding(Text(f"{len(targets)} reachable from this VM's host",
                               style="muted"), (1, 0, 1, 2)))

    @net_app.command("list")
    def net_list(ctx: typer.Context, ref: str) -> None:
        """List a VM's NICs, with the backing type each one uses."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")
        cards = ops.nics(row["obj"])

        payload = []
        for device in cards:
            connected = bool(device.connectable and device.connectable.connected)
            payload.append(
                {
                    "nic": ops.nic_label(device),
                    "type": type(device).__name__.replace("vim.vm.device.Virtual", "").lower(),
                    "mac": device.macAddress,
                    "connected": connected,
                    "network": ops.network_name(session, device),
                    "backing": ops.backing_kind(device),
                }
            )

        if state.as_json:
            render.print_json(payload)
            return

        out = render.console()
        out.print()
        # Reported: `Segment-Lab-Admin-Netdvpg`. The portgroup name is 21 characters, the
        # column was padded to 21, and the backing that followed it touched the last
        # letter — the same fault as a cut value and read worse, because it invents a word.
        #
        # A hand-written header string over hand-padded fields cannot avoid that: the
        # widths are two guesses in two places that have to agree, and the gap between
        # columns is something every line has to remember. Through `render.grid` the
        # widths are floors, the gap belongs to the table, and neither is a guess.
        grid = render.grid()
        grid.add_column("NIC", width=4)
        grid.add_column("TYPE", width=8)
        grid.add_column("MAC", width=18)
        grid.add_column("STATE", width=12)
        grid.add_column("NETWORK", width=19)
        grid.add_column("BACKING", width=7)
        for item in payload:
            grid.add_row(
                Text(item["nic"], style="ink"),
                Text(item["type"], style="muted"),
                Text(item["mac"] or theme.DASH, style=theme.MAC),
                Text("connected" if item["connected"] else "disconnected",
                     style=theme.state_colour("connected" if item["connected"]
                                              else "disconnected")),
                Text(item["network"], style="ink"),
                Text(item["backing"], style="head"),
            )
        out.print(Padding(grid, (0, 0, 1, 2)))

    @net_app.command("set")
    def net_set(
        ctx: typer.Context,
        ref: str,
        nic: str = typer.Option("nic0", "--nic"),
        network: str = typer.Option(..., "--network"),
        connect: bool = typer.Option(None, "--connect/--no-connect"),
    ) -> None:
        """Move a NIC to another network, choosing the backing from the target's type."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")
        target = inventory.resolve_one(session, network, "pg")
        # Before the dry run, like the power verbs: a plan to rewire an appliance is a
        # plan for something the guard always refuses.
        ops.refuse_protected_rows([row], "NIC change")

        if state.dry_run:
            _dry_run(state, f"move {nic} to {target['name']}", [row])
            return

        powered_on = row.get("runtime.powerState") == "poweredOn"
        result = ops.set_network(session, row["obj"], nic, target["obj"], connect=connect)
        out = render.console()
        out.print()
        render.step(out, "backing", f"{result['was']} → {result['now']}", result["detail"])
        render.step(out, "reconfig", "ReconfigVM_Task", "applied")
        # A powered-off VM cannot be "connected" now, only at power-on: saying otherwise
        # contradicts what `vm net list` shows a second later.
        if connect is None:
            note = "connection unchanged"
        elif not connect:
            note = "disconnected"
        else:
            note = "connected" if powered_on else "will connect at power on"
        render.step(out, result["nic"], result["network"], note)
        out.print(
            Padding(
                Text("guest-side addressing is unchanged — this only moves the port",
                     style="muted"),
                (1, 0, 1, 2),
            )
        )

    @net_app.command("connect")
    def net_connect(ctx: typer.Context, ref: str, nic: str = typer.Option("nic0", "--nic")) -> None:
        """Connect a NIC."""
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, "vm")
        ops.refuse_protected_rows([row], "NIC change")
        if state.dry_run:
            _dry_run(state, f"connect {nic}", [row])
            return
        _report(state, _bulk(state, [row], lambda r: ops.set_nic_connected(r["obj"], nic, True)),
                "connect")

    @net_app.command("disconnect")
    def net_disconnect(ctx: typer.Context, ref: str, nic: str = typer.Option("nic0", "--nic")) -> None:
        """Disconnect a NIC."""
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, "vm")
        ops.refuse_protected_rows([row], "NIC change")
        if state.dry_run:
            _dry_run(state, f"disconnect {nic}", [row])
            return
        _report(
            state,
            _bulk(state, [row], lambda r: ops.set_nic_connected(r["obj"], nic, False)),
            "disconnect",
        )

    @net_app.command("add")
    def net_add(
        ctx: typer.Context,
        ref: str,
        network: str = typer.Option(..., "--network"),
        kind: str = typer.Option("vmxnet3", "--type"),
    ) -> None:
        """Add a NIC."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")
        # Guarded like the other NIC changes: a new leg on a management appliance is a
        # reconfigure of it, and the registry lists `net` whole.
        ops.refuse_protected_rows([row], "NIC change")
        target = inventory.resolve_one(session, network, "pg")
        if state.dry_run:
            _dry_run(state, f"add a {kind} NIC on {target['name']}", [row])
            return
        _report(
            state,
            _bulk(state, [row], lambda r: ops.add_nic(r["obj"], target["obj"], kind=kind)),
            "nic add",
        )

    # ── disk ─────────────────────────────────────────────────────────────────
    disk_app = typer.Typer(no_args_is_help=True)
    vm_app.add_typer(disk_app, name="disk", help="VM disks.")

    @disk_app.command("list")
    def disk_list(ctx: typer.Context, ref: str) -> None:
        """List a VM's disks."""
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, "vm")
        payload = []
        for device in ops.disks(row["obj"]):
            backing = device.backing
            payload.append(
                {
                    "disk": ops.disk_label(device),
                    "size_bytes": device.capacityInKB * 1024,
                    "thin": bool(getattr(backing, "thinProvisioned", False)),
                    "file": getattr(backing, "fileName", ""),
                    "mode": getattr(backing, "diskMode", ""),
                }
            )

        if state.as_json:
            render.print_json(payload)
            return

        out = render.console()
        out.print()
        # The same table `vm net list` was: a header written as one string over fields
        # padded to numbers that have to match it. `Hard disk 10` is twelve characters in
        # a seven-cell column and `independent_persistent` is twenty-two in a fourteen —
        # both run into the column after them. Floors and a table-owned gap instead.
        grid = render.grid()
        grid.add_column("DEV", width=5)
        grid.add_column("SIZE", width=8, justify="right")
        grid.add_column("PROV", width=5)
        grid.add_column("MODE", width=12)
        grid.add_column("FILE", width=4)
        for item in payload:
            grid.add_row(
                Text(item["disk"], style="ink"),
                Text(human_bytes(item["size_bytes"])),
                Text("thin" if item["thin"] else "thick", style="muted"),
                Text(item["mode"], style="muted"),
                Text(item["file"], style="muted"),
            )
        out.print(Padding(grid, (0, 0, 1, 2)))

    @disk_app.command("grow")
    def disk_grow(
        ctx: typer.Context,
        ref: str,
        disk: str = typer.Option("disk1", "--disk"),
        size: str = typer.Option(..., "--size", help="New size, e.g. 80G."),
    ) -> None:
        """Grow a disk. Shrinking is refused."""
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, "vm")
        new_gb = _parse_size(size)
        ops.refuse_protected_rows([row], "disk grow")

        if state.dry_run:
            _dry_run(state, f"grow {disk} to {new_gb:g} GB", [row])
            return

        result = ops.grow_disk(row["obj"], disk, new_gb)
        out = render.console()
        out.print()
        if not result["changed"]:
            out.print(Padding(Text(f"{disk} is already {new_gb:g} GB", style="muted"), (0, 0, 1, 2)))
            return
        render.step(out, disk, f"{result['from_gb']:.0f} GB → {result['to_gb']:g} GB", "reconfigured")
        out.print(
            Padding(
                Text(f"{theme.WARN} the guest filesystem is not resized — that part is on you",
                     style="warn"),
                (1, 0, 1, 2),
            )
        )

    @disk_app.command("add")
    def disk_add(
        ctx: typer.Context,
        ref: str,
        size: str = typer.Option(..., "--size"),
        thin: bool = typer.Option(True, "--thin/--thick"),
        datastore: str = typer.Option(None, "--datastore"),
    ) -> None:
        """Add a disk."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")
        ops.refuse_protected_rows([row], "disk add")
        store = inventory.resolve_one(session, datastore, "ds")["obj"] if datastore else None
        if state.dry_run:
            where = f" on {datastore}" if datastore else ""
            _dry_run(state, f"add a {size} {'thin' if thin else 'thick'} disk{where}", [row])
            return
        _report(
            state,
            _bulk(state,
                [row], lambda r: ops.add_disk(r["obj"], _parse_size(size), thin=thin, datastore=store)
            ),
            "disk add",
        )

    # ── hardware ─────────────────────────────────────────────────────────────
    hw_app = typer.Typer(no_args_is_help=True)
    vm_app.add_typer(hw_app, name="hw", help="CPU, memory and the hardware version.")

    @hw_app.command("upgrade")
    def hw_upgrade(
        ctx: typer.Context,
        ref: str,
        version: str = typer.Option(
            None, "--version",
            help="e.g. vmx-21. Omit for the newest the host supports."),
        yes: bool = typer.Option(False, "-y", "--yes"),
    ) -> None:
        """Raise a VM's virtual hardware version. The VM must be powered off.

        The gap this fills has teeth: vSphere Data Sets need hardware 20 or newer, and a VM
        cloned from a template built before that arrives at 14. The feature is on the
        vCenter, on the host, and refused on the VM — and until now the tool that reported
        the refusal could not fix it.

        Not scheduled for the next power cycle. vCenter will happily accept
        `ScheduledHardwareUpgradeInfo` and change the machine hours later, which is a thing
        to ask for deliberately and never a thing to get because a command was typed while
        the VM was running.
        """
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, "vm")
        vm = row["obj"]
        # Before the confirmation, like the other guarded verbs: nobody answers a prompt
        # for an upgrade the guard will refuse.
        ops.refuse_protected_rows([row], "hardware upgrade")
        was = getattr(vm.config, "version", "") or "unknown"
        if state.dry_run:
            _dry_run(state, f"upgrade hardware from {was} to "
                            f"{version or 'the newest this host supports'}", [row])
            return

        _confirm(
            state, f"hardware upgrade: {ops.CONSEQUENCE['hardware upgrade']}", [row],
            detail=f"from {was} to {version or 'the newest this host supports'}",
            yes=yes,
        )

        result = ops.upgrade_hardware(vm, version=version)
        if state.as_json:
            render.print_json({"name": row["name"], "result": result})
            return

        out = render.console()
        out.print()
        render.step(out, "hardware", result, "the guest sees new devices at next boot")
        out.print()

    @hw_app.command("set")
    def hw_set(
        ctx: typer.Context,
        ref: str,
        cpu: int = typer.Option(None, "--cpu"),
        memory: str = typer.Option(None, "--memory", help="e.g. 8G."),
        nested_hv: bool = typer.Option(
            None, "--nested-hv/--no-nested-hv",
            help="Expose hardware assisted virtualization to the guest. VM must be off."),
    ) -> None:
        """Change CPU, memory and/or nested virtualization, honouring hot-add."""
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, "vm")
        memory_mb = int(_parse_size(memory) * 1024) if memory else None
        if cpu is None and memory_mb is None and nested_hv is None:
            raise UsageError("nothing to change",
                             hint="give --cpu, --memory and/or --nested-hv/--no-nested-hv")
        if state.dry_run:
            wanted = [f"{k} {v}" for k, v in (("cpu", cpu), ("memory", memory),
                      ("nested-hv", None if nested_hv is None else ("on" if nested_hv else "off")))
                      if v is not None]
            _dry_run(state, "set " + ", ".join(wanted), [row])
            return

        results = ops.set_hardware(row["obj"], cpu=cpu, memory_mb=memory_mb, nested_hv=nested_hv)
        if state.as_json:
            render.print_json(results)
            return

        out = render.console()
        out.print()
        if not results:
            out.print(Padding(Text("already at those values", style="muted"), (0, 0, 1, 2)))
            return
        for item in results:
            was, now = (("on" if v else "off") if isinstance(v, bool) else v
                        for v in (item["from"], item["to"]))
            if item["applied"]:
                render.step(out, item["field"], f"{was} → {now}", "applied")
            else:
                render.step(out, item["field"], f"{was} → {now} skipped",
                      item["reason"] + " · power off and retry", warn=True)
        out.print()

    @hw_app.command("iso")
    def hw_iso(
        ctx: typer.Context,
        ref: str,
        iso: str = typer.Option(None, "--iso",
                                help="NFS-05:/ISOS/photon.iso, or \"[NFS-05] ISOS/photon.iso\""),
        eject: bool = typer.Option(False, "--eject"),
    ) -> None:
        """Mount or eject a datastore ISO."""
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, "vm")
        if eject:
            if state.dry_run:
                _dry_run(state, "eject the CD", [row])
                return
            _report(state, _bulk(state, [row], lambda r: ops.eject_iso(r["obj"])), "iso eject")
            return
        if not iso:
            raise UsageError("give --iso or --eject")
        # Through `DsPath`, so this takes the spelling `datastore files upload` prints —
        # the two commands are used one after the other, and copying the path out of the
        # first one used to produce "[NFS-05] ISOS/x.iso" only if you knew to rewrite it.
        from .. import files

        path = files.DsPath.parse(iso).vsphere
        if state.dry_run:
            # After the path is resolved, so a dry run of a spelling the command cannot
            # read fails here rather than at 2am.
            _dry_run(state, f"mount {files.DsPath.parse(iso).display}", [row])
            return
        _report(state, _bulk(state, [row], lambda r: ops.mount_iso(r["obj"], path)), "iso mount")

    # ── vApp properties on a live VM ─────────────────────────────────────────
    props_app = typer.Typer(no_args_is_help=True)
    vm_app.add_typer(props_app, name="props", help="vApp / OVF properties.")

    @props_app.command("list")
    def props_list(ctx: typer.Context, ref: str) -> None:
        """List a VM's vApp properties."""
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, "vm")
        items = ops.vapp_properties(row["obj"])
        types = ops.vapp_property_types(row["obj"])

        if state.as_json:
            render.print_json(
                [
                    {"key": k, "value": v, "label": label, "type": types.get(k, "string"),
                     "withheld": types.get(k) == "password"}
                    for k, v, label in items
                ]
            )
            return

        out = render.console()
        out.print()
        if not items:
            out.print(Padding(Text(f"{row['name']} has no vApp properties", style="muted"),
                              (0, 0, 1, 2)))
            return
        # Both columns measured: an OVF key is whatever the appliance author called it and
        # a value is whatever was answered, and either running into what follows is how a
        # property listing stops being a table.
        key_col = render.pad_column([key for key, _v, _l in items], minimum=24)
        value_col = render.pad_column(
            [value or theme.DASH for _k, value, _l in items] + ["(withheld by vSphere)"],
            minimum=24)
        for key, value, label in items:
            kind = types.get(key, "string")
            line = Text("    ")
            line.append(f"{key:<{key_col}}", style="muted")
            line.append(f"{kind:<10}", style="muted")
            if kind == "password":
                # vSphere never returns a password-typed value: empty here does NOT mean
                # the value was not set, and saying "—" would read as a failed injection.
                line.append(f"{'(withheld by vSphere)':<{value_col}}", style="muted")
            else:
                line.append(f"{value or theme.DASH:<{value_col}}",
                            style="accent" if value else "muted")
            if label:
                line.append(label, style="muted")
            out.print(line)
        out.print()

    @props_app.command("set")
    def props_set(
        ctx: typer.Context,
        ref: str,
        assignments: list[str] = typer.Argument(..., help="key=value, short keys accepted."),
    ) -> None:
        """Set vApp property values on a live VM."""
        from .. import ovf
        from ..config import OvfProperty
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, "vm")
        present = [OvfProperty(key=k) for k, _, _ in ops.vapp_properties(row["obj"])]

        values: dict[str, str] = {}
        for assignment in assignments:
            if "=" not in assignment:
                raise UsageError(f"expected key=value, got {assignment}")
            key, _, value = assignment.partition("=")
            values[ovf.resolve_key(present, key.strip())] = value

        changed = ops.set_vapp_properties(row["obj"], values)
        out = render.console()
        out.print()
        for key in changed:
            render.step(out, "set", key, "takes effect at next boot")
        out.print()

    # ── guest, console, lifecycle ────────────────────────────────────────────
    guest_app = typer.Typer(no_args_is_help=True)
    vm_app.add_typer(guest_app, name="guest", help="Guest OS, Tools and data sets.")

    @guest_app.command("info")
    def guest_info(ctx: typer.Context, ref: str) -> None:
        """Tools state, hostname and every address the guest reports."""
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, "vm")
        guest = row["obj"].guest

        addresses = []
        for nic in guest.net or []:
            for address in nic.ipConfig.ipAddress if nic.ipConfig else []:
                addresses.append(f"{address.ipAddress}/{address.prefixLength}")

        if state.as_json:
            render.print_json(
                {
                    "tools_status": guest.toolsRunningStatus,
                    "tools_version": guest.toolsVersion,
                    "tools_version_status": guest.toolsVersionStatus2,
                    "hostname": guest.hostName,
                    "family": guest.guestFamily,
                    "full_name": guest.guestFullName,
                    "ip": guest.ipAddress,
                    "addresses": addresses,
                }
            )
            return

        # The Tools block the VM page draws, through the same builder — decoded words
        # (`running`, `unmanaged (open-vm-tools)`) in the state colours, every address in
        # the IP role with its interface muted beside it, and the guest-ops line. This
        # command used to draw its own: the raw API enums, and every address in the grey
        # that means *context*, which on a VM with four networks left the one thing the
        # command is run for unreadable.
        from .. import pageview
        from .pages import _as_kv

        tools = _as_kv([("TOOLS", pageview.tools_rows(row, row.get("obj")))])
        render.sections(
            [
                (
                    "GUEST",
                    [
                        # No `family` or `dns name` here: the shared Tools block carries
                        # both, in the words the vSphere Client uses.
                        render.kv("os", guest.guestFullName or theme.DASH, style="ink"),
                    ],
                ),
                *tools,
            ]
        )

    # Guest operations — processes, a command, the login, the files — come next: they are
    # what Tools can *do* in a guest, and the help reads top-down from the Tools state to the
    # things it enables. Data sets hang under `guest` rather than in a group of their own
    # because this is where an operator looks for "what the guest can see" — and, like the
    # operations above them, they reach a guest with no network at all. `info` keeps the top.
    from . import dataset_cmds, guest_cmds

    guest_cmds.register(guest_app)
    dataset_cmds.register(guest_app)

    @vm_app.command("console")
    def vm_console(
        ctx: typer.Context,
        ref: str,
        open_vmrc: bool = typer.Option(
            False, "--open-vmrc",
            help="Hand the vmrc:// link to VMware Remote Console — logged in, no prompt."),
        open_vcenter: bool = typer.Option(
            False, "--open-vcenter", "--open",
            help="Open the VM's page in the vSphere Client in your browser."),
    ) -> None:
        """Print the VM's console link, and its page in the vSphere Client.

        The vmrc link logs in by cloning this command's session — vCenter keeps that
        session alive for its idle timeout, but the ticket is single use: paste it
        promptly, or let `--open-vmrc` hand it to VMware Remote Console directly. The
        vSphere Client link is a plain deep link and asks you to log in, as expected.
        """
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")
        urls = ops.console_url(session, row["obj"])

        if state.as_json:
            render.print_json(urls)
            return

        out = render.console()
        out.print()
        for label, url in urls.items():
            out.print(Padding(Text(f"{label:<8}", style="muted") + Text(url), (0, 0, 0, 2)))
        out.print()

        if open_vmrc:
            # `webbrowser` knows http and nothing else; a custom scheme goes to the
            # platform opener, which is what has the handler registration — the same
            # route the TUI's console pane takes on `v`.
            import os
            import subprocess
            import sys as _sys

            opener = ("open" if _sys.platform == "darwin"
                      else "start" if os.name == "nt" else "xdg-open")
            try:
                subprocess.run([opener, urls["vmrc"]], check=True, timeout=10,
                               capture_output=True, shell=(opener == "start"))
                render.step(out, "vmrc", "VMware Remote Console", "handed over")
            except Exception as exc:  # noqa: BLE001 - the printed link is the fallback
                raise UsageError(
                    f"{opener} could not hand the link to VMware Remote Console",
                    detail=str(exc),
                    hint="is VMRC installed? the printed link is still valid — paste it",
                ) from exc
        else:
            # The caveat only the vmrc link needs: it authenticates by cloning this
            # session, so it is single use and worth pasting now. The vSphere Client
            # link asks for a login, which is what a browser link is expected to do.
            out.print(Padding(
                Text("the vmrc link is single use and logs in as this session — paste "
                     "it promptly, or use --open-vmrc to hand it straight to VMware "
                     "Remote Console", style="muted"), (0, 0, 1, 2)))

        if open_vcenter:
            import webbrowser

            webbrowser.open(urls["ui"])

    @vm_app.command("move")
    def vm_move(
        ctx: typer.Context,
        ref: str,
        folder: str = typer.Option(None, "--folder"),
        host: str = typer.Option(None, "--host"),
        datastore: str = typer.Option(None, "--datastore"),
        pool: str = typer.Option(None, "--pool"),
        check_only: bool = typer.Option(
            False, "--check",
            help="Ask vCenter about every host it could move to, and stop."),
    ) -> None:
        """Folder move, vMotion or storage vMotion — whichever targets you name.

        `--check` runs the pre-flight the TUI's vMotion pane shows: every host in the
        vCenter, the VM's own cluster first, with vCenter's own verdict on each.
        """
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")

        if check_only:
            _vmotion_check(state, session, row)
            return

        # `move` is in the registry, and a vMotion of the vCenter's own appliance is the
        # call that ends the session carrying it out. Refused here, before the plan, on
        # both halves of the command and on the two panes that share them.
        ops.refuse_protected_rows([row], "move")

        if folder:
            target = inventory.resolve_one(session, folder, "f")
            # The one mutating command that never read the flag: `--dry-run vm move`
            # resolved its targets, waited on the task and reported "moved" — and the
            # sweep that proves every dry run could not see it, because the sweep derives
            # its list from exactly the read that was missing.
            if state.dry_run:
                _dry_run(state, f"move to folder {target['name']}", [row])
                return
            _report(state, _bulk(state, [row], lambda r: ops.move_to_folder(r["obj"], target["obj"])),
                    "move")
            return

        host_obj = inventory.resolve_one(session, host, "h")["obj"] if host else None
        ds_obj = inventory.resolve_one(session, datastore, "ds")["obj"] if datastore else None
        pool_obj = inventory.resolve_one(session, pool, "rp")["obj"] if pool else None
        if state.dry_run:
            where = " · ".join(f"{kind} {name}" for kind, name in
                               (("host", host), ("datastore", datastore), ("pool", pool))
                               if name)
            _dry_run(state, f"move to {where or 'nowhere — no target named'}", [row])
            return
        _report(
            state,
            _bulk(state,
                [row],
                lambda r: ops.relocate(r["obj"], host=host_obj, datastore=ds_obj, pool=pool_obj),
            ),
            "move",
        )

    @vm_app.command("xvmotion")  # noqa: PLR0915 - one long, linear command
    def vm_xvmotion(
        ctx: typer.Context,
        ref: str,
        to: str = typer.Option(..., "--to", help="destination environment"),
        pool: str = typer.Option(None, "--pool", help="destination cluster or resource pool"),
        folder: str = typer.Option(None, "--folder", help="destination folder"),
        host: str = typer.Option(None, "--host", help="destination host"),
        datastore: str = typer.Option(None, "--datastore", help="destination datastore"),
        network: list[str] = typer.Option(None, "--network",
                                          help='map a source network: "VM Network=Prod"'),
        check_only: bool = typer.Option(False, "--check",
                                        help="run the pre-flight and stop"),
        yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
    ) -> None:
        """Move a VM to another vCenter — cross-vCenter vMotion.

        The scriptable half of the wizard. Everything named by an option is resolved in the
        *destination* environment, and nothing moves until `CheckRelocate` has been asked;
        `--check` stops there and prints the answer.

        A source network with no `--network` mapping is matched by name if the destination
        happens to have one, and refused otherwise. That match is a convenience and not a
        promise: two estates commonly both have a `VM Network` carrying entirely different
        subnets, and only you know which the workload needs.
        """
        from .. import xvmotion
        from ..vsphere import connect
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")
        # Before the destination is even reached: a refusal should not cost a second login.
        ops.refuse_protected_rows([row], "xvmotion")

        cfg = config.load()
        dst_env = config.resolve_env(cfg, to)
        dst = connect(dst_env)

        plan = xvmotion.Plan(source=xvmotion.describe(session, row), vm=row["obj"],
                             env_name=dst_env.name, session=dst, env=dst_env)
        if plan.source.blockers:
            raise UsageError(f"{row['name']} cannot cross a vCenter boundary",
                             detail="; ".join(plan.source.blockers))

        cluster = inventory.resolve_one(dst, pool, "cl") if pool else None
        plan.pool = cluster["obj"].resourcePool if cluster else None
        # VM folders only, the same rule the wizard's folder field applies. The datastore,
        # network and host trees are folders too and a VM cannot live in any of them —
        # vCenter accepts one into a plan and refuses it at the end of the copy. The TUI
        # filtered them out and this did not, which is what testing one surface leaves.
        if folder:
            chosen_folder = inventory.resolve_one(dst, folder, "f")
            if folder_root(chosen_folder.get("path", "")) != "vm":
                usable = sorted(r["path"] for r in inventory.rows_for(dst, "f")
                                if folder_root(r.get("path", "")) == "vm")
                raise UsageError(
                    f"{chosen_folder.get('path', folder)} is not a folder a VM can live in",
                    detail="it is in the "
                           f"{folder_root(chosen_folder.get('path', '')) or 'unknown'} tree",
                    hint="try: " + ", ".join(usable[:4]))
            plan.folder = chosen_folder["obj"]
        plan.host = inventory.resolve_one(dst, host, "h")["obj"] if host else None
        plan.datastore = inventory.resolve_one(dst, datastore, "ds")["obj"] if datastore else None

        chosen = dict(pair.split("=", 1) for pair in (network or []) if "=" in pair)
        available = {r.get("name"): r for r in inventory.rows_for(dst, "pg")
                     if not r.get("_uplink")}
        for nic in plan.source.nics:
            want = chosen.get(nic.network, nic.network)
            if want not in available:
                raise UsageError(
                    f"no destination network for {nic.label} (on {nic.network!r})",
                    detail="available: " + ", ".join(sorted(available)),
                    hint=f'--network "{nic.network}=NAME"')
            plan.networks[nic.network] = available[want]

        with render.working(f"asking {dst_env.name} whether this will work",
                            quiet=state.as_json or state.quiet):
            findings = xvmotion.check(session, plan)
            advice = xvmotion.network_warnings(plan)

        errors = [f for f in findings if f.severity == "error"]
        if state.as_json:
            payload = {"vm": row["name"], "to": dst_env.name,
                       "findings": [f.__dict__ for f in findings],
                       "networks": [{"nic": nic, "note": note} for nic, note in advice]}
            if state.dry_run:
                # One payload, not the pre-flight and then a plan: a pipeline reads
                # `dry_run` off the same document it reads the findings from.
                payload = {"dry_run": True, "action": f"migrate to {dst_env.name}",
                           **payload}
            render.print_json(payload)
        else:
            for line in preflight_lines(findings, advice):
                render.console().print(line)
        if check_only:
            return
        if state.dry_run:
            # The pre-flight above is the read half and runs either way; this is where the
            # command stops short of the copy. It never read the flag before, so
            # `--dry-run vm xvmotion` migrated.
            if not state.as_json:
                _dry_run(state, f"migrate to {dst_env.name}", [row])
            return
        if errors:
            raise UsageError(f"{row['name']} cannot be migrated as planned",
                             detail=f"{len(errors)} error(s) from the destination",
                             hint="fix what is named above, or re-run with --check")
        # The wizard confirms this; the command ran it unasked. Same sentence on both.
        _confirm(state, f"migrate to {dst_env.name}: "
                        f"{xvmotion.consequence(plan.source, dst_env.name)}", [row], yes=yes)

        with render.working(f"migrating {row['name']} → {dst_env.name}",
                            quiet=state.as_json or state.quiet):
            ops.task(xvmotion.migrate(plan))
        render.console().print(
            Text(f"  {theme.OK} {row['name']} is now on {dst_env.name}", style=theme.GREEN))

    @vm_app.command("rm")
    def vm_rm(
        ctx: typer.Context,
        # Optional, like every other command that takes `--filter`. Required, it made
        # `vm rm --filter zbox` impossible — the option was advertised and unusable on its
        # own, which is worse than not offering it.
        refs: list[str] = typer.Argument(None, help="Name, path, moref or glob."),
        filter_: list[str] = typer.Option(None, "--filter"),
        yes: bool = typer.Option(False, "-y", "--yes"),
    ) -> None:
        """Destroy VMs. Always confirms, listing what will be lost."""
        from . import state_of

        state = state_of(ctx)
        rows = _targets(state, refs, filter_)
        # Refuse before the ceremony: the confirmation lists what will be lost, and a
        # protected appliance is not allowed to be on that list at all.
        ops.refuse_protected_rows(rows, "destroy")
        # The flag was never read here: `--dry-run vm rm` listed what would be lost, asked
        # y/N and destroyed on a yes. The sweep in tests/test_dry_run.py derives its list
        # from this read, which is why nothing could catch it until the read existed — and
        # why the sweep now also walks every command that reaches a mutating funnel.
        if state.dry_run:
            _dry_run(state, "destroy", rows)
            return

        detail_lines = []
        for row in rows:
            count, _ = ops.snapshot_count(row["obj"])
            committed = row.get("summary.storage.committed") or 0
            detail_lines.append(
                f"{row['name']}: {human_bytes(committed)} of disk"
                + (f", {plural(count, 'snapshot')}" if count else "")
            )
        _confirm(state, "DESTROY — Virtual Machine and related files will be DELETED !", rows,
                 "\n    ".join(detail_lines), yes=yes, destructive=True)
        _report(state, _bulk(state, rows, lambda r: ops.destroy(r["obj"])), "destroy")

    @vm_app.command("clone")
    def vm_clone(
        ctx: typer.Context,
        ref: str,
        name: str = typer.Option(..., "--name"),
        folder: str = typer.Option(None, "--folder"),
        datastore: str = typer.Option(None, "--datastore"),
        linked: bool = typer.Option(False, "--linked"),
        power_on: bool = typer.Option(False, "--power-on"),
    ) -> None:
        """Clone a VM (as opposed to deploying from a template)."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")
        source = row["obj"]

        target_folder = (
            inventory.resolve_one(session, folder, "f")["obj"] if folder else source.parent
        )
        ds_obj = inventory.resolve_one(session, datastore, "ds")["obj"] if datastore else None
        pool = source.resourcePool

        if state.dry_run:
            _dry_run(state, f"clone to {name}", [row])
            return

        out = render.console()
        out.print()
        ops.clone(source, name, target_folder, pool=pool, datastore=ds_obj,
                  power_on=power_on, linked=linked)
        render.step(out, "clone", name, "linked" if linked else "full clone")
        if power_on:
            render.step(out, "power", "poweredOn", "")
        out.print()

    # `vm task` and `vm event` are the top-level commands with the type pre-bound, not a
    # second pair: these were 11 lines each with a default of 15 against the other pair's
    # 20 and none of the filters `task` grew — `--user`, `--name`, `--since`. A test
    # asserted only that they *existed*, under a comment claiming they ran "the same code
    # rather than a second implementation that agrees with it today".
    activity_cmds.register_for_type(vm_app, "vm")


# ── shared output helpers ────────────────────────────────────────────────────


def _dry_run(state, verb: str, rows: list[dict]) -> None:
    if state.as_json:
        render.print_json(
            {"dry_run": True, "action": verb,
             "targets": [{"name": r.get("name"), "moref": r["moref"], "path": r["path"]} for r in rows]}
        )
        return
    out = render.console()
    out.print()
    out.print(Padding(Text(f"would {verb}", style="bold"), (0, 0, 1, 2)))
    width = render.pad_column([row.get("name", "?") for row in rows], minimum=28)
    for row in rows:
        line = Text("    ")
        line.append(f"{row.get('name', '?'):<{width}}")
        line.append(row.get("path", ""), style="muted")
        out.print(line)
    out.print(Padding(Text(f"{len(rows)} object(s) · nothing was changed", style="muted"),
                      (1, 0, 1, 2)))


def task_duration(item: dict) -> str:
    """`2m 12s` for one of `recent_tasks`' dicts, or nothing when it cannot be known.

    vCenter reports the timestamps and no duration. A task still running is measured
    against now, so the number counts up rather than sitting empty until it finishes.
    """
    from datetime import datetime

    started = item.get("start")
    if started is None:
        return ""
    end = item.get("end")
    if end is None:
        if str(item.get("state")) not in ("running", "queued"):
            return ""
        end = datetime.now(started.tzinfo) if started.tzinfo else datetime.now()
    return theme.human_duration((end - started).total_seconds())


def _activity_mark(state: str) -> tuple[str, str]:
    """The mark in front of one task or event, and its colour.

    Running is a *state*, and it used to be drawn as the same grey dot as "queued" and
    "unknown" — which reads as nothing to report on the one row whose answer has not
    arrived yet. It is a play mark, in the blue this tool uses for what is informational
    and live rather than good or bad.
    """
    glyph = {"success": theme.OK, "error": theme.FAIL, "running": theme.RUNNING}.get(state, "·")
    return glyph, theme.TASK_STATE.get(state, theme.MUTED)


def _print_activity(state, items: list[dict], *, kind: str, read: int | None = None,
                    filters: list[str] | None = None) -> None:
    import textwrap

    from .. import pageview

    if state.as_json:
        # Newest first, as the reader returns them. A pipe has no bottom of the screen and
        # a script that reads `[0]` for "the latest" should keep working.
        render.print_json(items)
        return
    out = render.console()
    out.print()
    scope = " · ".join(filters or [])
    if not items:
        # `no recent tasks` against four hundred that were read and filtered away is a
        # sentence that sends somebody to look at their vCenter. What emptied the listing
        # is the filter, and the fix is almost always `-n`: these are applied *after* the
        # history is read, so a narrow window is a narrow answer.
        if read and scope:
            line = Text(f"0 of {read} {kind}s read · {scope}", style="muted")
            out.print(Padding(line, (0, 0, 0, 2)))
            out.print(Padding(Text("nothing matched — raise -n to read further back",
                                   style="muted"), (0, 0, 1, 2)))
        else:
            out.print(Padding(Text(f"no recent {kind}s", style="muted"), (0, 0, 1, 2)))
        return
    # Oldest first on a terminal, so the newest row is the one nearest the prompt — where
    # `tail`, `journalctl`, `git log --reverse` and every other log this sits beside put
    # it. The reader still answers newest-first, and `-n 20` still means the twenty most
    # recent; what changes is which end of them you are left looking at.
    # Which vCenter each line came from, when a run covers several. Only then: a column
    # of the same name on every row of a single-environment listing is noise.
    stamp = max((len(item.get("env") or "") for item in items), default=0)
    # `ReconfigVM_Task` fits thirty; `InitiateFileTransferFromGuest_Task` does not, and a
    # target is an inventory name, which has no length limit worth guessing at. Both were
    # cut to a constant — on a task listing, where the name *is* the row.
    tasks = items if kind == "task" else []
    name_column = render.pad_column((item["name"] for item in tasks), minimum=30)
    target_column = render.pad_column((item["target"] or "" for item in tasks), minimum=20)
    for item in reversed(items):
        line = Text("  ")
        if stamp:
            line.append(f"{item.get('env') or '':<{stamp + 2}}", style="accent")
        if kind == "task":
            mark, style = _activity_mark(item["state"])
            line.append(mark, style=style)
            when = item["start"] or item["queued"]
            line.append(f" {pageview.stamp(when)}  ", style="muted")
            line.append(f"{item['name']:<{name_column}}", style="ink")
            line.append(f"{item['target'] or '':<{target_column}}", style="muted")
            # How long it took, computed from the two timestamps the collector already
            # returns. The TUI grew this column at the same time; a duration that exists on
            # one surface and not the other is the drift the parity rules exist to stop.
            line.append(f"{task_duration(item):>8}  ", style="muted")
            if item["error"]:
                # Wrapped onto continuation lines rather than cut at forty characters.
                # The fault message is the reason anybody looks at a failed task, and
                # `Cannot complete the operation because the file or folder …` is past
                # forty before it has said anything.
                room = max(24, out.width - line.cell_len - 2)
                first, *more = textwrap.wrap(item["error"], room) or [""]
                line.append(first, style="crit")
                for extra in more:
                    line.append("\n" + " " * (line.cell_len - len(first)) + extra,
                                style="crit")
            else:
                line.append(item["user"], style="muted")
        else:
            # Wrapped, not cut. This was `message[:88]` — a number with no relation to
            # the terminal it prints on, which lost exactly the events worth reading,
            # since the informative ones are the long ones: a login records the account,
            # the source address and the API it came in on, in that order. The page fixed
            # this a while ago; the command line kept the cut, so the two surfaces
            # disagreed about what an event says. One renderer now.
            drawn = pageview.event_lines([item], out.width - 3 - stamp)
            drawn.rstrip()
            if stamp:
                # The environment goes in front of the timestamp, as it does on a task
                # row: the message already wraps under its own indent, so this only ever
                # touches the first line of an event.
                drawn = (Text(f"{item.get('env') or '':<{stamp + 1}}", style="accent")
                         + drawn)
            # One more space than the renderer's own, so events line up with everything
            # else this command prints. And the Text itself rather than its plain form:
            # an error event is red, and that is the colour somebody is scanning for.
            out.print(Padding(drawn, (0, 0, 0, 1)))
            continue
        out.print(line)
    # What was shown, of how many were read, and what narrowed it — the rule every other
    # listing follows, and the one thing that says whether a thin answer is the estate or
    # the window.
    tail = plural(len(items), kind)
    if read is not None and read != len(items):
        tail = f"{len(items)} of {read} {kind}s read"
    if scope:
        tail += f" · {scope}"
    out.print(Padding(Text(tail, style="muted"), (1, 0, 1, 2)))


def _parse_size(text: str) -> float:
    """``80G`` / ``8192M`` / ``2T`` / bare number as GB."""
    if text is None:
        raise UsageError("no size given")
    raw = text.strip().upper().rstrip("B")
    multipliers = {"K": 1 / (1024 * 1024), "M": 1 / 1024, "G": 1.0, "T": 1024.0}
    if raw and raw[-1] in multipliers:
        try:
            return float(raw[:-1]) * multipliers[raw[-1]]
        except ValueError as exc:
            raise UsageError(f"cannot read size: {text}") from exc
    try:
        return float(raw)
    except ValueError as exc:
        raise UsageError(f"cannot read size: {text}", hint="e.g. 80G, 8192M, 2T") from exc


def _vmotion_check(state, session, row) -> None:
    """Every host this VM could vMotion to, its own cluster first, with the verdict.

    The same two calls the pane makes — the candidates come from the inventory already in
    hand, and only the check goes to the vCenter.
    """
    from .. import vmotion

    groups = vmotion.targets(session, row)
    candidates = [h for g in groups for h in g.hosts if h.available]
    with render.working(f"checking {len(candidates)} hosts", quiet=state.as_json):
        vmotion.load(session, [h for g in groups for h in g.hosts])
        vmotion.check(session, row["obj"], candidates)

    if state.as_json:
        render.print_json({
            "vm": {"name": row.get("name"), "moref": row["moref"]},
            "clusters": [
                {"name": g.name, "moref": g.moref, "current": g.current,
                 "hosts": [{"name": h.name, "moref": h.moref, "current": h.current,
                            "available": h.available and not h.errors,
                            "cpu_pct": round(h.cpu_pct, 1),
                            "mem_pct": round(h.mem_pct, 1),
                            "mem_active_pct": round(h.active_pct, 1),
                            "errors": h.errors, "warnings": h.warnings}
                           for h in g.hosts]}
                for g in groups
            ],
        })
        return

    out = render.console()
    out.print()
    for group in groups:
        head = Text("  ")
        head.append(group.name, style="bold")
        if group.current:
            head.append("   the VM's cluster", style="muted")
        out.print(head)
        width = max((len(h.name) for h in group.hosts), default=8)
        for host in group.hosts:
            line = Text("    ")
            usable = host.available and not host.errors
            line.append(f"{host.name:<{width}}  ", style="ink" if usable else "muted")
            line.append(f"{host.vms:>3} vms  ", style="muted")
            # The same two bars the pane shows: choosing a destination is choosing where
            # the load goes, and a name and a VM count do not say that.
            line.append(f"cpu {theme.bar_pct(host.cpu_pct, 8)}  ",
                        style=theme.gradient(host.cpu_pct))
            line.append(f"mem {theme.bar_pct(host.mem_pct, 8)}  ",
                        style=theme.gradient(host.mem_pct))
            line.append(f"act {theme.bar_pct(host.active_pct, 8)}  ",
                        style=theme.gradient(host.active_pct))
            if host.current:
                line.append("←  ", style="accent")
                # The same setting the TUI honours: without a Nerd Font the glyph is a
                # box, and a box beside an arrow says nothing at all.
                icon = objects.TYPES["vm"].icon if config.settings().icons else ""
                line.append(icon or "vm", style="accent")
            else:
                line.append(host.note(),
                            style="warn" if host.errors else
                            ("info" if host.warnings else "muted"))
            out.print(line)
            # The sentence on its own line rather than a fifth column: vCenter writes a
            # paragraph, and a column would either wrap it or cut it to nothing.
            if host.detail():
                out.print(Padding(Text(host.detail(), style="muted"), (0, 0, 0, 8)))
        out.print()
    out.print(Padding(Text(f"move it with: zcli-vsphere vm move {row.get('name', '')} "
                           "--host NAME", style="muted"), (0, 0, 1, 2)))
