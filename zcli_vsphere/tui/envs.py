"""Environment manager: the TUI half of ``env``.

Full CRUD, and the screen the app lands on when nothing is configured yet — a first run
should offer a form, not an error telling you to go and use the CLI.

The connection probe blocks on the network, so it runs in a thread worker and posts each
step back to the UI as it completes. Streaming the steps is the point: knowing whether
TCP, TLS, login or privileges failed is the difference between a fix and a guess.
"""

from __future__ import annotations

import contextlib
import datetime as dt

from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import DataTable, Input, Static

from .. import config, probe, theme
from ..objects import ago
from ..vsphere import connect, env_of
from .widgets import (
    HeaderBar,
    KeyHints,
    PaneBar,
    Toggle,
    pane_hints,
    pane_title,
    size_columns,
)

FIELDS = [
    ("name", "Environment name", ""),
    ("host", "Hostname / FQDN", ""),
    ("user", "Username", ""),
    ("password", "Password", ""),
    ("port", "Port", "443"),
    ("sync_method", "Sync method", "auto"),
]
# Datacenter is deliberately absent: it is auto-detected, and only a multi-datacenter
# vCenter needs an override. `zcli-vsphere env add --datacenter` remains for that case.


def probe_step(lines: Text, step: probe.Step) -> Text:
    """Append one probe step to the running transcript.

    At module level for the same reason ``progress_line`` is: this used to live inside the
    thread worker, where nothing could render it without a vCenter on the other end — so
    the only way to see what a probe looks like was to run one.
    """
    if step.ok is True:
        mark, colour = theme.OK, theme.GREEN
    elif step.ok is None:
        mark, colour = "!", theme.ORANGE
    else:
        mark, colour = theme.FAIL, theme.RED
    lines.append(f" {mark} ", style=colour)
    lines.append(f"{step.name:<8}", style=theme.CYAN)
    lines.append(f"{step.text}\n", style=theme.RED if step.ok is False else theme.INK)
    if step.note:
        lines.append(f"            {step.note}\n", style=theme.MUTED)
    return lines


