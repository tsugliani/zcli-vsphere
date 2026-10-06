"""``vapp`` operations and ``vm/vapp export``."""

from __future__ import annotations

import threading as _threading
from pathlib import Path

import typer
from rich.padding import Padding
from rich.progress import Progress, ProgressBar, ProgressColumn, TextColumn
from rich.text import Text

from .. import inventory, render, theme, vapps
from ..errors import Aborted, UsageError
from ..objects import human_bytes


class _NestBar(ProgressColumn):
    """A progress bar that insets a child row while keeping the column width constant.

    An ``indent`` field of N draws the bar N cells narrower and pads it N cells on the
    left, so the bar's right edge — and therefore every column after it — sits at the same
    place on the global row and on the disks beneath it. ``total is None`` pulses, which is
    how a disk the host streams with no declared size shows it is moving rather than stuck.
    """

    def __init__(self, base_width: int):
        self.base_width = base_width
        super().__init__()

    def render(self, task):
        indent = int(task.fields.get("indent", 0) or 0)
        # A row that has not started (a disk queued above the concurrency limit) is a
        # static empty bar, not a pulse: the wave is reserved for a disk that is actually
        # streaming with a size the host will not declare.
        if not task.fields.get("active", True):
            total, completed, pulse = 100, 0, False
        else:
            total = task.total if task.total is None else max(0, task.total)
            completed = max(0, task.completed)
            pulse = task.total is None
        bar = ProgressBar(
            total=total,
            completed=completed,
            width=self.base_width - indent,
            pulse=pulse,
            animation_time=task.get_time(),
            style=theme.hexed(theme.LINE),
            complete_style=theme.hexed(theme.GREEN),
            finished_style=theme.hexed(theme.GREEN),
            # Rich pulses red by default, which reads as a fault; a disk whose size the
            # host will not declare is working, not failing — blue, the colour the clock
            # already uses for "unknown".
            pulse_style=theme.hexed(theme.BLUE),
        )
        return Padding(bar, (0, 0, 0, indent)) if indent else bar


