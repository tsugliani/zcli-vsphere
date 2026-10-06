"""The Textual application: flat list views, the explorer tree, and Ctrl+K.

No query logic lives in these screens. Everything reads through ``zcli_vsphere.inventory``
and the descriptors in ``zcli_vsphere.objects``, which is why the flat views are one
widget rather than seven and why the palette searches every type without being told to.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen, Screen
from textual.widgets import DataTable, Input, Static, Tree

from .. import inventory, objects, ops, telemetry, theme
from ..log import mod
from ..objects import (
    HIERARCHIES,
    HIERARCHY_LABELS,
    LENS_ROOT,
    PALETTE_ORDER,
    TYPES,
    being_created,
    folder_root,
    host_state_glyph,
    host_state_long,
    host_state_style,
    is_agent,
    is_root_folder,
    is_root_pool,
    plural,
)
from ..vsphere import env_of
from .resilient import guarded, transient
from .widgets import (
    COMPANIONS,
    GROUPED_BY,
    SPIN_INTERVAL,
    VIEW_BAR,
    HeaderBar,
    IdLine,
    KeyHints,
    PaneBar,
    RowActions,
    ViewBar,
    key_hint,
    pane_hints,
    pane_title,
    spinner_frame,
    type_marker,
)

STYLE = Path(__file__).with_name("style.tcss")

log = mod("tui")

@dataclass
class LensIndex:
    """One vCenter's parenthood, for one lens.

    An object rather than three attributes on the screen, because there is one of these
    per connected environment and screen state is shared between them. The two maps used
    to live on the screen: building the second vCenter's index overwrote the first's, so
    every host was looked up in the *other* estate's cluster map, found nothing, and the
    tree went empty below the cluster level. Morefs are unique within a vCenter and not
    across several, so nothing here may be reached without saying which vCenter it is for.
    """

    children: dict[str, list[dict]] = field(default_factory=dict)
    vapp_of: dict[str, str] = field(default_factory=dict)
    cluster_of: dict[str, str] = field(default_factory=dict)

    def under(self, moref: str) -> list[dict]:
        return self.children.get(moref, [])


@dataclass
class Busy:
    """What one vCenter is working on, in the two ways a row can be matched to a task.

    `by_ref` is the identity. A moref names one object on one vCenter and nothing else,
    which is what the marker needs: two VMs can share a name — same template, two folders,
    both called `zbox-duplicate` — and storage vMotioning one of them lit the spinner on
    both, because the marker was matched on the name vCenter reports in `info.entityName`.

    `by_name` is what is left when the entity moref could not be read at all; see
    `metrics.entity_refs`. Keeping it is deliberate: a task nobody can name then marks
    every row with that name, which is what this did for every task before, rather than
    marking none — a marker in two places is wrong, and no marker at all is worse.
    """

    by_ref: dict[str, object] = field(default_factory=dict)
    by_name: dict[str, object] = field(default_factory=dict)

    @classmethod
    def of(cls, tasks) -> Busy:
        """The running and queued tasks, split by whether they named what they are on."""
        busy = cls()
        for task in tasks:
            if task.state not in ("running", "queued"):
                continue
            if task.entity:
                busy.by_ref[task.entity] = task
            elif task.target:
                busy.by_name[task.target] = task
        return busy

    def on(self, row: dict):
        """The task running on this row, if there is one."""
        return (self.by_ref.get(row.get("moref", ""))
                or self.by_name.get(row.get("name", "")))

    def same_objects_as(self, other: Busy) -> bool:
        """Whether these two mark the same things, however their percentages differ.

        The two key spaces are compared separately rather than merged, so a moref and a
        name can never look equal — an object called `vm-42` is allowed to exist.
        """
        return (self.by_ref.keys() == other.by_ref.keys()
                and self.by_name.keys() == other.by_name.keys())

    def __bool__(self) -> bool:
        return bool(self.by_ref or self.by_name)


class ObjectTree(Tree):
    """A Tree where Enter means "open this", not "toggle this".

    Expansion stays on the arrow keys and Space, which is where it belongs — Enter on a
    selected object should show the object.
    """

    BINDINGS = [
        Binding("enter", "open_object", "open", show=False),
        Binding("space", "toggle_node", "expand", show=False),
        # Textual's Tree ships no plain left/right bindings, only shift+left/right for
        # parent navigation — so the arrows genuinely did nothing. These are the ones
        # every tree in every file manager has.
        Binding("right", "expand_or_descend", "expand", show=False),
        Binding("left", "collapse_or_ascend", "collapse", show=False),
    ]

    class Open(Message):
        def __init__(self, node) -> None:
            super().__init__()
            self.node = node

    def action_open_object(self) -> None:
        if self.cursor_node is not None:
            self.post_message(self.Open(self.cursor_node))

    def on_click(self, event) -> None:
        """Double-click opens, the same as Enter.

        A single click already moves the cursor — Textual does that — so the second click
        is free to mean "open this", which is what a double click means in every file
        manager and in the vSphere client itself.
        """
        if event.chain < 2 or self.cursor_node is None:
            return
        event.stop()
        self.post_message(self.Open(self.cursor_node))

    def action_toggle_node(self) -> None:
        if self.cursor_node is not None:
            self.cursor_node.toggle()

    def action_expand_or_descend(self) -> None:
        """Right: open a closed branch, or step into an open one."""
        node = self.cursor_node
        if node is None:
            return
        if node.allow_expand and not node.is_expanded:
            node.expand()
        elif node.children:
            self.cursor_line += 1

    def action_collapse_or_ascend(self) -> None:
        """Left: close an open branch, or step out to the parent."""
        node = self.cursor_node
        if node is None:
            return
        if node.is_expanded and node.allow_expand:
            node.collapse()
        elif node.parent is not None and node.parent is not self.root:
            # move_cursor, not a line number: Textual has no get_node_line, and a node's
            # line index is meaningless while its branch is collapsed.
            self.move_cursor(node.parent)


def indented(label: Text, *, leaf: bool, extra: bool = False) -> Text:
    """Line a row up with its siblings, and under its parent.

    Textual draws the expand arrow *inside* the row, so an expandable node's label starts
    two cells right of a leaf's at the same depth. Left alone that means siblings do not
    line up with each other, and — worse — a child lands level with its own parent, which
    is what made folder contents look like folder peers.

    Padding the leaves fixes both at once: every row at a depth starts in the same column,
    and every child sits two cells right of its parent.
    """
    out = Text("  " if leaf else "")
    if extra:
        out.append("  ")
    out.append_text(label)
    return out


def _row_cells(spec, row, *, prefix: str = "") -> list[Text]:
    """The row's cells, with the tree stem — where there is one — in front of the first.

    In the *cell* rather than in a column of its own, because the stem and the name share a
    column everywhere else in this tool: `ls --tree`, `vm snapshot tree` and the network
    listing all put them together so that everything after them lines up.
    """
    cells = []
    for index, column in enumerate(spec.columns):
        text = Text(justify="right" if column.align == "right" else "left")
        if index == 0 and prefix:
            text.append(prefix, style=theme.hexed(theme.LINE))
        text.append(column.get(row),
                    style=theme.hexed(column.style(row) if column.style else None))
        cells.append(text)
    return cells


# Border, padding and the cursor gutter around a list view's columns. Measured once here
# rather than guessed per caller: it is the difference between "the bar fits" and a table
# that scrolls sideways.
PANE_FRAME = 6


class InventoryChanged(Message):
    """The vCenter said something changed, in the terms a screen can act on.

    Posted to whichever screen is showing. The watcher used to belong to the explorer, so
    it stopped the moment you left the tree — which meant the Networks lens, the storage
    list and Advanced Search were photographs by construction: nothing was watching while
    they were on screen. Two portgroups created by hand in the client reached none of them.
    """

    def __init__(self, tags: set[str], structural: bool) -> None:
        super().__init__()
        self.tags = tags
        self.structural = structural


class ListScreen(RowActions, Screen):
    """One widget for every flat view; the object type is a parameter, not a subclass."""

    BINDINGS = [
        Binding("tab", "app.next_view", "next view", show=False),
        Binding("shift+tab", "app.previous_view", "previous view", show=False),
        # Ctrl+F first, `/` second. `/` is the vim habit and it is kept, but it is not a
        # keystroke everyone has: on layouts where the character needs a modifier — AZERTY
        # produces it as Shift over the colon key — a terminal speaking the kitty keyboard
        # protocol reports the physical key and the modifier rather than the character,
        # and a binding on "slash" is never matched. Ctrl+F is the same keystroke on every
        # layout. Not Ctrl+S: that is submit in every form, and one key meaning two things
        # is the fault this keymap exists to avoid.
        Binding("ctrl+f,slash", "focus_filter", "filter", show=False),
        Binding("ctrl+y", "identifiers", "identifiers", show=False),
        Binding("x", "actions", "actions", show=False),
        Binding("r", "refresh_view", "refresh", show=False),
        Binding("escape,q", "leave", "back", show=False),
        Binding("enter", "open", "open", show=False),
    ]

    def __init__(self, tag: str, **kw):
        super().__init__(**kw)
        self.tag = tag
        self.view_name = tag
        self.spec = TYPES[tag]
        # The types this view lists beside its own — datastore clusters, in the one view
        # that has any. They are drawn through *this* spec's columns, because a table has
        # one header row: what a cluster does not have, the column says it does not have.
        self.also = COMPANIONS.get(tag, ())
        self.filter_text = ""

    def compose(self) -> ComposeResult:
        yield HeaderBar(self.app.session, id="header")
        yield ViewBar(list(VIEW_BAR), self.view_name, id="viewbar")
        with Vertical(id="body"):
            pane = Vertical(classes="pane", id="listpane")
            pane.border_title = self._pane_title()
            with pane:
                yield DataTable(id="rows", cursor_type="row", zebra_stripes=False)
            yield Static(id="summary")
        yield IdLine(id="idline")
        yield KeyHints(self._hints(), id="hints")

    def _pane_title(self) -> Text:
        """Icon then name, so a type looks the same here as it does in the tree."""
        spec = self.spec
        title = Text(" ")
        if self.app.settings.icons and spec.icon:
            title.append(f"{spec.icon}  ", style=objects.tint(spec.colour))
        title.append(f"{spec.title} ", style=theme.INK)
        return title

    def _hints(self) -> list[tuple[str, str]]:
        return [
            ("enter", "open"),
            ("x", "actions"),
            ("^F", "filter"),
            ("r", "refresh"),
            ("^Y", "identifiers"),
            ("tab", "next view"),
            ("?", "help"),
        ]

    def on_mount(self) -> None:
        table = self.query_one("#rows", DataTable)
        # A left gutter, and nothing in it. These lists carried a `[ ]` selection box
        # until multi-select was removed: a datastore or a portgroup is not something to
        # act on in bulk, and a checkbox that leads nowhere is an invitation to try.
        #
        # Except on a view that lists two types, where it carries the same type marker the
        # tree and the palette use: a row saying `cluster` in the TYPE column is one
        # reading away from a datastore *called* cluster, and the marker is the answer the
        # rest of the app already gives.
        table.add_column("", width=4 if self.also else 2)
        table.loading = True
        self._load()

    @work(thread=True, exclusive=True, group="list")
    @guarded
    def _load(self) -> None:
        """Off the UI thread: the first read of a type, or a forced one from `r`, is a
        round trip — switching to this view must not wait on it."""
        if self.also:
            # Overlapped rather than one after the other: two collector calls that have
            # nothing to say to each other should not be two waits.
            inventory.prime(self.app.session, (self.tag, *self.also))
        rows = self._all_rows()
        self.app.call_from_thread(self._populate, rows)

    def _populate(self, rows: list[dict]) -> None:
        if not self.is_mounted:
            return  # the view changed while the worker was in flight
        table = self.query_one("#rows", DataTable)
        if len(table.columns) <= 1:
            # First arrival only: every column is measured against the rows it is about
            # to show — see objects.column_width — so it waits for them rather than the
            # mount that requested them.
            # The first column carries the tree indent (`reload` prepends a stem of two
            # cells per level to it), so it is measured with that deepest stem added — the
            # one helper still decides every width, it is only told how much indent sits in
            # front of the name. Without it a nested name is truncated by its own stem.
            max_stem = 2 * max(getattr(self, "_depths", {}).values(), default=0)
            for index, column in enumerate(self.spec.columns):
                table.add_column(
                    Text(column.header, style=theme.MUTED),
                    width=objects.column_width(column, rows, max_stem if index == 0 else 0))
        table.loading = False
        self.reload()

    def _size_bars(self, table) -> None:
        """Decide how wide a usage bar is here, and give the column room for it.

        F10's bar width reached the detail pages and the CLI and did nothing in a list
        view — Storage, Networks, Hosts, VMs — which are the four places a usage bar *is*
        the column. This read the column's declared width and nothing else.

        Auto means what it means on the command line: as much of the terminal as there is
        to spend, up to the point where a bar stops being readable. It used to mean the
        column's declared width — fifteen or sixteen cells, chosen against an 80-column
        terminal — so a 230-column window drew the same eleven-cell bar it drew on a
        laptop, with the rest of the row empty beside it. A width you set is honoured
        instead, and the column follows that. Both ends stay clamped by `theme.bar_cells`:
        never under six, where an eighth-block is most of the fill, and never over forty,
        past which it is a ruler and the figure beside it was the answer anyway.
        """
        grow = [column for column in self.spec.columns if column.grow]
        if not grow:
            return

        settings = self.app.settings
        room = min(column.width for column in grow) - objects.USAGE_SUFFIX
        if table.columns:
            # Against the terminal, not the table: this runs from `reload`, before layout,
            # where a DataTable still reports a width of zero. `PANE_FRAME` is the border,
            # the padding and the cursor gutter around the columns.
            spare = (self.app.size.width - PANE_FRAME
                     - sum(col.width for col in table.columns.values()))
            room += max(0, spare) // len(grow)
            if not settings.auto_bars:
                room = min(room, max(settings.bar_width, objects.USAGE_SUFFIX))

        # A usage bar's width is a module-level value on `objects`, because a Column.get
        # takes only a row. Whatever rendered last therefore owns it — including the CLI's
        # own table renderer, which sizes bars from the terminal and lives in this same
        # process — so this view sets it from its own columns before reading a cell.
        cells = theme.bar_cells(room, settings)
        objects.set_bar_cells(cells)

        headers = {column.header for column in grow}
        for column in table.columns.values():
            if str(column.label) in headers and column.width != cells + objects.USAGE_SUFFIX:
                column.width = cells + objects.USAGE_SUFFIX
                table.refresh(layout=True)

    def _all_rows(self) -> list[dict]:
        """This view's rows, and the companion types grouped among them.

        Storage is one level: a datastore cluster is followed by the shares in it, and the
        shares in no cluster come last. Networks is two — a distributed switch and its
        portgroups — and three where a switch is a host's own: a host, its standard
        vSwitches, and the portgroups on each. `self._depths` records how deep each row
        sits, for the indentation `reload` draws in place of tree stems.

        The grouping is marked here, not inferred at draw time: a redraw that worked out
        what is a child of what a second time would be a second place that decides it.
        """
        self._depths: dict[str, int] = {}
        rows = inventory.rows_for(self.app.session, self.tag)
        if not self.also:
            return rows
        if self.tag == "pg":
            return self._network_rows(rows)

        key = GROUPED_BY.get(self.tag, "_cluster")
        ordered: list[dict] = []
        claimed: set[str] = set()
        for tag in self.also:
            for container in inventory.rows_for(self.app.session, tag):
                ordered.append(container)
                self._depths[container["moref"]] = 0
                # By name for a datastore cluster (`_cluster` is on the row), by moref for a
                # switch, since a standard vSwitch called `vSwitch0` exists once per host.
                wanted = container.get("name") if key == "_cluster" else container["moref"]
                members = [r for r in rows if r.get(key) == wanted]
                for member in members:
                    self._depths[member["moref"]] = 1
                ordered += members
                claimed.update(r["moref"] for r in members)
        return ordered + [r for r in rows if r["moref"] not in claimed]

    def _network_rows(self, rows: list[dict]) -> list[dict]:
        """Distributed switches with their portgroups (two levels), then each host with its
        standard vSwitches and the portgroups on them (three levels).

        A standard portgroup exists once per host, and vCenter folds the copies into one
        network object with a single back-reference to a switch. Placed by that reference it
        sits under one host; placed by each switch's *own* portgroup list it sits under
        every host it is really on — which is the whole point of drawing the hosts, and why
        one network can appear here more than once.
        """
        session = self.app.session
        ordered: list[dict] = []
        claimed: set[str] = set()

        by_name: dict[str, list[dict]] = {}
        for row in rows:
            by_name.setdefault(row.get("name", ""), []).append(row)

        for vds in inventory.rows_for(session, "vds"):
            ordered.append(vds)
            self._depths[vds["moref"]] = 0
            # A distributed portgroup is a switch of its own with a unique reference — no
            # per-host folding — so the back-reference is exact and there is no repetition.
            for pg in [r for r in rows if r.get("_switch_ref") == vds["moref"]]:
                ordered.append(pg)
                self._depths[pg["moref"]] = 1
                claimed.add(pg["moref"])

        switches = inventory.rows_for(session, "vss")
        for host in inventory.rows_for(session, "h"):
            host_switches = [v for v in switches if v.get("_host_moref") == host["moref"]]
            if not host_switches:
                continue  # a host with no standard switch is not a row on a networks view
            ordered.append(host)
            self._depths[host["moref"]] = 0
            for vss in host_switches:
                ordered.append(vss)
                self._depths[vss["moref"]] = 1
                for name in vss.get("_portgroups", []) or []:
                    for pg in by_name.get(name, []):
                        ordered.append(pg)
                        self._depths[pg["moref"]] = 2
                        claimed.add(pg["moref"])

        return ordered + [r for r in rows if r["moref"] not in claimed]

    def reload(self) -> None:
        table = self.query_one("#rows", DataTable)
        table.clear()
        self._size_bars(table)
        rows = self._all_rows()
        total = len(rows)
        if self.filter_text:
            needle = self.filter_text.strip().lower()
            rows = [r for r in rows if inventory.matches(self.app.session, r, needle)]
        self._rows = rows
        icons = self.app.settings.icons
        depths = getattr(self, "_depths", {})
        # A grouped row sits *under* its container by indentation alone — the way the
        # explorer nests a child under its parent, and for the same reason drawn the same
        # way. Tree guides (`├─`, `│`) laid a second tree over the list, and the `│` ran
        # between unrelated containers as though they were siblings in one tree. Two cells
        # of indent per level and the type marker in the gutter are what say a row belongs
        # to the one above it, here exactly as in the explorer.
        stems = ["  " * depths.get(row["moref"], 0) for row in rows]
        for index, (row, stem) in enumerate(zip(rows, stems, strict=True)):
            gutter = type_marker(row["tag"], icons) if self.also else Text("")
            # A network on several hosts is drawn once under each — the same moref more than
            # once — so the key carries the row's position to stay unique. Nothing reads it
            # back: selection is by cursor row into `self._rows` (see `_current`).
            table.add_row(gutter, *_row_cells(self.spec, row, prefix=stem),
                          key=f"{row['moref']}#{index}")

        self.query_one("#summary", Static).update(
            Text(self._counted(rows, total), style=theme.MUTED))
        self._sync_id()

    def _counted(self, rows: list[dict], total: int) -> str:
        """The line under the list: what was counted, by type, and the filter that cut it.

        Per type where the view has two, because "7 datastores" on a list holding one
        cluster and six shares is a count of something that is not on the screen.
        """
        parts = []
        for tag in (self.tag, *self.also):
            # Distinct morefs, not rows: a network on three hosts is drawn three times in
            # the networks view, and "3 networks" for one is a count of the drawing.
            here = {r["moref"] for r in rows if r.get("tag") == tag}
            parts.append(plural(len(here), TYPES[tag].label.lower()))
        # Clusters first, as they are in the list.
        text = "  " + " · ".join(reversed(parts) if self.also else parts)
        if len(rows) != total:
            text += f" · {len(rows)} of {total}"
        if self.filter_text:
            text += " · filter: " + self.filter_text
        return text

    def _current(self) -> dict | None:
        table = self.query_one("#rows", DataTable)
        if not self._rows or table.cursor_row < 0 or table.cursor_row >= len(self._rows):
            return None
        return self._rows[table.cursor_row]

    def on_data_table_row_highlighted(self, _event) -> None:
        self._sync_id()

    def on_data_table_row_selected(self, _event) -> None:
        self.action_open()

    def on_click(self, event) -> None:
        """Double-click a row to open it; the first click has already moved the cursor."""
        if event.chain >= 2:
            event.stop()
            self.action_open()

    def action_open(self) -> None:
        row = self._current()
        if row:
            from .detail import DetailScreen

            self.app.push_screen(DetailScreen(row))

    def action_focus_filter(self) -> None:
        self.app.push_screen(FilterScreen(self.filter_text), self._apply_filter)

    def _apply_filter(self, text: str | None) -> None:
        self.filter_text = text or ""
        self.reload()

    def action_leave(self) -> None:
        """Esc clears the filter if there is one, and otherwise leaves.

        Named `leave` like every other screen's, and not `back`: Textual's own
        `action_back` walks the screen stack, and shadowing it is how a key starts doing
        two things at once.

        Two stages rather than two keys: an operator pressing escape wants out of whatever
        they are in, and a filter is the innermost thing they are in.
        """
        if self.filter_text:
            self.action_clear_filter()
            return
        self.app.action_goto("explorer")

    def action_clear_filter(self) -> None:
        if self.filter_text:
            self.filter_text = ""
            self.reload()

    def apply_settings(self) -> None:
        """Icons and bar widths are decided per cell as the table is built."""
        self.reload()

    def action_refresh_view(self) -> None:
        for tag in (self.tag, *self.also):
            self.app.session.invalidate(tag)
        self.query_one("#rows", DataTable).loading = True
        self._load()

    def on_mount_watch(self) -> None:  # pragma: no cover - see `on_show`
        """Kept as a name only; the watching is asked for in `on_show`."""

    def on_show(self) -> None:
        # Every view that draws inventory asks for the watcher, because any of them can be
        # the first screen a reader lands on — `zcli-vsphere tui --view networks` opens one
        # directly — and the tree may never be mounted at all.
        self.app.watch_inventory()

    def on_inventory_changed(self, event: InventoryChanged) -> None:
        """Reload when the change was of this view's own type.

        Quietly, and only then: a datastore changing does not move a row on the Networks
        lens, and reloading anyway would throw the cursor away for something the reader
        cannot see. The caches were dropped before this arrived.

        A view that lists a companion type watches for that one too — a datastore cluster
        created in the client is a row that belongs on the Storage view, and it arrives
        under its own tag.
        """
        changed = {tag for tag in (self.tag, *self.also) if tag in event.tags}
        if not changed:
            return
        log.debug(f"{', '.join(sorted(changed))} changed — reloading the {self.tag} view")
        self._load()


class FilterScreen(ModalScreen[str]):
    """A one-line filter prompt, opened by ``/``."""

    # A binding, as every other pane spells its way out, not an `on_key` nobody
    # auditing the keymap would find.
    BINDINGS = [Binding("escape", "cancel", "cancel", show=False)]

    def __init__(self, initial: str = "", tag: str = ""):
        super().__init__()
        self.initial = initial
        self.tag = tag

    def compose(self) -> ComposeResult:
        # Header, body, footer — the skeleton every other popup uses. This one was a bare
        # input in a box, which is a different kind of thing to look at for no reason: a
        # one-field pane is still a pane.
        with Vertical(id="filter", classes="pane-modal"):
            yield PaneBar(pane_title(f"filter {self.tag_label()}"), classes="pane-title")
            with Vertical(id="filter-body", classes="pane-body"):
                yield Input(value=self.initial, placeholder="filter…", id="palette-input")
            yield PaneBar(pane_hints(("⏎", "apply"), ("esc", "cancel")),
                          classes="pane-hints")

    def tag_label(self) -> str:
        from ..objects import TYPES

        spec = TYPES.get(getattr(self, "tag", "") or "")
        return spec.plural.lower() if spec is not None else "list"

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def action_cancel(self) -> None:
        self.dismiss(self.initial)


class ExplorerScreen(RowActions, Screen):
    """One tree, four hierarchies. The lens is a table lookup, not four tree-builders."""

    BINDINGS = [
        Binding("tab", "app.next_view", "next view", show=False),
        Binding("shift+tab", "app.previous_view", "previous view", show=False),
        Binding("H", "lens('hosts')", "hosts", show=False),
        Binding("V", "lens('vms')", "vms", show=False),
        Binding("S", "lens('storage')", "storage", show=False),
        Binding("N", "lens('networks')", "networks", show=False),
        Binding("ctrl+y", "identifiers", "identifiers", show=False),
        Binding("x", "actions", "actions", show=False),
        # The footer has promised this since the explorer had one, and nothing bound it:
        # `g` typed into the tree did nothing at all. It is the same action the detail
        # page runs on the same key, on whatever the cursor is sitting on.
        Binding("g", "related", "related objects", show=False),
    ]

    view_name = "explorer"

    def __init__(self, lens: str = "hosts", **kw):
        super().__init__(**kw)
        self.lens = lens
        self._indexes: dict[str, LensIndex] = {}
        self._tree_index = LensIndex()
        self._watchers: list = []
        self._rebuild_timer = None
        # What the operator has opened and closed by hand, by (environment, moref). The
        # tree is rebuilt from scratch on every pushed change, and without this every
        # rebuild snapped shut whatever they had open — which is how a VM that had just
        # been created ended up "not in the tree": it was there, inside a branch that had
        # just closed. The environment is half the key for the same reason it is half of
        # `_node_by_ref`'s: two estates number their folders alike, so closing one
        # vCenter's `group-v22` closed the other's too.
        # Not `_open` / `_closed`: `Screen` already owns `_closed` as a flag, and a set
        # assigned over it either breaks the framework or gets replaced by a bool the
        # moment the screen closes — which is what happened, and it reads as "argument of
        # type 'bool' is not iterable" from a line that never mentions a bool.
        self._opened_refs: set[tuple[str, str]] = set()
        self._collapsed_refs: set[tuple[str, str]] = set()
        # Where the cursor was, so a rebuild does not move the selection under their hands.
        self._cursor_ref: tuple[str, str] | None = None
        # What each connected vCenter is working on, by environment name. Per vCenter and
        # never merged: a moref means nothing outside the estate it came from, and one
        # watcher per environment writing into one map meant the last to report erased
        # every other environment's markers.
        #
        # The marker turns on the object the task is *on*: for a clone that is the source,
        # not the copy — vCenter attaches the task to what it is reading, and the
        # destination carries no task at all even though it is already in the inventory.
        self._busy: dict[str, Busy] = {}
        # Whether anything on screen is mid-creation, so the spinner timer knows to turn
        # without walking every row twelve times a second to find out.
        self._creating = False
        # The drawn nodes, by (environment, moref) — morefs repeat across vCenters, and
        # keyed on the moref alone the second environment's `vm-51` replaced the first's,
        # so one of the two was never repainted and its spinner never turned.
        self._node_by_ref: dict[tuple[str, str], object] = {}
        self._task_watchers: list = []

    def compose(self) -> ComposeResult:
        yield HeaderBar(self.app.session, id="header")
        yield ViewBar(list(VIEW_BAR), self.view_name, id="viewbar")
        with Horizontal(id="body"):
            pane = Vertical(classes="pane", id="treepane")
            pane.border_title = f"Explorer · {HIERARCHY_LABELS[self.lens]}"
            with pane:
                yield ObjectTree("", id="tree")
            detail = VerticalScroll(classes="pane", id="detail")
            detail.border_title = "Detail"
            with detail:
                yield Static(id="detailbody")
        yield IdLine(id="idline")
        yield KeyHints(
            [
                ("enter", "open"),
                ("x", "actions"),
                ("g", "related"),
                ("H V S N", "lens"),
                ("^Y", "identifiers"),
                ("tab", "next view"),
                ("^K", "search"),
                ("?", "help"),
            ],
            id="hints",
        )

    def on_mount(self) -> None:
        self.build()
        # The inventory watcher belongs to the app: it has to keep running while the
        # reader is on a list or in search, which is exactly when this screen is not
        # mounted. Tasks are still watched here — the markers they draw are the tree's.
        self.app.watch_inventory()
        self._watch_tasks()
        # Only turns anything while something is running, and it repaints the labels of
        # the busy rows rather than the tree: a rebuild at twelve frames a second would
        # throw the cursor away twelve times a second.
        self.set_interval(SPIN_INTERVAL, self._spin_busy)
        # Five seconds, and only while something is running: a clone takes minutes, and
        # this is the difference between watching it appear and finding it afterwards.
        self.set_interval(5.0, self._look_again)

    def on_unmount(self) -> None:
        # Unblocks the waiting threads immediately; without it each sits on its socket
        # until the wait times out, and a lens change makes a new one every time. The
        # inventory watchers are the app's and stay running.
        for watcher in self._task_watchers:
            watcher.stop()
        self._task_watchers = []

    def _watch_tasks(self) -> None:
        """What is happening *to* the objects on screen, pushed the same way they are.

        The Tasks view has watched this all along; the tree could not say that a VM was
        mid-clone, mid-migration or mid-snapshot — which is exactly when somebody is
        looking at it.
        """
        from .. import metrics

        for session in (self.app.sessions or
                        ({"": self.app.session} if self.app.session else {})).values():
            if not session.supports_updates:
                continue
            watcher = metrics.TaskWatcher(session)
            try:
                watcher.start()
            except Exception as exc:  # noqa: BLE001 - a tree that cannot watch still draws
                log.warning(f"task watcher unavailable: {exc}")
                continue
            self._task_watchers.append(watcher)
            self._follow_tasks(watcher)

    @work(thread=True, group="task-watch")
    @guarded
    def _follow_tasks(self, watcher) -> None:
        while not watcher._stopped:
            tasks = watcher.wait()
            if tasks is not None:
                self.app.call_from_thread(self._tasks_changed, env_of(watcher.session), tasks)

    def _tasks_changed(self, env: str, tasks) -> None:
        """One vCenter's recent tasks, and only that vCenter's markers touched."""
        busy = Busy.of(tasks)
        was = self._busy.get(env)
        self._busy[env] = busy
        if was is not None and busy.same_objects_as(was):
            return  # the same objects, newer percentages
        # An object started or finished something: the marker appears or goes, and the
        # rows around it may have changed too.
        self._repaint_busy(previous=True)

    def _task_on(self, row: dict):
        """The task running on this row, matched inside the vCenter the row came from."""
        busy = self._busy.get(env_of(row.get("_session")))
        return busy.on(row) if busy else None

    @property
    def _anything_busy(self) -> bool:
        return any(self._busy.values())

    def _spin_busy(self) -> None:
        if self._anything_busy or self._creating:
            self._repaint_busy()

    def _look_again(self) -> None:
        """Re-read the inventory while vCenter is in the middle of something.

        Measured on a real clone: the pushed change arrives 0.2s in — before the
        destination is registered — and the next one only at 50s, when the copy finishes.
        A container view created afterwards sees the new VM at 2.4s, so it is there; the
        filter simply is not told. So while a task is running the tree looks again on its
        own, and stops the moment nothing is.
        """
        if not (self._anything_busy and self.is_mounted):
            return
        # Drop the caches first, or this rebuilds the same rows it already has: `build`
        # reads through them, and the whole point of looking again is that the vCenter
        # has something the last read did not.
        for session in (self.app.sessions or
                        ({"": self.app.session} if self.app.session else {})).values():
            for tag in ("vm", "tpl"):
                with contextlib.suppress(Exception):
                    session.invalidate(tag)
        self.build(quiet=True)

    def _repaint_busy(self, previous: bool = False) -> None:
        """Redraw the labels that carry a marker, and nothing else."""
        for _ref, (node, pad, leaf, extra) in list(self._node_by_ref.items()):
            row = node.data
            if row is None:
                continue
            # Both kinds of marker: something with a task on it, and something vCenter
            # has registered and not finished. The second has no task naming it — that is
            # the whole difficulty — so keying the repaint on `_busy` alone left the
            # spinner on a cloning VM frozen while the source's turned.
            if not previous and self._task_on(row) is None and not being_created(row):
                continue
            with contextlib.suppress(Exception):  # the node may have gone
                node.set_label(Text(pad) + indented(self._label(row.get("tag", ""), row),
                                                    leaf=leaf, extra=extra))

    def on_inventory_changed(self, event: InventoryChanged) -> None:
        """Redraw once, however many updates arrived.

        Coalesced on a timer: a migration emits a burst — the VM leaves one vCenter,
        arrives at the other, changes host, changes power state — and rebuilding on each
        would redraw the tree four times and move the cursor under the reader's hands.
        The caches were dropped before this was posted; this decides what to do about it.
        """
        if self._rebuild_timer is not None:
            self._rebuild_timer.stop()
        self._rebuild_timer = self.set_timer(0.4, self._rebuild_from_watch)

    def _rebuild_from_watch(self) -> None:
        if self.is_mounted:
            log.debug("inventory changed — rebuilding the tree")
            # Quietly: the tree on screen is still true enough to read while the new one
            # is fetched, and a spinner over it says "gone" when the answer is "changing".
            self.build(quiet=True)

    def on_tree_node_expanded(self, event) -> None:
        """Remember it, so the next rebuild does not undo it."""
        self._remember(event.node, opened=True)

    def on_tree_node_collapsed(self, event) -> None:
        self._remember(event.node, opened=False)

    def _remember(self, node, *, opened: bool) -> None:
        ref = self._key(node.data) if node.data else None
        if not (ref and ref[1]):
            return
        target, other = ((self._opened_refs, self._collapsed_refs) if opened
                         else (self._collapsed_refs, self._opened_refs))
        target.add(ref)
        other.discard(ref)

    def build(self, *, quiet: bool = False) -> None:
        """Dress the tree now, fill it from a worker.

        Reading the inventory is nine batched calls against a vCenter — a second on a
        provider, more on a large estate — and doing it here meant the whole window
        waited on it: a dark terminal until the first branch was ready, with nothing on
        screen to say the app had even started. The layout, the header, the view bar and
        the key hints owe the vCenter nothing and now appear at once.

        `quiet` is a rebuild of a tree that is already on screen — a clone finishing, a
        vMotion landing, anything the watcher notices. Reported: the whole pane dropped
        into the spinner and came back, which reads as the app losing its place. A tree
        that already has content keeps it, and the new one replaces it in `_populate`
        when the rows arrive: the spinner is for having nothing to show, not for being
        busy.
        """
        tree = self.query_one("#tree", ObjectTree)
        # Before the clear, not after: `_populate` runs when the worker comes back, by
        # which time this has already emptied the tree and there is no cursor left to
        # read. A rebuild that lands the selection back on row zero moves the screen
        # under the reader every time anything changes on the vCenter.
        here = tree.cursor_node.data if tree.cursor_node else None
        if here:
            self._cursor_ref = self._key(here)
        tree.show_root = False
        tree.show_guides = False
        tree.guide_depth = 2
        tree.ICON_NODE = f"{theme.CLOSED} "
        tree.ICON_NODE_EXPANDED = f"{theme.OPEN} "
        pane = self.query_one("#treepane")
        pane.border_title = f"Explorer · {HIERARCHY_LABELS[self.lens]}"
        if not quiet:
            tree.clear()
            pane.loading = True
        self._gather()

    @work(thread=True, exclusive=True, group="explorer")
    @guarded
    def _gather(self) -> None:
        """The reading half, off the UI thread.

        Everything here is data — rows and the parent index. Not one widget is touched:
        Textual owns its node tree from the thread that runs the app, and building nodes
        here would be a race that shows up as a redraw fault rather than as an error.
        """
        telemetry.reset()  # this build, not the session's history
        sessions = self.app.sessions or (
            {"": self.app.session} if self.app.session is not None else {})
        # Every type this lens needs, collected concurrently before anything asks for one.
        # They are independent queries and were being made one after another, so the
        # window waited for their sum.
        tags = set(HIERARCHIES[self.lens])
        for children in HIERARCHIES[self.lens].values():
            tags.update(children)
        tags.add("dc")

        gathered = []
        with telemetry.span("explorer.gather") as here:
            for name, session in sessions.items():
                inventory.prime(session, sorted(tags))
                index = self._index(session)
                vc = inventory.vcenter_row(session)
                vc["_session"] = session
                datacenters = inventory.rows_for(session, "dc")
                for row in datacenters:
                    row["_session"] = session
                gathered.append((name, index, vc, datacenters))
            here.items = sum(len(dcs) for _n, _i, _vc, dcs in gathered)
        log.info(f"explorer · {telemetry.summary()}")
        self.app.call_from_thread(self._populate, gathered)

    def _populate(self, gathered) -> None:
        """The drawing half, back on the UI thread."""
        if not self.is_mounted:
            return  # the lens changed, or the screen was left, while the worker ran
        tree = self.query_one("#tree", ObjectTree)
        tree.clear()

        # One root per connected environment. The index is per session — parenthood is
        # per vCenter and morefs are only unique within one — so it is keyed by env name
        # and every branch is built from its own.
        self._indexes = {}
        self._node_by_ref = {}
        self._tree_index = LensIndex()
        for name, index, vc, datacenters in gathered:
            self._indexes[name] = index
            if not self._tree_index.children:
                self._tree_index = index

            # Open unless the operator closed this one: the roots are built here rather
            # than in `add_branch`, and hardcoding `True` meant a collapsed vCenter or
            # datacenter sprang open again on the next pushed change.
            root = tree.root.add(self._label("vc", vc), data=vc,
                                 expand=self._starts_open(vc))
            for row in datacenters:
                node = root.add(self._label("dc", row), data=row,
                                expand=self._starts_open(row))
                self.add_branch(node, "dc", row, index=index)

        self._creating = any(being_created(node.data)
                             for node, _pad, _leaf, _extra in self._node_by_ref.values()
                             if node.data)
        self.query_one("#treepane").loading = False
        tree.focus()
        if tree.cursor_line < 0:
            tree.cursor_line = 0
        # After a refresh: the tree recomputes its lines when it is drawn, and searching
        # them before that searches the previous tree's.
        self.call_after_refresh(self._restore_cursor, tree)
        self._show(tree.cursor_node.data if tree.cursor_node else None)

    def _starts_open(self, row: dict) -> bool:
        """Whether this branch should be open, honouring what the operator last did."""
        return self._key(row) not in self._collapsed_refs

    def _restore_cursor(self, tree) -> None:
        """Put the cursor back on the object it was on, when that object is still here."""
        if not self._cursor_ref:
            return
        for line, entry in enumerate(tree._tree_lines):
            node = getattr(entry, "node", None)
            data = node.data if node is not None else None
            if data and self._key(data) == self._cursor_ref:
                tree.cursor_line = line
                self._show(data)
                return

    def apply_settings(self) -> None:
        """Which types start open is decided while the tree is built, so it is rebuilt.

        Quietly, like every other rebuild of a tree that is already on screen: a setting
        changing is not a reason to take the estate off the screen and put it back.
        """
        self.build(quiet=True)

    def _index(self, session=None) -> LensIndex:
        """Group every showable row under its parent *for this lens*.

        Parenthood is lens-specific and cannot come from the path alone. In Hosts &
        Clusters the vSphere client shows a VM under its host, but the VM's inventory
        path lives under ``/DC/vm/...`` — so that edge comes from ``runtime.host``. Where
        no explicit relation exists, the nearest showable path ancestor is used, which
        also skips vSphere's four hidden root folders for free.
        """
        tags: set[str] = set(HIERARCHIES[self.lens])
        for children in HIERARCHIES[self.lens].values():
            tags.update(children)

        session = session or self.app.session
        rows: list[dict] = []
        for tag in sorted(tags):
            rows.extend(inventory.rows_for(session, tag))
        # Stamp the owner onto every row. With more than one vCenter in the tree, a page
        # opened from a row has to read, act and refresh against the vCenter that row came
        # from — and by the time it is opened, nothing else knows which that was.
        for row in rows:
            row["_session"] = session

        by_path = {r["path"]: r for r in rows if r.get("path")}
        # A VM inside a vApp belongs to the vApp, in every lens. The membership is already
        # on the vApp rows, so this costs nothing.
        vapp_of = {
            getattr(ref, "_moId", ""): row["moref"]
            for row in rows
            if row["tag"] == "va"
            for ref in (row.get("vm") or [])
            if getattr(ref, "_moId", "")
        }
        # host moref -> cluster moref, from the paths already cached. No extra call.
        clusters = [r for r in rows if r["tag"] == "cl" and r.get("path")]
        cluster_of = {
            host["moref"]: cluster["moref"]
            for host in rows
            if host["tag"] == "h"
            for cluster in clusters
            if host.get("path", "").startswith(cluster["path"].rstrip("/") + "/")
        }

        tag_of = {r["moref"]: r["tag"] for r in rows}
        index: dict[str, list[dict]] = {}
        # A standard portgroup is one network object on several hosts' copies of its
        # switch, and it belongs under each of them — placed through the one matcher every
        # tree shares, the same way `ls --tree` and the network view place it. Parenting it
        # by `_switch_ref` put it under one host only: that field names the first host's
        # copy of the switch, whichever host that happens to be.
        claimed: set[str] = set()
        if self.lens == "networks":
            from .. import switches

            portgroups = [r for r in rows if r["tag"] == "pg"]
            for switch in rows:
                if switch["tag"] not in ("vss", "vds"):
                    continue
                for portgroup in switches.portgroup_children(switch, portgroups):
                    index.setdefault(switch["moref"], []).append(portgroup)
                    claimed.add(portgroup["moref"])
        # Nodes we do not draw but whose children still need somewhere to go.
        hidden: set[str] = set()

        # Two passes, deliberately. The hidden set has to be complete before anything is
        # parented through it: rows arrive sorted by name, and "Admin Storages" is parented
        # before "datastore" is even seen — so a one-pass version dropped whichever
        # children happened to sort ahead of the node they hang from.
        for row in rows:
            # A folder this lens does not draw is hidden rather than skipped, so that the
            # re-parenting below carries its children up to something that *is* drawn. A
            # VM with no host yet — which is every VM for the first minute of a clone —
            # otherwise landed under a folder this lens never shows and disappeared
            # entirely, which is exactly what "I cloned a VM and cannot see it" was.
            wrong_lens = (row["tag"] == "f"
                          and folder_root(row.get("path", "")) != LENS_ROOT[self.lens])
            if is_root_pool(row) or is_root_folder(row) or wrong_lens:
                hidden.add(row["moref"])

        for row in rows:
            if row["tag"] == "dc" or row["moref"] in hidden:
                continue
            # Already under its switch — every copy of it. Its single appearance in the
            # network folder is deduped, exactly as the CLI tree dedupes it.
            if row["moref"] in claimed:
                continue
            # Agent VMs are hidden here and only here: this lens is about what is running
            # where, and two vCLS entries per cluster crowd out what you came to find.
            if self.lens == "hosts" and self.app.settings.hide_agent_vms and is_agent(row):
                continue
            # A folder only belongs to the lens whose root it sits under, or the storage
            # tree would sprout the host and network folders as soon as folders could
            # contain folders. It is in `hidden`, so anything under it is carried up.
            if row["moref"] in hidden:
                continue
            parent = (self._explicit_parent(row, vapp_of, cluster_of)
                      or self._nearest(row, by_path))
            # Hiding a node must re-parent its children, not orphan them: everything under
            # a cluster's root pool — vApps especially — vanished entirely once the pool
            # itself stopped being drawn.
            while parent in hidden:
                owner = next((r for r in rows if r["moref"] == parent), None)
                parent = self._nearest(owner, by_path) if owner else None
            if parent:
                index.setdefault(parent, []).append(row)

        # The hierarchy table already lists each parent's children in the order they should
        # appear — hosts, then pools, then vApps, then VMs — so use it as the sort key
        # rather than inventing a second ordering rule beside it.
        for parent, children in index.items():
            order = HIERARCHIES[self.lens].get(tag_of.get(parent, ""), ())
            children.sort(
                key=lambda r: (
                    order.index(r["tag"]) if r["tag"] in order else len(order),
                    r.get("name", "").lower(),
                )
            )
        return LensIndex(children=index, vapp_of=vapp_of, cluster_of=cluster_of)

    def _explicit_parent(self, row: dict, vapp_of: dict, cluster_of: dict) -> str | None:
        if row["tag"] == "vm":
            # A vApp owns its VMs in both lenses. Its members' inventory paths sit under a
            # *folder*, so the path can never reveal this edge — which is why the vApps
            # rendered as empty containers.
            owner = vapp_of.get(row["moref"])
            if owner:
                return owner

        if self.lens == "hosts" and row["tag"] == "vm":
            host = row.get("runtime.host")
            if host is None:
                # No host yet — which is every VM for the length of a clone. Its pool is
                # set from the start, and the root pool is hidden, so the re-parenting
                # above carries it up to the cluster: the place it will be running in a
                # minute, rather than beside the datacenter and then jumping.
                pool = row.get("resourcePool")
                return getattr(pool, "_moId", None) if pool is not None else None
            # Up one level: a VM sits under its *cluster*, beside the hosts, not under the
            # host that happens to be running it right now. DRS moves it; the cluster does
            # not, and "which host is it on" is a column, not a place in a tree.
            return cluster_of.get(host._moId, host._moId)

        # A portgroup under its switch is not an edge decided here: `_index` places every
        # portgroup through `switches.portgroup_children` before this is ever asked.
        return None

    def _nearest(self, row: dict, by_path: dict[str, dict]) -> str | None:
        path = row.get("path", "")
        best: dict | None = None
        for candidate_path, candidate in by_path.items():
            if candidate_path == path or not path.startswith(candidate_path.rstrip("/") + "/"):
                continue
            if best is None or len(candidate_path) > len(best["path"]):
                best = candidate
        return best["moref"] if best else None

    def add_branch(self, node, parent_tag: str, parent_row: dict, pad: str = "",
                   index: dict | None = None) -> None:
        """Add one level. ``pad`` is any indent this branch inherited from its parent.

        It has to be inherited: a vApp under a cluster is pushed out one step, and its own
        VMs must move with it or they land level with the vApp itself.

        ``index`` is the parenthood map for the vCenter this branch belongs to. It has to
        be passed down rather than read off the screen: morefs are unique within one
        vCenter and not across several, so the wrong index silently grafts one estate's
        objects under another's.
        """
        index = index if index is not None else self._tree_index
        wanted = HIERARCHIES[self.lens].get(parent_tag, ())
        if not wanted:
            return

        # Under a cluster the hosts are the machines; everything else runs *on* them and
        # takes one more step to say so. Nesting them under a host would be the lie removed
        # when VMs moved up to the cluster, so the label carries that step instead.
        grouped = self.lens == "hosts" and parent_tag == "cl"

        for row in index.under(parent_row["moref"]):
            tag = row["tag"]
            if tag not in wanted:
                continue

            # This vCenter's index, not the screen's. Reading the first environment's
            # index here made every node of the second one look childless, so nothing
            # below a cluster was drawn and nothing could be expanded to find it.
            has_children = TYPES[tag].container and any(
                child["tag"] in HIERARCHIES[self.lens].get(tag, ())
                for child in index.under(row["moref"])
            )
            extra = grouped and tag != "h"
            label = Text(pad) + indented(self._label(tag, row), leaf=not has_children,
                                         extra=extra)

            if has_children:
                # One rule, from the settings, in every lens and however many vCenters
                # are connected. It briefly depended on both, which is not something a
                # reader can hold — and the defaults leave pools and vApps closed because
                # the cluster above them already lists every VM they hold.
                # The setting is the default; what the operator did to *this* branch
                # wins over it, in both directions.
                ref = self._key(row)
                expanded = (ref in self._opened_refs or
                            (tag in self.app.settings.tree_expanded
                             and ref not in self._collapsed_refs))
                child_node = node.add(label, data=row, expand=expanded)
                self._node_by_ref[ref] = (child_node, pad, False, extra)
                self.add_branch(child_node, tag, row, pad + ("  " if extra else ""),
                                index=index)
            else:
                self._node_by_ref[self._key(row)] = (
                    node.add_leaf(label, data=row), pad, True, extra)

    @staticmethod
    def _key(row: dict) -> tuple[str, str]:
        """What names one drawn object: its vCenter and its moref, never one alone."""
        return env_of(row.get("_session")), row.get("moref", "")

    def _label(self, tag: str, row: dict) -> Text:
        label = Text()
        label.append_text(type_marker(tag, self.app.settings.icons))
        label.append(row.get("name", "?"), style=theme.INK)
        if being_created(row):
            # Registered but not finished. vCenter assigns the instance uuid when a clone
            # completes, and offers a client nothing else: the destination carries no
            # task — the clone task belongs to the *source* — so its absence is the only
            # thing that says "this one is still being made".
            label.append("  ")
            label.append_text(spinner_frame(theme.CYAN))
            label.append(" creating", style=theme.CYAN)
            return label
        task = self._task_on(row)
        if task is not None:
            # What is happening, as it happens: the spinner says "still", the word says
            # what, and the percentage says how far — which is the whole of what an
            # operator wants from a tree while a clone runs.
            label.append("  ")
            label.append_text(spinner_frame(theme.CYAN))
            label.append(f" {task.name}", style=theme.CYAN)
            if task.progress:
                label.append(f" {task.progress}%", style=theme.MUTED)
            return label
        connection = row.get("runtime.connectionState", "")
        if tag == "h" and connection and connection != "connected":
            # A host vCenter cannot reach wins over its maintenance flag: `notResponding` is
            # the state to act on — a rebooted or crashed host — and it must read as that, in
            # red, not as a routine parking in orange. The maintenance flag is still set on
            # such a host; the connection is the fact.
            label.append(f"  ({host_state_long(row)})", style=host_state_style(row))
            label.append(f"  {host_state_glyph(row)}", style=host_state_style(row))
            return label
        if row.get("runtime.inMaintenanceMode"):
            # One mark, not two. A host in maintenance was drawing its power glyph *and*
            # the half circle — green for "on" beside orange for "not really" — which
            # reads as two states rather than one, and the one that matters is the second.
            label.append("  (Maintenance Mode)", style=theme.ORANGE)
            label.append(f"  {theme.PARTIAL}", style=theme.ORANGE)
            return label
        if tag == "h":
            # A host's mark is its *connection*, not its power state. `runtime.powerState`
            # stays `poweredOn` on a host vCenter has lost — the machine is on, vCenter
            # simply cannot reach it — so a disconnected host drew the same green dot as a
            # healthy one, in the one view where a whole cluster is read at a glance. The
            # same glyph and the same colour the `STATUS` column uses.
            label.append(f"  {host_state_glyph(row)}", style=host_state_style(row))
            return label
        state = row.get("runtime.powerState")
        if state:
            glyph, style = theme.power_glyph(state)
            label.append(f"  {glyph}", style=theme.hexed(style))
        return label

    def on_object_tree_open(self, event: ObjectTree.Open) -> None:
        """Enter on a node: open the full view rather than collapsing the branch."""
        row = event.node.data
        if not row:
            return
        from .detail import DetailScreen

        self.app.push_screen(DetailScreen(row))

    def on_tree_node_highlighted(self, event) -> None:
        self._show(event.node.data)

    def _show(self, row: dict | None) -> None:
        if not row:
            return
        self.query_one("#idline", IdLine).set_object(row["moref"], row["path"])
        self.query_one("#detailbody", Static).update(self._detail(row))

    def _detail(self, row: dict) -> Text:
        spec = TYPES[row["tag"]]
        label_w = max(len(column.title()) for column in spec.columns) + 2
        # The pane is a percent of the terminal, so the usage bar follows the pane's own
        # width — measured where it is laid out, a default before it is. A bar's width is a
        # module global whatever rendered last owns; setting it from this pane's room stops
        # a list view's wide bar from bleeding into the sidebar.
        try:
            pane = self.query_one("#detailbody", Static).size.width or DETAIL_FALLBACK
        except Exception:  # noqa: BLE001 - no layout yet is a default, not an error
            pane = DETAIL_FALLBACK
        room = pane - label_w - objects.USAGE_SUFFIX
        objects.set_bar_cells(theme.bar_cells(max(6, room), self.app.settings))

        out = Text()
        out.append(f"{spec.label}\n\n", style=f"bold {theme.INK}")
        # Protection, before anything else about it — the shield leads the sidebar so a
        # protected object of any type reads as off-limits at a glance, without opening its
        # page. Any type: `protection_of` matches the declared list by moref and the
        # recognised appliances by evidence. See AGENTS.md §8b.
        guard = ops.protection_of(row)
        if guard:
            shield = f"{theme.SHIELD_GLYPH}  " if objects.icons_on() else ""
            out.append(f"{shield}PROTECTED · {guard}\n\n", style=f"bold {theme.SHIELD}")
        for column in spec.columns:
            out.append(f"{column.title():<{label_w}}", style=theme.MUTED)
            out.append(
                column.full(row) + "\n",
                style=theme.hexed(column.style(row) if column.style else None),
            )
        return out

    def action_cycle_lens(self) -> None:
        order = list(HIERARCHIES)
        self.lens = order[(order.index(self.lens) + 1) % len(order)]
        self.build(quiet=True)

    def action_lens(self, lens: str) -> None:
        self.lens = lens
        self.build(quiet=True)

    def _current(self) -> dict | None:
        node = self.query_one("#tree", Tree).cursor_node
        return node.data if node else None


# The palette gives every column the same sixteen cells, so a bar has that minus the
# " 100%" that follows it.
# The fewest cells a palette bar is drawn at — what it used to be drawn at, always. The
# bar takes its share of the pane now (`PaletteScreen._bar_cells`) and never less than this.
PALETTE_BAR = 16 - objects.USAGE_SUFFIX

# The Detail sidebar's width to assume before it has been laid out — a percent-width pane
# reports zero on the first paint, and a bar sized from zero is not one. Mid of its 34–64
# clamp; the measured width takes over the moment the pane has one.
DETAIL_FALLBACK = 44


class PaletteScreen(ModalScreen[dict]):
    """Ctrl+K: every object type, grouped live, in a fixed group order."""

    CAP = 3  # rows per group, until that group is expanded

    # Typing is what drives this pane, so navigation cannot use the keys that type. The
    # arrows are free — Textual's Input does not claim them — and expansion takes a control
    # key for the same reason. Ctrl+O rather than the obvious Ctrl+E: Textual's Input binds
    # Ctrl+E to end-of-line and wins, being the focused widget, and Ctrl+E is the
    # connection manager everywhere else in the app.
    BINDINGS = [
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        Binding("ctrl+o", "expand", "expand group", show=False),
        Binding("escape", "close", "close", show=False),
    ]

    def __init__(self):
        super().__init__()
        self.cursor = 0
        self._flat: list[dict] = []
        self._tags: list[str] = []
        self._lines: list[int] = []
        self._expanded: set[str] = set()
        self._hidden: dict[str, int] = {}
        # Which line holds what, so a mouse click can be turned back into a row or a group.
        self._row_at: dict[int, int] = {}
        self._group_at: dict[int, str] = {}
        self._query = ""
        self._searched: str | None = None
        self._groups: list[tuple[str, list[dict]]] = []
        # Set once `_load`'s worker has warmed every type's cache. Typing before then just
        # waits — see `on_input_changed` — because `_repaint` calling `_search` itself
        # would be the same round trip on the UI thread this pane opened to avoid.
        self._loaded = False

    def compose(self) -> ComposeResult:
        with Vertical(id="palette", classes="pane-modal"):
            yield PaneBar(pane_title("search everything"), classes="pane-title")
            yield Input(placeholder="search everything…   @ for the other environments", id="palette-input")
            results = VerticalScroll(Static(id="results"), id="palette-results", classes="pane-body")
            # A scrollable container takes focus when clicked, and then owns the keyboard:
            # typing stopped reaching the Input and the arrows scrolled the pane instead of
            # moving the cursor. The Input must keep focus for the whole life of this pane.
            results.can_focus = False
            yield results
            yield PaneBar(id="palette-preview", classes="pane-hints")

    def on_mount(self) -> None:
        self.query_one(Input).focus()
        self.query_one("#palette-results", VerticalScroll).loading = True
        self._load()

    @work(thread=True, exclusive=True, group="palette")
    @guarded
    def _load(self) -> None:
        """Off the UI thread: an unfiltered search reads every object type, and any not
        already warmed by another screen is a round trip — this pane must not wait on it
        with an empty query box already sitting on screen."""
        groups = self._search("")
        self.app.call_from_thread(self._loaded_cb, groups)

    def _loaded_cb(self, groups: list[tuple[str, list[dict]]]) -> None:
        if not self.is_mounted:
            return  # the pane was closed while the worker was in flight
        self._groups = groups
        self._searched = ""
        self._loaded = True
        self.query_one("#palette-results", VerticalScroll).loading = False
        # Reads the input fresh rather than trusting a value captured at mount: the
        # operator may already have typed while this was loading.
        self._repaint(self.query_one(Input).value)

    def on_input_changed(self, event: Input.Changed) -> None:
        if not self._loaded:
            return  # `_loaded_cb` repaints with whatever is in the box the moment it lands
        # A new query is a new result set: keeping the old index would leave the cursor on
        # an unrelated object, which is worse than starting at the top.
        self._repaint(event.value)

    def _plan(self, query: str):
        """(tag, all rows, rows to draw) per group, in palette order.

        The search result is cached against the query it came from: moving the cursor or
        opening a group repaints, and re-matching every object in the inventory on each
        arrow press is work with a guaranteed identical answer.
        """
        if query != self._searched:
            self._groups = self._search(query)
            self._searched = query
        return [
            (tag, rows, rows if tag in self._expanded else rows[: self.CAP])
            for tag, rows in self._groups
        ]

    def _search(self, query: str) -> list[tuple[str, list[dict]]]:
        tag_filter = None
        text = query
        # `@` widens the search to every other registered environment, from their cached
        # indexes. A prefix rather than a key: the palette's letters all belong to the
        # query, and a modifier for something you do occasionally is one more thing to
        # remember. The results say which environment and how old the index is.
        elsewhere = text.startswith("@")
        if elsewhere:
            text = text[1:]
        # A prefix collapses the palette to one group: "net:mgmt".
        for tag in TYPES:
            if query.startswith(f"{tag}:"):
                tag_filter, text = tag, query[len(tag) + 1 :]
                break

        # Every vCenter open in the tree, not just the active one. Opening two and being
        # answered about one is the fault this fixes: the sessions are already connected
        # and their inventories already cached — the tree drew them — so this is local
        # filtering, not four handshakes. `@` still reaches the ones you are *not*
        # connected to, from their indexes on disk.
        tags = (tag_filter,) if tag_filter else None
        sessions = self.app.sessions or {"": self.app.session}
        several = len(sessions) > 1
        grouped: dict[str, list[dict]] = {}
        for name, session in sessions.items():
            if session is None:
                continue
            for tag, rows in inventory.search(session, text, tags).items():
                if several:
                    # `_session` is what a detail page reads to make that vCenter active
                    # when the object opens; `_env` is what the row says out loud.
                    rows = [{**row, "_env": name, "_session": session} for row in rows]
                grouped.setdefault(tag, []).extend(rows)
        order = [t for t in PALETTE_ORDER if t in grouped] + [
            t for t in grouped if t not in PALETTE_ORDER
        ]
        out = [(tag, grouped[tag]) for tag in order]
        if elsewhere:
            out += self._elsewhere(text, tag_filter)
        return out

    def _elsewhere(self, text: str, tag_filter: str | None):
        """Hits from the other environments, as one group per environment.

        Read from disk. Searching four vCenters live would be four handshakes before the
        first letter had finished being typed, and the answer to "where is this VM" does
        not change minute to minute.
        """
        from .. import index as index_mod

        here = env_of(self.app.session)
        hits, unindexed = index_mod.everywhere(
            text, exclude=here, tags=(tag_filter,) if tag_filter else None
        )
        by_env: dict[str, list[dict]] = {}
        for row in hits:
            # Marked so the palette can draw them differently and opening one knows it
            # cannot: the object lives in a vCenter this session is not connected to.
            row = {**row, "_remote": True, "path": row.get("path", "")}
            by_env.setdefault(row["_env"], []).append(row)

        groups = [(f"@{env}", rows) for env, rows in sorted(by_env.items())]
        if unindexed:
            groups.append((f"@{', '.join(unindexed)}", []))
        return groups

    def _repaint(self, query: str, *, keep_cursor: bool = False) -> None:
        if not self._loaded:
            # Nothing is cached yet to search — every caller reaching here before
            # `_loaded_cb` fires (an arrow key, ^O) would otherwise run the same
            # blocking search this pane's own load is a worker to avoid.
            return
        self._query = query
        plan = self._plan(query)

        # The flat list is built before anything is drawn, because the cursor decides which
        # row gets the marker and it has to be clamped to a list that exists.
        self._flat = [row for _tag, _all, shown in plan for row in shown]
        self._tags = [tag for tag, _all, shown in plan for _row in shown]
        if not keep_cursor:
            self.cursor = 0
        self.cursor = max(0, min(self.cursor, len(self._flat) - 1))

        body = Text()
        self._hidden = {}
        self._row_at = {}
        self._group_at = {}
        self._lines = []
        line = 0
        index = 0
        total = 0
        room = self._room()
        for tag, rows, shown in plan:
            total += len(rows)
            # A group named for another environment rather than for a type: its rows come
            # from that environment's index, and they are drawn from what an index holds.
            remote = tag.startswith("@")
            spec = None if remote else TYPES[tag]
            if remote:
                body.append(f" {tag}", style=theme.ENV)
                if not rows:
                    body.append("   not indexed — run `index` there\n", style=theme.ORANGE)
                    line += 1
                    continue
                body.append(f"   {len(rows)}", style=theme.MUTED)
                body.append(f"   {rows[0].get('_age', '')}", style=theme.AGE)
            else:
                if self.app.settings.icons and spec.icon:
                    body.append(f" {spec.icon} ", style=objects.tint(spec.colour))
                body.append(f" {spec.plural}", style=theme.CYAN)
                body.append(f"   {len(rows)}", style=theme.MUTED)
            # The state marker goes at the *end* of the header. The left gutter belongs to
            # the row cursor, which is the same triangle: one glyph in one column meaning
            # two different things is worse than no glyph at all.
            hidden = len(rows) - len(shown)
            self._hidden[tag] = hidden
            # A count is not an affordance. The key goes next to the number it acts on, in
            # the bracketed form every other hint in the app uses — the footer alone was
            # not enough, because the eye is on the group it wants, not on the last line.
            here = self._tags[self.cursor : self.cursor + 1] == [tag]
            self._group_at[line] = tag
            if hidden:
                body.append(f"   ▸ {hidden} hidden", style=theme.AMBER)
                body.append_text(Text("  ") + key_hint("^O", "expand") if here
                                 else Text(""))
            elif tag in self._expanded:
                body.append(f"   ▾ all {len(rows)} shown", style=theme.AMBER)
                body.append_text(Text("  ") + key_hint("^O", "collapse") if here
                                 else Text(""))
            body.append("\n")
            line += 1

            # Measured over the rows about to be shown, within the pane, not cut at 25,
            # 10 and 51: a name, an environment or a path longer than the constant lost
            # its tail silently — and the path is the one column this pane is opened for.
            # The name takes its longest value up to a third of the pane, the environment
            # its longest, the preview columns share what is left, and anything longer
            # than its column ends in a marker. The path keeps its *end*, which is the
            # part that names the thing. This is one `Static` drawing several columns, so
            # it manages its own widths — a row wider than the pane wraps, and a wrapped
            # row breaks the line-to-row map the cursor and the mouse read.
            name_w = min(max((len(r.get("name", "")) for r in shown), default=0) + 1,
                         max(20, room // 3))
            env_w = (min(max((len(r.get("_env", "")) for r in shown), default=0) + 1, 16)
                     if any(r.get("_env") for r in shown) and not remote else 0)
            budget = max(12, room - 3 - 4 - name_w - env_w)
            share = budget // max(1, len(spec.preview_columns)) - 1
            # A bar takes its share of the pane, as the list views' bars take the
            # terminal's — it was a fixed eleven cells on a laptop and on a 230-column
            # window alike — and F10's width is honoured here as everywhere.
            bar = self._bar_cells(share)
            preview = [] if remote else [
                (column, bar + objects.USAGE_SUFFIX if column.grow else
                 min(max(column.width,
                         max((len(str(column.get(r))) for r in shown), default=0)),
                     max(column.width, share)))
                for column in spec.preview_columns]
            for row in shown:
                self._lines.append(line)
                self._row_at[line] = index
                marker = theme.CURSOR if index == self.cursor else " "
                body.append(f" {marker} ", style=theme.AMBER)
                # The palette is the one place several types share a list, so the marker
                # earns its keep most here.
                body.append_text(type_marker(row.get("tag", ""), self.app.settings.icons))
                # In ink, every row: a result is the thing this pane is for, and muted is
                # for a value that is present but secondary (design/README.md §The palette).
                # Every row but the cursor's was grey, which read as a list of disabled
                # entries. The cursor is the `▸`, as it is in every other list.
                body.append(f"{theme.elide(row.get('name', ''), name_w - 1):<{name_w}}",
                            style=f"bold {theme.INK}" if index == self.cursor else theme.INK)
                if env_w:
                    # Which vCenter it is in, when more than one is open: two labs with the
                    # same naming scheme have four `esxi11`s between them, and a list that
                    # does not say which is a list you cannot act on.
                    body.append(f"{theme.elide(row.get('_env', ''), env_w - 1):<{env_w}}",
                                style=theme.ENV)
                if remote:
                    # An index holds a path and nothing else worth a column; the path is
                    # what answers the question that sent you here.
                    body.append(theme.elide_left(row.get("path", ""),
                                                 max(20, room - 6 - name_w)), style=theme.INK)
                    body.append("\n")
                    line += 1
                    index += 1
                    continue
                for column, cell in preview:
                    # A bar reads its width from a module global that whichever table drew
                    # last owns, so a datastore hit came out sized for the Storage view and
                    # chopped mid-bar by this field. The palette states its own width.
                    # Each cell in its column's own colour — the usage gradient on a bar,
                    # the state colour on a power word, the role on a version — exactly as
                    # the list views and the explorer's preview draw the same columns. They
                    # were all muted here, so a datastore at 94% looked like one at 4%.
                    style = theme.hexed(column.style(row) if column.style else None)
                    if column.grow:
                        objects.set_bar_cells(bar)
                        body.append(f"{column.get(row):<{cell + 1}}", style=style)
                        continue
                    # Each column to its longest value among the rows shown, within its
                    # share of the pane, and a marker past that: forcing GUEST (20) into
                    # 16 once dropped "Debian GNU/Linux 12" to "Debian GNU/Linux", and a
                    # silent cut at the declared 20 was the same fault with a bigger number.
                    body.append(f"{theme.elide(str(column.get(row)), cell):<{cell + 1}}",
                                style=style)
                body.append("\n")
                line += 1
                index += 1

            if hidden:
                # A triangle on the line, not only a hint in a heading: the row is where
                # the reader is looking, and the first version that hinted elsewhere was
                # missed entirely.
                names = ", ".join(r.get("name", "") for r in rows[len(shown) : len(shown) + 3])
                # Clicking the "more" line opens the group too: it is the line that says
                # rows are missing, so it is the line a mouse goes for.
                self._group_at[line] = tag
                body.append(f"      +{hidden} more — {theme.elide(names, max(20, room - 20))}\n",
                            style=theme.MUTED)
                line += 1

        self.query_one("#results", Static).update(body)
        self._paint_footer(total, len(plan))
        self._scroll_to_cursor()

    def _bar_cells(self, share: int) -> int:
        """How wide a usage bar is here: its share of the pane under the setting's rule,
        never under `PALETTE_BAR`, never over `theme.BAR_MAX`."""
        cells = theme.bar_cells(max(PALETTE_BAR, share - objects.USAGE_SUFFIX),
                                self.app.settings)
        return max(PALETTE_BAR, cells)

    def _room(self) -> int:
        """The results pane's width, or a generous guess before the first layout — what
        the path column and the "more" line are measured against."""
        try:
            width = self.query_one("#palette-results").size.width
        except Exception:  # noqa: BLE001 - before compose has run
            width = 0
        return width - 2 if width > 20 else 120

    def _paint_footer(self, total: int, groups: int) -> None:
        """Two lines: what the cursor is on, and what the pane can do."""
        out = Text()
        if self._flat:
            row = self._flat[self.cursor]
            moref_w = max(15, len(row["moref"]) + 2)
            out.append(f" {row['moref']:<{moref_w}}", style=theme.MOREF)
            out.append(theme.elide_left(row["path"], max(20, self._room() - moref_w - 2)),
                       style=theme.MUTED)
        else:
            out.append(" no matches", style=theme.MUTED)

        out.append("\n")
        # The keys through `pane_hints`, so they wear the key colour every other footer
        # uses rather than the muted of the words around them.
        if not self._flat:
            # No list means nothing to move through or open; offering both reads as though
            # the pane were broken rather than empty.
            out.append(" nothing matched  ", style=theme.MUTED)
            out.append_text(pane_hints(("esc", "close")))
            self.query_one("#palette-preview", Static).update(out)
            return
        # Ctrl+O is not repeated here: it now sits on the group header it acts on, and the
        # same key twice on one screen reads as two different keys.
        out.append(f" {total} in {groups} group{'' if groups == 1 else 's'}  ", style=theme.MUTED)
        out.append_text(pane_hints(("↑↓", "move"), ("⏎", "open"), ("esc", "close")))
        self.query_one("#palette-preview", Static).update(out)

    def _scroll_to_cursor(self) -> None:
        """Keep the selected row on screen.

        The results are one Static rather than a list widget, so scrolling is by line: the
        line each row was drawn on is recorded while drawing, which is the only moment it
        is known.
        """
        if not self._lines or self.cursor >= len(self._lines):
            return
        pane = self.query_one("#palette-results", VerticalScroll)
        line = self._lines[self.cursor]
        top = pane.scroll_offset.y
        height = pane.size.height or 1
        if line <= top:
            # One line of slack, so the group header above the row stays visible: a row on
            # its own does not say what kind of object it is.
            pane.scroll_to(y=max(0, line - 1), animate=False)
        elif line >= top + height:
            pane.scroll_to(y=line - height + 1, animate=False)

    def _move(self, by: int) -> None:
        if not self._flat:
            return
        self.cursor = max(0, min(self.cursor + by, len(self._flat) - 1))
        # Redraw rather than repaint the marker in place: the cursor also decides the row
        # style, the footer and which group Ctrl+E acts on.
        self._repaint(self._query, keep_cursor=True)

    def action_next(self) -> None:
        self._move(1)

    def action_prev(self) -> None:
        self._move(-1)

    def action_expand(self) -> None:
        """Expand the group the cursor is in, or collapse it if it is already expanded."""
        if not self._tags:
            return
        tag = self._tags[self.cursor]
        if tag not in self._expanded and not self._hidden.get(tag):
            # Nothing is hidden, so there is nothing to open. Marking it expanded anyway
            # would leave the header claiming a state the group cannot be in.
            return
        self._toggle(tag)

    def _toggle(self, tag: str) -> None:
        if tag in self._expanded:
            self._expanded.discard(tag)
            # Collapsing can strand the cursor past the end of a now-shorter list; the
            # clamp in _repaint catches that, but landing on the group's first row is the
            # answer that keeps the reader where they were.
            self.cursor = next((i for i, t in enumerate(self._tags) if t == tag), 0)
        else:
            self._expanded.add(tag)
        self._repaint(self._query, keep_cursor=True)

    def on_click(self, event) -> None:
        """Click a row to select it, again to open it; click a group to expand it.

        The results are one Static rather than a list widget, so there is nothing to click
        on — the line the pointer landed on is looked up in the maps built while drawing.
        The Static's own coordinate space is the whole rendered body, so a click carries the
        content line even when the pane is scrolled.
        """
        if getattr(event, "widget", None) is not self.query_one("#results", Static):
            return
        line = event.y

        index = self._row_at.get(line)
        if index is not None:
            self.cursor = index
            self._repaint(self._query, keep_cursor=True)
            # A second click on the row already under the cursor opens it — the same
            # double-click the explorer tree uses, rather than a second gesture to learn.
            if event.chain >= 2:
                self.dismiss(self._flat[index])
            return

        tag = self._group_at.get(line)
        if tag is not None and (tag in self._expanded or self._hidden.get(tag)):
            self._toggle(tag)

    def action_close(self) -> None:
        self.dismiss(None)

    def on_input_submitted(self, _event) -> None:
        self.dismiss(self._flat[self.cursor] if self._flat else None)


class ZcliApp(App):
    """Root app. Bindings that work anywhere live here; the rest are per screen."""

    CSS_PATH = STYLE
    TITLE = "zcli-vsphere"

    def get_css_variables(self) -> dict[str, str]:
        """The palette, as variables the stylesheet reads.

        The stylesheet used to carry the colours itself — a hundred and seventy-nine
        hexes, thirty-four of them the same background — which meant a second palette was
        a second stylesheet. It reads `$zc-panel` now, and this is where that comes from,
        so dark and light are one file and one table.
        """
        return {**super().get_css_variables(), **theme.css_tokens()}

    def set_mouse(self, wanted: bool) -> bool:
        """Hand the mouse to the terminal, or take it back, without a restart.

        The driver gates both directions on the same flag, so the order matters: to give
        the mouse up, stop tracking *first* and then set the flag, or the call that writes
        the escape sequences returns early and the terminal is still reporting every move.

        Returns whether it could be done. On a driver that has no such thing — the headless
        one the tests run under — the setting is still saved and takes effect next launch,
        which is worth saying rather than pretending it did something.
        """
        driver = getattr(self, "_driver", None)
        enable = getattr(driver, "_enable_mouse_support", None)
        disable = getattr(driver, "_disable_mouse_support", None)
        if driver is None or enable is None or disable is None:
            return False
        if wanted:
            driver._mouse = True
            enable()
        else:
            disable()
            driver._mouse = False
        return True

    def repaint_palette(self) -> None:
        """Re-read the stylesheet after the palette has changed, and redraw *everything*.

        Two halves, and the first version did neither of them completely. Textual resolves
        variables when it parses, so the CSS has to go round again — through the
        framework's own `refresh_css`, which knows to update the screens *underneath* the
        one on top, and to re-lay-out the current one. Reported: choosing a theme in F10
        repainted the settings pane and nothing else, and the explorer was still in the old
        colours behind it until the app was restarted.

        The other half is the content. Colours read at draw time follow on the next draw —
        but a screen only draws again when something tells it to, and a table of rows built
        an hour ago is not going to. So every screen in the stack is rebuilt, not just the
        one under the pane: switching the theme is exactly the moment when "what is behind
        this" matters.
        """
        self.refresh_css(animate=False)
        for screen in self.screen_stack:
            rebuild = getattr(screen, "apply_settings", None)
            if rebuild is not None:
                rebuild()
            screen.refresh(layout=True)

    BINDINGS = [
        Binding("tab", "next_view", "next view", show=False),
        Binding("shift+tab", "previous_view", "previous view", show=False),
        # `priority` on the four that are advertised as working everywhere. Without it an
        # app binding is only reached when nothing above it wanted the key: a modal pane
        # swallowed all four, and the Search view's filter box took Ctrl+E for itself, so
        # the two managers were unreachable from exactly the screens you would reach for
        # them from.
        Binding("ctrl+k", "palette", "search", show=False, priority=True),
        Binding("ctrl+e", "environments", "environments", show=False, priority=True),
        Binding("ctrl+t", "templates", "templates", show=False, priority=True),
        Binding("question_mark", "help", "help", show=False),
        Binding("f10", "settings", "settings", show=False),
        Binding("f12", "logs", "logs", show=False),
        Binding("q", "back_or_quit", "back", show=False),
        # Shift+Q leaves from anywhere, however deep the screens are stacked — `q` goes
        # back one, which is right until you are four panes in and want out. Not shown in
        # the footer or the help: it is a convention rather than a feature, like Ctrl+C,
        # and a keymap that advertises two ways to quit spends a line saying so.
        Binding("Q", "quit", "quit", show=False, priority=True),
        # Ctrl+C quits. Textual 8 took the key for copy-selection and left a notification
        # in its place telling you to press Ctrl+Q — an answer to a question nobody asked,
        # since the muscle memory for "get me out of this" is older than this app and
        # older than Textual. It still copies when there *is* something selected, because
        # that is the one case where the other meaning is the one you wanted.
        Binding("ctrl+c", "copy_or_quit", "quit", show=False),
        # Derived from the bar rather than written out beside it: the digits and the bar
        # drifted apart once already, and nothing failed when they did.
        *[
            Binding(str(i + 1), f"goto('{target}')", label.lower(), show=False)
            for i, (target, label) in enumerate(VIEW_BAR)
        ],
    ]

    def __init__(self, session=None, **kw):
        super().__init__(**kw)
        # The inventory watchers, one per session, owned here so they keep running
        # whichever screen is showing. `_watching` is what makes `watch_inventory`
        # idempotent — every screen that wants updates asks, and the second ask must not
        # start a second collector on the same session. By identity rather than by
        # environment name: reconnecting builds a *new* session for the same name, and
        # that one does need its own watcher.
        self._watchers: list = []
        self._watching: set = set()
        # None is legitimate: a first run has nothing configured, and the app must offer
        # the environment manager rather than refuse to start.
        self.session = session
        # Every environment currently connected, in the order they were connected — the
        # explorer draws one root per entry. `session` is the *active* one among these:
        # the one the header names and the one an action without a row of its own uses.
        # A dict rather than a list because "is this env connected" is asked per repaint
        # by the environment manager, and insertion order is what the tree wants.
        self.sessions: dict[str, object] = {}
        if session is not None:
            self.sessions[env_of(session)] = session
        # Transfers outlive the screen that started them, so their state lives here.
        from .jobs import Registry

        self.sync_jobs = Registry()
        # Guest logins typed this session, by (environment, moref): asked for once per VM,
        # kept for as long as the app runs, never written unless the operator ticked the box.
        # One vCenter's vm-123 is not another's, hence the environment in the key.
        self.guest_auth: dict[tuple[str, str], object] = {}
        # Read once. Screens ask the app rather than decrypting the config every repaint.
        from .. import config as _config

        self.settings = _config.load().settings

    def on_key(self, event) -> None:
        """Record keys that reached the app without matching anything.

        A key that no screen binds is silence — which is how `/` came to be reported as
        "doesn't seem working" rather than as a layout mismatch: it produced no error, no
        beep and no log line, on the one keyboard where the character needs a modifier and
        the terminal reports the physical key instead. Now the name the app actually
        received is in the log, so the next one is answerable from an F12 paste.

        Only names longer than one character. Every printable key is its own name, so a
        password being typed into a field is a stream of single-character key events, and
        this must never be the thing that puts one in a log file. Modified and named keys
        — `ctrl+f`, `pagedown`, `slash`, `shift+colon` — are the ones worth having.
        """
        if len(event.key) > 1:
            log.debug(f"key {event.key} reached the app unbound "
                      f"(screen {type(self.screen).__name__})")

    # ── the inventory, watched for every screen ──────────────────────────────

    def watch_inventory(self) -> None:
        """One watcher per connected environment, pushing rather than polling.

        The app's rather than the explorer's, which is the whole fix: it used to start
        when the tree mounted and stop when it unmounted, so the moment a reader moved to
        the Networks lens, the storage list or Advanced Search, nothing was watching. Two
        portgroups created by hand in the client reached none of those views, and the
        panel that would have shown them was the one panel not on screen.

        Idempotent, because every screen that wants updates asks for them and the second
        ask must not start a second collector on the same session.
        """
        from .. import watch

        for name, session in (self.sessions or
                              ({"": self.session} if self.session else {})).items():
            if not session.supports_updates or id(session) in self._watching:
                continue
            watcher = watch.InventoryWatcher(session)
            try:
                watcher.start()
            except Exception as exc:  # noqa: BLE001 - a view that cannot watch still draws
                log.warning(f"inventory watcher unavailable on {name or 'this vCenter'}: {exc}")
                continue
            self._watchers.append(watcher)
            self._watching.add(id(session))
            self._follow_inventory(watcher, session)

    def stop_watching_inventory(self) -> None:
        """Unblocks the waiting threads immediately, on the way out."""
        for watcher in self._watchers:
            watcher.stop()
        self._watchers = []
        self._watching = set()

    @work(thread=True, group="inventory-watch")
    @guarded
    def _follow_inventory(self, watcher, session) -> None:
        # `is_running` as well as the watcher's own flag, so the loop cannot outlive the
        # app even if nothing stopped it: a `wait` that times out and goes round again is
        # a thread that never returns, and Python joins this one at exit.
        while not watcher._stopped and self.is_running:
            change = watcher.wait()
            if change:
                self.call_from_thread(self._inventory_changed, session, change)

    def _inventory_changed(self, session, change) -> None:
        """Drop what changed, then tell whichever screen is showing.

        The caches are dropped here rather than on the screen because they belong to the
        session, and a reader moving between views must not carry a stale one with them.
        What to *redraw* is each screen's own business: the tree coalesces and rebuilds,
        a list reloads if the change was of its own type, and search runs its query again.
        """
        for tag in change.tags:
            session.invalidate(tag)
        # Every screen in the stack, not only the one on top. A pane is usually *over* the
        # page it changes — the removal pane sits on the datastore's own page — so posting
        # to the top screen alone left the page underneath saying the share was mounted on
        # three hosts after it had been removed from all of them, and the reader saw it the
        # moment they closed the pane.
        for screen in list(self.screen_stack):
            with contextlib.suppress(Exception):  # a screen on its way out
                screen.post_message(InventoryChanged(set(change.tags), change.structural))

    def on_unmount(self) -> None:
        """Unblock every thread the app owns, before the interpreter waits for one.

        Reported as "I seem to be struggling to quit the TUI": the window closed and the
        process did not, and `^C` landed in `threading._shutdown` joining a pool thread.

        `@work(thread=True)` runs on asyncio's default executor, whose threads are not
        daemons — Python joins them at exit. One of them was blocked in
        `WaitForUpdatesEx`, which is the point of it, and its loop re-waits when the wait
        times out. So the process was not held for the sixty seconds of one wait; it was
        held for as long as the vCenter kept answering.

        The teardown existed and was never called. The watchers used to be the explorer's
        and it stopped them when it unmounted; moving them to the app, so a reader on the
        Networks lens gets updates too, moved the starting and left the stopping behind.
        """
        self.stop_watching_inventory()

    def on_mount(self) -> None:
        self.theme = "textual-dark"
        env = getattr(getattr(self.session, "env", None), "name", None)
        log.info(f"TUI up · {self.size.width}x{self.size.height} · "
                 f"env {env or 'none — starting on the environment manager'}")
        if self.session is None:
            from .envs import EnvScreen

            self.push_screen(EnvScreen())
        else:
            # Only the TUI needs this: a CLI run is over in seconds, but this window stays
            # open across a lunch break, and vCenter drops an idle session after thirty
            # minutes. The CLI would pay for a thread it never uses.
            self.session.keep_alive()
            self.push_screen(ExplorerScreen())

    def action_environments(self) -> None:
        from .envs import EnvScreen

        self.switch_screen(EnvScreen())

    async def action_copy_or_quit(self) -> None:
        """Copy the selection if there is one; otherwise quit.

        Two kinds of selection to look at: the screen's, which is what dragging the mouse
        across a pane produces, and the focused widget's own, which is what an `Input`
        keeps for the text inside it. Neither of them binds this key itself, so a copy has
        to happen here or not at all — and quitting on a keystroke somebody pressed to
        copy is the more expensive of the two mistakes.
        """
        selected = self.screen.get_selected_text()
        if not selected:
            selected = getattr(self.focused, "selected_text", "") or ""
        if selected:
            self.copy_to_clipboard(selected)
            self.notify(f"{len(selected)} characters copied")
            return
        await self.action_quit()

    def action_back_or_quit(self) -> None:
        """`q` goes back when there is somewhere to go back to.

        Quitting from a detail page is almost never what was meant — the muscle memory is
        "q closes this", not "q closes everything". Only the root screen exits.

        The bottom of ``screen_stack`` is Textual's own default screen, which this app
        never puts anything on, so its root view sits at depth 2. Counting from 1 popped
        onto that empty screen instead of exiting: a black terminal that took a second
        ``q`` to leave.
        """
        if len(self.screen_stack) > 2:
            self.pop_screen()
            return
        self.exit()

    def action_templates(self) -> None:
        from .templates import TemplateScreen

        self.switch_screen(TemplateScreen())

    def get_loading_widget(self):
        """Every `widget.loading = True` in the app comes through here."""
        from .widgets import Spinner

        return Spinner()

    def action_settings(self) -> None:
        from .settings import SettingsScreen

        self.push_screen(SettingsScreen())

    def action_help(self) -> None:
        from .help import HelpScreen

        self.push_screen(HelpScreen())

    def action_next_view(self) -> None:
        self._step_view(1)

    def action_previous_view(self) -> None:
        self._step_view(-1)

    def _step_view(self, by: int) -> None:
        """Walk the bar. Where we are is what the current screen says it is, so a screen
        that is not a view (a detail page, a manager) starts from the first."""
        targets = [target for target, _label in VIEW_BAR]
        here = getattr(self.screen, "view_name", "")
        index = targets.index(here) if here in targets else 0
        self.action_goto(targets[(index + by) % len(targets)])

    def settings_changed(self) -> None:
        """Rebuild whatever is behind the settings pane, with the settings just changed.

        Saving a setting and seeing nothing happen is the same as the setting not working:
        icons, bar widths and which nodes start open are all decided while a screen is
        being built, so the screen has to be built again. Walks past the modals — the
        settings pane itself is one — to the view underneath.
        """
        for screen in reversed(self.screen_stack):
            if isinstance(screen, ModalScreen):
                continue
            apply = getattr(screen, "apply_settings", None)
            if apply is not None:
                log.debug(f"settings applied to {type(screen).__name__}")
                apply()
            return

    def session_for(self, row: dict | None):
        """The session a row came from, or the active one.

        Rows carry their own session once more than one vCenter is in the tree, because a
        page opened from another vCenter has to read, act and refresh against *that* one.
        Falling back to the active session keeps every caller that predates this — and
        every row built before a second environment was connected — working unchanged.
        """
        if row is not None:
            owner = row.get("_session")
            if owner is not None:
                return owner
        return self.session

    def connect_env(self, env) -> object:
        """Connect one environment and keep it. Returns the session.

        Connecting is not switching: `c` in the manager adds a vCenter to the tree without
        moving the active session out from under whatever you were doing. Reconnecting an
        environment already in the pool returns the session it already has rather than
        opening a second one to the same place.
        """
        from .. import config as config_mod
        from ..vsphere import connect

        existing = self.sessions.get(env.name)
        if existing is not None:
            return existing
        # The row's password may be sealed under the passphrase; `unsealed` opens it, or
        # refuses with the reason when nothing in this process has unlocked it.
        session = connect(config_mod.unsealed(env, config_mod.load(), prompt=False))
        self.sessions[env_of(session)] = session
        log.info(f"connected {env.name} · {len(self.sessions)} in the tree")
        # The first connection is also the active one: there is nothing else it could be.
        if self.session is None:
            self.session = session
        return session

    def disconnect_env(self, name: str) -> None:
        """Drop one environment from the tree. The active session is never dropped: it is
        what the header names and what everything without a row of its own reads."""
        active = env_of(self.session)
        if name == active or name not in self.sessions:
            return
        session = self.sessions.pop(name)
        with contextlib.suppress(Exception):
            from ..vsphere import _disconnect

            _disconnect(session.si)
        log.info(f"disconnected {name} · {len(self.sessions)} in the tree")

    def action_goto(self, target: str) -> None:
        # Which screen somebody was on when it went wrong. A TUI report is otherwise a
        # description of a screen, and there are seventeen of them.
        log.debug(f"view -> {target}")
        # Every other view needs a connection; the environment manager is how you get one.
        if self.session is None:
            log.debug("view refused: no session yet")
            return
        if target == "explorer":
            self.switch_screen(ExplorerScreen())
        elif target == "search":
            from .search import SearchScreen

            self.switch_screen(SearchScreen())
        elif target == "alarms":
            from .panes import AlarmScreen

            self.switch_screen(AlarmScreen())
        elif target == "tasks":
            from .panes import TaskScreen

            self.switch_screen(TaskScreen())
        elif target in TYPES:
            self.switch_screen(ListScreen(target))

    def action_palette(self) -> None:
        # Same rule as `action_goto`: there is nothing to search until something is
        # connected, and the palette's own worker has no session to hand `inventory.search`.
        if self.session is None:
            log.debug("palette refused: no session yet")
            return
        self.push_screen(PaletteScreen(), self._jump)

    def _jump(self, row: dict | None) -> None:
        """A search result opens the object itself — that is what you were looking for."""
        if not row:
            return
        if row.get("_remote"):
            self._jump_elsewhere(row)
            return
        from .detail import DetailScreen

        self.push_screen(DetailScreen(row))

    def _jump_elsewhere(self, row: dict) -> None:
        """Follow a hit into the environment that holds it.

        Answering "where is this VM" and then leaving you to reconnect by hand answers
        half the question. Connecting is a round trip, so it happens on a worker with the
        moref in hand — the index's copy of the object is a photograph, and the page has
        to be drawn from the live one.
        """
        self.notify(f"connecting to {row['_env']} for {row.get('name', '?')}…")
        self._follow(row)

    @work(thread=True, exclusive=True, group="jump")
    @guarded
    def _follow(self, row: dict) -> None:
        from .. import config as config_mod
        from .. import inventory as inventory_mod
        from ..vsphere import connect

        try:
            cfg = config_mod.load()
            env = config_mod.unsealed(cfg.environments[row["_env"]], cfg, prompt=False)
            session = connect(env)
            live = inventory_mod.resolve_one(session, row["moref"], row.get("tag"))
        except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
            if transient(exc):
                # This one connects to *another* environment, so the guard's reconnect is
                # beside the point — but its second run is not: it makes the connection
                # again from scratch, which is exactly what a dropped socket needs.
                raise
            self.call_from_thread(self.notify, str(exc), severity="error")
            return
        self.call_from_thread(self._arrive, session, live)

    def _arrive(self, session, row: dict) -> None:
        from .detail import DetailScreen

        self.session = session
        # Switch rather than push: the screens underneath belong to the vCenter we just
        # left, and refreshing one of them would ask the wrong server.
        self.switch_screen(ExplorerScreen())
        self.push_screen(DetailScreen(row))

    def action_logs(self) -> None:
        from .logs import LogScreen

        # Not while one is already open: F12 is also the close key, and pushing a second
        # copy makes the first press look like it did nothing.
        if isinstance(self.screen, LogScreen):
            return
        self.push_screen(LogScreen())


def run(state, *, mouse: bool | None = None) -> None:
    """Entry point from the CLI.

    A missing or unreachable environment is not an error here: the app starts on the
    environment manager so it can be fixed in place. ``ZCLI_VSPHERE_DEMO`` swaps in the
    documented fixture inventory, which is what the snapshot suite uses.
    """
    import os

    from .. import config
    from ..errors import ZcliError

    # Passed to Textual rather than handled here: with `mouse=False` the driver never
    # writes the tracking sequences at all, so the terminal keeps the mouse — its own
    # selection, its own scrollback, its own middle-click paste. Anything this app did to
    # "ignore" mouse events would still have taken them away from the terminal first.
    #
    # `--no-mouse` for one run, the F10 setting for every run after it: the flag decides
    # when it is given and the setting decides when it is not, which is the precedence
    # every other flag in this tool follows.
    mouse = config.settings().mouse if mouse is None else mouse

    if os.environ.get("ZCLI_VSPHERE_DEMO"):
        from ..demo import DemoSession

        ZcliApp(DemoSession()).run(mouse=mouse)
        return

    try:
        session = state.session()
    except ZcliError:
        session = None
    ZcliApp(session).run(mouse=mouse)
