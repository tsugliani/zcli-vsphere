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
from .widgets import PaneBar, pane_hints, pane_title

SECTIONS: list[tuple[str, list[tuple[str, str]]]] = [
    (
        "Getting somewhere",
        [
            ("Ctrl+K", "search everything, grouped by object type"),
            ("", "  @ widens it to every other environment, from their cached indexes"),
            ("Ctrl+E", "Connection manager — add / edit / test / switch envs"),
            ("", "  inside it: enter connect · a add · e edit · t test · d delete · s default"),
            ("", "  c adds a vCenter to the explorer tree without switching to it —"),
            ("", "  several at once, each a root of its own; c again drops one"),
            ("Ctrl+T", "Template manager — OVA catalog and its defaults"),
            ("1", "Explorer — one tree, four hierarchies"),
            ("2 3", "Networks · Storage"),
            ("4", "Alarms — everything triggered, worst first"),
            ("5", "Recent tasks — pushed live by vCenter, with progress"),
            ("6", "Advanced search — every object, in columns you choose (F9)"),
        ],
    ),
    (
        "Working with an object",
        [
            ("Enter", "open the full view: details AND actions"),
            ("x", "actions — everything you can do to this object"),
            ("v", "events — what vCenter has recorded about it lately"),
            ("h", "ssh — hands the terminal over, and takes it back"),
            ("g", "go to a related object"),
            ("→ ←", "expand / collapse — right also descends, left also ascends"),
            ("Space", "toggle expansion (tree) · select a template (Ctrl+T)"),
            ("^F", "filter the current list — / works too where the layout allows"),
            ("Ctrl+Y", "copy… — pick an IP, MAC, hostname, uuid, moref or path from a "
                        "list, or J for the whole object as JSON"),
            ("r", "refresh"),
            ("x  u", "available updates for a vCenter or a host — ⏎ opens the notes"),
        ],
    ),
    (
        "Inside the actions pane",
        [
            ("", "  nothing that changes a vSphere object has a key of its own — power,"),
            ("", "  maintenance mode, deploy and destroy all live behind x, two keystrokes"),
            ("", "  rather than one and none of them reachable by reflex"),
            ("p  o  s", "power on · power off · shutdown guest"),
            ("k", "send keystrokes to the console"),
            ("c  l", "screenshot · console links (^y copies them)"),
            ("m", "enter maintenance mode (hosts)"),
            ("D", "deploy from this template"),
            ("V  X", "vMotion (another host here) · xvMotion (another vCenter)"),
            ("i", "Object Inspector — the VMODL tree (→ expands, ⏎ focuses on a branch)"),
            ("Esc", "close the pane"),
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
            ("F10", "settings — icons, bar widths, and the log level below"),
            ("F12", "logs — what the app has been doing, at the level F10 sets"),
            ("", "  + and - change the level; the file always records everything"),
            ("?", "this help"),
            ("q", "back — or quit, when already at the top"),
        ],
    ),
]


class HelpScreen(ModalScreen[None]):
    BINDINGS = [Binding("escape,question_mark,q", "close", "close", show=False)]

    def compose(self) -> ComposeResult:
        with Vertical(id="help", classes="pane-modal"):
            yield PaneBar(
                pane_title("Keys"), id="help-title", classes="pane-title"
            )
            with VerticalScroll(id="help-body", classes="pane-body"):
                yield Static(self._body())
            yield PaneBar(pane_hints(("q/esc", "close")), id="help-hint",
                          classes="pane-hints")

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
