"""``vapp`` operations and ``vm/vapp export``."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.padding import Padding
from rich.progress import BarColumn, Progress, TextColumn
from rich.text import Text

from .. import inventory, render, theme, vapps
from ..errors import Aborted, UsageError
from ..objects import human_bytes


def register(vapp_app: typer.Typer, vm_app: typer.Typer) -> None:
    def _vapp(state, ref: str) -> dict:
        return inventory.resolve_one(state.session(), ref, "va")

    # ── power ────────────────────────────────────────────────────────────────
    def _power(verb: str, fn, *, destructive: bool, warning: str = ""):
        def command(
            ctx: typer.Context,
            ref: str,
            yes: bool = typer.Option(False, "-y", "--yes"),
        ) -> None:
            from . import state_of

            state = state_of(ctx)
            session = state.session()
            row = _vapp(state, ref)
            entities = vapps.members(session, row["obj"])

            if state.dry_run:
                _print_order(entities, title=f"would {verb}")
                return

            if destructive and not (yes or state.yes):
                out = render.console()
                out.print()
                out.print(Padding(Text(f"{theme.WARN} {verb}: {warning}", style="warn"),
                                  (0, 0, 1, 2)))
                for group, items in vapps.groups(entities):
                    line = Text(f"    group {group}   ")
                    line.append(", ".join(e.name for e in items), style="ink")
                    out.print(line)
                out.print()
                if not typer.confirm(f"  Continue with {len(entities)} VM(s)?", default=False):
                    raise Aborted("cancelled by the operator")

            out = render.console()
            out.print()
            # Report the sequence vCenter is honouring; stop runs in reverse.
            order = vapps.groups(entities)
            if verb in ("shutdown", "power off"):
                order = list(reversed(order))

            waits = [e for e in entities if e.wait_for_tools]
            if waits and verb == "power on":
                # vCenter blocks on each group's Tools timeout, so a lab of appliances
                # without Tools can take minutes. Say so rather than appearing hung.
                out.print(
                    Padding(
                        Text(
                            f"{len(waits)} member(s) wait for VMware Tools — "
                            "vCenter holds each group until Tools reports or the delay expires",
                            style="muted",
                        ),
                        (0, 0, 1, 2),
                    )
                )
            result = fn(row["obj"])
            for group, items in order:
                line = Text("   ")
                line.append(theme.OK, style="ok")
                line.append(f" group {group}   ", style="head")
                line.append(f"{', '.join(e.name for e in items):<40}", style="ink")
                line.append(", ".join(sorted({e.stop_action if verb != "power on"
                                              else e.start_action for e in items})),
                            style="muted")
                out.print(line)
            line = Text("  ")
            line.append(f"{theme.OK} {row['name']}", style="ok")
            line.append(f" {result}", style="muted")
            out.print(Padding(line, (1, 0, 1, 0)))

        command.__doc__ = f"{verb.capitalize()} a vApp, honouring its start/stop order."
        return command

    vapp_app.command("on")(_power("power on", vapps.power_on, destructive=False))
    vapp_app.command("shutdown")(_power("shutdown", vapps.shutdown, destructive=False))
    vapp_app.command("suspend")(_power("suspend", vapps.suspend, destructive=False))
    vapp_app.command("restart")(_power("restart", vapps.restart, destructive=False))
    vapp_app.command("off")(
        _power("power off", vapps.power_off, destructive=True,
               warning="immediate — ignores stop order and stop actions")
    )

    # ── order ────────────────────────────────────────────────────────────────
    # `vapp order NAME` and `vapp order set NAME` cannot share a Typer group: Click reads
    # the positional NAME as a subcommand name and fails. Two flat commands instead.
    @vapp_app.command("order")
    def order_show(ctx: typer.Context, ref: str) -> None:
        """Show the start/stop order table."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _vapp(state, ref)
        entities = vapps.members(session, row["obj"])

        if state.as_json:
            render.print_json([e.__dict__ for e in entities])
            return
        _print_order(entities, title=f"{row['name']} · start order")

    @vapp_app.command("order-set")
    def order_set(
        ctx: typer.Context,
        ref: str,
        vm: str = typer.Option(..., "--vm"),
        group: int = typer.Option(None, "--group"),
        start_action: str = typer.Option(None, "--start-action"),
        start_delay: int = typer.Option(None, "--start-delay"),
        wait_for_tools: bool = typer.Option(None, "--wait-for-tools/--no-wait-for-tools"),
        stop_action: str = typer.Option(None, "--stop-action"),
        stop_delay: int = typer.Option(None, "--stop-delay"),
    ) -> None:
        """Change one member's place in the order."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _vapp(state, ref)
        member = inventory.resolve_one(session, vm, "vm")

        vapps.set_order(
            row["obj"], member["moref"], order=group, start_action=start_action,
            start_delay=start_delay, wait_for_tools=wait_for_tools,
            stop_action=stop_action, stop_delay=stop_delay,
        )
        entities = vapps.members(session, row["obj"])
        counts = {g: len(items) for g, items in vapps.groups(entities)}
        out = render.console()
        out.print()
        render.step(out, "updated", member["name"], "UpdateVAppConfig")
        out.print(
            Padding(
                Text("groups now: " + " · ".join(f"{g}:{n}" for g, n in sorted(counts.items())),
                     style="muted"),
                (1, 0, 1, 2),
            )
        )

    # ── membership ───────────────────────────────────────────────────────────
    #
    # Under `vapp vm`, because `vapp add`/`vapp remove` sat next to `vapp create`/`vapp rm`
    # with the opposite blast radius: `remove` took a VM out of the container and `rm`
    # destroyed the container and everything in it. Two verbs, adjacent, and only one of
    # them recoverable.
    vm_members = typer.Typer(no_args_is_help=True)
    vapp_app.add_typer(vm_members, name="vm", help="Which VMs are in this vApp.")

    @vm_members.command("add")
    def vapp_add(
        ctx: typer.Context,
        ref: str,
        vms: list[str] = typer.Argument(...),
        group: int = typer.Option(None, "--group"),
    ) -> None:
        """Move existing VMs into a vApp."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _vapp(state, ref)
        rows = [inventory.resolve_one(session, name, "vm") for name in vms]

        vapps.add_members(row["obj"], [r["obj"] for r in rows])
        if group is not None:
            for member in rows:
                vapps.set_order(row["obj"], member["moref"], order=group)
        session.invalidate("vm")
        session.invalidate("va")

        out = render.console()
        out.print()
        for member in rows:
            render.step(out, "moved in", member["name"], f"group {group}" if group is not None else "")
        out.print()

    @vm_members.command("rm")
    def vapp_vm_rm(
        ctx: typer.Context,
        ref: str,
        vms: list[str] = typer.Argument(...),
        pool: str = typer.Option(None, "--pool", help="Destination resource pool."),
    ) -> None:
        """Move VMs out of a vApp. Never destroys anything."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        _vapp(state, ref)
        rows = [inventory.resolve_one(session, name, "vm") for name in vms]
        target = (
            inventory.resolve_one(session, pool, "rp")["obj"]
            if pool
            else _default_pool(session)
        )

        vapps.remove_members(target, [r["obj"] for r in rows])
        session.invalidate("vm")
        session.invalidate("va")
        out = render.console()
        out.print()
        for member in rows:
            render.step(out, "moved out", member["name"], "no longer part of any vApp")
        out.print()

    # ── properties and IP policy ─────────────────────────────────────────────
    props_app = typer.Typer(no_args_is_help=True)
    vapp_app.add_typer(props_app, name="props", help="vApp-level OVF properties.")

    @props_app.command("list")
    def props_list(ctx: typer.Context, ref: str) -> None:
        """Properties on the vApp itself, inherited by its members."""
        from . import state_of

        state = state_of(ctx)
        row = _vapp(state, ref)
        items = vapps.properties(row["obj"])

        if state.as_json:
            render.print_json(
                [{"key": k, "value": v, "type": t, "label": label} for k, v, t, label in items]
            )
            return

        out = render.console()
        out.print()
        if not items:
            out.print(Padding(Text(f"{row['name']} has no vApp properties", style="muted"),
                              (0, 0, 1, 2)))
            return
        for key, value, kind, label in items:
            line = Text("    ")
            line.append(f"{key:<24}", style="muted")
            line.append(f"{kind:<10}", style="muted")
            if kind == "password":
                line.append(f"{'(withheld by vSphere)':<24}", style="muted")
            else:
                line.append(f"{value or theme.DASH:<24}", style="accent" if value else "muted")
            line.append(label or "", style="muted")
            out.print(line)
        out.print()

    @props_app.command("set")
    def props_set(ctx: typer.Context, ref: str, assignments: list[str] = typer.Argument(...)) -> None:
        """Set vApp-level property values."""
        from .. import ovf
        from ..config import OvfProperty
        from . import state_of

        state = state_of(ctx)
        row = _vapp(state, ref)
        present = [OvfProperty(key=k) for k, _, _, _ in vapps.properties(row["obj"])]

        values: dict[str, str] = {}
        for assignment in assignments:
            if "=" not in assignment:
                raise UsageError(f"expected key=value, got {assignment}")
            key, _, value = assignment.partition("=")
            values[ovf.resolve_key(present, key.strip())] = value

        changed = vapps.set_properties(row["obj"], values)
        out = render.console()
        out.print()
        for key in changed:
            render.step(out, "set", key, "inherited by members at next boot")
        out.print()

    @vapp_app.command("ip")
    def vapp_ip(
        ctx: typer.Context,
        ref: str,
        policy: str = typer.Option(..., "--policy"),
        protocol: str = typer.Option("IPv4", "--protocol"),
    ) -> None:
        """Set the IP allocation policy."""
        from . import state_of

        state = state_of(ctx)
        row = _vapp(state, ref)
        result = vapps.set_ip_policy(row["obj"], policy, protocol)
        render.console().print(
            Padding(Text(f"{theme.OK} {row['name']} → {result}", style="ok"), (1, 0, 1, 2))
        )

    # ── lifecycle ────────────────────────────────────────────────────────────
    @vapp_app.command("create")
    def vapp_create(
        ctx: typer.Context,
        name: str,
        cluster: str = typer.Option(None, "--cluster"),
        pool: str = typer.Option(None, "--pool"),
        folder: str = typer.Option(None, "--folder"),
    ) -> None:
        """Create an empty vApp."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()

        if pool:
            parent = inventory.resolve_one(session, pool, "rp")["obj"]
        elif cluster:
            parent = inventory.resolve_one(session, cluster, "cl")["obj"].resourcePool
        else:
            parent = _default_pool(session)
        target_folder = (
            inventory.resolve_one(session, folder, "f")["obj"]
            if folder
            else inventory.rows_for(session, "dc")[0]["obj"].vmFolder
        )

        vapps.create(name, parent, target_folder)
        session.invalidate("va")
        render.console().print(
            Padding(Text(f"{theme.OK} created vApp {name}", style="ok"), (1, 0, 1, 2))
        )

    @vapp_app.command("clone")
    def vapp_clone(
        ctx: typer.Context,
        ref: str,
        name: str = typer.Option(..., "--name"),
        datastore: str = typer.Option(None, "--datastore"),
        pool: str = typer.Option(None, "--pool"),
        folder: str = typer.Option(None, "--folder"),
    ) -> None:
        """Clone a vApp, preserving order and properties."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _vapp(state, ref)

        target_pool = (
            inventory.resolve_one(session, pool, "rp")["obj"] if pool else _default_pool(session)
        )
        target_folder = (
            inventory.resolve_one(session, folder, "f")["obj"]
            if folder
            else inventory.rows_for(session, "dc")[0]["obj"].vmFolder
        )
        ds_obj = inventory.resolve_one(session, datastore, "ds")["obj"] if datastore else None

        vapps.clone(row["obj"], name, target_pool, target_folder, datastore=ds_obj)
        session.invalidate("va")
        render.console().print(
            Padding(Text(f"{theme.OK} cloned to {name} · order and properties preserved",
                         style="ok"), (1, 0, 1, 2))
        )

    @vapp_app.command("rm")
    def vapp_rm(
        ctx: typer.Context,
        ref: str,
        keep_vms: bool = typer.Option(False, "--keep-vms", help="Delete only the container."),
        pool: str = typer.Option(None, "--pool", help="Where kept VMs go."),
        confirm: str = typer.Option(None, "--confirm", help="Type the vApp name."),
        yes: bool = typer.Option(False, "-y", "--yes", help="Skip the name confirmation."),
    ) -> None:
        """Destroy a vApp. Requires typing its name — this can destroy several running VMs."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _vapp(state, ref)
        entities = vapps.members(session, row["obj"])

        out = render.console()
        out.print()
        if keep_vms:
            out.print(Padding(Text(f"{theme.WARN} remove the container only", style="warn"),
                              (0, 0, 1, 2)))
            for entity in entities:
                _line(out, "relocate", entity.name, "kept, powered state unchanged")
        else:
            out.print(Padding(Text(f"{theme.WARN} DESTRUCTIVE", style="crit"), (0, 0, 1, 2)))
            for entity in entities:
                if entity.destroy_with_parent:
                    _line(out, "destroy", entity.name, f"{entity.power_state} · disks lost",
                          style="crit")
                else:
                    _line(out, "relocate", entity.name, "destroyWithParent=false")
        out.print()

        # A y/N is too easy to answer by reflex for the one command that can destroy
        # several running VMs at once.
        if not (state.yes or yes):
            typed = confirm or typer.prompt(f"  Type the vApp name to confirm ({row['name']})")
            vapps.confirm_by_name(row["name"], typed)

        target = (
            inventory.resolve_one(session, pool, "rp")["obj"] if pool else _default_pool(session)
        )
        result = vapps.destroy(session, row["obj"], keep_vms=keep_vms, relocate_pool=target)
        session.invalidate("va")
        session.invalidate("vm")

        out.print()
        if result["destroyed"]:
            render.step(out, "destroyed", ", ".join(result["destroyed"]), "")
        if result["kept"]:
            render.step(out, "relocated", ", ".join(result["kept"]), "not destroyed")
        render.step(out, "vApp", row["name"], "removed")
        out.print()

    # ── export, for both nouns ───────────────────────────────────────────────
    def _export(tag: str, is_vapp: bool):
        def command(
            ctx: typer.Context,
            ref: str,
            output: Path = typer.Option(..., "-o", "--output",
                                        help="FILE.ova, or a directory for OVF."),
            fmt: str = typer.Option(None, "--format", help="ova or ovf."),
            shutdown: bool = typer.Option(False, "--shutdown", help="Power off first."),
            restore_power: bool = typer.Option(False, "--restore-power",
                                               help="Power back on afterwards."),
        ) -> None:
            from . import state_of

            state = state_of(ctx)
            session = state.session()
            row = inventory.resolve_one(session, ref, tag)
            entity = row["obj"]
            out = render.console()

            if fmt and fmt not in ("ova", "ovf"):
                raise UsageError(f"unknown format: {fmt}", hint="ova or ovf")

            # The guard runs before any lease exists, so a refusal costs nothing.
            running = vapps.export_guard(session, entity, is_vapp=is_vapp)
            stopped: list[str] = []
            out.print()
            if running and not shutdown:
                raise UsageError(
                    f"{', '.join(running)} {'are' if len(running) > 1 else 'is'} powered on",
                    detail="OVF export requires everything to be powered off",
                    hint=f"zcli-vsphere {tag if not is_vapp else 'vapp'} export {ref} -o … --shutdown",
                )
            if running and shutdown:
                render.step(out, "shutdown", ", ".join(running), "waiting for poweredOff")
                stopped = vapps.shutdown_for_export(session, entity, is_vapp=is_vapp)

            columns = [
                TextColumn("   [dim]export    [/dim]"),
                BarColumn(bar_width=28, complete_style=theme.GREEN),
                TextColumn("[bold]{task.percentage:>3.0f}%[/bold]"),
                TextColumn("[dim]{task.fields[note]}[/dim]"),
            ]
            with Progress(*columns, console=out) as bar:
                handle = bar.add_task("x", total=100, note="")

                def update(progress: vapps.ExportProgress) -> None:
                    bar.update(
                        handle,
                        completed=progress.percent,
                        note=f"{progress.item}  {human_bytes(progress.sent)}"
                        f"  {human_bytes(progress.rate)}/s",
                    )

                result = vapps.export(
                    session, entity, output, is_vapp=is_vapp, fmt=fmt, on_progress=update
                )

            for item in result["files"]:
                render.step(out, "wrote", item["name"], human_bytes(item["bytes"]))
            render.step(out, "manifest", "SHA-256 per file", "verifies on re-import")

            if restore_power and stopped:
                vapps.restore_power(session, entity, stopped, is_vapp=is_vapp)
                render.step(out, "restored", ", ".join(stopped), "powered on")

            if state.as_json:
                render.print_json(result)
                return
            out.print(
                Padding(
                    Text(f"{result['format']} · {human_bytes(result['bytes'])} · {result['path']}",
                         style="muted"),
                    (1, 0, 1, 2),
                )
            )
            out.print(
                Padding(
                    Text("next: zcli-vsphere template add NAME --url file://" + str(output),
                         style="head"),
                    (0, 0, 1, 2),
                )
            )

        command.__doc__ = (
            "Export a vApp to OVA or OVF. Everything must be powered off."
            if is_vapp
            else "Export a VM to OVA or OVF. The VM must be powered off."
        )
        return command

    vm_app.command("export")(_export("vm", is_vapp=False))
    vapp_app.command("export")(_export("va", is_vapp=True))


