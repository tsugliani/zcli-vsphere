"""The object as vCenter holds it, rather than as this tool presents it.

Every other pane answers "what should I know about this VM". This one answers "what *is*
this VM" — the VMODL type, every property with its declared type, and what is actually in
each one right now. It is the pane you open when a curated view cannot help: to find out
what a field is really called before scripting it, to see why a value on screen differs
from the API, or to find out that a property is not empty but refused.

A tree with two ways in, because a whole VM opened at once is more than a terminal can
hold. `→` expands a row in place, keeping its neighbours in view — the right move for a
quick look inside. `Enter` re-roots the tree on the selected row, so the pane shows that
subtree alone, back at the left margin: the right move once you know where you are going,
and what stops a deep branch from indenting itself off the side of the screen. `←`
collapses, steps out to the row above, and then walks back up the roots you came through.

Opening costs nothing. The whole object arrives in one batched read, so expanding
`config.hardware.device.3` is walking a structure already in memory.

A managed object is the exception, and is fetched when opened. A VM's `parent` or a host's
`vm` list holds real objects whose properties are each a round trip; opening one runs a
fresh batched read for that object and grafts the result in, which is the cheap way to
walk from a VM to its folder to its datacenter without leaving the pane.
"""

from __future__ import annotations

from dataclasses import dataclass

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from .. import inspection, inventory, theme
from ..errors import fault_text
from . import resilient
from .widgets import PaneBar, pane_hints, pane_title, spinner_frame, wait_begin, wait_end, waiting

# How much of a line the name and its type may take before the values start. A property
# name plus a fully-qualified VMODL type runs to 50 characters and the values are the part
# being read, so the column is capped and the rare long one is allowed to be ragged.
HEAD_MAX = 52
# The value column starts seven cells past the head column (the cursor block, the marker
# and the gap), so a value has the body width less that. This stands in only for the first
# paint, before `#inspect-list` has a measured size — the 108-cell modal, less its border,
# padding and scrollbar.
INSPECT_FALLBACK = 100


@dataclass
class Row:
    """One visible line of the tree."""

    node: inspection.Node
    depth: int
    path: str
    # A row worth pressing Enter on: something inside it, or a managed object that can be
    # fetched. Kept as a field rather than recomputed per repaint because for a managed
    # object the answer depends on what has already been read.
    openable: bool
    expanded: bool
    loading: bool = False
    error: str | None = None


