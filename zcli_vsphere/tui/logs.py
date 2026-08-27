"""The log viewer, on <kbd>F12</kbd>.

The same records that go to the file, shown where the operator already is. It exists so
"what just happened" is answerable without leaving the app, finding a path that differs on
every platform, and tailing a file — which is a lot to ask of somebody who is mid-problem.

It replaced an eight-row strip on ``Ctrl+L`` that toggled a box which was never filled by
anything: the buffer behind it was written to from the first commit and read by nothing.
One way to see the logs, not two, and this is the one that can show a level and a module.

The level here is a *display* threshold. The file sink always records DEBUG, so turning it
up never costs you the line you would have wanted afterwards.
"""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from .. import config, log, theme
from .widgets import PaneBar, pane_hints, pane_title


# loguru's own scheme, in this app's palette: debug recedes, info is ordinary text,
# success and warning and error escalate. Kept as a table rather than an if-chain so a
# level nobody thought about still gets a colour instead of an exception.
def level_colour(level: str) -> str:
    """A log level's colour, from `theme.LOG_LEVEL`.

    This was a table of its own and it drew a WARNING amber, where a warning is orange
    everywhere else in the app — the CLI's `warn` style, the confirmation's title bar, an
    alarm's severity. One table for it now, beside the others, so a palette switch and a
    change of mind both reach every surface at once.
    """
    return theme.LOG_LEVEL.get(str(level).upper(), theme.MUTED)


def render(entries: list[log.Entry], *, width: int = 0) -> Text:
    """The records as one block: time, level, module, message.

    At module level so it can be tested without a running app — the same reason
    ``progress_line`` and ``probe_step`` live at theirs.
    """
    out = Text()
    if not entries:
        out.append("\n  nothing at this level yet\n", style=theme.MUTED)
        out.append("  the file has everything from DEBUG up — ", style=theme.MUTED)
        out.append("- ", style=theme.AMBER)
        out.append("lowers the threshold\n", style=theme.MUTED)
        return out

    for entry in entries:
        colour = level_colour(entry.level)
        out.append(f" {entry.time} ", style=theme.MUTED)
        # Bold as well as coloured: the levels that matter must not depend on colour
        # alone, which is the same rule the type markers follow.
        weight = "bold " if entry.level in ("WARNING", "ERROR", "CRITICAL") else ""
        out.append(f"{entry.level:<8}", style=f"{weight}{colour}")
        out.append(f"{entry.mod:<14} ", style=theme.CYAN)
        message = entry.message
        if width and len(message) > width:
            message = message[: width - 1] + "…"
        out.append(f"{message}\n", style=colour if entry.level != "DEBUG" else theme.MUTED)
    return out


class LogScreen(ModalScreen[None]):
    """``F12``. F10 is settings, F12 is logs — the app-level panes are function keys."""

    BINDINGS = [
        Binding("escape,q,f12", "close", "close", show=False),
        # `+`/`-` adjust a value here exactly as they do in Settings, and `r` refreshes as
        # it does everywhere else. No key in this pane means anything it does not already
        # mean elsewhere.
        Binding("plus,equals_sign", "more", "more detail", show=False),
        Binding("minus", "less", "less detail", show=False),
        Binding("r", "refresh", "refresh", show=False),
        # Ctrl+Y is copy everywhere else, and a bare letter is a key this app does
        # not spend on an operation.
        Binding("ctrl+y", "yank_path", "copy path", show=False),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="logs", classes="pane-modal"):
            yield PaneBar(id="logs-title", classes="pane-title")
            with VerticalScroll(id="logs-body", classes="pane-body"):
                yield Static(id="logs-text")
            yield PaneBar(
                pane_hints(("+ -", "level"), ("r", "refresh"), ("^Y", "copy path"),
                           ("esc", "close")),
                id="logs-hint", classes="pane-hints",
            )

    def on_mount(self) -> None:
        self._paint()
        # Live, because the reason you opened this is usually that something is happening.
        self.set_interval(1.0, self._paint)

    @property
    def level(self) -> str:
        return self.app.settings.log_level

    def _paint(self) -> None:
        entries = log.tail(self.level)
        body = self.query_one("#logs-body", VerticalScroll)
        # Only follow the tail while the reader is already at it: yanking somebody back to
        # the bottom every second while they are reading further up is unusable.
        at_end = body.scroll_offset.y >= body.max_scroll_y - 1

        title = pane_title("Logs  ")
        title.append(f"{self.level}",
                     style=level_colour(self.level))
        title.append(f" and above · {len(entries)} of {len(log.TAIL)} buffered",
                     style=theme.MUTED)
        self.query_one("#logs-title", Static).update(title)
        self.query_one("#logs-text", Static).update(render(entries))
        if at_end:
            body.scroll_end(animate=False)

    def _set_level(self, by: int) -> None:
        levels = list(log.PANE_LEVELS)
        index = levels.index(self.level) if self.level in levels else 1
        chosen = levels[max(0, min(len(levels) - 1, index + by))]
        if chosen == self.level:
            return
        self.app.settings.log_level = chosen
        cfg = config.load()
        cfg.settings.log_level = chosen
        config.save(cfg)
        self._paint()

    def action_more(self) -> None:
        """More detail is a *lower* threshold — the key means what it shows, not what it
        sets, because nobody thinks of DEBUG as the small end of anything."""
        self._set_level(-1)

    def action_less(self) -> None:
        self._set_level(1)

    def action_refresh(self) -> None:
        self._paint()

    def action_yank_path(self) -> None:
        """`y` copies the path, as it copies the inventory path everywhere else."""
        path = str(log.log_path())
        self.app.copy_to_clipboard(path)
        self.notify(f"copied {path}")

    def action_close(self) -> None:
        self.dismiss(None)