def _default_pool(session):
    """The cluster root pool — the only sensible default for a single-cluster environment."""
    clusters = inventory.rows_for(session, "cl")
    if len(clusters) == 1:
        return clusters[0]["obj"].resourcePool
    raise UsageError(
        "several clusters — say which pool to use",
        detail=", ".join(r.get("name", "") for r in clusters),
        hint="--pool NAME",
    )


def _print_order(entities, *, title: str) -> None:
    out = render.console()
    out.print()
    out.print(Padding(Text(title, style="bold"), (0, 0, 1, 2)))
    if not entities:
        out.print(Padding(Text("this vApp has no members", style="muted"), (0, 0, 1, 2)))
        return

    grid = render.grid(padding=(0, 1))
    grid.add_column("GRP", width=4, justify="right")
    grid.add_column("VM", width=22)
    grid.add_column("PWR", width=6)
    grid.add_column("START", width=9)
    grid.add_column("WAIT FOR", width=12)
    grid.add_column("STOP", width=15)
    grid.add_column("DELAY", width=7, justify="right")
    for entity in entities:
        glyph, style = theme.power_glyph(entity.power_state)
        grid.add_row(
            str(entity.order),
            Text(entity.name, style="ink"),
            Text(glyph, style=style),
            entity.start_action,
            Text("tools" if entity.wait_for_tools else f"{entity.start_delay}s",
                 style="ok" if entity.wait_for_tools else "muted"),
            entity.stop_action,
            f"{entity.stop_delay}s",
        )
    out.print(Padding(grid, (0, 0, 0, 2)))
    order = [str(g) for g, _ in vapps.groups(entities)]
    out.print(
        Padding(
            Text("stop runs in reverse group order: " + " → ".join(reversed(order)), style="muted"),
            (1, 0, 1, 2),
        )
    )


def _line(out, label: str, text: str, note: str = "", *, style: str = "muted") -> None:
    line = Text("    ")
    line.append(f"{label:<11}", style="muted")
    line.append(f"{text:<28}", style="bold")
    line.append(note, style=style)
    out.print(line)
