"""Two whole-vCenter views: every triggered alarm, and what is happening right now.

Both answer a question the per-object screens cannot: *is anything wrong anywhere*, and
*what is the vCenter actually doing*. The task pane does not poll: vCenter pushes it every
change as it happens.
"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import DataTable, Static

from .. import lifecycle, metrics, ops, theme
from ..log import mod
from ..objects import tag_for_vim
from .resilient import guarded
from .widgets import VIEW_BAR, HeaderBar, KeyHints, ViewBar, type_marker

log = mod("tui")

SEVERITY_COLOUR = {
    "critical": theme.RED,
    "warning": theme.AMBER,
    "ok": theme.GREEN,
    "unknown": theme.BLUE,
}

TASK_COLOUR = {
    "success": theme.GREEN,
    "error": theme.RED,
    "running": theme.CYAN,
    "queued": theme.MUTED,
}


def severity_text(severity: str, acknowledged: bool = False) -> Text:
    """Critical red, warning yellow, info blue — the same rule as everywhere else.

    An acknowledged alarm is marked and dimmed rather than given its own column: "someone
    is on it" is a property of the whole row, and the column it used to occupy was pushing
    the table past the width of a standard terminal.
    """
    colour = SEVERITY_COLOUR.get(severity, theme.BLUE)
    if acknowledged:
        return Text(f"{theme.OK}{severity:<9}", style=theme.MUTED)
    return Text(f" {severity:<9}", style=f"bold {colour}")


def available(update, feed) -> Text:
    """What the update column says about one vCenter or host.

    Three states, and the third is the one worth writing a function for: *no newer build*
    and *we have never fetched the feed* are not the same claim, and a column that drew
    nothing for both would silently report an unpatched estate as current.
    """
    if update is not None:
        cell = Text(f"{theme.UP} ", style=f"bold {theme.GREEN}")
        cell.append(f"{update.latest.name}  ", style=theme.GREEN)
        cell.append(f"{update.latest.build}", style=theme.MUTED)
        if update.behind > 1:
            cell.append(f"  ({update.behind} behind)", style=theme.MUTED)
        return cell
    if not feed:
        return Text("no release data", style=theme.MUTED)
    return Text(f"{theme.OK} newest on its line", style=theme.GREEN)


def short_user(name: str) -> str:
    """``CLOUD.ZPOD.IO\\Administrator`` -> ``Administrator``.

    The operator knows which domain they are logged into; the column is narrow and the
    part that distinguishes one actor from another is on the right.
    """
    return name.rsplit("\\", 1)[-1].rsplit("@", 1)[0]


def progress_bar(percent: float, width: int = 12) -> Text:
    """A bar that stays legible at 0% and 100%.

    Deliberately not the usage gradient: a task at 90% is nearly *done*, which is good news,
    whereas a datastore at 90% is nearly full. Same number, opposite meaning.
    """
    percent = max(0.0, min(100.0, float(percent)))
    filled = round(percent / 100 * width)
    bar = Text()
    bar.append(theme.BAR_FULL * filled, style=theme.GREEN if percent == 100 else theme.CYAN)
    bar.append(theme.BAR_EMPTY * (width - filled), style=theme.LINE)
    # Formatted, not just padded: a transfer reports 27.808992192, not 27.
    bar.append(f" {percent:>3.0f}%", style=theme.MUTED)
    return bar


class AlarmScreen(Screen):
    """Every triggered alarm on the vCenter, worst first."""

    view_name = "alarms"

    BINDINGS = [
        Binding("tab", "app.next_view", "next view", show=False),
        Binding("shift+tab", "app.previous_view", "previous view", show=False),
        Binding("r", "reload", "refresh", show=False),
        Binding("escape,q", "leave", "back", show=False),
        Binding("A", "toggle_acked", "acknowledged", show=False),
        Binding("x", "actions", "actions", show=False),
    ]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.show_acked = True
        self._alarms: list[metrics.Alarm] = []

    view_name = "alarms"

    def compose(self) -> ComposeResult:
        yield HeaderBar(self.app.session, id="header")
        yield ViewBar(list(VIEW_BAR), self.view_name, id="viewbar")
        with Vertical(id="body"):
            pane = Vertical(classes="pane", id="alarmpane")
            pane.border_title = "Alarms"
            with pane:
                yield DataTable(id="alarms", cursor_type="row", zebra_stripes=False)
            yield Static(id="alarmsummary")
        yield KeyHints(
            [("x", "actions"), ("r", "refresh"), ("A", "hide acknowledged"),
             ("tab", "next view"), ("esc/q", "back")],
            id="hints",
        )

    def on_mount(self) -> None:
        table = self.query_one("#alarms", DataTable)
        # Sized to fit a 100-column terminal, the width every screenshot and the docs use.
        for header, width in (
            ("SEVERITY", 10), ("ALARM", 29), ("OBJECT", 21), ("TYPE", 8), ("SINCE", 12),
        ):
            table.add_column(Text(header, style=theme.MUTED), width=width)
        self.reload()

    @work(thread=True, exclusive=True, group="alarms")
    @guarded
    def _fetch(self) -> None:
        alarms = metrics.all_alarms(self.app.session)
        self.app.call_from_thread(self._paint, alarms)

    def reload(self) -> None:
        self.query_one("#alarms", DataTable).loading = True
        self._fetch()

    def action_reload(self) -> None:
        self.reload()

    def action_toggle_acked(self) -> None:
        self.show_acked = not self.show_acked
        self._paint(self._alarms)

    def _current(self) -> metrics.Alarm | None:
        table = self.query_one("#alarms", DataTable)
        shown = [a for a in self._alarms if self.show_acked or not a.acknowledged]
        if not shown or table.cursor_row < 0 or table.cursor_row >= len(shown):
            return None
        return shown[table.cursor_row]

    def action_actions(self) -> None:
        """The two things you can do to a triggered alarm, behind the same key every
        object's operations are behind."""
        from .actions import Action
        from .detail import ActionScreen

        alarm = self._current()
        if alarm is None:
            return

        # vSphere has no per-alarm reset: AlarmManager takes one alarm to acknowledge and
        # a *filter* to clear. So the second action says what it will really do, and how
        # many alarms that is, rather than promising to reset the row under the cursor.
        also = ops.clears_with(alarm, self._alarms)
        entries = [
            Action("a", "acknowledge", lambda session, row, value=None:
                   ops.acknowledge_alarm(session, row["obj"]),
                   note="stays red, records who"),
            Action("g", f"clear {len(also)} of this kind", lambda session, row, value=None:
                   ops.clear_alarms(session, row["obj"]),
                   confirm=(f"clears every event-triggered {alarm.severity} alarm on "
                            f"{'hosts' if alarm.entity_type == 'HostSystem' else 'VMs' if alarm.entity_type == 'VirtualMachine' else 'this vCenter'}"
                            f" — {len(also)} of them. vSphere cannot clear one alarm."),
                   note="by kind, not by row"),
        ]
        row = {"name": f"{alarm.name} · {alarm.entity}", "obj": alarm, "tag": "alarm"}
        self.app.push_screen(
            ActionScreen(row, entries),
            lambda action: self._run(action, alarm) if action else None,
        )

    @work(thread=True, exclusive=True, group="alarm-action")
    @guarded
    def _run(self, action, alarm) -> None:
        """On a worker: an alarm operation is a round trip, and the pane stays live."""
        try:
            message = action.run(self.app.session, {"obj": alarm})
        except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
            self.app.call_from_thread(self.notify, str(exc)[:120], severity="error")
            return
        self.app.call_from_thread(self.notify, message)
        self.app.call_from_thread(self.reload)

    def _type_cell(self, entity_type: str) -> Text:
        tag = tag_for_vim(entity_type)
        if not tag:
            return Text(entity_type[:7], style=theme.MUTED)
        out = type_marker(tag, self.app.settings.icons)
        out.append(tag, style=theme.MUTED)
        return out

    def _paint(self, alarms: list[metrics.Alarm]) -> None:
        self._alarms = alarms
        table = self.query_one("#alarms", DataTable)
        table.loading = False
        table.clear()

        shown = [a for a in alarms if self.show_acked or not a.acknowledged]
        for alarm in shown:
            ink = theme.MUTED if alarm.acknowledged else theme.INK
            table.add_row(
                severity_text(alarm.severity, alarm.acknowledged),
                Text(alarm.name[:28], style=ink),
                Text(alarm.entity[:20], style=ink),
                # The same marker the explorer and the palette use, rather than vSphere's
                # class name: `VirtualMachine` truncated to eleven cells said less than an
                # icon does, and said it differently from every other view.
                self._type_cell(alarm.entity_type),
                Text(f"{alarm.time:%m-%d %H:%M}" if alarm.time else theme.DASH,
                     style=theme.MUTED),
            )

        counts = {level: sum(1 for a in alarms if a.severity == level)
                  for level in ("critical", "warning", "unknown")}
        summary = Text("  ")
        if not alarms:
            # An empty alarm list is good news and should read like it.
            summary.append(f"{theme.OK} nothing is alarming on this vCenter", style=theme.GREEN)
        else:
            for level in ("critical", "warning", "unknown"):
                if counts[level]:
                    summary.append(f"{counts[level]} {level}   ",
                                   style=SEVERITY_COLOUR[level])
            acked = sum(1 for a in alarms if a.acknowledged)
            if acked:
                summary.append(
                    f"· {acked} {theme.OK} acknowledged"
                    + ("" if self.show_acked else " (hidden)"),
                    style=theme.MUTED,
                )
        self.query_one("#alarmsummary", Static).update(summary)

    def action_leave(self) -> None:
        from .app import ExplorerScreen

        self.app.switch_screen(ExplorerScreen())


