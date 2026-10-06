"""Small chrome widgets: the header line, the identity line, and the key hints.

Textual's own Header and Footer are taller and styled to their own conventions. The
documented look is one line each, so these are plain one-line Statics that render a Rich
``Text`` — which also means the CLI and TUI share the same colour names.
"""

from __future__ import annotations

from time import monotonic

from rich.spinner import Spinner as RichSpinner
from rich.text import Text
from textual.binding import Binding
from textual.message import Message
from textual.widgets import Static

from .. import theme


class HeaderBar(Static):
    """``[ zcli-vsphere ] env cloud · host · ● connected            <right>``"""

    def __init__(self, session=None, right: str = "", **kw):
        super().__init__(**kw)
        self._session = session
        self._right = right

    def render(self) -> Text:
        line = Text()
        line.append(" zcli-vsphere ", style=f"bold {theme.BAR} on {theme.AMBER}")
        env = getattr(self._session, "env", None)
        if env is None:
            line.append("  no environment connected", style=theme.ORANGE)
        else:
            line.append(" env ", style=theme.MUTED)
            line.append(env.name, style=theme.ENV)
            line.append(" · ", style=theme.MUTED)
            line.append(env.host, style=theme.INK)
            line.append(" · ", style=theme.MUTED)
            line.append(f"{theme.ON} connected", style=theme.GREEN)

        # Right-align the trailing note by padding to the available width.
        if self._right:
            pad = max(1, self.size.width - line.cell_len - len(self._right) - 1)
            line.append(" " * pad)
            line.append(self._right, style=theme.MUTED)
        return line


class IdLine(Static):
    """Both identifiers for the current selection, always visible.

    A power user pastes a moref into a REST call or a ticket, so it does not live behind
    a keystroke — and the path is what makes a tree position copy-pasteable.
    """

    def __init__(self, **kw):
        super().__init__(**kw)
        self._moref = ""
        self._path = ""

    def set_object(self, moref: str, path: str) -> None:
        self._moref, self._path = moref, path
        self.refresh()

    def render(self) -> Text:
        if not self._moref and not self._path:
            return Text("")
        # The moref and the path, and no keys. This line used to end with
        # `y yank path  Y yank moref` — two keys nothing had bound since Ctrl+Y replaced
        # them with a pane listing everything copyable. On Advanced Search, whose filter
        # is always focused, pressing either simply typed a letter into it.
        #
        # The footer of every screen that shows this line names `^Y identifiers`, which is
        # where a key hint belongs; saying it twice on one screen is noise, and saying it
        # twice is how one of the two goes stale.
        line = Text(" ")
        # Padded to the moref, with a gutter, not to a constant: `dvportgroup-11738` is
        # seventeen characters, and at fifteen it ran straight into the path.
        line.append(f"{self._moref:<{max(15, len(self._moref) + 2)}}", style=theme.MOREF)
        line.append(self._path, style=theme.MUTED)
        return line


class PaneBar(Static):
    """A full-width bar: the title at the top of a pane, or the hints at the bottom.

    A plain `Static` renders exactly the text it is given, so the coloured background of a
    header stopped where the header's words did — a stub of colour at the top left of an
    otherwise plain box, and the same at the bottom. A bar that ends mid-pane reads as a
    rendering fault, which is what it was.

    Padded here rather than by the callers, because the callers do not know how wide the
    pane will be: it sizes itself to its content and the terminal it is drawn in.
    """

    def __init__(self, content=None, **kw):
        super().__init__(content if content is not None else Text(""), **kw)
        self._content = content if content is not None else Text("")

    def update(self, content) -> None:  # noqa: D102 - Static's own contract
        self._content = content
        super().update(content)
        self.refresh()

    def render(self) -> Text:
        text = self._content if isinstance(self._content, Text) else Text(str(self._content))
        # The width the text is drawn into, less this widget's own padding.
        room = max(0, self.size.width - self.styles.padding.left - self.styles.padding.right)
        if text.cell_len >= room:
            return text
        padded = text.copy()
        padded.append(" " * (room - text.cell_len))
        return padded


