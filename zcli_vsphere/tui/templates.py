"""Template manager screen: the catalog above, its property sheet below.

The catalog is local configuration rather than vSphere rows, so this cannot reuse the
generic list widget — but it deliberately keeps the same chrome, gutters and key hints so
it does not read as a different application.
"""

from __future__ import annotations

import contextlib

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import DataTable, Input, Static

from .. import config, importer, ovf, theme
from ..errors import fault_text
from ..objects import human_bytes, plural
from ..vsphere import env_of
from . import actions as action_table
from .deploy import DeployRunner
from .panes import progress_bar
from .resilient import guarded, remade, transient
from .widgets import (
    SPIN_INTERVAL,
    Choice,
    HeaderBar,
    KeyHints,
    PaneBar,
    Toggle,
    pane_hints,
    pane_title,
    spinner_frame,
)

ASK = "ask at deploy"


def _is_secret(key: str) -> bool:
    return "password" in key.lower() or "secret" in key.lower()


def _transfer(app, plan, job) -> None:
    """Run one import, writing state into the job as it goes.

    Deliberately writes to a plain object rather than calling into widgets: by the time a
    progress update arrives the screen that started it may not exist any more.
    """
    from .. import importer

    session = app.session
    job.state = "transferring"

    def on_progress(progress) -> None:
        job.percent = progress.percent
        job.sent = progress.sent
        job.total = progress.total or job.total
        job.rate = progress.rate
        job.item = progress.item
        job.method = progress.method

    try:
        if plan.replaces is not None:
            importer.replace_template(
                session, plan,
                lambda: importer.import_ova(session, plan, on_progress=on_progress),
            )
            job.message = "replaced"
        else:
            importer.import_ova(session, plan, on_progress=on_progress)
            job.message = "created"
    except Exception as exc:  # noqa: BLE001 - a failed transfer is reported, not raised
        job.state = "failed"
        job.message = str(exc)
        return

    job.state = "done"
    job.percent = 100.0
    session.invalidate("tpl")


def progress_line(name: str, progress) -> str:
    """One line of transfer state.

    Lives at module level so it can be tested: the first sync attempt died on
    ``'Progress' object has no attribute 'stage'`` — a field I invented — and nothing
    caught it because the formatting was buried in a closure inside a worker thread.
    """
    item = f"{progress.item}  " if progress.item else ""
    return (
        f"{name}  {item}{progress.percent:>3.0f}%  "
        f"{human_bytes(progress.sent)} / {human_bytes(progress.total)}  "
        f"{human_bytes(progress.rate)}/s  via {progress.method}"
    )


# The ON ENV column of the template list: a sync's bar and rate are drawn into it, so the
# bar's width is read off this rather than guessed beside it.
ENV_CELL_WIDTH = 30

def confirm_spec(plans, env: str, *, force: bool, problems: list[str]) -> tuple:
    """What the sync confirmation says: title, consequence, and the detail rows.

    Separated from the screen for the same reason ``progress_line`` is — this is the last
    thing shown before a gigabyte moves, and it should be checkable without a vCenter.
    """
    existing = [p for p in plans if p.replaces is not None]
    first = plans[0]
    total = sum(p.template.size or 0 for p in plans)

    details = [("upload", f"{human_bytes(total)}"
                          + (f"  across {len(plans)} templates" if len(plans) > 1 else ""))]
    if len(plans) > 1:
        # Named, not just counted: "3 templates" is not something you can check.
        # Whole: `zcli_field` wraps a long value, and a list of names cut at 52 was a
        # list of names you could not check.
        details.append(("templates", ", ".join(p.template.name for p in plans)))
    details += [
        ("folder", first.folder_path + ("" if first.folder_exists else "   (created)")),
        ("datastore", first.datastore.name),
        ("transfer", first.method),
    ]

    # A same-named template somewhere else is not a collision and is not a reason to
    # refuse — but it is the thing the operator will otherwise find out about later.
    others = [path for p in plans for path in getattr(p, "elsewhere", ())]
    if others:
        details.append(("note", f"a different {first.entity_name} exists at "
                                f"{others[0]}" + (f" (+{len(others) - 1} more)"
                                                  if len(others) > 1 else "")))

    # The replace is the one thing here that destroys, so it is said in the same words the
    # command line says it, and the names it happens to go in the detail column, not into
    # the sentence.
    consequence = ""
    if existing:
        consequence = importer.REPLACE_CONSEQUENCE
        details.append(("replaces", ", ".join(p.entity_name for p in existing)))
    if problems:
        consequence += ("  ·  " if consequence else "") + f"skipping {len(problems)}"

    title = (f"{'force-sync' if force else 'sync'} "
             f"{first.template.name if len(plans) == 1 else f'{len(plans)} templates'} → {env}")
    return title, consequence, details


# The property key column's ceiling, shared with the deploy form so the catalog sheet and
# the form that fills it in cannot drift into two different shapes.
PROPERTY_KEY_COLUMN = 34


