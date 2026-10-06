"""`ls`, `find` and `related` — walking and searching the inventory."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, objects, render, theme
from ..log import absent as log_absent
from ..objects import TYPES, plural
from .across import across as _across
from .across import report_unreachable as _report_unreachable

SECTION_HELP = "Only these sections, repeatable. `--section ?` lists them."


# ── ls / find ────────────────────────────────────────────────────────────────


def ls_cmd(
    ctx: typer.Context,
    path: str = typer.Argument("/", help="Inventory path to list."),
    tree: bool = typer.Option(False, "--tree",
                              help="Everything below this path, as a tree."),
    depth: int = typer.Option(0, "--depth",
                              help="How far down --tree goes. 0 is all the way."),
) -> None:
    """Walk one level of the inventory path tree, or all of it with `--tree`."""
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    if tree:
        _ls_tree(state, session, path, depth)
        return
    rows = inventory.ls(session, path)

    if state.as_json:
        render.print_json(
            [
                {"type": r["tag"], "name": r.get("name"), "path": r["path"],
                 "moref": r["moref"]}
                for r in rows
            ]
        )
        return

    out = render.console()
    out.print()
    # Two measured columns, because everything after them has to line up. `-i` decides
    # whether the first is drawn at all — the identifier is a column somebody asks for —
    # and the second is the path, which is what pushed `2 children` and `● on` to a
    # different place on every row: they started wherever the path happened to end.
    #
    # Measured rather than fixed, and never cut: these are inventory paths, so the widest
    # is whatever somebody named a folder, and the note beside it is three words.
    def label(row: dict) -> str:
        return row.get("name", "") if state.long else row["path"]

    moref_width = max((len(row["moref"]) for row in rows), default=0) + 2
    label_width = max((len(label(row)) for row in rows), default=0) + 3

    for row in rows:
        line = Text("  ")
        if state.moref:
            line.append(f"{row['moref']:<{moref_width}}", style=theme.MOREF)
        line.append_text(objects.marker(row["tag"]))
        note = Text()
        if row["tag"] in ("f", "dc") and row.get("childEntity") is not None:
            note = Text(plural(len(row["childEntity"]), "child", "children"),
                        style="muted")
        elif row.get("runtime.powerState"):
            glyph, style = theme.power_glyph(row["runtime.powerState"])
            note = Text(f"{glyph} {'on' if row['runtime.powerState'] == 'poweredOn' else 'off'}",
                        style=style)
        # Padded only where there is something to line up against; a listing of plain
        # folders should not carry a column of trailing spaces.
        line.append(f"{label(row):<{label_width}}" if note.plain else label(row))
        line.append_text(note)
        out.print(line)
    noun = "entry" if len(rows) == 1 else "entries"
    out.print(Padding(Text(f"{len(rows)} {noun}", style="muted"), (1, 0, 1, 2)))


def _ls_tree(state, session, path: str, depth: int) -> None:
    """Everything below a path, as a tree.

    `ls` answers "what is in here", one level at a time, which is the right answer when
    you know where you are going and a poor one when you are trying to see the shape of
    something. The explorer draws that shape and the command line could not.

    Built on `inventory.ls` rather than a second walk of its own: whatever `ls` shows for
    one level — including the vApps a folder holds, which live in the other hierarchy and
    no path prefix reaches — this shows for all of them. A container is anything the
    descriptor table calls one, so the types it descends into are the same types the
    explorer's lenses do, and a type added there is a type this walks.
    """
    from ..objects import TYPES

    seen: set[str] = set()
    flat: list[tuple[int, dict]] = []

    def walk(where: str, level: int, parent_tag: str | None = None) -> None:
        if depth and level >= depth:
            return
        try:
            children = inventory.ls(session, where)
        except Exception as exc:  # noqa: BLE001 - one unreadable branch is not the tree
            log_absent(f"ls {where}", exc)
            return
        for row in children:
            # A vApp is in two hierarchies and a pool holds VMs that are also in a folder,
            # so the same object can be reached twice. Drawn once, under whichever parent
            # got there first. A standard portgroup is the exception, and only under a
            # switch: one network object genuinely lives on several hosts' vSwitches and
            # belongs under each, so a portgroup reached through a switch is drawn every
            # time — while its single appearance in the network folder is still deduped, so
            # it is not also listed there. (This is what once drew it under only host one.)
            under_switch = row["tag"] == "pg" and parent_tag in ("vss", "vds")
            if row["moref"] in seen and not under_switch:
                continue
            seen.add(row["moref"])
            flat.append((level, row))
            if TYPES[row["tag"]].container:
                walk(row["path"], level + 1, row["tag"])

    walk(path, 0)

    if state.as_json:
        render.print_json([{"depth": level, "type": row["tag"], "name": row.get("name"),
                            "path": row["path"], "moref": row["moref"]}
                           for level, row in flat])
        return

    out = render.console()
    out.print()
    if not flat:
        out.print(Padding(Text("nothing below this path", style="muted"), (0, 0, 1, 2)))
        return

    stems = render.tree_prefixes([level for level, _row in flat], indent="  ")
    names = [row.get("name", "") for _level, row in flat]
    # The stem and the name share a column, so everything after them lines up however deep
    # the tree goes — the same arithmetic `env version` and `vm snapshot tree` use.
    column = render.tree_column(stems, names) + 2
    kind = max(len(TYPES[row["tag"]].label) for _level, row in flat) + 2
    moref = max(len(row["moref"]) for _level, row in flat) + 2
    for (_level, row), stem in zip(flat, stems, strict=True):
        line = Text(stem, style=theme.LINE)
        if state.moref:
            line.append(f"{row['moref']:<{moref}}", style=theme.MOREF)
        line.append_text(objects.marker(row["tag"]))
        line.append(f"{row.get('name', ''):<{column - len(stem)}}", style="ink")
        # The type in its own column, so the power marks line up down the page rather
        # than sitting wherever each word happened to end.
        line.append(f"{TYPES[row['tag']].label.lower():<{kind}}", style="muted")
        if row.get("runtime.powerState"):
            glyph, style = theme.power_glyph(row["runtime.powerState"])
            line.append(glyph, style=style)
        out.print(line)
    out.print(Padding(Text(plural(len(flat), "object"), style="muted"), (1, 0, 1, 2)))


def related_cmd(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Name, inventory path or moref."),
    type_: str = typer.Option(None, "--type", help="Type tag, when a name is ambiguous."),
) -> None:
    """Objects reachable from one object, grouped by type.

    The CLI half of the TUI's `v`: from a VM, the host running it, the datastores its disks
    sit on and the portgroups its NICs are in; from a vApp, its members. Answers the question
    a support call actually asks — "what else is involved here" — without a walk through the
    inventory.
    """
    from .. import related
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    row = inventory.resolve_one(session, ref, type_)
    groups = related.related(session, row)

    if state.as_json:
        render.print_json({
            "object": {"type": row["tag"], "name": row.get("name"), "moref": row["moref"],
                       "path": row["path"]},
            "related": [
                {"type": tag, "name": r.get("name"), "moref": r["moref"], "path": r["path"]}
                for tag, rows in groups for r in rows
            ],
        })
        return

    out = render.console()
    out.print()
    if not groups:
        out.print(Padding(Text("nothing related to this object", style="muted"), (0, 0, 1, 2)))
        return
    # One width across every group, measured, so the paths line up down the whole answer
    # and no name is cut to reach them. This was a flat 32 — enough for a datastore, not
    # for the portgroups and VMs that make up most of what is related to anything.
    name_column = render.pad_column(
        (r.get("name", "") for _tag, rows in groups for r in rows), minimum=32)
    for tag, rows in groups:
        spec = TYPES.get(tag)
        head = Text("  ")
        head.append_text(objects.marker(tag))
        head.append(f"{spec.plural if spec else tag.upper()}", style="head")
        head.append(f"   {len(rows)}", style="muted")
        out.print(head)
        for related_row in rows:
            line = Text("    ")
            line.append_text(objects.marker(tag))
            line.append(f"{related_row.get('name', ''):<{name_column}}")
            line.append(related_row["path"], style="muted")
            out.print(line)
    total = sum(len(rows) for _tag, rows in groups)
    out.print(Padding(Text(f"{total} related to {row.get('name', '?')}", style="muted"),
                      (1, 0, 1, 2)))


def find_cmd(
    ctx: typer.Context,
    pattern: str = typer.Argument("", help="Substring to search for."),
    type_: str = typer.Option(None, "--type", help="Restrict to one type tag."),
    fields_: str = typer.Option(
        None, "--fields",
        help="Comma-separated columns to show. Needs --type: fields belong to a type. "
             "Use --fields ? to list what this type offers.",
    ),
    sort: str = typer.Option(None, "--sort", help="Field to sort by. Prefix with - to reverse."),
    limit: int = typer.Option(0, "-n", "--limit",
                              help="Stop after this many. 0 is everything."),
    everywhere: bool = typer.Option(
        False, "--all-envs",
        help="Every registered environment, live. -e a,b names a subset instead. "
             "Also accepted before the command. An environment that will not answer "
             "falls back to its cached index.",
    ),
) -> None:
    """Search every object type, grouped by type.

    With ``--type`` it becomes a table you shape: ``--fields`` chooses the columns and
    ``--sort`` orders them, the same two controls the TUI's Search view offers on Ctrl+F.
    """
    from .. import fields as field_table
    from ..errors import UsageError
    from . import state_of

    state = state_of(ctx)
    tags = (type_,) if type_ else None
    # Either position means the same thing, as on the list views: `--all-envs find vcsa`
    # and `find vcsa --all-envs` are one request, and `find` declaring its own copy is
    # what made the first of those silently search one environment.
    names = (list(state.cfg.environments) if everywhere or state.all_envs
             else state.env_list())

    def gather(session):
        found = inventory.search(session, pattern, tags)
        flat = [row for rows in found.values() for row in rows]
        return flat, len(flat)

    rows, _total, problems = _across(state, names, gather)
    # An environment that would not answer still has its index on disk, and a photograph
    # of it is worth more than a silence: the age travels with every row so nobody reads
    # a two-day-old answer as a live one.
    #
    # Only the ones that could not answer. An environment that answered and had nothing
    # matching has told you the truth about itself, and searching a two-day-old index
    # behind that answer would produce rows the live vCenter has just said it does not
    # have.
    from .across import ABSENT

    unreachable = [(name, why) for name, why, kind in problems if kind != ABSENT]
    rows += _from_indexes([name for name, _why in unreachable], pattern, type_)
    grouped: dict[str, list[dict]] = {}
    for row in rows:
        grouped.setdefault(row.get("tag", "?"), []).append(row)

    if fields_ and not type_:
        raise UsageError("--fields needs --type: objects of different types share no fields")

    if fields_ == "?":
        offered = field_table.available(type_ or "", rows)
        render.console().print(Padding(
            Text("\n".join(label for _key, label in offered), style="info"), (1, 0, 1, 2)))
        return

    # Without --fields this is the flat grouped listing it has always been.
    if not fields_ and not sort:
        if limit:
            # Per group, not across the listing: `-n 5` on a grouped result means five of
            # each kind, because a global cut would silently drop whole types depending on
            # the fixed group order.
            grouped = {tag: found[:limit] for tag, found in grouped.items()}
        _find_grouped(state, grouped, envs=len(names) > 1)
        _report_unreachable(
            [(name, f"{why} — searched its index instead") for name, why in unreachable]
            + [(name, why, kind) for name, why, kind in problems if kind == ABSENT])
        return

    keys = field_table.parse_keys(fields_, type_ or "", rows) if fields_ \
        else field_table.default_keys(type_ or "")
    sort_key = keys[0]
    reverse = False
    if sort:
        reverse = sort.startswith("-")
        sort_key = field_table.parse_keys(sort.lstrip("-"), type_ or "", rows)[0]
    rows = field_table.sorted_rows(rows, sort_key, type_ or "", reverse=reverse)
    # After the sort, so `-n 5` is the first five of what was asked for rather than five
    # arbitrary rows put in order.
    if limit:
        rows = rows[:limit]

    if state.as_json:
        render.print_json([field_table.as_json(r, keys, type_ or "") for r in rows])
        return

    # `widths` measures and bounds at forty, which is the right *floor* — one long value
    # should not set the layout for every row. It was applied as `[:width]` to the heading
    # and to every value, which made it a ceiling: `--fields` asked for a column and the
    # column answered with the first forty characters of it. Floors through `render.grid`,
    # which grows them when the terminal has room and gives the widest back when it does
    # not. The pane keeps the bound as a bound — it has no terminal to grow into.
    out = render.console()
    # The bars first, sized to what the fixed columns leave of the terminal — the same
    # arithmetic `host list` does — and then the widths, which read the bars' cells. And
    # every cell carries its column's own colour: the usage gradient on a bar, the state
    # colour on a status. This table drew ten-cell bars in plain text beside a `host list`
    # drawing thirty-four in the gradient, for the same hosts.
    from .. import config as config_mod

    cells = field_table.bar_cells_for(rows, keys, type_ or "", room=out.width - 2,
                                      settings=config_mod.settings())
    widths = field_table.widths(rows, keys, type_ or "")
    out.print()
    grid = render.grid()
    for key, width in zip(keys, widths, strict=True):
        wide = cells + objects.USAGE_SUFFIX if field_table.grows(key, type_ or "") else width
        grid.add_column(field_table.heading(type_ or "", key), width=wide)
    for row in rows:
        grid.add_row(*[Text(field_table.value(row, key, type_ or ""),
                            style=field_table.style(row, key, type_ or "") or "")
                       for key in keys])
    out.print(Padding(grid, (0, 0, 0, 2)))
    noun = "object" if len(rows) == 1 else "objects"
    out.print(Padding(Text(f"{len(rows)} {noun}", style="muted"), (1, 0, 1, 2)))


def _from_indexes(names: list[str], pattern: str, type_: str | None) -> list[dict]:
    """The cached index of each named environment, as rows the listing can print.

    Read from disk, never from the network — which is the point: this is what is left when
    a vCenter will not answer. An index is a photograph, and one taken two days ago is
    worth having and worth knowing about, so the age comes with it.
    """
    if not names:
        return []
    from .. import index as index_mod

    out = []
    for name in names:
        hits, _unindexed = index_mod.everywhere(
            pattern, only=[name], tags=(type_,) if type_ else None)
        for row in hits:
            out.append({**row, "_env": name, "_indexed": row.get("_age", "")})
    return out


def _find_grouped(state, grouped: dict, *, envs: bool = False) -> None:
    """The default listing: every type, grouped, one line each."""
    if state.as_json:
        render.print_json(
            [
                {"type": t, "name": r.get("name"), "path": r["path"], "moref": r["moref"],
                 **({"env": r["_env"]} if r.get("_env") else {})}
                for t, rows in grouped.items()
                for r in rows
            ]
        )
        return

    out = render.console()
    out.print()
    total = 0
    # Which vCenter a hit came from, when there is more than one to have come from. Three
    # VMs called `vcsa` on three lines with no environment on them is not a search result,
    # it is a riddle.
    width = max([4, *(len(row.get("_env", "")) for rows in grouped.values()
                      for row in rows)]) if envs else 0
    # Measured across every group, so the paths line up down the whole result and a name
    # long enough to be worth searching for survives being found. This was a flat 28 cut
    # to 27 — which is to say, the search told you a name matched and then withheld it.
    name_column = render.pad_column(
        (row.get("name", "") for rows in grouped.values() for row in rows), minimum=28)
    for tag, rows in grouped.items():
        total += len(rows)
        for row in rows:
            line = Text("  ")
            if envs:
                line.append(f"{row.get('_env', ''):<{width + 2}}", style=theme.ENV)
            line.append_text(objects.marker(tag))
            line.append(f"{row.get('name', ''):<{name_column}}")
            if row.get("runtime.powerState"):
                glyph, style = theme.power_glyph(row["runtime.powerState"])
                line.append(f"{glyph} ", style=style)
            line.append(row["path"], style="muted")
            # An answer that came from a photograph says so, and says how old it is.
            if row.get("_indexed"):
                line.append(f"   from its index, {row['_indexed']}", style="warn")
            out.print(line)
    # "1 matches in 1 groups" is what a format string writes and nobody says. The count
    # is the last thing read on the screen and it should not be the one thing on it that
    # looks unfinished.
    groups = len(grouped)
    summary = (f"{total} match{'es' if total != 1 else ''} "
               f"in {plural(groups, 'group')}")
    out.print(Padding(Text(summary, style="muted"), (1, 0, 1, 2)))


