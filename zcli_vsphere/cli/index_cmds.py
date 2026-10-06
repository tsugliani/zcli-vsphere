"""The local cross-environment search index: what it holds, and refreshing it."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import objects, render, theme
from ..objects import TYPES
from .apps import index_app


def _index_counts(rows: list[dict]) -> list[tuple[str, int]]:
    """How many of each type an index holds, from the top of the inventory down.

    Asked for: "explain what we are indexing while doing it". `27 objects` says nothing
    about whether the datastores made it in — and a type this account cannot see is
    skipped silently by the builder, so the breakdown is also how you find out.

    Ordered by the hierarchy rather than by count: the vCenter, then its datacenters, then
    compute, then the things a workload sits on, then the workload. Sorting by size put a
    datacenter under a folder because a vCenter happened to have more folders, which reads
    as an ordering that means something and does not.
    """
    counts: dict[str, int] = {}
    for row in rows:
        tag = row.get("tag") or "?"
        counts[tag] = counts.get(tag, 0) + 1
    order = objects.hierarchy_order()
    return sorted(counts.items(),
                  key=lambda pair: (order.index(pair[0]) if pair[0] in order else 99,
                                    pair[0]))


def _index_tree(rows: list[dict], indent: str = "    ") -> Text:
    """What an index holds, as a tree under the environment that holds it.

    One line per type, biggest first, each in the colour that type wears everywhere else
    in this tool — so a reader who knows the explorer's green for a VM does not have to
    read the word. The counts line up in a column of their own: `51` and `1` in a run of
    prose are two numbers you have to hunt for, and hunting for numbers is the whole
    reason this listing exists.
    """
    counts = _index_counts(rows)
    if not counts:
        return Text()

    def named(tag: str, count: int) -> str:
        spec = TYPES.get(tag)
        if spec is None:
            return tag
        return (spec.label if count == 1 else spec.plural).lower()

    # Measured on the labels that are actually drawn: sizing on the plurals put
    # `distributed switch` — the singular, two characters shorter — out of line with the
    # column it sits in.
    width = max(len(named(tag, count)) for tag, count in counts)
    # The same marker the explorer draws — icon or three coloured letters, whichever the
    # operator has set on F10 — so a type looks the same wherever this tool mentions it.
    # A bare line of trunk between the heading and the first branch: the tree needs room
    # to breathe under the environment's name, and a blank line alone would cut the two
    # apart rather than space them.
    out = Text(f"{indent}│\n", style=theme.LINE)
    # One level, from the same function the other two trees use: this drew its own `├`/`└`
    # from an is-this-the-last-one flag, which is right until a tree gains a second level
    # and nobody notices it never could.
    stems = render.tree_prefixes([0] * len(counts), indent=indent)
    for (tag, count), stem in zip(counts, stems, strict=True):
        spec = TYPES.get(tag)
        label = named(tag, count)
        out.append(stem, style=theme.LINE)
        out.append_text(objects.marker(tag))
        out.append(f"{label:<{width}}", style=objects.tint(spec.colour if spec else ""))
        out.append(f"   {count:>4}\n", style=theme.MUTED)
    return out


# What the index is, said where somebody is already looking at it. The F10 setting
# explains the staleness and `--help` explains the flags; neither is on screen at the
# moment you run this, and "37 objects · 17h ago" answers none of the questions a reader
# has about a file they did not know existed.


def _index_preamble(width: int):
    """The three things worth knowing about the index, above the listing.

    A two-column grid rather than a paragraph: the wrapped half of "what it is" was landing
    back under the label, which reads as a fourth entry with no name. The commands stay in
    the amber every key in this tool wears — a block of uniform grey is one nobody reads.
    """
    grid = render.grid(padding=(0, 2), show_header=False)
    grid.add_column(width=13, style=theme.CYAN, no_wrap=True)
    grid.add_column(width=max(40, min(width, 104) - 20), overflow="fold")

    what = Text("a local copy of what each vCenter holds — names, paths, morefs and the "
                "addresses a search matches on.", style=theme.MUTED)

    reads = Text()
    reads.append("Ctrl+K", style=theme.AMBER)
    reads.append(" and ", style=theme.MUTED)
    reads.append("find --all-envs", style=theme.AMBER)
    reads.append(", to answer about the vCenters you are not connected to — four "
                 "environments for the cost of one connection.", style=theme.MUTED)

    costs = Text("one inventory read, when you run ", style=theme.MUTED)
    costs.append("index refresh", style=theme.AMBER)
    costs.append(". Nothing is fetched behind your back, no credential is stored, and "
                 "nothing is in it that you cannot already see on screen — every answer "
                 "served from it carries its age.", style=theme.MUTED)

    grid.add_row("what it is", what)
    grid.add_row("what reads it", reads)
    grid.add_row("what it costs", costs)
    return grid


def _index_heading(name: str, rows: list[dict], age: str = "", *,
                   stale: bool = False, mark: str = "") -> Text:
    """`cloud   37 objects · 16h ago`, with the tree hanging below it."""
    line = Text("  ")
    if mark:
        line.append(f"{mark} ", style="ok")
    line.append(f"{name}", style=f"bold {theme.ENV}")
    line.append(f"   {len(rows)} object{'' if len(rows) == 1 else 's'}", style=theme.MUTED)
    if age:
        line.append(" · ", style=theme.LINE)
        line.append(age, style=theme.ORANGE if stale else theme.AGE)
    return line




@index_app.command("list")
def index_list(ctx: typer.Context) -> None:
    """What each environment's index holds, and how old it is."""
    from .. import index as index_mod
    from ..config import load as load_config
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    entries = {name: index_mod.load(name) for name in load_config().environments}

    if state.as_json:
        render.print_json([
            {
                "env": name,
                "objects": len(entry.rows) if entry.written else 0,
                "written": entry.written or None,
                "age_seconds": round(entry.age) if entry.written else None,
                "indexed": bool(entry.written),
                "by_type": dict(_index_counts(entry.rows)) if entry.written else {},
            }
            for name, entry in entries.items()
        ])
        return

    out.print()
    out.print(Padding(_index_preamble(out.width), (0, 0, 1, 2)))
    # Against the operator's own staleness setting — the one F10 explains — rather than a
    # number chosen here, so "stale" means the same thing in both surfaces.
    from .. import config as config_mod

    ttl = config_mod.settings().index_ttl_minutes * 60
    for index, (name, entry) in enumerate(entries.items()):
        if index:
            out.print()
        if not entry.written:
            line = Text("  ")
            line.append(name, style=f"bold {theme.INK}")
            line.append("   never indexed", style="warn")
            line.append("   zcli-vsphere index refresh", style=theme.MUTED)
            out.print(line)
            continue
        out.print(_index_heading(name, entry.rows, entry.age_text(),
                                 stale=not entry.fresh(ttl)))
        out.print(_index_tree(entry.rows), end="")
    stale = sum(1 for entry in entries.values() if entry.written and not entry.fresh(ttl))
    note = f"{len(entries)} environment{'' if len(entries) == 1 else 's'}"
    if stale:
        note += f" · {stale} stale — zcli-vsphere index refresh --all-envs"
    out.print(Padding(Text(note, style="muted"), (1, 0, 1, 2)))