class TemplateForm(ModalScreen[dict | None]):
    """Add or edit a catalog entry.

    The name is fixed once set: it is the key the catalog is stored under and the name the
    template takes on the vCenter, so renaming here would silently orphan a synced copy.
    """

    BINDINGS = [
        Binding("escape", "cancel", "cancel", show=False),
        Binding("ctrl+s", "submit", "save", show=False),
    ]

    def __init__(self, existing: config.Template | None = None):
        super().__init__()
        self.existing = existing

    # (id, label, placeholder) — the name only when there is not one already, because it
    # is the key the catalog stores this under and renaming would orphan a synced copy.
    FIELDS = (
        ("tpl-name", "Name", "zbox-13.6"),
        ("tpl-url", "OVA url", "https://host/path.ova   or   file:///path/to.ova"),
        ("tpl-desc", "Description", "optional"),
    )

    def compose(self) -> ComposeResult:
        title = f"Edit {self.existing.name}" if self.existing else "Add a template"
        with Vertical(id="tplform", classes="pane-modal"):
            yield PaneBar(pane_title(title), classes="pane-title")
            with Vertical(id="tplform-body", classes="pane-body"):
                for field_id, label, placeholder in self.FIELDS:
                    if field_id == "tpl-name" and self.existing is not None:
                        continue
                    # Label left, field right — the same row shape as the environment
                    # form and the property sheet. Stacking them spent a line on a word.
                    with Horizontal(classes="field"):
                        yield Static(Text(f" {label}", style=theme.MUTED), classes="flabel")
                        yield Input(
                            value=self._existing_value(field_id),
                            placeholder=placeholder,
                            id=field_id,
                            classes="finput",
                        )
                yield Static(
                    Text("\n  saving reads the OVF descriptor — about 2 MB, not the whole "
                         "OVA — and goes straight to its properties", style=theme.MUTED),
                    id="tplform-note",
                )
            yield PaneBar(
                pane_hints(("⏎", "save"), ("^S", "save"), ("tab", "next field"),
                           ("esc", "cancel")),
                classes="pane-hints",
            )

    def _existing_value(self, field_id: str) -> str:
        if self.existing is None:
            return ""
        return {"tpl-url": self.existing.url,
                "tpl-desc": self.existing.description}.get(field_id, "")

    def on_mount(self) -> None:
        first = "#tpl-url" if self.existing else "#tpl-name"
        self.query_one(first, Input).focus()

    def on_input_submitted(self, _event) -> None:
        self.action_submit()

    def action_submit(self) -> None:
        url = self.query_one("#tpl-url", Input).value.strip()
        name = (self.existing.name if self.existing
                else self.query_one("#tpl-name", Input).value.strip())
        if not name or not url:
            self.query_one("#tpl-url" if name else "#tpl-name", Input).focus()
            return
        self.dismiss({
            "name": name,
            "url": url,
            "description": self.query_one("#tpl-desc", Input).value.strip(),
        })

    def action_cancel(self) -> None:
        self.dismiss(None)



