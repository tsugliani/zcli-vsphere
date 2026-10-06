"""Mounting an NFS datastore on more hosts, and adding a new one.

Two panes over one operation, because the two questions are different shapes. *This share,
on those hosts* is a list of the hosts that do not have it — nothing to describe, because
the datastore already knows what it is. *A new share* has to be described first, and a
description with five parts and a per-host choice at the end is a wizard or it is a form
nobody fills in correctly.

Both end the same way: a line per host, a spinner while it is trying, and a tick or the
host's own words. A mount is a synchronous call that takes a few seconds and can fail per
host for reasons that have nothing to do with each other — one host's firewall, another's
missing export — so the result is per host and stays on screen.

There is no unmount here. See `zcli_vsphere.mounts` for why.
"""

from __future__ import annotations

from contextlib import suppress

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Static

from .. import mounts, theme
from ..errors import fault_text
from .resilient import guarded
from .widgets import (
    SPIN_INTERVAL,
    PaneBar,
    Toggle,
    keep_cursor_in_view,
    pane_hints,
    pane_title,
    spinner_frame,
)

# The wizard's steps, in the order they are asked. The recap is a step of its own because
# a mount that lands on four hosts is worth reading back before it starts.
STEPS = ("protocol", "share", "hosts", "adapters", "recap")


def _tick(state: str) -> Text:
    """The mark in front of a host's line: waiting, trying, done, failed.

    The colours are the palette's own hexes rather than Rich style *names*: Rich resolves
    a name through a theme and Textual's console has none, so `style="ok"` raises
    `MissingStyle` the moment the widget draws — which is a crash on the frame the first
    host lands, in a pane nobody had drawn yet.
    """
    if state == "ok":
        return Text(f"{theme.OK} ", style=theme.GREEN)
    if state == "failed":
        return Text(f"{theme.FAIL} ", style=theme.RED)
    if state == "busy":
        # The app's spinner, not one of this pane's own: it used to keep a ten-frame
        # braille string turning at 1/10 beside the shared one at 1/12, and two marks a
        # few frames apart on one screen read as two different kinds of waiting.
        return spinner_frame(theme.AMBER) + Text(" ")
    return Text("  ")


class Results(Static):
    """A line per host, updated as each one lands.

    Its own widget because it is the same thing on both panes, and because the spinner has
    to tick on a timer that stops the moment the last host answers — a timer left running
    is a screen that never goes idle, which the test suite discovers by hanging.
    """

    def __init__(self, **kw):
        super().__init__(**kw)
        self.rows: list[dict] = []
        self.share_name = ""
        # What this pane is doing, in the two tenses the lines need. The removal pane
        # reported "mounted" against every host it had just unmounted from — the same
        # widget on both panes, with one pane's word baked into it.
        self.verb, self.doing = "mounted", "Mounting"
        self._timer = None

    def begin(self, share_name: str, hosts: list[str], *,
              verb: str = "mounted", doing: str = "Mounting") -> None:
        self.share_name = share_name
        self.verb, self.doing = verb, doing
        self.rows = [{"host": name, "state": "busy", "detail": ""} for name in hosts]
        self._paint()
        if self._timer is None:
            self._timer = self.set_interval(SPIN_INTERVAL, self._spin)

    def landed(self, outcome) -> None:
        for row in self.rows:
            if row["host"] == outcome.host:
                row["state"] = "ok" if outcome.ok else "failed"
                row["detail"] = outcome.detail
        if all(row["state"] != "busy" for row in self.rows):
            self._stop()
        self._paint()

    def _stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None

    def on_unmount(self) -> None:
        self._stop()

    def _spin(self) -> None:
        # The frame comes from the clock inside `spinner_frame`; this only has to repaint.
        self._paint()

    def _paint(self) -> None:
        if not self.rows:
            self.update(Text(""))
            return
        width = max(len(row["host"]) for row in self.rows)
        out = Text()
        for row in self.rows:
            out.append_text(_tick(row["state"]))
            out.append(f"{row['host']:<{width + 2}}", style=theme.INK)
            if row["state"] == "busy":
                out.append(f'{self.doing} datastore "{self.share_name}" …',
                           style=theme.MUTED)
            elif row["state"] == "ok":
                out.append(row["detail"] or self.verb, style=theme.GREEN)
            else:
                # The host's own words. This is the whole reason to run it here rather
                # than in the client, where the same failure is a red banner and a task id.
                out.append(row["detail"] or "failed", style=theme.RED)
            out.append("\n")
        self.update(out)


