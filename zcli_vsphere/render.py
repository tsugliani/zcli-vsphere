"""Rows to output: Rich tables and panels, or JSON.

One renderer for both output modes and both surfaces, so a column added to a descriptor
appears everywhere and formatting cannot drift between the CLI and the TUI.

The visual target is site/index.html: two-space gutters, muted uppercase headers, no
grid lines, a summary line under the table. Rich's defaults add a leading pad column and
heavier borders, so those are switched off explicitly rather than accepted.
"""

from __future__ import annotations

import contextlib
import json
import pathlib
import textwrap
from typing import Any

from rich.console import Console
from rich.padding import Padding
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import theme
from .objects import ObjectType

_console: Console | None = None

# Where to write this run's output as a picture (`--svg`) and as marked-up text
# (`--html`). Either one turns the recorder on; both come from the same replay, so a page
# showing one beside the other is showing one run twice, not two runs that agree.
_svg_path: str | None = None
_html_path: str | None = None

# What was printed this run, as the renderables themselves rather than as laid-out text,
# so `--svg` can draw them again into a recording console of the terminal's own width with
# the command line above them. (They were once re-flowed to the content's width instead;
# `_needed_width` says why they are not any more.)
_printed: list[tuple[tuple, dict]] = []
_no_color = False

# A picture narrower than this is harder to read than one with slack in it, and a one-line
# result would otherwise export as a sliver. A floor for an export from a terminal that
# narrow; the ordinary case is the terminal's own width — see `_needed_width`.
MIN_SVG_WIDTH = 46


# Rich falls back to 80 columns when stdout is not a terminal, which squeezes these
# tables into unreadable stubs the moment you pipe to `less` or a file. A real TTY still
# uses its own width; only the non-TTY default changes.
PIPE_WIDTH = 120


class _Console(Console):
    """A console that also keeps what it was asked to print, so `--svg` can re-render it.

    Only `print` is intercepted, which is everything this codebase draws with. Live
    displays — the status spinner, the transfer bars — go through their own machinery and
    so are absent from the export, which is the right outcome: a progress bar is a
    sequence of frames and a picture of one frame says nothing.
    """

    def print(self, *args, **kwargs):
        if _svg_path is not None or _html_path is not None:
            _printed.append((args, kwargs))
        return super().print(*args, **kwargs)


def record_svg(path: str | None, html: str | None = None) -> None:
    """Ask this run to keep what it prints, for `--svg` and `--html`.

    Called from the main callback before any command runs.
    """
    global _svg_path, _html_path, _console
    _svg_path = path
    _html_path = html
    _printed.clear()
    # Also drops any console built earlier in this process, so a second run in the same
    # process — which is what the tests are — measures its own terminal rather than the
    # one before it.
    _console = None


def _needed_width(probe: Console, command: str = "") -> int:
    """The width of the picture: the terminal the command ran in.

    It used to be the narrowest console that showed everything without wrapping it — the
    content's own width, measured — so a one-line answer exported as a sixty-column sliver
    and a wide table as a hundred-and-twenty-column sheet, and on a page that draws every
    picture to one width the sliver came out at twice the zoom of the sheet. Asked for, and
    decided against: the terminal window is the frame the reader compares pictures by, so a
    picture is the terminal, however little is written in it. The capture tool keeps that
    terminal between 120 and 160 columns, and a user's own `--svg` gets the terminal they
    ran it in — `COLUMNS` when there is no terminal, which is how the captures set it.
    """
    del command  # the command line is drawn inside the picture and no longer sizes it
    return max(MIN_SVG_WIDTH, probe.width)


def _svg_console(width: int) -> Console:
    """Somewhere to draw the export: same theme, chosen width, nothing on stdout."""
    import io

    return Console(theme=theme.RICH_THEME, no_color=_no_color, highlight=False,
                   soft_wrap=False, width=width, record=True, file=io.StringIO())


