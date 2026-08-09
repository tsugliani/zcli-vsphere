"""The object as vCenter holds it, rather than as this tool presents it.

Every other pane answers "what should I know about this VM". This one answers "what *is*
this VM" — the VMODL type, every property with its declared type, and what is actually in
each one right now. It is the pane you open when a curated view cannot help: to find out
what a field is really called before scripting it, to see why a value on screen differs
from the API, or to find out that a property is not empty but refused.

Descending is free. The whole object arrives in one batched read, so walking down into
`config.hardware.device.3` is walking a structure already in memory — no round trip per
level, which is what makes this usable rather than a sequence of pauses.

Managed objects are deliberately a leaf. A VM's `datastore` is a list of real objects, and
opening one by attribute access would fetch every one of its properties a round trip at a
time; inspecting it is a new inspection, asked for and batched like the first.
"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from .. import inspection, theme
from ..errors import fault_text
from .widgets import PaneBar, pane_hints, pane_title


class InspectorScreen(ModalScreen[None]):
    """One managed object, opened up. Arrows move, Enter descends, ← comes back."""

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        Binding("enter", "descend", "open", show=False),
        Binding("left", "ascend", "back", show=False),
        Binding("ctrl+y", "copy", "copy", show=False),
        # Uppercase, as `J` is in the copy pane: lowercase `m` is an object action on the
        # pane one layer out, and a key must not mean two things.
        Binding("M", "methods", "methods", show=False),
    ]

    def __init__(self, session, row: dict):
        super().__init__()
        self.session = session
        self.row = row
        self.info: inspection.TypeInfo | None = None
        self.values: dict = {}
        self.refused: dict = {}
        self.error: str | None = None
        self.showing_methods = False
        # Where we are: one entry per level, each a breadcrumb and the rows at it. The
        # root is rebuilt on load; everything below it is derived from values in hand.
        # (breadcrumb, rows at this level, the value the level was opened from). The
        # value is carried because a level can legitimately have nothing inside it, and
        # then the only useful thing to show is the value itself.
        self.stack: list[tuple[str, list[inspection.Node], object]] = []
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
        self._paint()
        self._load()

    # ── loading ──────────────────────────────────────────────────────────────

    @work(thread=True, exclusive=True)
    def _load(self) -> None:
        """One describe (no network) and one batched read (one round trip)."""
        obj = self.row.get("obj")
        if obj is None:
            self.app.call_from_thread(self._loaded, None, {}, {}, "no object on this row")
            return
        try:
            info = inspection.describe(obj)
            values, refused = inspection.read(self.session, obj,
                                              [p.name for p in info.props])
        except Exception as exc:  # noqa: BLE001 - a pane must not take the app with it
            self.app.call_from_thread(self._loaded, None, {}, {}, fault_text(exc))
            return
        self.app.call_from_thread(self._loaded, info, values, refused, None)

    def _loaded(self, info, values, refused, error) -> None:
        self.info, self.values, self.refused, self.error = info, values, refused, error
        self.stack = [("", self._root_nodes(), None)]
        self.cursor = 0
        self._paint()

    def _root_nodes(self) -> list[inspection.Node]:
        if self.info is None:
            return []
        return [
            inspection.Node(label=prop.name, type_name=prop.type_name,
                            value=self.values.get(prop.name),
                            refused=self.refused.get(prop.name))
            for prop in self.info.props
        ]

    # ── what is on screen ────────────────────────────────────────────────────

    @property
    def path(self) -> str:
        return self.stack[-1][0] if self.stack else ""

    @property
    def nodes(self) -> list[inspection.Node]:
        return self.stack[-1][1] if self.stack else []

    def _title(self) -> str:
        name = self.row.get("name", "?")
        if self.showing_methods:
            return f"{name} · methods"
        return f"{name} · {self.path}" if self.path else f"{name} · object inspector"

    def _hints(self) -> Text:
        if self.showing_methods:
            return pane_hints(("M", "properties"), ("^Y", "copy"), ("esc", "close"))
        return pane_hints(("⏎", "open"), ("←", "back"), ("↑↓", "move"),
                          ("M", "methods"), ("^Y", "copy"), ("esc", "close"))

    def _paint(self) -> None:
        self.query_one("#inspect-title", PaneBar).update(pane_title(self._title()))
        self.query_one("#inspect-hint", PaneBar).update(self._hints())
        self.query_one("#inspect-list", Static).update(self._body())

    def _body(self) -> Text:
        if self.error:
            return Text(f"\n  {self.error}\n", style=theme.ORANGE)
        if self.info is None:
            return Text("\n  reading…\n", style=theme.MUTED)
        if self.showing_methods:
            return self._methods_body()
        return self._nodes_body()

    def _nodes_body(self) -> Text:
        out = Text()
        nodes = self.nodes
        if not self.stack:
            return Text("\n  nothing to show\n", style=theme.MUTED)
        if not nodes:
            return Text(f"\n  {inspection.preview(self._current_value())}\n", style=theme.INK)

        labels = max(len(n.label) for n in nodes)
        types = max(len(n.type_name) for n in nodes)
        for index, node in enumerate(nodes):
            selected = index == self.cursor
            out.append(f" {theme.CURSOR if selected else ' '} ", style=theme.AMBER)
            out.append(f"{node.label:<{labels}}  ",
                       style=theme.INK if selected or node.value is not None else theme.MUTED)
            out.append(f"{node.type_name:<{types}}  ", style=theme.LINE)
            out.append(node.preview(),
                       style=theme.ORANGE if node.refused else theme.AMBER)
            # The affordance: a row you can open says so, rather than teaching by Enter.
            out.append("  ›\n" if node.container else "\n", style=theme.MUTED)
        return out

    def _methods_body(self) -> Text:
        out = Text()
        for method in self.info.methods:
            out.append(f"   {method.signature()}\n", style=theme.INK)
            if method.privilege:
                out.append(f"      needs {method.privilege}\n", style=theme.MUTED)
        return out

    def _current_value(self):
        """The value this level was opened from, for a level with nothing inside it."""
        return self.stack[-1][2] if self.stack else None

    # ── moving ───────────────────────────────────────────────────────────────

    def _move(self, by: int) -> None:
        if not self.nodes:
            return
        self.cursor = max(0, min(self.cursor + by, len(self.nodes) - 1))
        self._paint()

    def action_next(self) -> None:
        self._move(1)

    def action_prev(self) -> None:
        self._move(-1)

    def action_descend(self) -> None:
        """Open the row under the cursor. Free — the subtree is already here."""
        if self.showing_methods or not self.nodes:
            return
        node = self.nodes[self.cursor]
        kids = inspection.children(node.value)
        if not kids:
            return
        step = node.label if not self.path else f"{self.path}.{node.label}"
        self.stack.append((step, kids, node.value))
        self.cursor = 0
        self._paint()

    def action_ascend(self) -> None:
        """Back up one level. At the root there is nowhere to go, and `esc` closes."""
        if len(self.stack) > 1:
            self.stack.pop()
            self.cursor = 0
            self._paint()

    def action_methods(self) -> None:
        if self.info is None:
            return
        self.showing_methods = not self.showing_methods
        self._paint()

    def action_copy(self) -> None:
        """The path and what is in it — the two things you came here to paste."""
        from .detail import CopyScreen

        if self.info is None:
            return
        items = [("type", self.info.name), ("moref", self.row.get("moref", "")),
                 ("path", self.row.get("path", ""))]
        if not self.showing_methods and self.nodes:
            node = self.nodes[self.cursor]
            where = node.label if not self.path else f"{self.path}.{node.label}"
            # First, because it is what this pane is for: the property path a script
            # needs, spelled the way vCenter spells it.
            items = [("property", where), ("value", node.preview()),
                     ("declared type", node.type_name), *items]
        self.app.push_screen(CopyScreen(f"inspector · {self.row.get('name', '?')}", items))

    def action_close(self) -> None:
        self.dismiss(None)
