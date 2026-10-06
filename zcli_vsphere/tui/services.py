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
from ..errors import fault_text
from . import actions as action_table
from .resilient import guarded, remade, transient
from .widgets import (
    HeaderBar,
    KeyHints,
    size_columns,  # noqa: F401
)

# The ones an operator actually reaches for, floated to the top of the list.
INTERESTING = ("TSM-SSH", "TSM", "ntpd", "ptpd", "vpxa", "hostd")


class ServiceScreen(Screen):
    """Every service on one host, with start/stop/restart and the boot policy."""

    BINDINGS = [
        # Starting and stopping a host service is an operation like any other, so it lives
        # behind `x`, where every operation in this app lives.
        Binding("escape,q", "leave", "back", show=False),
        Binding("x", "operations", "actions", show=False),
        Binding("r", "reload", "refresh", show=False),
    ]

    # `r` is refresh on this screen and on eight others, so restart cannot have it; `e`
    # and `d` are edit and delete two screens away, so the boot policy cannot have those.
    # The comment above said this had been dealt with while these four still said
    # otherwise — the operations now use letters that mean nothing else anywhere.
    OPERATIONS = (
        ("s", "start now", "action_start"),
        ("t", "stop now", "action_stop"),
        ("R", "restart", "action_restart"),
        ("b", "start with the host", "action_enable"),
        ("B", "do not start with the host", "action_disable"),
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
            [("x", "actions"), ("r", "refresh"), ("q/esc", "back")],
            id="hints",
        )

    HEADERS = ("", "KEY", "LABEL", "STATE", "POLICY", "AT BOOT")

    def on_mount(self) -> None:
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
            if transient(exc):
                raise  # the guard remakes the session and reads the list again
            self.app.call_from_thread(self._say, f"cannot read services: {fault_text(exc)}", True)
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

        rows = [
            [
                # `●` is the running mark, as it is for power: `✓` says something happened
                # and went well, and a service that is up is a state, not a result.
                Text(f" {theme.ON if svc.running else '·'}",
                     style=theme.GREEN if svc.running else theme.MUTED),
                Text(svc.key, style=theme.INK if svc.key in INTERESTING else theme.MUTED),
                Text(svc.label, style=theme.MUTED),
                # Stopped is quiet, not red: a service that is off is the normal state of
                # most of this list, and `host service list` draws it muted too.
                Text("running" if svc.running else "stopped",
                     style=theme.GREEN if svc.running else theme.MUTED),
                Text(svc.policy, style=theme.GREEN if svc.enabled else theme.MUTED),
                Text("starts" if svc.enabled else "stays off",
                     style=theme.GREEN if svc.enabled else theme.MUTED),
            ]
            for svc in self.services
        ]
        size_columns(table, self.HEADERS, rows)
        for row in rows:
            table.add_row(*row)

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

        entries = [action_table.ScreenAction(*op) for op in self.OPERATIONS]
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
        # The registry lists `service stop` and `service restart` for a host; the actions
        # pane cannot grey one key of a pane it only opens, so the refusal is here, in the
        # same words `refuse_protected_rows` would print, and nothing runs.
        if verb in ("stop", "restart"):
            reason = ops.protection_of(self.row)
            if reason:
                self._say(f"protected — {reason}: {verb} refused", warn=True)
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
            message = remade(self, exc) or fault_text(exc)
            self.app.call_from_thread(self._done, f"{verb} {key} failed: {message}", True)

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
