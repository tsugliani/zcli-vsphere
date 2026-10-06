"""The full view of one object: everything known about it, and everything you can do to it.

Reached with <kbd>Enter</kbd> from the explorer or any list. Two panes — information on the
left, actions on the right — because the question "what is this?" and the question "what
can I do about it?" are usually asked together.

Actions come from :mod:`zcli_vsphere.tui.actions`, so this screen never knows what a VM or
a host specifically supports.
"""

from __future__ import annotations

import contextlib
import json
import shlex

from pyVmomi import vim
from rich.text import Text
from textual import events, work
from textual.app import ComposeResult, SuspendNotSupported
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.screen import ModalScreen, Screen
from textual.widgets import Input, Static, TextArea

from .. import (
    config,
    inventory,
    objects,
    ops,
    pageview,
    render,
    telemetry,
    theme,
)
from ..errors import fault_text
from ..log import absent as log_absent
from ..log import mod
from ..objects import (
    TYPES,
    short_host,  # noqa: F401
)
from ..vsphere import env_of
from . import actions as action_table
from .blocks import PageBlocks
from .deploy import DeployRunner
from .layout import (
    BARE_RESERVE,
    GB,
    PCT_CELL,
    SECTION_INDENT,
)
from .resilient import guarded, remade, transient
from .widgets import (
    HeaderBar,
    KeyHints,
    PaneBar,
    Spinner,
    key_hint,
    pane_hints,
    pane_title,
    type_marker,
    wait_begin,
    wait_end,
    waiting,
)

log = mod("detail")


# Terminal width below which the action pane goes compact. An 80-column terminal gave the
# information pane 38 cells, which is not enough for a table with a label column; the
# actions are a keyed list and lose far less by narrowing. The cut sits under 100 because
# everything fits in the 56 cells a standard terminal leaves, so that layout is unchanged.
NARROW_TERMINAL = 90
COMPACT_ACTIONS = 24

# Fallback only: #actionpane's width from style.tcss, plus both pane borders and the info
# pane's scrollbar. The first version of this number was one cell short at every terminal
# size — arithmetic about someone else's layout is always worth about that much — and it
# was corrected against the measurement, so the estimate and the widget now agree.
_PANE_OVERHEAD = 44


def info_width(screen_width: int) -> int:
    """Estimated content width of the information pane, from the terminal width.

    Used only before the first layout, when the widget has no size yet. Prefer
    :meth:`DetailScreen.content_width`, which asks the widget.
    """
    overhead = _PANE_OVERHEAD - (40 - COMPACT_ACTIONS) if screen_width < NARROW_TERMINAL \
        else _PANE_OVERHEAD
    return max(30, screen_width - overhead)
















def _action_note(action, usable: bool, limit: int = 0, blocked: str = "") -> tuple[str, str]:
    """What follows an action's name: why it cannot run, or what running it means.

    Shared by the pane on `x` and the list the detail page draws beside it — they are the
    same actions, and they were cutting their notes at two different lengths.

    ``limit`` is what the caller can actually spend. The modal is auto-width and passes
    none, so a note is read in full there; the detail page's column is fixed and narrow,
    and a note that wraps onto a second line there costs a row for every action below it.

    ``blocked`` is `actions.blocked_by()` — a reason the page behind the pane does not
    already show. Empty for every state precondition, which is most of them.
    """
    if not usable:
        # Grey says *that* it cannot run. It says nothing about why, which is right for a
        # power state — that is on the page behind the pane, in the header and the identity
        # section, and a third copy beside a greyed row reads as a list of problems rather
        # than a list of operations.
        #
        # It is not right for a condition the page does not show. A greyed `shutdown guest`
        # on a running VM looks like a bug until something says `requires VMware Tools`, so
        # the one reason that is not visible elsewhere is printed, in the same ink as the
        # rest of the row: one unavailable thing, not a warning.
        return (blocked, theme.LINE) if blocked else ("", theme.MUTED)
    # A note wins over a confirmation, where an action has both. The note says what running
    # it *means* — `portgroup per adapter` — which is what you need while choosing; the
    # confirmation is shown in full on the next screen the moment you press Enter, so
    # nothing is lost by not repeating it here.
    if action.confirm and not action.note:
        # The confirmation itself where it is short enough to read here: "confirms" alone
        # says an operation is dangerous without saying how.
        room = limit or 46
        return (action.confirm if len(action.confirm) <= room else "confirms"), theme.ORANGE
    if action.prompt and not action.note:
        return "asks first", theme.MUTED
    note = action.note
    if limit and len(note) > limit:
        # Cut with a marker: a note silently ending mid-word reads as the whole note.
        note = note[: max(1, limit - 1)].rstrip() + "…"
    return note, theme.MUTED


def _spaced(name: str) -> str:
    """`VmToHostAntiAffinityRuleViolation` -> `Vm To Host Anti Affinity Rule Violation`."""
    import re

    return re.sub(r"(?<!^)(?=[A-Z])", " ", name)




class SequenceBox(TextArea):
    """A field for a value that is a paragraph: the keystroke sequence behind `k`.

    A `TextArea` that wraps rather than scrolls sideways, pastes whole, and still confirms
    on Enter — a sequence is one line to the guest however it wraps here, and a newline in
    a paste is whitespace to `shlex`, which is what reads it. Nothing else of the text
    area's own behaviour is kept: no gutter, no indenting, no language.
    """

    class Submitted(Message):
        def __init__(self, value: str) -> None:
            super().__init__()
            self.value = value

    # `priority`, because the text area takes Enter as a newline in its own key handler and
    # a plain binding would never see it. A priority binding is checked before the key
    # reaches the widget, which is exactly the order wanted: Enter confirms, as in every
    # other prompt, and a newline is not something a keystroke sequence has.
    BINDINGS = [Binding("enter", "submit", "confirm", show=False, priority=True)]

    def __init__(self, text: str = "", **kw) -> None:
        super().__init__(text, soft_wrap=True, show_line_numbers=False, tab_behavior="focus",
                         **kw)

    def action_submit(self) -> None:
        self.post_message(self.Submitted(self.text))


class PromptScreen(ModalScreen[str | None]):
    """A prompt for actions that need a value — one line, or a paragraph.

    Cancelling returns ``None`` and an empty box returns ``""``. They used to be the same
    empty string, so a caller could not tell "I changed my mind" from "I pressed enter and
    nothing happened" — and the one action whose box starts empty answered both by doing
    nothing at all, silently.

    `lines` above one swaps the `Input` for a `SequenceBox`: the keystroke sequence is a
    paragraph you paste, and a one-line box scrolled it sideways so that neither its start
    nor its end was on screen. Enter confirms in both.
    """

    BINDINGS = [Binding("escape", "cancel", "cancel", show=False)]

    def __init__(self, question: str, initial: str = "", *, lines: int = 1):
        super().__init__()
        self.question = question
        self.initial = initial
        self.lines = max(1, lines)

    def compose(self) -> ComposeResult:
        with Vertical(id="form", classes="pane-modal"):
            yield PaneBar(pane_title(self.question), id="form-title", classes="pane-title")
            with Vertical(id="form-body", classes="pane-body"):
                if self.lines > 1:
                    box = SequenceBox(self.initial, id="prompt-text")
                    box.styles.height = self.lines
                    yield box
                else:
                    yield Input(value=self.initial, id="prompt-input", classes="finput")
            yield PaneBar(pane_hints(("⏎", "confirm"), ("esc", "cancel")),
                         id="form-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self.query_one("#prompt-text" if self.lines > 1 else "#prompt-input").focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def on_sequence_box_submitted(self, event: SequenceBox.Submitted) -> None:
        self.dismiss(event.value)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmActionScreen(ModalScreen[bool]):
    """Confirmation that states the consequence rather than just asking.

    The action itself goes in the border title, so the body carries only what you need to
    decide. Facts that are really key/value pairs — a size, a folder, a datastore — are
    passed as ``details`` and aligned in a column, because a run-on sentence joined by
    middots is harder to check than four short rows.
    """

    BINDINGS = [
        Binding("escape,n", "no", "no", show=False),
        Binding("y,enter", "yes", "yes", show=False),
    ]

    def __init__(self, what: str, consequence: str,
                 details: list[tuple[str, str]] | None = None,
                 destructive: bool = False):
        super().__init__()
        self.what = what
        self.consequence = consequence
        self.details = details or []
        # Whether this one does not come back. It changes what the screen looks like, not
        # what it asks: the title takes the `⚠` and the consequence is in red, so the
        # confirmation for `destroy` cannot be waved through with the same eye movement as
        # the one for `restart guest`. Every confirmation looks the same otherwise, which
        # is what makes this one different rather than merely loud.
        self.destructive = destructive

    def compose(self) -> ComposeResult:
        # The same skeleton as every other popup. This one used to draw its own shape — a
        # round amber border with the action in the border title — and it is the pane an
        # operator sees most, so it was the most visible exception to the rule. The warning
        # now lives in the title bar's colour rather than in a different outline.
        with Vertical(id="confirm", classes="pane-modal"):
            title = f"{theme.WARN}  {self.what}" if self.destructive else self.what
            bar = PaneBar(pane_title(title), id="confirm-title", classes="pane-title")
            if self.destructive:
                # The class carries the colour, so the two look identical in every other
                # respect and the palette stays in one file.
                bar.add_class("destructive")
            yield bar
            with VerticalScroll(id="confirm-body", classes="pane-body"):
                yield Static(self._body())
            yield PaneBar(pane_hints(("y", "yes"), ("n/esc", "no")),
                         id="confirm-hints", classes="pane-hints")

    def _body(self) -> Text:
        body = Text()
        if self.details:
            width = max(len(label) for label, _v in self.details)
            for label, value in self.details:
                body.append(f" {label:<{width}}  ", style=theme.MUTED)
                body.append(f"{value}\n", style=theme.INK)
            body.append("\n")

        if self.consequence:
            # Amber for a consequence you can undo, red for one you cannot. The two words
            # `power off` and `destroy` are one row apart on the pane that got here, and
            # this is the screen where the difference between them has to land.
            body.append(f" {self.consequence}\n",
                        style=theme.RED if self.destructive else theme.ORANGE)

        # No `y yes  n no` here. It was written before this pane had a footer, and once it
        # got one the same two keys were on screen twice, three lines apart — which reads
        # as two different questions rather than one asked clearly. Keys live in the
        # footer, in this pane as in every other.
        return body

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)












