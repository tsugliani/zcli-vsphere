"""`task` and `event` — what vCenter has been doing, filtered.

The two commands are one subject: the same fan-out across environments, the same filters,
the same drawing, differing only in which collector they read."""

from __future__ import annotations

from datetime import UTC, datetime

import typer

from .. import inventory
from ..log import absent as log_absent

SECTION_HELP = "Only these sections, repeatable. `--section ?` lists them."


def _activity(state, reader, limit: int, ref: str, type_: str, everywhere: bool):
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
                                     everywhere), kind="event")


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
        except ValueError as exc:
            log_absent("since", exc)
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

    The filters are what turns a wall of history into an answer. **Raise `-n` when you use
    one**: a vCenter's own housekeeping — `get`, `list`, the CNS query every five minutes —
    is most of what it does, so the last twenty tasks are almost never the twenty you mean.

        zcli-vsphere task -n 500 --user administrator
        zcli-vsphere task -n 500 --name /(?i)clone|destroy|reconfigure/
        zcli-vsphere task -n 500 --since 24h --until 1h
        zcli-vsphere task zbox-35

    Each filter is a case-insensitive substring, or a regular expression when wrapped in
    slashes. They are applied *after* the history is read, which is why `-n` matters: it is
    how many tasks are read, and the filters decide how many of those you see. An answer
    that came back empty says how many it read, so a thin one is never a mystery.
    """
    from .. import ops
    from . import state_of
    from .ops_cmds import _print_activity

    state = state_of(ctx)
    items = _activity(state, ops.recent_tasks, limit, ref, type_, everywhere)
    read = len(items)
    filters = [f"{label} {value}" for label, value in
               (("user", user), ("name", name), ("message", message),
                ("since", since), ("until", until)) if value]
    if any((user, name, message, since, until)):
        window = (_since(since) if since else None, _since(until) if until else None)
        items = [item for item in items
                 if _matches(item, user=user or "", name=name or "",
                             message=message or "", since=window[0], until=window[1])]
    _print_activity(state, items, kind="task", read=read, filters=filters)


def register_for_type(group: typer.Typer, tag: str) -> None:
    """`task` and `event` on a type's own group, scoped to that type.

    The same callables, with `--type` bound: one implementation, one set of filters, one
    default. A group that wants these gets exactly what the top-level pair offers, minus
    the flag it would only ever pass one value to.
    """
    for name, command in (("task", tasks_cmd), ("event", events_cmd)):
        group.command(name)(_scoped_to(command, tag))


def _scoped_to(command, tag: str):
    """`command` with `--type` pre-bound, keeping every other parameter it declares.

    Built from the real signature rather than retyped: a filter added to `tasks_cmd`
    appears on `vm task` the same day, which is the whole point of doing this rather than
    writing the eleven lines again.
    """
    import functools
    import inspect

    signature = inspect.signature(command)
    kept = [p for name, p in signature.parameters.items() if name != "type_"]

    @functools.wraps(command)
    def scoped(*args, **kwargs):
        return command(*args, type_=tag, **kwargs)

    scoped.__signature__ = signature.replace(parameters=kept)
    scoped.__doc__ = (command.__doc__ or "").replace("one object or the whole environment",
                                                     f"one {tag} or the whole environment")
    return scoped
