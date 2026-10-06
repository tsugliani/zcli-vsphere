"""The cross-vCenter vMotion wizard.

Five phases, because the operation has five separable decisions and a single form holding
all of them is a form nobody reads. Each phase is the same modal skeleton the rest of the
app uses — title bar, body, footer — so the wizard never looks like a different application:

    1  SOURCE       what is being moved, and anything that stops it moving
    2  DESTINATION  which environment, and what that costs in disclosure
    3  PLACEMENT    pool, folder, host, datastore — all resolved on the far side
    4  NETWORKS     one destination portgroup per NIC, with what is known about each
    5  PRE-FLIGHT   vCenter's own verdict, before a byte moves

`←` and `→` walk the phases; every phase is re-enterable, so a pre-flight failure is
answered by stepping back and changing the thing it complained about rather than starting
over. The migration itself is behind a confirmation on the last phase and nowhere else.
"""

from __future__ import annotations

import contextlib

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from .. import config, inventory, theme, xvmotion
from ..objects import folder_root
from ..vsphere import env_of
from .panes import progress_bar
from .resilient import guarded, remade
from .widgets import Choice, PaneBar, pane_hints, pane_title

PHASES = ("SOURCE", "DESTINATION", "PLACEMENT", "NETWORKS", "PRE-FLIGHT")


def _slug(name: str) -> str:
    """A widget id for a network name. Ids take no spaces and no dots."""
    return "".join(ch if ch.isalnum() else "-" for ch in name)


def phase_bar(current: int) -> Text:
    """`1 SOURCE › 2 DESTINATION › …` with the current one lit.

    A wizard that does not say where you are in it is a sequence of unrelated dialogs.
    """
    line = Text()
    for index, name in enumerate(PHASES):
        done = index < current
        style = (f"bold {theme.AMBER}" if index == current
                 else theme.GREEN if done else theme.MUTED)
        line.append(f" {index + 1} {name} ", style=style)
        if index < len(PHASES) - 1:
            line.append("›", style=theme.MUTED)
    return line


def source_lines(source: xvmotion.Source) -> Text:
    """Phase 1: everything about the VM, in the order it is asked about."""
    out = Text()
    glyph, style = theme.power_glyph(source.power_state)

    out.append(" IDENTITY\n", style=f"bold {theme.CYAN}")
    for label, value, colour in (
        ("name", source.name, theme.INK),
        ("state", f"{glyph} {source.power_state}", theme.hexed(style)),
        ("guest", source.guest or theme.DASH, None),
        ("hardware", source.hardware_version or theme.DASH, None),
        ("host", source.host or theme.DASH, None),
        ("moref", source.moref, theme.MOREF),
    ):
        out.append(f"   {label:<12}", style=theme.MUTED)
        out.append(f"{value}\n", style=colour or theme.INK)

    out.append("\n RESOURCES\n", style=f"bold {theme.CYAN}")
    out.append(f"   {'cpu':<12}", style=theme.MUTED)
    out.append(f"{source.cpus} vCPU\n", style=theme.INK)
    out.append(f"   {'memory':<12}", style=theme.MUTED)
    out.append(f"{source.memory_mb / 1024:.0f} GB\n", style=theme.INK)
    out.append(f"   {'storage':<12}", style=theme.MUTED)
    out.append(f"{source.total_gb:.0f} GB across {len(source.disks)} disk(s)\n",
               style=theme.INK)

    if source.nics:
        out.append("\n NETWORK ADAPTERS\n", style=f"bold {theme.CYAN}")
        width = max(len(n.label) for n in source.nics) + 2
        net_w = max(len(n.network) for n in source.nics) + 2
        for nic in source.nics:
            out.append(f"   {nic.label:<{width}}", style=theme.MUTED)
            out.append(f"{nic.mac:<20}", style=theme.MAC)
            out.append(f"{nic.network:<{net_w}}", style=theme.PORTGROUP)
            out.append(f"{nic.kind}  ", style=theme.MUTED)
            out.append("connected\n" if nic.connected else "disconnected\n",
                       style=theme.state_colour("connected" if nic.connected else "off"))

    if source.disks:
        out.append("\n DISKS\n", style=f"bold {theme.CYAN}")
        width = max(len(d.label) for d in source.disks) + 2
        for disk in source.disks:
            out.append(f"   {disk.label:<{width}}", style=theme.MUTED)
            out.append(f"{disk.gb:>7.0f} GB  ", style=theme.DISK)
            out.append(f"{'thin' if disk.thin else 'thick':<7}", style=theme.MUTED)
            out.append(f"{disk.datastore}\n", style=theme.DATASTORE_NAME)

    if source.blockers:
        out.append("\n WILL NOT MOVE\n", style=f"bold {theme.RED}")
        for reason in source.blockers:
            out.append(f"   {theme.FAIL} {reason}\n", style=theme.RED)
    if source.notes:
        out.append("\n WORTH KNOWING\n", style=f"bold {theme.AMBER}")
        for note in source.notes:
            out.append(f"   {theme.WARN} {note}\n", style=theme.ORANGE)
    if not source.blockers:
        out.append(f"\n   {theme.OK} nothing about this VM stops it crossing\n",
                   style=theme.GREEN)
    return out


