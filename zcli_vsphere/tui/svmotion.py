"""Pick a datastore and move the VM's disks there.

The storage twin of the vMotion pane, and deliberately the same pane: candidates in the
order they are considered, vCenter's own verdict where it has one, Enter, and a bar.

What is different is the column that decides it. A host vMotion is chosen on load; this is
chosen on *space*, and on one number in particular — what the target would be at once this
VM lands on it. A datastore with room today and 94% tomorrow is a decision somebody should
make deliberately, so the pane shows the arrival rather than leaving it to be worked out
from two numbers that are already on the row.
"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from .. import svmotion, theme
from ..errors import fault_text
from ..objects import human_bytes
from . import resilient
from .panes import progress_bar
from .widgets import (
    PaneBar,
    keep_cursor_in_view,
    pane_hints,
    pane_title,
    type_marker,
    wait_begin,
    wait_end,
    waiting,
)

# The same width the vMotion pane gives a host's load: enough to see a shape, not enough
# to be read as a measurement. The percentage beside it is the measurement.
BAR = 10


class SvMotionScreen(ModalScreen[None]):
    """One VM, every datastore its host can see, and what the move would cost."""

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        Binding("enter", "go", "move", show=False),
        Binding("ctrl+y", "copy", "identifiers", show=False),
    ]

    def __init__(self, session, row: dict):
        super().__init__()
        self.session = session
        self.row = row
        self.plan = svmotion.Plan(vm=row.get("name", "?"))
        self.cursor = 0
        self.checking = True
        self.error: str | None = None
        self._moving = False
        self._done = False
        self._percent = 0.0
        # What Enter chose, held rather than re-read from the cursor: nothing stops the
        # cursor moving during a relocate, and the pane used to name whichever datastore
        # it had landed on — for the progress line and for the sentence afterwards.
        self._target: svmotion.Target | None = None

    # ── layout ───────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        with Vertical(id="svmotion", classes="pane-modal"):
            yield PaneBar(pane_title(f"Storage vMotion · {self.row.get('name', '?')}"),
                          id="svmotion-title", classes="pane-title")
            body = VerticalScroll(Static(id="svmotion-list"), id="svmotion-body",
                                  classes="pane-body")
            body.can_focus = False
            yield body
            yield Static("", id="svmotion-result")
            yield PaneBar(id="svmotion-hint", classes="pane-hints")

    def on_mount(self) -> None:
        try:
            self.plan = svmotion.targets(self.session, self.row)
        except Exception as exc:  # noqa: BLE001 - a pane that cannot load says why
            self.error = fault_text(exc)
            self.checking = False
        self.cursor = next((index for index, target in enumerate(self.plan.targets)
                            if target.available), 0)
        self._paint()
        if self.plan.targets and not self.error:
            wait_begin(self, self._paint)
            self._check()

    # ── asking vCenter ───────────────────────────────────────────────────────

    @work(thread=True, exclusive=True)
    @resilient.guarded
    def _check(self) -> None:
        try:
            svmotion.check(self.session, self.row["obj"], self.plan)
        except Exception as exc:  # noqa: BLE001 - a pane must not take the app with it
            if resilient.transient(exc):
                raise  # a pre-flight is a read: the guard reconnects and asks again
            self.app.call_from_thread(self._checked, fault_text(exc))
            return
        self.app.call_from_thread(self._checked, None)

    def _checked(self, error: str | None) -> None:
        self.checking = False
        wait_end(self)
        self.error = error
        self._paint()

    # ── moving ───────────────────────────────────────────────────────────────

    def action_go(self) -> None:
        if self._moving or self._done or not self.plan.targets:
            return
        target = self.plan.targets[self.cursor]
        if not target.available:
            self.notify(target.verdict or "the VM is already here")
            return
        if not target.fits(self.plan.moving):
            self.notify(f"{target.name} has {human_bytes(target.free)} free and this VM "
                        f"occupies {human_bytes(self.plan.moving)}")
            return
        self._moving = True
        self._target = target
        self._paint()
        self._move(target)

    @work(thread=True, exclusive=True)
    def _move(self, target: svmotion.Target) -> None:
        from .. import ops

        try:
            handle = svmotion.move(self.row["obj"], target)
            for percent in ops.progress(handle, session=self.session):
                self.app.call_from_thread(self._progress, percent)
        except Exception as exc:  # noqa: BLE001 - the fault belongs on screen
            self.app.call_from_thread(self._moved, target,
                                      resilient.remade(self, exc) or fault_text(exc))
            return
        self.app.call_from_thread(self._moved, target, None)

    def _progress(self, percent: float) -> None:
        self._percent = percent
        self._paint()

    def _moved(self, target: svmotion.Target, error: str | None) -> None:
        self._moving = False
        self._target = target
        self._done = error is None
        self.error = error
        if error is None:
            # The VM's page is showing a datastore that is no longer where it lives.
            self.session.invalidate("vm")
            self.session.invalidate("ds")
        self._paint()

    # ── moving about ─────────────────────────────────────────────────────────

    def action_next(self) -> None:
        if self.plan.targets:
            self.cursor = min(len(self.plan.targets) - 1, self.cursor + 1)
            self._paint()

    def action_prev(self) -> None:
        self.cursor = max(0, self.cursor - 1)
        self._paint()

    def action_copy(self) -> None:
        """What this pane is about, for a ticket: the VM and the datastore under the
        cursor. The host vMotion pane has offered this since it existed."""
        from .detail import CopyScreen

        if not self.plan.targets or self._moving:
            return
        target = self.plan.targets[self.cursor]
        self.app.push_screen(CopyScreen(
            f"Storage vMotion · {self.plan.vm}",
            [("target datastore", target.name), ("target moref", target.moref),
             ("vm", self.row.get("name", "")), ("vm moref", self.row.get("moref", ""))],
        ))

    def action_close(self) -> None:
        if self._moving:
            self.notify("the relocate is running — the bar says how far it has got")
            return
        self.dismiss(None)

    # ── drawing ──────────────────────────────────────────────────────────────

    def _hints(self) -> Text:
        if self._moving:
            return pane_hints(("", "moving…"))
        if self.checking:
            return pane_hints(("", "checking…"))
        if self._done:
            return pane_hints(("q/esc", "close"))
        return pane_hints(("↑↓", "datastore"), ("⏎", "move"), ("^Y", "copy"),
                          ("q/esc", "close"))

    def _row_text(self, target: svmotion.Target, selected: bool) -> Text:
        moving = self.plan.moving
        out = Text(f" {theme.CURSOR if selected else ' '} ", style=theme.AMBER)
        out.append_text(type_marker("ds", self.app.settings.icons))
        width = max(len(item.name) for item in self.plan.targets) + 2
        out.append(f"{target.name:<{width}}",
                   style=theme.INK if target.available else theme.MUTED)

        # Where it is now, and where it would be. The second number is the decision.
        out.append(theme.bar(target.used_pct, BAR), style=theme.gradient(target.used_pct))
        out.append(f"{target.used_pct:>4.0f}%", style=theme.MUTED)
        if target.available and moving:
            after = target.after(moving)
            out.append(" → ", style=theme.LINE)
            out.append(f"{after:>4.0f}%",
                       style=theme.gradient(after) if after >= svmotion.TIGHT_PCT
                       else theme.INK)
        else:
            out.append("        ")
        out.append(f"  {human_bytes(target.free):>10} free",
                   style=theme.free_space(
                       (target.free / target.capacity * 100) if target.capacity else None))

        if target.current:
            # Where the VM is now, as a mark rather than a sentence — the arrow back at the
            # row, the way every chooser marks it. A sentence in the last column read as one
            # more fact about the datastore.
            out.append("   ←", style=theme.AMBER)
        elif target.verdict:
            out.append(f"   {theme.FAIL} {target.verdict}", style=theme.RED)
        elif not target.fits(moving):
            out.append(f"   {theme.FAIL} not enough room", style=theme.RED)
        elif self.checking:
            out.append("   ")
            out.append_text(waiting("checking"))
        return out

    def _paint(self) -> None:
        listing = self.query_one("#svmotion-list", Static)
        out = Text()
        out.append("\n ", style=theme.MUTED)
        out.append(self.plan.vm, style=f"bold {theme.INK}")
        out.append(f" occupies {human_bytes(self.plan.moving)}", style=theme.MUTED)
        if self.plan.moving:
            out.append("  — what has to fit\n\n", style=theme.MUTED)
        else:
            out.append("\n\n", style=theme.MUTED)

        if not self.plan.targets:
            out.append(" no datastores are mounted on this VM's host\n", style=theme.RED)
        for index, target in enumerate(self.plan.targets):
            out.append_text(self._row_text(target, index == self.cursor and
                                           not self._moving and not self._done))
            out.append("\n")
        listing.update(out)
        keep_cursor_in_view(self.query_one("#svmotion-body"), out)

        result = self.query_one("#svmotion-result", Static)
        if self._moving:
            # Said on its own line above the bar, with a blank one between — the shape the
            # host vMotion pane beside this one already uses, and for the reason it found:
            # sharing a line with the bar left neither enough room, so the sentence wrapped
            # onto a line of its own anyway and took the balance of the pane with it.
            bar = Text(f"  moving {self.plan.vm} to "
                       f"{self._target.name if self._target else '?'} …\n\n  ",
                       style=theme.MUTED)
            # The bar then takes the width, which is what makes it readable at a glance
            # from across the room — the one thing on screen saying "still working".
            room = max(12, self.query_one("#svmotion").size.width - 12)
            bar.append_text(progress_bar(self._percent, room,
                                         settings=self.app.settings))
            result.update(bar)
        elif self._done:
            done = Text(f"  {theme.OK} ", style=theme.GREEN)
            done.append(f"{self.plan.vm} is on "
                        f"{self._target.name if self._target else '?'}", style=theme.GREEN)
            result.update(done)
        elif self.error:
            result.update(Text(f"  {theme.FAIL} {self.error}", style=theme.RED))
        else:
            result.update(Text(""))

        self.query_one("#svmotion-hint", PaneBar).update(self._hints())