class MountScreen(ModalScreen[None]):
    """`This datastore, on the hosts that do not have it.`

    The list is the hosts *missing* it, because a list of every host with the mounted ones
    ticked reads as a thing you could untick — and unticking would mean unmount, which
    this tool does not do.
    """

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("up", "up", "up", show=False),
        Binding("down", "down", "down", show=False),
        Binding("space", "toggle", "select", show=False),
        # `ctrl+a` for select-all, the spelling the template manager already uses — `a`
        # adds an environment and adds a template, and a key that adds on two screens and
        # selects everything on a third is the drift the keymap rules exist to stop.
        Binding("ctrl+a", "all", "all", show=False),
        Binding("enter", "mount", "mount", show=False),
    ]

    def __init__(self, session, row: dict):
        super().__init__()
        self.session = session
        self.row = row
        self.share: mounts.Share | None = None
        self.hosts: list[dict] = []
        self.chosen: set[str] = set()
        self.cursor = 0
        self._mounting = False
        self._problem = ""

    def compose(self) -> ComposeResult:
        with Vertical(id="mount", classes="pane-modal"):
            yield PaneBar(pane_title(f"Mount on other hosts · {self.row.get('name', '?')}"),
                          id="mount-title", classes="pane-title")
            # Not focusable: once the host list overflowed, the focused scroller took the
            # arrows before the screen's cursor bindings did — the bug `settings.py`
            # describes, on the one pane where the arrows pick what gets mounted.
            body = VerticalScroll(id="mount-body", classes="pane-body")
            body.can_focus = False
            with body:
                yield Static(id="mount-share")
                yield Static(id="mount-hosts")
                yield Results(id="mount-results")
            yield PaneBar(id="mount-hints", classes="pane-hints")

    def on_mount(self) -> None:
        try:
            self.share = mounts.share_of(self.row["obj"])
            self.hosts = mounts.hosts_without(self.session, self.row["obj"])
        except Exception as exc:  # noqa: BLE001 - a pane that cannot load says why
            self._problem = fault_text(exc)
        self._paint()

    # ── moving about ─────────────────────────────────────────────────────────

    def action_up(self) -> None:
        self.cursor = max(0, self.cursor - 1)
        self._paint()

    def action_down(self) -> None:
        self.cursor = min(max(0, len(self.hosts) - 1), self.cursor + 1)
        self._paint()

    def action_toggle(self) -> None:
        if not self.hosts or self._mounting:
            return
        moref = self.hosts[self.cursor].get("moref", "")
        self.chosen.symmetric_difference_update({moref})
        self._paint()

    def action_all(self) -> None:
        if self._mounting:
            return
        every = {row.get("moref", "") for row in self.hosts}
        self.chosen = set() if self.chosen == every else every
        self._paint()

    def action_close(self) -> None:
        if self._mounting:
            self.notify("mounting — the pane closes when every host has answered")
            return
        self.dismiss(None)

    # ── doing it ─────────────────────────────────────────────────────────────

    def action_mount(self) -> None:
        if self._mounting or not self.share:
            return
        targets = [row for row in self.hosts if row.get("moref", "") in self.chosen]
        if not targets:
            self.notify("nothing selected — space picks a host, ^A picks all of them")
            return
        self._mounting = True
        self.query_one("#mount-results", Results).begin(
            self.share.name, [row.get("name", "?") for row in targets])
        self._paint()
        self._run(mounts.Plan(share=self.share, hosts=targets))

    @work(thread=True)
    @guarded
    def _run(self, plan: mounts.Plan) -> None:
        def landed(outcome) -> None:
            self.app.call_from_thread(
                self.query_one("#mount-results", Results).landed, outcome)

        mounts.mount(plan, report=landed)
        self.app.call_from_thread(self._done)

    def _done(self) -> None:
        self._mounting = False
        self._paint()
        # The datastore's own page is showing a host list that just changed.
        self.session.invalidate("ds")
        self.session.invalidate("h")

    # ── drawing ──────────────────────────────────────────────────────────────

    def _paint(self) -> None:
        share = self.query_one("#mount-share", Static)
        if self._problem:
            share.update(Text(f"\n {self._problem}\n", style=theme.RED))
        elif self.share:
            out = Text("\n")
            out.append(" server    ", style=theme.MUTED)
            out.append(f"{self.share.server}:{self.share.folder}\n", style=theme.INK)
            out.append(" protocol  ", style=theme.MUTED)
            out.append(self.share.protocol, style=theme.PROTOCOL)
            out.append("   access  ", style=theme.MUTED)
            out.append("read-only" if self.share.read_only else "read-write",
                       style=theme.INK)
            out.append("\n")
            share.update(out)

        hosts = self.query_one("#mount-hosts", Static)
        if not self.hosts:
            hosts.update(Text("\n every host in this vCenter already has it\n",
                              style=theme.GREEN))
        else:
            out = Text("\n")
            for index, row in enumerate(self.hosts):
                here = index == self.cursor and not self._mounting
                out.append(f" {theme.CURSOR if here else ' '} ",
                           style=theme.AMBER)
                picked = row.get("moref", "") in self.chosen
                out.append(f"[{theme.CHECK}] " if picked else "[ ] ",
                           style=theme.AMBER if picked else theme.MUTED)
                out.append(row.get("name", "?"),
                           style=theme.INK if picked or here else theme.MUTED)
                out.append("\n")
            hosts.update(out)
            keep_cursor_in_view(self.query_one("#mount-body"), out)

        self.query_one("#mount-hints", PaneBar).update(
            pane_hints(("", "mounting…")) if self._mounting else
            pane_hints(("↑↓", "host"), ("space", "select"), ("^A", "all"),
                       ("⏎", "mount"), ("q/esc", "close")))


