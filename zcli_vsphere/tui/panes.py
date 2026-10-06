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

from .. import metrics, ops, theme
from ..log import mod
from ..objects import tag_for_vim
from .resilient import guarded, remade
from .widgets import (
    SPIN_INTERVAL,
    VIEW_BAR,
    HeaderBar,
    KeyHints,
    ViewBar,
    size_columns,
    spinner_frame,
    type_marker,
)

log = mod("tui")

# An alarm's severity and a task's state, from the one table each that decides them.
# There were three severity tables in this repository — here, in `blocks.py` as inline
# literals, and in `cli/alarm_cmds.py` — and they disagreed about two of the four values:
# a warning was amber on this surface and orange on the other, and an unrecognised
# severity was blue here and muted there. `theme.SEVERITY` and `theme.TASK_STATE` are the
# answer for both surfaces now, and they follow a palette switch like everything else.
def severity_colour(name: str) -> str:
    return theme.SEVERITY.get(str(name).lower(), theme.UNKNOWN)


def task_colour(state: str) -> str:
    return theme.TASK_STATE.get(str(state).lower(), theme.MUTED)


def severity_text(severity: str, acknowledged: bool = False) -> Text:
    """Critical red, warning yellow, info blue — the same rule as everywhere else.

    An acknowledged alarm is marked and dimmed rather than given its own column: "someone
    is on it" is a property of the whole row, and the column it used to occupy was pushing
    the table past the width of a standard terminal.
    """
    colour = severity_colour(severity)
    if acknowledged:
        return Text(f"{theme.OK}{severity:<9}", style=theme.MUTED)
    return Text(f" {severity:<9}", style=f"bold {colour}")


def short_user(name: str) -> str:
    """``CLOUD.ZPOD.IO\\Administrator`` -> ``Administrator``.

    The operator knows which domain they are logged into; the column is narrow and the
    part that distinguishes one actor from another is on the right.
    """
    return name.rsplit("\\", 1)[-1].rsplit("@", 1)[0]


def _clock(when, *, date: bool = True) -> Text:
    """A timestamp as `08-19 14:02:11`, or blanks when there is not one.

    With the date, in the same format the events pane and the CLI use. It read `14:02:11`,
    which is unambiguous for a task that started while you were watching and useless for
    one that did not — and it is the same pane either way. Four nightly jobs from four
    different days read as one job printed four times.

    `date=False` for a column that sits beside a dated one: the ENDED time of a task whose
    STARTED says the day does not need to repeat it, and at a hundred columns repeating it
    pushed ENDED off the pane entirely.
    """
    from ..pageview import stamp

    if not when:
        return Text("", style=theme.AGE)
    return Text(stamp(when) if date else f"{when:%H:%M:%S}", style=theme.AGE)


# The task list's bar, sized by `TaskScreen._paint` from the screen it is on. A module
# value because the column builders take a task and the settings and nothing else — the
# same shape as `objects.set_bar_cells`, for the same reason.
_TASK_BAR = 12


