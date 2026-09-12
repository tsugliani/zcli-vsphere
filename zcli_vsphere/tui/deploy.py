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

import contextlib

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Input, Static

from .. import config, inventory, ops, placement, theme
from ..objects import TYPES, folder_root
from .app import ObjectTree
from .resilient import guarded, remade
from .widgets import Choice, PaneBar, Toggle, pane_hints, pane_title, type_marker

# How wide the key column in the property rows may grow. The keys are measured from the
# OVA rather than fixed, but an appliance with a `guestinfo.network.interface.0.address`
# would otherwise leave a field two cells wide to type an address into.
PROPERTY_KEY_COLUMN = 34
# A source-network label may grow to this before it would push the target-portgroup column
# off the row: the `#deploy` modal is 86 wide, the value column is 36 and the cursor is one,
# so ~42 cells are what is left for the name. A name shorter than that shows in full; only a
# genuinely longer one is elided, and only because the pane cannot hold it.
NET_LABEL_CAP = 42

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
    from .. import importer

    wanted = {name.lower() for name in catalog_names}
    # In this environment's template folder. A same-named template elsewhere on the
    # vCenter belongs to something else, and deploying from it because the names matched
    # is how you hand somebody a build they did not ask for.
    folder = importer.synced_folder(session)
    rows = [r for r in inventory.rows_for(session, "tpl")
            if r.get("name", "").lower() in wanted
            and (not folder or r.get("path", "") == f"{folder}/{r.get('name', '')}")]
    return sorted(rows, key=lambda r: r.get("name", "").lower())


def option_rows(session, tag: str) -> list[dict]:
    try:
        rows = sorted(inventory.rows_for(session, tag), key=lambda r: r.get("name", "").lower())
    except Exception:  # noqa: BLE001 - an empty list is a usable form, a crash is not
        return []
    # An uplink portgroup is listed by vCenter beside the real ones and cannot hold a VM.
    return placement.placeable(rows) if tag == "pg" else rows


def option_names(session, tag: str, blank: bool = False) -> list[str]:
    """Every object of a type, by name, for a Choice field.

    A blank first entry means "not specified", which is a real answer: no datastore
    override on a deploy means "wherever the template already is".
    """
    names = sorted({r.get("name", "") for r in option_rows(session, tag) if r.get("name")},
                   key=str.lower)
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


def folder_labels(paths: list[str]) -> list[str]:
    """Folder names for display, with the path kept as the value.

    Two folders can share a name in different branches, so where a name is not unique the
    parent is shown with it — enough to tell them apart, still not the whole path.
    """
    leaves = [p.rsplit("/", 1)[-1] for p in paths]
    out = []
    for path, leaf in zip(paths, leaves, strict=True):
        if not path:
            out.append("")
        elif leaves.count(leaf) > 1:
            parts = [p for p in path.split("/") if p]
            out.append("/".join(parts[-2:]) if len(parts) > 1 else leaf)
        else:
            out.append(leaf)
    return out


def _moref(value) -> str:
    """A reference as its moref, whether it arrived as one or as an object."""
    if value is None:
        return ""
    return getattr(value, "_moId", None) or str(value).rsplit(":", 1)[-1].strip("'")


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