def _replay(command: str) -> Console:
    """Draw this run again, into a console of its own, and hand it back recorded.

    Shared by both exports so the picture and the text are two renderings of one replay
    rather than two runs that happen to agree.

    The command goes *inside* the output, on the line above what it printed, because that
    is what a terminal looks like and what makes a screenshot answer "what did you type".
    It used to be in the title bar only — along with the `--svg` flag that took the
    picture — and anybody reusing the image had to caption it themselves.
    """
    out = _svg_console(_needed_width(console(), command))
    # Roles, not the two dark-palette hexes this had baked in: `--svg --theme light`
    # kept a dark-theme prompt on a light picture, which is the exact thing
    # `theme.svg_theme()` below exists to prevent.
    out.print(Text("$ ", style=f"bold {theme.GREEN}") + Text(command, style=theme.INK))
    for args, kwargs in _printed:
        out.print(*args, **kwargs)
    return out


def write_html(command: str) -> str | None:
    """Write the run as marked-up text, and say where. `None` without `--html`.

    The same replay as the picture, exported as a `<pre>` block instead of an `<svg>`.
    Both exist because they are good at different things: a picture is exact — every glyph
    where the terminal put it, at any zoom — and a block of text can be selected, copied,
    searched by the browser's own find, read by a screen reader, and re-wrapped on a phone.
    A website that shows a command should offer the reader the one they need, and a
    website that hand-typed its examples instead — which this one did — eventually
    publishes a command that was never run.

    A fragment, not a document: one `<pre class="term">` with the colours inline, so it
    drops into a page that already has a stylesheet. `class` rather than inline colour for
    the background, so it matches the blocks written by hand beside it.
    """
    if not _html_path:
        return None

    out = _replay(command)
    body = out.export_html(
        inline_styles=True, code_format='<pre class="term">{code}</pre>')
    # Rich wraps the whole block in a `<code>` and pads it with a trailing newline; the
    # page's own `pre` styling handles both, and the extra element only gets in the way of
    # selecting the text.
    body = body.replace("<code>", "").replace("</code>", "").strip()
    # Rich writes `text-decoration-color` beside every colour, which is a third of the
    # bytes of a capture and says nothing: where a decoration is drawn at all it is drawn
    # in the text's own colour, which is what dropping this leaves it as.
    import re

    body = re.sub(r"text-decoration-color: #[0-9a-fA-F]{6}; ?", "", body)
    pathlib.Path(_html_path).write_text(body + "\n")
    return _html_path


def write_svg(command: str) -> str | None:
    """Write the run as a picture, and say where. `None` when `--svg` was not given.

    Written whatever the outcome, including a failure: the reason to want an SVG of a
    terminal is usually that something went wrong in it, and an exporter that only fires
    on success would miss every case worth exporting.

    Re-rendered rather than copied, into a recording console of the terminal's own width:
    the picture is the terminal the command ran in, with the command on the line above its
    output. It was once drawn into a console exactly as wide as the content, which made
    every picture a different size — see `_needed_width`.
    """
    if not _svg_path:
        return None

    out = _replay(command)
    # No title: the window bar is chrome — three dots and nothing else — because the
    # command is inside the terminal where it belongs, and a title repeating it is the
    # same line twice in one picture.
    #
    # And this app's own palette, not Rich's. An export used to come out on Rich's grey
    # with Rich's reds and greens, so a picture of a command sitting beside a picture of
    # the TUI read as two different programs — which is exactly what a tool arguing that
    # its two surfaces are one thing must not do.
    #
    # And bars as a terminal paints them: Rich leaves `█` and `░` to the font, which draws
    # a shade as a grid of dots and leaves a hairline between two full blocks, so every
    # usage bar came out stippled. See `block_cells`.
    #
    # And the icon font inside the picture: every object's icon is a Nerd Font codepoint
    # Fira Code does not have, so opened anywhere without one installed, a VM was a box.
    # See `svg_font`.
    from . import theme as _theme
    from .block_cells import paint
    from .svg_font import embed

    pathlib.Path(_svg_path).write_text(
        embed(paint(out.export_svg(title="", theme=_theme.svg_theme()))))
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
        # `_Console`, not a plain one: `--svg` and `--html` are pictures of what the
        # terminal showed, and a terminal shows both streams. A refusal printed to stderr
        # through an unrecorded console left the failing run — the run most worth
        # exporting — with a picture of everything except the reason it failed.
        _err_console = _Console(theme=theme.RICH_THEME, stderr=True, highlight=False)
    return _err_console


def forget_console() -> None:
    """Drop the cached console, so the next one is built with the palette in force.

    A `Console` keeps the Rich theme it was constructed with, which means a listing
    printed through one built before `--theme light` took effect is a listing in the other
    palette — half the row in one theme and half in the next, since the styles resolved
    per call would already have moved.
    """
    global _console, _err_console
    _console = None
    # Both of them: the error console holds a palette too, and one built before
    # `--theme light` keeps the dark one for the rest of the run.
    _err_console = None


