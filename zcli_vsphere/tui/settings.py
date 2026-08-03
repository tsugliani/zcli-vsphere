"""Application settings, on <kbd>F10</kbd>.

Deliberately small. These are the choices that change what you see rather than what the
tool does, and each is here because a reasonable person could want either answer: whether
to draw Nerd Font icons, whether infrastructure VMs belong in a "what runs where" view,
and how wide a usage bar should be on the terminal in front of you.

Saved the moment you change them — a settings screen with an OK button is a settings screen
you can lose changes in.
"""

from __future__ import annotations

from dataclasses import dataclass

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

from .. import config, log, theme
from .widgets import pane_hints, type_marker


@dataclass(frozen=True)
class Option:
    """One setting. A number when it has a range, a checkbox when it does not."""

    attr: str
    label: str
    why: str
    lo: int = 0
    hi: int = 0
    # A fixed set of values, stepped with the same keys a number is. Third and last kind
    # of control here — anything needing a fourth belongs on a screen of its own.
    choices: tuple[str, ...] = ()
    # Attribute that, when on, makes this one inert — shown, but greyed and explained
    # rather than hidden, so nobody hunts for a setting that is only temporarily moot.
    inert_when: str = ""

    @property
    def numeric(self) -> bool:
        return self.hi > self.lo

    @property
    def stepped(self) -> bool:
        """Anything `+`/`-` walks, which is both the numbers and the choices."""
        return self.numeric or bool(self.choices)


OPTIONS: list[Option] = [
    Option(
        "icons",
        "Nerd Font icons for object types",
        "off shows coloured three-letter tags — for a font without icons",
    ),
    Option(
        "hide_agent_vms",
        "Hide vCLS and other agent VMs in Hosts & Clusters",
        "by config.managedBy, never by name — always shown in VMs & Folders",
    ),
    Option(
        "auto_bars",
        "Auto-size bars to the terminal",
        "bars grow with the pane they are drawn in — one layout from 80x24 to ultrawide",
    ),
    Option(
        "bar_width",
        "Fixed bar width",
        "used when auto-size is off, so the picture is identical on every terminal",
        lo=theme.BAR_MIN,
        hi=theme.BAR_MAX,
        inert_when="auto_bars",
    ),
    Option(
        "index_ttl_minutes",
        "Cross-environment index: minutes before stale",
        "an older answer is still shown, with its age — this is where stale starts",
        lo=1,
        hi=1440,
    ),
    Option(
        "log_level",
        "Log viewer level  [F12]",
        "what F12 shows — the file always records DEBUG, so this costs you nothing",
        choices=log.PANE_LEVELS,
    ),
]


class SettingsScreen(ModalScreen[None]):
    BINDINGS = [
        Binding("escape,q,f10", "close", "close", show=False),
        Binding("space", "toggle", "toggle", show=False),
        Binding("down,j", "next", "next", show=False),
        Binding("up,k", "prev", "previous", show=False),
        Binding("minus", "less", "narrower", show=False),
        Binding("plus,equals_sign", "more", "wider", show=False),
    ]

    def __init__(self):
        super().__init__()
        self.cursor = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="settings", classes="pane-modal"):
            yield Static(Text(" Settings", style=f"bold {theme.INK}"), id="settings-title", classes="pane-title")
            yield Static(id="settings-body", classes="pane-body")
            yield Static(
                pane_hints(("space", "toggle"), ("+ -", "adjust"), ("↑↓", "move"),
                           ("esc", "close · saved as you go")),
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
            on = getattr(settings, option.attr)
            return Text(f"{'[✓]' if on else '[ ]':<{self.CELL}}",
                        style=theme.AMBER if on else theme.MUTED)
        return Text(f"{f'‹{getattr(settings, option.attr):>3} ›':<{self.CELL}}", style=style)

    def _paint(self) -> None:
        settings = self.app.settings
        out = Text()
        for index, option in enumerate(OPTIONS):
            inert = bool(option.inert_when) and getattr(settings, option.inert_when)
            selected = index == self.cursor
            out.append("\n  ")
            out.append_text(self._value(option, settings, inert=inert))
            out.append(f" {option.label}\n",
                       style=theme.MUTED if inert or not selected else theme.INK)
            why = f"{option.why} · auto-size is on" if inert else option.why
            out.append(f"       {why}\n", style=theme.MUTED)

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
        self.query_one("#settings-body", Static).update(out)

    def _preview_space(self) -> int:
        """What a bar could have on the page behind this modal, not inside it.

        The dialog is deliberately narrower than the pane it is previewing, so measuring
        itself would show a bar nobody will ever see.
        """
        from .detail import BARE_RESERVE, info_width

        return info_width(self.app.size.width) - BARE_RESERVE

    def _save(self, attr: str, value: object) -> None:
        setattr(self.app.settings, attr, value)

        # Persist immediately, into the same encrypted store as everything else.
        cfg = config.load()
        setattr(cfg.settings, attr, value)
        config.save(cfg)
        self._paint()

    def action_next(self) -> None:
        self.cursor = (self.cursor + 1) % len(OPTIONS)
        self._paint()

    def action_prev(self) -> None:
        self.cursor = (self.cursor - 1) % len(OPTIONS)
        self._paint()

    def action_toggle(self) -> None:
        option = OPTIONS[self.cursor]
        if option.stepped:
            # Space on a number or a choice is a miss, not a request to do nothing: step
            # it, so the one key that works everywhere else works here too.
            self.action_more()
            return
        self._save(option.attr, not getattr(self.app.settings, option.attr))

    def _step(self, by: int) -> None:
        option = OPTIONS[self.cursor]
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
        value = getattr(self.app.settings, option.attr) + by
        self._save(option.attr, max(option.lo, min(option.hi, value)))

    def action_more(self) -> None:
        self._step(2)

    def action_less(self) -> None:
        self._step(-2)

    def action_close(self) -> None:
        self.dismiss(None)