class InspectorScreen(ModalScreen[None]):
    """One managed object as a tree. Arrows move and open, Enter opens, ← collapses."""

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        # Two different things on purpose. `→` expands in place, as an arrow does in any
        # tree in this app; `Enter` re-roots on the selection, which is the answer to a
        # tree too wide and too deep to read at a terminal's width.
        Binding("right", "expand", "expand", show=False),
        Binding("enter", "zoom", "focus here", show=False),
        Binding("left", "back", "collapse / out", show=False),
        Binding("ctrl+y", "copy", "copy", show=False),
        # Uppercase, as `J` is in the copy pane: lowercase `m` is an object action on the
        # pane one layer out, and a key must not mean two things.
        Binding("M", "methods", "methods", show=False),
    ]

    def __init__(self, session, row: dict):
        super().__init__()
        self.session = session
        self.row = row
        # Usually the row itself; for a standard vSwitch, the host it is inspected through
        # (a vSwitch has no managed object of its own — see `_resolve`), so the header names
        # the host and the path names the switch.
        self._display_row = row
        self._open_into: str | None = None
        self.info: inspection.TypeInfo | None = None
        self.values: dict = {}
        self.refused: dict = {}
        self.error: str | None = None
        self.showing_methods = False
        self.methods_of: inspection.TypeInfo | None = None
        # Paths currently open, and what was read for the managed objects among them.
        # Keyed by path rather than by object: the same datastore can appear under two
        # properties, and opening one of them should not open the other.
        self.expanded: set[str] = set()
        self.fetched: dict[str, list[inspection.Node]] = {}
        self.failed: dict[str, str] = {}
        # Not `loading`, which it was: that is Textual's reactive on every widget, and a
        # screen that sets it summons the framework's indicator over the whole terminal.
        self.reading_paths: set[str] = set()
        # What the tree is currently rooted on, innermost last: a base path, the rows at
        # it, and the cursor to restore when we come back out. The first entry is the
        # object the pane was opened on and is never popped.
        self.roots: list[tuple[str, list[inspection.Node], int]] = []
        # A managed object asked for with Enter rather than →: the read is in flight and
        # the answer should re-root rather than expand. Without this the pane quietly does
        # the other thing, which is the kind of near-miss nobody reports and everybody
        # notices.
        self.zoom_when_read: str | None = None
        self.rows: list[Row] = []
        self.cursor = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="inspect", classes="pane-modal"):
            yield PaneBar(pane_title(self._title()), id="inspect-title",
                          classes="pane-title")
            body = VerticalScroll(Static(id="inspect-list"), id="inspect-body",
                                  classes="pane-body")
            body.can_focus = False
            yield body
            yield PaneBar(self._hints(), id="inspect-hint", classes="pane-hints")

    def on_mount(self) -> None:
        wait_begin(self, self._paint)
        self._paint()
        self._load()

    # ── reading ──────────────────────────────────────────────────────────────

    def _resolve(self):
        """The managed object to inspect, the row whose identity heads the pane, and a path
        to open straight into.

        A standard vSwitch has no managed object of its own — vSphere keeps it as a data
        object inside its host's configuration — so inspecting one means inspecting the
        *host* and opening into `config.network.vswitch`, where the switch and its siblings
        actually live. That is the thing somebody asking to inspect a vSwitch wants to see.
        """
        obj = inspection.object_of(self.session, self.row)
        if obj is not None or self.row.get("tag") != "vss":
            return obj, self.row, None
        host_ref = self.row.get("_host_moref")
        for host in inventory.rows_for(self.session, "h"):
            if host.get("moref") == host_ref:
                host_obj = inspection.object_of(self.session, host)
                if host_obj is not None:
                    return host_obj, host, "config.network.vswitch"
                break
        return None, self.row, None

    @work(thread=True, exclusive=True)
    @resilient.guarded
    def _load(self) -> None:
        """The root object: one describe (no network) and one batched read."""
        obj, display, open_into = self._resolve()
        if obj is None:
            self.app.call_from_thread(self._loaded, None, {}, {}, self._nothing_to_inspect())
            return
        try:
            info = inspection.describe(obj)
            values, refused = inspection.read(self.session, obj,
                                              [p.name for p in info.props])
        except Exception as exc:  # noqa: BLE001 - a pane must not take the app with it
            if resilient.transient(exc):
                raise  # the guard remakes the session and reads again
            # A vSwitch opened through its host, where the host cannot be read (the demo
            # fixture has no property collector): explain rather than show the raw fault.
            # `self.row` is still the vSwitch, so the message and the header stay about it.
            fallback = self._nothing_to_inspect() if open_into else fault_text(exc)
            self.app.call_from_thread(self._loaded, None, {}, {}, fallback)
            return
        self._display_row, self._open_into = display, open_into
        self.app.call_from_thread(self._loaded, info, values, refused, None)

    def _nothing_to_inspect(self) -> str:
        """Why a row has no managed object, said usefully rather than as "no object".

        A standard vSwitch is the case that reaches here in normal use: vSphere models it
        as a data object inside its host's configuration, not as a managed object with a
        moref of its own, so this window — which reads VMODL managed objects — has nothing
        to open. Its settings are on the detail page; the raw form lives under the host.
        """
        if self.row.get("tag") == "vss":
            return ("a standard vSwitch is part of its host's configuration, not a managed "
                    "object with properties of its own — nothing for this window to read. "
                    "Its settings are on the detail page; inspect the host to see the raw "
                    "form under config.network.vswitch")
        return "no managed object on this row"

    def _loaded(self, info, values, refused, error) -> None:
        if not self.reading_paths:
            wait_end(self)
        self.info, self.values, self.refused, self.error = info, values, refused, error
        self.methods_of = info
        self.cursor = 0
        self.roots = [("", self._root_nodes(), 0)]
        # Opened through a host into `config.network.vswitch`: expand every step of the path
        # so the pane lands on the switches rather than at the top of a host. The steps are
        # data objects already read with the host, so this opens nothing over the network.
        if info is not None and self._open_into:
            parts = self._open_into.split(".")
            for depth in range(1, len(parts) + 1):
                self.expanded.add(".".join(parts[:depth]))
        self._rebuild()
        if self._open_into:
            for index, drawn in enumerate(self.rows):
                if drawn.path == self._open_into:
                    self.cursor = index
                    self._paint()
                    break

    @work(thread=True)
    @resilient.guarded
    def _fetch(self, path: str, obj) -> None:
        """A managed object met in the tree, read the same way the root was."""
        try:
            info = inspection.describe(obj)
            values, refused = inspection.read(self.session, obj,
                                              [p.name for p in info.props])
            nodes = [
                inspection.Node(label=prop.name, type_name=prop.type_name,
                                value=values.get(prop.name),
                                refused=refused.get(prop.name))
                for prop in info.props
            ]
        except Exception as exc:  # noqa: BLE001 - one branch failing is not the pane
            if resilient.transient(exc):
                raise  # the guard remakes the session and reads the branch again
            self.app.call_from_thread(self._fetched, path, None, fault_text(exc))
            return
        self.app.call_from_thread(self._fetched, path, nodes, None)

    def _fetched(self, path: str, nodes, error) -> None:
        self.reading_paths.discard(path)
        if not self.reading_paths:
            wait_end(self)
        if error:
            self.failed[path] = error
            self.zoom_when_read = None
            self._rebuild()
            return
        self.fetched[path] = nodes
        if self.zoom_when_read == path:
            self.zoom_when_read = None
            self.roots.append((path, nodes, self.cursor))
            self.cursor = 0
        else:
            self.expanded.add(path)
        self._rebuild()

    # ── the tree ─────────────────────────────────────────────────────────────

    def _root_nodes(self) -> list[inspection.Node]:
        if self.info is None:
            return []
        return [
            inspection.Node(label=prop.name, type_name=prop.type_name,
                            value=self.values.get(prop.name),
                            refused=self.refused.get(prop.name))
            for prop in self.info.props
        ]

    def _children(self, node: inspection.Node, path: str) -> list[inspection.Node]:
        """What is under a row: in memory for data, fetched for a managed object."""
        if isinstance(node.value, inspection.ManagedObject):
            return self.fetched.get(path, [])
        return inspection.children(node.value)

    def _openable(self, node: inspection.Node) -> bool:
        if node.refused:
            return False
        if isinstance(node.value, inspection.ManagedObject):
            return True
        return bool(inspection.children(node.value))

    def _flatten(self, nodes: list[inspection.Node], depth: int, prefix: str,
                 out: list[Row]) -> None:
        for node in nodes:
            path = f"{prefix}.{node.label}" if prefix else node.label
            expanded = path in self.expanded
            out.append(Row(node=node, depth=depth, path=path,
                           openable=self._openable(node), expanded=expanded,
                           loading=path in self.reading_paths, error=self.failed.get(path)))
            if expanded:
                self._flatten(self._children(node, path), depth + 1, path, out)

    def _rebuild(self) -> None:
        rows: list[Row] = []
        if self.roots:
            base, nodes, _mark = self.roots[-1]
            self._flatten(nodes, 0, base, rows)
        self.rows = rows
        self.cursor = max(0, min(self.cursor, len(rows) - 1))
        self._paint()

    # ── painting ─────────────────────────────────────────────────────────────

    def _title(self) -> str:
        name = self._display_row.get("name", "?")
        moref = self._display_row.get("moref", "")
        # The moref belongs in the header: it is the identifier every API call and every
        # script uses, and an inspector that made you go and find it elsewhere would be
        # missing the point of itself.
        head = f"{name} · {moref}" if moref else name
        if self.showing_methods:
            return f"{head} · methods of {self.methods_of.name if self.methods_of else '?'}"
        here = self.rows[self.cursor].path if self.rows else ""
        return f"{head} · {here}" if here else head

    def _hints(self) -> Text:
        if self.info is None:
            return pane_hints(("", "reading…"))
        if self.showing_methods:
            return pane_hints(("M", "properties"), ("^Y", "copy"), ("q/esc", "close"))
        return pane_hints(("→", "expand"), ("⏎", "focus here"), ("←", "collapse / out"),
                          ("↑↓", "move"), ("M", "methods"), ("^Y", "copy"),
                          ("q/esc", "close"))

    def _paint(self) -> None:
        self.query_one("#inspect-title", PaneBar).update(pane_title(self._title()))
        self.query_one("#inspect-hint", PaneBar).update(self._hints())
        self.query_one("#inspect-list", Static).update(self._body())
        self.call_after_refresh(self._follow_cursor)

    def _follow_cursor(self) -> None:
        """Keep the selected line on screen.

        Reported: walking down a long object left the cursor below the fold, with the pane
        sitting still and the mouse wheel the only way to catch up. The body is one
        rendered block of one-line rows, so a row index and a scroll offset are the same
        unit.
        """
        try:
            body = self.query_one("#inspect-body", VerticalScroll)
        except Exception:  # noqa: BLE001 - painted before the pane finished mounting
            return
        top = body.scroll_offset.y
        height = max(1, body.size.height)
        if self.cursor < top:
            body.scroll_to(y=self.cursor, animate=False)
        elif self.cursor >= top + height:
            body.scroll_to(y=self.cursor - height + 1, animate=False)

    def _body(self) -> Text:
        if self.error:
            return Text(f"\n  {self.error}\n", style=theme.ORANGE)
        if self.info is None:
            out = Text("\n  ")
            out.append_text(waiting("reading the object"))
            out.append("\n")
            return out
        if self.showing_methods:
            return self._methods_body()
        if not self.rows:
            return Text("\n  nothing to show\n", style=theme.MUTED)

        # Two columns, not three. The declared type rides with the name it belongs to —
        # `rootFolder(Folder)` — because a column of its own is a column's worth of space
        # taken from the values, which are the part being read.
        def head(row: Row) -> str:
            return f"{row.node.label}({row.node.type_name})"

        # Measured across what is on screen, indentation included, so opening a branch
        # does not shift the columns of everything above it — but capped, because one
        # `vim.CustomFieldsManager.FieldDef[]` should not push every value on the screen
        # off the right-hand side. A head longer than the cap keeps its full name and
        # takes its value with it.
        width = min(HEAD_MAX, max(len(head(r)) + r.depth * 2 for r in self.rows))
        # The value fills what the body leaves after the head column and the seven cells
        # ahead of it, cut only at that edge — a wider pane shows more of a long value.
        measured = self.query_one("#inspect-list", Static).content_size.width
        value_cap = max(24, (measured or INSPECT_FALLBACK) - width - 7)
        out = Text()
        for index, row in enumerate(self.rows):
            selected = index == self.cursor
            node = row.node
            out.append(f" {theme.CURSOR if selected else ' '} ", style=theme.AMBER)
            # The marker carries the state: closed, open, or nothing to open.
            marker = ("▾ " if row.expanded else "▸ ") if row.openable else "  "
            out.append("  " * row.depth + marker, style=theme.LINE)
            out.append(node.label,
                       style=theme.INK if selected or node.value is not None else theme.MUTED)
            # Dimmer than the name: it is what the field *could* hold, beside what it does.
            out.append(f"({node.type_name})", style=theme.LINE)
            out.append(" " * max(2, width - row.depth * 2 - len(head(row)) + 2))
            if row.loading:
                out.append(f"{spinner_frame().plain} reading…\n", style=theme.MUTED)
                continue
            if row.error:
                out.append(f"⨯ {row.error}\n", style=theme.ORANGE)
                continue
            out.append(node.preview(value_cap),
                       style=theme.ORANGE if node.refused else theme.AMBER)
            out.append("\n")
        return out

    def _methods_body(self) -> Text:
        info = self.methods_of
        if info is None:
            return Text("\n  no type selected\n", style=theme.MUTED)
        out = Text()
        for method in info.methods:
            out.append(f"   {method.signature()}\n", style=theme.INK)
            if method.privilege:
                out.append(f"      needs {method.privilege}\n", style=theme.MUTED)
        return out

    # ── moving ───────────────────────────────────────────────────────────────

    def _move(self, by: int) -> None:
        if not self.rows:
            return
        self.cursor = max(0, min(self.cursor + by, len(self.rows) - 1))
        self._paint()

    def action_next(self) -> None:
        self._move(1)

    def action_prev(self) -> None:
        self._move(-1)

    def _needs_reading(self, row: Row, *, then_zoom: bool = False) -> bool:
        """A managed object nobody has read yet. Starts the read and says so."""
        if not isinstance(row.node.value, inspection.ManagedObject):
            return False
        if row.path in self.fetched:
            return False
        if row.path not in self.reading_paths:
            self.reading_paths.add(row.path)
            wait_begin(self, self._paint)
            self.failed.pop(row.path, None)
            self.zoom_when_read = row.path if then_zoom else None
            self._rebuild()
            self._fetch(row.path, row.node.value)
        return True

    def action_expand(self) -> None:
        """Open the row in place, keeping everything beside it in view."""
        if self.showing_methods or not self.rows:
            return
        row = self.rows[self.cursor]
        if not row.openable or self._needs_reading(row):
            return
        if row.expanded:
            # Already open: step into it, which is what a second press should do.
            self._move(1)
            return
        self.expanded.add(row.path)
        self._rebuild()

    def action_zoom(self) -> None:
        """Re-root the tree on this row, so its subtree starts at the left margin.

        A VM opened whole is more than a terminal holds, and a branch four levels down is
        indented far enough to wrap. Focusing on it drops everything above out of view —
        deliberately: `←` walks back out through the roots you came through.
        """
        if self.showing_methods or not self.rows:
            return
        row = self.rows[self.cursor]
        if not row.openable or self._needs_reading(row, then_zoom=True):
            return
        kids = self._children(row.node, row.path)
        if not kids:
            return
        self.roots.append((row.path, kids, self.cursor))
        self.cursor = 0
        self._rebuild()

    def action_back(self) -> None:
        """Close this row, step out to the row above it, then out of this root."""
        if self.showing_methods or not self.rows:
            return
        row = self.rows[self.cursor]
        if row.expanded:
            # Everything beneath it closes too: reopening a branch to find it half open
            # from three visits ago is a pane remembering something nobody asked it to.
            self.expanded = {p for p in self.expanded
                             if p != row.path and not p.startswith(f"{row.path}.")}
            self._rebuild()
            return
        base = self.roots[-1][0] if self.roots else ""
        parent = row.path.rsplit(".", 1)[0] if "." in row.path else ""
        if parent and parent != base:
            for index, other in enumerate(self.rows):
                if other.path == parent:
                    self.cursor = index
                    self._paint()
                    return
        if len(self.roots) > 1:
            # Out of this root and back to the row it was entered from, which is where
            # the eye already is.
            _base, _nodes, mark = self.roots.pop()
            self.cursor = mark
            self._rebuild()

    def action_methods(self) -> None:
        """The operations — of the object under the cursor, when that is one.

        Walking to a VM's `parent` and asking what a Folder can do is the natural next
        question, and describing a type costs nothing.
        """
        if self.info is None:
            return
        if not self.showing_methods and self.rows:
            value = self.rows[self.cursor].node.value
            self.methods_of = (inspection.describe(value)
                               if isinstance(value, inspection.ManagedObject) else self.info)
        self.showing_methods = not self.showing_methods
        self._paint()

    def action_copy(self) -> None:
        """The path and what is in it — the two things you came here to paste."""
        from .detail import CopyScreen

        if self.info is None:
            return
        items = [("type", self.info.name), ("moref", self.row.get("moref", "")),
                 ("path", self.row.get("path", ""))]
        if not self.showing_methods and self.rows:
            row = self.rows[self.cursor]
            # First, because it is what this pane is for: the property path a script
            # needs, spelled the way vCenter spells it.
            items = [("property", row.path), ("value", row.node.preview(width=0)),
                     ("declared type", row.node.type_name), *items]
        self.app.push_screen(CopyScreen(f"inspector · {self.row.get('name', '?')}", items))

    def action_close(self) -> None:
        self.dismiss(None)