class RemoveScreen(ModalScreen[None]):
    """`This datastore, off the hosts that have it.`

    The mirror of `MountScreen`, deliberately down to the layout: the same title bar, the
    same host list with the same keys, the same line-per-host result. It is the same
    operation read backwards and a reader who has used one should not have to learn a
    second pane to use the other.

    What differs is what it refuses. `mounts.removable` runs when the pane opens and again
    before anything is asked of a host — a pane that checked when it opened is a pane that
    checked before somebody went to lunch — and the confirmation names the datastore and
    every host, because the way back is remounting the share by hand.
    """

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("up", "up", "up", show=False),
        Binding("down", "down", "down", show=False),
        Binding("space", "toggle", "select", show=False),
        Binding("ctrl+a", "all", "all", show=False),
        Binding("enter", "remove", "remove", show=False),
    ]

    def __init__(self, session, row: dict):
        super().__init__()
        self.session = session
        self.row = row
        self.share: mounts.Share | None = None
        self.hosts: list[dict] = []
        self.chosen: set[str] = set()
        self.cursor = 0
        self._removing = False
        self._problem = ""

    def compose(self) -> ComposeResult:
        with Vertical(id="remove", classes="pane-modal"):
            yield PaneBar(pane_title(f"Remove from hosts · {self.row.get('name', '?')}"),
                          id="remove-title", classes="pane-title")
            body = VerticalScroll(id="remove-body", classes="pane-body")
            body.can_focus = False
            with body:
                yield Static(id="remove-share")
                yield Static(id="remove-hosts")
                yield Results(id="remove-results")
            yield PaneBar(id="remove-hints", classes="pane-hints")

    def on_mount(self) -> None:
        try:
            mounts.removable(self.row["obj"])
            self.share = mounts.share_of(self.row["obj"])
            self.hosts = mounts.hosts_with(self.session, self.row["obj"])
        except Exception as exc:  # noqa: BLE001 - a pane that cannot offer this says why
            self._problem = fault_text(exc)
        self._paint()

    # ── moving about ─────────────────────────────────────────────────────────

    def action_up(self) -> None:
        self.cursor = max(0, self.cursor - 1)
        self._paint()

    def action_down(self) -> None:
        self.cursor = min(max(0, len(self.hosts) - 1), self.cursor + 1)
        self._paint()

    def action_toggle(self) -> None:
        if not self.hosts or self._removing or self._problem:
            return
        moref = self.hosts[self.cursor].get("moref", "")
        self.chosen.symmetric_difference_update({moref})
        self._paint()

    def action_all(self) -> None:
        if self._removing or self._problem:
            return
        every = {row.get("moref", "") for row in self.hosts}
        self.chosen = set() if self.chosen == every else every
        self._paint()

    def action_close(self) -> None:
        if self._removing:
            self.notify("removing — the pane closes when every host has answered")
            return
        self.dismiss(None)

    # ── doing it ─────────────────────────────────────────────────────────────

    def action_remove(self) -> None:
        if self._removing or self._problem or not self.share:
            return
        targets = [row for row in self.hosts if row.get("moref", "") in self.chosen]
        if not targets:
            self.notify("nothing selected — space picks a host, ^A picks all of them")
            return

        from .detail import ConfirmActionScreen

        name = self.share.name
        where = ", ".join(row.get("name", "?") for row in targets)
        self.app.push_screen(
            ConfirmActionScreen(
                f"remove {name} from {len(targets)} host(s)",
                mounts.REMOVE_CONSEQUENCE,
                [("datastore", name),
                 ("server", f"{self.share.server}:{self.share.folder}"),
                 ("hosts", where)],
                # Not destructive in the sense `destroy` is — no data goes — but it is
                # one-way from here, and the pane that asks should not be waved through
                # with the same eye movement as the one for `restart guest`.
                destructive=True,
            ),
            lambda go: self._begin(targets) if go else None,
        )

    def _begin(self, targets: list[dict]) -> None:
        self._removing = True
        self.query_one("#remove-results", Results).begin(
            self.share.name if self.share else "?",
            [row.get("name", "?") for row in targets],
            verb="removed", doing="Removing")
        self._paint()
        self._run(targets)

    @work(thread=True)
    @guarded
    def _run(self, targets: list[dict]) -> None:
        def landed(outcome) -> None:
            self.app.call_from_thread(
                self.query_one("#remove-results", Results).landed, outcome)

        mounts.remove(self.row["obj"], targets, report=landed)
        self.app.call_from_thread(self._done)

    def _done(self) -> None:
        self._removing = False
        self._paint()
        # The datastore's own page is showing a host list that just changed.
        self.session.invalidate("ds")
        self.session.invalidate("h")

    # ── drawing ──────────────────────────────────────────────────────────────

    def _paint(self) -> None:
        share = self.query_one("#remove-share", Static)
        if self._problem:
            share.update(Text(f"\n {self._problem}\n", style=theme.RED))
        elif self.share:
            out = Text("\n")
            out.append(" server    ", style=theme.MUTED)
            out.append(f"{self.share.server}:{self.share.folder}\n", style=theme.INK)
            out.append(" protocol  ", style=theme.MUTED)
            out.append(self.share.protocol, style=theme.PROTOCOL)
            out.append("   access  ", style=theme.MUTED)
            out.append("read-only" if self.share.read_only else "read-write",
                       style=theme.INK)
            out.append("\n")
            share.update(out)

        hosts = self.query_one("#remove-hosts", Static)
        if self._problem:
            hosts.update(Text(""))
        elif not self.hosts:
            hosts.update(Text("\n no host in this vCenter has it\n", style=theme.MUTED))
        else:
            out = Text("\n")
            for index, row in enumerate(self.hosts):
                here = index == self.cursor and not self._removing
                out.append(f" {theme.CURSOR if here else ' '} ", style=theme.AMBER)
                picked = row.get("moref", "") in self.chosen
                out.append(f"[{theme.CHECK}] " if picked else "[ ] ",
                           style=theme.AMBER if picked else theme.MUTED)
                out.append(row.get("name", "?"),
                           style=theme.INK if picked or here else theme.MUTED)
                out.append("\n")
            hosts.update(out)
            keep_cursor_in_view(self.query_one("#remove-body"), out)

        self.query_one("#remove-hints", PaneBar).update(
            pane_hints(("", "removing…")) if self._removing else
            pane_hints(("↑↓", "host"), ("space", "select"), ("^A", "all"),
                       ("⏎", "remove"), ("q/esc", "close")))


