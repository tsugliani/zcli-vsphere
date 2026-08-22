"""Host services and maintenance mode."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, render, theme
from .apps import (
    host_app,
)

SECTION_HELP = "Only these sections, repeatable. `--section ?` lists them."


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


