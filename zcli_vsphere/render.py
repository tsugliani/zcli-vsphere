"""Rows to output: Rich tables and panels, or JSON.

One renderer for both output modes and both surfaces, so a column added to a descriptor
appears everywhere and formatting cannot drift between the CLI and the TUI.

The visual target is docs/index.html: two-space gutters, muted uppercase headers, no
grid lines, a summary line under the table. Rich's defaults add a leading pad column and
heavier borders, so those are switched off explicitly rather than accepted.
"""

from __future__ import annotations

import contextlib
import json
import pathlib
from typing import Any

from rich.console import Console
from rich.padding import Padding
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import theme
from .objects import ObjectType

_console: Console | None = None

# Where to write an SVG of this run's output, if `--svg` was given. Set before the console
# is built, because Rich decides whether to keep a copy of everything it prints at
# construction time and a console already handed out cannot start recording.
_svg_path: str | None = None


# Rich falls back to 80 columns when stdout is not a terminal, which squeezes these
# tables into unreadable stubs the moment you pipe to `less` or a file. A real TTY still
# uses its own width; only the non-TTY default changes.
PIPE_WIDTH = 120


def record_svg(path: str | None) -> None:
    """Ask this run to keep a copy of its output, for `--svg`.

    Called from the main callback before any command runs. Rich decides at construction
    whether a console records, so this cannot be turned on later — which is why it is a
    module-level flag rather than an argument to `console()`.
    """
    global _svg_path, _console
    _svg_path = path
    # Drop any console built earlier in this process, so the next one is built with
    # recording set the way it was just asked for. Both directions matter: off to on so
    # `--svg` captures anything, and on to off so a recorder does not outlive its run.
    _console = None


def write_svg(title: str) -> str | None:
    """Write the recorded output, and say where. `None` when `--svg` was not given.

    Written whatever the outcome, including a failure: the reason to want an SVG of a
    terminal is usually that something went wrong in it, and an exporter that only fires
    on success would miss every case worth exporting.
    """
    if not _svg_path or _console is None:
        return None
    pathlib.Path(_svg_path).write_text(_console.export_svg(title=title))
    return _svg_path


_err_console: Console | None = None


def err_console() -> Console:
    """A console on stderr, for notices that must not land in stdout.

    Anything printed to stdout is part of the command's answer — under `--json` it has to
    parse, under a pipe it gets counted. A note about a side file written along the way is
    neither, so it goes where diagnostics go.
    """
    global _err_console
    if _err_console is None:
        _err_console = Console(theme=theme.RICH_THEME, stderr=True, highlight=False)
    return _err_console


def console(*, no_color: bool = False) -> Console:
    global _console
    if _console is None:
        import os
        import sys

        # COLUMNS wins over the pipe default, the same precedence ncurses uses: someone
        # who exported it is telling us how wide the output should be, and now that bars
        # size themselves from this number that instruction has to be honoured.
        width = None if sys.stdout.isatty() else int(os.environ.get("COLUMNS") or PIPE_WIDTH)
        _console = Console(
            theme=theme.RICH_THEME,
            no_color=no_color,
            highlight=False,
            soft_wrap=False,
            width=width,
            record=bool(_svg_path),
        )
    return _console


# Reserves for the trailing columns whose width nothing declares: a tag list and an
# inventory path are free text, so they are placed last and estimated rather than
# measured. Under-reserving costs a wrapped line; over-reserving costs a shorter bar.
RESERVE_TAGS = 22
RESERVE_PATH = 34


