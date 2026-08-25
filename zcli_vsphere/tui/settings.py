"""Application settings, on <kbd>F10</kbd>.

Deliberately small. These are the choices that change what you see rather than what the
tool does, and each is here because a reasonable person could want either answer: whether
to draw Nerd Font icons, whether infrastructure VMs belong in a "what runs where" view,
and how wide a usage bar should be on the terminal in front of you.

Saved the moment you change them — a settings screen with an OK button is a settings screen
you can lose changes in.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from .. import config, log, theme
from ..config import EVENT_PAGE_MIN
from .widgets import PaneBar, pane_hints, pane_title, type_marker


@dataclass(frozen=True)
class Option:
    """One setting. A number when it has a range, a checkbox when it does not."""

    attr: str
    label: str
    why: str = ""
    # Which block of the pane it belongs to. Headings, not tabs or sub-screens: the list
    # is long enough to need grouping and nowhere near long enough to need navigating,
    # and a heading costs no key and no new idea. `↑↓` still walks the settings and skips
    # the headings, so there is exactly one way to move around in here.
    section: str = ""
    lo: int = 0
    hi: int = 0
    # A fixed set of values, stepped with the same keys a number is. Third and last kind
    # of control here — anything needing a fourth belongs on a screen of its own.
    choices: tuple[str, ...] = ()
    # The values worth having, for a number whose useful range is not a smooth one. Enter
    # offers them as a list, and `+`/`-`/`←`/`→` walk them instead of counting by twos:
    # stepping a page size of 100 two events at a time is a control that technically works.
    presets: tuple[int, ...] = ()
    # Attribute that, when on, makes this one inert — shown, but greyed and explained
    # rather than hidden, so nobody hunts for a setting that is only temporarily moot.
    inert_when: str = ""
    # When set, `attr` names a *list* on the settings and this is the value toggled in and
    # out of it. The fourth and last kind of control here — anything needing a fifth wants
    # a screen of its own rather than another branch in this one.
    member: str = ""

    @property
    def numeric(self) -> bool:
        return self.hi > self.lo

    @property
    def stepped(self) -> bool:
        """Anything `+`/`-` walks, which is both the numbers and the choices."""
        return self.numeric or bool(self.choices)

    def value_of(self, settings):
        if self.member:
            return self.member in getattr(settings, self.attr)
        return getattr(settings, self.attr)


def _tree_options() -> list[Option]:
    """One toggle per expandable type, built from the registry.

    Written out by hand this would be seven records that go stale the moment the hierarchy
    table grows an edge — which is the same argument the column descriptors make, and the
    reason `EXPANDABLE` is derived there rather than listed here.
    """
    from ..objects import EXPANDABLE, TYPES

    return [
        Option(
            "tree_expanded",
            # `.title`, not `plural.title()`: "VAPPS".title() is "Vapps", and vApp is a
            # product name rather than a word. The descriptor already knows this.
            TYPES[tag].title,
            member=tag,
            section="EXPLORER · expand these by default",
        )
        for tag in EXPANDABLE
    ]


def _task_column_options() -> list[Option]:
    """One toggle per Tasks column, built from the view's own descriptors.

    Same argument as the tree types: written out here they would be a second list of
    columns to keep in step with the first, and the first is the one that draws.
    """
    from .panes import TaskScreen

    return [
        Option("task_columns", header.title(), member=key, section="TASKS · columns")
        for key, header, _get in TaskScreen.COLUMNS
    ]


OPTIONS: list[Option] = [
    Option(
        "theme",
        "Colour theme",
        "auto asks the terminal what colour it is painted — over ssh that answer comes "
        "from the terminal you are sitting at, not the host",
        choices=("auto", "dark", "light"),
        section="APPEARANCE",
    ),
    Option(
        "full_urls",
        "Show console links in full",
        "off shortens the middle of a ~250-character URL — the part that is an opaque "
        "one-shot ticket. ^Y copies the whole thing either way",
        section="APPEARANCE",
    ),
    Option(
        "icons",
        "Nerd Font icons for object types",
        "off shows coloured three-letter tags — for a font without icons",
        section="APPEARANCE",
    ),
    Option(
        "auto_bars",
        "Auto-size bars to the terminal",
        "bars grow with the pane they are drawn in — one layout from 80x24 to ultrawide",
        section="APPEARANCE",
    ),
    Option(
        "bar_width",
        "Fixed bar width",
        "used when auto-size is off, so the picture is identical on every terminal",
        lo=theme.BAR_MIN,
        hi=theme.BAR_MAX,
        presets=(6, 8, 10, 12, 16, 20, 24, 32, 40),
        inert_when="auto_bars",
        section="APPEARANCE",
    ),
    Option(
        "mouse",
        "Let this app use the mouse",
        "off hands the mouse back to your terminal — its own selection, its own "
        "scrollback, its own paste. Every key still works",
        section="INPUT",
    ),
    Option(
        "hide_agent_vms",
        "Hide vCLS and other agent VMs in Hosts & Clusters",
        "by config.managedBy, never by name — always shown in VMs & Folders",
        section="EXPLORER",
    ),
    *_tree_options(),
    Option(
        "event_page",
        "Events pane: how many to read at a time",
        "one read per page; scrolling to the bottom fetches the next",
        lo=EVENT_PAGE_MIN,
        hi=1000,
        presets=(100, 200, 500, 1000),
        section="DATA",
    ),
    Option(
        "index_ttl_minutes",
        "Cross-environment index: minutes before stale",
        "Ctrl+K searches the vCenters you are not connected to from a file on disk — "
        "names, paths, morefs and addresses, written by `zcli-vsphere index`, never "
        "fetched behind your back. Past this age an answer from it is still shown and "
        "still labelled with how old it is; this is only where it starts saying so.",
        lo=1,
        hi=1440,
        presets=(5, 15, 30, 60, 120, 360, 720, 1440),
        section="DATA",
    ),
    Option(
        "log_level",
        "Log viewer level  [F12]",
        "what F12 shows — the file always records DEBUG, so this costs you nothing",
        choices=log.PANE_LEVELS,
        section="DATA",
    ),
    *_task_column_options(),
]


def tabs(options: list[Option] | None = None) -> list[str]:
    """The tab names, in the order their first setting appears.

    A tab is the part of a section before the `·`, so `TASKS · columns` stays one heading
    inside the TASKS tab rather than becoming a tab of its own. Derived rather than listed
    because a list here would be one more thing to update when a setting is added, and
    forgetting it would hide the setting entirely.
    """
    out: list[str] = []
    for option in (options if options is not None else OPTIONS):
        name = option.section.split("·")[0].strip() or "GENERAL"
        if name not in out:
            out.append(name)
    return out


def tab_of(option: Option) -> str:
    return option.section.split("·")[0].strip() or "GENERAL"


class ValueScreen(ModalScreen[object]):
    """The values worth having for one setting, as a list.

    Counting to a thousand in twos is a control that technically works: `+` on a page size
    is correct arithmetic and useless, because the answers anybody wants are a handful of
    round numbers. Enter offers those instead, and the stepper still walks the same list
    for the times a nudge is what you meant.

    Same skeleton as every other pane in this app — title bar, body, footer naming its own
    keys — because a chooser that looks slightly different from its neighbours reads as a
    different kind of thing.
    """

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("enter", "pick", "choose", show=False),
        Binding("down,j", "next", "next", show=False),
        Binding("up,k", "prev", "previous", show=False),
    ]

    def __init__(self, title: str, values: list, current: object, note: str = ""):
        super().__init__()
        self.title_text = title
        self.values = values
        self.note = note
        self.cursor = values.index(current) if current in values else 0

    def compose(self) -> ComposeResult:
        with Vertical(id="values", classes="pane-modal"):
            yield PaneBar(pane_title(self.title_text), classes="pane-title")
            # `VerticalScroll`, as every other pane body is: a plain `Vertical` inside an
            # auto-height modal collapsed to nothing, and the pane rendered as an empty
            # frame over the page behind it.
            with VerticalScroll(classes="pane-body"):
                yield Static(id="values-list")
            yield PaneBar(pane_hints(("↑↓", "move"), ("enter", "choose"), ("esc", "close")),
                          classes="pane-hints")

    def on_mount(self) -> None:
        self._paint()

    def _paint(self) -> None:
        out = Text()
        for index, value in enumerate(self.values):
            selected = index == self.cursor
            out.append(f" {theme.CURSOR if selected else ' '} ", style=theme.AMBER)
            out.append(f"{value}\n", style=theme.INK if selected else theme.MUTED)
        if self.note:
            out.append(f"\n  {self.note}", style=theme.MUTED)
        self.query_one("#values-list", Static).update(out)

    def action_next(self) -> None:
        self.cursor = (self.cursor + 1) % len(self.values)
        self._paint()

    def action_prev(self) -> None:
        self.cursor = (self.cursor - 1) % len(self.values)
        self._paint()

    def action_pick(self) -> None:
        self.dismiss(self.values[self.cursor])

    def action_close(self) -> None:
        self.dismiss(None)


class SettingsScreen(ModalScreen[None]):
    BINDINGS = [
        # `left` is back, the same as on a detail page and in every tree. Enter is *not*
        # here: it means "act on the selection" everywhere else in this app, and the
        # keymap test is right that it cannot also mean "close" in one pane. It is bound
        # to the toggle below, which is what acting on a setting is.
        # `left` is not close here any more: it steps to the previous section, the same
        # as it steps to the previous phase in the migration wizard. One gesture for
        # "the part before this one", wherever a pane has parts.
        Binding("escape,q,f10", "close", "close", show=False),
        Binding("space", "toggle", "toggle", show=False),
        # Tab walks the sections, as it walks the views on the bar behind this pane. It
        # was the arrows, which cost this pane the one gesture a `‹ value ›` control asks
        # for — the row says which way it goes and the arrows did something else.
        Binding("tab", "next_section", "next section", show=False, priority=True),
        Binding("shift+tab", "previous_section", "previous section", show=False, priority=True),
        # Aliases, costless, for a terminal that eats Tab.
        Binding("greater_than_sign", "next_section", "next section", show=False),
        Binding("less_than_sign", "previous_section", "previous section", show=False),
        Binding("down,j", "next", "next", show=False),
        Binding("up,k", "prev", "previous", show=False),
        # The arrows adjust the value under the cursor: a control drawn as `‹ 200 ›` is
        # asking to be walked with the keys that point the same way. `priority` because a
        # scroll container binds them for its own scrolling.
        # No `h`/`l` aliases: `h` is ssh on a detail page, and a key cannot mean "open a
        # shell on this host" in one pane and "make the number smaller" in another.
        Binding("right", "more", "increase", show=False, priority=True),
        Binding("left", "less", "decrease", show=False, priority=True),
        Binding("minus", "less", "decrease", show=False),
        Binding("plus,equals_sign", "more", "increase", show=False),
        # Enter acts on the selection, as it does everywhere else in this app: a list of
        # the values worth having for a number, and a tick for a checkbox. It used to
        # apply-and-close, which was a second name for `esc` — everything here is saved
        # the moment it changes.
        Binding("enter", "choose", "values", show=False),
    ]

    def __init__(self, tab: str | None = None):
        super().__init__()
        self.cursor = 0
        # Opens on the first section. A caller may name one — a view that grows a settings
        # link should land you where its settings are, not at the top of somebody else's.
        self.tab = tab if tab in tabs() else tabs()[0]

    def compose(self) -> ComposeResult:
        with Vertical(id="settings", classes="pane-modal"):
            yield PaneBar(pane_title("Settings"), id="settings-title",
                          classes="pane-title")
            # One tab per view. Headings were enough while there were nine settings; the
            # list grows with every view that gains one, and a pane you scroll past three
            # groups to reach the fourth is a pane that hides its own contents.
            yield Static(id="settings-tabs")
            # Scrolls, like the help overlay and the log viewer. The list grew past a
            # screen the moment it had sections, and a settings pane you cannot reach the
            # bottom of is the same fault the website's rail had.
            body = VerticalScroll(id="settings-body", classes="pane-body")
            # A focusable scroll container takes `up`/`down` for its own scrolling, which
            # left the cursor stuck on the first setting while the pane scrolled underneath
            # it — the keys did something, just not the thing the footer promises. The
            # arrows belong to the list; this pane scrolls because the selection moves.
            body.can_focus = False
            with body:
                yield Static(id="settings-text")
            yield PaneBar(
                pane_hints(("tab", "section"), ("↑↓", "move"), ("←→", "adjust"),
                           ("space", "toggle"), ("enter", "values"), ("esc", "close")),
                id="settings-hint", classes="pane-hints",
            )

    def on_mount(self) -> None:
        self._paint()

    # All three controls are this wide, so every label starts in the same column. A
    # checkbox and a stepper next to each other is exactly the sort of pairing that
    # otherwise ends up two cells apart — and adding the level chooser at its natural
    # width shifted every label below it by two.
    CELL = 9

    def _value(self, option: Option, settings, *, inert: bool) -> Text:
        style = theme.MUTED if inert else theme.AMBER
        if option.choices:
            # WARNING is the longest level, and it is exactly what this fits.
            return Text(f"‹{getattr(settings, option.attr):^7}›", style=style)
        if not option.numeric:
            on = option.value_of(settings)
            # `theme.CHECK`, not a literal: this is the fourth place in the app that
            # draws a box, and the third one to have been spelled differently.
            box = f"[{theme.CHECK}]" if on else "[ ]"
            return Text(f"{box:<{self.CELL}}",
                        style=theme.AMBER if on else theme.MUTED)
        return Text(f"{f'‹{getattr(settings, option.attr):>3} ›':<{self.CELL}}", style=style)

    def _options(self) -> list[Option]:
        """The settings in the current tab."""
        return [option for option in OPTIONS if tab_of(option) == self.tab]

    def _paint_tabs(self) -> None:
        line = Text(" ")
        for name in tabs():
            current = name == self.tab
            line.append(f" {name} ",
                        style=f"bold {theme.BAR} on {theme.AMBER}" if current else theme.MUTED)
            line.append(" ")
        self.query_one("#settings-tabs", Static).update(line)

    def action_next_section(self) -> None:
        self._step_tab(1)

    def action_previous_section(self) -> None:
        self._step_tab(-1)

    def _step_tab(self, by: int) -> None:
        names = tabs()
        self.tab = names[(names.index(self.tab) + by) % len(names)]
        # The cursor belongs to the tab, not to the pane: coming back to a section should
        # not land wherever the last one left off.
        self.cursor = 0
        self._paint()

    def _paint(self) -> None:
        settings = self.app.settings
        self._paint_tabs()
        out = Text()
        section = ""
        previous = ""
        # Where each option's row actually landed, counted as the text is built. An
        # estimate from the option list was wrong on the first row and scrolled the pane
        # away from the top the moment it opened — and there is no need to guess when the
        # thing being measured is being written right here.
        self._line_of: list[int] = []
        for index, option in enumerate(self._options()):
            previous = section
            if option.section != section:
                # No leading blank on the first heading: the body already has a line of
                # padding above it, and two blanks under a title reads as a rendering
                # fault rather than as spacing.
                first = not section
                section = option.section
                out.append(("" if first else "\n") + f"  {section}\n",
                           style=f"bold {theme.CYAN}")
            inert = bool(option.inert_when) and getattr(settings, option.inert_when)
            selected = index == self.cursor
            # A cursor mark, not just a brighter label. The rows in a group of toggles are
            # three words each, and "which one is selected" cannot rest on weight alone.
            gap = "\n" if option.why or option.section != previous else ""
            self._line_of.append(out.plain.count("\n") + len(gap))
            out.append(f"{gap} {theme.CURSOR if selected else ' '} ", style=theme.AMBER)
            out.append_text(self._value(option, settings, inert=inert))
            out.append(f" {option.label}\n",
                       style=theme.MUTED if inert or not selected else theme.INK)
            if option.why:
                why = f"{option.why} · auto-size is on" if inert else option.why
                # Wrapped to the pane, indented under the label. Most of these are one
                # line; the index needed four to say what the index *is*, and unwrapped it
                # ran off the side of the dialog as a single line nobody could read.
                for line in textwrap.wrap(why, self._prose_width()) or [""]:
                    out.append(f"       {line}\n", style=theme.MUTED)
            previous = option.section

        # The preview belongs to the settings it previews. It drew under every tab — a row
        # of type icons and a usage bar under TASKS' column list, previewing nothing on
        # screen and answering a question nobody had asked there.
        if self.tab == tab_of(OPTIONS[0]):
            self._paint_preview(out, settings)
        self.query_one("#settings-text", Static).update(out)
        self._reveal()

    def _paint_preview(self, out: Text, settings) -> None:
        """What the appearance settings actually produce, on this terminal."""
        # Show the effect rather than describing it: the same row, both ways.
        out.append("\n  preview   ", style=theme.MUTED)
        for tag in ("dc", "cl", "h", "vm", "ds", "pg", "va"):
            out.append_text(type_marker(tag, settings.icons))

        # And the bar at the width these settings actually produce here, measured from
        # this widget — resize the terminal with the screen open and it follows.
        space = self._preview_space()
        cells = theme.bar_cells(space, settings)
        out.append("\n            ")
        out.append_text(theme.bar_text(64, cells, theme.gradient(64)))
        note = f"{cells} cells"
        if not settings.auto_bars and cells < settings.bar_width:
            # A fixed width is a request, not a guarantee: a bar that will not fit wraps
            # the line it is on, so the pane wins and the reason is stated here rather
            # than left as a number that silently disagrees with the setting above.
            note += f" — {settings.bar_width} will not fit this terminal"
        out.append(f"  64%   {note}", style=theme.MUTED)
        out.append("\n")

    def _reveal(self) -> None:
        """Keep the selected row on screen. Without this the cursor walks off the bottom
        and the pane looks like it has stopped responding."""
        body = self.query_one("#settings-body", VerticalScroll)
        if not self._line_of or body.size.height <= 0:
            return
        line = self._line_of[self.cursor]
        top, bottom = body.scroll_offset.y, body.scroll_offset.y + body.size.height
        # Two lines of context either side: a selected row flush against the edge reads as
        # the end of the list.
        if line - 2 < top:
            body.scroll_to(y=max(0, line - 2), animate=False)
        elif line + 3 > bottom:
            body.scroll_to(y=line + 3 - body.size.height, animate=False)

    def _prose_width(self) -> int:
        """How much room a description has, measured from the pane it is drawn in."""
        body = self.query_one("#settings-body", VerticalScroll)
        # Before layout a scroll container reports zero; the modal's own ceiling is the
        # honest fallback, and the next paint corrects it anyway.
        width = body.size.width or min(self.app.size.width, 96)
        return max(40, width - 9)

    def _preview_space(self) -> int:
        """What a bar could have on the page behind this modal, not inside it.

        The dialog is deliberately narrower than the pane it is previewing, so measuring
        itself would show a bar nobody will ever see.
        """
        from .detail import BARE_RESERVE, info_width

        return info_width(self.app.size.width) - BARE_RESERVE

    def _toggle_member(self, option: Option) -> None:
        """Add or remove one type from a list setting, kept sorted.

        Sorted on write so the pane's own rows cannot start reordering themselves as a
        side effect of being changed.
        """
        current = set(getattr(self.app.settings, option.attr))
        current.symmetric_difference_update({option.member})
        self._save(option.attr, sorted(current))

    def _save(self, attr: str, value: object) -> None:
        setattr(self.app.settings, attr, value)

        # Persist immediately, into the same encrypted store as everything else.
        cfg = config.load()
        setattr(cfg.settings, attr, value)
        config.save(cfg)
        # Applied to the running app, not just saved: a setting whose effect you have to
        # restart to see is a setting nobody believes they changed. The driver is told to
        # stop tracking and the terminal has the mouse back immediately.
        if attr == "mouse" and not self.app.set_mouse(bool(value)):
            self.app.notify("saved — it takes effect the next time the app starts")
        if attr == "theme":
            # The one setting the stylesheet cares about. Everything else is decided while
            # a screen is being built, which `settings_changed` below covers; the colours
            # are resolved when Textual *parses*, so the CSS has to go round again.
            from .. import palette

            palette.apply(None, str(value))
            self.app.repaint_palette()
        self._paint()
        # And show it. The view behind this pane is what the setting is *about*, so it is
        # rebuilt as the setting changes rather than when the pane is closed — a footer
        # that says "saved" while nothing on screen moves is a footer nobody believes.
        self.app.settings_changed()

    def action_next(self) -> None:
        self.cursor = (self.cursor + 1) % max(1, len(self._options()))
        self._paint()

    def action_prev(self) -> None:
        self.cursor = (self.cursor - 1) % max(1, len(self._options()))
        self._paint()

    def action_choose(self) -> None:
        """Enter: act on the selection.

        A list of the values worth having for a number or a choice, a tick for a checkbox.
        It used to apply-and-close, which was a second name for `esc`: everything in here
        is saved the moment it changes, so there was never anything to submit.
        """
        option = self._options()[self.cursor]
        if option.choices:
            values = list(option.choices)
        elif option.presets:
            values = list(option.presets)
        else:
            # Nothing to choose from: a checkbox, or a number whose whole range is
            # sensible. `space` is what that row wants and this is the same gesture.
            self.action_toggle()
            return

        note = ""
        if option.inert_when and getattr(self.app.settings, option.inert_when):
            note = f"{option.why} · auto-size is on" if option.why else ""

        def apply(value: object) -> None:
            if value is not None:
                self._save(option.attr, value)

        self.app.push_screen(ValueScreen(option.label, values,
                                         getattr(self.app.settings, option.attr), note),
                             apply)

    def action_toggle(self) -> None:
        option = self._options()[self.cursor]
        if option.member:
            self._toggle_member(option)
            return
        if option.stepped:
            # Space on a number or a choice is a miss, not a request to do nothing: step
            # it, so the one key that works everywhere else works here too.
            self.action_more()
            return
        self._save(option.attr, not getattr(self.app.settings, option.attr))

    def _step(self, by: int) -> None:
        option = self._options()[self.cursor]
        if option.choices:
            values = list(option.choices)
            current = getattr(self.app.settings, option.attr)
            index = values.index(current) if current in values else 0
            # Wraps, unlike a number: a four-item ring has no far end to get stuck at,
            # and stepping off it would leave `space` doing nothing on the last value.
            self._save(option.attr, values[(index + (1 if by > 0 else -1)) % len(values)])
            return
        if not option.numeric:
            return
        current = getattr(self.app.settings, option.attr)
        if option.presets:
            # Along the list rather than by twos. From a value that is not on it — a config
            # edited by hand, or a default that predates the list — the first step lands on
            # the nearest one in the direction asked for.
            values = sorted(option.presets)
            ahead = [v for v in values if v > current] if by > 0 else \
                    [v for v in reversed(values) if v < current]
            self._save(option.attr, ahead[0] if ahead else current)
            return
        self._save(option.attr, max(option.lo, min(option.hi, current + by)))

    def action_more(self) -> None:
        self._step(2)

    def action_less(self) -> None:
        self._step(-2)

    def action_close(self) -> None:
        """Close, and make sure the view behind carries the settings.

        Dismiss *first*. Rebuilding the explorer re-focuses its tree, and a screen that is
        no longer the focused one cannot dismiss itself — so doing it the other way round
        applied the settings perfectly and then left the pane open on top of them.
        """
        self.dismiss(None)
        self.app.settings_changed()
