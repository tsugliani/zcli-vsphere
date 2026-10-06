"""The Search view: every object in the vCenter, as one table you can shape.

Ctrl+K answers "take me to that thing". This answers the other question — "show me all of
them, like this" — which needs three controls Ctrl+K deliberately does not have: which
types are in the table, which fields are columns, and what it is sorted by.

Filtering is always on, as in Ctrl+K, so the pane is useful before you have touched any of
those controls. That costs every plain letter, which is why the three controls sit behind
one key rather than three: `Ctrl+F` opens a pane where all of them are, together with the
rule that ties them — fields belong to a type, so choosing them is only offered once a
type filter is applied, and the row says as much rather than the key doing nothing.
"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import DataTable, Input, Static

from .. import fields as field_table
from .. import inventory, objects, theme
from ..objects import PALETTE_ORDER, TYPES, plural
from ..vsphere import env_of
from .resilient import guarded
from .widgets import (
    VIEW_BAR,
    HeaderBar,
    IdLine,
    KeyHints,
    PaneBar,
    RowActions,
    ViewBar,
    pane_hints,
    pane_title,
    type_marker,
)

# What the type row offers, in the order the palette groups objects — the same order for
# the same reason: it goes from what you look for most to what you look for least.
TYPE_ORDER = (*PALETTE_ORDER, *[t for t in TYPES if t not in PALETTE_ORDER])


class OptionPicker(ModalScreen[list[str] | None]):
    """One or several values from a plain list.

    Not ChildPicker: that one is about inventory rows and shows a path and a power state
    for each. These are settings, and they have no filter box — which is what lets Space
    toggle and the letters stay free.
    """

    BINDINGS = [
        Binding("escape,q,left", "close", "close", show=False),
        Binding("down,j", "next", "next", show=False),
        Binding("up,k", "prev", "previous", show=False),
        Binding("space", "toggle", "toggle", show=False),
        Binding("enter", "confirm", "confirm", show=False),
    ]

    def __init__(self, title: str, items: list[tuple[str, str]], chosen: list[str],
                 *, multi: bool = False, note: str = ""):
        super().__init__()
        self.title_text = title
        self.items = items
        self.chosen = list(chosen)
        self.multi = multi
        self.note = note
        self.cursor = max(0, next((i for i, (key, _l) in enumerate(items)
                                   if key in self.chosen), 0))

    def compose(self) -> ComposeResult:
        with Vertical(id="optpick", classes="pane-modal"):
            yield PaneBar(pane_title(self.title_text), classes="pane-title")
            body = VerticalScroll(Static(id="optpick-list"), classes="pane-body")
            body.can_focus = False
            yield body
            yield PaneBar(id="optpick-hints", classes="pane-hints")

    def on_mount(self) -> None:
        self.query_one("#optpick-list", Static).styles.height = "auto"
        self._paint()

    def _paint(self) -> None:
        out = Text()
        if self.note:
            out.append(f" {self.note}\n\n", style=theme.MUTED)
        for index, (key, label) in enumerate(self.items):
            here = index == self.cursor
            marked = key in self.chosen
            out.append(f" {theme.CURSOR if here else ' '} ", style=theme.AMBER)
            if self.multi:
                out.append("[", style=theme.MUTED)
                out.append(theme.CHECK if marked else " ",
                           style=theme.AMBER if marked else theme.MUTED)
                out.append("] ", style=theme.MUTED)
            else:
                # One of several: round brackets, as `zcli_radio` draws them. It was a `✓`,
                # which is the mark for *this happened and it went well*, on a choice.
                out.append("(", style=theme.MUTED)
                out.append("o" if marked else " ", style=theme.AMBER if marked else theme.MUTED)
                out.append(") ", style=theme.MUTED)
            out.append(f"{label}\n", style=theme.INK if here or marked else theme.MUTED)
        self.query_one("#optpick-list", Static).update(out)
        self._scroll_to_cursor()

        hints = ([("space", "toggle"), ("enter", "apply"), ("esc", "cancel")] if self.multi
                 else [("enter", "choose"), ("esc", "cancel")])
        self.query_one("#optpick-hints", Static).update(pane_hints(*hints))

    def _scroll_to_cursor(self) -> None:
        """A field list runs to thirty rows on a host; the cursor has to stay visible."""
        body = self.query_one(VerticalScroll)
        line = self.cursor + (2 if self.note else 0)
        height = body.size.height or 10
        top = body.scroll_offset.y
        if line < top:
            body.scroll_to(y=line, animate=False)
        elif line >= top + height:
            body.scroll_to(y=line - height + 1, animate=False)

    def action_next(self) -> None:
        self.cursor = min(self.cursor + 1, len(self.items) - 1)
        self._paint()

    def action_prev(self) -> None:
        self.cursor = max(self.cursor - 1, 0)
        self._paint()

    def action_toggle(self) -> None:
        if not self.multi:
            return
        key = self.items[self.cursor][0]
        if key in self.chosen:
            # Never all the way to nothing: a table with no columns is not a view of
            # anything, and there would be no way back to one.
            if len(self.chosen) > 1:
                self.chosen.remove(key)
        else:
            self.chosen.append(key)
        self._paint()

    def action_confirm(self) -> None:
        if self.multi:
            # In the order they are offered, not the order they were ticked: a table whose
            # columns move about between edits is one you have to re-read each time.
            order = [key for key, _l in self.items]
            self.dismiss(sorted(self.chosen, key=order.index))
            return
        self.dismiss([self.items[self.cursor][0]])

    def action_close(self) -> None:
        self.dismiss(None)

    def on_click(self, event) -> None:
        if event.chain >= 2:
            self.action_confirm()


class OptionsScreen(ModalScreen[dict | None]):
    """Type, fields and sort — the three things this view is shaped by, in one pane."""

    BINDINGS = [
        Binding("escape,q,left", "close", "close", show=False),
        Binding("down,j", "next", "next", show=False),
        Binding("up,k", "prev", "previous", show=False),
        Binding("enter,right", "edit", "change", show=False),
    ]

    def __init__(self, screen: SearchScreen):
        super().__init__()
        self.search = screen
        self.cursor = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="searchopts", classes="pane-modal"):
            yield PaneBar(pane_title("Advanced Search · view options"), classes="pane-title")
            yield Static(id="searchopts-list", classes="pane-body")
            yield PaneBar(id="searchopts-hints", classes="pane-hints")

    def on_mount(self) -> None:
        self._paint()

    def _rows(self) -> list[tuple[str, str, str]]:
        """``(label, value, why it is unavailable)`` for each setting."""
        search = self.search
        tag = search.tag_filter
        spec = TYPES.get(tag)
        arrow = "↓" if search.sort_desc else "↑"
        return [
            ("scope", "every environment" if search.scope != "here"
                      else "this environment only", ""),
            ("type", spec.title if spec else "all objects", ""),
            ("fields",
             ", ".join(field_table.heading(tag, k) for k in search.field_keys),
             "" if tag else "choose a type first — fields belong to a type"),
            ("sort", f"{field_table.heading(tag, search.sort_key)} {arrow}", ""),
        ]

    def _paint(self) -> None:
        out = Text("\n")
        for index, (label, value, blocked) in enumerate(self._rows()):
            here = index == self.cursor
            out.append(f" {theme.CURSOR if here else ' '} ", style=theme.AMBER)
            out.append(f"{label:<8}", style=theme.INK if here else theme.MUTED)
            out.append(f"{value}\n", style=theme.AMBER if here else theme.INK)
            # Why a row cannot be changed goes under it, not beside it: the same shape as
            # the actions pane, where an unavailable action says what it needs.
            if blocked:
                out.append(f"           {blocked}\n", style=theme.MUTED)
        self.query_one("#searchopts-list", Static).update(out)
        self.query_one("#searchopts-hints", Static).update(
            pane_hints(("↑↓", "move"), ("enter", "change"), ("esc", "close"))
        )

    def action_next(self) -> None:
        self.cursor = min(self.cursor + 1, 3)
        self._paint()

    def action_prev(self) -> None:
        self.cursor = max(self.cursor - 1, 0)
        self._paint()

    def action_close(self) -> None:
        self.dismiss(None)

    def action_edit(self) -> None:
        {0: self._edit_scope, 1: self._edit_type, 2: self._edit_fields,
         3: self._edit_sort}[self.cursor]()

    def _edit_scope(self) -> None:
        items = [("all", "every environment   the others from their cached indexes"),
                 ("here", "this environment only   live, and every field available")]

        def chosen(result: list[str] | None) -> None:
            if result:
                self.search.set_scope(result[0])
                self._paint()

        self.app.push_screen(OptionPicker("Scope", items, [self.search.scope]), chosen)

    def _edit_type(self) -> None:
        counts = self.search.counts()
        icons = self.app.settings.icons
        items = [("", f"    all objects   {sum(counts.values())}")]
        items += [(tag, f"{type_marker(tag, icons).plain}{TYPES[tag].title}"
                        f"   {counts.get(tag, 0)}")
                  for tag in TYPE_ORDER if counts.get(tag)]

        def chosen(result: list[str] | None) -> None:
            if result is None:
                return
            self.search.set_type(result[0])
            self._paint()

        self.app.push_screen(OptionPicker("Type", items, [self.search.tag_filter]), chosen)

    def _edit_fields(self) -> None:
        tag = self.search.tag_filter
        if not tag:
            self.notify("choose a type first — fields belong to a type", severity="warning")
            return
        items = field_table.available(tag, self.search.rows)

        def chosen(result: list[str] | None) -> None:
            if result:
                self.search.set_fields(result)
                self._paint()

        self.app.push_screen(
            OptionPicker("Fields", items, self.search.field_keys, multi=True,
                         note=f"columns for {TYPES[tag].title.lower()}"),
            chosen,
        )

    def _edit_sort(self) -> None:
        tag = self.search.tag_filter
        items = [(key, field_table.heading(tag, key)) for key in self.search.field_keys]

        def chosen(result: list[str] | None) -> None:
            if result:
                self.search.set_sort(result[0])
                self._paint()

        self.app.push_screen(
            OptionPicker("Sort by", items, [self.search.sort_key],
                         note="choosing the current column reverses it"),
            chosen,
        )


class SearchScreen(RowActions, Screen):
    """Every object, filtered live, in columns you choose."""

    view_name = "search"

    BINDINGS = [
        Binding("tab", "app.next_view", "next view", show=False),
        Binding("shift+tab", "app.previous_view", "previous view", show=False),
        # Every plain letter goes into the filter, and Input claims most of the control
        # keys as well, which is why all three controls sit
        # behind one key rather than one key each. That key is a function key: Ctrl+F now
        # means find on every screen that has a filter box to focus, and this screen's
        # filter is always focused, so it is the one screen where the key would have to
        # mean something else. F9 joins F10 settings and F12 logs — the panes that
        # configure what you are looking at rather than acting on it.
        Binding("f9", "options", "view options", show=False),
        Binding("ctrl+y", "identifiers", "identifiers", show=False),
        Binding("escape", "leave", "back", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        Binding("pagedown", "page_down", "page down", show=False),
        Binding("pageup", "page_up", "page up", show=False),
    ]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.tag_filter = ""
        # "all" or "here". All, because a shaped question is rarely about one vCenter and
        # the other environments cost a file read rather than a login.
        self.scope = "all"
        self._unindexed: list[str] = []
        self.field_keys = field_table.default_keys("")
        self.sort_key = "name"
        self.sort_desc = False
        # Not `self.query`: that is Screen.query, the DOM lookup.
        self.filter_text = ""
        self.rows: list[dict] = []
        self._total = 0
        # Set once `_load`'s worker has warmed the cache. Typing, sorting or narrowing
        # the type before then just updates state — `reload` before this is true would be
        # the same round trip on the UI thread this screen exists to avoid, and `_populate`
        # reads that state back the moment the first fetch lands.
        self._loaded = False

    # ── layout ───────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        yield HeaderBar(self.app.session, id="header")
        yield ViewBar(list(VIEW_BAR), self.view_name, id="viewbar")
        with Vertical(id="body"):
            pane = Vertical(classes="pane", id="searchpane")
            pane.border_title = pane_title("Advanced Search ")
            with pane:
                yield Input(placeholder="filter…  (or vm: h: ds: to scope)", id="searchbox")
                yield DataTable(id="rows", cursor_type="row", zebra_stripes=False)
            yield Static(id="summary")
        yield IdLine(id="idline")
        yield KeyHints(self._hints(), id="hints")

    def _hints(self) -> list[tuple[str, str]]:
        return [
            ("type", "filter"),
            ("F9", "type · fields · sort"),
            ("enter", "open"),
            ("^Y", "identifiers"),
            ("tab", "next view"),
            ("?", "help"),
        ]

    def on_mount(self) -> None:
        self.query_one("#searchbox", Input).focus()
        self.query_one("#rows", DataTable).loading = True
        self._load()

    def on_show(self) -> None:
        # Advanced Search reads every type, so every change is potentially its change —
        # and it can be the screen a reader lands on directly, with no tree ever mounted.
        self.app.watch_inventory()

    def on_inventory_changed(self, event) -> None:
        """Run the query again. Search reads across every type, so any change may move a
        row here — which is why this one does not filter on the tag the way a lens does."""
        self._load()

    @work(thread=True, exclusive=True, group="search")
    @guarded
    def _load(self) -> None:
        """Off the UI thread: the first read across every type — and, by default, every
        other environment's index — is a round trip. `_source` only warms the cache here;
        `reload`, back on the UI thread, does the actual read, and finds it warm."""
        self._source()
        self.app.call_from_thread(self._populate)

    def _populate(self) -> None:
        if not self.is_mounted:
            return  # the view changed while the worker was in flight
        self.query_one("#rows", DataTable).loading = False
        self._loaded = True
        self.reload(columns=True)

    # ── state the options pane changes ───────────────────────────────────────

    def counts(self) -> dict[str, int]:
        """How many of each type there are, for the type picker."""
        out: dict[str, int] = {}
        for tag in TYPES:
            try:
                out[tag] = len(inventory.rows_for(self.app.session, tag))
            except Exception:  # noqa: BLE001 - a type this account cannot see is not an error
                out[tag] = 0
        return out

    def set_scope(self, scope: str) -> None:
        if scope == self.scope:
            return
        self.scope = scope
        self.reload(columns=True)

    def set_type(self, tag: str) -> None:
        if tag == self.tag_filter:
            return
        self.tag_filter = tag
        # The old columns were that type's; keep only what still exists, and fall back to
        # the new type's own defaults rather than to a table of blanks.
        self.field_keys = field_table.default_keys(tag)
        self.sort_key = "name"
        self.reload(columns=True)

    def set_fields(self, keys: list[str]) -> None:
        # Path last whatever order it was picked in: it is the widest field and the only
        # one allowed to run past the cap, so anything after it would be pushed off.
        self.field_keys = [k for k in keys if k != "path"] + [k for k in keys if k == "path"]
        if self.sort_key not in keys:
            self.sort_key = keys[0]
        self.reload(columns=True)

    def set_sort(self, key: str) -> None:
        # Choosing the column it is already sorted by reverses it, which is what clicking
        # a header twice does in every table anyone has used.
        self.sort_desc = not self.sort_desc if key == self.sort_key else False
        self.sort_key = key
        self.reload()

    # ── the table ────────────────────────────────────────────────────────────

    def _source(self) -> list[dict]:
        """Every object in this vCenter, and — by default — in the others.

        This view is where you go when the question is shaped rather than "where is that
        thing", and a shaped question is rarely about one environment. Ctrl+K stays local
        unless you ask for `@`, because that pane is about getting somewhere fast; this
        one is about looking across the estate, so the wider scope is the default and
        narrowing it is a choice on Ctrl+F.

        The other environments come from their indexes, so the wider default costs a file
        read rather than three logins.
        """
        tags = (self.tag_filter,) if self.tag_filter else None
        here = env_of(self.app.session)
        try:
            rows = [{**row, "_env": here} for row in inventory.all_rows(self.app.session, tags)]
        except Exception:  # noqa: BLE001
            rows = []
        if self.scope == "here":
            self._unindexed = []
            return rows
        return rows + self._elsewhere_rows(tags, here)

    def _elsewhere_rows(self, tags, here: str) -> list[dict]:
        """Every indexed object from the other environments, shaped like a local row.

        An index holds names, paths, morefs and addresses — the generic fields and nothing
        else, which is exactly what the field picker offers while the type filter is "all
        objects". Choosing a type narrows to the rows that have one; choosing a field only
        this vCenter can answer is what the scope switch is for.
        """
        from .. import config as config_mod
        from .. import index as index_mod

        out: list[dict] = []
        unindexed: list[str] = []
        for name in config_mod.load().environments:
            if name == here:
                continue
            index = index_mod.load(name)
            if not index.written:
                unindexed.append(name)
                continue
            age = index.age_text()
            for row in index.rows:
                if tags and row.get("tag") not in tags:
                    continue
                out.append({**row, "_env": name, "_age": age, "_remote": True})
        self._unindexed = unindexed
        return out

    def apply_settings(self) -> None:
        self.reload(columns=True)

    def reload(self, *, columns: bool = False) -> None:
        if not self._loaded:
            # State is recorded; `_populate` reads it back once the cache is warm. Reading
            # `_source` now would be the same blocking round trip this screen exists to
            # avoid — it would just happen on a keystroke instead of on open.
            return
        table = self.query_one("#rows", DataTable)
        # A usage bar reads its cell count from a module global, so any table that can show
        # one has to state its own width before rendering a cell — see issue 145, where the
        # palette inherited the Storage view's.
        spec = TYPES.get(self.tag_filter)
        grow = [c for c in (spec.columns if spec else ()) if c.grow]
        # Same as the list views, and the same arithmetic as `ListScreen._size_bars`: the
        # bar takes what the terminal leaves after the fixed columns, and the setting
        # decides how much of it to use. This read the column's declared width alone, so
        # a 230-column window drew the same eleven cells a laptop did.
        if grow:
            from .app import PANE_FRAME

            room = min(c.width for c in grow) - objects.USAGE_SUFFIX
            fixed = sum(c.width for c in spec.columns if not c.grow)
            spare = self.app.size.width - PANE_FRAME - fixed - sum(c.width for c in grow)
            room += max(0, spare) // len(grow)
            if not self.app.settings.auto_bars:
                room = min(room, max(self.app.settings.bar_width, objects.USAGE_SUFFIX))
            objects.set_bar_cells(theme.bar_cells(room, self.app.settings))
        rows = self._source()
        self._total = len(rows)

        query = self.filter_text.strip().lower()
        tag_prefix = ""
        for tag in TYPES:
            if query.startswith(f"{tag}:"):
                tag_prefix, query = tag, query[len(tag) + 1:].strip()
                break
        if tag_prefix:
            rows = [r for r in rows if r.get("tag") == tag_prefix]
        if query:
            rows = [r for r in rows if inventory.matches(self.app.session, r, query)]

        self.rows = field_table.sorted_rows(rows, self.sort_key, self.tag_filter,
                                            reverse=self.sort_desc)

        if columns or not table.columns:
            table.clear(columns=True)
            # Uncapped, as every list column in the TUI is: the table scrolls sideways.
            measured = field_table.widths(self.rows, self.field_keys, self.tag_filter, cap=None)
            # The type marker is four cells in front of the tag, in both the icon and the
            # text form — see type_marker, which keeps them the same width on purpose.
            measured = [w + 4 if key == "type" else w
                        for key, w in zip(self.field_keys, measured, strict=True)]
            for key, width in zip(self.field_keys, measured, strict=True):
                table.add_column(Text(field_table.heading(self.tag_filter, key),
                                      style=theme.MUTED), width=width, key=key)
        else:
            table.clear()

        for row in self.rows:
            # A moref is unique within one vCenter and this table holds four, so the row
            # key carries the environment too — `vm-1` exists in every one of them.
            table.add_row(*[self._cell(row, key) for key in self.field_keys],
                          key=f"{row.get('_env', '')}:{row['moref']}")
        self._paint_summary()
        self._sync_id()

    def _cell(self, row: dict, key: str) -> Text:
        """A field as a table cell. Type carries its icon, as it does in the tree and in
        Ctrl+K — one object type, one marker, wherever it is shown."""
        if key == "type":
            tag = row.get("tag", "")
            out = type_marker(tag, self.app.settings.icons)
            out.append(tag, style=theme.MUTED)
            return out
        # The column's own colour — the gradient on a bar, the state colour on a status —
        # as the list views draw it. A plain `Text` here was a CPU bar in no colour at all.
        return Text(field_table.value(row, key, self.tag_filter),
                    style=field_table.style(row, key, self.tag_filter) or "")

    def _paint_summary(self) -> None:
        spec = TYPES.get(self.tag_filter)
        arrow = "↓" if self.sort_desc else "↑"
        text = f"  {len(self.rows)} of {self._total} objects"
        if self.scope != "here":
            envs = len({row.get("_env") for row in self.rows if row.get("_env")})
            text += f" · {plural(envs, 'environment')}"
            if self._unindexed:
                text += f" · not indexed: {', '.join(self._unindexed)}"
        if spec:
            text += f" · {spec.title.lower()}"
        text += f" · by {field_table.heading(self.tag_filter, self.sort_key)} {arrow}"
        if self.filter_text:
            text += f" · filter: {self.filter_text}"
        self.query_one("#summary", Static).update(Text(text, style=theme.MUTED))

    # ── movement, which the filter box would otherwise eat ───────────────────

    def _table(self) -> DataTable:
        return self.query_one("#rows", DataTable)

    def action_next(self) -> None:
        self._table().action_cursor_down()
        self._sync_id()

    def action_prev(self) -> None:
        self._table().action_cursor_up()
        self._sync_id()

    def action_page_down(self) -> None:
        self._table().action_page_down()
        self._sync_id()

    def action_page_up(self) -> None:
        self._table().action_page_up()
        self._sync_id()

    def _current(self) -> dict | None:
        table = self._table()
        if not self.rows or table.cursor_row < 0 or table.cursor_row >= len(self.rows):
            return None
        return self.rows[table.cursor_row]

    # ── events ───────────────────────────────────────────────────────────────

    def on_input_changed(self, event: Input.Changed) -> None:
        self.filter_text = event.value
        self.reload()

    def on_input_submitted(self, _event) -> None:
        self.action_open()

    def on_data_table_row_selected(self, _event) -> None:
        self.action_open()

    def on_data_table_header_selected(self, event) -> None:
        """Click a heading to sort by it, and again to reverse — the table idiom."""
        event.stop()
        if event.column_key.value in self.field_keys:
            self.set_sort(event.column_key.value)

    def on_data_table_row_highlighted(self, _event) -> None:
        self._sync_id()

    # ── actions ──────────────────────────────────────────────────────────────

    def action_open(self) -> None:
        row = self._current()
        if not row:
            return
        if row.get("_remote"):
            # The same path Ctrl+K takes: connect, resolve live by moref, then draw. The
            # index's copy is a photograph and a page must not be drawn from one.
            self.app._jump(row)
            return
        from .detail import DetailScreen

        self.app.push_screen(DetailScreen(row))

    def action_options(self) -> None:
        self.app.push_screen(OptionsScreen(self))

    def action_leave(self) -> None:
        """Escape clears the filter first, then leaves — two stages, one key, as in every
        other view that can be filtered."""
        if self.filter_text:
            self.query_one("#searchbox", Input).value = ""
            return
        self.app.action_goto("explorer")