def step_bar(step: int) -> Text:
    """Which step this is, drawn like the wizard the operator has already met.

    The same bar the cross-vCenter vMotion wizard draws, for the same reason: a wizard
    that does not say how many steps are left is a wizard people abandon on step two.
    """
    out = Text("  ")
    for index, name in enumerate(STEPS):
        done, here = index < step, index == step
        out.append(f"{index + 1} ", style=theme.AMBER if here else
                   (theme.GREEN if done else theme.MUTED))
        out.append(name, style=f"bold {theme.INK}" if here else theme.MUTED)
        if index < len(STEPS) - 1:
            out.append("  ›  ", style=theme.LINE)
    return out


class AddDatastoreWizard(ModalScreen[None]):
    """Describe an NFS share, pick the hosts, pick the adapters, read it back, mount it.

    Five steps because there are five decisions and they depend on each other: the protocol
    decides which fields matter, the fields decide what is being mounted, the hosts decide
    whose adapters are being asked about, and the recap is the last chance to notice that
    the folder has a typo in it — which is the failure this pane exists to make cheap,
    since the alternative is four hosts reporting *the NFS server denied the mount request*
    and no clue which of the two spellings was wrong.
    """

    # Nothing is focused when the wizard opens. Textual focuses the first focusable
    # widget by default, which here is a text field belonging to step 2 — hidden, holding
    # focus, and eating the space bar that step 1's radio buttons are answered with.
    AUTO_FOCUS = None

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        # The arrows walk the steps, and they need `priority` for the same reason the
        # xvMotion wizard's do: the body is a `VerticalScroll`, which binds them for
        # horizontal scrolling and would swallow them silently.
        Binding("right", "forward", "next step", show=False, priority=True),
        Binding("left", "back", "previous step", show=False, priority=True),
        # `>`/`<` too, as the cross-vCenter wizard offers: a wizard whose body is a
        # scroller cannot always give the arrows away, and one of the two had the pair.
        Binding("greater_than_sign", "forward", "next step", show=False),
        Binding("less_than_sign", "back", "previous step", show=False),
        Binding("up", "up", "up", show=False),
        Binding("down", "down", "down", show=False),
        Binding("space", "toggle", "select", show=False),
        Binding("tab", "next_tab", "switch tab", show=False),
        Binding("enter", "advance", "next", show=False),
    ]

    def __init__(self, session, row: dict | None = None):
        super().__init__()
        self.session = session
        self.row = row or {}
        self.step = 0
        self.nfs41 = False
        self.hosts: list[dict] = []
        self.chosen: set[str] = set()
        self.cursor = 0
        self.per_host_tab = False
        self.all_hosts_vmknic = ""
        self.per_host: dict[str, str] = {}
        self._mounting = False
        self._done = False

    # ── layout ───────────────────────────────────────────────────────────────

    FIELDS = (("nfs-name", "Name", "NFS-02"),
              ("nfs-server", "Server", "zcore.cloud.zpod.io"),
              ("nfs-folder", "Folder", "/FILER/STORAGE01/NFS-02"))

    # Every row on the fields step, in the order `↑↓` and tab walk them. The three text
    # fields and the two toggles are one list, because to an operator they are one step
    # with five rows — and a step where the arrows stop working halfway down is a step
    # where the last two rows look broken.
    ROWS = ("nfs-name", "nfs-server", "nfs-folder", "nfs-bind", "nfs-readonly")

    def compose(self) -> ComposeResult:
        with Vertical(id="add-ds", classes="pane-modal"):
            yield PaneBar(pane_title("Add an NFS datastore"), id="add-ds-title",
                          classes="pane-title")
            yield Static(step_bar(0), id="add-ds-steps")
            # `can_focus=False` on the body: a `VerticalScroll` binds space, the arrows
            # and page keys for scrolling, and a focused widget is asked before the screen
            # — so the wizard's own keys were being eaten by the box they were drawn in,
            # silently, which is the worst way for a key not to work.
            with VerticalScroll(id="add-ds-body", classes="pane-body", can_focus=False):
                yield Static(id="add-ds-content")
                for field_id, label, placeholder in self.FIELDS:
                    yield Static(label, id=f"{field_id}-label", classes="add-ds-field")
                    yield Input(placeholder=placeholder, id=field_id,
                                classes="add-ds-field")
                # Real widgets rather than drawn boxes, for the one step that has text
                # fields on it: an `Input` consumes space to type it, so a box drawn by
                # this screen could not be toggled while a field held focus. `↑↓` and tab
                # move between the five rows, and space toggles the row that has focus —
                # which the widget does by itself.
                #
                # This app's `Toggle`, never the framework's checkbox: the step before
                # this one draws `[x]` against every host, and two steps of one wizard
                # showing two kinds of box is the whole complaint.
                yield Toggle("Bind to a VMkernel adapter", id="nfs-bind",
                             classes="add-ds-field")
                yield Toggle("Mount NFS as read-only", id="nfs-readonly",
                             classes="add-ds-field")
                yield Results(id="add-ds-results")
            yield PaneBar(id="add-ds-hints", classes="pane-hints")

    def on_mount(self) -> None:
        from .. import inventory

        try:
            self.hosts = inventory.rows_for(self.session, "h")
        except Exception:  # noqa: BLE001 - an empty list is drawn as "no hosts"
            self.hosts = []
        self._paint()

    # ── what has been described so far ───────────────────────────────────────

    @property
    def bind_vmknic(self) -> bool:
        return self._checked("nfs-bind")

    @property
    def read_only(self) -> bool:
        return self._checked("nfs-readonly")

    def _checked(self, field_id: str) -> bool:
        try:
            return bool(self.query_one(f"#{field_id}", Toggle).value)
        except Exception:  # noqa: BLE001 - asked before the pane finished mounting
            return False

    def _value(self, field_id: str) -> str:
        try:
            return self.query_one(f"#{field_id}", Input).value.strip()
        except Exception:  # noqa: BLE001 - asked before the pane finished mounting
            return ""

    @property
    def share(self) -> mounts.Share:
        return mounts.Share(
            name=self._value("nfs-name"),
            server=self._value("nfs-server"),
            folder=self._value("nfs-folder"),
            nfs41=self.nfs41,
            read_only=self.read_only,
            vmknic=self.all_hosts_vmknic if (self.bind_vmknic and not self.per_host_tab)
            else "",
        )

    @property
    def targets(self) -> list[dict]:
        return [row for row in self.hosts if row.get("moref", "") in self.chosen]

    def _adapters(self) -> list[str]:
        """Every adapter name on the chosen hosts, in the order ESXi lists them.

        The union rather than the intersection: a host missing the adapter the others have
        is exactly what the per-host tab is for, and hiding the name would hide the
        problem.
        """
        found: list[str] = []
        for row in self.targets:
            for name in mounts.vmknics(row.get("obj")):
                if name not in found:
                    found.append(name)
        return found

    def _blocked(self) -> str:
        """Why this step cannot be left, or empty."""
        if self.step == 0 and self.nfs41:
            return "NFS 4.1 is not implemented"
        if self.step == 1:
            share = self.share
            missing = [label for (field_id, label, _placeholder) in self.FIELDS
                       if not self._value(field_id)]
            if missing:
                return f"{', '.join(missing).lower()} — every field is needed"
            if not share.folder.startswith("/"):
                return "the folder is a path on the server, starting with /"
        if self.step == 2 and not self.chosen:
            return "pick at least one host"
        if self.step == 3 and self.bind_vmknic:
            if self.per_host_tab:
                if len(self.per_host) < len(self.targets):
                    return "every host needs an adapter, or use the other tab"
            elif not self.all_hosts_vmknic:
                return "pick an adapter"
        return ""

    # ── moving about ─────────────────────────────────────────────────────────

    def _rows_here(self) -> list:
        if self.step == 0:
            return ["NFS 3", "NFS 4.1"]
        if self.step == 2:
            return self.hosts
        if self.step == 3:
            return self._adapters() if not self.per_host_tab else self.targets
        return []

    def action_up(self) -> None:
        if self.step == 1:
            self._move_field(-1)
            return
        self.cursor = max(0, self.cursor - 1)
        self._paint()

    def action_down(self) -> None:
        if self.step == 1:
            self._move_field(1)
            return
        self.cursor = min(max(0, len(self._rows_here()) - 1), self.cursor + 1)
        self._paint()

    def _move_field(self, delta: int) -> None:
        """`↑↓` on the fields step: the row above or below, focus and all.

        The arrows moved a cursor that step 2 draws and this step does not, and every move
        repainted — which pulled focus back to the name field. So the reflex that reaches
        a checkbox everywhere else in this wizard was also the one that made space stop
        working, silently, with a space typed into the name instead.
        """
        rows = [widget for widget in
                (self._widget(field_id) for field_id in self.ROWS) if widget is not None]
        if not rows:
            return
        here = next((index for index, widget in enumerate(rows) if widget.has_focus), 0)
        rows[min(len(rows) - 1, max(0, here + delta))].focus()

    def _widget(self, field_id: str):
        try:
            return self.query_one(f"#{field_id}")
        except Exception:  # noqa: BLE001 - asked before the pane finished mounting
            return None

    def action_next_tab(self) -> None:
        """Tab: the other tab on the step that has two, the next field everywhere else.

        Binding it on the screen took it away from the framework, which is what moves
        focus between the text fields — so the step with three fields and two checkboxes
        had one focusable widget and no way to reach the others.
        """
        if self.step != 3:
            self.focus_next()
            return
        self.per_host_tab = not self.per_host_tab
        self.cursor = 0
        self._paint()

    def action_toggle(self) -> None:
        if self._mounting:
            return
        if self.step == 1:
            # Belt and braces: the focused `Toggle` binds space itself and answers first.
            # This is the same key doing the same thing when focus has not landed on one —
            # after a repaint, say — rather than nothing at all.
            focused = next((widget for widget in
                            (self._widget(field_id) for field_id in self.ROWS)
                            if isinstance(widget, Toggle) and widget.has_focus), None)
            if focused is not None:
                focused.action_toggle_value()
            return
        rows = self._rows_here()
        if not rows:
            return
        if self.step == 0:
            self.nfs41 = self.cursor == 1
        elif self.step == 2:
            moref = self.hosts[self.cursor].get("moref", "")
            self.chosen.symmetric_difference_update({moref})
        elif self.step == 3:
            if self.per_host_tab:
                # Space walks this host's adapter to the next one: a dropdown per row on a
                # terminal is a picker per row, and one key that cycles is less machinery
                # for a list that is three items long.
                row = self.targets[self.cursor]
                names = mounts.vmknics(row.get("obj")) or self._adapters()
                if names:
                    now = self.per_host.get(row.get("moref", ""))
                    index = (names.index(now) + 1) if now in names else 0
                    self.per_host[row.get("moref", "")] = names[index % len(names)]
            else:
                self.all_hosts_vmknic = self._adapters()[self.cursor]
        self._paint()

    def action_forward(self) -> None:
        if self._mounting:
            return
        problem = self._blocked()
        if problem:
            self.notify(problem)
            return
        # The adapter step is skipped entirely when nothing is being bound: a step that
        # can only be walked past is a step that should not have been shown.
        step = self.step + 1
        if step == 3 and not self.bind_vmknic:
            step = 4
        self.step = min(len(STEPS) - 1, step)
        self.cursor = 0
        self._paint()

    def action_back(self) -> None:
        if self._mounting:
            return
        step = self.step - 1
        if step == 3 and not self.bind_vmknic:
            step = 2
        self.step = max(0, step)
        self.cursor = 0
        self._paint()

    def action_advance(self) -> None:
        """Enter: the next step, and on the last one, the mount itself."""
        if self.step < len(STEPS) - 1:
            self.action_forward()
            return
        self.action_finish()

    def action_close(self) -> None:
        if self._mounting:
            self.notify("mounting — the pane closes when every host has answered")
            return
        self.dismiss(None)

    # ── doing it ─────────────────────────────────────────────────────────────

    def action_finish(self) -> None:
        if self._mounting or self._done:
            return
        share, targets = self.share, self.targets
        if not targets:
            self.notify("no hosts selected")
            return
        self._mounting = True
        self.query_one("#add-ds-results", Results).begin(
            share.name, [row.get("name", "?") for row in targets])
        self._paint()
        self._run(mounts.Plan(
            share=share, hosts=targets,
            per_host=dict(self.per_host) if (self.bind_vmknic and self.per_host_tab)
            else {}))

    @work(thread=True)
    @guarded
    def _run(self, plan: mounts.Plan) -> None:
        def landed(outcome) -> None:
            self.app.call_from_thread(
                self.query_one("#add-ds-results", Results).landed, outcome)

        mounts.mount(plan, report=landed)
        self.app.call_from_thread(self._finished)

    def _finished(self) -> None:
        self._mounting = False
        self._done = True
        self.session.invalidate("ds")
        self.session.invalidate("h")
        self._paint()

    # ── drawing ──────────────────────────────────────────────────────────────

    def _hints(self) -> Text:
        # `q/esc` on the list steps, where both leave; `esc` alone on the field step, where
        # `q` is a letter typed into the field under the cursor (tui.md §zcli_panel_hints).
        if self._mounting:
            return pane_hints(("", "mounting…"))
        if self.step == len(STEPS) - 1:
            return pane_hints(("→←", "step"), ("⏎", "mount"), ("q/esc", "close"))
        if self.step == 3:
            return pane_hints(("→←", "step"), ("tab", "which tab"), ("↑↓", "row"),
                              ("space", "choose"), ("q/esc", "close"))
        if self.step == 1:
            return pane_hints(("→←", "step"), ("↑↓", "field"), ("space", "toggle"),
                              ("esc", "close"))
        return pane_hints(("→←", "step"), ("↑↓", "row"), ("space", "select"),
                          ("q/esc", "close"))

    def _picker(self, label: str, options: list[str], chosen: str) -> Text:
        out = Text(f"\n {label}\n", style=theme.MUTED)
        for index, name in enumerate(options):
            here = index == self.cursor
            out.append(f" {theme.CURSOR if here else ' '} ", style=theme.AMBER)
            picked = name == chosen
            out.append("(o) " if picked else "( ) ",
                       style=theme.AMBER if picked else theme.MUTED)
            out.append(name, style=theme.INK if picked or here else theme.MUTED)
            out.append("\n")
        return out

    def _focus_for_step(self) -> None:
        """Put focus where this step is answered — without taking it back mid-step.

        The fields step is the only one with focusable widgets on it, and it repaints for
        reasons that have nothing to do with focus. Focusing unconditionally meant every
        repaint returned the operator to the first field.
        """
        if self.step == 1:
            if any(widget.has_focus for widget in self.query(".add-ds-field")):
                return
            with suppress(Exception):
                self.query_one("#nfs-name", Input).focus()
            return
        with suppress(Exception):
            self.focus()

    def on_input_submitted(self, event) -> None:
        """Enter in a field means the next step, as it does everywhere else here."""
        event.stop()
        self.action_forward()

    def _paint(self) -> None:
        self.query_one("#add-ds-steps", Static).update(step_bar(self.step))
        self.query_one("#add-ds-hints", PaneBar).update(self._hints())
        for field in self.query(".add-ds-field"):
            here = self.step == 1
            field.display = here
            # Disabled as well as hidden: a hidden widget can still hold focus, and a text
            # field holding focus on the radio-button step swallows the space bar.
            field.disabled = not here
        self.call_after_refresh(self._focus_for_step)
        content = self.query_one("#add-ds-content", Static)

        if self.step == 0:
            out = Text("\n Which protocol does this share speak?\n", style=theme.MUTED)
            for index, (name, note) in enumerate((("NFS 3", ""),
                                                  ("NFS 4.1", "not implemented"))):
                here = index == self.cursor
                picked = (index == 1) == self.nfs41
                out.append(f" {theme.CURSOR if here else ' '} ", style=theme.AMBER)
                out.append("(o) " if picked else "( ) ",
                           style=theme.AMBER if picked else theme.MUTED)
                out.append(name, style=theme.INK if picked or here else theme.MUTED)
                if note:
                    out.append(f"   {note}", style=theme.ORANGE)
                out.append("\n")
            content.update(out)
            keep_cursor_in_view(self.query_one("#add-ds-body"), out)
        elif self.step == 1:
            content.update(Text("\n What is being mounted\n", style=theme.MUTED))
        elif self.step == 2:
            out = Text("\n Which hosts mount it\n", style=theme.MUTED)
            for index, row in enumerate(self.hosts):
                here = index == self.cursor
                picked = row.get("moref", "") in self.chosen
                out.append(f" {theme.CURSOR if here else ' '} ", style=theme.AMBER)
                out.append(f"[{theme.CHECK}] " if picked else "[ ] ",
                           style=theme.AMBER if picked else theme.MUTED)
                out.append(row.get("name", "?"),
                           style=theme.INK if picked or here else theme.MUTED)
                out.append("\n")
            content.update(out)
            keep_cursor_in_view(self.query_one("#add-ds-body"), out)
        elif self.step == 3:
            out = Text("\n ")
            for index, name in enumerate(("vmknics on all hosts", "vmknic per host")):
                on = (index == 1) == self.per_host_tab
                out.append(f" {name} ", style=f"bold {theme.MATCH}" if on
                           else theme.MUTED)
                out.append("  ")
            out.append("\n")
            if not self.per_host_tab:
                out.append_text(self._picker("the same adapter on every host",
                                             self._adapters(), self.all_hosts_vmknic))
            else:
                out.append("\n")
                width = max([len(row.get("name", "")) for row in self.targets] or [10])
                for index, row in enumerate(self.targets):
                    here = index == self.cursor
                    out.append(f" {theme.CURSOR if here else ' '} ", style=theme.AMBER)
                    out.append(f"{row.get('name', '?'):<{width + 2}}", style=theme.INK)
                    chosen = self.per_host.get(row.get("moref", ""), "")
                    out.append(chosen or "—",
                               style=theme.AMBER if chosen else theme.MUTED)
                    out.append("\n")
            content.update(out)
            keep_cursor_in_view(self.query_one("#add-ds-body"), out)
        else:
            share = self.share
            out = Text("\n Ready to mount\n\n", style=theme.MUTED)
            for label, value, style in (
                    ("name", share.name, theme.INK),
                    ("server", f"{share.server}:{share.folder}", theme.INK),
                    ("protocol", share.protocol, theme.PROTOCOL),
                    ("access", "read-only" if share.read_only else "read-write", theme.INK),
                    ("adapter", (share.vmknic or ("per host" if self.per_host else "any"))
                     if self.bind_vmknic else "not bound", theme.DEVICE),
                    ("hosts", ", ".join(row.get("name", "?") for row in self.targets),
                     theme.INK)):
                out.append(f" {label:<10}", style=theme.MUTED)
                out.append(f"{value}\n", style=style)
            if self.bind_vmknic and self.per_host_tab:
                out.append("\n")
                for row in self.targets:
                    out.append(f" {row.get('name', '?')}  ", style=theme.MUTED)
                    out.append(f"{self.per_host.get(row.get('moref', ''), '—')}\n",
                               style=theme.DEVICE)
            if not self._mounting and not self._done:
                out.append("\n enter", style=theme.AMBER)
                out.append(" mounts it on every host above\n", style=theme.MUTED)
            content.update(out)
            keep_cursor_in_view(self.query_one("#add-ds-body"), out)
