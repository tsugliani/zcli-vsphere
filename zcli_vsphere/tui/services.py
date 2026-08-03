"""Host services: SSH, the ESXi shell, ntpd and the rest.

Two separate facts about a service, and confusing them is the usual mistake: whether it is
*running now*, and whether its *policy* brings it back after a reboot. Turning SSH on for an
afternoon of troubleshooting and turning it on permanently are different acts, so they are
different keys here.
"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import Screen
from textual.widgets import DataTable, Static

from .. import ops, theme
from .resilient import guarded
from .widgets import HeaderBar, KeyHints

# The ones an operator actually reaches for, floated to the top of the list.
INTERESTING = ("TSM-SSH", "TSM", "ntpd", "ptpd", "vpxa", "hostd")


class ServiceScreen(Screen):
    """Every service on one host, with start/stop/restart and the boot policy."""

    BINDINGS = [
        # Starting and stopping a host service is an operation like any other, so it lives
        # behind `x` — and `e`/`d` stop meaning enable/disable here while meaning edit and
        # delete two screens away.
        Binding("escape,q", "leave", "back", show=False),
        Binding("x", "operations", "actions", show=False),
        Binding("r", "reload", "refresh", show=False),
    ]

    OPERATIONS = (
        ("s", "start now", "action_start"),
        ("t", "stop now", "action_stop"),
        ("r", "restart", "action_restart"),
        ("e", "start with the host", "action_enable"),
        ("d", "do not start with the host", "action_disable"),
    )

    def __init__(self, row: dict, **kw):
        super().__init__(**kw)
        self.row = row
        self.services: list[ops.Service] = []
        self._busy = False

    def compose(self) -> ComposeResult:
        yield HeaderBar(self.app.session, id="header")
        with Vertical(id="body"):
            pane = Vertical(classes="pane", id="svcpane")
            pane.border_title = f"Services · {self.row.get('name', '?')}"
            with pane:
                yield DataTable(id="services", cursor_type="row", zebra_stripes=False)
            yield Static(id="svcsummary")
        yield Static(id="result")
        yield KeyHints(
            [("x", "actions"), ("r", "refresh"), ("esc/q", "back")],
            id="hints",
        )

    def on_mount(self) -> None:
        table = self.query_one("#services", DataTable)
        for header, width in (
            ("", 3), ("KEY", 18), ("LABEL", 30), ("STATE", 10), ("POLICY", 12),
            ("AT BOOT", 14),
        ):
            table.add_column(Text(header, style=theme.MUTED), width=width)
        self.reload()

    def reload(self) -> None:
        self.query_one("#services", DataTable).loading = True
        self._fetch()

    def action_reload(self) -> None:
        self._fetch()

    @work(thread=True, exclusive=True, group="services")
    @guarded
    def _fetch(self) -> None:
        try:
            found = ops.services(self.row["obj"])
        except Exception as exc:  # noqa: BLE001
            self.app.call_from_thread(self._say, f"cannot read services: {exc}", True)
            return
        self.app.call_from_thread(self._paint, found)

    def _paint(self, found) -> None:
        # SSH and the shell first: they are what anyone opens this screen for.
        self.services = sorted(
            found,
            key=lambda s: (INTERESTING.index(s.key) if s.key in INTERESTING else len(INTERESTING),
                           s.key.lower()),
        )
        table = self.query_one("#services", DataTable)
        table.loading = False
        cursor = table.cursor_row
        table.clear()

        for svc in self.services:
            notable = svc.key in INTERESTING
            table.add_row(
                Text(f" {theme.OK if svc.running else '·'}",
                     style=theme.GREEN if svc.running else theme.MUTED),
                Text(svc.key[:17], style=theme.INK if notable else theme.MUTED),
                Text(svc.label[:29], style=theme.MUTED),
                Text("running" if svc.running else "stopped",
                     style=theme.state_colour("connected" if svc.running else "disconnected")),
                Text(svc.policy, style=theme.GREEN if svc.enabled else theme.MUTED),
                Text("starts" if svc.enabled else "stays off",
                     style=theme.GREEN if svc.enabled else theme.MUTED),
            )

        if self.services and 0 <= cursor < len(self.services):
            table.move_cursor(row=cursor)
        self._paint_summary()

    def _paint_summary(self) -> None:
        ssh = next((s for s in self.services if s.key == ops.SSH_SERVICE), None)
        summary = Text("  ")
        if ssh is None:
            summary.append("no SSH service on this host", style=theme.MUTED)
        else:
            summary.append("SSH  ", style=theme.MUTED)
            summary.append("running" if ssh.running else "stopped",
                           style=theme.GREEN if ssh.running else theme.ORANGE)
            summary.append("  ·  ", style=theme.MUTED)
            # The distinction the whole screen exists to make.
            summary.append(
                "comes back after a reboot" if ssh.enabled else "will not survive a reboot",
                style=theme.GREEN if ssh.enabled else theme.MUTED,
            )
        self.query_one("#svcsummary", Static).update(summary)

    def _selected(self) -> ops.Service | None:
        table = self.query_one("#services", DataTable)
        row = table.cursor_row
        if not self.services or not 0 <= row < len(self.services):
            return None
        return self.services[row]

    # ── operations ───────────────────────────────────────────────────────────
    def action_operations(self) -> None:
        """What can be done to the selected service, in the shared pane."""
        from .detail import ActionScreen

        class _Op:
            def __init__(self, key, label, method):
                self.key, self.label, self.method = key, label, method
                self.needs = self.confirm = self.prompt = None
                self.note = ""

        entries = [_Op(*op) for op in self.OPERATIONS]
        self.app.push_screen(
            ActionScreen({"name": "service", "tag": "h"}, entries),
            lambda op: getattr(self, op.method)() if op else None,
        )

    def action_start(self) -> None:
        self._do("start", lambda host, key: ops.service_start(host, key))

    def action_stop(self) -> None:
        self._do("stop", lambda host, key: ops.service_stop(host, key))

    def action_restart(self) -> None:
        self._do("restart", lambda host, key: ops.service_restart(host, key))

    def action_enable(self) -> None:
        self._do("enable", lambda host, key: ops.service_set_policy(host, "on", key))

    def action_disable(self) -> None:
        self._do("disable", lambda host, key: ops.service_set_policy(host, "off", key))

    def _do(self, verb: str, run) -> None:
        svc = self._selected()
        if svc is None or self._busy:
            return
        self._busy = True
        self._say(f"{verb} {svc.key} …")
        self._execute(verb, svc.key, run)

    @work(thread=True, exclusive=True, group="service-op")
    @guarded
    def _execute(self, verb: str, key: str, run) -> None:
        try:
            result = run(self.row["obj"], key)
            self.app.call_from_thread(self._done, result, False)
        except Exception as exc:  # noqa: BLE001 - reported, never a crash
            self.app.call_from_thread(self._done, f"{verb} {key} failed: {exc}", True)

    def _done(self, message: str, failed: bool) -> None:
        self._busy = False
        self._say(message, failed)
        self._fetch()

    def _say(self, message: str, warn: bool = False) -> None:
        self.query_one("#result", Static).update(
            Text(f" {message}", style=theme.RED if warn else theme.GREEN)
        )

    def action_leave(self) -> None:
        self.app.pop_screen()