def register(vapp_app: typer.Typer, vm_app: typer.Typer) -> None:
    def _vapp(state, ref: str) -> dict:
        return inventory.resolve_one(state.session(), ref, "va")

    # ── power ────────────────────────────────────────────────────────────────
    def _power(verb: str, fn, *, guarded: bool = True):
        def command(
            ctx: typer.Context,
            ref: str,
            yes: bool = typer.Option(False, "-y", "--yes"),
        ) -> None:
            from .. import ops
            from . import state_of

            state = state_of(ctx)
            session = state.session()
            row = _vapp(state, ref)
            # Before the plan and the prompt, like the VM verbs: every way the members go
            # down at once is in the registry, and `on` is the one that is not.
            if guarded:
                ops.refuse_protected_rows([row], verb)
            entities = vapps.members(session, row["obj"])

            if state.dry_run:
                if state.as_json:
                    # A pipeline running with `--dry-run` used to get the human table on
                    # stdout and no way to tell that nothing had happened.
                    render.print_json({
                        "dry_run": True, "action": verb,
                        "vapp": {"name": row.get("name"), "moref": row.get("moref"),
                                 "path": row.get("path")},
                        "members": [{"name": entity.name, "moref": entity.moref,
                                     "power_state": entity.power_state} for entity in entities],
                    })
                    return
                # What it would act on, by name. This used to print the start-order table,
                # which is the feature that went: vCenter still runs a vApp's members in
                # the order the vApp declares, and this tool no longer reads it back.
                out = render.console()
                out.print()
                out.print(Padding(Text(f"would {verb}", style="bold"), (0, 0, 1, 2)))
                for entity in entities:
                    _line(out, "", entity.name, entity.power_state)
                out.print()
                return

            # Every power verb asks, in the sentence the vApp pane confirms with. Only `off`
            # asked for a release; the rule — and the pane — have always covered all of
            # them, because each one reaches every member at once.
            if not (yes or state.yes):
                out = render.console()
                out.print()
                out.print(Padding(Text(f"{theme.WARN} {verb}: {vapps.CONSEQUENCE[verb]}",
                                       style="warn"), (0, 0, 1, 2)))
                for entity in entities:
                    line = Text("    ")
                    line.append(entity.name, style="ink")
                    out.print(line)
                out.print()
                if not typer.confirm(f"  Continue with {len(entities)} VM(s)?", default=False):
                    raise Aborted("cancelled by the operator")

            out = render.console()
            out.print()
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
            # One line per member. vCenter still runs them in the order the vApp declares —
            # that is `PowerOnVApp_Task`'s job and nothing here changes it — but this tool
            # no longer reads that order back or offers to set it.
            for entity in entities:
                render.step(out, verb.split()[0], entity.name, entity.power_state)
            line = Text("  ")
            line.append(f"{theme.OK} {row['name']}", style="ok")
            line.append(f" {result}", style="muted")
            out.print(Padding(line, (1, 0, 1, 0)))

        command.__doc__ = f"{verb.capitalize()} a vApp, honouring its start/stop order."
        return command

    vapp_app.command("on")(_power("power on", vapps.power_on, guarded=False))
    vapp_app.command("shutdown")(_power("shutdown", vapps.shutdown))
    vapp_app.command("suspend")(_power("suspend", vapps.suspend))
    vapp_app.command("restart")(_power("restart", vapps.restart))
    vapp_app.command("off")(_power("power off", vapps.power_off)
    )

    # ── order ────────────────────────────────────────────────────────────────
    # `vapp order NAME` and `vapp order set NAME` cannot share a Typer group: Click reads
    # the positional NAME as a subcommand name and fails. Two flat commands instead.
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
    ) -> None:
        """Move existing VMs into a vApp."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _vapp(state, ref)
        rows = [inventory.resolve_one(session, name, "vm") for name in vms]
        if state.dry_run:
            from .ops_cmds import _dry_run

            _dry_run(state, f"move into {row['name']}", rows)
            return

        vapps.add_members(row["obj"], [r["obj"] for r in rows])
        session.invalidate("vm")
        session.invalidate("va")

        out = render.console()
        out.print()
        for member in rows:
            render.step(out, "moved in", member["name"], "")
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
        row = _vapp(state, ref)
        rows = [inventory.resolve_one(session, name, "vm") for name in vms]
        if state.dry_run:
            from .ops_cmds import _dry_run

            _dry_run(state, f"move out of {row['name']}", rows)
            return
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
        key_col = render.pad_column([key for key, *_rest in items], minimum=24)
        value_col = render.pad_column(
            [value or theme.DASH for _k, value, *_rest in items] + ["(withheld by vSphere)"],
            minimum=24)
        for key, value, kind, label in items:
            line = Text("    ")
            line.append(f"{key:<{key_col}}", style="muted")
            line.append(f"{kind:<10}", style="muted")
            if kind == "password":
                line.append(f"{'(withheld by vSphere)':<{value_col}}", style="muted")
            else:
                line.append(f"{value or theme.DASH:<{value_col}}",
                            style="accent" if value else "muted")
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
        yes: bool = typer.Option(False, "-y", "--yes", help="Skip the name confirmation."),
    ) -> None:
        """Destroy a vApp. Requires typing its name — this can destroy several running VMs."""
        from .. import ops
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _vapp(state, ref)
        ops.refuse_protected_rows([row], "destroy")
        entities = vapps.members(session, row["obj"])

        if state.dry_run:
            action = "remove the container only" if keep_vms else "destroy, members included"
            if state.as_json:
                render.print_json({
                    "dry_run": True, "action": action,
                    "vapp": {"name": row.get("name"), "moref": row.get("moref"),
                             "path": row.get("path")},
                    "members": [{"name": entity.name, "moref": entity.moref,
                                 "power_state": entity.power_state} for entity in entities],
                })
                return
            out = render.console()
            out.print()
            out.print(Padding(Text(f"would {action}", style="bold"), (0, 0, 1, 2)))
            for entity in entities:
                _line(out, "keep" if keep_vms else "destroy", entity.name, entity.power_state)
            out.print(Padding(Text(f"{len(entities)} member(s) · nothing was changed",
                                   style="muted"), (1, 0, 1, 2)))
            return

        out = render.console()
        out.print()
        if keep_vms:
            out.print(Padding(Text(f"{theme.WARN} remove the container only", style="warn"),
                              (0, 0, 1, 2)))
            for entity in entities:
                _line(out, "relocate", entity.name, "kept, powered state unchanged")
        else:
            out.print(Padding(
                Text(f"{theme.WARN} DESTROY — the vApp and the Virtual Machines in it "
                     f"will be DELETED !", style="crit"), (0, 0, 1, 2)))
            # Every member, and every one of them going: `destroyWithParent` is false on a
            # VM moved into a vApp after the fact — which is all of them — and the destroy
            # sets it rather than leaving half the container behind. It said `relocate` here
            # and relocated them, under a heading that said DESTRUCTIVE.
            for entity in entities:
                _line(out, "destroy", entity.name, f"{entity.power_state} · disks lost",
                      style="crit")
        out.print()

        # A y/N is too easy to answer by reflex for the one command that can destroy
        # several running VMs at once.
        # `-y` is the one way past this; `--confirm NAME` was a second, and two ways to
        # authorise a destroy is one too many (design/cli.md §zcli_prompt).
        if not (state.yes or yes):
            typed = typer.prompt(f"  Type the vApp name to confirm ({row['name']})")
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
            no_images: bool = typer.Option(
                False, "--no-images",
                help="Leave CD-ROM/floppy media out; the drive comes back "
                     "empty. Disks and NVRAM always travel."),
            shutdown: bool = typer.Option(False, "--shutdown", help="Power off first."),
            restore_power: bool = typer.Option(False, "--restore-power",
                                               help="Power back on afterwards."),
            # vCenter's own advanced checkboxes, and its default too: none of them.
            # "Enable advanced options" is only the dialog's gate and has no flag.
            include_bios_uuid: bool = typer.Option(
                False, "--include-bios-uuid",
                help="Carry the BIOS UUID into the OVF (vCenter leaves it out)."),
            include_mac: bool = typer.Option(
                False, "--include-mac",
                help="Carry the NIC MAC addresses (vCenter leaves them out)."),
            include_extra_config: bool = typer.Option(
                False, "--include-extra-config",
                help="Carry the raw extraConfig rows (vCenter leaves them out)."),
            max_concurrent: int = typer.Option(
                4, "--max-concurrent", min=1, max=16,
                help="How many files to transfer at once, as the vSphere Client does. "
                     "Bounded by the disk count; a per-connection QoS cap is where "
                     "several streams beat one."),
        ) -> None:
            from . import state_of

            state = state_of(ctx)
            session = state.session()
            # A VM or a template, for the VM form. `ExportVm` is a method on the same
            # object either way, and a template is what most people have when they want an
            # OVA out — `vm export latest` used to answer "no object named latest",
            # offering the nearest VM name, while the template sat in the same folder.
            row = inventory.resolve_one(session, ref, ("vm", "tpl") if not is_vapp else tag)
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
            if state.dry_run:
                # After the guard, not before it: a dry run that says "would export" where
                # the real command would refuse is worse than no dry run at all. This
                # ignored the flag entirely and started the transfer — the flag is global,
                # so every command accepts it and only the ones that read it honour it.
                plan = {"dry_run": True, "action": "export",
                        "name": row.get("name"), "moref": row.get("moref"),
                        "format": fmt or ("ovf" if output.suffix.lower() != ".ova" else "ova"),
                        "output": str(output),
                        "images": not no_images,
                        "would_shut_down": list(running) if shutdown else []}
                if state.as_json:
                    render.print_json(plan)
                    return
                out.print(Padding(Text(f"would export {plan['name']}", style="bold"),
                                  (0, 0, 1, 2)))
                fields = (("format", plan["format"]),
                          ("output", plan["output"]),
                          ("mounted images", "packed" if plan["images"] else "left out"),
                          ("shutdown first", ", ".join(running) if shutdown else "—"))
                width = render.pad_column([label for label, _ in fields], minimum=8)
                for label, value in fields:
                    line = Text("    ")
                    line.append(f"{label:<{width}}", style="muted")
                    line.append(str(value), style="ink")
                    out.print(line)
                out.print(Padding(Text("nothing was written", style="muted"), (1, 0, 1, 2)))
                return

            if running and shutdown:
                render.step(out, "shutdown", ", ".join(running), "waiting for poweredOff")
                stopped = vapps.shutdown_for_export(session, entity, is_vapp=is_vapp)

            include = tuple(option for option, wanted in (
                ("uuid", include_bios_uuid), ("mac", include_mac),
                ("extraconfig", include_extra_config)) if wanted)

            # One compact line of what this run is doing, before the bars: the form, how
            # many disks transfer at once, whether mounted media travels, and any advanced
            # option that is on. Everything the flags decided, in the order they matter.
            fmt_shown = fmt or ("ova" if output.suffix.lower() == ".ova" else "ovf")
            short_opt = {"uuid": "BIOS UUID", "mac": "MAC", "extraconfig": "extra config"}
            summary = Text("  ")
            summary.append(f"{row.get('name', '?')} ", style="bold")
            summary.append(f"→ {output.name}", style="muted")
            details = Text("    ")
            details.append(fmt_shown, style="accent")
            details.append(f"  ·  {max_concurrent} parallel", style="muted")
            details.append(f"  ·  images {'packed' if not no_images else 'left out'}",
                           style="muted")
            details.append("  ·  options: ", style="muted")
            details.append(", ".join(short_opt[o] for o in include) or "none",
                           style="accent" if include else "muted")
            out.print(summary)
            out.print(Padding(details, (0, 0, 1, 0)))

            # A global bar, and one child bar per file when there is more than one — the
            # vSphere Client's own shape. The child bars are inset with `_NestBar`, which
            # keeps the bar column a constant width whatever the indent so the columns to
            # its right — percent, size, speed — line up down the page and do not jitter as
            # the numbers change width. Only the global row carries the elapsed clock.
            columns = [
                TextColumn("   [dim]{task.fields[label]:<16}[/dim]"),
                _NestBar(24),
                TextColumn("[bold]{task.fields[pct]:>4}[/bold]"),
                TextColumn("[dim]{task.fields[size]:>9}[/dim]"),
                TextColumn(f"[{theme.RATE}]{{task.fields[speed]:>11}}[/]"),
                TextColumn("{task.fields[clock]}"),
            ]
            blue = theme.hexed(theme.BLUE)

            def _clock(seconds: float) -> str:
                s = int(seconds)
                return f"[{blue}]{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}[/{blue}]"

            try:
              with Progress(*columns, console=out) as bar:
                handle = bar.add_task("export", total=100, label="export", indent=0,
                                      active=True, pct="0%", size="", speed="",
                                      clock=_clock(0))
                file_tasks: dict[str, int] = {}
                tasks_lock = _threading.Lock()

                def _fields(sent: int, rate: float) -> dict:
                    return {"size": human_bytes(sent), "speed": f"~{human_bytes(rate)}/s"}

                def _bar_update(fp: vapps.FileProgress) -> dict:
                    """The `bar.update` keywords for one file's bar.

                    A finished disk is a solid green bar (total and completed both full). A
                    disk whose size the host declared fills as it goes. One with no declared
                    size pulses — the wave that says "this disk is live, size unknown" — and
                    the way to keep it pulsing is to **not** pass `total`: Rich reads
                    `total=None` as "leave it unchanged", and the task was created with
                    `total=None`, which is what makes a bar indeterminate. Passing a number
                    would pin it and kill the wave, which is exactly the bug that hid it.
                    """
                    if fp.done:
                        return {"active": True, "total": 100, "completed": 100, "pct": "100%"}
                    if fp.total:
                        return {"active": True, "total": 100, "completed": fp.percent,
                                "pct": f"{fp.percent:.0f}%"}
                    # active + total left None -> the bar pulses (the wave)
                    return {"active": True, "pct": "·"}

                def update(progress: vapps.ExportProgress) -> None:
                    # Called from every worker thread; Rich's own updates are thread-safe,
                    # and the one dict this mutates is guarded.
                    bar.update(handle, completed=progress.percent,
                               pct=f"{progress.percent:.0f}%", clock=_clock(progress.elapsed),
                               **_fields(progress.sent, progress.rate))
                    planned = progress.planned
                    if len(planned) <= 1:
                        return  # one file needs no child — the global bar is already it
                    with tasks_lock:
                        if not file_tasks:
                            # All rows up front, in the lease's disk order — so they read
                            # disk-0, disk-1, … however the concurrent transfers race. A
                            # row starts as an empty bar (queued) and only moves once its
                            # transfer begins.
                            for fname in planned:
                                short = fname.split("-", 1)[-1] if "-" in fname else fname
                                # A queued row: `active=False` draws it as a static empty
                                # bar and it says so, until its transfer begins and the
                                # update below flips it to a pulse or a fill. `total=None`
                                # is set now so an unknown-size disk can pulse without a
                                # later `total` — which Rich would ignore — being needed.
                                file_tasks[fname] = bar.add_task(
                                    fname, total=None, completed=0, label=f"  {short}",
                                    indent=2, active=False, pct="", size="in queue",
                                    speed="", clock="")
                        for fname, task_id in file_tasks.items():
                            fp = progress.files.get(fname)
                            if fp is None:
                                continue  # not started — stays the static "in queue" row
                            bar.update(task_id, clock="", **_bar_update(fp),
                                       **_fields(fp.sent, fp.rate))

                result = vapps.export(
                    session, entity, output, is_vapp=is_vapp, fmt=fmt,
                    images=not no_images, include=include,
                    max_concurrent=max_concurrent, on_progress=update,
                )
                # Snap every bar to 100 and green — a child whose last callback landed
                # mid-stream, or never got a done tick, should not be left short once the
                # whole export is written.
                bar.update(handle, total=100, completed=100, pct="100%")
                for task_id in file_tasks.values():
                    bar.update(task_id, active=True, total=100, completed=100, pct="100%")
            except KeyboardInterrupt:
                # `vapps.export` has already aborted the lease and cleared the partial
                # archive on its way out; this turns the interrupt into the tool's own
                # `aborted` (exit 6) rather than the shell's bare 130 and Click's own
                # `Aborted!` printed over the top of the half-drawn bars.
                raise Aborted("export interrupted — the lease was released and nothing "
                              "was kept") from None

            for item in result["files"]:
                render.step(out, "wrote", item["name"], human_bytes(item["bytes"]))
            if result.get("images_left_out"):
                # Named, because the archive is smaller than the machine and a reader
                # should not have to compare file lists to find that out.
                render.step(out, "skipped", f"{result['images_left_out']} mounted image(s)",
                            "--no-images · only what was in a drive; the drive is empty "
                            "in the descriptor")
            render.step(out, "manifest", "SHA-256 per file", "verifies on re-import")
            if include:
                # Named in the output because each is identity an OVA normally leaves
                # behind — a reader of the transcript should see it travelled.
                render.step(out, "included",
                            ", ".join(vapps.EXPORT_OPTIONS[o] for o in include),
                            "advanced options")

            if restore_power and stopped:
                vapps.restore_power(session, entity, stopped, is_vapp=is_vapp)
                render.step(out, "restored", ", ".join(stopped), "powered on")

            if state.as_json:
                render.print_json(result)
                return
            # The whole export in one line: what, how big, how long, and the average the
            # two of those make — the number to quote when somebody asks how slow it was.
            seconds = result.get("seconds") or 0
            # `~` because it is bytes over wall-clock for the whole export, not an
            # instantaneous reading — the average, and it should read as one.
            rate = f" · ~{human_bytes(result['bytes'] / seconds)}/s" if seconds >= 1 else ""
            out.print(
                Padding(
                    Text(f"{result['format']} · {human_bytes(result['bytes'])}"
                         f" in {theme.human_duration(seconds)}{rate} · {result['path']}",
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

        noun = "vApp" if is_vapp else "VM"
        must = "Everything" if is_vapp else "The VM"
        command.__doc__ = (
            f"Export a {noun} to OVA or OVF. {must} must be powered off.\n\n"
            "Several disks transfer at once (--max-concurrent), the way the vSphere Client\n"
            "does. There is no resume: the NFC export endpoint ignores HTTP Range and\n"
            "streams each disk whole from the start, and the lease that names the URLs is\n"
            "single-use — an interrupted export starts over."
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


def _line(out, label: str, text: str, note: str = "", *, style: str = "muted",
          width: int = 28) -> None:
    """One reported line. `width` is measured by the caller when it has several to line
    up — a name longer than the column would otherwise run into the note beside it, and
    the note is the half that says what happened."""
    line = Text("    ")
    line.append(f"{label:<11}", style="muted")
    line.append(f"{text:<{max(width, len(text) + 2) if note else width}}", style="bold")
    line.append(note, style=style)
    out.print(line)