class KeyHints(Static):
    """``key label  key label`` — amber keys, muted labels, one line."""

    def __init__(self, hints: list[tuple[str, str]] | None = None, **kw):
        super().__init__(**kw)
        self._hints = hints or []

    def set_hints(self, hints: list[tuple[str, str]]) -> None:
        """Replace what the bar promises. Used where a screen is borrowed for a different
        job — the compute picker is the explorer, but Enter selects rather than opens, and
        a footer that says otherwise is worse than no footer."""
        self._hints = hints
        self.refresh()

    def render(self) -> Text:
        # Through `pane_hints`, not beside it: this bar and a popup's footer were two
        # renderings of the same idea with different spacing — two spaces between pairs
        # here, three there — so a pane opened over a screen changed the rhythm of the
        # line at the bottom of the terminal.
        return pane_hints(*self._hints)


class Toggle(Static, can_focus=True):
    """A checkbox whose state is a glyph, not a colour: ``[x]`` or ``[ ]``.

    Textual's own ``Checkbox`` draws ``▐X▌`` in both states and distinguishes them purely by
    the X's colour. That is ambiguous on a dark terminal, invisible to a colourblind reader,
    and it actively misled during testing: an environment with TLS verification *off* looked
    checked. ``[x]`` versus ``[ ]`` cannot be misread, and it is the box every other list in
    the app draws — the wizard's host step, the template gutter, a multi-pick. **This is the
    only checkbox in the app**; a guard fails the build if the framework's is imported.

    The focused one carries the cursor, in the cell the box would otherwise pad with. Space
    acts on whatever has focus, and a form of boolean rows with no cursor on any of them is
    a form where space appears to do nothing — which is exactly how it was reported.
    """

    BINDINGS = [
        # `space` toggles; `enter` deliberately does not. A toggle lives inside a form, and
        # swallowing enter meant that tabbing onto one silently disarmed the form's own
        # submit — the key did something, just not the thing the footer promised.
        Binding("space", "toggle_value", "toggle", show=False),
    ]

    def __init__(self, label: str, *, value: bool = False, **kw):
        super().__init__(**kw)
        self.label = label
        self._value = value

    @property
    def value(self) -> bool:
        return self._value

    @value.setter
    def value(self, new: bool) -> None:
        self._value = bool(new)
        self.refresh()

    def action_toggle_value(self) -> None:
        self.value = not self._value

    def on_click(self) -> None:
        self.action_toggle_value()

    def render(self) -> Text:
        focused = self.has_focus
        out = Text(theme.CURSOR if focused else " ", style=theme.AMBER)
        out.append("[", style=theme.MUTED)
        out.append(theme.CHECK if self._value else " ",
                   style=theme.AMBER if self._value else theme.MUTED)
        out.append("] ", style=theme.MUTED)
        out.append(self.label, style=theme.INK if focused else theme.MUTED)
        # No trailing `yes` / `no`. It was here so the state did not depend on colour,
        # which is a real rule and one the mark already satisfies: `[x]` and `[ ]` differ
        # in shape, not in hue. What the word added was a second answer to a question the
        # box on the left had already answered, in a colour that made the redundant half
        # the loudest thing on the row — and `zcli_toggle` is specified as a cursor, a
        # mark and a label, and nothing else.
        return out