class PropertyForm(ModalScreen[dict | None]):
    """Every configurable OVF property on one screen.

    One property per keystroke-and-dialog was the first design and it was miserable: eight
    properties meant eight round trips through a picker. They are answered together in
    practice — hostname, address, gateway and DNS are one decision — so they are edited
    together here. Tab moves, Enter saves the lot.
    """

    BINDINGS = [
        Binding("escape", "cancel", "cancel", show=False),
        Binding("ctrl+s", "submit", "save", show=False),
    ]

    def __init__(self, template: config.Template):
        super().__init__()
        self.template = template
        self.editable = [p for p in template.properties if p.user_configurable]

    def compose(self) -> ComposeResult:
        with Vertical(id="propform", classes="pane-modal"):
            yield PaneBar(
                pane_title(f"{self.template.name} · OVF properties"), classes="pane-title")
            with VerticalScroll(id="propform-body", classes="pane-body"):
                if not self.editable:
                    yield Static(Text("\n  this OVA has no configurable properties\n",
                                      style=theme.MUTED))
                else:
                    # A standing note belongs in the body; the footer is for keys, and
                    # this sat there in the shape of the busy sentence.
                    yield Static(Text("  an empty field is asked for at deploy",
                                      style=theme.MUTED))
                # Measured from the keys, capped so one long key cannot leave a field two
                # cells wide. The deploy form does the same with the full keys; this one
                # shows `short_key`, so the two columns differ in width and agree in shape.
                width = min(max((len(p.short_key) for p in self.editable), default=0) + 2,
                            PROPERTY_KEY_COLUMN)
                for index, prop in enumerate(self.editable):
                    # Label left, field right, on one line — the shape every other form in
                    # this app uses, and the reason it can show twice as many properties
                    # in the same pane. Stacking the label above the field spent a line on
                    # something eight characters wide.
                    with Horizontal(classes="field"):
                        label = Static(self._label(prop, width), classes="flabel")
                        label.styles.width = width + 4
                        yield label
                        yield self._field(prop, index)
            yield PaneBar(
                pane_hints(("⏎", "save"), ("^S", "save"), ("tab", "next field"),
                           ("esc", "cancel")),
                classes="pane-hints",
            )

    def _field(self, prop, index: int):
        """The widget the property's own type asks for.

        The descriptor says what a property is, so the form should not make the operator
        read it and translate. A boolean is a toggle, an enumeration is the same picker
        the rest of the app uses, and everything else is a text field — which is why the
        `type` column that used to sit beside every row is gone: it was telling you what
        the widget now shows you.
        """
        if prop.is_boolean:
            return Toggle(
                "", value=str(prop.value or prop.ova_default or "").lower() == "true",
                id=f"prop-{index}",
            )
        if prop.choices:
            return Choice(
                "", list(prop.choices),
                value=prop.value or prop.ova_default or prop.choices[0],
                id=f"prop-{index}",
            )
        return Input(
            value=prop.value or "",
            # The OVA's own default is the placeholder, so an empty field visibly means
            # "whatever the OVA ships with".
            placeholder=prop.ova_default or ASK,
            # The catalog sheet masks secrets; the editor has to agree, or the one screen
            # you open to fill in a password is the one that shows it.
            password=_is_secret(prop.key),
            id=f"prop-{index}",
            classes="finput",
        )

    def _label(self, prop, width: int) -> Text:
        """The key, padded to the column, then the colon that pairs it with its field.

        The colon is what makes a column of keys read as a column of *questions*: without
        it the two columns are two lists that happen to be side by side, which is exactly
        how the deploy form's stacked version read before it was put on one line.
        """
        marked = f"{prop.short_key} ●" if _is_secret(prop.key) else prop.short_key
        out = Text(f" {marked:<{width}}", style=theme.INK)
        out.append(" :", style=theme.MUTED)
        return out

    def on_mount(self) -> None:
        if self.editable:
            # Untyped: the first property is not necessarily a text field any more, and
            # asking for an `Input` raised `WrongType` on any OVA whose first configurable
            # property happens to be a boolean.
            self.query_one("#prop-0").focus()

    def on_input_submitted(self, _event) -> None:
        # Enter anywhere in the form saves it: the fields are one decision, not eight.
        self.action_submit()

    def action_submit(self) -> None:
        values = {}
        for index, prop in enumerate(self.editable):
            widget = self.query_one(f"#prop-{index}")
            if prop.is_boolean:
                # `True`/`False`, which is what vCenter accepts — not the OVF spec's
                # lowercase spelling, which `CreateImportSpec` refuses outright. One
                # answer for both surfaces, in `OvfProperty.as_vsphere`.
                values[prop.key] = prop.as_vsphere("true" if widget.value else "false")
                continue
            text = str(widget.value or "").strip()
            values[prop.key] = text or None
        self.dismiss(values)

    def action_cancel(self) -> None:
        self.dismiss(None)


