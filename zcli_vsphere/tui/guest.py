"""Inside a guest, from the TUI: its processes, a command, and its files.

Three panes off a VM's actions pane — `t`, `!`, `f` — and the login modal they share. All
of them read and write through :mod:`zcli_vsphere.guest`, so the refusals are the CLI's own:
a root or a full directory is refused before the confirm is drawn, a protected VM lists and
offers no write keys, and a wrong password comes back as a question rather than a fault.

The credentials step is the one piece that is the TUI's alone. A guest login is asked for
once per VM per session and kept on the app; it is written to the config only when the box
is ticked *and* the first read succeeded, and it is never written at all when the store is
sealed under a passphrase the app cannot ask for. See `design/tui.md` §`zcli_login`.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Static
from textual.worker import get_current_worker

from .. import config, guest, ops, theme
from ..errors import Aborted, fault_text
from ..objects import file_size
from ..vsphere import env_of
from . import resilient
from .detail import ConfirmActionScreen, CopyScreen, PromptScreen
from .panes import progress_bar
from .widgets import (
    SPIN_INTERVAL,
    PaneBar,
    Toggle,
    keep_cursor_in_view,
    pane_hints,
    pane_title,
    spinner_frame,
)

# What the run pane keeps on screen. The clipboard still gets the whole text.
SHOWN_LINES = 2000
# How long the run pane waits for a command before it says so and keeps the pid.
RUN_TIMEOUT = 60.0


def _stamp(when) -> str:
    return when.strftime("%m-%d %H:%M") if when else ""


class _WorkerCancel:
    """What the library polls between chunks: the pane's own abort, *or* the worker's
    cancellation — which is what quitting the app does to every running worker. Without the
    second half a 900 MB download held the app open until the last byte, since a thread
    cannot be interrupted and Textual waits for its workers on exit."""

    def __init__(self, event: threading.Event):
        self.event = event
        try:
            self.worker = get_current_worker()
        except Exception:  # noqa: BLE001 - not on a worker thread: the event is all there is
            self.worker = None

    def is_set(self) -> bool:
        return self.event.is_set() or bool(self.worker is not None and self.worker.is_cancelled)


# ── the login ────────────────────────────────────────────────────────────────


class GuestLoginScreen(ModalScreen[tuple[str, str, bool] | None]):
    """Who, the secret, and whether to keep it — `zcli_login`.

    A refusal is shown *in* this modal, in red, with the user kept and the password cleared:
    the modal is where the answer is typed, and a toast dismisses itself. When the store is
    sealed and the passphrase is not to hand, the remember box is not offered and the
    modal says why, in the environment form's words.
    """

    BINDINGS = [
        Binding("escape", "cancel", "cancel", show=False),
        # Enter submits from the toggle row as well: an `Input` answers it itself, a
        # `Toggle` lets it through to the screen, and the footer says `⏎ log in` for both.
        Binding("enter", "submit", "log in", show=False),
    ]

    def __init__(self, vm_name: str, *, user: str = "", error: str | None = None,
                 can_remember: bool = True):
        super().__init__()
        self.vm_name = vm_name
        self.user = user
        self.error = error
        self.can_remember = can_remember

    def compose(self) -> ComposeResult:
        with Vertical(id="glogin", classes="pane-modal"):
            yield PaneBar(pane_title(f"{self.vm_name} · guest login"), id="glogin-title",
                          classes="pane-title")
            with Vertical(id="glogin-body", classes="pane-body"):
                with Horizontal(classes="field"):
                    yield Static(Text(" User", style=theme.MUTED), classes="flabel")
                    yield Input(value=self.user, id="glogin-user", classes="finput")
                with Horizontal(classes="field"):
                    yield Static(Text(" Password", style=theme.MUTED), classes="flabel")
                    yield Input(password=True, id="glogin-password", classes="finput")
                if self.can_remember:
                    yield Toggle("remember for this VM", value=False, id="glogin-remember")
                else:
                    note = Text(" not remembered — this config is passphrase-protected\n",
                                style=theme.MUTED)
                    note.append(" set ZCLI_VSPHERE_PASSPHRASE, or run vm guest login",
                                style=theme.MUTED)
                    yield Static(note, id="glogin-sealed")
                if self.error:
                    yield Static(Text(f" {theme.FAIL} {self.error}", style=theme.RED),
                                 id="glogin-error")
            hints = [("⏎", "log in"), ("tab", "field")]
            if self.can_remember:
                hints.append(("space", "remember"))
            hints.append(("esc", "cancel"))
            yield PaneBar(pane_hints(*hints), id="glogin-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self.query_one("#glogin-password" if self.user else "#glogin-user", Input).focus()

    def on_input_submitted(self, _event) -> None:
        self.action_submit()

    def action_submit(self) -> None:
        user = self.query_one("#glogin-user", Input).value.strip()
        password = self.query_one("#glogin-password", Input).value
        if not user:
            self.notify("user is required", severity="error")
            self.query_one("#glogin-user", Input).focus()
            return
        if not password:
            self.notify("password is required", severity="error")
            self.query_one("#glogin-password", Input).focus()
            return
        remember = (self.query_one("#glogin-remember", Toggle).value
                    if self.can_remember else False)
        self.dismiss((user, password, remember))

    def action_cancel(self) -> None:
        self.dismiss(None)


class GuestAuth:
    """The credentials step the three panes share.

    `_with_auth(then)` finds a login — the app's own cache, then the one saved for the VM,
    then the modal — and runs `then` once it has one. Cancelling the modal closes the pane:
    there is nothing to show without a login. A refused login (`guest.LoginRefused`, from
    any worker) evicts the cache and asks again, with the reason in the modal.
    """

    session: object
    row: dict
    auth: guest.Credentials | None
    _remember: bool

    def _key(self) -> tuple[str, str]:
        return env_of(self.session), self.row.get("moref", "")

    def _vm(self):
        vm = self.row.get("obj")
        if vm is None:
            raise RuntimeError("this VM is not connected to a live vCenter session")
        return vm

    def _with_auth(self, then: Callable[[], None]) -> None:
        if self.auth is not None:
            then()
            return
        cached = self.app.guest_auth.get(self._key())  # type: ignore[attr-defined]
        if cached is not None:
            self.auth = cached
            then()
            return
        saved = None
        try:
            saved = guest.saved_credentials(config.load(), self.session, self.row, prompt=False)
        except Exception as exc:  # noqa: BLE001 - a broken store is a reason to ask, not to crash
            guest.log.warning(f"could not read the saved guest login: {exc}")
        if saved is not None:
            self.auth = saved
            self.app.guest_auth[self._key()] = saved  # type: ignore[attr-defined]
            then()
            return
        self._ask_login(then)

    def _ask_login(self, then: Callable[[], None], *, error: str | None = None,
                   user: str = "") -> None:
        can_remember = True
        try:
            can_remember = config.passphrase_ready(config.load())
        except Exception:  # noqa: BLE001 - no config is a config nothing can be saved to
            can_remember = False

        def answered(answer) -> None:
            if answer is None:
                self.dismiss(None)  # type: ignore[attr-defined]
                return
            name, password, remember = answer
            self.auth = guest.Credentials(name, password, source="prompt")
            self.app.guest_auth[self._key()] = self.auth  # type: ignore[attr-defined]
            self._remember = remember
            then()

        self.app.push_screen(  # type: ignore[attr-defined]
            GuestLoginScreen(self.row.get("name", "?"), user=user, error=error,
                             can_remember=can_remember),
            answered)

    def _refused(self, then: Callable[[], None]) -> None:
        """A `LoginRefused` arrived: forget what was typed and ask again, saying why."""
        user = self.auth.user if self.auth else ""
        saved = self.auth.source == "saved" if self.auth else False
        self.app.guest_auth.pop(self._key(), None)  # type: ignore[attr-defined]
        self.auth = None
        self._remember = False
        self._ask_login(then, user=user,
                        error=(f"the saved login for {user} was refused" if saved
                               else "the guest refused these credentials"))

    def _remember_if_asked(self) -> None:
        """Write the login the operator asked to keep — after a read it worked for."""
        if not self._remember or self.auth is None:
            return
        self._remember = False
        try:
            guest.remember(config.load(), self.session, self.row, self.auth.user,
                           self.auth.password)
        except Exception as exc:  # noqa: BLE001 - the read worked; say the save did not
            self.app.notify(f"could not remember the login: {exc}",  # type: ignore[attr-defined]
                            severity="error")
            return
        self.app.notify(  # type: ignore[attr-defined]
            f"remembered {self.auth.user} for {self.row.get('name', '')}")


# ── processes ────────────────────────────────────────────────────────────────


class GuestProcessScreen(GuestAuth, ModalScreen[None]):
    """What the guest is running, and `K` to end one of them behind the red confirm."""

    # The filter is focused on open by `on_mount`, not by Textual: with the default,
    # coming back from the detail pane refocused the filter, and `K`, `P`, `M`, `home`
    # and `end` went into it as text until Enter was pressed again.
    AUTO_FOCUS = ""

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        # A guest has a hundred of these: the page keys and home/end move the cursor by a
        # screenful and to the ends, as they do in every list widget.
        Binding("pagedown", "page_down", "page down", show=False),
        Binding("pageup", "page_up", "page up", show=False),
        Binding("home", "first", "first", show=False),
        Binding("end", "last", "last", show=False),
        # Enter opens the process under the cursor — from the filter too, in one press: the
        # cursor is already on the row, and a first Enter that only moved focus read as
        # the key not working.
        Binding("enter", "pick", "pick", show=False),
        Binding("ctrl+f,slash", "focus_filter", "filter", show=False),
        Binding("r,ctrl+r", "reload", "refresh", show=False),
        Binding("ctrl+y", "copy", "identifiers", show=False),
        # Uppercase: `k` moves a cursor in two panes, and a reflex `k` here must do
        # nothing. The red confirm is between the key and the process regardless.
        Binding("K", "kill", "kill", show=False),
        # `top`'s own keys: `P` orders by processor, `M` by memory. Uppercase for the same
        # reason `K` is, and because the lowercase pair belong to other panes.
        Binding("P", "sort_cpu", "by cpu", show=False),
        Binding("M", "sort_mem", "by memory", show=False),
    ]

    def __init__(self, session, row: dict, *, auth: guest.Credentials | None = None,
                 source: Callable | None = None):
        super().__init__()
        self.session = session
        self.row = row
        self.auth = auth
        self._remember = False
        # Replaceable so a picture can be drawn with no vCenter behind it.
        self.source = source or guest.processes_with_usage
        self.processes: list[guest.Process] = []
        self.cursor = 0
        self.needle = ""
        # Heaviest first, as `top` opens: the order somebody opening a process list wants.
        self.sort = "cpu"
        self.busy = False
        # Two round trips — the Tools listing, then `ps` — on a guest that may take a few
        # seconds to answer each. The pane says so with the app's spinner while it waits:
        # it showed nothing at all, and nothing is read as broken. Not `loading`: that is
        # Textual's own reactive on every widget, and setting it on a screen summons the
        # framework's LoadingIndicator over the whole terminal — which it did, for a day.
        self.reading = False
        self._spinner = None
        self.error: str | None = None
        self.protected = ops.protection_of(row)

    def compose(self) -> ComposeResult:
        with Vertical(id="gps", classes="pane-modal"):
            yield PaneBar(pane_title(self._title()), id="gps-title", classes="pane-title")
            yield Input(placeholder="filter — name, owner or command", id="gps-filter")
            body = VerticalScroll(Static(id="gps-list"), id="gps-body", classes="pane-body")
            body.can_focus = False
            yield body
            yield PaneBar(self._hints(), id="gps-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self.query_one("#gps-filter", Input).focus()
        self._with_auth(self._start_reading)

    # ── reading ──────────────────────────────────────────────────────────────

    def _start_reading(self) -> None:
        """The spinner on, the footer saying what is happening, then the worker."""
        self.reading = True
        if self._spinner is None:
            self._spinner = self.set_interval(SPIN_INTERVAL, self._paint)
        self._paint()
        self._read()

    @work(thread=True, exclusive=True)
    @resilient.guarded
    def _read(self) -> None:
        try:
            rows = self.source(self.session, self._vm(), self.auth)
        except guest.LoginRefused:
            self.app.call_from_thread(self._refused, self._start_reading)
            return
        except Exception as exc:  # noqa: BLE001 - a pane must not take the app with it
            if resilient.transient(exc):
                raise
            self.app.call_from_thread(self._loaded, [], fault_text(exc))
            return
        self.app.call_from_thread(self._loaded, rows, None)

    def _loaded(self, rows, error) -> None:
        self.reading = False
        if self._spinner is not None:
            self._spinner.stop()
            self._spinner = None
        self.processes = [proc for proc in rows if proc.running]
        self.error = error
        self.cursor = min(self.cursor, max(0, len(self._rows()) - 1))
        if error is None:
            self._remember_if_asked()
        self._paint()

    def action_reload(self) -> None:
        if not self.busy and not self.reading:
            self._start_reading()

    # ── killing ──────────────────────────────────────────────────────────────

    def action_kill(self) -> None:
        if self.busy or self.protected or not self._rows() or self._filtering():
            return
        self._confirm_kill(self._rows()[self.cursor])

    def _confirm_kill(self, proc: guest.Process) -> None:
        if self.busy or self.protected:
            return

        def answered(yes) -> None:
            if not yes:
                return
            self.busy = True
            self.error = None
            self._paint()
            self._kill(proc)

        self.app.push_screen(
            ConfirmActionScreen(
                f"kill · {proc.name} ({proc.pid}) · {self.row.get('name', '')}",
                guest.KILL_CONSEQUENCE,
                details=[("pid", str(proc.pid)), ("owner", proc.owner), ("command", proc.cmd)],
                destructive=True),
            answered)

    @work(thread=True, exclusive=True)
    def _kill(self, proc: guest.Process) -> None:
        try:
            guest.kill(self.session, self._vm(), self.auth, proc.pid)
        except guest.LoginRefused:
            self.app.call_from_thread(self._killed, proc, "the guest refused the login")
            return
        except Exception as exc:  # noqa: BLE001 - the fault belongs on screen
            self.app.call_from_thread(self._killed, proc,
                                      resilient.remade(self, exc) or fault_text(exc))
            return
        self.app.call_from_thread(self._killed, proc, None)

    def _killed(self, proc: guest.Process, error: str | None) -> None:
        self.busy = False
        self.error = error
        if error is None:
            self.app.notify(f"killed {proc.name} ({proc.pid})")
            self._start_reading()
            return
        self._paint()

    # ── keys ─────────────────────────────────────────────────────────────────

    def _rows(self) -> list[guest.Process]:
        rows = guest.sort_processes(self.processes, self.sort)
        if not self.needle:
            return rows
        return [proc for proc in rows
                if self.needle in f"{proc.name} {proc.owner} {proc.cmd}".lower()]

    def action_sort_cpu(self) -> None:
        self._sort_by("cpu")

    def action_sort_mem(self) -> None:
        self._sort_by("mem")

    def _sort_by(self, key: str) -> None:
        if self._filtering():
            return
        self.sort = key
        self.cursor = 0
        self._paint()

    def _filtering(self) -> bool:
        return self.focused is self.query_one("#gps-filter", Input)

    def on_input_changed(self, _event) -> None:
        self.needle = self.query_one("#gps-filter", Input).value.strip().lower()
        self.cursor = 0
        self._paint()

    def on_input_submitted(self, _event) -> None:
        self.action_pick()

    def action_pick(self) -> None:
        # Enter opens the process under the cursor. From the filter it also hands focus to
        # the list — nothing else on the pane can take it, so afterwards the letters fall
        # through to the screen's own bindings, where `K`, `P`, `M`, `r` and `^Y` live —
        # but it opens in the same press: the cursor was already on the row.
        if self._filtering():
            self.set_focus(None)
            self._paint()
        if not self._rows() or self.busy:
            return
        proc = self._rows()[self.cursor]
        self.app.push_screen(
            GuestProcessDetail(proc, self.row.get("name", "?"), protected=bool(self.protected)),
            lambda answer: self._confirm_kill(proc) if answer == "kill" else None)

    def action_focus_filter(self) -> None:
        self.query_one("#gps-filter", Input).focus()
        self._paint()

    def action_next(self) -> None:
        self._move(1)

    def action_prev(self) -> None:
        self._move(-1)

    def action_page_down(self) -> None:
        self._move(self._page())

    def action_page_up(self) -> None:
        self._move(-self._page())

    def action_first(self) -> None:
        self._move(-len(self._rows()))

    def action_last(self) -> None:
        self._move(len(self._rows()))

    def _move(self, by: int) -> None:
        if self._rows():
            self.cursor = max(0, min(self.cursor + by, len(self._rows()) - 1))
            self._paint()

    def _page(self) -> int:
        """A screenful of rows: the body's height less the header line it carries."""
        try:
            return max(1, self.query_one("#gps-body").size.height - 2)
        except Exception:  # noqa: BLE001 - before compose has run
            return 10

    def action_copy(self) -> None:
        if not self._rows():
            return
        proc = self._rows()[self.cursor]
        self.app.push_screen(CopyScreen(
            f"{proc.name} ({proc.pid})",
            [("pid", str(proc.pid)), ("name", proc.name), ("owner", proc.owner),
             ("command", proc.cmd), ("started", _stamp(proc.started))]))

    def action_close(self) -> None:
        self.dismiss(None)

    # ── painting ─────────────────────────────────────────────────────────────

    def _title(self) -> str:
        name = self.row.get("name", "?")
        shown, total = len(self._rows()), len(self.processes)
        count = f"{shown} of {total}" if self.needle else str(total)
        by = {"cpu": "by cpu", "mem": "by memory", "pid": "by pid", "name": "by name"}[self.sort]
        return (f"{name} · guest processes   {count} · {by}" if total
                else f"{name} · guest processes")

    def _hints(self) -> Text:
        if self.busy:
            return pane_hints(("", "killing…"))
        if self.reading:
            return pane_hints(("", "reading…"))
        try:
            filtering = self._filtering()
        except Exception:  # noqa: BLE001 - before compose has mounted the filter
            filtering = True
        if filtering:
            return pane_hints(("type", "filter"), ("⏎", "pick"), ("↑↓", "move"), ("esc", "close"))
        keys = [("⏎", "details")] + ([] if self.protected else [("K", "kill")])
        keys += [("P", "by cpu"), ("M", "by memory"), ("^Y", "copy"), ("^F", "filter"),
                 ("r", "refresh"), ("q/esc", "close")]
        return pane_hints(*keys)

    def _body(self) -> Text:
        # One row per process, never two: the command line is as long as somebody made it,
        # and the list is cut at the pane's edge with an ellipsis (`#gps-list` in
        # `style.tcss`) rather than wrapped into a line that reads as a second process.
        out = Text()
        if self.protected:
            out.append(f"\n  protected · read-only — {self.protected}\n", style=theme.MUTED)
        if self.error:
            out.append(f"\n  {theme.FAIL} {self.error}\n", style=theme.RED)
        rows = self._rows()
        if not rows:
            if self.reading:
                out.append("\n  ")
                out.append_text(spinner_frame())
                out.append(f" reading processes in {self.row.get('name', '?')} …\n",
                           style=theme.MUTED)
            elif not self.error:
                out.append("\n  no processes" + (" match" if self.needle else "") + "\n",
                           style=theme.MUTED)
            return out
        # The shape of `top`, and of `vm guest ps`: PID, USER, CPU%, MEM%, STARTED, NAME —
        # and no command line. The command is as long as somebody made it and belongs to
        # the detail pane Enter opens, where it has a whole body to wrap in; on the row it
        # pushed every other column about and was cut anyway. The two shares wear the
        # usage gradient the bars wear: green at nothing, red at everything.
        room = self._room()
        pid_w = max([len("PID"), *(len(str(p.pid)) for p in rows)])
        user_w = min(max([len("USER"), *(len(p.owner) for p in rows)]), 12)
        pct_w = len("100.0")
        stamp_w = len("MM-DD HH:MM")
        fixed = 5 + pid_w + 2 + user_w + 2 + 2 * (pct_w + 2) + stamp_w + 2
        name_w = min(max([len("NAME"), *(len(p.name) for p in rows)]), max(12, room - fixed))

        out.append(f"\n     {'PID':>{pid_w}}  {'USER':<{user_w}}  {'CPU%':>{pct_w}}  "
                   f"{'MEM%':>{pct_w}}  {'STARTED':<{stamp_w}}  NAME\n", style=theme.MUTED)
        for index, proc in enumerate(rows):
            current = index == self.cursor
            out.append(f"  {theme.CURSOR if current else ' '}  ", style=theme.AMBER)
            # An identity, in the hue the app gives one — the pid is what `K` acts on.
            out.append(f"{proc.pid:>{pid_w}}  ", style=theme.MOREF)
            out.append(f"{theme.elide(proc.owner, user_w):<{user_w}}  ", style=theme.MUTED)
            out.append_text(_share(proc.cpu_percent, pct_w))
            out.append("  ")
            out.append_text(_share(proc.mem_percent, pct_w))
            out.append("  ")
            out.append(f"{_stamp(proc.started):<{stamp_w}}  ", style=theme.AGE)
            out.append(f"{theme.elide(proc.name, name_w)}\n",
                       style=f"bold {theme.INK}" if current else theme.INK)
        return out

    def _room(self) -> int:
        """The pane body's width, or a generous guess before the first layout — what the
        name column is measured against."""
        try:
            width = self.query_one("#gps-body").size.width
        except Exception:  # noqa: BLE001 - before compose has run
            width = 0
        return width - 2 if width > 20 else 110

    def _paint(self) -> None:
        self.query_one("#gps-title", PaneBar).update(pane_title(self._title()))
        self.query_one("#gps-hint", PaneBar).update(self._hints())
        drawn = self._body()
        self.query_one("#gps-list", Static).update(drawn)
        keep_cursor_in_view(self.query_one("#gps-body"), drawn)