class Choice(Static, can_focus=True):
    """One value from a list, chosen with <kbd>Enter</kbd>.

    Cycling with the arrows was the first design and it was wrong: fine at three options,
    useless at the twelve datastores a production vCenter has, and it made the arrow keys
    mean something different here than everywhere else in the app. Enter opens the same
    picker the rest of the tool uses — filter as you type, arrows, click — and that is the
    only way a value changes.

    Empty is a legitimate value where a field is optional, which is why the list may start
    with one: a deploy with no datastore override means "wherever the template already is".
    """

    BINDINGS = [
        Binding("enter,space", "pick", "choose", show=False),
    ]

    class Changed(Message):
        """Posted when a value is chosen.

        Forms that read every field on submit need nothing from this. A form whose *later*
        fields depend on an earlier answer — the migration wizard cannot offer destination
        datastores before it knows the destination — needs to know the moment one changes.
        """

        def __init__(self, choice: Choice) -> None:
            super().__init__()
            self.choice = choice

    def __init__(self, label: str, options: list[str], *, value: str = "",
                 rows: list[dict] | None = None, tag: str = "", key: str = "name",
                 labels: list[str] | None = None, label_width: int = 16, **kw):
        super().__init__(**kw)
        self.label = label
        # The label column defaults to sixteen cells — every short field name fits it — but
        # a form whose labels are inventory names (the source networks in a deploy) sizes it
        # to the widest name it holds, so a portgroup is not cut to a constant on a pane that
        # had room for all of it.
        self.label_width = label_width
        self.options = options or [""]
        self.index = self.options.index(value) if value in self.options else 0
        # What the field shows, where that differs from what it means. A folder is chosen
        # by name — an operator knows which folder they want — but a clone is placed by
        # path, and a form full of `/dc/vm/Infrastructure/Templates` is a form of plumbing.
        #
        # Not `self.display`: that is Textual's own visibility property, and assigning a
        # list to it makes the widget fail to render with a CSS error.
        self.labels = labels
        # Inventory rows behind the names, so the picker can show where each object lives
        # rather than a bare list of strings — two datastores called "local" on different
        # hosts are otherwise a coin toss.
        self.rows = rows or []
        self.tag = tag
        self.key = key

    def action_pick(self) -> None:
        if not self.rows:
            return
        from .detail import ChildPicker

        rows = list(self.rows)
        if "" in self.options:
            # Optional fields keep a way back to unset, and it has to be in the list too —
            # otherwise the only route is to close the picker and cycle.
            rows = [{"tag": self.tag, "name": "— not specified —", "moref": "", "path": ""},
                    *rows]

        def chosen(row: dict | None) -> None:
            if row is None:
                return
            value = "" if row["moref"] == "" else row.get(self.key, "")
            if value in self.options:
                self.index = self.options.index(value)
                self.refresh()
                self.post_message(self.Changed(self))

        self.app.push_screen(
            ChildPicker(self.label, [(self.tag or "vm", rows)], subtitle="choose one"), chosen
        )

    @property
    def value(self) -> str:
        return self.options[self.index]

    def on_click(self) -> None:
        self.focus()
        self.action_pick()

    def render(self) -> Text:
        focused = self.has_focus
        # The same leading cursor cell `Toggle` draws, because the two are stacked in the
        # same forms and a column that marks the focused row on some of them is worse than
        # one that marks none.
        out = Text(theme.CURSOR if focused else " ", style=theme.AMBER)
        # A form that supplies its own label column passes an empty one here, and sixteen
        # cells of padding for a label that is not there pushed the value out of line with
        # every text field beside it.
        if self.label:
            out.append(f"{self.label:<{self.label_width}}",
                       style=theme.INK if focused else theme.MUTED)
        shown = (self.labels[self.index] if self.labels else self.value) or "—"
        width = 36 if self.label else 24
        out.append(f"{theme.elide(shown, width):<{width}}",
                   style=theme.AMBER if focused else theme.INK)
        # How many there are to choose from, and — when this field has focus — how.
        # The blank is not one of them: a field offering two datastores and an "leave it
        # alone" said "3 to choose from", which is a number an operator checks against
        # the vCenter and does not find.
        offered = sum(1 for option in self.options if option)
        if offered > 1:
            out.append(f"  {offered} to choose from", style=theme.MUTED)
        if focused:
            out.append("   ⏎", style=theme.AMBER)
        return out


# The views, in the order Tab walks them and the order the bar shows them. Here rather
# than in app.py because the panes need it too, and importing the app from a pane is a
# circular import waiting to happen.
# The views, in bar order. The digit keys are derived from this, so the bar and the
# shortcuts cannot disagree — they did, silently, for four snapshot tests.
#
# VMs, Hosts and vApps had their own flat views and no longer do: the explorer reaches all
# three through whichever hierarchy the question calls for, and a flat list of them was a
# second way to look at the same rows with fewer answers on it. Networks and Storage stay
# because their lists carry something the tree cannot — usage bars, VLANs, uplinks.
VIEW_BAR = (
    ("explorer", "Explorer"),
    ("pg", "Networks"),
    ("ds", "Storage"),
    ("alarms", "Alarms"),
    ("tasks", "Tasks"),
    # Last, and named for what it is: the one view you go to deliberately, when the
    # question is shaped rather than "where is this thing".
    ("search", "Advanced Search"),
)


# What a view lists *beside* its own type. Storage is the one, and it is here rather than
# in the screen for the same reason `VIEW_BAR` is: the bar and what each of its entries
# draws are one decision.
#
# A datastore cluster is not a datastore, and it was reachable only through the tree — the
# flat view that exists to say what a tree cannot showed six shares and no sign that three
# of them are placed by Storage DRS. One list, because they are one question: where can
# this VM go, and how full is it.
# The types a view lists beside its own, and what makes them a parent of the rows around
# them. `ds` groups under a datastore cluster by name — the row carries `_cluster`. `pg`
# groups under all three of its parents: a distributed switch (`vds`) by reference, a
# standard switch (`vss`) by name, and the host (`h`) that runs the standard switch — the
# host → switch → portgroup path the Networks lens draws, so a `vSwitch0` on three hosts
# appears under each of them rather than as three identical rows under nothing.
COMPANIONS: dict[str, tuple[str, ...]] = {"ds": ("pod",), "pg": ("vds", "vss", "h")}
GROUPED_BY: dict[str, str] = {"ds": "_cluster", "pg": "_switch_ref"}