class TaskScreen(Screen):
    """What the vCenter is doing, pushed as it happens.

    view_name is what the view bar and Tab read to know where they are.

    Updates arrive through ``WaitForUpdatesEx`` rather than a timer. Polling was both
    wasteful and lossy: a snapshot on the test vCenter went queued → running → 0% → 100% →
    success in 0.6 s, so a two-second poll saw it appear and finish and none of the middle.
    """

    BINDINGS = [
        Binding("tab", "app.next_view", "next view", show=False),
        Binding("shift+tab", "app.previous_view", "previous view", show=False),
        Binding("r", "reload", "refresh", show=False),
        Binding("escape,q", "leave", "back", show=False),
    ]

    def __init__(self, **kw):
        super().__init__(**kw)
        self._watcher: metrics.TaskWatcher | None = None
        self._closing = False
        self.pushed = True

    view_name = "tasks"

    def compose(self) -> ComposeResult:
        yield HeaderBar(self.app.session, id="header")
        yield ViewBar(list(VIEW_BAR), self.view_name, id="viewbar")
        with Vertical(id="body"):
            pane = Vertical(classes="pane", id="taskpane")
            pane.border_title = "Recent tasks"
            with pane:
                yield DataTable(id="tasks", cursor_type="row", zebra_stripes=False)
            yield Static(id="tasksummary")
        yield KeyHints(
            [("r", "refresh"), ("tab", "next view"), ("esc/q", "back")],
            id="hints",
        )

    def on_mount(self) -> None:
        table = self.query_one("#tasks", DataTable)
        for header, width in (
            ("", 3), ("TASK", 18), ("OBJECT", 15), ("PROGRESS", 17), ("STATE", 9),
            ("USER", 14), ("STARTED", 10),
        ):
            table.add_column(Text(header, style=theme.MUTED), width=width)
        # One immediate read so the pane is populated before the first push arrives,
        # then the watcher takes over.
        table.loading = True
        self._fetch()
        if self.app.session.supports_updates:
            self._watch()
        else:
            self._poll()

    def on_unmount(self) -> None:
        # CancelWaitForUpdates unblocks the waiting thread immediately; without it the
        # worker sits on the socket until its timeout expires.
        self._closing = True
        if self._watcher is not None:
            self._watcher.stop()
            self._watcher = None

    @work(thread=True, exclusive=True, group="tasks")
    @guarded
    def _fetch(self) -> None:
        tasks = metrics.recent_tasks(self.app.session)
        self.app.call_from_thread(self._paint, tasks)

    @work(thread=True, exclusive=True, group="taskwatch")
    @guarded
    def _watch(self) -> None:
        """Block on the server until something changes, forever, off the UI thread.

        The one worker that is not a request and a reply: it holds a property collector
        open for as long as the pane is on screen, which is exactly long enough for the
        connection under it to be recycled. So a dropped socket rebuilds the collector and
        goes back to waiting — the guard above only retries a worker once, and once over a
        pane somebody leaves open all afternoon is not enough.
        """
        from ..vsphere import is_transient

        while not self._closing:
            watcher = metrics.TaskWatcher(self.app.session)
            try:
                watcher.start()
            except Exception as exc:  # noqa: BLE001 - fall back rather than lose the pane
                if is_transient(exc) and self.app.session.recover(exc):
                    continue
                self.app.call_from_thread(self._degrade, str(exc))
                return

            # Leaving the screen while start() was still running would otherwise let this
            # assignment resurrect a watcher nobody will ever stop.
            if self._closing:
                watcher.stop()
                return

            self._watcher = watcher
            try:
                while self._watcher is watcher and not self._closing:
                    tasks = watcher.wait()
                    if tasks is None:
                        continue
                    self.app.call_from_thread(self._paint, tasks)
                return
            except Exception as exc:  # noqa: BLE001
                watcher.stop()
                if self._closing:
                    return
                if not (is_transient(exc) and self.app.session.recover(exc)):
                    self.app.call_from_thread(self._degrade, str(exc))
                    return
                # Around again: the collector died with the connection, and the new one
                # needs its own. Nothing is said to the operator, because the pane keeps
                # updating and nothing was lost.
                log.info("task watcher rebuilt after the connection was remade")

    def _degrade(self, why: str) -> None:
        """A watcher that failed at runtime is worth saying out loud; then fall back."""
        self.notify(f"pushed updates unavailable ({why[:60]}) — polling every 2s",
                    severity="warning")
        self._poll()

    def _poll(self) -> None:
        self.pushed = False
        self.set_interval(2.0, self._fetch)
        self._paint_summary(None)

    def reload(self) -> None:
        self._fetch()

    def action_reload(self) -> None:
        self._fetch()

    def _paint(self, tasks: list[metrics.RunningTask]) -> None:
        table = self.query_one("#tasks", DataTable)
        table.loading = False
        # Preserve the cursor: this repaints on every pushed change and a jumping
        # selection would make the pane unusable.
        cursor = table.cursor_row
        table.clear()

        for task in tasks:
            glyph, colour = {
                "success": (theme.OK, theme.GREEN),
                "error": (theme.FAIL, theme.RED),
                "running": (theme.SPINNER, theme.CYAN),
            }.get(task.state, ("·", theme.MUTED))

            when = task.started or task.queued
            table.add_row(
                Text(f" {glyph}", style=colour),
                Text(task.name[:17], style=theme.INK),
                Text(task.target[:14], style=theme.INK),
                progress_bar(task.progress) if task.state in ("running", "queued")
                else Text(task.error[:17] if task.error else "", style=theme.RED),
                Text(task.state, style=TASK_COLOUR.get(task.state, theme.MUTED)),
                Text(short_user(task.user)[:13], style=theme.MUTED),
                Text(f"{when:%H:%M:%S}" if when else "", style=theme.MUTED),
            )

        if 0 <= cursor < len(tasks):
            table.move_cursor(row=cursor)
        self._paint_summary(tasks)

    def _paint_summary(self, tasks: list[metrics.RunningTask] | None) -> None:
        if tasks is None:
            tasks = []
        running = sum(1 for t in tasks if t.state == "running")
        failed = sum(1 for t in tasks if t.state == "error")

        summary = Text("  ")
        if not tasks:
            summary.append("no recent tasks on this vCenter", style=theme.MUTED)
        else:
            summary.append(f"{len(tasks)} recent", style=theme.MUTED)
            if running:
                summary.append(f" · {running} running", style=theme.CYAN)
            if failed:
                summary.append(f" · {failed} failed", style=theme.RED)
        if self.pushed:
            state, colour = "live — pushed by vCenter as it happens", theme.GREEN
        else:
            state, colour = "live — polling every 2s", theme.AMBER
        summary.append(f"   ·   {state}", style=colour)
        self.query_one("#tasksummary", Static).update(summary)

    def action_leave(self) -> None:
        from .app import ExplorerScreen

        self.app.switch_screen(ExplorerScreen())