def size_task_bar(app_width: int, settings) -> None:
    """Auto takes a share of the screen; a width you set is honoured by `progress_bar`.

    The task list drew twelve cells on every terminal, which is the width `progress_bar`
    falls back to when nobody says — the one list in the app whose bar answered to
    neither the screen nor F10.
    """
    global _TASK_BAR
    share = max(12, min(theme.BAR_MAX, (max(app_width, 80) - 6) // 6))
    _TASK_BAR = share if getattr(settings, "auto_bars", True) else max(
        6, getattr(settings, "bar_width", share))


def task_bar_cells() -> int:
    return _TASK_BAR


def progress_bar(percent: float, width: int = 12, *, settings: object | None = None) -> Text:
    """A bar that stays legible at 0% and 100%.

    Deliberately not the usage gradient: a task at 90% is nearly *done*, which is good news,
    whereas a datastore at 90% is nearly full. Same number, opposite meaning.

    `width` is the room the caller has, and `settings` decides what to do with it. Without
    it a progress bar answered to nothing: F10's bar width governed the bars on every
    detail page and none of the ones that *move*, and the storage vMotion pane drew a fixed
    twelve cells beside a host vMotion that took the whole pane.

    Not `theme.bar_cells` outright, and this is the one place the two kinds of bar differ:
    that rule caps a usage bar at `BAR_MAX`, because a datastore's fullness is a shape you
    read at a glance and forty cells is as much shape as it has. A migration bar is the
    subject of the pane it is in — the one thing on screen saying "still working" — and
    takes the room it is given. So a *fixed* width is honoured, since somebody who pinned
    bars to twenty cells meant all of them, and auto keeps the room.
    """
    if settings is not None:
        width = theme.bar_cells(width, settings) if not settings.auto_bars else width
    percent = max(0.0, min(100.0, float(percent)))
    filled = round(percent / 100 * width)
    bar = Text()
    bar.append(theme.BAR_FULL * filled,
               style=theme.GREEN if percent == 100 else theme.TASK_RUNNING)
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
        yield KeyHints(self._hints(), id="hints")

    def _hints(self) -> list[tuple[str, str]]:
        # What `A` does *next*, not what it did: the footer said `hide acknowledged`
        # after one press had already hidden them, and a second press showed them again.
        return [("x", "actions"), ("r", "refresh"),
                ("A", "hide acknowledged" if self.show_acked else "show acknowledged"),
                ("tab", "next view"), ("q/esc", "back")]

    HEADERS = ("SEVERITY", "ALARM", "OBJECT", "TYPE", "SINCE")

    def on_mount(self) -> None:
        self.reload()

    @work(thread=True, exclusive=True, group="alarms")
    @guarded
    def _fetch(self) -> None:
        alarms = metrics.all_alarms(self.app.session)
        self.app.call_from_thread(self._paint, alarms)

    def reload(self) -> None:
        self.query_one("#alarms", DataTable).loading = True
        self._fetch()

    def apply_settings(self) -> None:
        self.reload()

    def action_reload(self) -> None:
        self.reload()

    def action_toggle_acked(self) -> None:
        self.show_acked = not self.show_acked
        self._paint(self._alarms)
        self.query_one("#hints", KeyHints).set_hints(self._hints())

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
            self.app.call_from_thread(self.notify, remade(self, exc) or str(exc),
                                      severity="error")
            return
        self.app.call_from_thread(self.notify, message)
        self.app.call_from_thread(self.reload)

    def _type_cell(self, entity_type: str) -> Text:
        tag = tag_for_vim(entity_type)
        if not tag:
            return Text(entity_type, style=theme.MUTED)
        out = type_marker(tag, self.app.settings.icons)
        out.append(tag, style=theme.MUTED)
        return out

    def _paint(self, alarms: list[metrics.Alarm]) -> None:
        self._alarms = alarms
        table = self.query_one("#alarms", DataTable)
        table.loading = False
        table.clear()

        shown = [a for a in alarms if self.show_acked or not a.acknowledged]
        rows = [
            [
                severity_text(alarm.severity, alarm.acknowledged),
                Text(alarm.name, style=theme.MUTED if alarm.acknowledged else theme.INK),
                Text(alarm.entity, style=theme.MUTED if alarm.acknowledged else theme.INK),
                # The same marker the explorer and the palette use, rather than vSphere's
                # class name: `VirtualMachine` truncated to eleven cells said less than an
                # icon does, and said it differently from every other view.
                self._type_cell(alarm.entity_type),
                Text(f"{alarm.time:%m-%d %H:%M}" if alarm.time else theme.DASH,
                     style=theme.AGE),
            ]
            for alarm in shown
        ]
        size_columns(table, self.HEADERS, rows)
        for row in rows:
            table.add_row(*row)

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
                                   style=severity_colour(level))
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


# The pane repaints at most this often, however fast the pushes arrive. A host entering
# maintenance pushes an update per VM per state change — dozens a second — and painting each
# rebuilds the whole table, which flickers and throws the scrollbar about. Coalescing to a
# few paints a second is invisible on a quiet vCenter and the difference between usable and
# not during a storm.
TASK_PAINT_INTERVAL = 0.3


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
        # Not `_closing`: `MessagePump` owns that name for its own shutdown, and a screen
        # writing over it is the same trap that took an afternoon in the explorer.
        self._leaving = False
        self.pushed = True
        # The latest push waiting to be drawn: the watcher stashes it here and `_flush`
        # paints it on a timer, so a burst of pushes is one repaint rather than dozens.
        self._pending: list[metrics.RunningTask] | None = None
        # The rows the spinner is turning on. Empty until the first paint, so the timer
        # can start before there is anything to spin.
        self._spinning: list[int] = []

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
            [("r", "refresh"), ("tab", "next view"), ("q/esc", "back")],
            id="hints",
        )

    # Every column this view can draw, keyed by the name the settings store. Descriptors
    # rather than two parallel tuples: a header list and a row builder that have to agree
    # by position is exactly how a column ends up under the wrong heading.
    #
    # The state glyph is not in here. It is the first thing the eye lands on and it is one
    # cell wide; making it optional would be offering to turn off the thing the view is
    # for.
    # Each builder takes the task *and* the settings: the progress cell is a bar, and a
    # bar that ignores the app's bar setting is the inconsistency this had. The others
    # take it and ignore it, which is cheaper than two shapes of builder.
    COLUMNS = (
        ("task", "TASK", lambda t, s: Text(t.name, style=theme.INK)),
        ("object", "OBJECT", lambda t, s: Text(t.target, style=theme.INK)),
        ("progress", "PROGRESS",
         lambda t, s: progress_bar(t.progress, task_bar_cells(), settings=s)
         if t.state in ("running", "queued")
         else Text(t.error if t.error else "", style=theme.RED)),
        ("state", "STATE",
         lambda t, s: Text(t.state, style=task_colour(t.state))),
        ("user", "USER", lambda t, s: Text(short_user(t.user), style=theme.MUTED)),
        ("started", "STARTED", lambda t, s: _clock(t.started or t.queued)),
        ("ended", "ENDED", lambda t, s: _clock(t.completed, date=False)),
        # Computed, because vCenter reports the two timestamps and no duration, and
        # subtracting them in your head is not reading a table. "DURATION" rather than
        # "TOOK": the column is running time on a task still going and total time on one
        # that has finished, and the past tense only ever described half of that.
        ("duration", "DURATION",
         lambda t, s: Text(theme.human_duration(t.seconds),
                           style=theme.TASK_RUNNING if t.state in ("running", "queued")
                           else theme.MUTED)),
    )

    def _columns(self):
        """The chosen columns, in the order this class declares them.

        Order comes from here and never from the setting: a stored list is a set of
        choices, and letting it also carry order means a config written by hand can put
        ENDED before STARTED.
        """
        wanted = set(self.app.settings.task_columns or ())
        chosen = [column for column in self.COLUMNS if column[0] in wanted]
        # Never nothing. An empty table is indistinguishable from a broken one, and a
        # config with every column off is a config somebody will arrive at by accident.
        return chosen or [column for column in self.COLUMNS if column[0] in ("task", "state")]

    @property
    def HEADERS(self):  # noqa: N802 - matches the constant it replaced
        return ("", *(header for _key, header, _get in self._columns()))

    def on_mount(self) -> None:
        table = self.query_one("#tasks", DataTable)
        # One immediate read so the pane is populated before the first push arrives,
        # then the watcher takes over.
        table.loading = True
        self.set_interval(SPIN_INTERVAL, self._spin)
        self._fetch()
        if self.app.session.supports_updates:
            self.set_interval(TASK_PAINT_INTERVAL, self._flush)
            self._watch()
        else:
            self._poll()

    def on_unmount(self) -> None:
        # CancelWaitForUpdates unblocks the waiting thread immediately; without it the
        # worker sits on the socket until its timeout expires.
        self._leaving = True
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

        while not self._leaving:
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
            if self._leaving:
                watcher.stop()
                return

            self._watcher = watcher
            try:
                while self._watcher is watcher and not self._leaving:
                    tasks = watcher.wait()
                    if tasks is None:
                        continue
                    # Stash, do not paint: `_flush` draws the newest state a few times a
                    # second, so a maintenance storm is a steady pane rather than a strobe.
                    self.app.call_from_thread(self._queue, tasks)
                return
            except Exception as exc:  # noqa: BLE001
                watcher.stop()
                if self._leaving:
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
        self.notify(f"pushed updates unavailable ({why}) — polling every 2s",
                    severity="warning")
        self._poll()

    def _poll(self) -> None:
        self.pushed = False
        self.set_interval(2.0, self._fetch)
        self._paint_summary(None)

    def apply_settings(self) -> None:
        self.reload()

    def reload(self) -> None:
        self._fetch()

    def action_reload(self) -> None:
        self._fetch()

    def _queue(self, tasks: list[metrics.RunningTask]) -> None:
        """Hold the newest push for `_flush` to draw on the next tick — see `_paint`."""
        self._pending = tasks

    def _flush(self) -> None:
        """Paint the latest push, if one arrived since the last tick."""
        if self._pending is None:
            return
        tasks, self._pending = self._pending, None
        self._paint(tasks)

    def _paint(self, tasks: list[metrics.RunningTask]) -> None:
        table = self.query_one("#tasks", DataTable)
        table.loading = False
        # Preserve the cursor *and the viewport*: this rebuilds every row, and a repaint that
        # re-scrolls to the cursor throws the scrollbar around under a storm of updates. Hold
        # the scroll offset and move the cursor without scrolling to it.
        cursor = table.cursor_row
        scroll_y = table.scroll_offset.y
        table.clear()

        # The bar's width, from the screen this pane is on and the F10 setting — before
        # the cells are built, because the builders take a task and the settings only.
        size_task_bar(self.app.size.width, self.app.settings)
        columns = self._columns()
        rows = []
        for task in tasks:
            if task.state == "running":
                cell = Text(" ")
                cell.append_text(spinner_frame())
            else:
                glyph = {"success": theme.OK, "error": theme.FAIL}.get(task.state, "·")
                cell = Text(f" {glyph}", style=theme.TASK_STATE.get(task.state, theme.MUTED))

            rows.append([cell, *(build(task, self.app.settings)
                                 for _key, _header, build in columns)])
        size_columns(table, self.HEADERS, rows)
        for row in rows:
            table.add_row(*row)

        # Which rows the spinner has to keep turning on. Recorded here because this is
        # where the states are known, and the timer must not walk the task list again 12
        # times a second to find out.
        self._spinning = [i for i, task in enumerate(tasks) if task.state == "running"]
        if 0 <= cursor < len(tasks):
            table.move_cursor(row=cursor, scroll=False)
        table.scroll_to(y=scroll_y, animate=False)
        self._paint_summary(tasks)

    def _spin(self) -> None:
        """Advance the spinner on the running rows, and nothing else.

        One cell per running task rather than a repaint of the table: the pane rebuilds
        its rows from scratch, which at twelve frames a second would throw the cursor
        away twelve times a second.
        """
        if not self._spinning:
            return
        from textual.coordinate import Coordinate

        table = self.query_one("#tasks", DataTable)
        frame = Text(" ")
        frame.append_text(spinner_frame())
        for row in self._spinning:
            if row < table.row_count:
                table.update_cell_at(Coordinate(row, 0), frame)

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
                summary.append(f" · {running} running", style=theme.TASK_RUNNING)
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