class EnvFormScreen(ModalScreen[config.Environment | None]):
    """Add or edit one environment. Same field list as the CLI prompts."""

    BINDINGS = [Binding("escape", "cancel", "cancel", show=False)]

    def __init__(self, env: config.Environment | None = None):
        super().__init__()
        self.original = env

    def compose(self) -> ComposeResult:
        with Vertical(id="form", classes="pane-modal"):
            yield PaneBar(
                pane_title("Edit environment" if self.original
                           else "Add vSphere environment"),
                id="form-title", classes="pane-title",
            )
            with Vertical(id="form-body", classes="pane-body"):
                for key, label, fallback in FIELDS:
                    value = fallback
                    if self.original is not None:
                        raw = getattr(self.original, key, "") or ""
                        value = str(raw) if raw else fallback
                    with Horizontal(classes="field"):
                        yield Static(Text(f" {label}", style=theme.MUTED), classes="flabel")
                        yield Input(
                            value=value,
                            password=key == "password",
                            id=f"f-{key}",
                            classes="finput",
                        )
                with Horizontal(classes="field"):
                    yield Static(Text(" TLS", style=theme.MUTED), classes="flabel")
                    yield Toggle(
                        "verify certificate",
                        value=not (self.original.insecure if self.original else False),
                        id="f-verify",
                    )
                with Horizontal(classes="field"):
                    yield Static(Text(" Default", style=theme.MUTED), classes="flabel")
                    yield Toggle("use as default environment", value=True, id="f-default")
            yield PaneBar(pane_hints(("⏎", "test & save"), ("esc", "cancel")),
                          id="form-hint", classes="pane-hints")

    def on_mount(self) -> None:
        first = "host" if self.original else "name"
        self.query_one(f"#f-{first}", Input).focus()

    def _collect(self) -> config.Environment | None:
        values = {key: self.query_one(f"#f-{key}", Input).value.strip() for key, _, _ in FIELDS}
        if not values["name"] or not values["host"] or not values["user"]:
            self.notify("name, host and user are required", severity="error")
            return None
        try:
            port = int(values["port"] or 443)
        except ValueError:
            self.notify("port must be a number", severity="error")
            return None

        return config.Environment(
            name=values["name"],
            host=values["host"],
            user=values["user"],
            password=values["password"],
            port=port,
            datacenter=self.original.datacenter if self.original else None,
            insecure=not self.query_one("#f-verify", Toggle).value,
            sync_method=values["sync_method"] or "auto",
        )

    def on_input_submitted(self, _event) -> None:
        self._submit()

    def on_key(self, event) -> None:
        if event.key == "enter":
            event.stop()
            self._submit()

    def on_input_changed(self, event: Input.Changed) -> None:
        # Strip a pasted URL to its host the moment it lands, so the field shows the FQDN
        # rather than the scheme and path somebody pasted. Gated on "://" so it fires only on
        # a real URL — typing a bare host, or a host:port by hand, is left alone until blur.
        if event.input.id == "f-host" and "://" in event.value:
            self._tidy_host()

    def on_descendant_blur(self, event: events.DescendantBlur) -> None:
        # What the live strip left — a host:port with no scheme, a trailing slash — is cleaned
        # when the field loses focus (tabbing away, or clicking elsewhere).
        if getattr(event.widget, "id", None) == "f-host":
            self._tidy_host()

    def _tidy_host(self) -> None:
        """Reduce the host field to a bare FQDN/IP in place, moving a pasted port into Port.

        Setting the value re-fires `Input.Changed`, but the cleaned value carries no "://",
        so the live handler above no-ops on it — the rewrite settles in one step."""
        field = self.query_one("#f-host", Input)
        cleaned, port = config.split_host(field.value.strip())
        if cleaned != field.value:
            field.value = cleaned
        if port is not None:
            port_field = self.query_one("#f-port", Input)
            if port_field.value.strip() in ("", "443"):
                port_field.value = str(port)

    def _submit(self) -> None:
        env = self._collect()
        if env is not None:
            env_default = self.query_one("#f-default", Toggle).value
            original_name = self.original.name if self.original else None
            self.dismiss((env, env_default, original_name))  # type: ignore[arg-type]

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmScreen(ModalScreen[bool]):
    """A yes/no that states the consequence rather than just asking."""

    BINDINGS = [
        Binding("escape,n", "no", "no", show=False),
        Binding("y,enter", "yes", "yes", show=False),
    ]

    def __init__(self, question: str, detail: str = ""):
        super().__init__()
        self.question = question
        self.detail = detail

    def compose(self) -> ComposeResult:
        # The same skeleton the action confirmation uses — this is the same question asked
        # about a different kind of object, and the two looked nothing alike.
        with Vertical(id="confirm", classes="pane-modal"):
            yield PaneBar(pane_title(self.question), id="confirm-title",
                          classes="pane-title")
            with Vertical(id="confirm-body", classes="pane-body"):
                yield Static(Text(f" {self.detail}" if self.detail else "",
                                  style=theme.MUTED))
            yield PaneBar(pane_hints(("y", "yes"), ("n/esc", "no")),
                          classes="pane-hints")

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class EnvScreen(Screen):
    """``Ctrl+E`` — list, add, edit, test, delete and connect."""

    BINDINGS = [
        Binding("a", "add", "add", show=False),
        Binding("e", "edit", "edit", show=False),
        Binding("t", "test", "test", show=False),
        Binding("d", "delete", "delete", show=False),
        Binding("s", "make_default", "set default", show=False),
        # `c` adds this vCenter to the tree without moving the active session out from
        # under whatever you were doing — which is what Enter does and why it is a
        # different key. Pressing it again on a connected one drops it.
        Binding("c", "toggle_connect", "connect", show=False),
        # Declared for discoverability, but a focused DataTable consumes Enter for its own
        # `select_cursor`, so the real entry point is on_data_table_row_selected below.
        Binding("enter", "connect", "connect", show=False),
        Binding("escape,q", "leave", "back", show=False),
    ]

    def compose(self) -> ComposeResult:
        yield HeaderBar(
            self.app.session,
            right="a add   enter connect" if self.app.session is None else "",
            id="header",
        )
        with Vertical(id="body"):
            table_pane = Vertical(classes="pane", id="envpane")
            table_pane.border_title = "Environments"
            with table_pane:
                yield DataTable(id="envs", cursor_type="row", zebra_stripes=False)
            detail = VerticalScroll(classes="pane", id="envdetail")
            detail.border_title = "Detail"
            with detail:
                yield Static(id="envbody")
        yield Static(id="envlegend")
        yield KeyHints(
            [
                ("enter", "connect"),
                ("a", "add"),
                ("e", "edit"),
                ("t", "test"),
                ("d", "delete"),
                ("s", "set default"),
                ("c", "connect"),
            ],
            id="hints",
        )

    def _refresh_hints(self) -> None:
        """`c` says what it does to the row under the cursor: connect, or drop. It said
        `connect / drop`, the one shape the footer rule names as a lie."""
        env = self._current()
        in_tree = env is not None and env.name in getattr(self.app, "sessions", {})
        hints = [("enter", "connect"), ("a", "add"), ("e", "edit"), ("t", "test"),
                 ("d", "delete"), ("s", "set default"), ("c", "drop" if in_tree else "connect")]
        with contextlib.suppress(Exception):
            self.query_one("#hints", KeyHints).set_hints(hints)

    HEADERS = ("", "NAME", "HOST", "USER", "TLS", "VERSION", "LAST OK", "IN TREE")

    def on_mount(self) -> None:
        self.reload()

    def _rebuild_columns(self, rows: list[list[Text]]) -> None:
        """Size each column to its widest cell.

        This screen solved it first; the helper now lives in `widgets` because three other
        panes had the same fixed widths and each was truncating something real.
        """
        size_columns(self.query_one("#envs", DataTable), self.HEADERS, rows)

    def reload(self) -> None:
        # Rebuilding the columns clears the table, which resets the cursor to row 0. Without
        # restoring it, pressing `s` or `t` silently moved the selection back to the top —
        # so the next Enter connected to the wrong environment.
        table = self.query_one("#envs", DataTable)
        keep = self._envs[table.cursor_row].name if getattr(self, "_envs", None) and (
            0 <= table.cursor_row < len(self._envs)
        ) else None

        cfg = config.load()
        self.cfg = cfg
        self._envs = list(cfg.environments.values())

        # Which environment this session is actually talking to, as opposed to which one is
        # merely the saved default. In the environment manager that distinction is the
        # whole point, so it gets its own marker rather than sharing one.
        # Not `env_of`, which always answers something because it is a dict key: the
        # legend below reads `connected is None` to say "not connected", and this pane is
        # the one place where having no session at all is the state worth drawing.
        connected = getattr(getattr(self.app.session, "env", None), "name", None)
        # Every environment with a live session, which is a superset of the active one.
        in_tree = set(getattr(self.app, "sessions", {}) or {})

        rows: list[list[Text]] = []
        for env in self._envs:
            if env.name == connected:
                marker = Text(f"{theme.ON} ", style=theme.GREEN)
            elif cfg.default_env == env.name:
                marker = Text(f"{theme.CURSOR} ", style=theme.AMBER)
            else:
                marker = Text("  ")
            rows.append(
                [
                    marker,
                    # Amber, like the ENV column and `env list`: one colour for one
                    # kind of thing. Bold is what says *this is the one you are on*.
                    Text(env.name, style=f"bold {theme.ENV}" if env.name == connected
                         else theme.ENV),
                    Text(env.host if env.port == 443 else f"{env.host}:{env.port}"),
                    Text(env.user),
                    Text("skip" if env.insecure else "verify",
                         style=theme.ORANGE if env.insecure else theme.GREEN),
                    Text(env.api_version or theme.DASH),
                    # Muted whether or not it answered: an age is context for the row
                    # beside it, not a verdict, and it is muted in every other table in
                    # this app. The TLS column two cells left is what carries a colour.
                    Text(_ago(env.last_ok), style=theme.AGE),
                    # A glyph and a word, never a colour on its own — the same rule the
                    # TLS column and the toggles follow.
                    Text(f"{theme.OK} yes", style=theme.GREEN) if env.name in in_tree
                    else Text(f"{theme.DASH} no", style=theme.MUTED),
                ]
            )

        self._rebuild_columns(rows)
        table = self.query_one("#envs", DataTable)
        for env, cells in zip(self._envs, rows, strict=True):
            table.add_row(*cells, key=env.name)

        if keep is not None:
            for index, env in enumerate(self._envs):
                if env.name == keep:
                    table.move_cursor(row=index)
                    break

        legend = Text("  ")
        legend.append(theme.ON, style=theme.GREEN)
        legend.append(" active    ", style=theme.MUTED)
        legend.append(theme.CURSOR, style=theme.AMBER)
        legend.append(" saved default", style=theme.MUTED)
        if in_tree:
            legend.append(f"    {len(in_tree)} in the explorer tree", style=theme.MUTED)
            legend.append("   [c connects another]", style=theme.MUTED)
        if connected is None:
            legend = Text("  not connected   [enter to connect to an environment]", style=theme.ORANGE)
        self.query_one("#envlegend", Static).update(legend)
        self._show()

    def _current(self) -> config.Environment | None:
        table = self.query_one("#envs", DataTable)
        if not self._envs or not 0 <= table.cursor_row < len(self._envs):
            return None
        return self._envs[table.cursor_row]

    def on_data_table_row_highlighted(self, _event) -> None:
        self._show()
        self._refresh_hints()

    def on_click(self, event) -> None:
        if event.chain >= 2:
            event.stop()
            self.action_connect()

    def on_data_table_row_selected(self, _event) -> None:
        """Enter on a row.

        The screen-level ``enter`` binding never fires: the DataTable has focus and its own
        binding wins, turning the keypress into a RowSelected message instead. Handling that
        message is what actually makes Enter work.
        """
        self.action_connect()

    def _show(self, extra: Text | None = None) -> None:
        """Repaint the detail pane.

        When probe output is supplied it *replaces* the field list rather than being
        appended: appended output lands below the fold, so pressing ``t`` would look like
        it did nothing at all.
        """
        body = self.query_one("#envbody", Static)
        env = self._current()
        if extra is not None:
            head = Text(f" {env.name if env else ''}\n", style=f"bold {theme.ENV}")
            head.append_text(extra)
            body.update(head)
            return
        if env is None:
            hint = Text("\n no environments yet\n\n", style=theme.MUTED)
            hint.append(" a", style=theme.AMBER)
            hint.append(" to add one\n", style=theme.MUTED)
            body.update(hint)
            return

        out = Text()
        for label, value in (
            ("host", env.host),
            ("port", str(env.port)),
            ("user", env.user),
            ("tls", "verification skipped" if env.insecure else "verified"),
            ("datacenter", env.datacenter or "auto"),
            ("sync", env.sync_method),
            ("version", env.api_version or theme.DASH),
            ("last ok", _ago(env.last_ok)),
            ("default", "yes" if self.cfg.default_env == env.name else "no"),
        ):
            out.append(f" {label:<12}", style=theme.MUTED)
            out.append(f"{value}\n", style=theme.AGE if label == "last ok" else theme.INK)

        # Only for the environment we are actually connected to: `about` is read off a live
        # session, and the other rows in this table are saved facts about environments that
        # may not have been reached in a week.
        update = self._update_for(env)
        if update is not None:
            out.append(f" {'update':<12}", style=theme.MUTED)
            out.append(f"{theme.UP} {update.latest.name}  build {update.latest.build}\n",
                       style=theme.UPDATE)
        body.update(out)

    def _update_for(self, env: config.Environment):
        """A newer vCenter on this one's own release line, if this is the live session."""
        from .. import lifecycle

        session = self.app.session
        if session is None or session.env.name != env.name:
            return None
        return lifecycle.for_session(lifecycle.cached("vcenter"), session)

    # ── actions ──────────────────────────────────────────────────────────────
    def apply_settings(self) -> None:
        self.reload()

    def action_add(self) -> None:
        self.app.push_screen(EnvFormScreen(), self._save)

    def action_edit(self) -> None:
        env = self._current()
        if env:
            self.app.push_screen(EnvFormScreen(env), self._save)

    def _save(self, result) -> None:
        if not result:
            return
        env, make_default, original_name = result
        # Refuse a rename (or add) onto a name another environment already holds, before the
        # probe, rather than silently overwriting it.
        if env.name != original_name and env.name in config.load().environments:
            self.notify(f"an environment named {env.name} already exists", severity="error")
            return
        # Always test before saving: there is no way to store an environment that has
        # never worked, on either surface.
        self._probe(env, save=True, make_default=make_default, original_name=original_name)

    def action_test(self) -> None:
        env = self._current()
        if env:
            self._probe(env, save=False, make_default=False)

    # Deliberately not `@guarded`, unlike every other worker that touches vCenter. The
    # guard hides a dropped connection and tries again; in this pane the connection *is*
    # the subject — "cannot reach vcsa.lab" is the answer somebody opened the form to get,
    # and retrying it silently before showing a toast would be the pane failing to do its
    # one job. Named here because an audit read the missing decorator as an oversight.
    @work(thread=True, exclusive=True, group="probe")
    def _probe(self, env: config.Environment, *, save: bool, make_default: bool,
               original_name: str | None = None) -> None:
        lines = Text()
        # `t` on a stored row, or the form over one: the password may be the sealed token,
        # which is not a password and would fail the login step as one. Open it first, or
        # say why it cannot be opened here — a full-screen app has nowhere to ask.
        try:
            env = config.unsealed(env, config.load(), prompt=False)
        except Exception as exc:  # noqa: BLE001 - the reason belongs in the pane
            message = getattr(exc, "message", None) or str(exc)
            lines.append(f" {theme.FAIL} {message}\n", style=theme.RED)
            if getattr(exc, "hint", None):
                lines.append(f" {exc.hint}\n", style=theme.MUTED)
            self.app.call_from_thread(self._show, lines)
            return
        ok = True
        for step in probe.probe(env):
            probe_step(lines, step)
            ok = ok and step.ok is not False
            self.app.call_from_thread(self._show, lines.copy())

        if not ok:
            lines.append("\n not saved — the test did not pass\n", style=theme.RED)
            self.app.call_from_thread(self._show, lines)
            return

        if not save:
            return

        env.last_ok = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
        cfg = config.load()
        # Seal the password if a passphrase is set — but only when it can be done without a
        # prompt (a full-screen app has no clean way to ask); otherwise refuse rather than
        # quietly store it in the clear.
        if not config.passphrase_ready(cfg):
            lines.append("\n not saved — this config is passphrase-protected\n", style=theme.RED)
            lines.append(" set ZCLI_VSPHERE_PASSPHRASE, or add it from the CLI\n", style=theme.MUTED)
            self.app.call_from_thread(self._show, lines)
            return
        # Sealed for the store, clear for the connection below: `connect` refuses a sealed
        # token by name, and the first-run connect would have handed it one.
        plain = env.password
        env.password = config.seal_password(env.password, cfg)
        config.put_environment(cfg, env, original_name=original_name, make_default=make_default)
        config.save(cfg)
        env = env.model_copy(update={"password": plain})

        first_run = self.app.session is None
        lines.append(f"\n {theme.OK} saved\n", style=theme.GREEN)
        # reload() repaints the detail pane, so hand the probe output back to it —
        # otherwise the result you just watched scroll past disappears on save.
        self.app.call_from_thread(self._reload_keeping, lines)
        self.app.call_from_thread(self.notify, f"saved {env.name}")

        # On a first run, connecting is obviously what you want next: you have just
        # proved the environment works and there is nothing else to look at.
        if first_run:
            session = connect(env)
            self.app.call_from_thread(self.use_session, session)

    def _reload_keeping(self, lines: Text) -> None:
        self.reload()
        self._show(lines)

    def action_make_default(self) -> None:
        env = self._current()
        if not env:
            return
        cfg = config.load()
        cfg.default_env = env.name
        config.save(cfg)
        self.reload()
        self.notify(f"{env.name} is now the default")

    def action_delete(self) -> None:
        env = self._current()
        if not env:
            return
        self.app.push_screen(
            ConfirmScreen(f"Remove environment {env.name}?", config.FORGET_ENV_CONSEQUENCE),
            lambda yes: self._delete(env, yes),
        )

    def _delete(self, env: config.Environment, confirmed: bool | None) -> None:
        if not confirmed:
            return
        cfg = config.load()
        cfg.environments.pop(env.name, None)
        if cfg.default_env == env.name:
            cfg.default_env = next(iter(cfg.environments), None)
        config.save(cfg)
        self.reload()
        self.notify(f"removed {env.name}")

    def action_connect(self) -> None:
        env = self._current()
        if env is None:
            return
        self._show(Text(f" connecting to {env.name} …\n", style=theme.MUTED))
        self._connect(env)

    @work(thread=True, exclusive=True, group="connect")
    def _connect(self, env: config.Environment) -> None:
        try:
            # Off the stored row, so the password may be sealed: open it first, and refuse
            # with the reason when it cannot be — a full-screen app has nowhere to ask.
            session = connect(config.unsealed(env, config.load(), prompt=False))
        except Exception as exc:  # noqa: BLE001 - surfaced in the pane, not a crash
            message = getattr(exc, "message", None) or str(exc)
            self.app.call_from_thread(
                self._show, Text(f" {theme.FAIL} {message}\n", style=theme.RED)
            )
            return
        self.app.call_from_thread(self.use_session, session)

    def action_toggle_connect(self) -> None:
        """`c`. Add this vCenter to the tree, or drop it.

        Not Enter: Enter *switches* to an environment and takes you to its explorer, which
        is a different intent. Connecting three environments and then going to look at the
        tree should not have moved the active session three times on the way.
        """
        env = self._current()
        if env is None:
            return
        if env.name in getattr(self.app, "sessions", {}):
            active = env_of(self.app.session)
            if env.name == active:
                self._show(Text(f"\n {env.name} is the active environment — Enter another "
                                f"first\n", style=theme.ORANGE))
                return
            self.app.disconnect_env(env.name)
            self.reload()
            self.notify(f"{env.name} dropped from the tree")
            return
        self._show(Text(f"\n connecting to {env.name} …\n", style=theme.MUTED))
        self._connect_into_tree(env)

    @work(thread=True, exclusive=True, group="connect-tree")
    def _connect_into_tree(self, env: config.Environment) -> None:
        try:
            self.app.connect_env(env)
        except Exception as exc:  # noqa: BLE001 - surfaced in the pane, not a crash
            message = getattr(exc, "message", None) or str(exc)
            self.app.call_from_thread(
                self._show, Text(f"\n {theme.FAIL} {message}\n", style=theme.RED))
            return
        self.app.call_from_thread(self._connected, env.name)

    def _connected(self, name: str) -> None:
        self.reload()
        count = len(self.app.sessions)
        self.notify(f"{name} connected · {count} in the tree")

    def use_session(self, session) -> None:
        from .app import ExplorerScreen

        self.app.session = session
        # Enter connects *and* switches, so the environment joins the tree either way —
        # otherwise the vCenter you are actively looking at is the one missing from it.
        self.app.sessions.setdefault(env_of(session), session)
        self.app.switch_screen(ExplorerScreen())

    def action_leave(self) -> None:
        # Nowhere to go back to until something is connected.
        if self.app.session is None:
            return
        from .app import ExplorerScreen

        self.app.switch_screen(ExplorerScreen())


def _ago(stamp: str | None) -> str:
    """When this environment last answered. The formatting is shared with the two cache
    displays — four copies of it existed, with three different sets of thresholds."""
    if not stamp:
        return "never"
    then = dt.datetime.fromisoformat(stamp)
    return ago((dt.datetime.now(dt.UTC) - then).total_seconds())