def _size_bars(spec: ObjectType, rows: list[dict], *, moref: bool, tags: bool,
               long: bool) -> int:
    """Give the bar columns whatever the fixed columns leave over.

    The TUI can ask Textual how wide a widget came out; a Rich table has no layout to
    interrogate, so the arithmetic happens here — once, where every column width is
    already known — rather than being guessed at by each cell.
    """
    from . import config, objects

    growers = [c for c in spec.columns if c.grow]
    if not growers:
        return objects.bar_cells()

    columns = len(spec.columns) + bool(moref) + bool(tags) + bool(long)
    # A fitted column renders as wide as its longest name, not as wide as it declares, so
    # measuring it here is what stops a long name from stealing cells from the bar.
    fixed = sum(objects.column_width(c, rows) if c.fit else c.width
                for c in spec.columns if not c.grow)
    reserved = (14 if moref else 0) + (RESERVE_TAGS if tags else 0) + (RESERVE_PATH if long else 0)
    spare = console().width - fixed - reserved - 2 * columns
    cells = theme.bar_cells(spare // len(growers) - objects.USAGE_SUFFIX, config.settings())
    objects.set_bar_cells(cells)
    return cells


def table(spec: ObjectType, rows: list[dict], *, long: bool = False, moref: bool = False,
          tags: bool = False) -> Table:
    """A list view for one object type."""
    from . import objects

    bar = _size_bars(spec, rows, moref=moref, tags=tags, long=long)
    grid = Table(
        box=None,
        show_edge=False,
        pad_edge=False,
        padding=(0, 1),
        header_style="table.header",
        show_header=True,
        expand=False,
    )
    if moref:
        grid.add_column("MOREF", width=14, no_wrap=True)
    for column in spec.columns:
        grid.add_column(
            column.header,
            width=(bar + objects.USAGE_SUFFIX if column.grow else
                   objects.column_width(column, rows) if column.fit else column.width),
            justify="right" if column.align == "right" else "left",
            no_wrap=True,
        )
    if tags:
        grid.add_column("TAGS", no_wrap=True, style="info")
    if long:
        grid.add_column("PATH", no_wrap=True, style="muted")

    for row in rows:
        cells: list[Any] = []
        if moref:
            cells.append(Text(row.get("moref", ""), style="muted"))
        for column in spec.columns:
            text = column.get(row)
            style = column.style(row) if column.style else None
            # A style may be a theme name or a literal hex (the usage gradient); Rich
            # accepts both, so nothing needs translating here.
            cells.append(Text(text, style=style or ""))
        if tags:
            cells.append(Text(row.get("_tags", ""), style="info"))
        if long:
            cells.append(row.get("path", ""))
        grid.add_row(*cells)
    return grid


def print_list(
    spec: ObjectType,
    rows: list[dict],
    *,
    long: bool = False,
    moref: bool = False,
    tags: bool = False,
    summary: str | None = None,
    as_json: bool = False,
) -> None:
    if as_json:
        print_json([json_row(spec, r) for r in rows])
        return

    out = console()
    out.print()
    out.print(Padding(table(spec, rows, long=long, moref=moref, tags=tags), (0, 0, 0, 2)))
    if summary:
        out.print(Padding(Text(summary, style="muted"), (1, 0, 1, 2)))
    else:
        out.print()


@contextlib.contextmanager
def working(message: str, *, quiet: bool = False):
    """A spinner for CLI work that takes a while and has nothing to count.

    ``rich.console.status`` is the same :class:`rich.spinner.Spinner` the TUI uses for its
    loading panes, so both surfaces show the same animation for the same idea. Transfers
    keep their progress bar — a bar is strictly better when there is a total to divide by;
    this is for the waits where there is not: reading an OVF descriptor over HTTP,
    resolving placement, waiting on a vCenter task.

    Silent under ``--json`` and ``--quiet``, because a status line writes to stdout and
    would land in the middle of a payload someone is piping into jq.
    """
    if quiet:
        yield
        return
    with console().status(f"[muted]{message}[/muted]", spinner="dots"):
        yield


def panel(title: str, subtitle: Any = "") -> Panel:
    """The rounded identity header used by every ``info`` command."""
    body = subtitle if isinstance(subtitle, Text) else Text(str(subtitle), style="muted")
    return Panel(
        body,
        title=Text(title, style="bold"),
        title_align="left",
        box=theme.ROUNDED_OUTLINE,
        border_style="line",
        padding=(0, 1),
        expand=True,
    )


def sections(blocks: list[tuple[str, list[tuple[str, Any]]]], *, width: int = 14) -> None:
    """Fixed-order labelled sections, the ``vm info`` shape.

    Uppercase cyan heading, then aligned ``label  value`` pairs. Values may be a Rich
    renderable, which is how usage bars and nested tables get in.
    """
    out = console()
    for heading, entries in blocks:
        if not entries:
            continue
        out.print(Padding(Text(heading, style="sect"), (1, 0, 0, 2)))
        for label, value in entries:
            if label == "":
                # Continuation line: keeps a multi-line value aligned under its label.
                out.print(Padding(_as_text(value), (0, 0, 0, 4 + width)))
                continue
            line = Text(f"{label:<{width}}", style="muted")
            line.append_text(_as_text(value))
            out.print(Padding(line, (0, 0, 0, 4)))
    out.print()


def _as_text(value: Any) -> Text:
    return value if isinstance(value, Text) else Text(str(value))


def kv(label: str, value: Any, style: str = "") -> tuple[str, Text]:
    return label, Text(str(value), style=style)


def json_row(spec: ObjectType, row: dict) -> dict:
    """The ``--json`` contract: identity always present, then one field per column.

    Both identifiers are always included so a script never has to choose at capture
    time — a moref is stable within one vCenter, a path is portable across them.
    """
    out: dict[str, Any] = {
        "name": row.get("name"),
        "type": spec.tag,
        "moref": row.get("moref"),
        "path": row.get("path"),
    }
    for column in spec.columns:
        key = column.header.lower().replace(" ", "_")
        if key not in out:
            out[key] = column.raw(row) if column.raw else column.get(row)
    if "_tags" in row:
        out["tags"] = row["_tags"].split() if row["_tags"] else []
    return out


def print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, default=str))


def print_error(exc, *, verbose: bool = False) -> None:
    """Errors state what failed, what we tried, and what to do next. The vSphere fault
    text goes on its own line because it is usually the useful part."""
    out = console()
    out.print()
    head = Text("  ✗ ", style="crit")
    head.append(exc.label, style="crit")
    head.append("  ")
    head.append(exc.message, style="ink")
    out.print(head)

    pad = " " * (len(exc.label) + 6)
    if exc.detail:
        for line in str(exc.detail).splitlines():
            out.print(Text(pad + line.strip(), style="crit" if not verbose else "muted"))

    near = getattr(exc, "near", None)
    if near:
        out.print(Text(pad + "did you mean: ", style="muted") + Text(", ".join(near), style="ink"))

    candidates = getattr(exc, "candidates", None)
    if candidates:
        for ref, path, extra in candidates:
            line = Text(pad)
            line.append(f"{ref:<12}", style="muted")
            line.append(f"{path:<44}", style="ink")
            line.append(extra, style="muted")
            out.print(line)

    if exc.hint:
        out.print(Text(pad + "fix: ", style="muted") + Text(exc.hint, style="head"))
    out.print(Text(f"{pad}exit {exc.exit_code}", style="muted"))
    out.print()