class ComputePicker(ModalScreen[dict | None]):
    """A tree of just the things a VM can be placed on.

    The first version pushed the whole explorer — header, detail pane, its own footer — over
    the form that asked the question. It covered everything, so choosing a target looked
    like the app had restarted rather than like answering a field, and there was no visible
    confirmation that anything had been selected.

    So: a modal, and only the four types that are legal here. Clusters with their hosts,
    resource pools and vApps beneath them, and nothing else — no datastores to scroll past,
    no VMs, no folders. The root resource pool is left out because it *is* the cluster, which
    is the same reason the explorer hides it.
    """

    BINDINGS = [
        Binding("escape,q", "cancel", "cancel", show=False),
    ]

    def __init__(self, session):
        super().__init__()
        self.session = session

    def compose(self) -> ComposeResult:
        with Vertical(id="computepick", classes="pane-modal"):
            yield PaneBar(pane_title("Choose compute"),
                         id="computepick-title", classes="pane-title")
            yield ObjectTree("", id="computetree", classes="pane-body")
            yield PaneBar(
                pane_hints(("⏎", "select"), ("→←", "expand"), ("esc", "cancel")),
                id="computepick-hint", classes="pane-hints",
            )

    def on_mount(self) -> None:
        tree = self.query_one("#computetree", ObjectTree)
        tree.show_root = False
        tree.show_guides = False
        tree.guide_depth = 2
        tree.ICON_NODE = f"{theme.CLOSED} "
        tree.ICON_NODE_EXPANDED = f"{theme.OPEN} "
        self._build(tree)
        tree.focus()

    def _rows(self) -> dict[str, list[dict]]:
        out = {}
        for tag in placement.COMPUTE_TAGS:
            try:
                out[tag] = sorted(inventory.rows_for(self.session, tag),
                                  key=lambda r: r.get("name", "").lower())
            except Exception:  # noqa: BLE001 - a type this account cannot see is not fatal
                out[tag] = []
        return out

    def _build(self, tree) -> None:
        rows = self._rows()

        # The root pool is the cluster wearing a different hat — the explorer hides it for
        # that reason, and offering both is offering the same answer twice. Dropping it
        # alone would strand the vApps beneath it, so its children are re-pointed at the
        # cluster instead.
        clusters = {r["moref"] for r in rows.get("cl", [])}
        reparent = {
            r["moref"]: next(iter(_parent_morefs(r) & clusters))
            for r in rows.get("rp", [])
            if _parent_morefs(r) & clusters
        }
        rows["rp"] = [r for r in rows.get("rp", []) if r["moref"] not in reparent]

        children: dict[str, list[dict]] = {}
        for tag in ("h", "rp", "va"):
            for row in rows.get(tag, []):
                for parent in _parent_morefs(row):
                    children.setdefault(reparent.get(parent, parent), []).append(row)

        def add(node, row: dict) -> None:
            for child in children.get(row["moref"], []):
                branch = node.add(self._label(child), data=child, expand=True)
                # No arrow where there is nothing to open: a host with a triangle beside it
                # reads as a branch someone forgot to expand.
                branch.allow_expand = bool(children.get(child["moref"]))
                add(branch, child)

        for cluster in rows.get("cl", []):
            node = tree.root.add(self._label(cluster), data=cluster, expand=True)
            node.allow_expand = bool(children.get(cluster["moref"]))
            add(node, cluster)

        # A standalone host has no cluster above it, so it would otherwise never appear.
        placed = {r["moref"] for kids in children.values() for r in kids}
        for host in rows.get("h", []):
            if host["moref"] not in placed:
                node = tree.root.add(self._label(host), data=host, expand=True)
                node.allow_expand = False

    def _label(self, row: dict) -> Text:
        out = Text()
        out.append_text(type_marker(row.get("tag", ""), self.app.settings.icons))
        out.append(row.get("name", "?"), style=theme.INK)
        return out

    def on_object_tree_open(self, event) -> None:
        row = event.node.data
        if not row:
            return
        if row.get("tag") not in placement.COMPUTE_TAGS:
            self.notify("pick a cluster, host, resource pool or vApp", severity="warning")
            return
        self.dismiss(row)

    def action_cancel(self) -> None:
        self.dismiss(None)


def _parent_morefs(row: dict) -> set[str]:
    value = row.get("parent")
    items = value if isinstance(value, (list, tuple)) else [value]
    return {ref for ref in (getattr(i, "_moId", None) for i in items if i is not None) if ref}


