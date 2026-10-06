"""Running one command against several environments, and saying which refused.

Extracted when `updates` needed it: the fan-out was written for the list views and lived
where they lived, so every command added afterwards either reimplemented it or — as
`updates` and `find` did — quietly worked on one environment while accepting a flag that
said otherwise.
"""

from __future__ import annotations

from rich.text import Text

from .. import render, theme
from ..log import mod

log = mod("cli")


# What went wrong for one environment, in the two kinds that read completely differently
# to an operator. Reported: `host list --cluster Cluster --all-envs` said
# `! zcli-qa unreachable · no object named "Cluster" on zcli-qa` — and zcli-qa was up, had
# answered, and simply has no cluster by that name. A listing that calls a healthy vCenter
# unreachable is telling somebody to go and check a vCenter that is fine.
#
# The classifier is the exit-code family, which is the contract this tool already keeps:
# 3 is connection, auth and TLS — the family worth retrying — and 4 is an object that is
# not there. Anything else, and anything that is not one of ours, is reported as the
# failure it is rather than sorted into a bucket it might not belong in.
UNREACHABLE = "unreachable"
ABSENT = "absent"
REFUSED = "refused"


def _kind_of(exc) -> str:
    from ..errors import ZcliError

    code = getattr(exc, "exit_code", None) if isinstance(exc, ZcliError) else None
    if code == 4:
        return ABSENT
    if code == 3 or code is None:
        return UNREACHABLE
    return REFUSED


def across(state, names: list[str], gather):
    """Run one environment's listing against each of several, and say which refused.

    A single environment keeps the behaviour it has always had, exceptions included: a
    vCenter that is down is the answer to `host list`, and swallowing it into a warning
    under an empty table would be worse than the error. Across several it is a warning,
    because three environments answering is a useful listing and the fourth being down is
    a fact to state beside it rather than instead of it.

    Returns `(rows, total, problems)`, where a problem is `(name, why, kind)` — see
    `_kind_of`. An environment that answered and had nothing matching is not a failure of
    that environment, and saying so was the bug this shape exists to fix.
    """
    if len(names) < 2:
        # No names is the ordinary run: one environment, resolved as it always was.
        rows, total = gather(state.session(names[0]) if names else state.session())
        return rows, total, []

    collected: list[dict] = []
    total = 0
    problems: list[tuple[str, str, str]] = []
    for name in names:
        try:
            rows, seen = gather(state.session(name))
        except Exception as exc:  # noqa: BLE001 - one environment must not end the run
            from ..errors import ZcliError

            kind = _kind_of(exc)
            why = exc.message if isinstance(exc, ZcliError) else str(exc)
            # The environment is already the subject of the line this ends up on, so a
            # message that names it again reads as though two of them were involved.
            why = why.removesuffix(f" on {name}")
            log.warning(f"{name} {kind}: {exc}")
            problems.append((name, why, kind))
            continue
        for row in rows:
            # Under a name that no column can collide with, the same way tags travel.
            # Rows are usually dicts; a command fanning out records — alarms — carries the
            # same fact in a field, and stamping it here keeps one place doing it.
            if isinstance(row, dict):
                row["_env"] = name
            else:
                row.env = name
        collected += rows
        total += seen

    if problems and not collected:
        detail = " · ".join(f"{name}: {why}" for name, why, _kind in problems)
        if all(kind == ABSENT for _name, _why, kind in problems):
            # Every vCenter answered and none of them holds it. That is exit 4, the same
            # code the one-environment run gives — not 3, which means *go and look at your
            # connection* and would send somebody to check four vCenters that are up.
            from ..errors import NotFound

            raise NotFound(
                f"nothing matching on any of {len(problems)} environments",
                detail=detail,
                hint="zcli-vsphere --all-envs cluster list",
            )
        from ..errors import ConnectionFailed

        raise ConnectionFailed(
            "no environment answered",
            detail=detail,
            hint="zcli-vsphere env list",
        )
    return collected, total, problems


def report_unreachable(problems) -> None:
    """Named beside the table, not swallowed: a listing missing an environment looks
    complete, and the operator has to be told which one is absent from it.

    Two shapes on the line, because two things happened. A vCenter that could not be
    reached gets `!` and the word — it is a fault, and something has to be done about it.
    A vCenter that answered and had nothing matching gets a muted `·` and says so: it is
    the same answer as an empty table, reported per environment because the table is
    shared. Marking that as a fault is what sent an operator to check a vCenter that was
    fine.

    Accepts `(name, why)` as well as `(name, why, kind)`: `find` builds its own list of
    environments it fell back to an index for, and those are all the first kind.

    On stderr, because under `--json` stdout is a payload someone is piping into jq and a
    warning printed into it turns a partial answer into an unparseable one.
    """
    if not problems:
        return
    out = render.err_console()
    for problem in problems:
        name, why = problem[0], problem[1]
        kind = problem[2] if len(problem) > 2 else UNREACHABLE
        # The environment keeps its colour on both kinds of line, and it is the same amber
        # an environment is drawn in everywhere else — the ENV column, `env list`, the
        # heading over each tree. It is the identifier somebody is scanning for, and a
        # block of entirely muted text under a table is a block that gets skipped. What
        # separates the two kinds is the mark and the words, not the colour: `!` and
        # *unreachable* is a fault to act on, `·` and *answered* is a caveat about the
        # answer above it.
        if kind == ABSENT:
            line = Text("  · ", style="muted")
            line.append(f"{name} ", style=theme.ENV)
            line.append(f"answered, nothing matched · {why}", style="muted")
        else:
            line = Text("  ! ", style="warn")
            line.append(f"{name} ", style=theme.ENV)
            line.append(f"{kind} · {why}", style="muted")
        out.print(line)
    out.print()
