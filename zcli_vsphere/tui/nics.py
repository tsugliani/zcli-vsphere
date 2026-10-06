"""Which network each of a VM's legs is on, and moving one to another.

Two lists in one pane, because the task is one sentence with two halves: *this NIC* goes
on *that portgroup*. The NICs are on the left of the decision and the portgroups the VM's
host can actually see are on the right of it — not every network in the vCenter, since a
portgroup on a switch this host is not attached to is accepted by `ReconfigVM_Task` and
then quietly leaves the guest on a network with no uplink.

The MAC is on every row because it is what the other end of the problem is named by: a
DHCP lease, a firewall rule and a switch port all know the NIC by its MAC and none of them
know it as `nic0`.
"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Static

from .. import objects, ops, pageview, theme
from ..errors import fault_text
from ..hostview import chip
from . import resilient
from .widgets import (
    PaneBar,
    keep_cursor_in_view,
    pane_hints,
    pane_title,
    wait_begin,
    wait_end,
    waiting,
)


class NicScreen(ModalScreen[None]):
    """One VM's NICs, and the portgroups they can be moved to."""

    # Nothing focused on open. Textual focuses the first focusable widget, which was the
    # *hidden* filter — so `c`, `d` and `r` were typed into a field nobody could see rather
    # than reaching the screen. The filter takes focus only when a portgroup is picked.
    AUTO_FOCUS = ""

    BINDINGS = [
        # `escape` steps back one stage and closes from the first, rather than always
        # closing: stepping back is what the key means in every other two-stage thing.
        #
        # `q` alongside it, as every other pane has. It was left off because the portgroup
        # stage focuses a filter box and a bare letter there is a letter being typed — but
        # that is Textual's rule already: a focused `Input` consumes printable keys, so
        # they never reach a screen binding. The events pane has bound `escape,q` beside
        # its own filter the whole time.
        Binding("escape,q", "back", "back", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        # Enter means "choose this" in both halves: on a NIC it opens the portgroups, on a
        # portgroup it connects. The same key doing the same thing at each step is what
        # makes a two-stage pane feel like one decision.
        Binding("enter,right", "choose", "choose", show=False),
        # The same key the events pane and the list screens filter with.
        Binding("ctrl+f,slash", "focus_filter", "filter", show=False),
        # `r`, as every other pane spells refresh; Ctrl+R stays for the hand that learnt it.
        # The filter is shown and focused only while a portgroup is being picked, and that
        # stage's footer does not offer refresh.
        Binding("r,ctrl+r", "reload", "refresh", show=False),
        # `c` connect and `d` disconnect, as a *context* shortcut: inside a pane whose
        # whole subject is one VM's legs, they are the two words for what you came here to
        # do. The app-wide rule that a key means one thing is for the keys you press
        # without looking — the global and navigation ones — and there are not enough
        # letters to hold every pane to it as well.
        #
        # `d` is worth one sentence, since it is `destroy` on the actions pane: what it
        # does here is unplug a virtual cable and leave the portgroup recorded, so the
        # worst outcome of a misfire is pressing `c`.
        #
        # On the NIC list only — the portgroup stage has a filter box focused, where a bare
        # letter is a letter being typed — and each action checks the stage itself rather
        # than trusting the binding, because a key can also arrive from the body.
        Binding("c", "nic_connect", "connect", show=False),
        Binding("d", "nic_disconnect", "disconnect", show=False),
    ]

    def __init__(self, session, row: dict):
        super().__init__()
        self.session = session
        self.row = row
        self.nics: list[pageview.Nic] = []
        self.networks: list[dict] = []
        # `zcli_wait`: the body said "this VM has no network adapters" while vCenter was
        # still being asked for them.
        self.reading = False
        self.cursor = 0
        # Which NIC the portgroup list is for. `None` means the pane is showing the NICs.
        self.picking: pageview.Nic | None = None
        # `needle`, not `query`: a screen *has* a `query()` method, and calling an
        # attribute after it replaces the framework's own with a string — which fails
        # inside Textual's compose with `'str' object is not callable`.
        self.needle = ""
        self.busy = False
        self.error: str | None = None
        self.done: str | None = None

    def compose(self) -> ComposeResult:
        with Vertical(id="nics", classes="pane-modal"):
            yield PaneBar(pane_title(self._title()), id="nics-title", classes="pane-title")
            # Open and focused the moment a NIC is chosen, so the portgroup list is a
            # list you type at rather than one you arrow through: a host with forty
            # portgroups is the normal case, and the name is what you already know.
            filter_box = Input(placeholder="filter portgroups", id="nics-filter")
            filter_box.display = False
            yield filter_box
            body = VerticalScroll(Static(id="nics-list"), id="nics-body",
                                  classes="pane-body")
            body.can_focus = False
            yield body
            yield PaneBar(self._hints(), id="nics-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self._start_reading()

    # ── reading ──────────────────────────────────────────────────────────────

    def _start_reading(self) -> None:
        self.reading = True
        wait_begin(self, self._paint)
        self._paint()
        self._read()

    @work(thread=True, exclusive=True)
    @resilient.guarded
    def _read(self) -> None:
        try:
            nics = pageview.vm_nics(self.session, self.row.get("obj"))
            networks = pageview.reachable_networks(self.session, self.row)
        except Exception as exc:  # noqa: BLE001 - a pane must not take the app with it
            if resilient.transient(exc):
                raise  # the guard remakes the session and reads again
            self.app.call_from_thread(self._loaded, [], [], fault_text(exc))
            return
        self.app.call_from_thread(self._loaded, nics, networks, None)

    def _loaded(self, nics, networks, error) -> None:
        self.reading = False
        wait_end(self)
        self.nics = nics
        self.networks = networks
        self.error = error
        self.cursor = min(self.cursor, max(0, len(self._rows()) - 1))
        self._paint()

    def action_reload(self) -> None:
        if self.reading or self.busy:
            return
        self.session.invalidate("vm")
        self._start_reading()

    # ── moving ───────────────────────────────────────────────────────────────

    @work(thread=True, exclusive=True)
    def _apply(self, nic: pageview.Nic, network: dict) -> None:
        try:
            # `.get`, not `[...]`: a row assembled from the cache alone has every property
            # and no managed object, and `KeyError: 'obj'` on screen is not a sentence
            # anybody can act on.
            vm = self.row.get("obj")
            if vm is None:
                raise RuntimeError("this VM is not connected to a live vCenter session")
            ops.set_network(self.session, vm, nic.label, network["obj"])
        except Exception as exc:  # noqa: BLE001 - the fault belongs on screen
            self.app.call_from_thread(self._applied, nic, network,
                                      resilient.remade(self, exc) or fault_text(exc))
            return
        self.app.call_from_thread(self._applied, nic, network, None)

    def _applied(self, nic, network, error) -> None:
        self.busy = False
        self.error = error
        if error is None:
            self.done = f"{nic.label} → {network['name']}"
            self.app.notify(self.done)
            # Back to the NIC list, re-read: the pane's whole subject is which network
            # each leg is on, and leaving the old answer on screen after changing it is
            # the one thing it must not do.
            self.picking = None
            box = self.query_one("#nics-filter", Input)
            box.value = ""
            box.display = False
            self.needle = ""
            self._read()
            return
        self._paint()

    # ── keys ─────────────────────────────────────────────────────────────────

    def _rows(self) -> list:
        if not self.picking:
            return self.nics
        if not self.needle:
            return self.networks
        return [net for net in self.networks
                if self.needle in str(net.get("name", "")).lower()]

    def on_input_changed(self, _event) -> None:
        self.needle = self.query_one("#nics-filter", Input).value.strip().lower()
        # The cursor lands on the first match rather than wherever it was: after typing
        # three letters the row you meant is at the top, and Enter should take it.
        self.cursor = 0
        self._paint()

    def on_input_submitted(self, _event) -> None:
        """Enter in the filter box is Enter on the highlighted row."""
        self.action_choose()

    def action_focus_filter(self) -> None:
        if self.picking is not None:
            self.query_one("#nics-filter", Input).focus()

    def action_next(self) -> None:
        if self._rows():
            self.cursor = min(self.cursor + 1, len(self._rows()) - 1)
            self._paint()

    def action_prev(self) -> None:
        if self._rows():
            self.cursor = max(self.cursor - 1, 0)
            self._paint()

    def action_choose(self) -> None:
        if self.busy or not self._rows():
            return
        if self.picking is None:
            self.picking = self.nics[self.cursor]
            # Start on the network it is already on: the list is usually short and the
            # current one is the thing you are comparing the others against.
            self.cursor = next(
                (i for i, net in enumerate(self.networks)
                 if net["name"] == self.picking.network), 0)
            box = self.query_one("#nics-filter", Input)
            box.display = True
            box.value = ""
            self.needle = ""
            box.focus()
            self._paint()
            return
        network = self._rows()[self.cursor]
        if network["name"] == self.picking.network:
            # Already there. A reconfigure that changes nothing still takes a task, a
            # lock and a line in the vCenter's event log for no reason at all.
            self.app.notify(f"{self.picking.label} is already on {network['name']}")
            return
        self.busy = True
        self.done = None
        self._paint()
        self._apply(self.picking, network)

    def action_nic_connect(self) -> None:
        self._set_link(True)

    def action_nic_disconnect(self) -> None:
        self._set_link(False)

    def _set_link(self, connected: bool) -> None:
        """Plug this leg in, or pull it out, without changing which network it is on.

        The pane could already move a NIC between portgroups and could not do the simpler
        thing next to it. Disconnecting a leg is how you take a VM off a segment without
        editing anything you then have to remember to put back — the portgroup is still
        recorded, so reconnecting is the same key again.
        """
        if self.busy or self.picking is not None or not self.nics:
            return
        nic = self.nics[self.cursor]
        if nic.connected == connected:
            self.app.notify(f"{nic.label} is already "
                            f"{'connected' if connected else 'disconnected'}")
            return
        self.busy = True
        self.done = None
        self.error = None
        self._paint()
        self._link(nic, connected)

    @work(thread=True, exclusive=True)
    def _link(self, nic: pageview.Nic, connected: bool) -> None:
        try:
            vm = self.row.get("obj")
            if vm is None:
                raise RuntimeError("this VM is not connected to a live vCenter session")
            ops.set_nic_connected(vm, nic.label, connected)
        except Exception as exc:  # noqa: BLE001 - the fault belongs on screen
            self.app.call_from_thread(self._linked, nic, connected,
                                      resilient.remade(self, exc) or fault_text(exc))
            return
        self.app.call_from_thread(self._linked, nic, connected, None)

    def _linked(self, nic, connected: bool, error) -> None:
        self.busy = False
        self.error = error
        if error is None:
            self.done = f"{nic.label} {'connected' if connected else 'disconnected'}"
            self.app.notify(self.done)
            self._read()
            return
        self._paint()

    def action_back(self) -> None:
        if self.busy:
            self.notify("reconfiguring — the pane closes when vCenter has answered")
            return
        if self.picking is None:
            self.action_close()
            return
        self.picking = None
        self.cursor = 0
        self.needle = ""
        box = self.query_one("#nics-filter", Input)
        box.value = ""
        box.display = False
        self.query_one("#nics-body").focus()
        self._paint()

    def action_close(self) -> None:
        self.dismiss(None)

    # ── painting ─────────────────────────────────────────────────────────────

    def _title(self) -> str:
        name = self.row.get("name", "?")
        if self.picking is not None:
            title = f"{name} · {self.picking.label} · connect to"
            if self.needle:
                title += f"   {len(self._rows())} of {len(self.networks)}"
            return title
        return f"{name} · network adapters"

    def _hints(self) -> Text:
        if self.busy:
            return pane_hints(("", "reconfiguring…"))
        if self.reading:
            return pane_hints(("", "reading…"))
        if self.picking is not None:
            return pane_hints(("type", "filter"), ("⏎", "connect here"), ("↑↓", "move"),
                              ("esc", "back"))
        # One of `c connect` and `d disconnect`: the one the adapter under the cursor can
        # take. Both, always, was a footer naming a key that did nothing on every row.
        nic = self.nics[self.cursor] if self.nics and self.cursor < len(self.nics) else None
        toggle = ([("d", "disconnect")] if nic is not None and nic.connected else
                  [("c", "connect")] if nic is not None else [])
        return pane_hints(("⏎", "change network"), *toggle,
                          ("↑↓", "move"), ("r", "refresh"), ("q/esc", "close"))

    def _paint(self) -> None:
        self.query_one("#nics-title", PaneBar).update(pane_title(self._title()))
        self.query_one("#nics-hint", PaneBar).update(self._hints())
        drawn = self._body()
        self.query_one("#nics-list", Static).update(drawn)
        keep_cursor_in_view(self.query_one("#nics-body"), drawn)

    def _body(self) -> Text:
        out = Text()
        if self.error:
            out.append(f" {theme.FAIL} {self.error}\n\n", style=theme.RED)
        if self.done:
            out.append(f" {theme.OK} {self.done}\n\n", style=theme.GREEN)
        if self.picking is not None:
            return out + self._network_rows()
        return out + self._nic_rows()

    def _room(self) -> int:
        """The pane body's width, or a generous guess before the first layout.

        The two lists here are one `Static` drawing several columns, so the block manages
        its own widths: the portgroup name takes what the fixed columns leave, and a name
        longer than that ends in a marker rather than running into the column after it or
        being cut as if it ended there — which is what a constant 34 did.
        """
        try:
            width = self.query_one("#nics-body").size.width
        except Exception:  # noqa: BLE001 - before compose has run
            width = 0
        return width - 2 if width > 20 else 110

    def _nic_rows(self) -> Text:
        out = Text()
        if not self.nics:
            if self.reading:
                out.append(" ")
                out.append_text(waiting(f"reading the adapters of {self.row.get('name', '?')}"))
                out.append("\n")
            else:
                out.append(" this VM has no network adapters\n", style=theme.MUTED)
            return out
        label_w = max(len(nic.label) for nic in self.nics) + 2
        # Cursor gutter, label, MAC, the kind chip, the state word and the arrow.
        fixed = 3 + label_w + 19 + 10 + len("disconnected") + 4
        net_w = min(max(len(nic.network) for nic in self.nics) + 2,
                    max(16, self._room() - fixed))
        for index, nic in enumerate(self.nics):
            current = index == self.cursor
            out.append(" ▸ " if current else "   ",
                       style=theme.AMBER if current else theme.LINE)
            out.append(f"{nic.label:<{label_w}}", style=theme.INK)
            out.append(f"{nic.mac:<19}", style=theme.MAC)
            out.append(f"{theme.elide(nic.network, net_w - 1):<{net_w}}", style=theme.PORTGROUP)
            # One colour for what kind of portgroup this is, not a hue invented here: it
            # was blue for a dvpg and teal for a standard one, against `pg_kind_style`
            # saying cyan for both and reserving the other hues for what is wrong with it.
            out.append_text(chip(nic.kind, theme.PORTGROUP_KIND))
            out.append("  ")
            out.append("connected" if nic.connected else "disconnected",
                       style=theme.state_colour("connected" if nic.connected
                                                else "disconnected"))
            out.append("\n")
        return out

    def _network_rows(self) -> Text:
        out = Text()
        rows = self._rows()
        if not self.networks:
            out.append(" no portgroup on this VM's host is available\n", style=theme.MUTED)
            return out
        if not rows:
            out.append(f" nothing matches {self.needle!r}\n", style=theme.MUTED)
            return out
        # Measured: a trunk reads `vlan 0-4094`, eleven characters against a guessed ten.
        vlan_w = max([6] + [len(f"vlan {net['_vlan']}") for net in rows
                            if net.get("_vlan")]) + 1
        switch_w = max((len(str(net.get("_switch", ""))) for net in rows), default=0)
        # The name takes what the other columns leave, and ends in a marker past that.
        fixed = 3 + 6 + vlan_w + switch_w + 4
        width = min(max(len(net.get("name", "")) for net in rows) + 2,
                    max(16, self._room() - fixed))
        for index, net in enumerate(rows):
            current = index == self.cursor
            here = self.picking is not None and net.get("name") == self.picking.network
            out.append(" ▸ " if current else "   ",
                       style=theme.AMBER if current else theme.LINE)
            out.append(f"{theme.elide(net.get('name', '?'), width - 1):<{width}}",
                       style=theme.INK)
            out.append(f"{net.get('_kind', 'std'):<6}", style=theme.MUTED)
            vlan = net.get("_vlan")
            out.append(f"{('vlan ' + str(vlan)) if vlan else '':<{vlan_w}}",
                       style=objects.pg_vlan_style(net) if vlan else theme.MUTED)
            out.append(f"{net.get('_switch', '')}", style=theme.MUTED)
            if here:
                # Where the adapter is now, the mark every chooser in this app uses: the
                # arrow back at the row, in amber, and nothing after it. This pane drew a
                # green dot before the name instead, and the three choosers marked the same
                # fact three ways.
                out.append("   ←", style=theme.AMBER)
            out.append("\n")
        return out