def console(*, no_color: bool = False) -> Console:
    global _console, _no_color
    if _console is None:
        import os
        import sys

        _no_color = no_color
        # COLUMNS wins over the pipe default, the same precedence ncurses uses: someone
        # who exported it is telling us how wide the output should be, and now that bars
        # size themselves from this number that instruction has to be honoured.
        width = None if sys.stdout.isatty() else int(os.environ.get("COLUMNS") or PIPE_WIDTH)
        _console = _Console(
            theme=theme.RICH_THEME,
            no_color=no_color,
            highlight=False,
            soft_wrap=False,
            width=width,
        )
    return _console


# Reserves for the trailing columns whose width nothing declares: a tag list and an
# inventory path are free text, so they are placed last and estimated rather than
# measured. Under-reserving costs a wrapped line; over-reserving costs a shorter bar.
RESERVE_TAGS = 22
RESERVE_PATH = 34


def _env_width(rows: list[dict]) -> int:
    """As wide as the longest environment name, which is short and worth showing whole."""
    return max([len(r.get("_env", "")) for r in rows] + [len("ENV")])


def _moref_width(rows: list[dict]) -> int:
    """As wide as the longest moref, because morefs are not one length.

    This column was a hard fourteen, everywhere, on every terminal: `_text_widths` and
    `_size_bars` both budgeted `14` for it and `table` declared `width=14`. So
    `dvportgroup-11738` printed as `dvportgroup-1…` on a 200-column terminal with sixty
    cells to spare — and a cut moref is worse than no moref at all, because the whole
    value is an identifier you paste into the next command. Fourteen fits `network-11738`
    and `resgroup-v9401`; it does not fit a distributed portgroup on any vCenter that has
    been running a while.

    Measured, like `ENV` beside it and like every column in the spec. Morefs are short
    enough that measuring them costs nothing on a wide terminal and the elastic name
    column gives way on a narrow one.
    """
    return max([len(r.get("moref", "")) for r in rows] + [len("MOREF")])


def _text_widths(spec: ObjectType, rows: list[dict], *, moref: bool, tags: bool,
                 long: bool, envs: bool) -> dict[str, int]:
    """How wide each text column should actually be, given the terminal there is.

    Reported: `Debian GNU/Linux 10…` on a 200-column terminal with half the row empty.
    A column declares a width chosen for a narrow terminal, and everything longer than it
    was cut — the one thing a *listing* must not do, because the cut falls on exactly the
    values that distinguish one row from another.

    So a column that needs more than it declared is given what it needs, out of whatever
    the terminal has spare, longest deficit first. Nothing shrinks below its declared
    width, the bars take what is left afterwards, and on a narrow terminal this changes
    nothing at all.
    """
    from . import objects

    widths = {
        column.header: (objects.column_width(column, rows) if column.fit else column.width)
        for column in spec.columns if not column.grow
    }
    if not rows:
        return widths

    needed: dict[str, int] = {}
    for column in spec.columns:
        if column.grow:
            continue
        longest = max((len(str(column.get(row))) for row in rows), default=0)
        if longest > widths[column.header]:
            needed[column.header] = longest

    columns = len(spec.columns) + bool(moref) + bool(tags) + bool(long) + bool(envs)
    reserved = ((_moref_width(rows) if moref else 0) + (RESERVE_TAGS if tags else 0)
                + (RESERVE_PATH if long else 0) + (_env_width(rows) if envs else 0))
    # What a bar column needs at its narrowest, so widening the text never squeezes one
    # out of existence.
    floors = sum(theme.BAR_MIN + objects.USAGE_SUFFIX for c in spec.columns if c.grow)
    spare = (console().width - sum(widths.values()) - reserved - floors - 2 * columns)

    if spare > 0:
        for header, want in sorted(needed.items(), key=lambda pair: -pair[1]):
            if spare <= 0:
                break
            give = min(want - widths[header], spare)
            widths[header] += give
            spare -= give
        return widths

    # Over budget, which a fitted column can cause on its own: a 40-character VM name
    # sized to itself leaves `PWR` rendering as `● …`. The elastic column gives the space
    # back — down to its declared width and no further — rather than every fixed column
    # around it losing a cell each.
    elastic = sorted((c for c in spec.columns if c.fit and not c.grow),
                     key=lambda c: -widths[c.header])
    for column in elastic:
        if spare >= 0:
            break
        take = min(widths[column.header] - column.width, -spare)
        if take <= 0:
            continue
        widths[column.header] -= take
        spare += take
    return widths