class ViewBar(Static):
    """The views, as tags across the top, with the current one lit.

    Replaces the digits-only navigation. The keys still work, but nobody could learn them
    from a screen that never mentioned them — a row of names says both what exists and
    where you are, and Tab walks it.
    """

    def __init__(self, views: list[tuple[str, str]], current: str = "", **kw):
        super().__init__(**kw)
        self.views = views
        self.current = current
        # Where each tag ended up, filled in while drawing. Computed here rather than
        # re-derived in the click handler, because two pieces of arithmetic over the same
        # labels drift the moment one of them gains a space.
        self._hit: list[tuple[int, int, str]] = []

    def render(self) -> Text:
        out = Text(" ")
        self._hit = []
        x = 1
        for target, label in self.views:
            here = target == self.current
            # A lit tag rather than an underline: the terminal is the one place a
            # background colour reads unambiguously at a glance.
            out.append(f" {label} ",
                       style=f"bold {theme.BAR} on {theme.AMBER}" if here else theme.MUTED)
            out.append(" ")
            self._hit.append((x, x + len(label) + 2, target))
            x += len(label) + 3
        return out

    def on_click(self, event) -> None:
        """Click a tag to go there.

        The rows in every view respond to a mouse, so a bar of names that does not is a
        row of things that look like buttons and are not — which teaches an operator that
        the mouse does nothing here and costs the keyboard nothing to fix.

        Clicks land on this widget with `event.x` relative to it, and the bar has no
        padding of its own, so the ranges recorded while drawing are the ranges to test.
        """
        for start, end, target in self._hit:
            if start <= event.x < end:
                if target != self.current:
                    self.app.action_goto(target)
                event.stop()
                return


def checkbox(label: str, value: bool) -> Text:
    """A boolean as a box, not as the word "yes".

    The same `[x]` / `[ ]` the settings screen and the environment form use, so a boolean
    reads the same wherever it appears. A checked box is scannable down a column of rows in
    a way that a word never is, and it carries the state in the glyph rather than in colour
    alone — which is the whole reason the app does not use Textual's own checkbox.
    """
    out = Text()
    out.append("[", style=theme.MUTED)
    out.append(theme.CHECK if value else " ",
               style=theme.AMBER if value else theme.MUTED)
    out.append("] ", style=theme.MUTED)
    out.append(label, style=theme.INK if value else theme.MUTED)
    return out


def pane_title(text: str) -> Text:
    """The header line every popup carries."""
    return Text(f" {text}", style=f"bold {theme.INK}")


def size_columns(table, headers: tuple[str, ...], rows: list[list[Text]]) -> None:
    """Rebuild a table's columns, each sized to its widest cell.

    Fixed widths are a guess about somebody else's estate, and the guess is always a
    little too small: `administrator@cloud.zpod.io` is 27 characters against a guessed 26,
    and a provider's vCenter, named after the host it runs on, is 26 against a
    # guessed 21. Measuring
    the content cannot be wrong, and where the total does not fit, the table scrolls —
    which is Textual's job and not something to pre-empt by cutting the value.

    Written once here after the environment manager solved it and three other panes did
    not, each truncating something real.
    """
    table.clear(columns=True)
    widths = [
        max([len(headers[i])] + [len(row[i].plain) for row in rows] or [1])
        for i in range(len(headers))
    ]
    for header, width in zip(headers, widths, strict=True):
        table.add_column(Text(header, style=theme.MUTED), width=width)


def pane_hints(*pairs: tuple[str, str]) -> Text:
    """The footer line every popup carries: what each key does, in one style.

    Written as pairs rather than a sentence so the key is always in the same colour and
    the same position — a footer that reads differently per pane is one an operator stops
    reading.
    """
    out = Text(" ")
    for index, (key, what) in enumerate(pairs):
        if index:
            out.append("   ")
        out.append(key, style=theme.AMBER)
        out.append(f" {what}", style=theme.MUTED)
    return out


def type_marker(tag: str, icons: bool) -> Text:
    """The type cell. The implementation is in `objects`, because the command line draws
    the same marker and cannot import Textual to get it."""
    from ..objects import type_marker as shared

    return shared(tag, icons)