# ── files ────────────────────────────────────────────────────────────────────


def _share(value: float | None, width: int) -> Text:
    """A share of the CPU or the memory in the usage gradient — the colour the bars wear,
    on a number — or a dash where the guest could not be asked."""
    if value is None:
        return Text(f"{theme.DASH:>{width}}", style=theme.MUTED)
    return Text(f"{value:>{width}.1f}", style=theme.gradient(value))


class GuestProcessDetail(ModalScreen[str | None]):
    """One process, whole: every field Tools reports and `ps` adds, and the command line
    with a body to wrap in. Enter on a row of the process list opens it; `K` kills from
    here too, through the same red confirm, by answering `"kill"` to the list."""

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("ctrl+y", "copy", "identifiers", show=False),
        Binding("K", "kill", "kill", show=False),
    ]

    def __init__(self, proc: guest.Process, vm_name: str, *, protected: bool = False):
        super().__init__()
        self.proc = proc
        self.vm_name = vm_name
        self.protected = protected

    def compose(self) -> ComposeResult:
        with Vertical(id="gpdetail", classes="pane-modal"):
            yield PaneBar(pane_title(f"{self.proc.name} ({self.proc.pid}) · {self.vm_name}"),
                          id="gpdetail-title", classes="pane-title")
            body = VerticalScroll(Static(self._body(), id="gpdetail-text"), id="gpdetail-body",
                                  classes="pane-body")
            body.can_focus = False
            yield body
            keys = [] if self.protected else [("K", "kill")]
            yield PaneBar(pane_hints(*keys, ("^Y", "copy"), ("q/esc", "close")),
                          id="gpdetail-hint", classes="pane-hints")

    def _facts(self) -> list[tuple[str, str, str | None]]:
        proc = self.proc
        state = "running" if proc.running else (
            f"ended · exit {proc.exit_code}" if proc.exit_code is not None else "ended")
        return [
            ("pid", str(proc.pid), theme.MOREF),
            ("name", proc.name, theme.INK),
            ("owner", proc.owner or theme.DASH, theme.INK),
            ("state", state, theme.GREEN if proc.running else theme.MUTED),
            ("started", proc.started.strftime("%Y-%m-%d %H:%M:%S") if proc.started
             else theme.DASH, theme.AGE),
            ("ended", proc.ended.strftime("%Y-%m-%d %H:%M:%S") if proc.ended
             else theme.DASH, theme.AGE),
            ("cpu", f"{proc.cpu_percent:.1f} %" if proc.cpu_percent is not None else theme.DASH,
             theme.gradient(proc.cpu_percent) if proc.cpu_percent is not None else theme.MUTED),
            ("memory", f"{proc.mem_percent:.1f} %" if proc.mem_percent is not None else theme.DASH,
             theme.gradient(proc.mem_percent) if proc.mem_percent is not None else theme.MUTED),
        ]

    def _body(self) -> Text:
        out = Text("\n")
        for label, value, colour in self._facts():
            out.append(f"  {label:<10}", style=theme.MUTED)
            out.append(f"{value}\n", style=colour or theme.INK)
        # The command line last, on its own, whole: a `zcli_field` value wraps where the
        # list's row had to cut it.
        out.append(f"\n  {'command':<10}", style=theme.MUTED)
        out.append(f"{self.proc.cmd or theme.DASH}\n", style=theme.INK)
        return out

    def action_copy(self) -> None:
        self.app.push_screen(CopyScreen(
            f"{self.proc.name} ({self.proc.pid})",
            [(label, value) for label, value, _c in self._facts() if value != theme.DASH]
            + [("command", self.proc.cmd)]))

    def action_kill(self) -> None:
        if not self.protected:
            self.dismiss("kill")

    def action_close(self) -> None:
        self.dismiss(None)