def disclosure(src_env: str, dst_env, connected: bool) -> Text:
    """Phase 2: what choosing this destination actually entails.

    Said in full and up front. The source vCenter authenticates to the destination on the
    operator's behalf, which means it receives the destination's password — `ServiceLocator`
    takes a username and password or a SAML assertion, and a clone ticket is refused. The
    vSphere client prompts for the same credentials at the same point; the difference is
    that this tool already has them, and quietly using a stored secret in a new way is not
    something to do without saying it.
    """
    out = Text()
    if dst_env is None:
        out.append("   choose an environment to migrate into\n", style=theme.MUTED)
        return out

    out.append(" ROUTE\n", style=f"bold {theme.CYAN}")
    out.append(f"   {'from':<12}", style=theme.MUTED)
    out.append(f"{src_env}\n", style=theme.ENV)
    out.append(f"   {'to':<12}", style=theme.MUTED)
    out.append(f"{dst_env.name}", style=theme.ENV)
    out.append(f"   {dst_env.host}:{dst_env.port}\n", style=theme.INK)
    out.append(f"   {'session':<12}", style=theme.MUTED)
    out.append("connected\n" if connected else "not connected yet\n",
               style=theme.GREEN if connected else theme.ORANGE)

    out.append("\n WHAT THIS DOES WITH YOUR CREDENTIALS\n", style=f"bold {theme.AMBER}")
    out.append(
        f"   The source vCenter authenticates to {dst_env.host} on your behalf, so it is\n"
        f"   given {dst_env.name}'s username and password over TLS. There is no way around\n"
        "   it: a cross-vCenter relocate carries a ServiceLocator, that accepts a password\n"
        "   or a SAML assertion, and a clone ticket is refused. The vSphere client asks you\n"
        "   to type the same credentials at this same step.\n",
        style=theme.MUTED)
    return out


def placement_summary() -> Text:
    """Phase 2's one line. Takes nothing: what it says is true of every plan, and the
    `plan` it used to accept was never read."""
    out = Text()
    out.append("   every object below is resolved on the destination, not the source\n",
               style=theme.MUTED)
    return out


def network_lines(plan: xvmotion.Plan) -> Text:
    """Phase 4's insight block: what is known about each chosen pairing."""
    out = Text()
    if not plan.source.nics:
        out.append("   this VM has no network adapters\n", style=theme.MUTED)
        return out

    warnings = {}
    for label, text in xvmotion.network_warnings(plan):
        warnings.setdefault(label, []).append(text)

    out.append(" WHAT YOU ARE CHOOSING\n", style=f"bold {theme.CYAN}")
    for nic in plan.source.nics:
        chosen = plan.networks.get(nic.network)
        out.append(f"   {nic.label}  ", style=theme.MUTED)
        out.append(nic.network, style=theme.INK)
        out.append("  →  ", style=theme.MUTED)
        out.append(f"{chosen.get('name') if chosen else 'not chosen'}\n",
                   style=theme.INK if chosen else theme.ORANGE)
        for text in warnings.get(nic.label, []):
            out.append(f"      {theme.WARN} {text}\n", style=theme.ORANGE)

    out.append(
        "\n   A portgroup with the same name on both sides is the normal case in a lab\n"
        "   pair and means nothing about what is behind it. Two estates both called their\n"
        "   network 'VM Network' on VLAN 0 and put different subnets, gateways and DHCP\n"
        "   servers behind them. The migration will succeed; the guest will come up with\n"
        "   no route. Nothing this tool can check will tell you — only you know which\n"
        "   network the workload actually needs.\n", style=theme.MUTED)
    return out


