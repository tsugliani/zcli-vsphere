"""The help overlay, bound to ``?``.

It exists because the two managers were unreachable in practice: <kbd>Ctrl+E</kbd> and
<kbd>8</kbd> both worked, but nothing on screen said so. A keystroke nobody can discover is
the same as a missing feature.
"""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from .. import theme

SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "Getting somewhere",
        [
            ("Ctrl+K", "search everything, grouped by object type"),
            ("Ctrl+E", "Connection manager — add / edit / test / switch envs"),
            ("", "  inside it: enter connect · a add · e edit · t test · d delete · s default"),
            ("Ctrl+T", "Template manager — OVA catalog and its defaults"),
            ("1", "Explorer — one tree, four hierarchies"),
            ("2", "Search — every object, in columns you choose (Ctrl+F)"),
            ("3 4", "Networks · Storage"),
            ("5", "Alarms — everything triggered, worst first"),
            ("6", "Recent tasks — pushed live by vCenter, with progress"),
        ],
    ),
    (
        "Working with an object",
        [
            ("Enter", "open the full view: details AND actions"),
            ("→ ←", "expand / collapse — right also descends, left also ascends"),
            ("Space", "toggle expansion (tree) · select a template (Ctrl+T)"),
            ("/", "filter the current list"),
            ("Ctrl+Y", "copy… — pick an IP, MAC, hostname, uuid or path from a list"),
            ("y  Y", "copy the inventory path · copy the moref"),
            ("r", "refresh"),
        ],
    ),
    (
        "Inside the object view",
        [
            ("p  o  s", "power on · power off · shutdown guest"),
            ("k", "send keystrokes to the console"),
            ("c  l", "screenshot · console links (^y copies them)"),
            ("m  x", "enter · exit maintenance mode (hosts)"),
            ("s", "host services — SSH, shell, ntpd: start/stop and boot policy"),
            ("D", "deploy from this template"),
            ("Esc", "back"),
        ],
    ),
    (
        "Explorer hierarchies",
        [
            ("Tab", "cycle the four hierarchies"),
            ("H", "Hosts & Clusters — VMs appear under their host"),
            ("V", "VMs & Folders — VMs appear under their folder"),
            ("S", "Storage"),
            ("N", "Networks"),
        ],
    ),
    (
        "Elsewhere",
        [
            ("Ctrl+L", "toggle the log pane"),
            ("?", "this help"),
            ("q", "back — or quit, when already at the top"),
        ],
    ),
]


class HelpScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape,question_mark,q", "close", "close", show=False)]

    def compose(self) -> ComposeResult:
        with Vertical(id="help", classes="pane-modal"):
            yield Static(
                Text(" Keys", style=f"bold {theme.INK}"), id="help-title", classes="pane-title"
            )
            with VerticalScroll(id="help-body", classes="pane-body"):
                yield Static(self._body())
            yield Static(Text(" esc close", style=theme.MUTED), id="help-hint", classes="pane-hints")

    def _body(self) -> Text:
        out = Text()
        for heading, rows in SECTIONS:
            out.append(f"\n {heading}\n", style=f"bold {theme.CYAN}")
            for keys, what in rows:
                out.append(f"   {keys:<12}", style=theme.AMBER)
                out.append(f"{what}\n", style=theme.INK)
        return out

    def action_close(self) -> None:
        self.dismiss(None)
