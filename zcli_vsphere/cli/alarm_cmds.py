"""Alarms: what is triggered, acknowledging and clearing."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import render, theme
from .apps import (
    alarm_app,
)

SECTION_HELP = "Only these sections, repeatable. `--section ?` lists them."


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
    # vCenter's own alarm definitions are sentences — `Host connection and power state`
    # is 32, `vSphere Health detected new issues in your environment` is 54 — and the
    # entity beside it is a full inventory name. Both were cut at a number, which meant
    # the two columns an alarm listing exists to show were the two it withheld.
    name_column = render.pad_column((a.name for a in alarms), minimum=40)
    entity_column = render.pad_column((a.entity for a in alarms), minimum=24)
    for alarm in alarms:
        line = Text("  ")
        if width:
            line.append(f"{getattr(alarm, 'env', '') or '':<{width + 2}}", style=theme.ENV)
        line.append(f"{alarm.severity:<9}",
                    style=theme.SEVERITY.get(alarm.severity, theme.MUTED))
        line.append(f"{alarm.name:<{name_column}}",
                    style="muted" if alarm.acknowledged else "ink")
        line.append(f"{alarm.entity:<{entity_column}}", style="muted")
        line.append(alarm.key, style=theme.MOREF)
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
    if state.dry_run:
        _plan(state, "acknowledge", [alarm])
        return
    message = ops.acknowledge_alarm(state.session(), alarm)
    # The sentence already says where — it is the one the alarm pane confirms with — and a
    # note naming the entity again printed it twice.
    _report(f"{theme.OK} {message}")


def _plan(state, verb: str, alarms: list) -> None:
    """What `ack` or `clear` would touch, for `--dry-run`: the alarm rows themselves, since
    an alarm is not an inventory object and the shared plan printer wants a moref."""
    if state.as_json:
        render.print_json({"dry_run": True, "action": verb,
                           "alarms": [{"key": a.key, "name": a.name, "entity": a.entity,
                                       "severity": a.severity} for a in alarms]})
        return
    out = render.console()
    out.print()
    out.print(Padding(Text(f"would {verb} {len(alarms)} alarm(s)", style="bold"),
                      (0, 0, 1, 2)))
    name_column = render.pad_column((a.name for a in alarms), minimum=42)
    for a in alarms:
        out.print(Text(f"    {a.severity:<9}", style="muted")
                  + Text(f"{a.name:<{name_column}}", style="ink")
                  + Text(a.entity, style="muted"))
    out.print(Padding(Text("nothing was changed", style="muted"), (1, 0, 1, 2)))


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
    if state.dry_run:
        _plan(state, "clear", also)
        return

    out = render.console()
    out.print()
    out.print(Padding(Text(f"{theme.WARN} this clears by kind, not by row — "
                           f"{len(also)} alarm(s):", style="warn"), (0, 0, 1, 2)))
    # Twelve rows at most — this is a confirmation prompt, and the count above says how
    # many there are. The *name* on each of them is whole: it is what you read to decide.
    shown = also[:12]
    name_column = render.pad_column((other.name for other in shown), minimum=42)
    for other in shown:
        out.print(Text(f"    {other.severity:<9}", style="muted")
                  + Text(f"{other.name:<{name_column}}", style="ink")
                  + Text(other.entity, style="muted"))
    if not (yes or state.yes) and not _typer.confirm(f"\n  Clear {len(also)} alarm(s)?",
                                                     default=False):
        raise Aborted("cancelled by the operator")

    message = ops.clear_alarms(state.session(), alarm)
    _report(f"{theme.OK} {message}",
            "metric alarms are not touched: vCenter re-evaluates those itself")