def recap_lines(plan, width: int = 92) -> Text:
    """What is moving, and where to — the two estates side by side.

    Two columns because the question on the last phase is not "what did I choose" but
    "what changes". A single list of answers makes the reader hold the source in their
    head while reading the destination; side by side, the differences are the lines that
    do not match, and they are found by looking rather than by remembering.

    `unchanged` where a value does not move, so a column of repeated text does not bury
    the two or three lines that do.
    """
    source = plan.source
    left = max(28, (width - 6) // 2)

    # Only what a migration can change. The name, the CPU, the memory and the disks cross
    # exactly as they are — a row that can never differ is noise in a table whose whole job
    # is showing the differences, and four such rows buried the three that matter.
    # Phase 1 lists all of it for anyone who wants to check what is moving.
    labels = ("host", "folder", "datastore", *(nic.label for nic in source.nics))
    stall = max(len(label) for label in labels) + 2

    def row(label: str, was: str, becomes: str) -> None:
        out.append(f"   {label:<{stall}}", style=theme.MUTED)
        out.append(f"{theme.elide(was or theme.DASH, left - stall - 2):<{left - stall - 2}}",
                   style=theme.INK)
        moved = becomes and becomes != was
        out.append("→ " if moved else "  ", style=theme.MUTED)
        out.append(f"{becomes or 'unchanged'}\n",
                   style=theme.AMBER if moved else theme.MUTED)

    out = Text()
    source_env = plan.source_env or "this vCenter"
    out.append(f"   {'':<{stall}}{source_env:<{left - stall - 2}}  {plan.env_name or '?'}\n",
               style=f"bold {theme.ENV}")
    out.append("\n")

    row("host", source.host, _name_of(plan.host) or "chosen by DRS")
    row("folder", source.folder, _name_of(plan.folder))
    row("datastore", ", ".join(sorted({d.datastore for d in source.disks})),
        _name_of(plan.datastore))
    for nic in source.nics:
        chosen = plan.networks.get(nic.network)
        row(nic.label, nic.network, (chosen or {}).get("name", ""))
    return out


def _name_of(obj) -> str:
    return getattr(obj, "name", "") or ""


def findings_lines(findings, ran: bool) -> Text:
    """Phase 5: vCenter's verdict on the whole plan."""
    out = Text()
    if not ran:
        out.append("   press r to ask the vCenter whether this will work\n",
                   style=theme.MUTED)
        out.append("   nothing is copied — it validates the plan and answers\n",
                   style=theme.MUTED)
        return out

    errors = [f for f in findings if f.severity == "error"]
    warnings = [f for f in findings if f.severity == "warning"]

    if not findings:
        out.append(f"\n   {theme.OK} the vCenter raised nothing against this plan\n",
                   style=theme.GREEN)
    for finding in errors + warnings:
        error = finding.severity == "error"
        out.append(f"\n   {theme.FAIL if error else theme.WARN} {finding.kind}\n",
                   style=f"bold {theme.RED if error else theme.ORANGE}")
        out.append(f"      {finding.message}\n", style=theme.INK)
        # The part worth reading. The summary above says a requirement was not met; these
        # say *which*, and usually name both sides of the mismatch.
        for line in finding.detail:
            out.append(f"      {line}\n", style=theme.CYAN)
        if finding.hosts:
            out.append(f"      on {', '.join(finding.hosts)}\n", style=theme.MUTED)

    if errors:
        out.append("\n   go back and change what it named. An error here is an error\n"
                   "   twenty minutes into the copy, arriving sooner.\n", style=theme.MUTED)
    return out


class XvMotionWizard(ModalScreen[None]):
    """Move one VM to another vCenter, in five phases."""

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        # The arrows walk the phases, and they need `priority` to do it: the body is a
        # `VerticalScroll`, which binds left and right for horizontal scrolling, so without
        # this the wizard's own body swallowed them and the phase never changed — silently,
        # which is the worst way for a key to not work. A priority binding on the screen is
        # checked before the focused widget's, which is exactly the relationship wanted
        # here: the pane scrolls vertically with PgUp/PgDn and Home/End, and has nothing
        # horizontal to scroll.
        Binding("right", "forward", "next phase", show=False, priority=True),
        Binding("left", "back", "previous phase", show=False, priority=True),
        # Kept as aliases. Costless, and a terminal that does something of its own with the
        # arrows still has a way through the wizard.
        Binding("greater_than_sign", "forward", "next phase", show=False),
        Binding("less_than_sign", "back", "previous phase", show=False),
        # Enter, on the last phase and nowhere else. A migration is the major action of
        # this screen and Enter is what commits the major action on every other screen in
        # this app — a lone letter for it made the biggest thing here the only thing with
        # its own private key. There are no fields on that phase, so nothing else wants it.
        Binding("enter", "migrate", "migrate", show=False),
        # The pre-flight runs on entering its phase. This is only for asking again after
        # stepping back and changing something.
        Binding("r", "preflight", "re-run the pre-flight", show=False),
    ]

    def __init__(self, session, row: dict):
        super().__init__()
        self.session = session
        self.row = row
        self.phase = 0
        self.plan = xvmotion.Plan(source=xvmotion.Source(), vm=row.get("obj"))
        self.findings: list = []
        self.checked = False
        self._busy = False
        self._moving = False
        # slug -> the source network name it stands for. Ids cannot hold spaces.
        self._net_fields: dict[str, str] = {}
        self.plan.source_env = getattr(getattr(session, "env", None), "name", "")

    # ── layout ───────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        with Vertical(id="xvm", classes="pane-modal"):
            yield PaneBar(pane_title(f"cross-vCenter vMotion · {self.row.get('name', '?')}"),
                         id="xvm-title", classes="pane-title")
            yield Static(phase_bar(0), id="xvm-phases")
            with VerticalScroll(id="xvm-body", classes="pane-body"):
                yield Static(id="xvm-content")
                # Phase 2–4 fields. Built once and shown per phase, so a value chosen on
                # one phase is still there after stepping away and back.
                yield Choice("destination", [""], id="xvm-env")
                yield Choice("compute", [""], id="xvm-pool")
                yield Choice("folder", [""], id="xvm-folder")
                yield Choice("host", [""], id="xvm-host")
                yield Choice("datastore", [""], id="xvm-datastore")
                yield Static(id="xvm-nets")
            yield Static(id="xvm-result")
            # The footer changes with the phase: `enter` chooses a value on the phases
            # that have fields and commits the migration on the one that does not, and a
            # footer that said both at once would be wrong on every phase.
            yield PaneBar(id="xvm-hints", classes="pane-hints")

    def on_mount(self) -> None:
        self.plan.source = xvmotion.describe(self.session, self.row)
        envs = [name for name in config.load().environments
                if name != env_of(self.session)]
        # Rows, not only options. `Choice` opens the app's picker from `rows` and returns
        # immediately when there are none — so a field with options and no rows looks
        # answerable, takes focus, and does nothing at all when you press Enter on it.
        field = self.query_one("#xvm-env", Choice)
        field.options = envs or [""]
        field.rows = [{"name": name, "moref": name, "path": "", "tag": "env"}
                      for name in envs]
        field.tag = "env"
        self._paint()

    # ── phases ───────────────────────────────────────────────────────────────

    def _fields_for(self, phase: int) -> list[str]:
        return {1: ["#xvm-env"],
                2: ["#xvm-pool", "#xvm-folder", "#xvm-host", "#xvm-datastore"],
                }.get(phase, [])

    def _hints(self) -> list[tuple[str, str]]:
        # The busy sentence while the copy runs: the footer kept offering the phase keys,
        # Enter and `r` through a migration, and every one of them did nothing or worse.
        if self._moving:
            return [("", "migrating…")]
        if self.phase == len(PHASES) - 1:
            return [("→←", "phase"), ("⏎", "migrate"), ("r", "check again"),
                    ("q/esc", "close")]
        # `esc` alone on the phases with fields, where `q` is a letter typed into one.
        leave = ("q/esc", "close") if not self._fields_for(self.phase) else ("esc", "close")
        return [("→←", "phase"), ("⏎", "choose"), leave]

    def _paint(self) -> None:
        """Draw the current phase.

        Not `_render`. That is Textual's own — the internal that turns a widget into its
        visual — and a screen that defines one returns None from it, so the whole screen
        fails to draw with `'NoneType' object has no attribute 'render_strips'`. The name
        looked like the obvious one and belongs to the framework — the same trap as
        `action_back`, which Textual also owns.
        """
        self.query_one("#xvm-phases", Static).update(phase_bar(self.phase))
        self.query_one("#xvm-hints", Static).update(pane_hints(*self._hints()))
        for selector in ("#xvm-env", "#xvm-pool", "#xvm-folder", "#xvm-host",
                         "#xvm-datastore", "#xvm-nets"):
            self.query_one(selector).display = False

        content = self.query_one("#xvm-content", Static)
        if self.phase == 0:
            content.update(source_lines(self.plan.source))
        elif self.phase == 1:
            content.update(disclosure(
                env_of(self.session),
                self.plan.env, self.plan.session is not None))
        elif self.phase == 2:
            content.update(placement_summary())
        elif self.phase == 3:
            content.update(Text(""))
            self.query_one("#xvm-nets", Static).update(network_lines(self.plan))
            self.query_one("#xvm-nets").display = True
        else:
            verdict = Text()
            verdict.append_text(recap_lines(self.plan, self.query_one("#xvm").size.width))
            verdict.append_text(findings_lines(self.findings, self.checked))
            content.update(verdict)

        for selector in self._fields_for(self.phase):
            self.query_one(selector).display = True
        for field in self.query(".xvm-net"):
            field.display = self.phase == 3

        # Focus the first field of the phase. Without this the scroll container keeps
        # focus for the life of the wizard, and Enter — the only way a `Choice` opens its
        # picker — never reaches a field: every phase looks answerable and answers nothing.
        self.call_after_refresh(self._focus_first_field)

    def _focus_first_field(self) -> None:
        for field in self.query(Choice):
            if field.display:
                field.focus()
                return
        # A phase with no fields to answer: the body, so PgUp/PgDn still scroll it.
        with contextlib.suppress(Exception):
            self.query_one("#xvm-body").focus()

    def action_forward(self) -> None:
        if self._moving:
            return
        if self.phase == 0 and self.plan.source.blockers:
            self._say("this VM cannot cross — see WILL NOT MOVE above", warn=True)
            return
        if self.phase >= len(PHASES) - 1:
            return
        self.phase += 1
        self._paint()
        # The pre-flight is a phase you walk into, not a key you have to know about. It
        # copies nothing and it is the only thing that phase is for, so making the operator
        # press something first was a step that could only be forgotten.
        if self.phase == len(PHASES) - 1 and not self.checked:
            self.action_preflight()

    def action_back(self) -> None:
        if self._moving:
            return
        if self.phase > 0:
            self.phase -= 1
            self._paint()

    def action_close(self) -> None:
        if self._moving:
            # The copy runs on vCenter whether or not this pane is open, but the bar is
            # the one thing saying how far it has got — and `esc` during a task is the key
            # the design says a footer must not offer.
            self.notify("the migration is running — the bar says how far it has got")
            return
        self.dismiss(None)

    # ── choosing ─────────────────────────────────────────────────────────────

    def on_choice_changed(self, event) -> None:
        """A field was answered. Which one decides what has to be re-asked."""
        widget_id = event.choice.id if hasattr(event, "choice") else ""
        if widget_id == "xvm-env":
            self._connect(event.choice.value)
        elif widget_id == "xvm-pool":
            self.plan.pool = self._row_for("cl", event.choice.value, attr="resourcePool")
        elif widget_id == "xvm-folder":
            self.plan.folder = self._row_for("f", event.choice.value)
        elif widget_id == "xvm-host":
            self.plan.host = self._row_for("h", event.choice.value)
        elif widget_id == "xvm-datastore":
            self.plan.datastore = self._row_for("ds", event.choice.value)
        elif widget_id.startswith("xvm-net-"):
            source_network = self._net_fields.get(widget_id[len("xvm-net-"):])
            chosen = next((r for r in inventory.rows_for(self.plan.session, "pg")
                           if r.get("name") == event.choice.value), None)
            if source_network and chosen:
                self.plan.networks[source_network] = chosen
        # Re-checking is required after anything changes: a verdict on an older plan is
        # worse than no verdict.
        self.checked = False
        self.findings = []
        self._paint()

    def _sync_from_fields(self) -> None:
        """Read every field and apply what it shows to the plan.

        Called whenever the fields are rebuilt. The alternative — telling the operator to
        re-pick a value already on screen — is asking them to confirm something the tool
        chose and then displayed as chosen.
        """
        self.plan.pool = self._row_for("cl", self._field_value("#xvm-pool"),
                                       attr="resourcePool")
        self.plan.folder = self._row_for("f", self._field_value("#xvm-folder"))
        self.plan.host = self._row_for("h", self._field_value("#xvm-host"))
        self.plan.datastore = self._row_for("ds", self._field_value("#xvm-datastore"))
        for field in self.query(".xvm-net"):
            source_network = self._net_fields.get((field.id or "")[len("xvm-net-"):])
            chosen = next((r for r in inventory.rows_for(self.plan.session, "pg")
                           if r.get("name") == field.value), None)
            if source_network and chosen:
                self.plan.networks[source_network] = chosen

    def _field_value(self, selector: str) -> str:
        try:
            return self.query_one(selector, Choice).value
        except Exception:  # noqa: BLE001 - a field that is not built yet has no value
            return ""

    def _row_for(self, tag: str, name: str, attr: str | None = None):
        if self.plan.session is None or not name:
            return None
        row = next((r for r in inventory.rows_for(self.plan.session, tag)
                    if r.get("name") == name or r.get("path") == name), None)
        if row is None:
            return None
        obj = row.get("obj")
        if attr:
            # A row whose object cannot answer is a row this field cannot use — a fixture
            # object, or an account that cannot see the pool behind a cluster. Returning
            # None leaves the plan honestly incomplete; raising takes the whole screen down
            # for one field.
            return getattr(obj, attr, None)
        return obj

    @work(thread=True, exclusive=True, group="xvm-connect")
    @guarded
    def _connect(self, name: str) -> None:
        """Open the destination and fill every field that depends on it."""
        from ..vsphere import connect

        cfg = config.load()
        env = config.resolve_env(cfg, name)
        session = connect(env)
        self.app.call_from_thread(self._destination_ready, env, session)

    def _destination_ready(self, env, session) -> None:
        self.plan.env, self.plan.session, self.plan.env_name = env, session, env.name
        self.plan.pool = self.plan.folder = self.plan.host = self.plan.datastore = None
        self.plan.networks = {}

        def fill(selector, tag, key="name", optional=False, keep=None):
            rows = [r for r in inventory.rows_for(session, tag) if keep is None or keep(r)]
            field = self.query_one(selector, Choice)
            field.rows = list(rows)
            field.tag = tag
            field.key = key
            values = [r.get(key, "") for r in rows]
            field.options = ([""] + values) if optional else (values or [""])
            field.index = 0
            field.refresh()

        fill("#xvm-pool", "cl")
        # VM folders only. The list of every folder includes the datastore, network and
        # host trees, and a VM cannot live in any of them — offering one is offering a
        # migration that fails at the end of the copy. `deploy.vm_folders` already had this
        # rule; the wizard was simply not asking it.
        fill("#xvm-folder", "f", key="path",
             keep=lambda row: folder_root(row.get("path", "")) == "vm")
        fill("#xvm-host", "h", optional=True)
        fill("#xvm-datastore", "ds")

        # One field per source network, not per NIC: two NICs on the same network are one
        # decision, and asking twice invites answering differently by accident.
        container = self.query_one("#xvm-body")
        for old in list(self.query(".xvm-net")):
            old.remove()
        pgs = [r for r in inventory.rows_for(session, "pg") if not r.get("_uplink")]
        for source_network in dict.fromkeys(n.network for n in self.plan.source.nics):
            field = Choice(f"{source_network} →", [r.get("name", "") for r in pgs] or [""],
                           rows=pgs, tag="pg",
                           id=f"xvm-net-{_slug(source_network)}", classes="xvm-net")
            container.mount(field, after=self.query_one("#xvm-datastore"))
            self._net_fields[_slug(source_network)] = source_network

        self._sync_from_fields()
        # What the fields *show* is what the plan uses. Filling them left every value
        # displayed and none of them chosen — `Choice` only reports a value the operator
        # picks — so phase 3 showed a cluster, a folder and a datastore while the
        # pre-flight said all three were still needed. A form that disagrees with itself.
        self._say(f"connected to {env.name}")
        self._paint()

    # ── the two actions ──────────────────────────────────────────────────────

    def action_preflight(self) -> None:
        if self._moving:
            return
        ok, missing = self.plan.ready
        if not ok:
            self._say("still needed: " + ", ".join(missing), warn=True)
            self._paint()
            return
        self.phase = len(PHASES) - 1
        self._say("asking the vCenter …")
        self._paint()
        self._run_check()

    @work(thread=True, exclusive=True, group="xvm-check")
    @guarded
    def _run_check(self) -> None:
        findings = xvmotion.check(self.session, self.plan)
        self.app.call_from_thread(self._check_done, findings)

    def _check_done(self, findings) -> None:
        self.findings = findings
        self.checked = True
        errors = sum(1 for f in findings if f.severity == "error")
        self._say(f"{errors} error(s), {len(findings) - errors} warning(s)", warn=bool(errors))
        self._paint()

    def check_action(self, action: str, _parameters) -> bool:
        """`enter` migrates on the last phase and does nothing anywhere else.

        Bound screen-wide it was a loaded key: on any phase where focus was not on a field
        — and phase 1 has no fields at all — Enter reached `action_migrate`, and with a
        plan already answered that is a gigabyte moving because somebody pressed Enter to
        dismiss something. It happened during testing, to a VM that was not meant to move.
        """
        if action == "migrate":
            return self.phase == len(PHASES) - 1
        return True

    def action_migrate(self) -> None:
        """Start the move — behind a confirmation, and never before a clean pre-flight."""
        from .detail import ConfirmActionScreen

        if self.phase != len(PHASES) - 1:
            return  # belt and braces: `check_action` should already have refused
        ok, missing = self.plan.ready
        if not ok:
            self._say("still needed: " + ", ".join(missing), warn=True)
            return
        if self._moving:
            self._say("this migration is already running", warn=True)
            return
        if not self.checked:
            self._say("the pre-flight has not answered yet", warn=True)
            return
        if any(f.severity == "error" for f in self.findings):
            self._say("the vCenter raised errors against this plan", warn=True)
            return

        source = self.plan.source
        self.app.push_screen(
            ConfirmActionScreen(
                f"migrate {source.name} → {self.plan.env_name}",
                xvmotion.consequence(source, self.plan.env_name),
                [("from", env_of(self.session)),
                 ("to", self.plan.env_name),
                 ("storage", f"{source.total_gb:.0f} GB across {len(source.disks)} disk(s)"),
                 ("networks", ", ".join(
                     f"{n.network}→{self.plan.networks[n.network].get('name')}"
                     for n in source.nics) or "none")],
            ),
            lambda go: self._start() if go else None,
        )

    def _start(self) -> None:
        self._moving = True
        self._progress(0)
        self._run_migration()

    def _progress(self, percent: float, done: bool = False) -> None:
        """The migration, as a bar rather than a number in a sentence.

        A cross-vCenter move copies every disk over the network — minutes, not seconds, and
        the two test VMs took two of them for 16 GB. A percentage in a status line makes
        the operator read the same place for "it is working" and "it went wrong"; a bar is
        the one thing on the screen that says at a glance which of those is happening.
        """
        # Full width: the bar is the VM crossing from one vCenter to the other, and a
        # short one in the corner reads as a detail rather than as the thing happening.
        label = f" {self.plan.source_env or 'source'} → {self.plan.env_name}  "
        room = max(12, self.query_one("#xvm").size.width - len(label) - 8)
        line = Text(" ")
        line.append(progress_bar(percent, room, settings=self.app.settings))
        line.append(label, style=theme.MUTED)
        if done:
            line = Text(f" {theme.OK} ", style=theme.GREEN)
            line.append(f"{self.plan.source.name} is now on {self.plan.env_name}",
                        style=theme.INK)
            # Back to idle: `_moving` was never reset, so after one migration — or one
            # failure — Enter only ever said "already running" and the footer stayed busy.
            self._moving = False
        self.query_one("#xvm-result", Static).update(line)
        self._paint()

    def _failed(self, message: str) -> None:
        self._moving = False
        self._say(f"migration failed: {message}", warn=True)
        self._paint()

    @work(thread=True, exclusive=True, group="xvm-migrate")
    @guarded
    def _run_migration(self) -> None:
        from .. import ops
        from ..errors import fault_text

        try:
            handle = xvmotion.migrate(self.plan)
            for percent in ops.progress(handle, session=self.session):
                self.app.call_from_thread(self._progress, percent)
        except Exception as exc:  # noqa: BLE001 - a change: put the session back, never repeat
            message = remade(self, exc) or fault_text(exc)
            self.app.call_from_thread(self._failed, message)
            return
        self.app.call_from_thread(self._progress, 100, True)

    def _say(self, message: str, warn: bool = False) -> None:
        self.query_one("#xvm-result", Static).update(
            Text(f" {message}", style=theme.RED if warn else theme.GREEN))