def _shorten(url: str, keep: int = 58, *, full: bool = False) -> str:
    """A console URL is ~250 characters of host, ticket and query string.

    Printed in full it wraps across three lines, none of which can be selected usefully in a
    terminal — and the middle is an opaque one-shot ticket nobody reads. Show the ends, which
    say *which vCenter* and *which VM*, and let the clipboard carry the rest. One line, no
    character count: the length is not a fact anyone needs while reading it.

    `full` is the F10 setting for the other case: a terminal whose selection copes with a
    wrapped line, or somebody reading the ticket itself rather than pasting it.
    """
    if full:
        return url
    tail = 16
    if len(url) <= keep + tail + 1:
        return url
    return f"{url[:keep]}…{url[-tail:]}"


class ChildPicker(ModalScreen[dict | None]):
    """Pick one of the objects this page mentions, and open it.

    Grouped by type, because "which datastore" and "which network" are different questions
    and a flat list of twenty rows answers neither quickly.

    Filtering is always on, so anything typed narrows the list — a host on a busy cluster
    has a hundred related objects and scrolling to one of them is not navigation. That costs
    the one-key-per-row shortcut this screen used to have: with a live filter every letter
    is a search term, and a pane where "d" sometimes opens a datastore and sometimes types a
    "d" is worse than one where it always types. The arrows, Enter and the mouse remain, and
    they work on a list of two as well as a list of two hundred.
    """

    BINDINGS = [
        # Only escape: `q` and the left arrow would be swallowed by the filter, and a
        # binding that silently stops working once a field has focus is worse than no
        # binding. Textual's Input claims left/right for its own cursor anyway.
        Binding("escape", "close", "close", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
    ]

    def __init__(self, title: str, groups: list[tuple[str, list[dict]]],
                 subtitle: str = "related objects", show_path: bool = True):
        super().__init__()
        self.title_text = title
        self.subtitle = subtitle
        self.show_path = show_path
        self.all_groups = groups
        self.groups = groups
        self.rows = [row for _tag, rows in groups for row in rows]
        self.cursor = 0
        # Not `self.query`: that is Screen.query, the DOM lookup, and shadowing it breaks
        # the screen at push time with a TypeError from inside Textual.
        self.filter_text = ""
        self._lines: list[int] = []
        self._row_at: dict[int, int] = {}

    def compose(self) -> ComposeResult:
        with Vertical(id="picker", classes="pane-modal"):
            yield PaneBar(pane_title(f"{self.title_text} · {self.subtitle}"),
                          id="picker-title", classes="pane-title")
            yield Input(placeholder="filter…", id="picker-input")
            body = VerticalScroll(Static(id="picker-list"), id="picker-body", classes="pane-body")
            # Clicking a scrollable container gives it focus, and it would then eat the
            # arrow keys for its own scrolling and the letters the filter needs.
            body.can_focus = False
            yield body
            yield PaneBar(id="picker-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self.query_one(Input).focus()
        self._fit()
        self._paint()

    def on_resize(self) -> None:
        self._fit()
        self._scroll_to_cursor()

    def _fit(self) -> None:
        """Cap the list so the hint line stays inside the border.

        CSS could not express this. The modal is auto-height with a percentage cap, and an
        auto-height child inside it takes the space it wants and pushes the last sibling out
        of the frame — which is where the hint went: laid out at a row below the border,
        overlapping the page underneath. So the cap is computed from the one number that
        decides it, with the chrome counted rather than guessed: title, filter, hint and two
        border rows.
        """
        chrome = 5
        room = int(self.app.size.height * 0.8) - chrome
        self.query_one("#picker-body").styles.max_height = max(4, room)

    def on_input_changed(self, event: Input.Changed) -> None:
        self.filter_text = event.value
        self._filter()
        # A new query is a new list: keeping the index would leave the cursor on whichever
        # row happens to be third now.
        self.cursor = 0
        self._paint()

    def on_input_submitted(self, _event) -> None:
        self.action_open()

    def _filter(self) -> None:
        """Narrow the groups to what matches the name, or a `ds:` type prefix.

        The name and nothing else — which is what every other filter in the app matches,
        through each type's ``search_fields``. Matching the path as well, as this first did,
        makes `vm` select every object in a datacenter with a /vm folder in its path and
        `storage` select a whole tree: the query stops being about the objects and starts
        being about where they happen to live.

        A plain substring, not a ranking: these lists are already in front of you, and a
        scoring algorithm over twenty rows only makes the result harder to predict.
        """
        query = self.filter_text.strip().lower()
        tag_filter = ""
        for tag in TYPES:
            if query.startswith(f"{tag}:"):
                tag_filter, query = tag, query[len(tag) + 1 :].strip()
                break

        groups = []
        for tag, rows in self.all_groups:
            if tag_filter and tag != tag_filter:
                continue
            kept = [r for r in rows if inventory.matches(self.app.session, r, query)]
            if kept:
                groups.append((tag, kept))
        self.groups = groups
        self.rows = [row for _tag, rows in groups for row in rows]

    def _paint(self) -> None:
        out = Text()
        self._lines = []
        self._row_at = {}
        line = 0
        index = 0
        # One wider than the longest name, so the widest entry still has a gutter, and no
        # wider than the pane leaves beside the detail column — a name past that ends in a
        # marker rather than being cut at a constant as if it ended there.
        try:
            room = self.query_one("#picker-body").size.width - 2
        except Exception:  # noqa: BLE001 - before the first layout
            room = 0
        detail_w = max((len(self._detail(r)) for r in self.rows), default=0)
        longest = max((len(r.get("name", "")) for r in self.rows), default=10) + 1
        width = min(longest, max(12, room - 6 - detail_w)) if room > 20 else longest

        for tag, rows in self.groups:
            spec = TYPES.get(tag)
            out.append(f" {spec.plural if spec else tag.upper()}", style=theme.CYAN)
            out.append(f"   {len(rows)}\n", style=theme.MUTED)
            line += 1
            for row in rows:
                selected = index == self.cursor
                self._lines.append(line)
                self._row_at[line] = index
                out.append(f" {theme.CURSOR if selected else ' '} ", style=theme.AMBER)
                out.append_text(type_marker(tag, self.app.settings.icons))
                # Ink on every row, as in the palette: the cursor is the `▸`, and a list
                # that greys everything but the cursor reads as a list of disabled entries.
                out.append(f"{theme.elide(row.get('name', '?'), width - 1):<{width}}",
                           style=f"bold {theme.INK}" if selected else theme.INK)
                out.append(self._detail(row), style=theme.MUTED)
                out.append("\n")
                line += 1
                index += 1
        self.query_one("#picker-list", Static).update(out)
        self._paint_hint()
        self._scroll_to_cursor()

    def _detail(self, row: dict) -> str:
        """Context, so two objects with similar names are told apart.

        Where it lives, which is what distinguishes them — vSphere names are unique only
        within a folder, and a picker offering two identical rows is a coin toss. Skipped
        for a related-objects picker: everything listed there is already placed relative
        to the object you opened it from (its host, its datastore, ...), so the path is
        restating what the group heading already said.
        """
        state = row.get("runtime.powerState")
        power = {"poweredOn": "on  ", "poweredOff": "off ", "suspended": "susp"}.get(state, "")
        if not self.show_path:
            return power.rstrip()
        where = row.get("path", "").rsplit("/", 1)[0]
        # Marked when it is cut, because a path silently missing its leading slash reads as
        # a relative one — and these get pasted into commands.
        if len(where) > 34:
            where = f"…{where[-33:]}"
        return f"{power}{where}"

    def _paint_hint(self) -> None:
        total = sum(len(rows) for _tag, rows in self.all_groups)
        hint = Text()
        if not self.rows:
            hint.append(f" nothing matches — {total} related  ", style=theme.MUTED)
            hint.append_text(pane_hints(("esc", "close")))
            self.query_one("#picker-hint", Static).update(hint)
            return
        shown = f"{len(self.rows)} of {total}" if len(self.rows) != total else str(total)
        # The keys through `pane_hints`, in the key colour every other footer uses.
        hint.append(f" {shown} related  ", style=theme.MUTED)
        hint.append_text(pane_hints(("type", "filter"), ("↑↓", "move"), ("⏎", "open"),
                                    ("esc", "close")))
        self.query_one("#picker-hint", Static).update(hint)

    def _scroll_to_cursor(self) -> None:
        if not self._lines or self.cursor >= len(self._lines):
            return
        pane = self.query_one("#picker-body", VerticalScroll)
        line = self._lines[self.cursor]
        top, height = pane.scroll_offset.y, pane.size.height or 1
        if line <= top:
            pane.scroll_to(y=max(0, line - 1), animate=False)
        elif line >= top + height:
            pane.scroll_to(y=line - height + 1, animate=False)

    def _move(self, by: int) -> None:
        if not self.rows:
            return
        self.cursor = max(0, min(self.cursor + by, len(self.rows) - 1))
        self._paint()

    def action_next(self) -> None:
        self._move(1)

    def action_prev(self) -> None:
        self._move(-1)

    def action_open(self) -> None:
        if self.rows:
            self.dismiss(self.rows[self.cursor])

    def on_click(self, event) -> None:
        if getattr(event, "widget", None) is not self.query_one("#picker-list", Static):
            return
        index = self._row_at.get(event.y)
        if index is None:
            return
        self.cursor = index
        self._paint()
        if event.chain >= 2:
            self.dismiss(self.rows[index])

    def action_close(self) -> None:
        self.dismiss(None)


class ActionScreen(ModalScreen[object]):
    """Every operation on one object, in a list you filter rather than a key you recall.

    Operations used to be single letters pressed straight on the detail page, which put
    `d` destroy next to `d` delete-a-catalog-entry and `e` reset next to `e` edit. Two
    keystrokes instead of one, and none of them can be hit by reflex — the ones that cannot
    be undone are worth the extra press.

    Availability is shown rather than hidden: an action that needs the VM off says so
    instead of quietly doing nothing.
    """

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        Binding("enter", "run", "run", show=False),
    ]

    def __init__(self, row: dict, actions: list):
        super().__init__()
        self.row = row
        self.actions = actions
        self.cursor = 0
        self._lines: list[int] = []
        self._row_at: dict[int, int] = {}

    def compose(self) -> ComposeResult:
        with Vertical(id="actions", classes="pane-modal"):
            yield PaneBar(pane_title(f"{self.row.get('name', '?')} · actions"),
                         id="actions-title", classes="pane-title")
            body = VerticalScroll(Static(id="actions-list"), id="actions-body",
                                  classes="pane-body")
            body.can_focus = False
            yield body
            yield PaneBar(pane_hints(("⏎", "run"), ("↑↓", "move"), ("q/esc", "close")),
                         id="actions-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self._paint()

    def _paint(self) -> None:
        out = Text()
        self._lines, self._row_at = [], {}
        # Measured, not declared. Both columns were padded and cut at twenty, so
        # "stays red, records who" lost its last three characters and a label that was
        # exactly twenty ran straight into the word beside it. The pane is auto-width, so
        # the only thing a fixed number bought was the truncation.
        # One ink for every row. A destructive entry is *not* marked here — the warning
        # belongs on `zcli_confirm`, which is the screen where the decision is actually
        # made and where there is room to say what will be lost. A red row in a list you
        # are arrowing through colours a choice nobody has made yet.
        label_width = max((len(a.label) for a in self.actions), default=0) + 2
        for index, action in enumerate(self.actions):
            usable = action_table.available(action, self.row)
            selected = index == self.cursor
            self._lines.append(index)
            self._row_at[index] = index
            out.append(f" {theme.CURSOR if selected else ' '} ", style=theme.AMBER)
            out.append(f"{action_table.shown_key(action)}  ",
                       style=theme.AMBER if usable else theme.LINE)
            out.append(f"{action.label:<{label_width}}",
                       style=(theme.INK if selected else theme.MUTED) if usable else theme.LINE)
            note, colour = _action_note(
                action, usable, blocked=action_table.blocked_by(action, self.row))
            if note:
                out.append(note, style=colour)
            out.append("\n")
        self.query_one("#actions-list", Static).update(out)

    def _move(self, by: int) -> None:
        if not self.actions:
            return
        self.cursor = max(0, min(self.cursor + by, len(self.actions) - 1))
        self._paint()

    def action_next(self) -> None:
        self._move(1)

    def action_prev(self) -> None:
        self._move(-1)

    def _usable(self, action) -> bool:
        return action_table.available(action, self.row)

    def action_run(self) -> None:
        """Run the action under the cursor — unless its state forbids it.

        Greying it out was only half the answer: the row still ran when Enter was pressed
        on it, which is worse than not greying it at all. The pane already says why beside
        the label, so refusing is silent — a notification would be that same sentence
        repeated at somebody looking straight at it.
        """
        if self.actions and self._usable(self.actions[self.cursor]):
            self.dismiss(self.actions[self.cursor])

    def on_click(self, event) -> None:
        if getattr(event, "widget", None) is not self.query_one("#actions-list", Static):
            return
        index = self._row_at.get(event.y)
        if index is None:
            return
        self.cursor = index
        self._paint()
        if event.chain >= 2 and self._usable(self.actions[index]):
            self.dismiss(self.actions[index])

    def on_key(self, event) -> None:
        """A letter runs its action directly — the accelerator, once the pane is open.

        The accelerator obeys the same rule as the cursor: an action its object's state
        forbids does nothing, however it was reached. The key is still swallowed, so a
        greyed `m` does not fall through to something else.
        """
        for action in self.actions:
            if event.key == action.key:
                event.stop()
                if self._usable(action):
                    self.dismiss(action)
                return

    def action_close(self) -> None:
        self.dismiss(None)


# Where the message column starts: a timestamp and a user, both fixed width.
# " MM-DD HH:MM:SS  " — one leading space, the stamp, two trailing.
class EventBody(VerticalScroll):
    """The events list, which says when it has been read to the end.

    A pane that pages has to know when the reader reached the bottom, and Textual gives no
    message for it — so this watches its own offset. The message is posted once per
    arrival rather than on every line of the last screenful, or a slow read would be asked
    for four times before it answered.
    """

    class AtBottom(Message):
        """The reader has scrolled to the end of what has been read so far."""

    def watch_scroll_y(self, old: float, new: float) -> None:
        super().watch_scroll_y(old, new)
        if new >= self.max_scroll_y and new > old:
            self.post_message(self.AtBottom())


class EventScreen(ModalScreen[None]):
    """What vCenter has recorded about this object lately.

    The question after "why is it like that" is "what happened to it", and until now the
    answer was on the CLI only. Read-only, newest first, and scoped to the object itself
    rather than its children: a cluster's own events are about the cluster, and mixing in
    four hundred VM power-ons buries them.

    It reads a page at a time. Forty is what it arrives with — a screenful and a half, and
    an object with thousands of events answers "what happened lately" in its first ten —
    and there are three ways to get more, in the order somebody actually reaches for them:
    scrolling to the bottom loads the next page by itself, `+` and `-` step the page size
    the way they step a value everywhere else in this app, and the size it starts at is a
    setting on F10 for anybody who always wants more than forty.
    """

    BINDINGS = [
        Binding("escape,q,left", "close", "close", show=False),
        Binding("r", "reload", "refresh", show=False),
        # The same key the list screens filter with — a pane holding forty events is
        # exactly where "the one about that VM" is worth finding without reading past the
        # others, and it should not be a different keystroke here.
        Binding("ctrl+f,slash", "focus_filter", "filter", show=False),
        # `+` and `-` adjust the amount of what you are looking at in the log viewer and
        # in Settings; here that amount is events. One idea, one pair of keys.
        Binding("plus,equals_sign", "more", "more events", show=False),
        Binding("minus", "less", "fewer events", show=False),
    ]

    # The ladder `+` climbs. Round numbers rather than doubling, because the reader picks
    # one off a footer and "500" is a decision where "640" is arithmetic. vCenter caps a
    # single read at a thousand; past that `ops.recent_events` pages, so the ladder can go
    # where the history goes.
    STEPS = (100, 250, 500, 1000, 2000, 5000)

    def __init__(self, session, row: dict, limit: int | None = None):
        super().__init__()
        self.session = session
        self.row = row
        self.limit = limit or config.EVENT_PAGE_MIN
        self._items: list[dict] = []
        # Set when a read comes back short: the object has no more history, so `+` and the
        # scroll-to-bottom both stop asking. Without it the footer would offer more
        # forever and the pane would re-read on every scroll to a bottom it cannot move.
        self._all = False
        self._reading = False

    def compose(self) -> ComposeResult:
        with Vertical(id="events", classes="pane-modal"):
            yield PaneBar(pane_title(f"{self.row.get('name', '?')} · events"),
                         id="events-title", classes="pane-title")
            # The same one-line box the search view uses, so a filter looks the same
            # wherever the app offers one.
            yield Input(placeholder="filter — message, user or type", id="events-filter")
            # Focusable, deliberately. It was not, and a pane you scroll with no cursor in
            # it has nothing else to give the page keys to — so PageUp and PageDown did
            # nothing at all on the one screen most likely to run past a screenful.
            yield EventBody(Static(id="events-list"), id="events-body",
                            classes="pane-body")
            yield PaneBar(pane_hints(("^F", "filter"), ("+ -", "how many"),
                                     ("PgUp/PgDn", "scroll"), ("r", "refresh"),
                                     ("q/esc", "close")),
                          classes="pane-hints")

    def on_mount(self) -> None:
        # The saved page size, unless this screen was opened with one of its own.
        settings = getattr(self.app, "settings", None)
        if settings is not None:
            # `settings.event_page`, not a second default beside the declared one.
            self.limit = max(self.limit, settings.event_page)
        self._reading = True
        wait_begin(self, self._repaint)
        self.query_one("#events-body", EventBody).focus()
        self._repaint()
        self._fetch()

    def action_more(self) -> None:
        """The next rung of the ladder, or the next page if the ladder has run out."""
        if self._all or self._reading:
            return
        larger = next((step for step in self.STEPS if step > self.limit), None)
        self.limit = larger if larger is not None else self.limit * 2
        self._reading = True
        wait_begin(self, self._repaint)
        self._repaint()
        self._fetch()

    def action_less(self) -> None:
        smaller = [step for step in self.STEPS if step < self.limit]
        if not smaller:
            return
        self.limit = smaller[-1]
        # Already read: no round trip to show fewer of what is in hand.
        self._all = False
        self._paint(self._items[-self.limit:])

    def on_event_body_at_bottom(self, _message) -> None:
        """Reading to the end is the request. It is the gesture somebody makes anyway,
        and it costs one keystroke less than the key that does the same thing."""
        self.action_more()

    def action_reload(self) -> None:
        self._fetch()

    @work(thread=True, exclusive=True, group="events")
    @guarded
    def _fetch(self) -> None:
        asked = self.limit
        self._reading = True
        try:
            items = ops.recent_events(self.session, self.row.get("obj"), asked)
        except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
            if transient(exc):
                raise  # the guard remakes the session and reads the history again
            items = [{"time": None, "user": "", "type": "",
                      "message": f"events unavailable: {fault_text(exc)}"}]
            asked = 0
        # Short of what was asked for means there is no more history to ask for.
        self.app.call_from_thread(self._paint, items, len(items) < asked)

    def _paint(self, items: list[dict], complete: bool = False) -> None:
        self._items = items
        self._all = complete
        self._reading = False
        wait_end(self)
        self._repaint()

    def _repaint(self) -> None:
        query = self.query_one("#events-filter", Input).value.strip().lower()
        shown = [item for item in self._items if pageview.event_matches(item, query)]

        # Measured, not assumed. The widget knows how wide it is by the time anything is
        # painted into it; the app size is the fallback for the first paint.
        body = self.query_one("#events-list", Static)
        width = body.size.width or int(self.app.size.width * 0.9)
        drawn = pageview.event_lines(shown, width, query)
        if self._reading:
            # `zcli_wait`, under what is already in hand: a first read has nothing above
            # it, a `+` keeps the history on screen while the next page comes.
            drawn.append("\n " if shown else " ")
            drawn.append_text(waiting("reading more" if shown else "reading events"))
        body.update(drawn)

        title = pane_title(f"{self.row.get('name', '?')} · events")
        if query:
            # What was hidden, not just what is left: a filtered pane that says only its
            # own count reads as an object with very little history.
            title.append(f"   {len(shown)} of {len(self._items)}", style=theme.MUTED)
        # How much of the history is in hand, and whether there is more. A pane that pages
        # and does not say so is indistinguishable from an object that stopped happening
        # forty events ago — which is exactly how the fixed forty read.
        elif self._all:
            title.append(f"   all {len(self._items)}", style=theme.MUTED)
        else:
            title.append(f"   {len(self._items)} read", style=theme.MUTED)
            title.append("   + for more", style=theme.AMBER)
        self.query_one("#events-title", Static).update(title)

    def on_input_changed(self, _event) -> None:
        self._repaint()

    def action_focus_filter(self) -> None:
        self.query_one("#events-filter", Input).focus()

    def on_input_submitted(self, _event) -> None:
        """Enter leaves the box for the list, so the page keys work on what was found."""
        self.query_one("#events-body", VerticalScroll).focus()

    def action_close(self) -> None:
        self.dismiss(None)


class CopyScreen(ModalScreen[None]):
    """Pick one of this object's values and put it on the clipboard.

    An address or a MAC is something you go on to paste into an SSH command, a ticket or a
    firewall rule, and re-typing it off a terminal is exactly where transcription errors
    come from. One key per value, listed with the value visible so you copy what you meant.
    """

    BINDINGS = [Binding("escape,q", "close", "close", show=False)]

    # Digits first because a short list is usually what you want; letters carry the rest.
    KEYS = "123456789abcdefghijklmnoprstuvwxz"

    # The whole object rather than one field of it. Uppercase because lowercase `j` means
    # "down" in every list in this app and a key must not mean two things; `J` is bound
    # nowhere else, so it means exactly this wherever you press it.
    JSON_KEY = "J"

    def __init__(self, title: str, items: list[tuple[str, str]], row: dict | None = None):
        super().__init__()
        self.title_text = title
        self.items = items[: len(self.KEYS)]
        # Present for an inventory object, absent for the panes whose values are not one —
        # the console links. Decides which of the two JSON shapes below `J` produces.
        self.row = row

    def compose(self) -> ComposeResult:
        with Vertical(id="copy", classes="pane-modal"):
            yield PaneBar(pane_title(f"Copy · {self.title_text}"),
                         id="copy-title", classes="pane-title")
            with VerticalScroll(id="copy-body", classes="pane-body"):
                yield Static(self._body())
            # `pane_hints`, not a sentence in the muted style: this pane spelled its keys
            # in the label colour, which is the one thing a footer must not do — the
            # letter you are being asked to press looked like the words around it.
            yield PaneBar(pane_hints(("1-9 a-z", "copy that line"), (self.JSON_KEY, "json"),
                                     ("q/esc", "close")),
                          id="copy-hint", classes="pane-hints")

    def as_json(self) -> str:
        """This object as `zcli-vsphere --json` gives it.

        Through `render.json_row`, which is the CLI's own contract rather than a second
        one that looks like it: both identifiers always present, one field per column, raw
        machine values. A pane that invented its own shape would drift from the CLI the
        first time a column changed, and the point of copying JSON out of the TUI is to
        paste it somewhere that already expects that shape.

        Without a row — the console links — the listed values are the object, so they are
        what gets emitted. `J` then still means "everything here, as JSON", which is what
        makes one key safe to press anywhere in this pane.
        """
        from ..objects import TYPES

        spec = TYPES.get((self.row or {}).get("tag"))
        if spec is not None:
            # A row assembled for a screen can be missing what a column reads; falling
            # back to the visible values beats a pane that raises when you press a key.
            with contextlib.suppress(Exception):
                return json.dumps(render.json_row(spec, self.row), indent=2, default=str)
        return json.dumps(dict(self.items), indent=2, default=str)

    def _body(self) -> Text:
        out = Text()
        width = max([len(label) for label, _v in self.items] + [len("json")])
        for key, (label, value) in zip(self.KEYS, self.items, strict=False):
            out.append(f"\n   {key}  ", style=theme.AMBER)
            out.append(f"{label:<{width}}  ", style=theme.MUTED)
            # One row per value, always: a console URL wrapped over four lines here would
            # reproduce exactly the mess this chooser exists to avoid. The clipboard still
            # gets the whole string.
            shown = value if len(value) <= 52 else f"{value[:40]}…{value[-10:]}"
            out.append(_copy_style(label, shown))
        # Set apart by a blank line: it copies the object rather than one of its values,
        # and reading it as one more field is the mistake worth preventing.
        fields = len(json.loads(self.as_json()))
        out.append(f"\n\n   {self.JSON_KEY}  ", style=theme.AMBER)
        out.append(f"{'json':<{width}}  ", style=theme.MUTED)
        out.append(f"the whole object · {fields} fields", style=theme.INK)
        out.append("\n")
        return out

    def on_key(self, event) -> None:
        if event.key == self.JSON_KEY:
            event.stop()
            payload = self.as_json()
            self.app.copy_to_clipboard(payload)
            self.dismiss(None)
            self.app.notify(f"copied json · {len(json.loads(payload))} fields")
            return
        for key, (label, value) in zip(self.KEYS, self.items, strict=False):
            if event.key != key:
                continue
            event.stop()
            self.app.copy_to_clipboard(value)
            self.dismiss(None)
            self.app.notify(f"copied {label}: {value}")
            return

    def action_close(self) -> None:
        self.dismiss(None)


def _copy_style(label: str, value: str) -> Text:
    """Values keep the colour they have everywhere else, so they stay recognisable here.

    Matched on the label's words, not its letters: `"ip" in "description"` is true, and a
    future label with those two letters in it would have come out in the address colour.
    """
    words = set(label.lower().replace("-", " ").replace("/", " ").split())
    if "mac" in words:
        return Text(value, style=theme.MAC)
    if words & {"ip", "ipv4", "ipv6", "address", "addresses"}:
        return Text(value, style=theme.IP)
    if words & {"moref", "uuid", "pid", "id", "key"}:
        return Text(value, style=theme.MOREF)
    return Text(value, style=theme.INK)


class ConsoleScreen(ModalScreen[None]):
    """The console links, in a form you can actually use from a terminal.

    A console URL is ~200 characters and carries a one-shot ticket. Printing it into a
    one-line status bar — which is what this used to do — is useless: you cannot read it,
    select it, or act on it. So it gets a readable pane, a key to copy it, and a key to hand
    it to the local browser when there is one.
    """

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("ctrl+y", "copy_menu", "identifiers", show=False),
        Binding("o", "open_browser", "open", show=False),
        # `y` and `v` were on the footer and bound to nothing: two keys this pane
        # advertised and did not have. They hand over the two links it exists for — but
        # not on `y`, which is *yes* on every confirmation in this app and cannot also
        # mean "copy a URL", and not on `w`, which opens the NIC pane from an actions
        # list. `b` for the browser URL, `v` for VMRC.
        Binding("b", "copy_web", "browser url", show=False),
        Binding("v", "open_vmrc", "vmrc url", show=False),
    ]

    def __init__(self, name: str, urls: dict[str, str]):
        super().__init__()
        self.vm_name = name
        self.urls = urls

    def compose(self) -> ComposeResult:
        # The shared skeleton, like every other popup. This one drew its own box — its own
        # border, its own title bar, its own footer text — and nothing noticed because the
        # guard that checks the skeleton was reading a hand-written list of panes that
        # this one was not on.
        with Vertical(id="console", classes="pane-modal"):
            yield PaneBar(pane_title(f"Console · {self.vm_name}"), id="console-title",
                          classes="pane-title")
            with VerticalScroll(id="console-body", classes="pane-body"):
                yield Static(self._body())
            yield PaneBar(
                # What each key does, not what it is about: `v` opens VMRC and `b` copies.
                pane_hints(("^Y", "copy…"), ("b", "copy client url"), ("v", "open vmrc"),
                           ("o", "open in browser"), ("q/esc", "close")),
                id="console-hint", classes="pane-hints",
            )

    def _body(self) -> Text:
        full = bool(self.app.settings.full_urls)
        out = Text()
        out.append("\n VMware Remote Console\n", style=f"bold {theme.CYAN}")
        out.append("   opens the VMRC desktop app, if it is installed\n", style=theme.MUTED)
        out.append(f"   {_shorten(self.urls['vmrc'], full=full)}\n\n", style=theme.IP)

        out.append(" vSphere Client\n", style=f"bold {theme.CYAN}")
        out.append("   this VM's page — the console is one click from there\n",
                   style=theme.MUTED)
        out.append(f"   {_shorten(self.urls['ui'], full=full)}\n\n", style=theme.IP)

        out.append(" note\n", style=f"bold {theme.CYAN}")
        out.append(
            "   the VMRC link carries a one-shot ticket that expires within minutes —\n"
            "   generate a fresh one rather than reusing an old link. The client link is\n"
            "   plain, and asks the browser to log in. For keyboard access without any of\n"
            "   this, use the send-keys action instead.\n\n",
            style=theme.MUTED,
        )
        # Said once, at the end, rather than after every link — and only when they are
        # shortened, because a note about shortening under two whole URLs is noise.
        if not full:
            out.append("   both links are shown shortened · ", style=theme.MUTED)
            out.append("^Y", style=theme.AMBER)
            out.append(" copies either one in full   ·   F10 shows them whole\n",
                       style=theme.MUTED)
        else:
            out.append("   ^Y", style=theme.AMBER)
            out.append(" copies either one\n", style=theme.MUTED)
        return out




    def action_copy_menu(self) -> None:
        self.app.push_screen(CopyScreen(
            f"console · {self.vm_name}",
            [("vmrc url", self.urls["vmrc"]), ("vsphere client url", self.urls["ui"])],
        ))

    def action_copy_web(self) -> None:
        """`b`: the vSphere Client link for this VM on the clipboard.

        Through Textual, which writes OSC 52 — so over ssh it reaches the clipboard of the
        machine the terminal is on, which is the one with the browser.
        """
        self.app.copy_to_clipboard(self.urls["ui"])
        self.notify("vsphere client url copied — paste it into a browser")

    def action_open_vmrc(self) -> None:
        """`v`: hand `vmrc://` to the desktop, or to the clipboard when there is no desktop.

        `vmrc://` is a scheme the operating system routes to the VMware Remote Console app,
        so the same gesture that opens the web link opens this one. Over ssh there is
        nothing local to route it to — the far end has no VMRC and no display — so it goes
        to the clipboard instead of failing quietly, which is what the copy key would have
        done anyway.
        """
        self._hand_over(self.urls["vmrc"], "vmrc", "VMware Remote Console")

    def action_open_browser(self) -> None:
        self._hand_over(self.urls["ui"], "ui", "your browser")

    def _hand_over(self, url: str, kind: str, what: str) -> None:
        """Open a link locally, or copy it when there is nothing local to open it with.

        Over ssh there is no local browser and no local VMRC: handing the URL to the far
        end either does nothing or opens a text browser on somebody else's machine. The
        clipboard is the answer there — Textual writes OSC 52, which reaches the terminal's
        own machine — and it is what the operator was going to do by hand anyway.
        """
        import os
        import subprocess
        import sys
        import webbrowser

        from .. import clipboard

        if clipboard.over_ssh():
            self.app.copy_to_clipboard(url)
            self.notify(f"no local {what} over ssh — url copied, paste it there")
            return

        opened = False
        if kind == "vmrc":
            # `webbrowser` knows http and nothing else; a custom scheme goes to the
            # platform opener, which is what has the handler registration.
            opener = ("open" if sys.platform == "darwin"
                      else "start" if os.name == "nt" else "xdg-open")
            try:
                subprocess.run([opener, url], check=True, timeout=10,
                               capture_output=True, shell=(opener == "start"))
                opened = True
            except Exception as exc:  # noqa: BLE001 - falls back to the clipboard below
                log.debug(f"{opener} refused the vmrc url: {exc!r}")
        else:
            opened = webbrowser.open(url)

        if opened:
            self.notify(f"handed to {what}")
            return
        self.app.copy_to_clipboard(url)
        self.notify(f"nothing here opens {what} — url copied instead")

    def action_close(self) -> None:
        self.dismiss(None)


class DetailScreen(PageBlocks, DeployRunner, Screen):
    """Everything about one object, plus its actions."""

    BINDINGS = [
        # Left is back as well: it is what the arrow does in every tree, and holding to
        # one meaning across the app is worth more than reserving the key.
        Binding("escape,q,left", "leave", "back", show=False),
        Binding("r", "reload", "refresh", show=False),
        Binding("x", "actions", "actions", show=False),
        # Not `e`: that is catalog edit, and the keymap test is right that a key cannot
        # mean edit on one screen and events on another. `v` sits beside `g` — both are
        # views of what surrounds an object rather than operations on it.
        Binding("v", "events", "events", show=False),
        Binding("h", "shell", "ssh", show=False),
        Binding("g", "related", "related objects", show=False),
        Binding("ctrl+y", "copy_menu", "identifiers", show=False),
    ]

    # The pages the release feed says anything about.
    UPDATABLE = ("vc", "h")

    def __init__(self, row: dict, open_actions: bool = False, **kw):
        super().__init__(**kw)
        self.row = row
        # Opening an object from another vCenter makes that vCenter the active one.
        #
        # Everything this page does — events, alarms, metrics, actions, refresh — reads
        # the active session, and half a page reading one vCenter while the other half
        # reads another is a worse answer than switching. Done here rather than in
        # `on_mount` because the header is built during compose and would otherwise name
        # the environment you just left. The header is also why this is not a surprise:
        # it says which vCenter you are in, on every screen, all the time.
        owner = row.get("_session")
        if owner is not None and owner is not getattr(self.app, "session", None):
            self.app.session = owner
        self.spec = TYPES[row["tag"]]
        # Set when the page was opened by `x` from a list: the operations show as soon as
        # the page is up, so the extra screen costs no extra keystroke.
        self._open_actions = open_actions
        self._busy = False
        self._resize_timer = None
        self._built_for_width: int | None = None
        # Datastore pages collapse their per-VM disk lists; `e` toggles them.
        self._disks_expanded = False
        # ...and their per-host disk groups, on `b`.
        self._groups_expanded = False
        # The NIC's own model name, which is longer than the whole row it belongs to.
        self._nics_expanded = False
        self._disk_cache: dict[str, list] = {}
        self._live = None
        self._fast = False
        self._width_for_build: int | None = None
        self._storage_cache = None
        # One read of the host's deep configuration per page, not per keystroke.
        self._host_cache = None

    def compose(self) -> ComposeResult:
        yield HeaderBar(self.app.session, id="header")
        with Horizontal(id="body"):
            info = VerticalScroll(classes="pane", id="infopane")
            info.border_title = self._pane_title()
            with info:
                yield Static(id="info")
                # Sits under whatever was painted without a round trip, for as long as the
                # rest is on the wire. Mounted here rather than created per build so the
                # page never grows a second one.
                spinner = Spinner(id="stillloading", classes="inline", spinning=False)
                spinner.display = False
                yield spinner
            act = VerticalScroll(classes="pane", id="actionpane")
            # The letters in this list run inside the actions pane, not from here — the
            # title has to say so, or it is a footer promising keys that do nothing.
            act.border_title = f"Actions · [{theme.AMBER}]x[/]"
            with act:
                yield Static(id="actionlist")
        yield Static(id="result")
        yield KeyHints(
            [("x", "actions"), ("v", "events"), ("h", "ssh"), ("g", "related"),
             ("r", "refresh"),
             # Only where it does something. A footer that names a key this page ignores
             # is the drift the keymap test exists to catch. Expansion hints live on the
             # thing they expand — the datastore page has done it that way since it gained
             # one — rather than in here, where they pushed `^K search` and `esc/q/← back`
             # off the end of a 110-column terminal.
             ("^Y", "identifiers"),
             ("^K", "search"), ("q/esc/←", "back")],
            id="hints",
        )

    def _fit_panes(self) -> None:
        compact = self.app.size.width < NARROW_TERMINAL
        self.query_one("#actionpane").set_class(compact, "compact")

    def bar_cells_for(self, label_width: int, details) -> int:
        """Bar width for a line of label · bar · percentage · figures.

        The figures are measured rather than reserved: the bar is the only part of such a
        line that can give ground, so it has to be told exactly how much there is to give.
        A reserve that is too small wraps the line and too large wastes the bar, and every
        column collision on these pages so far has come from estimating one.
        """
        longest = max((len(str(d)) for d in details), default=0)
        return self.bar_cells(SECTION_INDENT + label_width + PCT_CELL + longest)

    def fit_figures(self, label_width: int, long, short):
        """The readable form of the figures, or the compact one when it costs the bar.

        On an 80-column terminal "7.8 GB used of 27.0 GB" and a bar do not both fit, and
        the line wraps — which is worse than either. So the prose gives way first, then
        the bar shrinks, and the name column is never touched: a truncated mount path or
        datastore name is the one thing on the line that cannot be inferred.
        """
        values = long.values() if isinstance(long, dict) else long
        if self.bar_cells_for(label_width, values) > theme.BAR_MIN:
            return long
        return short

    def bar_cells(self, reserved: int = 0) -> int:
        """How many cells a bar on this page gets: the pane, less its own columns.

        Auto-size is the default and is what makes one layout work on both an 80x24
        serial console and a 240-column ultrawide. Turning it off on F10 pins every bar to
        one width instead, for anyone who wants the picture identical between terminals.
        """
        return theme.bar_cells(self.content_width() - reserved, self.app.settings)

    def content_width(self) -> int:
        """How wide the information pane actually is, in cells.

        Textual takes the terminal size from the driver — ``shutil.get_terminal_size()``,
        i.e. ``TIOCGWINSZ``, refreshed on ``SIGWINCH`` — and then lays out the CSS on top
        of it. So the number a block should size itself against is not the terminal width
        but the width of the widget it is being drawn into, which Textual has already
        worked out. Deriving it by subtracting a hardcoded pane width duplicates the
        stylesheet in Python and was one cell wrong at every size.

        Measured once per render and held for both passes. The first paint puts content
        into a scroll container that had none, which makes a scrollbar appear and takes a
        column away from what the second paint would otherwise measure — so every bar on
        the page changed width the moment the rest of it arrived. Sizing both passes from
        one measurement is what makes the second paint an append rather than a reflow.

        The arithmetic remains as a fallback for the window before the first layout, when
        the widget genuinely has no size.
        """
        pinned = getattr(self, "_width_for_build", None)
        if pinned:
            return pinned
        try:
            measured = self.query_one("#info", Static).size.width
        except Exception:  # noqa: BLE001 - before mount there is nothing to ask
            measured = 0
        return measured or info_width(self.app.size.width)

    def _pane_title(self) -> Text:
        """Icon, name, type — the same marker every other surface uses."""
        title = Text(" ")
        if self.app.settings.icons and self.spec.icon:
            title.append(f"{self.spec.icon}  ", style=objects.tint(self.spec.colour))
        title.append(f"{self.row.get('name', '?')}", style=theme.INK)
        title.append(f" · {self.spec.label} ", style=theme.MUTED)
        return title

    def on_mount(self) -> None:
        self._fit_panes()
        self.render_all()
        if self._open_actions:
            self.action_actions()

    def on_show(self) -> None:
        # A page can be the screen a reader lands on — `related` opens one from anywhere —
        # and it is the screen most often left open while something else changes the
        # object it is about.
        self.app.watch_inventory()

    def on_inventory_changed(self, event) -> None:
        """Redraw when this object changed, and leave when it is gone.

        Reported: `NFS-05` removed from every host, and the page behind the pane went on
        saying it was mounted on three. A page is about one object, so there are two
        answers and the wrong one is doing nothing — if the object still exists the page is
        stale and rebuilds, and if it does not then there is no page to draw and the reader
        is holding a picture of something that has been deleted.
        """
        from .. import inventory

        tag = self.row.get("tag", "")
        if tag not in event.tags:
            return
        try:
            rows = inventory.rows_for(self.app.session, tag)
        except Exception as exc:  # noqa: BLE001 - a page that cannot re-read stays put
            log.debug(f"could not re-read {tag} after a change: {exc}")
            return

        mine = self.row.get("moref")
        current = next((row for row in rows if row.get("moref") == mine), None)
        if current is None:
            # Gone. Back to the view it was opened from, saying why: a page that closes
            # itself with no reason reads as the app losing its place.
            name = self.row.get("name", "?")
            self.app.pop_screen()
            self.app.notify(f"{name} is no longer on this vCenter")
            return
        # Still here, and something about it moved. The row is replaced as well as
        # redrawn: every block on the page reads from it, and painting new blocks from the
        # old row is how a page comes to disagree with itself.
        self.row = current
        self.render_all()

    def on_resize(self, event: events.Resize) -> None:
        """Rebuild once the resize has settled, rather than during it.

        Every width on this page is baked into text — the bars, the per-host table, the
        columns that get dropped when they will not fit — so a resize changes the content
        and not merely its layout. Rebuilding re-reads performance counters, so the redraw
        is coalesced: dragging across twenty columns costs one rebuild, not twenty.
        """
        self._fit_panes()
        # The initial layout arrives as a resize too. Rebuilding on it made every page build
        # twice for one open — and the second build re-reads performance counters, so it is
        # a round trip nobody asked for and a race for anything reading the page meanwhile.
        if event.size.width == self._built_for_width:
            return
        if self._resize_timer is not None:
            self._resize_timer.stop()
        self._resize_timer = self.set_timer(0.2, self._rebuild_after_resize)

    def _rebuild_after_resize(self) -> None:
        """Rebuild, unless the screen is gone by the time the timer fires.

        A page left during the wait — or an app shutting down — leaves the timer holding a
        screen whose widgets have been unmounted, and render_all then raises NoMatches from
        inside Textual with nothing in the traceback to say which screen or why.
        """
        if self.is_mounted:
            self.render_all()

    # ── rendering ────────────────────────────────────────────────────────────
    def render_all(self) -> None:
        """Paint the frame now, fill it from a worker.

        Building a page reads from the vCenter — a datastore holding fifty VMs is a real
        query no matter how well batched — and doing that on the UI thread is what made the
        TUI look frozen with no explanation. The pane says what it is doing instead.
        """
        self._built_for_width = self.app.size.width
        self.query_one("#actionlist", Static).update(self._actions())
        # Before anything is painted into the pane, so both passes size against the same
        # number rather than against whether the first one caused a scrollbar.
        self._width_for_build = None
        self._width_for_build = self.content_width()

        # Paint what needs no round trip, now, on this thread. It is the difference
        # between a page that is readable while the rest arrives and a spinner over an
        # empty pane — and on a page whose remaining blocks are slow for reasons outside
        # this app (a vCenter under load, a host that will not answer), it is the
        # difference between a degraded page and no page.
        info = self.query_one("#info", Static)
        fast = self._fast_sections()
        if fast.plain.strip():
            info.loading = False
            info.update(fast)
            # The app's own spinner, in the place the rest will appear — the same one every
            # other pane shows while it waits. This was a grey sentence saying `reading the
            # rest from the vCenter…`, which is the one thing in the app that announced
            # waiting in prose instead.
            self.query_one("#stillloading", Spinner).spin(True)
        else:
            # Nothing to show yet — a type whose whole page needs the wire. The spinner is
            # still better than a blank pane.
            info.loading = True
        self._build()

    @work(thread=True, exclusive=True, group="detail")
    @guarded
    def _build(self, fresh: bool = True) -> None:
        telemetry.reset()  # this open, not the session's history
        if fresh:
            # A new cache per build, so `r` genuinely re-reads rather than redrawing what
            # was already on screen. An expander is the other case: it re-writes rows out
            # of data the page has already read, and must not go back to the vCenter for
            # it — see `_rerender`.
            self._live = None
            self._host_cache = None
        try:
            with telemetry.span(f"page.{self.row['tag']}"):
                sections = self._sections()
        except Exception as exc:  # noqa: BLE001 - a broken page must still say why
            # A page reads managed objects directly, so an expired session surfaces here
            # rather than through the collector's own retry. One re-login and one rebuild:
            # anything else, or a second failure, is reported as it always was.
            if self.app.session.recover(exc):
                try:
                    sections = self._sections()
                except Exception as after:  # noqa: BLE001
                    sections = Text(f"\n  cannot read this object: {fault_text(after)}", style=theme.RED)
            else:
                sections = Text(f"\n  cannot read this object: {fault_text(exc)}", style=theme.RED)
        # INFO carries the shape of the problem; DEBUG carries the evidence. A page that
        # took two seconds in twelve calls and one that took two seconds in one call need
        # different fixes, and the count is the only thing that distinguishes them.
        log.info(f"page {self.row['tag']} · {telemetry.summary()}")
        telemetry.log_report(f"page {self.row['tag']} spans:", level="DEBUG", to=log)
        self.app.call_from_thread(self._paint, sections)

    def _rerender(self) -> None:
        """Repaint from what the page already read, for a toggle that only changes wording.

        `b` on a host shows each NIC's card name; `e` and `b` on a datastore open its disk
        lists and its disk groups. Every one of those strings is already in the data the
        page fetched when it opened — the expander decides whether the row *prints* it.

        Going through `render_all` for that dropped the prefetch, read the host's whole
        configuration back out of the vCenter, and put the loading spinner over a pane that
        was already correct. It looked like a reload because it was one. This keeps the
        caches, keeps the pane on screen, and swaps the text underneath it.
        """
        self.query_one("#actionlist", Static).update(self._actions())
        self._build(fresh=False)

    def _paint(self, sections: Text) -> None:
        info = self.query_one("#info", Static)
        info.loading = False
        info.update(sections)
        self.query_one("#stillloading", Spinner).spin(False)


    def _sections(self) -> Text:
        out = Text()
        with telemetry.span("block.alarms"):
            alarms = self._alarm_block()
        blocks = self._blocks()
        if alarms:
            blocks = [(f"ALARMS ({len(alarms)})", alarms), *blocks]
        for heading, rows in blocks:
            if not rows:
                continue
            if isinstance(heading, Text):
                out.append("\n ")
                out.append_text(heading)
                out.append("\n")
            else:
                out.append(f"\n {heading}\n", style=f"bold {theme.CYAN}")
            # Per-section label width, measured. A fixed width truncated LUN device names,
            # which are exactly the strings you paste into a support ticket.
            width = max([14] + [label.cell_len if isinstance(label, Text) else len(str(label))
                                for label, _v, _s in rows if label])
            for label, value, style in rows:
                if isinstance(label, Text):
                    # A label with a colour of its own, which is the HA mark beside a
                    # host's name. `:<14` on a `Text` pads its repr, so it is padded here.
                    out.append("   ")
                    padded = label.copy()
                    padded.pad_right(max(0, width - label.cell_len))
                    out.append_text(padded)
                    out.append("  ")
                elif label:
                    out.append(f"   {label:<{width}}  ", style=theme.MUTED)
                else:
                    # A blank label means a continuation line — used by the topology, which
                    # draws its own alignment and must not be indented into a label column.
                    out.append("   ")
                # A row may hand back a Text it has already coloured (service tags, an
                # address inside a sentence); a plain string takes the row style.
                if isinstance(value, Text):
                    out.append_text(value)
                    out.append("\n")
                else:
                    out.append(f"{value}\n", style=style or theme.INK)
        return out

    # What each page reads off its managed object, as whole top-level properties. Asked
    # for in one batched call before the page is built, rather than one at a time as each
    # renderer reaches for one. A property missing here is not a fault — it is fetched
    # lazily as it always was, once — so the list is an optimisation and never a contract.
    # One table for both surfaces — `pageview.PREFETCH` — because this pane had it and
    # `vm info` did not, which is how one surface read `config` once and the other eight
    # times for the same page.
    PREFETCH = pageview.PREFETCH

    def _slow_blocked(self) -> bool:
        """True during the first paint, for any block that has to read something.

        The rule is stricter than "does not need this page's managed object", because a
        block can read the whole inventory without touching it — the maintenance
        pre-flight walks the cluster and every VM on the host, a datastore page lists the
        hosts that mount it, the vCenter page counts everything. All free against a warm
        cache and all a round trip against a cold one, which is precisely the case the
        first paint exists for: the first page of a session, or the first after a refresh.
        """
        return getattr(self, "_fast", False)

    def _fast_sections(self) -> Text:
        """Everything the page can draw without asking the vCenter anything.

        Not a second renderer — the same one, run with the managed object withheld. Every
        builder already has that path, because a row can legitimately arrive without a
        live object (fixture data, a stale cache entry, an account that cannot see it),
        and it renders the properties the list query already collected. So the fast pass
        is free to write and cannot drift from the real page: it *is* the real page, minus
        the parts that need a round trip.

        The blocks it produces are a prefix of the full ones in the same order, so the
        second pass appends rather than reflows. Nothing the reader has already started
        reading moves under them.
        """
        self._fast = True
        try:
            with inventory.cache_only():
                return self._sections()
        except Exception as exc:  # noqa: BLE001 - the worker is still coming; never block on this
            log.debug(f"fast pass for {self.row['tag']} produced nothing: {exc}")
            return Text()
        finally:
            self._fast = False

    def live(self):
        """The page's managed object, reading each property at most once.

        Built for the duration of one page build and thrown away with it. Renderers still
        write `vm.config.hardware.device` and mean it; what changes is that the second
        renderer to write it does not pay for it again. A VM page fetched
        `VirtualMachine.config` eight separate times before this existed.
        """
        # getattr, not attribute access: a renderer is sometimes exercised against a
        # stand-in that never ran __init__, and a cache is the last thing that should
        # decide whether a block can be rendered at all.
        # The fast pass withholds the object on purpose: every builder's no-object path
        # is the content that needs no round trip, which is exactly what the first paint
        # should contain.
        if getattr(self, "_fast", False):
            return None
        if getattr(self, "_live", None) is None:
            obj = self.row.get("obj")
            if obj is None:
                return None
            session = getattr(self.app, "session", None)
            if session is None:
                return obj  # no session to prefetch through; the object still reads
            with telemetry.span("page.prefetch"):
                self._live = session.prefetch(obj, self.PREFETCH.get(self.row["tag"], ()))
        return self._live




    def _storage_info(self, vm):
        """One read per page: the policy lookup is a second endpoint, not a free call."""
        from .. import storage as storage_info

        if self._storage_cache is None:
            self._storage_cache = storage_info.vm_storage(self.app.session, vm)
        return self._storage_cache







    def _host_load(self, row):
        """CPU and memory usage, coloured by the gradient rather than by three buckets."""
        from ..objects import _host_cpu_pct, _host_mem_pct

        cells = self.bar_cells(BARE_RESERVE)
        out = []
        for label, pct in (("cpu", _host_cpu_pct(row)), ("memory", _host_mem_pct(row))):
            out.append((label, theme.bar_pct(pct, cells), theme.gradient(pct)))
        out.append(("vms", str(len(row.get("vm") or [])), None))
        return out





    def _disks_for(self, vm):
        return [d for d in self._disk_cache.get(vm.get("moref", ""), [])
                if isinstance(d, vim.VirtualDisk)]

    def _cdroms_for(self, vm):
        """CD/DVD drives with an ISO mounted — the ones that put a file on a datastore, so a
        datastore holding only somebody's ISO still shows why it is holding it. A client or
        host passthrough has no datastore file and is not one of these."""
        return [d for d in self._disk_cache.get(vm.get("moref", ""), [])
                if isinstance(d, vim.vm.device.VirtualCdrom)
                and isinstance(getattr(d, "backing", None),
                               vim.vm.device.VirtualCdrom.IsoBackingInfo)
                and (d.backing.fileName or "")]

    def _nics_for(self, vm):
        return [d for d in self._disk_cache.get(vm.get("moref", ""), [])
                if isinstance(d, vim.VirtualEthernetCard)]

    def _heading_with_hint(self, title: str, key: str, what: str) -> Text:
        """A section heading followed by the shortcut that opens what is inside it."""
        heading = Text(title, style=f"bold {theme.CYAN}")
        heading.append("   ")
        heading.append_text(key_hint(key, what))
        return heading





    def _disk_line(self, device, this_store: str, store_col: int) -> Text:
        """One disk, dimmed when it lives on some other datastore.

        Reachable through `space` on a datastore page (a straddling VM shows which disks are
        here); the test that covers it renders this rather than stubbing it.
        """
        gb = f"{device.capacityInKB * 1024 / GB:>7.0f} GB"
        filename = getattr(device.backing, "fileName", "") or ""
        return self._device_line(ops.disk_label(device), gb, theme.DISK, filename,
                                 this_store, store_col)

    def _cdrom_line(self, device, this_store: str, store_col: int) -> Text:
        """A mounted ISO, in the same shape as a disk — because on a datastore that holds
        one, the ISO is the reason the VM is on the page at all, and a disk list that hides
        it hides the answer."""
        iso, connected = ops.cdrom_attachment(device)
        mark = f"{'ISO' if connected else 'iso ✗':>7}   "
        return self._device_line(ops.cdrom_label(device), mark, theme.PEACH, iso or "",
                                 this_store, store_col)

    def _device_line(self, label: str, size: str, size_style: str, filename: str,
                     this_store: str, store_col: int) -> Text:
        """One disk or ISO under an expanded VM: its label, its size, the datastore it lives
        on and the file. Dimmed to `MUTED` — quiet but legible — when it is on *another*
        datastore, never to `LINE`, which is a hairline-rule colour and a black smear as
        text. The store column is **measured**, not a constant: a vSAN name is 26 cells and
        `{store:<18}` ran it straight into the path. See design/tui.md and design/README.md.
        """
        store = filename.split("]")[0].lstrip("[") if "]" in filename else ""
        here = store == this_store
        path = filename.split("] ")[-1] if "] " in filename else filename
        line = Text("     ")
        line.append(f"{label:<8}", style=theme.INK if here else theme.MUTED)
        line.append(f"{size}  ", style=size_style if here else theme.MUTED)
        line.append(f"{store:<{store_col}}", style=theme.DATASTORE_NAME if here else theme.MUTED)
        line.append(path, style=theme.MUTED)
        return line







    def _actions(self) -> Text:
        out = Text()
        entries = action_table.for_row(self.row)
        if not entries:
            out.append("\n  no actions for this object type\n", style=theme.MUTED)
            out.append("  its operations belong to the objects inside it\n", style=theme.MUTED)
            return out

        out.append("\n")
        # The note itself — why an action can't run, or what running it does — only shows
        # once the `x` pane is open. Some run long, and a column this narrow wrapped or
        # truncated them into something that read worse than not saying it at all.
        for action in entries:
            usable = action_table.available(action, self.row)
            # The full chord, not just the second key: this pane is a preview, and running
            # any of these is `x` *then* the key — showing `x-u` says the whole gesture.
            out.append(f"  x-{action_table.shown_key(action)}  ",
                       style=theme.AMBER if usable else theme.LINE)
            out.append(f"{action.label}\n", style=theme.INK if usable else theme.MUTED)
        return out

    # ── running an action ────────────────────────────────────────────────────
    def action_shell(self) -> None:
        """Ask who to connect as, then hand the terminal to ssh.

        Sending the command straight to ssh meant a VM went out as whoever launched this
        app — never who the operator actually wanted, since the guest is somebody else's
        machine. Asking first, prefilled with root for a host and blank for a VM, costs one
        keystroke and means the account in the command is always one someone chose.
        """
        address, default_user, why = ops.ssh_address(self.row)
        if not address:
            self._say(why or "nothing to connect to", warn=True)
            return

        self.app.push_screen(PromptScreen("ssh as", default_user), self._ssh_answer)

    def _ssh_answer(self, user: str | None) -> None:
        """What the prompt came back with. ``None`` is escape, and says nothing."""
        if user is None:
            return
        if not user:
            self._say("no user given — nothing to connect as", warn=True)
            return
        self._run_ssh(user)

    def _run_ssh(self, user: str) -> None:
        """Hand the terminal to ssh, and report what actually came of it.

        Textual's suspend restores the terminal properly first — without it ssh inherits a
        screen in raw mode and the session is unusable.

        Two things were wrong with taking it back afterwards. The exit status was thrown
        away, so a refused connection and a worked-for-an-hour session both ended on the
        same green `back from ssh user@address` — the only line an operator saw when the
        address was one their machine cannot route to, which is the report this comes from.
        And ssh writes *why* onto the normal screen, which resuming immediately covers with
        the app's alternate screen: the one sentence that explains it was on screen for a
        few milliseconds. So a failure now holds the screen until it has been read, and is
        said in the colour of a failure.

        The argv is a list from :func:`ops.ssh_argv` rather than a string split on spaces.
        `"a b"` typed into the box used to become `ssh a b@address` — a connection to a
        host called `a`, running `b@address` on it.
        """
        import subprocess
        import sys

        argv, why = ops.ssh_argv(self.row, user)
        if not argv:
            self._say(why or "nothing to connect to", warn=True)
            return

        line = shlex.join(argv)
        code: int | None = 0
        problem = ""
        with contextlib.ExitStack() as terminal:
            # Best-effort, and entered through a stack rather than a plain `with` so that
            # an environment which cannot give the terminal up — a headless driver, which
            # is also what a test drives — still runs the hand-off instead of taking the
            # app down with `SuspendNotSupported` out of a key handler. The child inherits
            # the same descriptors either way; what suspend buys is the raw-mode screen
            # being restored first, without which the session is unusable.
            with contextlib.suppress(SuspendNotSupported):
                terminal.enter_context(self.app.suspend())
            print(f"\n{line}\n", flush=True)
            try:
                code = subprocess.call(argv)
            except FileNotFoundError:
                code, problem = None, "ssh is not on PATH"
            except KeyboardInterrupt as exc:
                log_absent("run ssh", exc)
                code, problem = None, "interrupted"
            if code:
                print(f"\nssh exited {code} — press enter to return ", end="", flush=True)
                if sys.stdin.isatty():
                    with contextlib.suppress(EOFError, KeyboardInterrupt):
                        input()

        if problem:
            self._say(f"{line} — {problem}", warn=True)
        elif code:
            self._say(f"ssh exited {code} · {line}", warn=True)
        else:
            self._say(f"back from {line}")

    def action_events(self) -> None:
        """What vCenter has recorded about this object lately.

        On the vCenter itself there is no managed object to scope to — and none is wanted:
        an unscoped filter is every event on the vCenter, which is exactly what the root of
        the tree should show. Every other type needs its reference, since without one the
        query would silently widen from "this VM" to "everything".
        """
        if self.row.get("obj") is None and self.row["tag"] != "vc":
            self._say("this object has no live reference to read events from", warn=True)
            return
        self.app.push_screen(EventScreen(self.app.session, self.row))

    def action_actions(self) -> None:
        """Open the operations for this object. The one way to run any of them."""
        entries = action_table.for_row(self.row)
        if not entries:
            self._say("no actions for this object type — its operations belong to what is "
                      "inside it", warn=True)
            return
        self.app.push_screen(
            ActionScreen(self.row, list(entries)),
            lambda action: self._begin(action) if action else None,
        )

    def on_key(self, event) -> None:
        if self._busy:
            return
        # Expansion toggles, not operations: they change what this page shows and nothing
        # on the vCenter, so they stay on their own keys.
        if self.row["tag"] == "ds" and event.key == "space":
            event.stop()
            self._disks_expanded = not self._disks_expanded
            self._rerender()
            return
        if self.row["tag"] == "ds" and event.key == "b":
            event.stop()
            self._groups_expanded = not self._groups_expanded
            self._rerender()
            return
        # The same key, on the page where it has the same meaning: show me the rest of
        # this row. On a host that is each NIC's card — `Ethernet Controller X710 for
        # 10GbE SFP+` — which is what a vendor asks for and what the row has no room for.
        if self.row["tag"] == "h" and event.key == "b":
            event.stop()
            self._nics_expanded = not self._nics_expanded
            self._rerender()
            return

    def _begin(self, action) -> None:
        if action.prompt:
            self.app.push_screen(
                PromptScreen(action.prompt, lines=getattr(action, "prompt_lines", 1)),
                lambda value: self._maybe_confirm(action, value),
            )
        else:
            self._maybe_confirm(action, None)

    def _begin_deploy(self, answers: dict) -> None:
        """Start the clone the form described, and report where the page reports."""
        self._say(f"deploying {answers['name']} from {self.row.get('name', '?')} …")
        self._run_deploy(self.row, answers)

    def _deploy_done(self, name: str, problem: str, failed: bool) -> None:
        """What `DeployRunner` calls back into. The Template Manager has one of these too:
        the work is shared, and where its result is shown is not."""
        if failed:
            self._say(f"deploy failed: {problem}", warn=True)
            return
        self._say(f"{theme.OK} {name} deployed")
        self.app.session.invalidate("vm")

    def _open_pane(self, action) -> None:
        """Hand off to the screen this entry names."""
        if action.opens == "services":
            from .services import ServiceScreen

            self.app.push_screen(ServiceScreen(self.row))
        elif action.opens == "console":
            # Not a fire-and-report action: its whole output is a URL to read and copy.
            urls = ops.console_url(self.app.session, self.row["obj"])
            self.app.push_screen(ConsoleScreen(self.row.get("name", ""), urls))
        elif action.opens == "mount":
            from .mount import MountScreen

            self.app.push_screen(MountScreen(self.app.session, self.row))
        elif action.opens == "remove":
            from .mount import RemoveScreen

            self.app.push_screen(RemoveScreen(self.app.session, self.row))
        elif action.opens == "add-datastore":
            from .mount import AddDatastoreWizard

            self.app.push_screen(AddDatastoreWizard(self.app.session, self.row))
        elif action.opens == "inspector":
            from .inspector import InspectorScreen

            self.app.push_screen(InspectorScreen(self.app.session, self.row))
        elif action.opens == "deploy":
            from .deploy import DeployForm

            self.app.push_screen(
                DeployForm(self.app.session, self.row),
                lambda answers: self._begin_deploy(answers) if answers else None,
            )
        elif action.opens == "releases":
            from .releases import ReleaseScreen

            self.app.push_screen(ReleaseScreen(self.row))
        elif action.opens == "nics":
            from .nics import NicScreen

            self.app.push_screen(NicScreen(self.app.session, self.row))
        elif action.opens == "guest-ps":
            from .guest import GuestProcessScreen

            self.app.push_screen(GuestProcessScreen(self.app.session, self.row))
        elif action.opens == "guest-run":
            from .guest import GuestRunScreen

            self.app.push_screen(GuestRunScreen(self.app.session, self.row))
        elif action.opens == "guest-files":
            from .guest import GuestFilesScreen

            self.app.push_screen(GuestFilesScreen(self.app.session, self.row))
        elif action.opens == "vmotion":
            from .vmotion import VMotionScreen

            self.app.push_screen(VMotionScreen(self.app.session, self.row))
        elif action.opens == "svmotion":
            from .svmotion import SvMotionScreen

            self.app.push_screen(SvMotionScreen(self.app.session, self.row))
        elif action.opens == "xvmotion":
            from .xvmotion import XvMotionWizard

            others = [name for name in config.load().environments
                      if name != env_of(self.app.session)]
            if not others:
                self._say("no other environment is registered to migrate into", warn=True)
                return
            self.app.push_screen(XvMotionWizard(self.app.session, self.row))

    def _maybe_confirm(self, action, value) -> None:
        if action.prompt and not value:
            return
        if action.confirm:
            self.app.push_screen(
                ConfirmActionScreen(
                    f"{action.label} · {self.row.get('name', '')}", action.confirm,
                    destructive=getattr(action, "destructive", False)),
                lambda ok: self._run(action, value) if ok else None,
            )
            return
        self._run(action, value)

    def _run(self, action, value) -> None:
        # Entries that open a screen rather than run an operation. Three of them were three
        # special cases keyed off the letter, which is how a fourth would have become a
        # fourth; the table says which now.
        if getattr(action, "opens", None):
            self._open_pane(action)
            return
        self._busy = True
        self._say(f"{action.label} …")
        self._execute(action, value)

    @work(thread=True, exclusive=True)
    @guarded
    def _execute(self, action, value) -> None:
        """vSphere calls block, so they run off the UI thread."""
        try:
            result = action.run(self.app.session, self.row, value)
            self.app.call_from_thread(self._done, f"{action.label}: {result}", False)
        except Exception as exc:  # noqa: BLE001 - reported in the pane, never a crash
            # `remade` rather than the guard's retry: this runs whatever the actions pane
            # offers, and half of those destroy something.
            message = (remade(self, exc) or getattr(exc, "message", None) or str(exc))
            self.app.call_from_thread(self._done, f"{action.label} failed: {message}", True)

    def _done(self, message: str, failed: bool) -> None:
        self._busy = False
        self._say(message, warn=failed)
        self.app.session.invalidate(self.row["tag"])
        self.action_reload()

    def _say(self, message: str, *, warn: bool = False) -> None:
        self.query_one("#result", Static).update(
            Text(f" {message}", style=theme.RED if warn else theme.GREEN)
        )

    # ── navigation ───────────────────────────────────────────────────────────
    def apply_settings(self) -> None:
        """Icons and bar widths are chosen as the page is drawn, so it is drawn again — a
        redraw, not a reload: the data has not changed, only how it is shown, and `reload`
        now goes to vCenter for fresh figures, which a settings toggle has no reason to."""
        self.render_all()

    def action_reload(self) -> None:
        from .. import inventory

        # Drop the cached rows first: `resolve_one` reads from the session cache, so without
        # this `r` handed back the same row — and the same `summary.quickStats` load figures,
        # which is exactly what a refresh is for. An action's own reload already invalidates
        # (see `_done`); the manual key did not.
        self.app.session.invalidate(self.row["tag"])
        try:
            self.row = inventory.resolve_one(self.app.session, self.row["moref"], self.row["tag"])
        except Exception:  # noqa: BLE001 - the object may have just been destroyed
            self.action_leave()
            return
        self._disk_cache.clear()
        self._storage_cache = None
        self.render_all()

    def action_leave(self) -> None:
        self.app.pop_screen()

    def action_related(self) -> None:
        """Open one of the objects related to this one.

        Named for the idea rather than for the picker: the explorer runs the same thing on
        the same key, and two names for one meaning is what the keymap test reads as two
        meanings — correctly, because a key that means "open a child" on one screen and
        "go to something related" on another is two keys wearing one letter.

        A detail pane is a rendered block of text, not a widget tree, so its rows cannot be
        selected. Rather than rebuild every page as a table, the objects it lists are
        offered as a chooser — the same one-key-per-entry pattern as Ctrl+Y.
        """
        groups = self._children()
        if not groups:
            self._say("nothing related to open from here", warn=True)
            return
        self.app.push_screen(
            ChildPicker(self.row.get("name", "?"), groups, show_path=False),
            lambda row: self.app.push_screen(DetailScreen(row)) if row else None,
        )


    def action_copy_menu(self) -> None:
        items = self._copyables()
        if not items:
            self._say("nothing to copy on this object", warn=True)
            return
        self.app.push_screen(CopyScreen(self.row.get("name", "?"), items, row=self.row))

    def _copyables(self) -> list[tuple[str, str]]:
        """This page's clipboard entries.

        The rule lives in `pageview`: the three list screens want the same answer and were
        each constructing one of *these* — a 2,557-line Screen — to compute a list of
        strings from a row and a session.
        """
        return pageview.copyables(self.app.session, self.row)