class TemplateScreen(DeployRunner, Screen):
    """``7`` — the OVA catalog and the values you have pre-answered."""

    BINDINGS = [
        # Catalog CRUD keeps the letters it has everywhere else; everything that touches a
        # vCenter — sync, deploy, unsync — is an operation and lives behind `x`, next to the
        # operations on every other kind of object.
        Binding("r", "refresh_view", "refresh", show=False),
        Binding("escape,q", "leave", "back", show=False),
        Binding("a", "add", "add", show=False),
        Binding("e", "edit", "edit", show=False),
        Binding("d", "delete", "delete", show=False),
        Binding("x", "operations", "actions", show=False),
        Binding("space", "toggle_select", "select", show=False),
        Binding("ctrl+a", "select_all", "select all", show=False),
    ]

    # (key inside the pane, label, method) — the operations this screen offers.
    OPERATIONS = (
        ("s", "sync to this environment", "action_sync"),
        ("f", "force sync (replaces)", "action_force_sync"),
        ("d", "deploy a VM from it", "action_deploy"),
        ("u", "unsync (remove from vCenter)", "action_unsync"),
        ("p", "set a property value", "action_set_prop"),
        ("r", "refresh from its URL", "action_refresh_url"),
    )

    def __init__(self, **kw):
        super().__init__(**kw)
        # One repaint after the last job finishes, so no row is left stopped mid-bar.
        self._was_running = False
        self._on_env: set[str] = set()
        # Template names, not rows: the table is rebuilt constantly and indices move.
        self.selected: set[str] = set()

    def compose(self) -> ComposeResult:
        yield HeaderBar(self.app.session, id="header")
        with Vertical(id="body"):
            catalog = Vertical(classes="pane", id="catalogpane")
            catalog.border_title = "Template catalog"
            with catalog:
                yield DataTable(id="catalog", cursor_type="row", zebra_stripes=False)
            sheet = Vertical(classes="pane", id="sheetpane")
            sheet.border_title = "OVF properties"
            with sheet:
                yield Static(id="sheet")
        yield Static(id="result")
        yield KeyHints(
            [
                ("x", "actions"), ("a", "add"), ("e", "edit"), ("d", "delete"),
                ("space", "select"), ("^A", "all"), ("r", "refresh"), ("q/esc", "back"),
            ],
            id="hints",
        )

    def on_mount(self) -> None:
        table = self.query_one("#catalog", DataTable)
        table.add_column("", width=3)
        for header, width in (
            ("NAME", 20),
            ("SIZE", 9),
            ("PROPS", 6),
            ("DEFAULTS", 9),
            ("CACHED", 8),
        ):
            table.add_column(Text(header, style=theme.MUTED), width=width)
        # Keyed, because the tick updates this one column in place rather than rebuilding
        # the table — a full reload would re-read the encrypted config and the inventory
        # twice a second for a moving bar.
        table.add_column(Text("ON ENV", style=theme.MUTED), width=ENV_CELL_WIDTH, key="onenv")
        self.reload()
        # Jobs write into plain objects from a worker thread, so the screen samples them.
        # Half a second is smooth enough for a bar and costs nothing: it is a dict read,
        # not an API call.
        self.set_interval(0.5, self._tick)
        # Faster than the sampler, and only for the spinner: a planning job has no
        # progress to show, so half a second between frames would read as a stutter.
        self.set_interval(SPIN_INTERVAL, self._spin)

    def _spin(self) -> None:
        """Repaint only while something is planning — the state with no bar to watch."""
        if any(job.state == "planning" for job in self.app.sync_jobs.jobs.values()):
            self._repaint_jobs()

    def _repaint_jobs(self) -> None:
        """Redraw the transfer cell of every template that has a job against it."""
        table = self.query_one("#catalog", DataTable)
        env = env_of(self.app.session)
        for tpl in self._templates:
            if self.app.sync_jobs.get(tpl.name, env) is None:
                continue
            with contextlib.suppress(Exception):  # the row may have gone in the meantime
                table.update_cell(tpl.name, "onenv",
                                  self._env_cell(tpl.name, tpl.name in self._on_env))

    def _tick(self) -> None:
        running = self.app.sync_jobs.running()
        if not running and not self._was_running:
            return

        if self._was_running and not running:
            # A job just finished: one full reload picks up the new synced state.
            self._was_running = False
            self.reload()
            return

        self._was_running = True
        self._repaint_jobs()

    def reload(self) -> None:
        cfg = config.load()
        self._templates = list(cfg.templates.values())

        # Only ask the vCenter which templates exist if one is reachable: the catalog is
        # meant to be usable with no environment connected.
        #
        # In *our* folder, not anywhere. A same-named template built by something else is
        # not this catalog's copy, and calling it synced is both a lie and a loaded gun:
        # `d` on that row deletes what this set says is there.
        on_env: set[str] = set()
        self._on_other: dict[str, list[str]] = {}
        with contextlib.suppress(Exception):
            on_env, self._on_other = importer.synced_names(self.app.session, cfg)
        self._on_env = on_env

        table = self.query_one("#catalog", DataTable)
        table.clear()
        for tpl in self._templates:
            configurable = [p for p in tpl.properties if p.user_configurable]
            chosen = [p for p in configurable if p.value is not None]
            cached = config.cache_dir() / f"{tpl.name}.ova"
            synced = tpl.name in on_env
            table.add_row(
                self._gutter(tpl.name),
                Text(tpl.name, style=theme.INK),
                Text(human_bytes(tpl.size), justify="right"),
                Text(str(len(tpl.properties)), justify="right"),
                Text(f"{len(chosen)}/{len(configurable)}" if configurable else theme.DASH,
                     justify="right"),
                Text(human_bytes(cached.stat().st_size) if cached.exists() else theme.DASH,
                     justify="right"),
                self._env_cell(tpl.name, synced),
                key=tpl.name,
            )
        self._show(self._current())

    def _gutter(self, name: str) -> Text:
        mark = theme.CHECK if name in self.selected else " "
        return Text(f"[{mark}]", style=theme.AMBER if name in self.selected else theme.MUTED)

    def action_toggle_select(self) -> None:
        tpl = self._current()
        if tpl is None:
            return
        self.selected.symmetric_difference_update({tpl.name})
        table = self.query_one("#catalog", DataTable)
        cursor = table.cursor_row
        self.reload()
        # Advance, so marking a run of templates is one key repeated.
        table.move_cursor(row=min(cursor + 1, len(self._templates) - 1))

    def action_select_all(self) -> None:
        """One key both ways: select everything, or clear when everything is selected."""
        names = {t.name for t in self._templates}
        self.selected = set() if self.selected >= names else names
        self.reload()

    def _targets(self) -> list[str]:
        """What an action applies to: the selection, or the row under the cursor."""
        if self.selected:
            return [t.name for t in self._templates if t.name in self.selected]
        tpl = self._current()
        return [tpl.name] if tpl is not None else []

    def _env_cell(self, name: str, synced: bool) -> Text:
        """What this template is doing on the connected environment, right now.

        A transfer in progress belongs on the row it is transferring, not in a status line:
        several can run at once, and a single line can only ever describe one of them.
        """
        job = self.app.sync_jobs.get(name, env_of(self.app.session))

        if job is not None and job.state == "transferring":
            # The ON ENV column is thirty cells; the rate beside the bar takes eleven and
            # the percentage five, and the bar has the rest — read off the column, not a
            # ten somebody picked.
            cell = progress_bar(job.percent, ENV_CELL_WIDTH - 11 - 5, settings=self.app.settings)
            cell.append(f" {human_bytes(job.rate)}/s", style=theme.RATE)
            return cell
        if job is not None and job.state == "planning":
            # The one state with nothing to measure — no bytes yet, no percentage — which
            # is exactly where a turning spinner earns its place.
            cell = spinner_frame()
            cell.append(" planning", style=theme.CYAN)
            return cell
        if job is not None and job.state == "failed":
            return Text(f"{theme.FAIL} {job.message}", style=theme.RED)

        if synced:
            return Text(f"{theme.OK} synced", style=theme.GREEN)
        # Not ours, but worth saying so: a bare dash beside a template the operator can
        # see in the vSphere client reads as a bug in this tool rather than as the
        # deliberate answer it is.
        if getattr(self, "_on_other", {}).get(name):
            return Text(f"{theme.WARN} elsewhere", style=theme.ORANGE)
        return Text(theme.DASH, style=theme.MUTED)

    def _current(self) -> config.Template | None:
        table = self.query_one("#catalog", DataTable)
        if not self._templates or not 0 <= table.cursor_row < len(self._templates):
            return None
        return self._templates[table.cursor_row]

    def on_data_table_row_highlighted(self, _event) -> None:
        self._show(self._current())

    def _show(self, tpl: config.Template | None) -> None:
        pane = self.query_one("#sheetpane")
        body = self.query_one("#sheet", Static)
        if tpl is None:
            pane.border_title = "OVF properties"
            body.update(Text("  the catalog is empty   [a to add an OVA]", style=theme.MUTED))
            return

        pane.border_title = f"{tpl.name} · OVF properties"
        out = Text()
        # Measured over the properties about to be shown: `guestinfo.*` keys run past
        # twenty-four and a value past twenty was cut as if it ended there.
        key_w = max((len(prop.key) for prop in tpl.properties), default=0) + 2
        value_w = max((len("••••••••" if _is_secret(p.key) else str(p.value or ASK))
                       for p in tpl.properties), default=0) + 2
        for prop in tpl.properties:
            secret = _is_secret(prop.key)
            out.append(f" {prop.key:<{key_w}}",
                       style=theme.INK if prop.user_configurable else theme.MUTED)
            # The type column is gone. `string` against nine keys out of ten told nobody
            # anything, and where it is *not* a string the value says so better than the
            # word does: a toggle reads true/false and an enumeration lists its options.
            if prop.value is None:
                out.append(f"{ASK:<{value_w}}", style=theme.ORANGE)
            else:
                out.append(f"{'••••••••' if secret else prop.value:<{value_w}}", style=theme.AMBER)
            if prop.choices:
                out.append(f"one of: {', '.join(prop.choices)}\n", style=theme.MUTED)
            else:
                out.append(f"ova: {prop.ova_default or theme.DASH}\n", style=theme.MUTED)
        if not tpl.properties:
            out.append("  no properties recorded\n", style=theme.MUTED)
        body.update(out)

    # ── catalog CRUD ─────────────────────────────────────────────────────────
    def action_add(self) -> None:
        self.app.push_screen(TemplateForm(), self._save_new)

    def action_edit(self) -> None:
        tpl = self._current()
        if tpl is None:
            self._say("nothing to edit   [a to add a template]", True)
            return
        self.app.push_screen(TemplateForm(tpl), lambda spec: self._save_edit(tpl, spec))

    def _save_new(self, spec: dict | None) -> None:
        if not spec:
            return
        cfg = config.load()
        if spec["name"] in cfg.templates:
            self._say(f"{spec['name']} is already in the catalog   [e to edit it]", True)
            return
        tpl = config.Template(name=spec["name"], url=spec["url"],
                              description=spec["description"])
        cfg.templates[tpl.name] = tpl
        config.save(cfg)
        self.reload()
        # Read the descriptor, then open the property sheet: adding an OVA and answering
        # its properties is one task, so it is one flow.
        self._read_descriptor(tpl.name, then_edit=True)

    def _save_edit(self, tpl: config.Template, spec: dict | None) -> None:
        if not spec:
            return
        cfg = config.load()
        entry = cfg.templates.get(tpl.name)
        if entry is None:
            self._say(f"{tpl.name} is no longer in the catalog", True)
            return
        url_changed = entry.url != spec["url"]
        entry.url = spec["url"]
        entry.description = spec["description"]
        config.save(cfg)
        self.reload()
        # A new URL means the recorded properties describe the old OVA, which is exactly
        # the state that makes a deploy fail with a confusing message much later.
        if url_changed:
            self._read_descriptor(tpl.name, then_edit=True)
            return
        self._say(f"saved {tpl.name}")

    def action_delete(self) -> None:
        tpl = self._current()
        if tpl is None:
            return
        from .detail import ConfirmActionScreen

        self.app.push_screen(
            ConfirmActionScreen(
                f"remove {tpl.name} from the local catalog",
                importer.FORGET_CONSEQUENCE,
            ),
            lambda ok: self._delete(tpl.name) if ok else None,
        )

    def action_unsync(self) -> None:
        """Delete the synced copy from the connected environment, keeping the catalog."""
        tpl = self._current()
        if tpl is None:
            return
        if self.app.session is None:
            self._say("connect to an environment first   [^E to switch]", True)
            return

        from .. import importer
        from .detail import ConfirmActionScreen

        row = importer.find_synced(self.app.session, tpl.name)
        if row is None:
            self._say(f"{tpl.name} is not on {self.app.session.env.name}", True)
            return

        # The row is read straight after a sync invalidated the cache, so its path may not
        # be indexed yet. A confirmation that says "delete the template at  " is worse than
        # one that names nothing, so fall back to the path index and then to the moref.
        where = row.get("path") or self.app.session.path(row["moref"]) or row["moref"]
        self.app.push_screen(
            ConfirmActionScreen(
                f"delete {tpl.name} from {self.app.session.env.name}",
                importer.DESTROY_TEMPLATE_CONSEQUENCE,
                [("at", where)],
                destructive=True,
            ),
            lambda ok: self._start_unsync(tpl.name) if ok else None,
        )

    def _start_unsync(self, name: str) -> None:
        self._say(f"deleting {name} from {self.app.session.env.name} …")
        self._run_unsync(name)

    @work(thread=True, exclusive=True, group="unsync")
    @guarded
    def _run_unsync(self, name: str) -> None:
        from .. import importer

        try:
            result = importer.unsync_template(self.app.session, name)
        except Exception as exc:  # noqa: BLE001 - refusals are reported, not raised
            self.app.call_from_thread(self._say, remade(self, exc) or str(exc), True)
            return
        self.app.call_from_thread(self._after_unsync, result)

    def _after_unsync(self, message: str) -> None:
        self.app.session.invalidate("tpl")
        self.reload()
        self._say(message)

    def _delete(self, name: str) -> None:
        cfg = config.load()
        cfg.templates.pop(name, None)
        config.save(cfg)
        self.reload()
        self._say(f"removed {name} from the catalog")

    def action_set_prop(self) -> None:
        """Pre-answer the OVF properties, which is the point of the catalog."""
        tpl = self._current()
        if tpl is None:
            return
        if not tpl.properties:
            self._say(f"{tpl.name} has no properties recorded   [R to read them]", True)
            return
        self._edit_properties(tpl.name)

    def _edit_properties(self, name: str) -> None:
        cfg = config.load()
        tpl = cfg.templates.get(name)
        if tpl is None:
            return
        self.app.push_screen(
            PropertyForm(tpl), lambda values: self._save_properties(name, values)
        )

    def _save_properties(self, name: str, values: dict | None) -> None:
        if values is None:
            return
        cfg = config.load()
        tpl = cfg.templates.get(name)
        if tpl is None:
            return
        for prop in tpl.properties:
            if prop.key in values:
                prop.value = values[prop.key]
        config.save(cfg)
        self.reload()
        answered = sum(1 for v in values.values() if v)
        self._say(f"{name}: {answered} of {len(values)} properties answered")

    # ── the descriptor ───────────────────────────────────────────────────────
    def action_refresh_url(self) -> None:
        tpl = self._current()
        if tpl is None:
            return
        self._read_descriptor(tpl.name)

    def _read_descriptor(self, name: str, *, then_edit: bool = False) -> None:
        self._say(f"reading {name} descriptor …")
        self._fetch_descriptor(name, then_edit)

    @work(thread=True, exclusive=True, group="descriptor")
    @guarded
    def _fetch_descriptor(self, name: str, then_edit: bool = False) -> None:
        """Reading an OVF descriptor is an HTTP range request, so it must not block the UI."""
        cfg = config.load()
        tpl = cfg.templates.get(name)
        if tpl is None:
            return
        try:
            descriptor = ovf.fetch(tpl.url)
        except Exception as exc:  # noqa: BLE001 - a bad URL is a normal outcome here
            self.app.call_from_thread(
                self._say, f"cannot read {name}: {fault_text(exc)}", True)
            return

        appeared, vanished = ovf.merge_into(tpl, descriptor)
        config.save(cfg)
        note = f"read {name}: {len(tpl.properties)} properties"
        if appeared:
            note += f" · new: {', '.join(appeared[:3])}"
        if vanished:
            note += f" · gone: {', '.join(vanished[:3])}"
        self.app.call_from_thread(self._after_descriptor, name, note, then_edit)

    def _after_descriptor(self, name: str, note: str, then_edit: bool) -> None:
        self.reload()
        self._say(note)
        if then_edit:
            self._edit_properties(name)

    # ── sync ─────────────────────────────────────────────────────────────────
    # ── deploy ───────────────────────────────────────────────────────────────
    def action_deploy(self) -> None:
        """Deploy from the template in hand, and only ask which one when it is ambiguous.

        Offered from the catalog screen because that is where an operator already is after
        syncing — the alternative was finding the template in the explorer, which is a
        different screen for the same thought.

        Reported: with a template under the cursor, `x` then `d` asked *which template*.
        Every other operation on this screen applies to `_targets()` — the selection, or
        the row under the cursor — and this one alone ignored both and opened a picker over
        the whole catalog. A pane opened on a row and then asking which row reads as a pane
        that lost the row, and the answer to "which one" was on screen behind it.

        The picker is still right when the question is real: several templates selected, or
        no row to be on.
        """
        from .deploy import DeployForm, synced_rows
        from .detail import ChildPicker

        session = self.app.session
        if session is None:
            self._say("connect to an environment first   [^E to switch]", True)
            return
        rows = synced_rows(session, config.load().templates)
        if not rows:
            self._say(f"nothing synced to {session.env.name} yet   [s to sync]", True)
            return

        def chosen(row: dict | None) -> None:
            if row is None:
                return
            self.app.push_screen(
                DeployForm(session, row),
                lambda answers: self._start_deploy(row, answers) if answers else None,
            )

        targets = self._targets()
        wanted = {name.lower() for name in targets}
        if targets:
            here = [row for row in rows if row.get("name", "").lower() in wanted]
            if not here:
                # Named rather than quietly offering a different template: the operator
                # asked to deploy *this* one, and the reason it cannot is the sync.
                self._say(f"{', '.join(sorted(targets))} is not synced to "
                          f"{session.env.name} yet   [s to sync]", True)
                return
            if len(targets) == 1:
                # One template in hand and it is here: nothing to ask.
                chosen(here[0])
                return
            # Several selected. Ask, and ask over the selection rather than over the
            # catalog — and ask even where only one of them turns out to be synced, since
            # deploying from that one silently would be answering a question the operator
            # did not know had been narrowed.
            rows = here

        self.app.push_screen(
            ChildPicker(session.env.name, [("tpl", rows)], subtitle="deploy which template?"),
            chosen,
        )

    def _start_deploy(self, row: dict, answers: dict) -> None:
        self._say(f"deploying {answers['name']} from {row.get('name', '?')} …")
        self._run_deploy(row, answers)

    def _deploy_done(self, name: str, problem: str, failed: bool) -> None:
        if failed:
            self._say(f"deploy failed: {problem}", True)
            return
        self._say(f"{theme.OK} {name} deployed")
        # The catalog table does not list VMs, so nothing here needs redrawing — but the
        # cached VM rows do, or the explorer would not show what was just created.
        self.app.session.invalidate("vm")

    def action_operations(self) -> None:
        """The catalog's own operations, in the same pane every object type uses.

        Titled with what the operations will actually apply to, which is `_targets()`: the
        selection where there is one, the row under the cursor otherwise. It used to say
        `templates`, which is the screen's name and reads as *all of them* — the same
        reading that made `d` asking which template look like the pane had lost its row.
        """
        from .detail import ActionScreen

        entries = [action_table.ScreenAction(*op) for op in self.OPERATIONS]
        targets = self._targets()
        subject = (targets[0] if len(targets) == 1 else
                   plural(len(targets), "template") if targets else "templates")
        self.app.push_screen(
            ActionScreen({"name": subject, "tag": "tpl"}, entries),
            lambda op: getattr(self, op.method)() if op else None,
        )

    def action_sync(self) -> None:
        self._plan(force=False)

    def action_force_sync(self) -> None:
        self._plan(force=True)

    def _plan(self, *, force: bool) -> None:
        names = self._targets()
        if not names:
            return
        if self.app.session is None:
            self._say("connect to an environment first   [^E to switch]", True)
            return
        env = env_of(self.app.session)
        if any(self.app.sync_jobs.busy_with(name, env) for name in names):
            self._say("one of those is already syncing", True)
            return
        self._say(f"planning {len(names)} template{'s' if len(names) > 1 else ''} …")
        self._build_plans(names, force)

    @work(thread=True, exclusive=True, group="sync")
    @guarded
    def _build_plans(self, names: list[str], force: bool,
                     placement: dict | None = None) -> None:
        from .. import importer

        session = self.app.session
        cfg = config.load()
        placement = placement or {}
        plans, problems, ambiguous = [], [], ""
        for name in names:
            tpl = cfg.templates.get(name)
            if tpl is None:
                continue
            try:
                datacenter = session.datacenter_name()
                folder = placement.get("folder") or config.template_folder_for(
                    cfg, session.env, datacenter
                )
                # build_plan auto-selects placement only where there is exactly one
                # candidate, and refuses otherwise rather than guessing which of nine
                # datastores a template lands on. Where it refuses, we ask.
                plans.append(importer.build_plan(
                    session, tpl, folder_path=folder,
                    # cluster / pool / host, whichever kind of compute was chosen.
                    cluster=placement.get("cluster") or None,
                    pool=placement.get("pool") or None,
                    host=placement.get("host") or None,
                    datastore=placement.get("datastore") or None,
                    network_map=placement.get("networks") or None,
                ))
            except Exception as exc:  # noqa: BLE001
                if transient(exc):
                    raise  # planning is a read: the guard reconnects and plans again
                message = str(exc)
                # Both refusals mean the same thing: vCenter offers more than one answer
                # and will not pick for us. A network needs choosing as much as a datastore
                # does, and on a vCenter with thirty-six portgroups it needs it more.
                unresolved = "choose one" in message or "no network chosen" in message
                if unresolved and not placement:
                    ambiguous = message.split("\n")[0]
                problems.append(f"{name}: {message}")
        if ambiguous:
            self.app.call_from_thread(self._ask_placement, names, force, ambiguous)
            return
        self.app.call_from_thread(self._confirm_sync, plans, problems, force)

    def _ask_placement(self, names: list[str], force: bool, problem: str) -> None:
        """Ask once, and apply the answer to every template in this sync.

        Asking per template would be the same question repeated: a batch is going to one
        vCenter, and nobody spreads five templates across five datastores on purpose.
        """
        from .deploy import PlacementForm

        def chosen(answers: dict | None) -> None:
            if answers is None:
                self._say("sync cancelled")
                return
            self._say(f"planning {len(names)} template{'s' if len(names) > 1 else ''} …")
            self._build_plans(names, force, answers)

        cfg = config.load()
        session = self.app.session
        self.app.push_screen(
            PlacementForm(
                session, f"sync → {session.env.name}", problem,
                default_folder=config.template_folder_for(
                    cfg, session.env, session.datacenter_name()
                ),
                # Every network any template in this batch declares, asked once.
                networks=sorted({
                    net for name in names
                    for net in (cfg.templates[name].networks if name in cfg.templates else [])
                }),
            ),
            chosen,
        )

    def _confirm_sync(self, plans, problems, force: bool) -> None:
        from .detail import ConfirmActionScreen

        # sync only ever creates; force-sync replaces. Refusing here means a mistake costs
        # nothing rather than a gigabyte and a destroyed template.
        existing = [p for p in plans if p.replaces is not None]
        if existing and not force:
            names = ", ".join(p.entity_name for p in existing)
            # The key that does it, where it is: force-sync lives in the `x` pane as `f`,
            # and a bare `F` is bound to nothing on this screen.
            self._say(f"already on {self.app.session.env.name}: {names}   "
                      f"[x then f to force-sync]", True)
            return
        if problems and not plans:
            self._say(problems[0], True)
            return
        if not plans:
            return

        title, consequence, details = confirm_spec(
            plans, self.app.session.env.name, force=force, problems=problems
        )
        self.app.push_screen(
            # Red when something is replaced: a force-sync destroys the old template, and
            # the command line's prompt for it is red for the same reason.
            ConfirmActionScreen(title, consequence, details, destructive=bool(existing)),
            lambda ok: self._start_all(plans) if ok else None,
        )

    def _start_all(self, plans) -> None:
        for plan in plans:
            self._start_sync(plan)
        self.selected.clear()
        self.reload()

    def _start_sync(self, plan) -> None:
        """Hand the transfer to an app-level worker and return to the list.

        The worker belongs to the app, not this screen: a worker owned by a screen is
        cancelled when the screen unmounts, and cancelling mid-lease leaves a half-imported
        VM behind. Leaving the Template Manager while a sync runs is entirely reasonable.
        """
        name = plan.template.name
        job = self.app.sync_jobs.start(name, env_of(self.app.session))
        job.total = plan.template.size or 0
        job.method = plan.method
        self._say(f"{name}: syncing in the background — it keeps going if you leave")
        self.app.run_worker(
            lambda: _transfer(self.app, plan, job),
            thread=True,
            group=f"sync-{name}",
            description=f"sync {name}",
        )

    def _say(self, message: str, warn: bool = False) -> None:
        self.query_one("#result", Static).update(
            Text(f" {message}", style=theme.RED if warn else theme.GREEN)
        )

    def apply_settings(self) -> None:
        self.reload()

    def action_refresh_view(self) -> None:
        self.app.session.invalidate("tpl")
        self.reload()

    def action_leave(self) -> None:
        from .app import ExplorerScreen

        self.app.switch_screen(ExplorerScreen())