class GuestFilesScreen(GuestAuth, ModalScreen[None]):
    """The guest's files — `zcli_files`: a modal whose body is a list you walk."""

    # Nothing takes focus on open. Textual would hand it to the first focusable widget — the
    # filter box, hidden or not — and an `Input` binds `left`, `right`, `backspace` and
    # `enter` for its own cursor, so every key this pane walks with would die in a box
    # nobody could see. The filter is focused when `^F` shows it, and let go when it hides.
    # The empty selector, not `None`: `None` on a screen means "use the app's", and the
    # app's is the first focusable widget.
    AUTO_FOCUS = ""

    BINDINGS = [
        # `escape` steps back out of the filter before it closes the pane.
        Binding("escape,q", "back", "back", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        Binding("pagedown", "page_down", "page down", show=False),
        Binding("pageup", "page_up", "page up", show=False),
        Binding("home", "first", "first", show=False),
        Binding("end", "last", "last", show=False),
        # Forward: into a directory, and for a file into getting it.
        Binding("enter,right", "open", "open", show=False),
        # Up one directory, never out of the pane: the inspector's reading of `←`, out of
        # the tree node, which `tools/keymap.py` declares the same gesture as back.
        Binding("left,backspace", "parent", "up", show=False),
        Binding("ctrl+f,slash", "focus_filter", "filter", show=False),
        Binding("r,ctrl+r", "reload", "refresh", show=False),
        Binding("ctrl+y", "copy", "identifiers", show=False),
        # `u` and `m` open a prompt and run nothing on the keystroke. `D` is uppercase
        # because `d` already means disconnect, delete-a-catalog-entry and destroy elsewhere,
        # and it reaches the red confirm, never the guest.
        Binding("u", "upload", "upload", show=False),
        Binding("m", "mkdir", "mkdir", show=False),
        Binding("D", "delete", "delete", show=False),
    ]

    def __init__(self, session, row: dict, *, auth: guest.Credentials | None = None,
                 source: Callable | None = None, start: guest.GuestPath | None = None):
        super().__init__()
        self.session = session
        self.row = row
        self.auth = auth
        self._remember = False
        self.source = source or guest.list_files
        self.folder = start or guest.root_of(row.get("obj"))
        self.entries: list[guest.GuestEntry] = []
        self.cursor = 0
        self.needle = ""
        self.busy = False
        self.reading = False
        self._spinner = None
        self.error: str | None = None
        self.done: str | None = None
        self.doing = ""
        self.percent = 0.0
        self.bar = False
        self.protected = ops.protection_of(row)
        # One event per transfer; `esc` sets it and the worker sees it between chunks.
        self._cancel = threading.Event()

    def compose(self) -> ComposeResult:
        with Vertical(id="gfiles", classes="pane-modal"):
            yield PaneBar(pane_title(self._title()), id="gfiles-title", classes="pane-title")
            filter_box = Input(placeholder="filter names", id="gfiles-filter")
            filter_box.display = False
            yield filter_box
            body = VerticalScroll(Static(id="gfiles-list"), id="gfiles-body",
                                  classes="pane-body")
            body.can_focus = False
            yield body
            yield Static(Text(""), id="gfiles-result")
            yield PaneBar(self._hints(), id="gfiles-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self._with_auth(self._start_reading)

    # ── reading ──────────────────────────────────────────────────────────────

    def _start_reading(self) -> None:
        """The spinner on, the footer saying what is happening, then the worker."""
        self.reading = True
        if self._spinner is None:
            self._spinner = self.set_interval(SPIN_INTERVAL, self._paint)
        self._paint()
        self._read()

    @work(thread=True, exclusive=True)
    @resilient.guarded
    def _read(self) -> None:
        try:
            listing = self.source(self.session, self._vm(), self.auth, self.folder)
        except guest.LoginRefused:
            self.app.call_from_thread(self._refused, self._start_reading)
            return
        except Exception as exc:  # noqa: BLE001 - a pane must not take the app with it
            if resilient.transient(exc):
                raise
            self.app.call_from_thread(self._loaded, [], fault_text(exc))
            return
        self.app.call_from_thread(self._loaded, list(listing.entries), None)

    def _loaded(self, entries, error) -> None:
        self.reading = False
        if self._spinner is not None:
            self._spinner.stop()
            self._spinner = None
        self.entries = entries
        self.error = error
        self.cursor = min(self.cursor, max(0, len(self._rows()) - 1))
        if error is None:
            self._remember_if_asked()
        self._paint()

    def action_reload(self) -> None:
        if not self.busy and not self.reading:
            self._start_reading()

    # ── walking ──────────────────────────────────────────────────────────────

    def _rows(self) -> list[guest.GuestEntry | None]:
        """What the body shows: `None` is the `..` row, absent at the root."""
        rows: list[guest.GuestEntry | None] = [] if self.folder.is_root else [None]
        if self.needle:
            rows += [entry for entry in self.entries if self.needle in entry.name.lower()]
        else:
            rows += self.entries
        return rows

    def _go(self, path: guest.GuestPath) -> None:
        self.folder = path
        self.cursor = 0
        self.error = None
        self.done = None
        self._hide_filter()
        self._paint()
        self._start_reading()

    def action_open(self) -> None:
        if self.busy or not self._rows():
            return
        entry = self._rows()[self.cursor]
        if entry is None:
            self._go(self.folder.parent)
        elif entry.is_dir:
            self._go(entry.path)
        elif entry.is_link:
            self.app.notify(f"a symlink → {entry.target or '?'} — follow it in the guest")
        else:
            self._download_prompt(entry)

    def action_parent(self) -> None:
        if self.busy or self.folder.is_root:
            return
        self._go(self.folder.parent)

    def action_back(self) -> None:
        if self.query_one("#gfiles-filter", Input).display:
            self._hide_filter()
            self._paint()
            return
        if self.busy:
            if self.bar and not self._cancel.is_set():
                # A transfer is the one thing in this pane worth stopping half-way: the
                # worker sees the flag at the next chunk, the partial file goes with it.
                self._cancel.set()
                self.doing = f"aborting {self.doing}"
                self._paint()
            else:
                self.app.notify("almost done — one moment")
            return
        self.dismiss(None)

    def _hide_filter(self) -> None:
        box = self.query_one("#gfiles-filter", Input)
        box.value = ""
        box.display = False
        self.needle = ""
        self.set_focus(None)

    def on_input_changed(self, _event) -> None:
        self.needle = self.query_one("#gfiles-filter", Input).value.strip().lower()
        self.cursor = 0
        self._paint()

    def on_input_submitted(self, _event) -> None:
        self.action_open()

    def action_focus_filter(self) -> None:
        box = self.query_one("#gfiles-filter", Input)
        box.display = True
        box.focus()
        self._paint()

    def action_next(self) -> None:
        self._move(1)

    def action_prev(self) -> None:
        self._move(-1)

    def action_page_down(self) -> None:
        self._move(self._page())

    def action_page_up(self) -> None:
        self._move(-self._page())

    def action_first(self) -> None:
        self._move(-len(self._rows()))

    def action_last(self) -> None:
        self._move(len(self._rows()))

    def _move(self, by: int) -> None:
        if self._rows():
            self.cursor = max(0, min(self.cursor + by, len(self._rows()) - 1))
            self._paint()

    def _page(self) -> int:
        try:
            return max(1, self.query_one("#gfiles-body").size.height - 2)
        except Exception:  # noqa: BLE001 - before compose has run
            return 10

    def action_copy(self) -> None:
        entry = self._rows()[self.cursor] if self._rows() else None
        if entry is None:
            return
        self.app.push_screen(CopyScreen(entry.name, [
            ("path", entry.path.display), ("name", entry.name), ("kind", entry.kind),
            ("size", file_size(entry.size)), ("owner", entry.owner or ""),
            ("mode", guest.mode_text(entry.mode))]))

    # ── writing ──────────────────────────────────────────────────────────────

    def _download_prompt(self, entry: guest.GuestEntry) -> None:
        downloads = Path.home() / "Downloads"
        default = (downloads if downloads.is_dir() else Path.cwd()) / entry.name

        def answered(answer) -> None:
            if not answer:
                return
            local = Path(answer).expanduser()
            if local.is_dir():
                local = local / entry.name
            job = lambda on_progress, force, cancel: guest.download(  # noqa: E731
                self.session, self._vm(), self.auth, entry.path, local, force=force,
                on_progress=on_progress, cancel=cancel)
            done = f"{entry.name} → {local} ({file_size(entry.size)})"
            # Two reasons to ask first, one question: a file in the way, and a size that
            # makes the transfer an afternoon rather than a moment.
            reasons = _transfer_reasons(entry.size, replaces=local.exists(),
                                        replaced="the local file")
            if reasons:
                self.app.push_screen(
                    ConfirmActionScreen(f"download · {entry.name} · {self.row.get('name', '')}",
                                        reasons, details=[("size", file_size(entry.size)),
                                                          ("to", str(local))]),
                    lambda yes: self._start("downloading", entry.name, job, done,
                                            force=local.exists()) if yes else None)
                return
            self._start("downloading", entry.name, job, done)

        self.app.push_screen(PromptScreen(f"save {entry.name} to", str(default)), answered)

    def action_upload(self) -> None:
        if self.busy or self.protected:
            return

        def answered(answer) -> None:
            if not answer:
                return
            local = Path(answer).expanduser()
            if not local.is_file():
                self.app.notify(f"no such file: {local}", severity="error")
                return
            target = self.folder.child(local.name)
            size = local.stat().st_size
            job = lambda on_progress, force, cancel: guest.upload(  # noqa: E731
                self.session, self._vm(), self.auth, local, self.folder, force=force,
                on_progress=on_progress, cancel=cancel)
            done = f"{local.name} → {target.display} ({file_size(size)})"
            replaces = any(entry.name == local.name for entry in self.entries)
            reasons = _transfer_reasons(size, replaces=replaces,
                                        replaced="the file already in the guest")
            if reasons:
                self.app.push_screen(
                    ConfirmActionScreen(f"upload · {local.name} · {self.row.get('name', '')}",
                                        reasons, details=[("size", file_size(size)),
                                                          ("local", str(local)),
                                                          ("guest", target.display)]),
                    lambda yes: self._start("uploading", local.name, job, done,
                                            force=replaces) if yes else None)
                return
            self._start("uploading", local.name, job, done)

        self.app.push_screen(
            PromptScreen(f"local file to upload into {self.folder.display}",
                         f"{Path.cwd()}/"),
            answered)

    def action_mkdir(self) -> None:
        if self.busy or self.protected:
            return

        def answered(answer) -> None:
            if not answer:
                return
            name = answer.strip()
            path = (guest.GuestPath.parse(name, windows=self.folder.windows)
                    if name.startswith(("/", "\\")) or ":" in name[:2]
                    else self.folder.child(name))
            job = lambda on_progress, force, cancel: guest.mkdir(  # noqa: E731
                self.session, self._vm(), self.auth, path)
            self._start("creating", path.display, job, f"created {path.display}", bar=False)

        self.app.push_screen(PromptScreen(f"new directory under {self.folder.display}"), answered)

    def action_delete(self) -> None:
        if self.busy or self.protected or not self._rows():
            return
        entry = self._rows()[self.cursor]
        if entry is None:
            return
        reason = guest.refuse_remove(entry.path)
        if reason:
            self.error = reason
            self._paint()
            return
        self.busy = True
        self.doing = f"checking {entry.name}"
        self.bar = False
        self._paint()
        self._check_removable(entry)

    @work(thread=True, exclusive=True)
    @resilient.guarded
    def _check_removable(self, entry: guest.GuestEntry) -> None:
        """Refuse by identity before the confirm is drawn — the library's guard, which is
        the one the CLI makes, answers here. A read, so a dropped connection is remade and
        the question asked again."""
        try:
            guest.refuse_unless_removable(self.session, self._vm(), self.auth, entry.path)
        except Exception as exc:  # noqa: BLE001 - a refusal is the answer, on screen
            if resilient.transient(exc):
                raise
            self.app.call_from_thread(self._refused_delete, fault_text(exc))
            return
        self.app.call_from_thread(self._confirm_delete, entry)

    def _refused_delete(self, reason: str) -> None:
        self.busy = False
        self.error = reason
        self._paint()

    def _confirm_delete(self, entry: guest.GuestEntry) -> None:
        self.busy = False
        self._paint()

        def answered(yes) -> None:
            if not yes:
                return
            job = lambda on_progress, force, cancel: guest.remove(  # noqa: E731
                self.session, self._vm(), self.auth, entry.path)
            self._start("deleting", entry.name, job, f"deleted {entry.path.display}", bar=False)

        self.app.push_screen(
            ConfirmActionScreen(
                f"delete · {entry.name} · {self.row.get('name', '')}",
                guest.REMOVE_DIR_CONSEQUENCE if entry.is_dir else guest.REMOVE_FILE_CONSEQUENCE,
                details=[("path", entry.path.display), ("kind", entry.kind),
                         ("size", "" if entry.is_dir else file_size(entry.size))],
                destructive=True),
            answered)

    def _start(self, doing: str, what: str, job: Callable, done: str, *,
               force: bool = False, bar: bool = True) -> None:
        self.busy = True
        self.error = None
        self.done = None
        self.doing = f"{doing} {what}"
        self.percent = 0.0
        self.bar = bar
        self._cancel = threading.Event()
        self._paint()
        self._work(job, done, force)

    @work(thread=True, exclusive=True)
    def _work(self, job: Callable, done: str, force: bool) -> None:
        def on_progress(transfer) -> None:
            self.app.call_from_thread(self._progress, transfer.percent)

        cancel = _WorkerCancel(self._cancel)
        try:
            job(on_progress, force, cancel)
        except Aborted:
            # The library removed the partial file on whichever side it had landed.
            self.app.call_from_thread(self._finished, None, f"{self.doing} — nothing kept")
            return
        except guest.LoginRefused:
            self.app.call_from_thread(self._finished, None, "the guest refused the login")
            return
        except Exception as exc:  # noqa: BLE001 - the fault belongs on screen
            self.app.call_from_thread(self._finished, None,
                                      resilient.remade(self, exc) or fault_text(exc))
            return
        self.app.call_from_thread(self._finished, done, None)

    def _progress(self, percent: float) -> None:
        self.percent = percent
        self._paint()

    def _finished(self, done: str | None, error: str | None) -> None:
        self.busy = False
        self.error = error
        self.done = done
        if error is None:
            self.app.notify(done or "done")
            self._start_reading()
            return
        self._paint()

    # ── painting ─────────────────────────────────────────────────────────────

    def _title(self) -> str:
        title = f"{self.row.get('name', '?')} · {self.folder.display}"
        if self.needle:
            title += f"   {len(self._rows())} of {len(self.entries)}"
        return title

    def _hints(self) -> Text:
        if self.busy:
            if self.bar and not self._cancel.is_set():
                return pane_hints(("esc", "abort"), ("", f"{self.doing}…"))
            return pane_hints(("", f"{self.doing}…"))
        if self.reading:
            return pane_hints(("", "reading…"))
        try:
            filtering = self.query_one("#gfiles-filter", Input).display
        except Exception:  # noqa: BLE001 - before compose has mounted the filter
            filtering = False
        if filtering:
            return pane_hints(("type", "filter"), ("⏎", "open"), ("↑↓", "move"), ("esc", "back"))
        entry = self._rows()[self.cursor] if self._rows() else None
        keys: list[tuple[str, str]] = []
        if entry is None or entry.is_dir:
            keys.append(("⏎", "enter"))
        elif not entry.is_link:
            keys.append(("⏎", "download"))
        if not self.folder.is_root:
            keys.append(("←", "up"))
        if not self.protected:
            keys += [("u", "upload"), ("m", "mkdir")]
            if entry is not None:
                keys.append(("D", "delete"))
        keys += [("^Y", "copy"), ("^F", "filter"), ("r", "refresh"), ("q/esc", "close")]
        return pane_hints(*keys)

    def _body(self) -> Text:
        out = Text()
        if self.protected:
            out.append(f"\n  protected · read-only — {self.protected}\n", style=theme.MUTED)
        rows = self._rows()
        if not rows:
            if self.reading:
                out.append("\n  ")
                out.append_text(spinner_frame())
                out.append(f" reading {self.folder.display} …\n", style=theme.MUTED)
            elif not self.error:
                out.append("\n  empty\n", style=theme.MUTED)
            return out
        entries = [entry for entry in rows if entry is not None]
        # Measured over what is there, with the header as the floor — a directory holding
        # only `..` measures nothing else.
        kind_w = max([len("KIND"), len("link"), *(len(_kind_word(e)) for e in entries)])
        name_w = max([len("NAME"), len(".."), *(len(e.name) for e in entries)])
        size_w = max([len("SIZE"), *(len(_size_word(e)) for e in entries)])
        owner_w = max([len("OWNER"), *(len(e.owner or "") for e in entries)])
        stamp_w = len("MM-DD HH:MM")
        out.append(f"\n     {'KIND':<{kind_w}}  {'NAME':<{name_w}}  {'SIZE':>{size_w}}  "
                   f"{'MODIFIED':<{stamp_w}}  {'OWNER':<{owner_w}}  MODE\n", style=theme.MUTED)
        for index, entry in enumerate(rows):
            current = index == self.cursor
            out.append(f"  {theme.CURSOR if current else ' '}  ", style=theme.AMBER)
            if entry is None:
                out.append(f"{'up':<{kind_w}}  ", style=theme.MUTED)
                out.append(f"{'..':<{name_w}}\n", style=theme.CYAN)
                continue
            out.append(f"{_kind_word(entry):<{kind_w}}  ", style=theme.MUTED)
            out.append(f"{entry.name:<{name_w}}  ",
                       style=theme.CYAN if entry.is_dir else theme.AMBER if entry.is_link
                       else theme.INK)
            out.append(f"{_size_word(entry):>{size_w}}  ", style=theme.INK)
            out.append(f"{_stamp(entry.modified):<{stamp_w}}  ", style=theme.AGE)
            out.append(f"{entry.owner or '':<{owner_w}}  ", style=theme.MUTED)
            out.append(guest.mode_text(entry.mode), style=theme.MUTED)
            if entry.is_link and entry.target:
                out.append(f"  → {entry.target}", style=theme.MUTED)
            out.append("\n")
        if not entries:
            # Only `..` above: say so, rather than leaving a reader to wonder whether the
            # listing is still on its way.
            out.append("\n  empty" + (" — nothing matches" if self.needle else "") + "\n",
                       style=theme.MUTED)
        return out

    def _result(self) -> Text:
        if self.busy:
            line = Text(f"  {self.doing} …", style=theme.MUTED)
            if self.bar:
                line.append("\n\n  ")
                room = max(12, (self.query_one("#gfiles").size.width or 96) - 12)
                line.append_text(progress_bar(self.percent, room, settings=self.app.settings))
            return line
        if self.error:
            return Text(f"  {theme.FAIL} {self.error}", style=theme.RED)
        if self.done:
            return Text(f"  {theme.OK} {self.done}", style=theme.GREEN)
        # Idle: the one thing worth knowing before pressing ⏎ on a file.
        return Text(f"  {guest.TRANSFER_NOTE}", style=theme.MUTED)

    def _paint(self) -> None:
        self.query_one("#gfiles-title", PaneBar).update(pane_title(self._title()))
        self.query_one("#gfiles-hint", PaneBar).update(self._hints())
        drawn = self._body()
        self.query_one("#gfiles-list", Static).update(drawn)
        keep_cursor_in_view(self.query_one("#gfiles-body"), drawn)
        self.query_one("#gfiles-result", Static).update(self._result())


def _transfer_reasons(size: int, *, replaces: bool, replaced: str) -> str:
    """The sentence a transfer confirm says, or `""` when there is nothing to ask about."""
    reasons = []
    if replaces:
        reasons.append(f"replaces {replaced}")
    if size > guest.SLOW_TRANSFER_BYTES:
        reasons.append(f"{file_size(size)} — {guest.TRANSFER_NOTE}")
    return " · ".join(reasons)


def _kind_word(entry: guest.GuestEntry) -> str:
    return {"directory": "dir", "symlink": "link"}.get(entry.kind, entry.kind)


def _size_word(entry: guest.GuestEntry) -> str:
    return "" if entry.is_dir else file_size(entry.size)


# ── run ──────────────────────────────────────────────────────────────────────


@dataclass
class Run:
    """One command typed into the run pane, and what came back."""

    command: str
    started: float = field(default_factory=monotonic)
    result: guest.RunResult | None = None
    error: str | None = None

    @property
    def lines(self) -> list[str]:
        if self.result is None:
            return []
        return self.result.output.splitlines()


class GuestRunScreen(GuestAuth, ModalScreen[None]):
    """Type a command, read its answer, type the next — `zcli_run`."""

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("ctrl+y", "copy", "identifiers", show=False),
        Binding("pageup", "page_up", "page up", show=False),
        Binding("pagedown", "page_down", "page down", show=False),
    ]

    def __init__(self, session, row: dict, *, auth: guest.Credentials | None = None,
                 source: Callable | None = None, history: list[Run] | None = None,
                 timeout: float = RUN_TIMEOUT):
        super().__init__()
        self.session = session
        self.row = row
        self.auth = auth
        self._remember = False
        self.source = source or guest.run
        self.history: list[Run] = list(history or [])
        self.timeout = timeout
        self.busy = False
        self._ticker = None

    def compose(self) -> ComposeResult:
        with Vertical(id="grun", classes="pane-modal"):
            yield PaneBar(pane_title(f"{self.row.get('name', '?')} · run in guest"),
                          id="grun-title", classes="pane-title")
            yield Input(placeholder="command — e.g. uname -a", id="grun-command")
            body = VerticalScroll(Static(id="grun-output"), id="grun-body", classes="pane-body")
            body.can_focus = False
            yield body
            yield PaneBar(self._hints(), id="grun-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self.query_one("#grun-command", Input).focus()
        self._with_auth(self._paint)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        command = event.value.strip()
        if not command or self.busy:
            return
        box = self.query_one("#grun-command", Input)
        box.value = ""
        run = Run(command)
        self.history.append(run)
        self.busy = True
        self._ticker = self.set_interval(1.0, self._tick)
        self._paint()
        self._run(run)

    @work(thread=True, exclusive=True)
    def _run(self, run: Run) -> None:
        try:
            result = self.source(self.session, self._vm(), self.auth, run.command,
                                 timeout=self.timeout, cancel=_WorkerCancel(threading.Event()))
        except Aborted:
            # The pane was dismissed or the app quit: stop polling; the command carries on.
            self.app.call_from_thread(self._ran, run, None,
                                      "stopped waiting — the command carries on in the guest")
            return
        except guest.LoginRefused:
            self.app.call_from_thread(self._refused_run, run)
            return
        except Exception as exc:  # noqa: BLE001 - the fault belongs on screen
            self.app.call_from_thread(self._ran, run, None,
                                      resilient.remade(self, exc) or fault_text(exc))
            return
        self.app.call_from_thread(self._ran, run, result, None)

    def _refused_run(self, run: Run) -> None:
        self.history.remove(run)
        self._stop_ticker()
        self.busy = False
        self.query_one("#grun-command", Input).value = run.command
        self._paint()
        self._refused(self._paint)

    def _ran(self, run: Run, result, error) -> None:
        run.result = result
        run.error = error
        self._stop_ticker()
        self.busy = False
        if error is None:
            self._remember_if_asked()
        self._paint()
        self.query_one("#grun-body", VerticalScroll).scroll_end(animate=False)

    def _tick(self) -> None:
        self.query_one("#grun-hint", PaneBar).update(self._hints())

    def _stop_ticker(self) -> None:
        if self._ticker is not None:
            self._ticker.stop()
            self._ticker = None

    def action_copy(self) -> None:
        last = next((run for run in reversed(self.history) if run.result is not None), None)
        if last is None:
            return
        self.app.copy_to_clipboard(last.result.output)
        self.app.notify(f"copied {len(last.lines)} lines")

    def action_page_up(self) -> None:
        self.query_one("#grun-body", VerticalScroll).scroll_page_up(animate=False)

    def action_page_down(self) -> None:
        self.query_one("#grun-body", VerticalScroll).scroll_page_down(animate=False)

    def action_close(self) -> None:
        if self.busy:
            self.app.notify("a command is still running in the guest — it carries on")
        self._stop_ticker()
        self.dismiss(None)

    # ── painting ─────────────────────────────────────────────────────────────

    def _hints(self) -> Text:
        if self.busy:
            elapsed = monotonic() - self.history[-1].started if self.history else 0
            return pane_hints(("", f"running… {elapsed:.0f} s"))
        return pane_hints(("⏎", "run"), ("^Y", "copy output"), ("PgUp/PgDn", "scroll"),
                          ("esc", "close"))

    def _body(self) -> Text:
        out = Text()
        if not self.history:
            out.append("\n  type a command and press enter — it runs in the guest through "
                       "VMware Tools, and what it prints comes back here\n", style=theme.MUTED)
            return out
        width = (self.query_one("#grun").size.width if self.is_mounted else 0) or 96
        budget = SHOWN_LINES
        for run in self.history:
            verdict = _verdict(run)
            head = f"  $ {run.command}"
            pad = max(1, width - 6 - len(head) - len(verdict.plain))
            out.append("  $ ", style=theme.AMBER)
            out.append(run.command, style=theme.INK)
            out.append(" " * pad)
            out.append_text(verdict)
            out.append("\n")
            if run.error:
                out.append(f"  {theme.FAIL} {run.error}\n", style=theme.RED)
            lines = run.lines
            shown = lines[: max(0, budget)]
            budget -= len(shown)
            for line in shown:
                out.append(f"  {line}\n", style=theme.INK)
            if len(lines) > len(shown):
                out.append(f"  … {len(lines) - len(shown)} more lines — ^Y copies all\n",
                           style=theme.MUTED)
            out.append("\n")
        return out

    def _paint(self) -> None:
        self.query_one("#grun-hint", PaneBar).update(self._hints())
        self.query_one("#grun-output", Static).update(self._body())


def _verdict(run: Run) -> Text:
    """The exit code at the end of the echoed command, in the health colours."""
    if run.result is None:
        if run.error:
            return Text(f"{theme.FAIL} failed", style=theme.RED)
        return Text("running…", style=theme.MUTED)
    result = run.result
    if result.timed_out:
        return Text(f"{theme.FAIL} timed out · still pid {result.pid}", style=theme.RED)
    if result.exit_code is None:
        return Text(f"{theme.FAIL} exit unknown", style=theme.RED)
    if result.exit_code == 0:
        return Text(f"{theme.OK} exit 0", style=theme.GREEN)
    return Text(f"{theme.FAIL} exit {result.exit_code}", style=theme.RED)