# One spinner for the whole app, so every "still working" mark turns at the same rate and
# in the same phase: two of them a few frames apart on one screen reads as two different
# kinds of waiting.
_SHARED = RichSpinner("dots")

# Ten frames, twelve a second: every frame shown, without repainting a table at the screen
# refresh rate for an animation nobody is studying.
SPIN_INTERVAL = 1 / 12


def spinner_frame(style: str = theme.CYAN) -> Text:
    """The spinner's current frame, for somewhere a widget cannot go — a table cell.

    Rich picks the frame from the clock, so this holds no state: the caller repaints on a
    timer and gets the next one. What stood here before was a fixed braille glyph, which
    is a picture of a spinner rather than a spinner.
    """
    frame = _SHARED.render(monotonic())
    return Text(frame.plain if isinstance(frame, Text) else str(frame), style=style)


class Spinner(Static):
    """Rich's :class:`rich.spinner.Spinner`, as a Textual widget.

    Textual has no widget for this. Its 42 built-ins include exactly two loading-related
    ones — ``LoadingIndicator`` and ``ProgressBar`` — and ``LoadingIndicator`` does not use
    Rich's spinner at all: it draws five dots and animates their *colour* through a
    gradient, which is invisible on a terminal without colour and unverifiable in a text
    snapshot.

    So this is the whole of the custom code, and it is the pattern Textual's own
    documentation gives for animating a Rich renderable: a ``Static`` that returns the
    renderable from ``render()``, plus ``auto_refresh`` to redraw it. The renderable picks
    its frame from the clock; the widget only has to be repainted often enough to see it.
    """

    DEFAULT_CSS = """
    Spinner {
        width: 100%;
        height: 100%;
        content-align: center middle;
        color: $text-muted;
    }
    /* Under content that is already on screen rather than over an empty pane: one line,
       where the next block will appear. A page that shows what it knows and spins for the
       rest was saying `reading the rest from the vCenter…` in grey — prose in the place
       everything else in the app puts this exact spinner. */
    Spinner.inline {
        width: 100%;
        height: 1;
        content-align: left middle;
        padding: 0 0 0 3;
    }
    """

    # 12 fps: the spinner has ten frames, so this shows every one without redrawing a pane
    # sixty times a second for an animation nobody is studying.
    RATE = 1 / 12

    def __init__(self, text: str = "loading", *, spinning: bool = True, **kw):
        super().__init__(**kw)
        self._spinner = RichSpinner("dots", text=f" {text} …", style=theme.CYAN)
        # `None`, not `0`: Textual divides by the interval, and zero is a ZeroDivisionError
        # from inside its own timer rather than a stopped one.
        self.auto_refresh = self.RATE if spinning else None

    def spin(self, on: bool) -> None:
        """Start or stop the animation, and show or hide the widget with it.

        A hidden spinner that keeps its timer is not free: the timer is work the app is
        always doing, so the app is never idle — which in a test means `pilot.pause()`
        waits for a quiet moment that will not come, and the whole suite hangs. Found
        exactly that way.
        """
        self.display = on
        self.auto_refresh = self.RATE if on else None

    def render(self):
        return self._spinner