@index_app.command("refresh")
def index_refresh(
    ctx: typer.Context,
    everywhere: bool = typer.Option(False, "--all-envs",
                                    help="Index every registered environment in one run. "
                                         "Accepted before the command too."),
) -> None:
    """Write the search index for this environment, or for every one.

    One inventory read per vCenter, stored beside the config: names, paths, morefs and the
    addresses a search matches on — no credentials, nothing you cannot already see on
    screen. It is what `Ctrl+K` searches for the vCenters you are *not* connected to, and
    what `find --all-envs` falls back to when one will not answer.

    Says what went in, by type: `27 objects · 14 virtual machines · 4 hosts …`. A type the
    account cannot see is skipped rather than failing, so the breakdown is also the check.
    """
    from .. import index as index_mod
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    names = state.env_names(everywhere)

    written = []
    failed = []
    for name in names or [None]:
        try:
            session = state.session(name) if name else state.session()
            entry = index_mod.refresh(session, session.env.name)
        except Exception as exc:  # noqa: BLE001 - one vCenter must not end the run
            from ..errors import ZcliError

            failed.append((name, exc.message if isinstance(exc, ZcliError) else str(exc)))
            continue
        written.append((session.env.name, entry))

    if state.as_json:
        render.print_json({
            "indexed": [
                {"env": name, "objects": len(entry.rows),
                 "by_type": dict(_index_counts(entry.rows))}
                for name, entry in written
            ],
            "failed": [{"env": name, "error": why} for name, why in failed],
        })
        if failed:
            raise typer.Exit(3)
        return

    out.print()
    for index, (name, entry) in enumerate(written):
        if index:
            out.print()
        out.print(_index_heading(name, entry.rows, mark=theme.OK))
        out.print(_index_tree(entry.rows), end="")
    for name, why in failed:
        line = Text("  ")
        line.append(f"{theme.FAIL} ", style="crit")
        line.append(f"{name:<{max(14, len(name) + 2)}}", style=theme.ENV)
        line.append(why, style="crit")
        out.print(line)
    out.print(Padding(Text(f"{len(written)} of {len(written) + len(failed)} indexed",
                           style="muted"), (1, 0, 1, 2)))
    if failed:
        raise typer.Exit(3)