class UpdateScreen(Screen):
    """What is out of date, in its own release line.

    The third whole-vCenter report. Alarms say what is wrong now and tasks what is
    happening now; this says what has been published since the estate was last patched —
    and nothing more. There is no action pane here on purpose: this tool does not upgrade
    a vCenter or remediate a host, and a screen that offered to would be lying about what
    it can do.

    Nothing is fetched to draw it. The feed is read from disk, its age is on the summary
    line, and ``r`` is what goes to the network — the same rule the cross-environment
    index follows, for the same reason.
    """

    view_name = "updates"

    BINDINGS = [
        Binding("tab", "app.next_view", "next view", show=False),
        Binding("shift+tab", "app.previous_view", "previous view", show=False),
        Binding("r", "reload", "refresh", show=False),
        Binding("escape,q", "leave", "back", show=False),
    ]

    def __init__(self, **kw):
        super().__init__(**kw)
        self.feeds: dict[str, lifecycle.Feed] = {}
        self.fetching = False

    def compose(self) -> ComposeResult:
        yield HeaderBar(self.app.session, id="header")
        yield ViewBar(list(VIEW_BAR), self.view_name, id="viewbar")
        with Vertical(id="body"):
            pane = Vertical(classes="pane", id="updatepane")
            pane.border_title = "Updates"
            with pane:
                yield DataTable(id="updates", cursor_type="row", zebra_stripes=False)
            yield Static(id="updatesummary")
        yield KeyHints(
            [("r", "fetch release data"), ("tab", "next view"), ("esc/q", "back")],
            id="hints",
        )

    def on_mount(self) -> None:
        table = self.query_one("#updates", DataTable)
        # Sized for a 100-column terminal, like every other pane here.
        for header, width in (
            ("OBJECT", 21), ("KIND", 7), ("RUNNING", 16), ("AVAILABLE ON ITS LINE", 50),
        ):
            table.add_column(Text(header, style=theme.MUTED), width=width)
        self.paint()

    # ── data ─────────────────────────────────────────────────────────────────
    def action_reload(self) -> None:
        """`r` here means fetch, because the feed is the only thing this pane shows."""
        if self.fetching:
            return
        self.fetching = True
        self._say(Text("  fetching release data from virten.net …", style=theme.CYAN))
        self._fetch_feeds()

    @work(thread=True, exclusive=True, group="releases")
    @guarded
    def _fetch_feeds(self) -> None:
        # `guarded` is the house rule for every threaded worker, and it costs nothing here:
        # this one talks to virten.net rather than to vCenter, so there is no session to
        # recover — but a worker outside the rule is a worker nobody checks.
        try:
            lifecycle.refresh_all()
            problem = ""
        except Exception as exc:  # noqa: BLE001 - a feed we could not reach is reported
            problem = str(getattr(exc, "message", exc))
        self.app.call_from_thread(self._fetched, problem)

    def _fetched(self, problem: str) -> None:
        self.fetching = False
        self.paint()
        if problem:
            self._say(Text(f"  {theme.FAIL} {problem}", style=theme.RED))

    def rows(self) -> list[tuple]:
        """(name, kind, version, build, update) for the vCenter and every host.

        Both come from what is already in hand: the vCenter's ``about`` off the session,
        and each host's version and build off the row the host list has already collected.
        No extra round trip is made to answer this.
        """
        from .. import inventory

        session = self.app.session
        out = []

        about = lifecycle.about_of(session)
        if about is not None:
            out.append((
                session.env.host, "vCenter",
                getattr(about, "version", ""), str(getattr(about, "build", "")),
                lifecycle.newer(self.feeds.get("vcenter") or lifecycle.Feed("vcenter"),
                                getattr(about, "version", ""), getattr(about, "build", None)),
            ))

        esxi = self.feeds.get("esxi") or lifecycle.Feed("esxi")
        try:
            hosts = inventory.rows_for(session, "h")
        except Exception:  # noqa: BLE001 - no hosts is an empty table, not a crash
            hosts = []
        for row in hosts:
            out.append((
                row.get("name", "?"), "ESXi",
                row.get("config.product.version", ""),
                str(row.get("config.product.build", "")),
                lifecycle.for_host(esxi, row),
            ))
        return out

    def paint(self) -> None:
        self.feeds = {product: lifecycle.load(product) for product in lifecycle.FEEDS}
        table = self.query_one("#updates", DataTable)
        table.clear()

        behind = 0
        for name, kind, version, build, update in self.rows():
            if update is not None:
                behind += 1
            table.add_row(
                Text(name, style=theme.INK),
                Text(kind, style=theme.CYAN),
                Text(f"{version}  {build}", style=theme.MUTED),
                available(update, self.feeds.get(
                    "vcenter" if kind == "vCenter" else "esxi")),
            )
        self._summary(behind)

    def _summary(self, behind: int) -> None:
        known = [f for f in self.feeds.values() if f]
        out = Text("  ")
        if not known:
            out.append("no release data yet", style=theme.AMBER)
            out.append("   ·   r to fetch it from virten.net", style=theme.MUTED)
        else:
            oldest = max(known, key=lambda f: f.age)
            out.append(f"{behind} behind" if behind else "everything is on its newest build",
                       style=theme.AMBER if behind else theme.GREEN)
            out.append(f"   ·   release data {oldest.age_text()}", style=theme.MUTED)
            if not oldest.fresh():
                out.append("  (stale)", style=theme.AMBER)
            out.append("   ·   virten.net   ·   information only, nothing is changed",
                       style=theme.MUTED)
        self._say(out)

    def _say(self, text: Text) -> None:
        self.query_one("#updatesummary", Static).update(text)

    def action_leave(self) -> None:
        from .app import ExplorerScreen

        self.app.switch_screen(ExplorerScreen())