class RowActions:
    """The three keys every screen with a row under a cursor offers: `^Y`, `g`, `x`.

    `ListScreen`, `ExplorerScreen` and `SearchScreen` each had their own copy — byte for
    byte, docstrings included, forty-four lines of it — and all three inherit `Screen`
    directly, so nothing stopped one of them drifting.

    A screen joins by defining `_current()`, returning the row under the cursor or `None`,
    which all three already had. Everything below is the same code they were each keeping.

    Providing an action is not binding it. The search view binds only `^Y` of the three,
    and deliberately: its filter box is always focused, so `g` and `x` are letters somebody
    is typing into a query. A mixin that also handed out bindings would have taken that
    decision away from the screen that made it.
    """

    def _current(self) -> dict | None:  # pragma: no cover - every user overrides this
        raise NotImplementedError

    def _sync_id(self) -> None:
        """Keep the identifier line under the table pointing at the row under the cursor."""
        row = self._current()
        line = self.query_one("#idline", IdLine)
        line.set_object(row["moref"], row["path"]) if row else line.set_object("", "")

    def action_identifiers(self) -> None:
        """Everything a script or a support ticket needs about this object, in one place.

        Paths, morefs, UUIDs, addresses — read rarely and never worth a key each, which is
        why they are here rather than spread across the pages that show the object.
        """
        from .. import pageview
        from .detail import CopyScreen

        row = self._current()
        if not row:
            return
        items = pageview.copyables(self.app.session, row)
        if not items:
            self.notify("nothing to copy on this object", severity="warning")
            return
        self.app.push_screen(CopyScreen(row.get("name", "?"), items, row=row))

    def action_related(self) -> None:
        """What surrounds the object under the cursor — the detail page's `g`, here.

        Through the same `related` rule the detail page uses, not a second implementation:
        two answers to "what is related to this" is exactly the drift the keymap exists to
        prevent, and the relations are a property of the object rather than of the screen
        that asked.
        """
        from .. import related as related_rule
        from .detail import ChildPicker, DetailScreen

        row = self._current()
        if not row:
            return
        try:
            groups = related_rule.related(self.app.session, row)
        except Exception:  # noqa: BLE001 - navigation must never break the tree
            groups = []
        if not groups:
            self.notify("nothing related to open from here", severity="warning")
            return
        self.app.push_screen(
            ChildPicker(row.get("name", "?"), groups, show_path=False),
            lambda chosen: self.app.push_screen(DetailScreen(chosen)) if chosen else None,
        )

    def action_actions(self) -> None:
        """Open the object with its actions already showing.

        Running an operation needs somewhere to report progress and failures, and that is
        the object's own page — so `x` from a list takes you there rather than acting on
        something you cannot see. One screen deeper, and the result lands where it belongs.
        """
        from .detail import DetailScreen

        row = self._current()
        if row:
            self.app.push_screen(DetailScreen(row, open_actions=True))


def key_hint(key: str, what: str) -> Text:
    """An inline shortcut, for keys that are not on the bottom bar.

    ``[b to expand disk groups]`` — brackets and prose muted, the key itself in the same
    amber every footer uses. The brackets matter: without them a hint reads as part of the
    heading it sits beside, which is exactly how the first version went unnoticed.
    """
    out = Text("[", style=theme.MUTED)
    out.append(key, style=f"bold {theme.AMBER}")
    out.append(f" to {what}]", style=theme.MUTED)
    return out


def keep_cursor_in_view(scroller, drawn: Text, *, slack: int = 1) -> None:
    """Scroll a hand-drawn list so the row carrying the cursor stays on screen.

    A list drawn into one `Static` has no cursor the scroller knows about: the arrows moved
    the `▸` down the text and the pane did not follow, so on a guest with two hundred
    processes the mark walked off the bottom and the operator moved blind. The palette kept
    its own line map for this; here the row is found by the glyph, at the start of the line
    where every chooser draws it, so any pane can call this after it updates its text —
    the process and file browsers, the NIC pane, the migration and mount choosers.

    `slack` keeps a line of context above and below, so a header or the next candidate
    stays in sight when the cursor reaches an edge.
    """
    lines = drawn.plain.split("\n")
    line = next((index for index, text in enumerate(lines) if theme.CURSOR in text[:6]), None)
    if line is None:
        return
    height = scroller.size.height or 0
    if height <= 1:
        return  # before the first layout there is nothing to scroll within
    top = scroller.scroll_offset.y
    if line < top + slack:
        scroller.scroll_to(y=max(0, line - slack), animate=False)
    elif line >= top + height - slack:
        scroller.scroll_to(y=line - height + 1 + slack, animate=False)


def waiting(what: str) -> Text:
    """`zcli_wait`: the spinner's current frame and what is being read, for the body of the
    pane doing the reading — `⠋ reading processes in zbox-35 …`.

    The caller repaints on `SPIN_INTERVAL` (`wait_begin`) so the frame turns, and stops
    when the answer lands (`wait_end`). Drawn inside the pane that waits and nowhere else:
    a spinner that covers the screen, another pane or the app says something is happening
    *somewhere*, which is the one thing a waiting pane must not say.
    """
    out = spinner_frame()
    out.append(f" {what} …", style=theme.MUTED)
    return out


def wait_begin(screen, repaint) -> None:
    """Repaint on the spinner's cadence until `wait_end`. Idempotent: a second read while
    one is in flight does not start a second timer."""
    if getattr(screen, "_wait_timer", None) is None:
        screen._wait_timer = screen.set_interval(SPIN_INTERVAL, repaint)


def wait_end(screen) -> None:
    timer = getattr(screen, "_wait_timer", None)
    if timer is not None:
        timer.stop()
        screen._wait_timer = None
