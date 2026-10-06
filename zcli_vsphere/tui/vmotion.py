"""Pick a host and move the VM there.

The cross-vCenter wizard has five phases because a migration between two vCenters has five
decisions in it. This one has a single decision — which host — so it is a single pane: the
candidates, in the order they are actually considered, and Enter.

The VM's own cluster comes first with its hosts, and every other cluster in the vCenter
follows underneath. That ordering is the whole layout: a move inside the cluster is the
usual one and the cheap one, and the rest are there because sometimes they are the answer.

vCenter is asked about each candidate before the list settles — `CheckMigrate_Task`, per
host — so a host that cannot take this VM says so with vCenter's own sentence rather than
by failing four minutes into the move.
"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from .. import theme, vmotion
from ..errors import fault_text
from . import resilient
from .panes import progress_bar
from .widgets import PaneBar, pane_hints, pane_title, spinner_frame, wait_begin, wait_end

# Short on purpose: three of them sit on every row beside a hostname and a verdict, and
# the question they answer is "roughly how loaded", not "to the nearest percent".
LOAD_BAR = 8


def _load(label: str, percent: float) -> Text:
    """A host's load as a small bar, coloured the way it is everywhere else in the app.

    The usage gradient rather than the task colours: a host at 90% is nearly *full*, which
    is bad news, where a task at 90% is nearly done.
    """
    out = Text(f"{label} ", style=theme.LINE)
    out.append(theme.bar(percent, LOAD_BAR), style=theme.gradient(percent))
    out.append(f"{percent:>4.0f}%", style=theme.MUTED)
    return out


class VMotionScreen(ModalScreen[None]):
    """One VM, every host it could move to, grouped by cluster."""

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        Binding("enter", "go", "migrate", show=False),
        Binding("ctrl+y", "copy", "copy", show=False),
    ]

    def __init__(self, session, row: dict):
        super().__init__()
        self.session = session
        self.row = row
        self.groups: list[vmotion.Group] = []
        # One flat list of what the cursor can land on: the group headings are not
        # selectable, because a cluster is not somewhere a VM can be sent.
        self.hosts: list[vmotion.Host] = []
        self.cursor = 0
        self.checking = True
        self.error: str | None = None
        self.moving = False
        # What the last move did, kept until the operator looks somewhere else. Not a
        # state the pane sits in: a VM can be moved twice, and the second move is exactly
        # as likely as the first once you have the list open.
        self.finished: str | None = None
        self._moved_from: str | None = None
        self.result: str | None = None

    def compose(self) -> ComposeResult:
        with Vertical(id="vmotion", classes="pane-modal"):
            yield PaneBar(pane_title(self._title()), id="vmotion-title",
                          classes="pane-title")
            body = VerticalScroll(Static(id="vmotion-list"), id="vmotion-body",
                                  classes="pane-body")
            body.can_focus = False
            yield body
            # Empty until something is happening, so the pane is the list until it is a
            # migration, and then the bar is the biggest thing on it.
            yield Static("", id="vmotion-result")
            yield PaneBar(self._hints(), id="vmotion-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self.groups = vmotion.targets(self.session, self.row)
        self.hosts = [h for g in self.groups for h in g.hosts]
        self.cursor = next((i for i, h in enumerate(self.hosts) if h.available), 0)
        wait_begin(self, self._paint)
        self._paint()
        self._check()

    # ── asking vCenter ───────────────────────────────────────────────────────

    @work(thread=True, exclusive=True)
    @resilient.guarded
    def _check(self) -> None:
        candidates = [h for h in self.hosts if h.available]
        try:
            # Every host, not just the candidates: the one the VM is on is the number the
            # others are being compared against.
            vmotion.load(self.session, self.hosts)
            vmotion.check(self.session, self.row["obj"], candidates)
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
        self._explain()

    # ── moving ───────────────────────────────────────────────────────────────

    @work(thread=True, exclusive=True)
    def _move(self, host: vmotion.Host) -> None:
        from .. import ops

        try:
            handle = vmotion.migrate(self.row["obj"], host)
            for percent in ops.progress(handle, session=self.session):
                self.app.call_from_thread(self._progress, host, percent)
        except Exception as exc:  # noqa: BLE001 - the fault belongs on screen
            self.app.call_from_thread(self._moved, host,
                                      resilient.remade(self, exc) or fault_text(exc))
            return
        self.app.call_from_thread(self._moved, host, None)

    def _progress(self, host: vmotion.Host, percent: float, done: bool = False) -> None:
        """The migration as a bar rather than a word.

        A vMotion is seconds on an idle VM and minutes on a busy one, and vCenter reports
        real progress for it — so the one thing on screen that answers "is this working"
        should be the thing that moves, not a status word that looks the same either way.
        """
        line = Text(" ")
        if done:
            line = Text(f" {theme.OK} ", style=theme.GREEN)
            line.append(self.finished or f"is now on {host.name}", style=theme.INK)
        else:
            # Both ends named, on their own line above the bar with a blank one between.
            # Two fully-qualified hostnames and an arrow is sixty characters before the
            # bar has started, and sharing a line with it left neither enough room.
            line = Text(f" Migrating {self.row.get('name', 'the VM')} from "
                        f"{self._from_name()} → {host.name} …\n\n ", style=theme.MUTED)
            # The bar then takes the width, which is what makes it readable at a glance
            # from across the room — the one thing on screen saying "still working".
            room = max(12, self.query_one("#vmotion").size.width - 12)
            line.append(progress_bar(percent, room, settings=self.app.settings))
        self.query_one("#vmotion-result", Static).update(line)

    def _moved(self, host: vmotion.Host, error: str | None) -> None:
        self.moving = False
        if error:
            self.error = error
            self._paint()
            return
        self.result = f"moved to {host.name}"
        # The pane stays open on the finished line, as the cross-vCenter wizard does: one
        # that vanishes at 100% takes the only evidence it worked with it. It stays
        # *usable* too — the host it just left is a candidate again, and moving a VM twice
        # is exactly as likely as moving it once with the list already open.
        self.finished = (f"{self.row.get('name', 'the VM')} is now on {host.name}"
                         f"  (from {self._moved_from or '?'})")
        for candidate in self.hosts:
            candidate.current = candidate.moref == host.moref
            # Every verdict was about the old placement; the host it came from has never
            # been checked at all.
            candidate.checked = False
            candidate.errors = []
            candidate.warnings = []
        self.checking = True
        wait_begin(self, self._paint)
        self._paint()
        self._progress(host, 100, done=True)
        self.app.notify(self.result)
        self._check()

    # ── painting ─────────────────────────────────────────────────────────────

    def _title(self) -> str:
        name = self.row.get("name", "?")
        moref = self.row.get("moref", "")
        return f"{name} · {moref} · vMotion" if moref else f"{name} · vMotion"

    def _hints(self) -> Text:
        if self.moving:
            return pane_hints(("", "migrating…"))
        if self.checking:
            return pane_hints(("", "checking…"))
        return pane_hints(("⏎", "migrate here"), ("↑↓", "move"), ("^Y", "copy"),
                          ("q/esc", "close"))

    def _paint(self) -> None:
        self.query_one("#vmotion-title", PaneBar).update(pane_title(self._title()))
        self.query_one("#vmotion-hint", PaneBar).update(self._hints())
        self.query_one("#vmotion-list", Static).update(self._body())
        self.call_after_refresh(self._follow_cursor)

    def _follow_cursor(self) -> None:
        """Keep the selected host on screen — a vCenter with six clusters scrolls."""
        try:
            body = self.query_one("#vmotion-body", VerticalScroll)
        except Exception:  # noqa: BLE001 - painted before the pane finished mounting
            return
        line = self._line_of(self.cursor)
        top = body.scroll_offset.y
        height = max(1, body.size.height)
        if line < top:
            body.scroll_to(y=line, animate=False)
        elif line >= top + height:
            body.scroll_to(y=line - height + 1, animate=False)

    def _line_of(self, index: int) -> int:
        """Which painted line a host sits on, headings and blank lines included."""
        line = 0
        seen = 0
        for group in self.groups:
            line += 1  # the heading
            for _host in group.hosts:
                if seen == index:
                    return line
                seen += 1
                line += 1
            line += 1  # the blank line under the group
        return line

    def _body(self) -> Text:
        if self.error:
            return Text(f"\n  {self.error}\n", style=theme.ORANGE)
        if not self.hosts:
            return Text("\n  no other host in this vCenter\n", style=theme.MUTED)

        width = max(len(h.name) for h in self.hosts)
        out = Text()
        index = 0
        for group in self.groups:
            head = Text(f" {group.name}", style=f"bold {theme.INK}")
            if group.current:
                # Said once, on the heading: every host under it is in the VM's cluster,
                # which is the thing that makes them the obvious candidates.
                head.append("   the VM's cluster", style=theme.MUTED)
            out.append_text(head)
            out.append("\n")
            for host in group.hosts:
                selected = index == self.cursor
                usable = host.available and not host.errors
                out.append(f" {theme.CURSOR if selected else ' '} ", style=theme.AMBER)
                out.append(f"{host.name:<{width}}  ",
                           style=theme.INK if usable else theme.MUTED)
                out.append(f"{host.vms:>3} vms  ", style=theme.LINE)
                # What the candidate is already carrying. Choosing a host is choosing
                # where the load goes, and a name and a VM count do not say that: three
                # VMs on a host at 90% memory is a worse destination than twenty on one
                # at 40%.
                out.append_text(_load("cpu", host.cpu_pct))
                out.append("  ")
                out.append_text(_load("mem", host.mem_pct))
                out.append("  ")
                # Consumed is what the host has handed out; active is what the guests are
                # touching. A host at 90% consumed and 30% active has room, and the two
                # together are what say whether this one can take another VM.
                out.append_text(_load("act", host.active_pct))
                out.append("  ")
                if host.current:
                    # Where the VM is now, as a mark rather than a sentence: the arrow back
                    # at the row, in the colour this app uses for "the thing you are
                    # working on" — and nothing after it, so the mark is the same on every
                    # chooser whatever is being moved.
                    out.append("←", style=theme.AMBER)
                else:
                    out.append(self._note(host), style=self._note_style(host))
                out.append("\n")
                index += 1
            out.append("\n")
        return out

    def _from_name(self) -> str:
        """The host the VM is on now, for the "from → to" line."""
        return next((h.name for h in self.hosts if h.current), "here")

    def _note(self, host: vmotion.Host) -> str:
        if self.checking and host.available:
            return f"{spinner_frame().plain} checking…"
        return host.note()

    def _note_style(self, host: vmotion.Host) -> str:
        if host.errors:
            return theme.ORANGE
        if host.warnings:
            return theme.AMBER
        return theme.MUTED

    # ── moving about ─────────────────────────────────────────────────────────

    def _move_cursor(self, by: int) -> None:
        if not self.hosts:
            return
        self.cursor = max(0, min(self.cursor + by, len(self.hosts) - 1))
        self._paint()
        self._explain()

    def _explain(self) -> None:
        """vCenter's sentence for the host under the cursor, on its own line.

        Where a row says `✗ rejected`, this says why — in full, with the width of the pane
        to say it in. Nothing while a migration is running: that line is the bar.
        """
        if self.moving:
            return
        host = self.hosts[self.cursor] if self.hosts else None
        detail = host.detail() if host else ""
        if self.finished and not detail:
            # The result stands until there is something else to say about the row the
            # cursor is on.
            return
        self.finished = None
        line = Text()
        if detail:
            line.append(" ⨯ " if host.errors else " ⚠ ",
                        style=theme.ORANGE if host.errors else theme.AMBER)
            line.append(detail, style=theme.MUTED)
        self.query_one("#vmotion-result", Static).update(line)

    def action_next(self) -> None:
        self._move_cursor(1)

    def action_prev(self) -> None:
        self._move_cursor(-1)

    def action_go(self) -> None:
        """Start the migration, once — and never onto a host that cannot take it."""
        if self.moving or self.checking or not self.hosts:
            return
        host = self.hosts[self.cursor]
        # Nothing to do, and nothing to say. The row the VM is already on carries the
        # arrow, a host in maintenance or offline carries the words, and a host vCenter
        # rejected carries `✗ rejected` with the sentence under the list — the screen has
        # already answered, so a toast in the corner would be the answer repeated at
        # someone who is looking straight at it.
        if not host.available or host.errors:
            return
        self.moving = True
        self.finished = None
        # Recorded before the move: once it lands, the VM's current host *is* the target
        # and the line would read "from esx-a2 to esx-a2".
        self._moved_from = self._from_name()
        self._paint()
        self._progress(host, 0)
        self._move(host)

    def action_copy(self) -> None:
        from .detail import CopyScreen

        if not self.hosts or self.moving:
            return
        host = self.hosts[self.cursor]
        self.app.push_screen(CopyScreen(
            f"vMotion · {self.row.get('name', '?')}",
            [("target host", host.name), ("target moref", host.moref),
             ("vm", self.row.get("name", "")), ("vm moref", self.row.get("moref", ""))],
        ))

    def action_close(self) -> None:
        if self.moving:
            self.notify("the migration is running — the bar says how far it has got")
            return
        self.dismiss(None)