class ComputeChoice(Choice):
    """The compute field: opens the explorer tree rather than a flat list.

    Compute is the one placement answer with a shape — a pool inside a cluster inside a
    datacenter — and a flat list of forty pools throws that away. It is also the answer the
    other two depend on, so choosing it re-asks what they can offer.
    """

    def __init__(self, label: str, session, *, on_chosen=None, **kw):
        super().__init__(label, [""], **kw)
        self.session = session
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

        self.app.push_screen(ComputePicker(self.session), chosen)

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

    def __init__(self, session, title: str, problem: str = "", default_folder: str = "",
                 networks: list[str] | None = None):
        super().__init__()
        self.session = session
        self.title_text = title
        self.problem = problem
        # The networks the OVF declares, which have to be mapped onto real portgroups. One
        # per NIC the template will have; build_plan refuses without them unless a
        # portgroup happens to share the declared name.
        self.networks = networks or []
        self.nets: dict[str, Choice] = {}
        # Where templates go unless told otherwise — usually a folder that does not exist
        # yet, which is exactly why it has to be offered rather than assumed.
        self.default_folder = default_folder

    def compose(self) -> ComposeResult:
        with Vertical(id="deploy", classes="pane-modal"):
            yield PaneBar(pane_title(self.title_text),
                         id="deploy-title", classes="pane-title")
            with VerticalScroll(id="deploy-body", classes="pane-body"):
                if self.problem:
                    yield Static(Text(f"\n {self.problem}", style=theme.WARNING))
                yield Static(Text("\n PLACEMENT", style=theme.CYAN))
                yield ComputeChoice("compute", self.session, on_chosen=self._compute_chosen,
                                    id="place-compute")
                yield Choice("datastore", [], tag="ds", id="place-datastore")
                folders = vm_folders(self.session)
                rows = [r for r in option_rows(self.session, "f")
                        if folder_root(r.get("path", "")) == "vm"]
                labels = folder_labels(folders)
                if self.default_folder and self.default_folder not in folders:
                    # Offered first and preselected, marked so nobody has to work out that
                    # it is not there yet. The sync creates it.
                    leaf = self.default_folder.rsplit("/", 1)[-1]
                    folders = [self.default_folder, *folders]
                    labels = [f"{leaf}   (created)", *labels]
                    rows = [{"tag": "f", "name": f"{leaf}   (created)",
                             "moref": "", "path": self.default_folder}, *rows]
                yield Choice("folder", folders, value=self.default_folder, labels=labels,
                             rows=rows, tag="f", key="path", id="place-folder")

                if self.networks:
                    yield Static(Text("\n NETWORKS", style=theme.CYAN))
                widest = max((len(n) for n in self.networks), default=16)
                net_w = min(max(widest, 16), NET_LABEL_CAP)
                for declared in self.networks:
                    field = Choice(theme.elide(declared, net_w), [], tag="pg", label_width=net_w)
                    self.nets[declared] = field
                    yield field
            yield PaneBar(
                pane_hints(("^S", "continue"), ("⏎", "choose"), ("tab", "next field"),
                           ("esc", "cancel")),
                id="deploy-hint", classes="pane-hints",
            )

    def on_mount(self) -> None:
        self._compute_chosen(None)

    def _compute_chosen(self, row: dict | None) -> None:
        """Re-offer the datastores and portgroups this compute target can actually see."""
        fill_reachable(self.session, self.query_one("#place-datastore", Choice), row, "ds")
        for declared, field in self.nets.items():
            fill_reachable(self.session, field, row, "pg", keep=True)
            # An exact name match is the obvious answer before asking — the same default
            # build_plan applies, just visible and changeable here.
            if field.value != declared and declared in field.options:
                field.index = field.options.index(declared)
                field.refresh()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_submit(self) -> None:
        compute = self.query_one("#place-compute", ComputeChoice).row
        return self.dismiss({
            **placement.plan_kwargs(compute),
            "datastore": self.query_one("#place-datastore", Choice).value,
            "folder": self.query_one("#place-folder", Choice).value,
            "networks": {declared: field.value
                         for declared, field in self.nets.items() if field.value},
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
        with Vertical(id="deploy", classes="pane-modal"):
            yield PaneBar(
                pane_title(f"Deploy from {self.row.get('name', '?')}"),
                id="deploy-title", classes="pane-title",
            )
            with VerticalScroll(id="deploy-body", classes="pane-body"):
                yield Static(Text(" NAME", style=theme.CYAN))
                yield Input(placeholder="new VM name", id="deploy-name")

                yield Static(Text("\n PLACEMENT", style=theme.CYAN))
                yield ComputeChoice("compute", self.session, on_chosen=self._compute_chosen,
                                    id="deploy-compute")
                yield Choice("datastore", [""], tag="ds", id="deploy-datastore")
                folders = vm_folders(self.session)
                yield Choice("folder", folders, labels=folder_labels(folders),
                             value=self.row.get("path", "").rsplit("/", 1)[0],
                             rows=[r for r in option_rows(self.session, "f")
                                   if folder_root(r.get("path", "")) == "vm"],
                             tag="f", key="path", id="deploy-folder")

                networks = option_names(self.session, "pg", blank=True)
                nics = self._template_nics()
                if nics:
                    yield Static(Text("\n NETWORKS", style=theme.CYAN))
                nic_labels = [current or f"nic {i}" for i, current in enumerate(nics)]
                widest = max((len(label) for label in nic_labels), default=16)
                net_w = min(max(widest, 16), NET_LABEL_CAP)
                for index, current in enumerate(nics):
                    choice = Choice(theme.elide(current, net_w) or f"nic {index}", networks,
                                    value=current, rows=option_rows(self.session, "pg"),
                                    tag="pg", label_width=net_w)
                    # Rebuilt from the compute target once one is chosen.
                    choice.blank = True
                    self.nets[current] = choice
                    yield choice

                properties = self._property_defaults()
                if properties:
                    yield Static(Text("\n OVF PROPERTIES", style=theme.CYAN))
                # Measured, not declared, and capped so one `guestinfo.something.long` key
                # cannot push every field off the pane. The keys here are the full ones —
                # `guestinfo.hostname`, not `hostname` — because this form answers them for
                # a specific deploy and the prefix is what tells two appliances' properties
                # apart.
                width = min(max((len(key) for key, _v, _l in properties), default=0),
                            PROPERTY_KEY_COLUMN)
                for key, value, label in properties:
                    # A property whose name says password is shown as dots. vCenter
                    # promotes such a key to a password type on import for the same reason,
                    # and this screen is read over shoulders and pasted into tickets — the
                    # CLI's dry run already masks them, so the TUI must not be the surface
                    # that prints one.
                    secret = "password" in key.lower()
                    field = Input(value=value, placeholder=label or key, password=secret,
                                  classes="finput")
                    self.props[key] = field
                    # Label left, field right, on one line — the `.field` row every other
                    # form in this app uses. These two were stacked, so each property spent
                    # two lines: a key on one, its box on the next, and a form of eight
                    # properties that could not be read as a set of answers.
                    with Horizontal(classes="field"):
                        name = Static(Text(f" {key:<{width}} :", style=theme.MUTED),
                                      classes="flabel")
                        name.styles.width = width + 4
                        yield name
                        yield field

                yield Static(Text("", style=theme.MUTED))
                yield Toggle("power on when it is created", id="deploy-power")
            yield PaneBar(
                pane_hints(("^S", "deploy"), ("⏎", "choose"), ("tab", "next field"),
                           ("esc", "cancel")),
                id="deploy-hint", classes="pane-hints",
            )

    def on_mount(self) -> None:
        # Start where the template already is. Every one of these answers is legitimate
        # as a blank — "wherever the source is" is what the clone does with no override —
        # but a form that shows a dash for all three makes the operator answer questions
        # vCenter would have answered identically, and gives them nothing to compare a
        # deliberate change against.
        host, datastore = self._source_placement()
        compute = self.query_one("#deploy-compute", ComputeChoice)
        if host is not None:
            compute.row = host
            compute.options = [host.get("name", "")]
            compute.index = 0
            compute.refresh()
        self._compute_chosen(host)
        if datastore:
            field = self.query_one("#deploy-datastore", Choice)
            if datastore in field.options:
                field.index = field.options.index(datastore)
                field.refresh()
        self.query_one("#deploy-name", Input).focus()

    def _source_placement(self) -> tuple[dict | None, str]:
        """Where the template itself lives: the host running it, and its datastore.

        The host rather than the cluster: a template is registered on one, and `placement`
        narrows the datastores and portgroups to what that host can actually reach — which
        is the same narrowing a clone is subject to. Read from the row where it is there
        and from the object otherwise, and never fatal: a form that refuses to open
        because a default could not be worked out is worse than one that opens blank.
        """
        host_ref = _moref(self.row.get("runtime.host"))
        if not host_ref and self.source is not None:
            with contextlib.suppress(Exception):
                host_ref = _moref(getattr(getattr(self.source, "runtime", None), "host", None))
        host = None
        if host_ref:
            host = next((r for r in inventory.rows_for(self.session, "h")
                         if r["moref"] == host_ref), None)

        datastore = ""
        with contextlib.suppress(Exception):
            stores = list(getattr(self.source, "datastore", None) or [])
            if stores:
                by_ref = {r["moref"]: r.get("name", "")
                          for r in inventory.rows_for(self.session, "ds")}
                datastore = by_ref.get(stores[0]._moId, "")
        return host, datastore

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
    @guarded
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
            # Never the guard's retry: a deploy that got as far as creating the VM and
            # then lost the socket would be run a second time and make two.
            self.app.call_from_thread(self._deploy_done, answers["name"],
                                      remade(self, exc) or str(exc), True)
            return
        session.invalidate("vm")
        self.app.call_from_thread(self._deploy_done, answers["name"], "", False)