def _size_bars(spec: ObjectType, rows: list[dict], *, moref: bool, tags: bool,
               long: bool, envs: bool = False, widths: dict[str, int] | None = None) -> int:
    """Give the bar columns whatever the fixed columns leave over.

    The TUI can ask Textual how wide a widget came out; a Rich table has no layout to
    interrogate, so the arithmetic happens here — once, where every column width is
    already known — rather than being guessed at by each cell.
    """
    from . import config, objects

    growers = [c for c in spec.columns if c.grow]
    if not growers:
        return objects.bar_cells()

    columns = len(spec.columns) + bool(moref) + bool(tags) + bool(long) + bool(envs)
    # A fitted column renders as wide as its longest name, not as wide as it declares, so
    # measuring it here is what stops a long name from stealing cells from the bar — and
    # `widths` carries the same for a column that was widened to stop it truncating.
    fixed = sum((widths or {}).get(c.header,
                                   objects.column_width(c, rows) if c.fit else c.width)
                for c in spec.columns if not c.grow)
    reserved = ((_moref_width(rows) if moref else 0) + (RESERVE_TAGS if tags else 0)
                + (RESERVE_PATH if long else 0) + (_env_width(rows) if envs else 0))
    spare = console().width - fixed - reserved - 2 * columns
    cells = theme.bar_cells(spare // len(growers) - objects.USAGE_SUFFIX, config.settings())
    objects.set_bar_cells(cells)
    return cells


# Under this a column has nothing worth taking: `TLS` holds `verify`, `VERSION` holds
# `8.0.3.0`, and shaving either one buys two characters somewhere else at the cost of a
# value nobody can read.
SMALL_COLUMN = 12


class _Grid(Table):
    """A table whose declared column widths are floors rather than ceilings.

    Every hand-built listing in this tool declared `width=24` on a column and got a hard
    truncation: `administrator@timetest.zpod…` on a 200-column terminal with sixty cells
    of empty space to its right. The widths were chosen against a 100-column terminal
    years of features ago, and a value cut short is exactly the value that tells one row
    from another — which is why `env list` was reported the same way the object listings
    were.

    A width given here becomes `min_width`: the column never gets narrower than the
    layout it was designed for, and takes what it needs when the terminal has it. Rich
    still trims to fit a terminal that genuinely cannot hold the row, which is what the
    ellipsis is for.
    """

    def _calculate_column_widths(self, console, options):
        """Let the floors go, widest first, when the terminal cannot hold them.

        A floor that does not fit is not a floor, it is a row wider than the screen — and
        Rich answers that by cutting whole columns off the right-hand edge, which is how
        `LAST OK` came to read `23d ag`. Widest first because that is where the room is:
        `TLS` holds seven characters and giving it up buys nothing, while `USER` holds
        thirty-one.

        Rich's own answer is the measure of whether it fits, asked again after each floor
        is released, because a column's *content* can overrun a layout its floors leave
        room for. At most one pass per column.
        """
        floors = [column.min_width for column in self.columns]
        extra = self._extra_width
        try:
            while True:
                widths = super()._calculate_column_widths(console, options)
                if sum(widths) + extra <= options.max_width:
                    return widths
                # A column with room to give: below a dozen cells there is nothing to
                # take, and taking it turns `verify` into `ve…` to buy two characters of
                # hostname.
                roomy = [column for column in self.columns
                         if (column.min_width or 0) > SMALL_COLUMN]
                if roomy:
                    max(roomy, key=lambda column: column.min_width).min_width = None
                    continue
                if not any(column.min_width for column in self.columns):
                    # Nothing left to release: this terminal cannot hold the row, and
                    # Rich's proportional squeeze — every column narrower, none missing —
                    # is a better answer than cutting the last two off the edge.
                    return widths
                for column in self.columns:
                    column.min_width = None
        finally:
            for column, floor in zip(self.columns, floors, strict=False):
                column.min_width = floor

    def add_column(self, *args, width=None, **kwargs):
        # A column that names its own overflow has made a layout decision — the index
        # preamble folds a paragraph to a measured width, and a paragraph that grows to
        # its natural width is one long line. There, a width is still a width.
        if "overflow" in kwargs:
            return super().add_column(*args, width=width, **kwargs)
        if width is not None:
            kwargs.setdefault("min_width", width)
        kwargs.setdefault("overflow", "ellipsis")
        kwargs.setdefault("no_wrap", True)
        return super().add_column(*args, **kwargs)


def grid(**kwargs) -> Table:
    """A borderless table in the house style: no box, no edge, muted headers.

    Eleven of these were written out longhand with the same six arguments, which is how
    they came to drift — and how a column width chosen for one of them ended up copied
    into the next. Built here so the drift has one place to be fixed.
    """
    options = {"box": None, "show_edge": False, "pad_edge": False, "padding": (0, 1),
               "header_style": "table.header"}
    options.update(kwargs)
    return _Grid(**options)


def table(spec: ObjectType, rows: list[dict], *, long: bool = False, moref: bool = False,
          tags: bool = False, envs: bool = False) -> Table:
    """A list view for one object type.

    A `None` in `rows` is a blank line. For the listings that group — `cluster list --tree`
    puts a tree of hosts under each cluster — a run of rows with nothing between them reads
    as one block, and two clusters of the same name in one vCenter is a real arrangement
    with nothing to tell the two trees apart. Blank rows are not measured and not counted;
    they are one line of nothing, in the middle of the table rather than between tables.
    """
    from . import objects

    data = [row for row in rows if row is not None]
    widths = _text_widths(spec, data, moref=moref, tags=tags, long=long, envs=envs)
    bar = _size_bars(spec, data, moref=moref, tags=tags, long=long, envs=envs,
                     widths=widths)
    grid = Table(
        box=None,
        show_edge=False,
        pad_edge=False,
        padding=(0, 1),
        header_style="table.header",
        show_header=True,
        expand=False,
    )
    if envs:
        # First, because it is the thing that makes two identically named objects
        # different, and reading it after the name is reading it too late.
        # Amber, the way an environment is drawn everywhere else: `env list` marks the
        # default one in it, `-e` is the flag that sets it, and the palette's own word for
        # amber is *values you set*. It was `info` here and amber there, which is two
        # answers to what colour a vCenter is.
        grid.add_column("ENV", width=_env_width(data), no_wrap=True, style=theme.ENV)
    if moref:
        grid.add_column("MOREF", width=_moref_width(data), no_wrap=True)
    for column in spec.columns:
        grid.add_column(
            column.header,
            width=(bar + objects.USAGE_SUFFIX if column.grow
                   else widths[column.header]),
            justify="right" if column.align == "right" else "left",
            no_wrap=True,
        )
    if tags:
        grid.add_column("TAGS", no_wrap=True, style="info")
    if long:
        grid.add_column("PATH", no_wrap=True, style="muted")

    for row in rows:
        if row is None:
            grid.add_row()
            continue
        cells: list[Any] = []
        if envs:
            cells.append(Text(row.get("_env", ""), style=theme.ENV))
        if moref:
            cells.append(Text(row.get("moref", ""), style=theme.MOREF))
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
    envs: bool = False,
    summary: str | None = None,
    as_json: bool = False,
) -> None:
    if as_json:
        print_json([json_row(spec, r) for r in rows])
        return

    out = console()
    out.print()
    out.print(Padding(table(spec, rows, long=long, moref=moref, tags=tags, envs=envs),
                      (0, 0, 0, 2)))
    if summary:
        # The type's own marker, once, in front of the count. Every row of a `vm list` is
        # a VM, so a marker per row would be fifteen copies of one glyph; the line that
        # says what they are is where it belongs, and it reads the same as the mixed
        # listings — `ls`, `find`, `related` — which mark each row because each row differs.
        from . import objects as _objects

        line = _objects.marker(spec.tag)
        line.append(summary, style="muted")
        out.print(Padding(line, (1, 0, 1, 2)))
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

    **Yields a callable that rewrites the line.** For the work that turned out to have a
    total after all: `vm guest set-all` is one round trip per key — the API has no batch
    write — so two hundred keys is eighteen seconds against a lab, and a spinner that says
    `writing 200 entries` for all of it cannot be told from one that has hung. The caller
    counts; this only redraws. Existing callers ignore the value and are unchanged.
    """
    if quiet:
        yield lambda _text: None
        return
    with console().status(f"[muted]{message}[/muted]", spinner="dots") as status:
        yield lambda text: status.update(f"[muted]{text}[/muted]")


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


def shield_panel(name: str, *, moref: str = "", env: str = "", body: list | None = None,
                 title: str = "PROTECTED") -> Panel:
    """The protected-object signature — one Rich Panel, shield glyph and border in the
    reserved `SHIELD` colour. Used for `protected add` and for a guardrail refusal alike, so
    the guard you meet is the guard you set. See design/cli.md §zcli_shield.
    """
    head = Text(f"{theme.SHIELD_GLYPH}  ", style=theme.SHIELD)
    head.append(title, style=f"bold {theme.SHIELD}")

    ident = Text()
    ident.append(name, style=f"bold {theme.SHIELD}")
    for extra, role in ((moref, theme.MOREF), (env, theme.ENV)):
        if extra:
            ident.append("   ·   ", style="muted")
            ident.append(extra, style=role)

    lines: list[Any] = [ident, Text()]
    lines.extend(body or [])
    content = Text()
    for index, line in enumerate(lines):
        if index:
            content.append("\n")
        content.append_text(line if isinstance(line, Text) else Text(str(line)))

    return Panel(
        content,
        title=head,
        title_align="left",
        box=theme.ROUNDED_OUTLINE,
        border_style=theme.SHIELD,
        padding=(1, 3),
        expand=False,
    )


def sections(blocks: list[tuple[str, list[tuple[str, Any]]]], *, width: int = 14) -> None:
    """Fixed-order labelled sections, the ``vm info`` shape.

    Uppercase cyan heading, then aligned ``label  value`` pairs. Values may be a Rich
    renderable, which is how usage bars and nested tables get in.

    The label column is the given width or the longest label, whichever is wider: fourteen
    was chosen when every label was one word, and `migration threshold` ran straight into
    its value. Capped, because one long label should not indent every other line on the
    page past reading.
    """
    labels = [label.cell_len if isinstance(label, Text) else len(str(label))
              for _heading, entries in blocks for label, *_ in entries if label]
    width = min(max([width, *(size + 2 for size in labels)]), 26)
    out = console()
    for heading, entries in blocks:
        if not entries:
            continue
        out.print(Padding(Text(heading, style="sect"), (1, 0, 0, 2)))
        for label, value in entries:
            if label is None:
                # No label at all: the line carries its own identifier and wants the
                # width. A storage device line is 110 cells before the label column is
                # even considered.
                out.print(Padding(_as_text(value), (0, 0, 0, 4)))
                continue
            if label == "":
                # Continuation line: keeps a multi-line value aligned under its label.
                out.print(Padding(_as_text(value), (0, 0, 0, 4 + width)))
                continue
            if isinstance(label, Text):
                # A label that carries a colour of its own — the HA mark beside a host's
                # name is the one that needed this. Padded rather than formatted: `:<14`
                # on a `Text` measures its repr, which is forty characters of nothing.
                line = label.copy()
                line.pad_right(max(0, width - label.cell_len))
            else:
                line = Text(f"{label:<{width}}", style="muted")
            line.append_text(_as_text(value))
            out.print(Padding(line, (0, 0, 0, 4)))
    out.print()


def tree_prefixes(depths, indent: str = "", *, forest: bool = False) -> list[str]:
    """The `├─`/`└─`/`│  ` prefix for each row of a depth-first walk.

    `forest=True` treats the depth-0 rows as **independent roots**, not siblings of one
    tree: a child never draws a `│` to continue a root's line past it. That is what a grouped
    *list* is — several switches, each with its portgroups; several clusters, each with its
    hosts — drawn one under the next with a blank line between, where a bar bridging that gap
    on a nesting one level deep read as a second tree laid over the first (`│  └─`). Deeper
    levels still branch normally, because within one root its children *are* a tree. A genuine
    single tree — `vm snapshot tree`, `ls --tree` — leaves this off.

    Three listings drew a tree and each computed its own stems: `index list` for one
    level, `vm snapshot tree` for arbitrary depth, `env version` for two with the stems
    written out as string literals. Only the snapshot one was right about ancestors, and
    the same alignment bug — see `tree_column` — was found and fixed independently in two
    of them.

    Given the depth of each row, in the order they are drawn:

    * a row is the **last** of its parent when no row at its own depth follows before a
      shallower one does;
    * the bars above it are its **ancestors that are not last** — indexed by depth, not by
      position. Reading the root's flag instead drew a branch as a straight line, which is
      the one thing this drawing exists to show.
    """
    depths = list(depths)
    last_at: list[bool] = []
    out: list[str] = []
    for index, depth in enumerate(depths):
        last = True
        for other in depths[index + 1:]:
            if other < depth:
                break
            if other == depth:
                last = False
                break
        del last_at[depth:]
        last_at.append(last)
        bars = "".join("   " if (forest and level == 0) or last_at[level] else "│  "
                       for level in range(depth))
        out.append(f"{indent}{bars}" + ("└─ " if last else "├─ "))
    return out


def tree_column(prefixes, names, *, minimum: int = 0, maximum: int | None = None) -> int:
    """How wide the first column must be for everything after it to line up.

    The prefix and the name share one column. Sizing that column on the *names* alone —
    which is the obvious thing to do, and what two of the three tree drawers did — makes
    every column after it step three cells right per level: a date you cannot read down.
    Measured on prefix-plus-name, once, here.
    """
    width = max((len(prefix) + len(name) for prefix, name
                 in zip(prefixes, names, strict=True)), default=minimum)
    width = max(width, minimum)
    return min(width, maximum) if maximum is not None else width


def pad_column(values, *, minimum: int = 0, gutter: int = 2) -> int:
    """How wide a hand-drawn column must be to hold every value whole, plus a gutter.

    The counterpart to `tree_column` for the listings that are not trees, and the answer
    to the fault this codebase keeps rewriting: a column padded to a number somebody
    picked, and every value cut to that number so the columns after it still line up.
    `{name:<32.31}` was written in four commands, `[:29]` in four more, and each of them
    chose a different number for the same kind of value.

    A column measured over its own rows cannot cut, costs the same line of code, and lines
    up better — the padding was only ever there to keep the aside beside it readable, and
    that works whatever the widest value turns out to be.

    `minimum` keeps the layout the column was designed for when every value is short, so a
    listing of four-character names does not collapse into a stripe down the left edge.
    """
    return max([minimum, *(len(str(value)) + gutter for value in values)])


# The columns of a step line. Named rather than repeated in five files, which is how they
# came to be five different numbers: 30, 34, 38, 38 and 44 cells for the same column, so
# the same operation reported by two commands lined its asides up differently.
STEP_LABEL = 10
STEP_TEXT = 38


def step(out, label: str, text: str, note: str = "", *, warn: bool = False) -> None:
    """One line of a multi-step operation: what was done, to what, and an aside.

    Five copies of this existed — `_ok` in sync and vapp, `_step` in template, ops and
    keys — with the columns above disagreeing and two of them carrying a bug the fifth's
    docstring described:

    * **the padding is a minimum and not a maximum.** `{text:<44}` alone put a
      90-character path straight against its own aside and printed `…/vcsa.png7 KB`. A
      path is exactly the value most likely to be long, and the aside beside it is the one
      worth reading;
    * **and one of them truncated outright** — `{text:<38.38}` in the vApp commands, which
      is the fault this project has now fixed three times in other columns.

    The mark follows the meaning: a warning line gets the warning glyph rather than a green
    tick painted orange, which is what four of the five drew.
    """
    line = Text("   ")
    line.append(theme.WARN if warn else theme.OK, style="warn" if warn else "ok")
    line.append(" ")
    line.append(f"{label:<{STEP_LABEL}}", style="head")
    line.append(f"{text:<{STEP_TEXT}}" if len(text) < STEP_TEXT else f"{text}  ",
                style="ink")
    line.append(note, style="warn" if warn else "muted")
    out.print(line)


def _as_text(value: Any) -> Text:
    return value if isinstance(value, Text) else Text(str(value))


def kv(label: str, value: Any, style: str = "") -> tuple[str, Text]:
    """One label/value row for a detail page.

    A `Text` passes through with its styling intact rather than being stringified — which
    is what used to happen, and it is how the guest filesystem bars came to be drawn in no
    colour at all: they were built as coloured `Text`, handed to this, and flattened to
    their characters on the way past. Anything else is rendered as it prints.
    """
    if isinstance(value, Text):
        if style:
            value = value.copy()
            value.stylize(style)
        return label, value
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
        # The payload key tracks the vSphere property and its unit where a column declares
        # one (`capacity_bytes` off a CAPACITY column); otherwise the header, lowercased.
        key = column.json_key or column.header.lower().replace(" ", "_")
        if key not in out:
            out[key] = column.raw(row) if column.raw else column.get(row)
    if "_tags" in row:
        out["tags"] = row["_tags"].split() if row["_tags"] else []
    if "_env" in row:
        # Only when a run spans several: a moref is unique within one vCenter and not
        # across them, so a payload merged from four of them needs this to stay usable.
        out["env"] = row["_env"]
    return out


def print_json(payload: Any) -> None:
    print(json.dumps(payload, indent=2, default=str))


def print_error(exc, *, verbose: bool = False) -> None:
    """Errors state what failed, what we tried, and what to do next. The vSphere fault
    text goes on its own line because it is usually the useful part.

    On **stderr**, like every other diagnostic. It went to stdout for a long time, which
    meant `2>/dev/null` did not hide it and — worse — a failure under `--json` landed in
    the document a script was about to parse. `err_console`'s own docstring has stated the
    rule since it was written; this was the one printer that did not follow it.
    """
    out = err_console()

    # A guardrail refusal is a different, louder class than a runtime fault — the shield
    # panel, not the flat red line. Exit code and stderr are unchanged. See design/cli.md §zcli_shield.
    from .errors import Protected
    if isinstance(exc, Protected):
        refused = Text("  ✗ Refused   ", style="crit")
        refused.append(exc.verb, style="crit")
        body: list[Any] = [refused, Text(f"    {exc.reason}", style="muted")]
        if exc.lift:
            lift = Text("  Lift it     ", style="muted")
            lift.append(exc.lift, style="head")
            body.extend([Text(), lift])
        elif exc.guidance:
            advice = Text("  Instead     ", style="muted")
            advice.append(exc.guidance, style="head")
            body.extend([Text(), advice])
        out.print()
        out.print(shield_panel(exc.name, moref=exc.moref, env=exc.env, body=body))
        out.print()
        return

    out.print()
    # The whole first line is red, glyph, label and message alike. It used to stop at the
    # label — the message was `ink`, the colour of ordinary text — on the reasoning that the
    # glyph and the label already carry the state. They do, and the line still did not read
    # as a failure: what somebody scans for is the *sentence*, and it looked like output.
    head = Text("  ✗ ", style="crit")
    head.append(exc.label, style="crit")
    head.append("  ")
    head.append(exc.message, style="crit")
    out.print(head)

    pad = " " * (len(exc.label) + 6)
    if exc.detail:
        # Wrapped to the terminal *inside* the pad. Rich wraps a long line at the console
        # width and starts the continuation in column zero, which put half a sentence
        # against the left edge under a message indented eleven cells.
        room = max(24, console().width - len(pad) - 1)
        for line in str(exc.detail).splitlines():
            for piece in textwrap.wrap(line.strip(), width=room) or [""]:
                out.print(Text(pad + piece, style="crit" if not verbose else "muted"))

    near = getattr(exc, "near", None)
    if near:
        out.print(Text(pad + "did you mean: ", style="muted") + Text(", ".join(near), style="ink"))

    candidates = getattr(exc, "candidates", None)
    if candidates:
        # Both columns measured. This block is printed when a name matched several objects,
        # so it is read by comparing the *paths* — and a path longer than forty-four cells
        # ran into the power state beside it, on the one screen whose whole job is telling
        # four similar objects apart.
        ref_col = pad_column([ref for ref, *_ in candidates], minimum=12)
        path_col = pad_column([path for _r, path, *_ in candidates], minimum=44)
        for ref, path, extra in candidates:
            line = Text(pad)
            line.append(f"{ref:<{ref_col}}", style="muted")
            line.append(f"{path:<{path_col}}", style="ink")
            line.append(extra, style="muted")
            out.print(line)

    if exc.hint:
        out.print(Text(pad + "fix: ", style="muted") + Text(exc.hint, style="head"))
    out.print(Text(f"{pad}exit {exc.exit_code}", style="muted"))
    out.print()
