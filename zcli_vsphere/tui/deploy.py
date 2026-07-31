"""Deploy a VM from a synced template, without leaving the Template Manager.

The catalog screen could sync a template onto a vCenter and then had nothing to say about
using it: deploying meant finding the template in the explorer, or dropping to the CLI.
This is the missing half — pick one of the templates that is actually on this environment,
answer the questions a clone needs, and watch it run.

Two screens rather than a stack of steps. The picker reuses the related-objects pane, which
already filters as you type and takes the mouse; the form puts placement, networks and OVF
properties on one scrollable page, because they are answered together and a wizard that
hides the property sheet behind three "next" presses is a wizard you cannot review.
"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Static

from .. import config, inventory, ops, placement, theme
from ..objects import TYPES, folder_root
from .app import ExplorerScreen
from .widgets import Choice, KeyHints, Toggle

# What a property whose value is empty looks like on the review line. OVF has no "required"
# marker — only userConfigurable — so an empty value cannot be called fatal from the
# descriptor alone: an unset SSH key is fine, an unset address usually is not. Named, and
# left to the operator.
EMPTY = "(empty)"


def synced_rows(session, catalog_names) -> list[dict]:
    """Templates that are both in the catalog and present on this vCenter.

    The Template Manager's own list is the catalog, which is a local file and says nothing
    about what this environment has. Deploying from a template that was never synced here
    is the one thing this screen must not offer.
    """
    wanted = {name.lower() for name in catalog_names}
    rows = [r for r in inventory.rows_for(session, "tpl") if r.get("name", "").lower() in wanted]
    return sorted(rows, key=lambda r: r.get("name", "").lower())


def option_rows(session, tag: str) -> list[dict]:
    try:
        return sorted(inventory.rows_for(session, tag), key=lambda r: r.get("name", "").lower())
    except Exception:  # noqa: BLE001
        return []


def option_names(session, tag: str, blank: bool = False) -> list[str]:
    """Every object of a type, by name, for a Choice field.

    A blank first entry means "not specified", which is a real answer: no datastore
    override on a deploy means "wherever the template already is".
    """
    try:
        rows = inventory.rows_for(session, tag)
    except Exception:  # noqa: BLE001 - an empty list is a usable form, a crash is not
        return [""] if blank else []
    names = sorted({r.get("name", "") for r in rows if r.get("name")}, key=str.lower)
    return ([""] + names) if blank else names


def vm_folders(session) -> list[str]:
    """VM folder paths. A datastore folder is not somewhere a VM can live, and offering one
    is offering a failure."""
    try:
        rows = inventory.rows_for(session, "f")
    except Exception:  # noqa: BLE001
        return [""]
    paths = sorted(
        {r["path"] for r in rows if folder_root(r.get("path", "")) == "vm"}, key=str.lower
    )
    return [""] + paths


def fill_reachable(session, field, compute: dict | None, tag: str, *,
                   blank: bool = False, keep: bool = False) -> None:
    """Re-stock a Choice with what this compute target can reach.

    ``keep`` holds the current value where it is still valid — a NIC already mapped to a
    portgroup the new compute can also see should not be silently re-answered.
    """
    rows = placement.reachable(session, compute, tag)
    names = [r.get("name", "") for r in rows]
    current = field.value
    field.rows = rows
    field.options = ([""] + names) if blank else (names or [""])
    field.index = (
        field.options.index(current) if keep and current in field.options else 0
    )
    field.refresh()


class ComputePicker(ExplorerScreen):
    """The Hosts & Clusters tree, used to choose where a VM will run.

    The explorer itself, not a copy of it: the same lenses, the same parenting rules, the
    same search. Anything less would be a second tree to keep in step with the first, and
    an operator already knows how this one behaves. Enter selects instead of opening —
    which is the only difference, and the pane title says so.
    """

    BINDINGS = [Binding("escape,q", "cancel", "cancel", show=False)]

    def build(self) -> None:
        # Retitled in build(), not on_mount: switching lens rebuilds the tree and would
        # otherwise put the explorer's own title back.
        super().build()
        self.query_one("#treepane").border_title = (
            "Choose compute · cluster, host, resource pool or vApp"
        )
        self.query_one("#hints", KeyHints).set_hints([
            ("enter", "select this"),
            ("tab", "hierarchy"),
            ("→←", "expand"),
            ("^K", "search"),
            ("esc", "cancel"),
        ])

    def on_object_tree_open(self, event) -> None:
        row = event.node.data
        if not row:
            return
        if row.get("tag") not in placement.COMPUTE_TAGS:
            # Naming what is acceptable, rather than ignoring the key: a datacenter looks
            # every bit as selectable as the cluster underneath it.
            self.notify("pick a cluster, host, resource pool or vApp", severity="warning")
            return
        self.dismiss(row)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ComputeChoice(Choice):
    """The compute field: opens the explorer tree rather than a flat list.

    Compute is the one placement answer with a shape — a pool inside a cluster inside a
    datacenter — and a flat list of forty pools throws that away. It is also the answer the
    other two depend on, so choosing it re-asks what they can offer.
    """

    def __init__(self, label: str, *, on_chosen=None, **kw):
        super().__init__(label, [""], **kw)
        self.on_chosen = on_chosen
        self.row: dict | None = None

    def action_pick(self) -> None:
        def chosen(row: dict | None) -> None:
            if row is None:
                return
            self.row = row
            self.options = [row.get("name", "")]
            self.index = 0
            self.refresh()
            if self.on_chosen:
                self.on_chosen(row)

        self.app.push_screen(ComputePicker(), chosen)

    def action_next(self) -> None:
        self.action_pick()

    action_previous = action_next

    def render(self) -> Text:
        out = super().render()
        if self.row is not None:
            # Which kind of thing was picked, because "Resources" is a pool on every
            # cluster and the name alone does not say which one, or even what it is.
            spec = TYPES.get(self.row.get("tag", ""))
            out.append(f"  {spec.label.lower() if spec else ''}", style=theme.MUTED)
        return out


class PlacementForm(ModalScreen[dict | None]):
    """Where a sync should put a template, when the environment offers a choice.

    build_plan auto-selects only where there is exactly one candidate and otherwise refuses
    — correct, because guessing which of nine datastores a template lands on is not a
    decision a tool should make. But the TUI reported that refusal and stopped, which left
    an operator on a real vCenter with no way to sync at all. This is the missing question.
    """

    BINDINGS = [
        Binding("escape", "cancel", "cancel", show=False),
        Binding("ctrl+s", "submit", "continue", show=False),
    ]

    def __init__(self, session, title: str, problem: str = ""):
        super().__init__()
        self.session = session
        self.title_text = title
        self.problem = problem

    def compose(self) -> ComposeResult:
        with Vertical(id="deploy"):
            yield Static(Text(f" {self.title_text}", style=f"bold {theme.INK}"),
                         id="deploy-title")
            with VerticalScroll(id="deploy-body"):
                if self.problem:
                    yield Static(Text(f"\n {self.problem}", style=theme.AMBER))
                yield Static(Text("\n PLACEMENT", style=theme.CYAN))
                yield ComputeChoice("compute", on_chosen=self._compute_chosen,
                                    id="place-compute")
                yield Choice("datastore", [], tag="ds", id="place-datastore")
                yield Choice("folder", vm_folders(self.session),
                             rows=[r for r in option_rows(self.session, "f")
                                   if folder_root(r.get("path", "")) == "vm"],
                             tag="f", key="path", id="place-folder")
            yield Static(
                Text(" ^S continue   esc cancel   ⏎ pick from a list   ←→ step   tab next field",
                     style=theme.MUTED),
                id="deploy-hint",
            )

    def on_mount(self) -> None:
        self._compute_chosen(None)

    def _compute_chosen(self, row: dict | None) -> None:
        """Re-offer the datastores this compute target can actually see."""
        fill_reachable(self.session, self.query_one("#place-datastore", Choice), row, "ds")

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_submit(self) -> None:
        compute = self.query_one("#place-compute", ComputeChoice).row
        return self.dismiss({
            **placement.plan_kwargs(compute),
            "datastore": self.query_one("#place-datastore", Choice).value,
            "folder": self.query_one("#place-folder", Choice).value,
        })


class DeployForm(ModalScreen[dict | None]):
    """Everything a clone needs, on one page: name, placement, networks, properties."""

    BINDINGS = [
        Binding("escape", "cancel", "cancel", show=False),
        Binding("ctrl+s", "submit", "deploy", show=False),
    ]

    def __init__(self, session, row: dict):
        super().__init__()
        self.session = session
        self.row = row
        # A row without a managed object still gets a usable form: placement comes from the
        # inventory, and only the NIC map and the property sheet need the template itself.
        # Better than refusing to open, and it is what makes the form testable at all.
        self.source = row.get("obj")
        self.nets: dict[str, Choice] = {}
        self.props: dict[str, Input] = {}

    def _catalog(self):
        return config.load().templates.get(self.row.get("name", ""))

    def _template_nics(self) -> list[str]:
        """The networks the template's own NICs are on — the left-hand side of the map.

        Read from the template itself where possible; otherwise from the catalog, which
        recorded the descriptor's networks when it was added. The catalog answer is the
        right fallback rather than an empty section: it came from the same OVF.
        """
        if self.source is not None:
            try:
                return [ops.network_name(self.session, nic) for nic in ops.nics(self.source)]
            except Exception:  # noqa: BLE001
                pass
        catalog = self._catalog()
        return list(catalog.networks) if catalog else []

    def _property_defaults(self) -> list[tuple[str, str, str]]:
        """(key, value, label) per configurable property, catalog answer first.

        Provenance matters more than it looks: the template on the vCenter carries whatever
        it was imported with, and the catalog carries what this operator decided the value
        should be. The catalog wins, which is the whole point of keeping one.
        """
        catalog = self._catalog()
        answers = {p.key: p.value for p in (catalog.properties if catalog else []) if p.value}
        if self.source is None:
            # No object to ask, so the catalog's own descriptor is the whole answer.
            return [(p.key, p.value or "", p.label or "")
                    for p in (catalog.properties if catalog else [])]
        out = []
        for key, value, label in ops.vapp_properties(self.source):
            out.append((key, answers.get(key) or value or "", label or ""))
        return out

    # ── layout ───────────────────────────────────────────────────────────────
    def compose(self) -> ComposeResult:
        with Vertical(id="deploy"):
            yield Static(
                Text(f" Deploy from {self.row.get('name', '?')}", style=f"bold {theme.INK}"),
                id="deploy-title",
            )
            with VerticalScroll(id="deploy-body"):
                yield Static(Text(" NAME", style=theme.CYAN))
                yield Input(placeholder="new VM name", id="deploy-name")

                yield Static(Text("\n PLACEMENT", style=theme.CYAN))
                yield ComputeChoice("compute", on_chosen=self._compute_chosen,
                                    id="deploy-compute")
                yield Choice("datastore", [""], tag="ds", id="deploy-datastore")
                yield Choice("folder", vm_folders(self.session),
                             value=self.row.get("path", "").rsplit("/", 1)[0],
                             rows=[r for r in option_rows(self.session, "f")
                                   if folder_root(r.get("path", "")) == "vm"],
                             tag="f", key="path", id="deploy-folder")

                networks = option_names(self.session, "pg", blank=True)
                nics = self._template_nics()
                if nics:
                    yield Static(Text("\n NETWORKS", style=theme.CYAN))
                for index, current in enumerate(nics):
                    choice = Choice(current[:15] or f"nic {index}", networks, value=current,
                                    rows=option_rows(self.session, "pg"), tag="pg")
                    # Rebuilt from the compute target once one is chosen.
                    choice.blank = True
                    self.nets[current] = choice
                    yield choice

                properties = self._property_defaults()
                if properties:
                    yield Static(Text("\n OVF PROPERTIES", style=theme.CYAN))
                for key, value, label in properties:
                    # A property whose name says password is shown as dots. vCenter
                    # promotes such a key to a password type on import for the same reason,
                    # and this screen is read over shoulders and pasted into tickets — the
                    # CLI's dry run already masks them, so the TUI must not be the surface
                    # that prints one.
                    secret = "password" in key.lower()
                    field = Input(value=value, placeholder=label or key, password=secret)
                    self.props[key] = field
                    yield Static(Text(f" {key:<26}", style=theme.MUTED))
                    yield field

                yield Static(Text("", style=theme.MUTED))
                yield Toggle("power on when it is created", id="deploy-power")
            yield Static(
                Text(" ^S deploy   esc cancel   ⏎ pick from a list   ←→ step   tab next field",
                     style=theme.MUTED),
                id="deploy-hint",
            )

    def on_mount(self) -> None:
        self._compute_chosen(None)
        self.query_one("#deploy-name", Input).focus()

    def _compute_chosen(self, row: dict | None) -> None:
        """Datastores and portgroups follow the compute target, because reachability does.

        On a service-provider vCenter a host sees nine of the twenty datastores; offering
        the other eleven is offering a clone that fails at the end of the copy.
        """
        fill_reachable(self.session, self.query_one("#deploy-datastore", Choice), row, "ds",
                       blank=True)
        for field in self.nets.values():
            fill_reachable(self.session, field, row, "pg", blank=True, keep=True)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_submit(self) -> None:
        name = self.query_one("#deploy-name", Input).value.strip()
        if not name:
            self.query_one("#deploy-name", Input).focus()
            self.notify("give the new VM a name", severity="warning")
            return
        self.dismiss({
            "name": name,
            "compute": self.query_one("#deploy-compute", ComputeChoice).row,
            "datastore": self.query_one("#deploy-datastore", Choice).value,
            "folder": self.query_one("#deploy-folder", Choice).value,
            "power_on": self.query_one("#deploy-power", Toggle).value,
            # Only the NICs whose target differs are worth a reconfigure after the clone.
            "networks": {src: field.value for src, field in self.nets.items()
                         if field.value and field.value != src},
            "props": {key: field.value for key, field in self.props.items()},
        })


def compute_targets(session, compute: dict | None):
    """(resource pool, host) for a chosen compute target.

    A clone always needs a pool; a host is an extra constraint, and picking one in the tree
    is how an operator says "this one, not wherever DRS feels like".
    """
    if compute is None:
        first = inventory.rows_for(session, "cl")
        return (first[0]["obj"].resourcePool if first else None), None

    tag = compute.get("tag")
    if tag == "h":
        host = compute["obj"]
        return host.parent.resourcePool, host
    if tag in ("rp", "va"):
        return compute["obj"], None
    return compute["obj"].resourcePool, None


class DeployRunner:
    """Turns the form's answers into a clone, off the UI thread.

    A mixin rather than a screen: the Template Manager owns the status line and the table
    that has to be refreshed afterwards, so the work belongs to it.
    """

    @work(thread=True, exclusive=True, group="deploy")
    def _run_deploy(self, row: dict, answers: dict) -> None:
        from ..cli.sync_cmds import _deploy_one

        session = self.app.session
        try:
            compute = answers.get("compute")
            pool, host = compute_targets(session, compute)
            folder = (
                inventory.resolve_one(session, answers["folder"], "f")["obj"]
                if answers["folder"] else row["obj"].parent
            )

            datastore = (
                inventory.resolve_one(session, answers["datastore"], "ds")["obj"]
                if answers["datastore"] else None
            )
            # _deploy_one wants (value, provenance); everything here came from the form.
            values = {key: (value, "form") for key, value in answers["props"].items()}
            _deploy_one(
                session, row["obj"], answers["name"], folder, pool, datastore, host,
                values, answers["networks"], power_on=answers["power_on"],
            )
        except Exception as exc:  # noqa: BLE001 - a failed deploy must say why, not vanish
            self.app.call_from_thread(self._deploy_done, answers["name"], str(exc)[:70], True)
            return
        session.invalidate("vm")
        self.app.call_from_thread(self._deploy_done, answers["name"], "", False)
