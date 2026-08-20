"""Running one command against several environments, and saying which refused.

Extracted when `updates` needed it: the fan-out was written for the list views and lived
where they lived, so every command added afterwards either reimplemented it or — as
`updates` and `find` did — quietly worked on one environment while accepting a flag that
said otherwise.
"""

from __future__ import annotations

from rich.text import Text

from .. import render
from ..log import mod

log = mod("cli")


def across(state, names: list[str], gather):
    """Run one environment's listing against each of several, and say which refused.

    A single environment keeps the behaviour it has always had, exceptions included: a
    vCenter that is down is the answer to `host list`, and swallowing it into a warning
    under an empty table would be worse than the error. Across several it is a warning,
    because three environments answering is a useful listing and the fourth being down is
    a fact to state beside it rather than instead of it.
    """
    if len(names) < 2:
        # No names is the ordinary run: one environment, resolved as it always was.
        rows, total = gather(state.session(names[0]) if names else state.session())
        return rows, total, []

    collected: list[dict] = []
    total = 0
    unreachable: list[tuple[str, str]] = []
    for name in names:
        try:
            rows, seen = gather(state.session(name))
        except Exception as exc:  # noqa: BLE001 - one environment must not end the run
            from ..errors import ZcliError

            log.warning(f"{name} unreachable: {exc}")
            unreachable.append((name, exc.message if isinstance(exc, ZcliError) else str(exc)))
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

    if unreachable and not collected:
        from ..errors import ConnectionFailed

        raise ConnectionFailed(
            "no environment answered",
            detail=" · ".join(f"{name}: {why}" for name, why in unreachable),
            hint="zcli-vsphere env list",
        )
    return collected, total, unreachable


def report_unreachable(unreachable: list[tuple[str, str]]) -> None:
    """Named beside the table, not swallowed: a listing missing an environment looks
    complete, and the operator has to be told which one is absent from it.

    On stderr, because under `--json` stdout is a payload someone is piping into jq and a
    warning printed into it turns a partial answer into an unparseable one.
    """
    if not unreachable:
        return
    out = render.err_console()
    for name, why in unreachable:
        line = Text("  ! ", style="warn")
        line.append(f"{name} ", style="bold")
        line.append(f"unreachable · {why}", style="muted")
        out.print(line)
    out.print()
