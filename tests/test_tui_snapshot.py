"""SVG snapshot tests for the TUI.

A layout regression shows up here as an image diff rather than as a bug report. The
fixture session means these need no vCenter, so they run in the default suite.

Update deliberately, never reflexively:  uv run pytest -m unit --snapshot-update
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests import panes
from tests.pilot import settle
from tests.shapes import shaped
from zcli_vsphere.demo import ACCOUNT, ESTATE, DemoSession, environment_for
from zcli_vsphere.tui.app import ExplorerScreen, ZcliApp

pytestmark = [pytest.mark.unit, pytest.mark.snapshot]

# One size for every picture, declared in `tools/capture_size.py` because the CLI captures
# need the same number and two places holding one decision is how there came to be nine.
# `ZCLI_CAPTURE_TUI=100x30` re-takes them all at another size.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from capture_size import TUI as SIZE  # noqa: E402


def _view_key(target: str) -> str:
    """The digit that opens a view, read from the bar the app reads it from.

    Written out here once and it went stale the first time a view was inserted: the app
    derives the digits from `VIEW_BAR`, so a test naming one is testing its own memory.
    """
    from zcli_vsphere.tui.widgets import VIEW_BAR

    return str([tag for tag, _label in VIEW_BAR].index(target) + 1)


def _app(*, icons: bool = True, session=None) -> ZcliApp:
    """The app over the recorded estate, or over one carrying a shape the lab lacks.

    `session` is for the two pages whose *subject* is a type `zcli-qa` has none of — a
    datastore cluster and a child resource pool. Those pictures are regression cover for
    the pane's layout and appear on no page of the website, which is the line: an invented
    object may be in a test's picture, never in one a reader is shown beside a capture of
    the vCenter itself.
    """
    app = ZcliApp(session or DemoSession())
    # Snapshots must not depend on whatever is in the developer's own config.
    app.settings = app.settings.model_copy(update={"icons": icons, "hide_agent_vms": True})
    return app


def _named(app, tag: str, name: str) -> dict:
    """One object by name, so a page test cannot drift onto a different one.

    Two snapshots opened their object by counting `down` presses from the tree root. The
    tree's contents changed underneath them and both landed on a different *type* — a host
    where a VM was meant, a datacenter where a datastore was — while still passing, because
    a snapshot test asserts that a picture has not changed, never that it is the right
    picture. Ten website pages illustrated the wrong thing for two releases.

    Raises rather than falling back: a fixture that stops carrying the named object should
    fail loudly here, not quietly screenshot its neighbour.
    """
    for row in app.session.cached(tag):
        if row.get("name", "").split(".")[0] == name.split(".")[0]:
            return row
    have = [r.get("name") for r in app.session.cached(tag)]
    raise AssertionError(f"no {tag} named {name} in the fixture — have {have}")


def pressing(*keys):
    """Press these keys, waiting for the app to go quiet after each one.

    `snap_compare(run_before=pressing(...))` pumps a single pause per key, which reads the frame the key
    started rather than the one it finished — the same "one frame early" this file's own
    `settle` was written to avoid, and these tests were the ones not using it.

    It shows up as an intermittent snapshot failure that moves between tests, because what
    is a frame behind depends on how loaded the machine is: `-n auto` runs eighteen workers
    on this one. The picture that fails is not wrong in an interesting way — a pane visible
    beside a modal renders one line further on — which is exactly the kind of failure that
    gets rerun rather than read.
    """
    async def run(pilot):
        await settle(pilot)
        for key in keys:
            await pilot.press(key)
            await settle(pilot)

    return run


def test_explorer_without_icons(snap_compare):
    """The fallback is the whole point of the setting, so it is snapshotted too."""
    assert snap_compare(_app(icons=False), terminal_size=SIZE)


def test_explorer_in_the_light_theme(snap_compare, light_theme):
    """The light palette, as a picture — the only way anybody reviewing it can see it.

    Catppuccin Latte's ground, and its accents with the lightness taken down until each
    clears the contrast floor the dark palette holds. Every other snapshot here is drawn
    in the dark one, so this is also the guard that the CSS variables actually reach the
    stylesheet: a palette that did not switch would produce a picture identical to the
    explorer's, and this file already has one of those to compare against.
    """
    assert snap_compare(_app(), terminal_size=SIZE)


def test_a_detail_page_in_the_light_theme(snap_compare, light_theme):
    """A page with bars, state words and section headings on it — which is where a palette
    that only half switched would show, since those are the colours that come from tables
    rather than from the stylesheet."""
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("enter"))


def test_a_notification_in_the_light_theme(snap_compare, light_theme):
    """The badge bottom right, in the palette the rest of the screen is drawn in.

    Textual styles `Toast` from its own design tokens, and this app pins those to
    `textual-dark` because its colours come from `$zc-*`. So the badge stayed dark
    whatever `--theme` said: on a light terminal, dark-theme ink on a dark card, over a
    light page. Reported after clearing an alarm. A picture is the only way to review a
    palette, which is why the other two light-theme snapshots exist — this is the third.
    """
    async def run(pilot):
        pilot.app.notify("alarm cleared")
        pilot.app.notify("nothing to acknowledge", severity="warning")
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_network_page_lists_each_nic_in_full(snap_compare):
    """A portgroup's VMs, and which NIC of each is on this segment.

    The label column used to be cut to eight cells whatever the terminal was, so
    `Network adapter 1` read as `Network…` with half the pane empty beside it. Both
    variable columns are measured from the data now and only cut when they do not fit, and
    this is the picture that says whether they do.
    """
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("2", "enter"))


def test_the_confirmation_for_something_that_cannot_be_undone(snap_compare):
    """`zcli_confirm`, in its destructive form.

    Every confirmation in this app looks the same, deliberately — which is what makes this
    one different rather than merely loud: the title bar goes red, the action's name takes
    a `⚠`, and the consequence is in red instead of amber. `destroy` and `restart guest`
    are one row apart on the pane that gets here, and this is the screen where the
    difference between them has to land.

    The ordinary form is snapshotted by `test_every_pane_has_a_picture`; the two pictures
    side by side are the review.
    """
    from zcli_vsphere.tui.detail import ConfirmActionScreen

    async def run(pilot):
        pilot.app.push_screen(ConfirmActionScreen(
            "destroy · zbox-01",
            "destroys the VM, its disks and all its snapshots",
            destructive=True))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_the_hardware_upgrade_is_offered_on_a_powered_off_vm(snap_compare):
    """`U` in the actions pane, on a VM that is off — the TUI half of `vm hw upgrade`.

    The page this illustrates is about a gap with teeth: data sets need virtual hardware 20
    or newer, a VM cloned from an older template arrives at 14, and until this command
    existed the tool that reported the refusal could not fix it. The confirmation is the
    picture worth taking, because an upgraded VM will not run on an older host.
    """
    from zcli_vsphere.tui import actions as action_table
    from zcli_vsphere.tui.detail import ActionScreen

    async def run(pilot):
        row = next(r for r in pilot.app.session.cached("vm")
                   if r.get("runtime.powerState") == "poweredOff")
        screen = ActionScreen(row, list(action_table.for_row(row)))
        pilot.app.push_screen(screen)
        await settle(pilot)
        screen.cursor = next(i for i, a in enumerate(screen.actions)
                             if a.label == "upgrade hardware")
        screen._paint()
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_the_actions_pane_greys_what_the_guest_cannot_answer(snap_compare):
    """`zcli_actions_modal` on a VM whose VMware Tools is not running.

    The picture is the rule: `shutdown guest` and `restart guest` are greyed and say
    `requires VMware Tools`, while every state-blocked row on this app's panes says
    nothing. The difference is whether the reason is visible on the page behind the pane —
    power is, in three places; whether Tools is answering is not, and a greyed row with no
    reason looks like a bug rather than an unavailable operation.

    The ordinary form, where Tools is answering and neither row carries a note at all, is
    snapshotted by `test_every_pane_has_a_picture`.
    """
    from zcli_vsphere.tui import actions as action_table
    from zcli_vsphere.tui.detail import ActionScreen

    async def run(pilot):
        session = pilot.app.session
        row = next(r for r in session.cached("vm")
                   if r.get("guest.toolsRunningStatus") != "guestToolsRunning"
                   and r.get("runtime.powerState") == "poweredOn")
        pilot.app.push_screen(ActionScreen(row, list(action_table.ACTIONS["vm"])))
        await settle(pilot)

    # Every guest in the lab runs open-vm-tools, so the state this picture is *of* has to
    # be built. It is a picture of a pane's rule, on no page of the website.
    assert snap_compare(_app(session=shaped(guest_without_tools=True)),
                        terminal_size=SIZE, run_before=run)


def test_settings_screen(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("f10"))


def test_explorer_hosts_and_clusters(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE)


def test_explorer_vms_and_folders(snap_compare):
    """`V` is the lens key. This pressed `tab` until the view bar claimed it, at which
    point the test kept passing while snapshotting the VM list instead."""
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("V"))


def test_explorer_storage(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("S"))


def test_explorer_networks(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("N"))


def test_explorer_networks_every_host_carries_its_portgroup(snap_compare):
    """The N lens with the hosts opened: `lab-isolated` under every host's `vSwitch-lab`.

    Hosts and standard switches start collapsed, so the default networks snapshot never
    reaches this level — and this level is where the lens used to lie, drawing a portgroup
    on three hosts under only the first. Expanded through the tree's own API rather than
    by counting `down` presses, for the reason `_named` gives.
    """
    async def run(pilot):
        await pilot.press("N")
        await settle(pilot)
        tree = pilot.app.screen.query_one("#tree")

        def open_computes(node):
            if node is tree.root or (node.data or {}).get("tag") in ("vc", "dc", "cl",
                                                                    "h", "vss"):
                node.expand()
            for child in node.children:
                open_computes(child)

        open_computes(tree.root)
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_network_list(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("2"))


def test_datastore_list(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("3"))


def test_palette_groups_every_type(snap_compare):
    # `zbox`, because the CLI capture beside this one on the website runs `find zbox` and a
    # page that answers one question twice has to ask it once. It was `zpod`, which matches
    # the *domain* — so the two halves of `find.html` searched for different things, which
    # is the one thing those pairs exist not to do.
    keys = ["ctrl+k", *"zbox"]
    assert snap_compare(_app(), terminal_size=SIZE, press=keys)


def test_palette_prefix_scopes_to_one_group(snap_compare):
    keys = ["ctrl+k", *"pg:mgmt"]
    assert snap_compare(_app(), terminal_size=SIZE, press=keys)


def test_compute_picker(snap_compare):
    """Compute is chosen from the explorer tree, with Enter meaning select."""
    from zcli_vsphere.tui.deploy import ComputePicker

    async def run(pilot):
        pilot.app.push_screen(ComputePicker(pilot.app.session))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_sync_placement_question(snap_compare):
    """`several datastores — choose one` used to be the end of the road."""
    from zcli_vsphere.tui.deploy import PlacementForm

    async def run(pilot):
        pilot.app.push_screen(PlacementForm(
            pilot.app.session, "sync → cloud", "several datastores — choose one"))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_deploy_wizard(snap_compare):
    """`D` in the Template Manager: placement, networks and OVF properties on one page."""
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.deploy import DeployForm

    _seed_catalog()

    async def run(pilot):
        session = pilot.app.session
        row = next(r for r in rows_for(session, "tpl") if r["name"] == "zbox-13.6")
        pilot.app.push_screen(DeployForm(session, row))
        # The screen has to be laid out before the frame is captured, or the snapshot is
        # of whatever was underneath it.
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_palette_finds_a_mac_address(snap_compare):
    """Troubleshooting starts with what you have: a MAC off a switch port or a DHCP lease.

    MACs are not on the collected row, so the index behind this is built on the first
    MAC-shaped query and cached — one call, measured at 0.22 s for 77 VMs on production.
    """
    from zcli_vsphere import inventory

    # zbox-35 by name, not by moref: a re-recorded estate renumbers its objects, and a
    # hardcoded `vm-44` broke the day the VM was redeployed — the `_named` lesson again.
    session = DemoSession()
    zbox = next(r for r in session.cached("vm") if r["name"] == "zbox-35")
    mac = inventory.macs(session)[zbox["moref"]][0]
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("ctrl+k", *mac))


def test_palette_finds_an_ip_address(snap_compare):
    """The other thing you have in your hand — from a firewall log or a ping that answered.

    The address is one the recorded estate and the live lab both carry — zbox-35's — so the
    website can pair this with a CLI capture of the same search rather than a different one."""
    # Read from the fixture, not written out: the lab hands zbox-35 {subnet}.35 and the
    # subnet moves, so a literal here searches for an address the estate no longer has.
    ip = next(r for r in DemoSession().cached("vm") if r["name"] == "zbox-35")["guest.ipAddress"]
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("ctrl+k", *ip))


def test_palette_finds_across_two_vcenters(snap_compare):
    """The same address, asked of every connected vCenter at once — the palette groups the
    answer by environment, which is what `--all-envs find` is on the command line."""
    async def run(pilot):
        other = DemoSession()
        other.env.name, other.env.host = "lab", "vcsa.lab.zpod.io"
        pilot.app.sessions["lab"] = other
        await settle(pilot)
        ip = next(r for r in pilot.app.session.cached("vm")
                  if r["name"] == "zbox-35")["guest.ipAddress"]
        await pilot.press("ctrl+k")
        for key in ip:
            await pilot.press(key)
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_palette_finds_a_guest_hostname(snap_compare):
    """The guest's own name, which is not always the VM's. Every workload here reports a
    domain that appears nowhere in its VM name, so this matches on `guest.hostName` alone."""
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("ctrl+k", *"zpod.lab"))


def test_palette_no_matches(snap_compare):
    keys = ["ctrl+k", *"zzzz"]
    assert snap_compare(_app(), terminal_size=SIZE, press=keys)


def _template(version: str, *, answered: bool):
    """One catalog entry.

    Two versions of the same appliance is the realistic case and the one the website walks
    through: 13.6 has been answered and pushed, 13.5 has just been catalogued and every
    property is still `ask at deploy`. The unanswered form is not a degenerate case — it is
    what every template looks like for the minute between adding it and filling the sheet.
    """
    from zcli_vsphere import config

    def prop(key, label, value):
        return config.OvfProperty(key=key, label=label, value=value if answered else None)

    return config.Template(
        name=f"zbox-{version}",
        url=f"https://cloud.tsugliani.fr/ova/zbox-{version}.ova",
        description="Amazing Linux Template",
        size=1006775808 if version == "13.6" else 998632448,
        product="zBox Appliance",
        version=version,
        vendor="Timo Sugliani",
        disk_gb=50.0,
        networks=["VM Network"],
        properties=[
            prop("guestinfo.hostname", "Hostname", "zcli-vsphere-test"),
            config.OvfProperty(key="guestinfo.ipaddress", label="IP Address"),
            prop("guestinfo.netprefix", "Prefix", "26"),
            prop("guestinfo.gateway", "Gateway", "10.60.60.1"),
            prop("guestinfo.dns", "DNS", "10.60.60.2"),
            prop("guestinfo.domain", "Domain", ESTATE["host"].split(".", 1)[1]),
            prop("guestinfo.password", "Root Password", "secret"),
            config.OvfProperty(key="guestinfo.sshkey", label="SSH Public Key"),
            # A boolean and an enumeration, so the sheet has one of each kind of control
            # to draw — the whole point of reading the descriptor's type.
            config.OvfProperty(key="guestinfo.ssh_enabled", label="Enable SSH",
                               type="boolean", ova_default="false"),
            config.OvfProperty(key="guestinfo.disk_mode", label="Disk mode",
                               choices=["thin", "thick", "eagerZeroedThick"],
                               ova_default="thin"),
        ],
    )


def _seed_catalog(*versions: str) -> None:
    """Give the template screen something to show, in the isolated test config."""
    from zcli_vsphere import config

    entries = [_template(v, answered=v == "13.6") for v in (versions or ("13.6",))]
    config.save(config.Config(templates={t.name: t for t in entries}))


def test_template_manager(snap_compare):
    _seed_catalog()
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("ctrl+t"))


def test_template_manager_empty(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("ctrl+t"))


def test_template_add_form(snap_compare):
    """`a` in the catalog: a name and a URL, and saving reads the descriptor."""
    _seed_catalog()
    keys = ["ctrl+t", "a", *"zbox-13.5", "tab",
            *"https://cloud.tsugliani.fr/ova/zbox-13.5.ova"]
    assert snap_compare(_app(), terminal_size=SIZE, press=keys)


def test_template_catalog_pair(snap_compare):
    """Two versions side by side — one answered and on the vCenter, one neither.

    The DEFAULTS column is the whole point of the screen: 7/8 against 0/8 says which of the
    two can be deployed without being asked eight questions.
    """
    _seed_catalog("13.5", "13.6")
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("ctrl+t"))


def test_template_property_sheet(snap_compare):
    """`p` on a freshly added template: every configurable property, empty, with the OVA's
    own default as the placeholder so a blank field visibly means `ask at deploy`."""
    from zcli_vsphere import config
    from zcli_vsphere.tui.templates import PropertyForm

    _seed_catalog("13.5", "13.6")

    async def run(pilot):
        tpl = config.load().templates["zbox-13.5"]
        pilot.app.push_screen(PropertyForm(tpl))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_sync_confirm(snap_compare):
    """The last screen before a gigabyte moves: what, where, and how much.

    Built through `confirm_spec`, the same function the screen calls, so the rows here are
    the rows a real sync shows rather than a plausible-looking transcription of them.
    """
    from types import SimpleNamespace

    from zcli_vsphere.tui.detail import ConfirmActionScreen
    from zcli_vsphere.tui.templates import confirm_spec

    plan = SimpleNamespace(
        template=SimpleNamespace(name="zbox-13.5", size=998632448),
        entity_name="zbox-13.5",
        replaces=None,
        folder_path="/mgmt-domain-dc01/vm/zcli-templates",
        folder_exists=True,
        datastore=SimpleNamespace(name="mgmt-domain-cl01-ds-vsan01"),
        method="stream",
    )
    _seed_catalog("13.5", "13.6")
    title, consequence, details = confirm_spec([plan], "cloud", force=False, problems=[])

    async def run(pilot):
        await pilot.press("ctrl+t")
        await settle(pilot)
        pilot.app.push_screen(ConfirmActionScreen(title, consequence, details))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_sync_in_progress(snap_compare):
    """A transfer draws on the row it belongs to, because several can run at once.

    The job registry is app-level state a worker writes into, so seeding it is exactly what
    a running sync looks like to this screen — no vCenter, no thread, same cells.
    """
    _seed_catalog("13.5", "13.6")

    async def run(pilot):
        job = pilot.app.sync_jobs.start("zbox-13.5", "cloud")
        job.state = "transferring"
        job.total = 998632448
        job.sent = 411041792
        job.percent = 41.2
        job.rate = 47185920.0
        job.method = "stream"
        await pilot.press("ctrl+t")
        await settle(pilot)
        pilot.app.screen._say(
            "zbox-13.5: syncing in the background — it keeps going if you leave")
        await pilot.pause()

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_env_manager(snap_compare):
    """The environment manager with one environment registered."""
    from zcli_vsphere import config

    config.save(
        config.Config(
            default_env="zcli-qa",
            # From the recording, like the header and the events and everything else that
            # names this vCenter: an identity written out beside a recording is a second
            # copy of it, and the two disagreed for eight releases.
            environments={
                ESTATE["env"]: environment_for(ESTATE["env"]).model_copy(
                    # `last_ok` deliberately unset: it is relative to now(), which would
                    # make this snapshot differ on every run. _ago() is unit-tested.
                    update={"password": "x", "last_ok": None})
            },
        )
    )
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("ctrl+e"))


def _two_envs() -> None:
    """The two estates this repository records, and one more that is only a name.

    It used to invent all three, and the first of them was `name="cloud"` over
    `host="vcsa.zcli-qa.zpod.io"` — one environment naming one vCenter and pointing at
    another, in the pictures that exist to show two vCenters at once. The two real ones
    come from their recordings; `edge` is a third row in a list and never connects, so it
    names no estate at all.
    """
    from zcli_vsphere import config
    from zcli_vsphere.demo import SECOND, environment_for

    def recorded(name):
        return environment_for(name).model_copy(update={"password": "x", "last_ok": None})

    config.save(config.Config(
        default_env=ESTATE["env"],
        environments={
            ESTATE["env"]: recorded(ESTATE["env"]),
            SECOND: recorded(SECOND),
            "edge": config.Environment(name="edge", host="vcsa.invalid", password="x",
                                       user="administrator@vcsa.invalid", insecure=True,
                                       api_version="9.1.0.0", last_ok=None),
        },
    ))


def test_env_manager_shows_what_is_in_the_tree(snap_compare):
    """`c` connects an environment without switching to it, so several can be in the tree
    at once. The column is a glyph and a word, never a colour alone — the same rule the
    TLS column follows."""
    from zcli_vsphere.demo import DemoSession

    _two_envs()

    async def run(pilot):
        # Two connected — `cloud` is already, being the active one — and `edge` not, so
        # both states of the column are on screen. The fixture session stands in for a
        # real one: what this screen reads off a session is the env name.
        other = DemoSession()
        other.env.name, other.env.host = "lab", "vcsa.lab.zpod.io"
        pilot.app.sessions["lab"] = other
        await pilot.press("ctrl+e")
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_explorer_with_two_vcenters(snap_compare):
    """One root per connected environment. Only the first is expanded: three estates open
    at once is a thousand-line tree, and the one you came back to is the one you were in."""
    from zcli_vsphere.demo import DemoSession

    async def run(pilot):
        other = DemoSession()
        other.env.name, other.env.host = "lab", "vcsa.lab.zpod.io"
        pilot.app.sessions["lab"] = other
        pilot.app.switch_screen(ExplorerScreen())
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_env_manager_first_run(snap_compare):
    """Nothing configured: the app must offer a form, not an error."""
    from zcli_vsphere.tui.app import ZcliApp

    assert snap_compare(ZcliApp(None), terminal_size=SIZE)


def test_env_add_form(snap_compare):
    """Every field the CLI prompts for, including the TLS verify toggle."""
    from zcli_vsphere.tui.app import ZcliApp

    assert snap_compare(ZcliApp(None), terminal_size=SIZE, run_before=pressing("a"))


def test_env_add_form_filled(snap_compare):
    """The same form with an answer in every field.

    An empty form shows what is asked for; a filled one shows what an answer looks like —
    including that the password is masked as you type it, which is the question anyone
    typing a vCenter administrator password into a terminal actually has.
    """
    from zcli_vsphere.demo import ACCOUNT, ESTATE
    from zcli_vsphere.tui.app import ZcliApp

    # Typed from the recording rather than by hand. It said environment `cloud`, hostname
    # `vcsa.zcli-qa.zpod.io` and `administrator@cloud.zpod.io` — three fields naming two
    # different vCenters, on the picture that teaches somebody how to register one. The
    # same copy-and-paste `demo.ACCOUNT` exists to stop.
    keys = ["a", *ESTATE["env"], "tab", *ESTATE["host"], "tab", *ACCOUNT,
            "tab", *"correct-horse", "tab", "tab", "tab",
            # And the certificate box unticked, because this lab's is self-signed — which
            # is what the probe two pictures down says when it reaches it.
            "space"]
    assert snap_compare(ZcliApp(None), terminal_size=SIZE, press=keys)


# A probe against the lab vCenter, step for step. Written down rather than run so the
# screenshot is stable, and fed through the app's own renderer so it cannot drift from
# what a real probe prints.
PROBE_STEPS = [
    ("tcp", True, "vcsa.zcli-qa.zpod.io:443", "21 ms"),
    ("tls", None, "verification disabled", "self-signed accepted"),
    ("login", True, ACCOUNT, "session acquired"),
    ("api", True, "VMware vCenter Server 8.0.3", "build 24022515"),
    ("scope", True, "1 datacenter · 1 cluster · 4 hosts · 77 VMs", ""),
    ("privs", True, "provisioning privileges present", "import + clone ok"),
]


def test_env_probe(snap_compare):
    """What `t` prints: the connection taken apart into the stages that can fail."""
    from rich.text import Text

    from zcli_vsphere import config, probe, theme
    from zcli_vsphere.tui.envs import probe_step

    config.save(
        config.Config(
            default_env="zcli-qa",
            environments={
                ESTATE["env"]: environment_for(ESTATE["env"]).model_copy(
                    update={"password": "x", "last_ok": None}),
            },
        )
    )

    async def run(pilot):
        await pilot.press("ctrl+e")
        await settle(pilot)
        lines = Text()
        for name, ok, text, note in PROBE_STEPS:
            probe_step(lines, probe.Step(name, ok, text, note))
        lines.append(f"\n {theme.OK} saved\n", style=theme.GREEN)
        pilot.app.screen._show(lines)
        await pilot.pause()

    # Taller than the default: six steps and the result do not fit in thirty rows, and a
    # probe screenshot that stops at `scope` is missing the two lines worth showing.
    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_detail_screen_vm(snap_compare):
    """A VM's page: every section it has, on the object the website's VM pages name.

    This used to press `down` four times from the tree root and screenshot whatever it
    landed on. The tree's contents changed and it landed on a *host* — so the picture
    called `detail_screen_vm` showed `esxi12 · Host`, and the six website pages that reuse
    it illustrated `vm info` with a host page. It passed the whole time, because a snapshot
    test asserts that the picture has not changed and not that it is the right picture.

    Opened by name now, like every other page test here. Navigation by keystroke count is
    the thing that drifted.
    """
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        vm = _named(pilot.app, "vm", "zbox-35")
        pilot.app.push_screen(DetailScreen(vm))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_related_picker(snap_compare):
    """`v` on any object lists everything reachable from it, grouped by type."""
    assert snap_compare(_app(), terminal_size=SIZE,
                        run_before=pressing("down", "down", "down", "down", "enter", "v"))


def test_detail_screen_vapp(snap_compare):
    """A vApp is a handful of VMs read together, so each member carries a CPU and a memory
    bar — the comparison is the reason you opened it."""
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        vapp = max(pilot.app.session.cached("va"), key=lambda r: len(r.get("vm") or []))
        pilot.app.push_screen(DetailScreen(vapp))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_detail_screen_datastore(snap_compare):
    """A datastore's page: capacity, what is on it, and which hosts have it mounted.

    Same drift as the VM page above, one view along: `S` then `down` then `enter` used to
    land on a datastore and now lands on the *datacenter*, so the three website pages that
    reuse this picture — including the one about `datastore info` — illustrated storage
    with a datacenter page.
    """
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        store = _named(pilot.app, "ds", "NFS-01")
        pilot.app.push_screen(DetailScreen(store))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_detail_screen_vsan_datastore(snap_compare):
    """The vSAN datastore page, which is the only place disk balance is drawn.

    The website's *disk balance* section was illustrated twice with the datastore *list* —
    capacity bars, which is a different question with a similar shape. Balance is a
    property of a vSAN datastore's disk groups and appears on no other page.
    """
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        store = _named(pilot.app, "ds", "mgmt-domain-cl01-ds-vsan01")
        pilot.app.push_screen(DetailScreen(store))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_detail_screen_template(snap_compare):
    """A template's page — the object every deploy starts from, and one no picture showed.

    It carries the OVF properties a deploy will ask about, which is what makes it different
    from the VM page it otherwise resembles.
    """
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        template = _named(pilot.app, "tpl", "zbox-13.6")
        pilot.app.push_screen(DetailScreen(template))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_detail_screen_resource_pool(snap_compare):
    """Shares, limits and reservations — the numbers most likely to render wrong and least
    likely to be noticed, on a type that had no picture at all."""
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        pool = _named(pilot.app, "rp", "zpod-workloads")
        pilot.app.push_screen(DetailScreen(pool))
        await settle(pilot)

    assert snap_compare(_app(),
                        terminal_size=SIZE, run_before=run)


def test_detail_screen_distributed_switch(snap_compare):
    """A distributed switch: its uplinks, its portgroups and the hosts that are members.

    The only page whose content comes from `dvs` rows, and the only object type in the
    palette that had never been drawn in a screenshot.
    """
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        switch = _named(pilot.app, "vds", "mgmt-domain-cl01-vds01")
        pilot.app.push_screen(DetailScreen(switch))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_detail_screen_standard_switch(snap_compare):
    """A standard vSwitch — one host's own, and a different page to the distributed one.

    No version and no upgrade, because it has neither; a security and teaming policy,
    because that is what differs between two hosts running "the same" vSwitch and is the
    reason to open one.
    """
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        switch = rows_for(pilot.app.session, "vss")[0]
        pilot.app.push_screen(DetailScreen(switch))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_the_network_view_groups_portgroups_under_their_switch(snap_compare):
    """The networks list, with both kinds of switch as parents.

    The view lists three types through one set of columns — the same bargain the storage
    view makes with datastore clusters — because a table has one header row and what a
    switch does not have, the column says it does not have.
    """
    async def run(pilot):
        await pilot.press(_view_key("pg"))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_detail_screen_protected_vm(snap_compare):
    """sddcmgr's page: a Photon-guest appliance leads its flags with the PROTECTED chip.

    The guard was invisible until it refused; this is the page saying so up front, from
    the guest OS the listing already collected.
    """
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        vm = _named(pilot.app, "vm", "sddcmgr")
        pilot.app.push_screen(DetailScreen(vm))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_actions_pane_on_a_protected_vm(snap_compare):
    """The pane over sddcmgr: the guarded verbs greyed with `protected` beside them, and
    what the guard leaves open — power on, the console — still offered."""
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        vm = _named(pilot.app, "vm", "sddcmgr")
        pilot.app.push_screen(DetailScreen(vm))
        await settle(pilot)
        await pilot.press("x")
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_detail_screen_datastore_cluster(snap_compare):
    """A datastore cluster and its members, with SDRS as vCenter reports it."""
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        pod = _named(pilot.app, "pod", "sddc-ds-cluster")
        pilot.app.push_screen(DetailScreen(pod))
        await settle(pilot)

    assert snap_compare(_app(),
                        terminal_size=SIZE, run_before=run)


def test_detail_screen_folder(snap_compare):
    """A folder page: what is inside it, which is the one question a folder answers."""
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        folder = _named(pilot.app, "f", "vcf-management-services")
        pilot.app.push_screen(DetailScreen(folder))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_related_objects_for_a_vm(snap_compare):
    """`g` on a VM — everything reachable from it, grouped by type.

    The website's *related* page paired the `related` command with an untouched explorer:
    the key was never pressed, so the picture showed nothing the page was about.
    """
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        vm = _named(pilot.app, "vm", "zbox-35")
        pilot.app.push_screen(DetailScreen(vm))
        await settle(pilot)
        await pilot.press("g")
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_alarm_pane(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("4"))


def test_alarm_pane_hides_acknowledged(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("4", "a"))


def test_task_pane(snap_compare, monkeypatch):
    """Also pins the footer text: a fixture session cannot be pushed to, so it must say
    it is polling rather than claim a liveness it does not have.

    The spinner on a running row is frozen for the picture. It picks its frame from the
    clock — that is what makes it a spinner rather than a glyph — so a screenshot of it
    would differ on every run.
    """
    from rich.text import Text

    from zcli_vsphere.tui import panes

    monkeypatch.setattr(panes, "spinner_frame",
                        lambda style=None: Text("⠋", style=style or ""))
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("5"))


def test_search_pane(snap_compare):
    """Every object, filtered live. `esxi1` hits VMs, hosts and datastores at once, and
    each row carries the same type marker the tree uses."""
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing(_view_key("search"), *"esxi1"))


def test_search_view_options(snap_compare):
    """Ctrl+F: the three controls, with the rule that ties them stated on the row it
    applies to rather than left to be discovered by pressing enter."""
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing(_view_key("search"), "f9"))


def _seed_release_feeds() -> None:
    """Put the release data on disk, exactly as `r` would have left it.

    From the trimmed real feeds in `tests/fixtures`, so the names in the screenshot are
    names VMware actually shipped.
    """
    import json
    from pathlib import Path

    from zcli_vsphere import lifecycle

    fixtures = Path(__file__).parent / "fixtures"
    for product, name in (("vcenter", "vcenterReleasesV2.json"),
                          ("esxi", "esxiReleasesV2.json")):
        payload = json.loads((fixtures / name).read_text())
        lifecycle.save(product, lifecycle.parse(product, payload))


def test_host_list_marks_what_is_behind(snap_compare):
    """The arrow where you already look. `raw` keeps it out of `--json`, which still
    carries the bare version — a script must not have to know what an arrow means."""
    from zcli_vsphere.tui.app import ListScreen

    _seed_release_feeds()

    async def run(pilot):
        pilot.app.switch_screen(ListScreen("h"))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_vcenter_detail(snap_compare):
    """The tree's root, opened. There is no managed object for "the vCenter", so this row
    is built from the session's `about` and the environment it connected with — which is
    why the page costs no round trip, and why the vCenter had nowhere to live until the
    tree stopped starting at the datacenter."""
    _seed_release_feeds()

    async def run(pilot):
        await pilot.press("enter")          # the root is where the cursor starts
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_host_detail_update_block(snap_compare):
    """The same block, on a host — the same question answered in the same shape."""
    _seed_release_feeds()

    async def run(pilot):
        from zcli_vsphere.inventory import rows_for
        from zcli_vsphere.tui.detail import DetailScreen

        row = next(r for r in rows_for(pilot.app.session, "h") if "esxi11" in r["name"])
        pilot.app.push_screen(DetailScreen(row))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_detail_says_when_no_release_data_was_fetched(snap_compare):
    """Never fetched must not read as up to date — the two mean opposite things — and with
    no Updates pane left to explain the absence, the page has to say it and name the key."""

    async def run(pilot):
        from zcli_vsphere.inventory import rows_for
        from zcli_vsphere.tui.detail import DetailScreen

        row = next(r for r in rows_for(pilot.app.session, "h") if "esxi11" in r["name"])
        pilot.app.push_screen(DetailScreen(row))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


# A plausible minute of a real session, at every level the viewer colours. Written down
# rather than produced by driving the app, so the screenshot is stable and the levels are
# the ones being demonstrated rather than whatever happened to fire.
LOG_LINES = [
    ("DEBUG", "vsphere", "connect vcsa.zcli-qa.zpod.io:443 tls=skip-verify"),
    ("INFO", "vsphere", "session VMware vCenter Server 8.0.3 api 8.0.3.0 build 24022515"),
    ("DEBUG", "collect", "RetrievePropertiesEx vm props=18 objects=77 in 0.31s"),
    ("DEBUG", "collect", "cache hit vm (77 rows, age 2.1s)"),
    ("INFO", "index", "indexed 214 objects in cloud"),
    ("WARNING", "lifecycle", "release feed is 9d old — r in the Updates pane refetches"),
    ("DEBUG", "importer", "ranged GET 2.0 MB of zbox-13.5.ova for the descriptor"),
    ("INFO", "importer", "lease ready, 4 file items, 952.4 MB to transfer"),
    ("ERROR", "importer", "PUT disk-0.vmdk failed: 403 File exists, overwrite not requested"),
    ("INFO", "importer", "retrying disk-0.vmdk with Overwrite: t"),
    ("SUCCESS", "importer", "zbox-13.5 imported in 68.2s at 14.0 MB/s"),
]


def _seed_log() -> None:
    """Fixed lines in the viewer's buffer, and nothing else able to reach it.

    `log.TAIL` is a process-global ring buffer filled by the file sink's filter, and
    `log.setup()` — which several tests call, one of them at import — installs that sink at
    DEBUG for the rest of the process. So what the log viewer draws depends on whether
    anything has configured logging yet and on what has been logged since, which is why
    this picture passed alone, passed in a serial run, and failed the moment the suite was
    split across workers. Removing the sinks first makes it depend on neither: the buffer
    holds these lines and cannot gain another.
    """
    from loguru import logger

    from zcli_vsphere import log

    logger.remove()
    log.TAIL.clear()
    for level, module, message in LOG_LINES:
        log.TAIL.append(log.Entry(time="14:02:11", level=level, mod=module, message=message))


def test_log_viewer(snap_compare):
    """`F12`. Time, level, module, message — the level coloured as loguru colours it, and
    bold as well as coloured for the ones that matter, because type and state are never
    conveyed by colour alone anywhere else in this app either."""
    async def run(pilot):
        # Seeded *after* the app has started, not before: the buffer is process-global,
        # so anything the boot itself logs lands in it and the picture then depends on
        # what else the process had said — which is what made this one of the three tests
        # that passed alone, passed in a serial run, and failed the moment the suite was
        # split across workers.
        _seed_log()
        await pilot.press("f12")
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_log_viewer_at_warning(snap_compare):
    """`-` raises the threshold. The title says which level and how much it is hiding, so
    an empty-looking viewer is never mistaken for a quiet application."""
    async def run(pilot):
        _seed_log()  # after the boot; see `test_log_viewer`
        await pilot.press("f12")
        await settle(pilot)
        await pilot.press("minus")
        await pilot.press("minus")
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_help_overlay(snap_compare):
    """The overlay exists because Ctrl+E and 8 were undiscoverable without it."""
    assert snap_compare(_app(), terminal_size=SIZE, run_before=pressing("question_mark"))


def test_events_pane_filtered(snap_compare):
    """The events pane, with the filter box carrying a query.

    Two things worth a picture: long messages wrap to the pane rather than being cut, and
    the title carries `n of m` so a filtered pane is never mistaken for an object with
    very little history.
    """

    async def run(pilot):
        await pilot.press("enter", "v")
        await settle(pilot)
        await pilot.press("ctrl+f", *"zbox")
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_release_pane(snap_compare):
    """Every release on the running build's line, in a pane of its own.

    Replaced a `space` toggle that expanded a block inside the host page: which releases,
    published when, and what each is called in a patch baseline is a second subject, and
    a page should have one. The running build is in the list — "am I four behind" and
    "what am I on" are asked in the same breath.
    """
    _seed_release_feeds()

    async def run(pilot):
        from zcli_vsphere.inventory import rows_for
        from zcli_vsphere.tui.releases import ReleaseScreen

        row = next(r for r in rows_for(pilot.app.session, "h") if "esxi11" in r["name"])
        pilot.app.push_screen(ReleaseScreen(row))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)



def _nfs_fixture(monkeypatch):
    """The share these panes are drawn against, read off the estate.

    It used to build its own: three invented hosts, two invented adapters, and a datastore
    object with hand-written NAS details, because the recording carried datastores as bare
    managed object *references* — a moref and a type — and everything these panes read
    lives on the object. Every picture of the storage panes was therefore a picture of a
    stand-in for the one part of the estate they are entirely about.

    The recording carries all three now: the NAS details, the mount list, and each host's
    VMkernel adapters. `NFS-05` is mounted on two of `zcli-qa`'s three hosts on purpose —
    a share that is everywhere gives a mount pane nothing to list.
    """
    from zcli_vsphere.demo import DemoSession

    session = DemoSession()
    # The share on the fewest hosts, by shape rather than by name: a mount pane lists the
    # hosts that do *not* have it, so a datastore mounted everywhere gives it nothing to
    # draw. `NFS-05` is on two of `zcli-qa`'s three hosts on purpose and this picks it —
    # and keeps picking the right one when the lab is rearranged under these tests, which
    # it is, because the lab is where the feature gets used.
    stores = [r for r in session.cached("ds") if (r.get("summary.type") or "").upper()
              .startswith("NFS")]
    row = min(stores, key=lambda r: len(r.get("host") or []))
    return row, session.cached("h")


def test_mount_pane_lists_the_hosts_without_it(snap_compare, monkeypatch):
    """The hosts a datastore is *missing* from, which is the question the pane opens to
    answer — and never a list of every host with the mounted ones ticked, because a ticked
    box reads as something you could untick."""
    row, _hosts = _nfs_fixture(monkeypatch)

    async def run(pilot):
        from zcli_vsphere.tui.mount import MountScreen

        pilot.app.push_screen(MountScreen(pilot.app.session, row))
        await settle(pilot)
        await pilot.press("a")
        await pilot.pause()

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_mount_pane_shows_what_each_host_said(snap_compare, monkeypatch):
    """The picture worth having: one host mounted, one refused, and the refusal in the
    host's own words.

    Both lines are from a real lab — the same share bound to two VMkernel adapters, one on
    the storage subnet and one not. vCenter reports both as *an error occurred during host
    configuration*; the sentence here is what the host actually said.
    """
    from zcli_vsphere import mounts

    row, _hosts = _nfs_fixture(monkeypatch)

    def landed(plan, report=None):
        out = [mounts.Mounted(host=plan.hosts[0]["name"], ok=True),
               mounts.Mounted(host=plan.hosts[1]["name"], ok=False,
                              detail="Mount failed: Unable to complete Sysinfo "
                                     "operation.: Unable to connect to NFS server")]
        for item in out:
            if report:
                report(item)
        return out

    monkeypatch.setattr(mounts, "mount", landed)

    async def run(pilot):
        from zcli_vsphere.tui.mount import MountScreen

        screen = MountScreen(pilot.app.session, row)
        pilot.app.push_screen(screen)
        await settle(pilot)
        await pilot.press("a")
        await pilot.press("enter")
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_add_datastore_wizard_reads_the_plan_back(snap_compare, monkeypatch):
    """The last step, which is the point of the wizard: every decision in one place while
    it is still cheap to notice the folder has a typo in it."""
    _row, _hosts = _nfs_fixture(monkeypatch)

    async def run(pilot):
        from zcli_vsphere.tui.mount import AddDatastoreWizard

        wizard = AddDatastoreWizard(pilot.app.session)
        pilot.app.push_screen(wizard)
        await settle(pilot)
        await pilot.press("right")
        await pilot.pause()
        wizard.query_one("#nfs-name").value = "NFS-03"
        wizard.query_one("#nfs-server").value = "zcore.zcli-qa.zpod.io"
        wizard.query_one("#nfs-folder").value = "/FILER/STORAGE01/NFS-03"
        await pilot.press("tab", "tab", "tab")
        await pilot.press("space")            # bind to an adapter
        await pilot.press("right")
        await pilot.pause()
        await pilot.press("space", "down", "space", "down", "space")
        await pilot.press("right")
        await pilot.pause()
        await pilot.press("tab")              # the per-host tab
        await pilot.press("space", "down", "space", "space", "down", "space")
        await pilot.press("right")
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_add_datastore_wizard_fields_are_in_this_app_s_theme(snap_compare, monkeypatch):
    """The step with the text fields and the checkboxes on it — the one that had no picture.

    Three snapshots covered this wizard and every one of them was of a step drawn by the
    app itself, so the step holding the *framework's* widgets was the step nobody could
    see. It came up in Textual's own theme: bordered, three lines tall, in a palette this
    app does not use. Both widget types are dressed on the bare type now, and this is what
    says they stay that way.
    """
    _row, _hosts = _nfs_fixture(monkeypatch)

    async def run(pilot):
        from zcli_vsphere.tui.mount import AddDatastoreWizard

        wizard = AddDatastoreWizard(pilot.app.session)
        pilot.app.push_screen(wizard)
        await settle(pilot)
        await pilot.press("right")            # on to the fields
        await pilot.pause()
        wizard.query_one("#nfs-name").value = "NFS-03"
        wizard.query_one("#nfs-server").value = "zcore.zcli-qa.zpod.io"
        wizard.query_one("#nfs-folder").value = "/FILER/STORAGE01/NFS-03"
        await pilot.press("tab", "tab", "tab")
        await pilot.press("space")            # bind to an adapter
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_add_datastore_wizard_picks_the_adapters(snap_compare, monkeypatch):
    """The step two tabs exist for: one adapter for every host, or one each — which is the
    ordinary case in a cluster whose hosts number their adapters differently."""
    _row, _hosts = _nfs_fixture(monkeypatch)

    async def run(pilot):
        from zcli_vsphere.tui.mount import AddDatastoreWizard

        wizard = AddDatastoreWizard(pilot.app.session)
        pilot.app.push_screen(wizard)
        await settle(pilot)
        await pilot.press("right")
        await pilot.pause()
        wizard.query_one("#nfs-name").value = "NFS-03"
        wizard.query_one("#nfs-server").value = "zcore.zcli-qa.zpod.io"
        wizard.query_one("#nfs-folder").value = "/FILER/STORAGE01/NFS-03"
        await pilot.press("tab", "tab", "tab")
        await pilot.press("space")
        await pilot.press("right")
        await pilot.pause()
        await pilot.press("space", "down", "space", "down", "space")
        await pilot.press("right")
        await pilot.pause()
        await pilot.press("tab")
        await pilot.press("space", "down", "space", "space")
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_add_datastore_wizard_ends_with_a_result_per_host(snap_compare, monkeypatch):
    """The end of the wizard, and the reason it has a per-host adapter step at all.

    Three hosts, one share, two adapters: the two mounting through the adapter that can
    reach the filer land, and the third — pointed at one on a subnet that cannot — does
    not. Every line here was taken from a real run against a lab; the same wizard, the same
    three hosts, the same two sentences.

    Which is the case worth a picture: the mount is not a thing that succeeds or fails,
    it is a thing that succeeds or fails *per host*, and the difference between the two
    lines is one adapter.
    """
    from zcli_vsphere import mounts

    _row, _hosts = _nfs_fixture(monkeypatch)

    def landed(plan, report=None):
        out = []
        for row in plan.hosts:
            through = plan.per_host.get(row["moref"], "")
            ok = through != "vmk10"
            out.append(mounts.Mounted(
                host=row["name"], ok=ok,
                detail="" if ok else "Mount failed: Unable to complete Sysinfo "
                                     "operation.: Unable to connect to NFS server"))
        for item in out:
            if report:
                report(item)
        return out

    monkeypatch.setattr(mounts, "mount", landed)

    async def run(pilot):
        from zcli_vsphere.tui.mount import AddDatastoreWizard

        wizard = AddDatastoreWizard(pilot.app.session)
        pilot.app.push_screen(wizard)
        await settle(pilot)
        await pilot.press("right")
        await pilot.pause()
        wizard.query_one("#nfs-name").value = "NFS-02"
        wizard.query_one("#nfs-server").value = "zcore.zcli-qa.zpod.io"
        wizard.query_one("#nfs-folder").value = "/FILER/STORAGE01/NFS-02"
        await pilot.press("tab", "tab", "tab")
        await pilot.press("space")                     # bind to an adapter
        await pilot.press("right")
        await pilot.pause()
        await pilot.press("space", "down", "space", "down", "space")   # all three hosts
        await pilot.press("right")
        await pilot.pause()
        await pilot.press("tab")                       # the per-host tab
        await pilot.press("space")                     # esxi11 through vmk0
        await pilot.press("down", "space")             # esxi12 through vmk0
        await pilot.press("down", "space", "space")    # esxi13 through the other one
        await pilot.press("right")
        await pilot.pause()
        await pilot.press("enter")
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_svmotion_pane_shows_what_the_move_would_cost(snap_compare, monkeypatch):
    """Storage vMotion: the datastores the VM's host can see, and the number that decides
    it — what each would be at once this VM lands on it.

    A host vMotion is chosen on load; this is chosen on space, and the arrival percentage
    is the fact nobody wants to work out from two other numbers while deciding.
    """
    from types import SimpleNamespace

    from zcli_vsphere import inventory, svmotion

    def store(moref, name, free_gb):
        return SimpleNamespace(_moId=moref, name=name), {
            "name": name, "moref": moref, "tag": "ds", "path": f"/dc/ds/{name}",
            "summary.type": "NFS", "summary.capacity": 1000 * 1024**3,
            "summary.freeSpace": free_gb * 1024**3}

    here, here_row = store("ds-1", "NFS-01", 420)
    roomy, roomy_row = store("ds-2", "NFS-02", 800)
    tight, tight_row = store("ds-3", "NFS-03", 60)
    _far, far_row = store("ds-4", "NFS-09", 900)

    host = SimpleNamespace(datastore=[here, roomy, tight])
    vm = SimpleNamespace(name="zbox-01", datastore=[here],
                         runtime=SimpleNamespace(host=host),
                         summary=SimpleNamespace(
                             storage=SimpleNamespace(committed=48 * 1024**3)))

    monkeypatch.setattr(inventory, "rows_for",
                        lambda session, tag: [here_row, roomy_row, tight_row, far_row])
    # The pre-flight is a round trip per datastore; the picture is about the columns.
    monkeypatch.setattr(svmotion, "check", lambda session, vm, plan: plan)

    async def run(pilot):
        from zcli_vsphere.tui.svmotion import SvMotionScreen

        pilot.app.push_screen(SvMotionScreen(
            pilot.app.session, {"name": "zbox-01", "moref": "vm-1", "tag": "vm",
                                "path": "/dc/vm/zbox-01", "obj": vm}))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_svmotion_pane_while_the_move_is_running(snap_compare, monkeypatch):
    """The same pane with its `zcli_result` filled — the state none of the four migration
    snapshots was of.

    Every picture of a migration pane was of the chooser, where the result line is empty,
    so its styling was invisible to the suite: `#svmotion-result` had no rule at all and
    its progress bar sat flush against `zcli_panel_hints` while the two panes beside it
    had a blank line either side. Reported by eye, long after it shipped, because the
    three panes open from three different keys and nobody sees two in one sitting.

    Driven by setting the pane's own state rather than by running a migration: what is
    being photographed is the layout of a pane mid-task, not the task.
    """
    from types import SimpleNamespace

    from zcli_vsphere import inventory, svmotion

    def store(moref, name, free_gb):
        return SimpleNamespace(_moId=moref, name=name), {
            "name": name, "moref": moref, "tag": "ds", "path": f"/dc/ds/{name}",
            "summary.type": "NFS", "summary.capacity": 1000 * 1024**3,
            "summary.freeSpace": free_gb * 1024**3}

    here, here_row = store("ds-1", "NFS-01", 420)
    roomy, roomy_row = store("ds-2", "NFS-02", 800)

    host = SimpleNamespace(datastore=[here, roomy])
    vm = SimpleNamespace(name="zbox-01", datastore=[here],
                         runtime=SimpleNamespace(host=host),
                         summary=SimpleNamespace(
                             storage=SimpleNamespace(committed=48 * 1024**3)))

    monkeypatch.setattr(inventory, "rows_for",
                        lambda session, tag: [here_row, roomy_row])
    monkeypatch.setattr(svmotion, "check", lambda session, vm, plan: plan)

    async def run(pilot):
        from zcli_vsphere.tui.svmotion import SvMotionScreen

        screen = SvMotionScreen(
            pilot.app.session, {"name": "zbox-01", "moref": "vm-1", "tag": "vm",
                                "path": "/dc/vm/zbox-01", "obj": vm})
        pilot.app.push_screen(screen)
        await settle(pilot)
        screen._moving = True
        screen._percent = 68.0
        screen._target = screen.plan.targets[1]
        screen._paint()
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


@pytest.mark.parametrize(
    "pane", sorted(name for name, build in panes.FACTORIES.items() if build is not None))
def test_every_pane_has_a_picture(snap_compare, pane):
    """One snapshot per pane, derived from the registry rather than written per pane.

    Holds: design/README.md §Adding something

    The scenario snapshots above test flows — press this, then that — and they are worth
    keeping, but they cover panes by accident: whichever ones the flow happens to open.
    The NIC pane shipped with no picture at all because nobody thought to add one, which
    is the same failure as the guards that read hand-written lists.

    A pane added tomorrow arrives here with no stored snapshot and fails until somebody
    looks at what it draws.
    """

    async def run(pilot):
        # The log viewer draws whatever the process has logged, which in a full run is
        # whatever the tests before it happened to say — it passed alone and failed in the
        # suite. Seeded with the same fixed lines the dedicated log snapshots use, and
        # seeded here rather than before `snap_compare` so that the boot's own lines
        # cannot land after the seeding.
        _seed_log()
        screen = panes.openable(pilot.app)[pane]
        pilot.app.push_screen(screen)
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_detail_screen_cluster(snap_compare):
    """The cluster page, which the website described and could not show.

    Aggregate capacity, utilisation with consumed and active memory as two bars, the
    per-host table, the VMs and the DRS and HA configuration — the page the *Reading a
    cluster* section is about. It was illustrated with a screenshot of the host *list*,
    which is a different question with a similar shape.
    """
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        cluster = pilot.app.session.cached("cl")[0]
        pilot.app.push_screen(DetailScreen(cluster))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def _cluster_page_with_vsan(snap_compare, monkeypatch, architecture: str) -> bool:
    """The cluster page with the live-only VSAN section forced on, its rows replayed from an
    anonymised capture — the section is empty against the demo fixture (no vSAN service), so
    the website's picture of it has to come from a recording, ESA or OSA."""
    import json

    from tests.test_vsan import _cluster, _mos_for
    from zcli_vsphere import pageview, vsan
    from zcli_vsphere.tui.detail import DetailScreen

    fixture = json.loads(
        (Path(__file__).parent / "fixtures" / f"vsan-{architecture}.json").read_text())
    monkeypatch.setattr(vsan, "_mos", lambda session: _mos_for(fixture))
    rows = pageview.vsan_cluster_rows(object(), _cluster(fixture))
    monkeypatch.setattr(pageview, "vsan_cluster_rows", lambda session, obj: rows)

    async def run(pilot):
        cluster = pilot.app.session.cached("cl")[0]
        pilot.app.push_screen(DetailScreen(cluster))
        await settle(pilot)

    return snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_detail_screen_cluster_vsan_esa(snap_compare, monkeypatch):
    """The cluster page's VSAN section on an ESA cluster — the summary shared with
    `cluster info`, health through disk count, replayed from the ESA capture."""
    assert _cluster_page_with_vsan(snap_compare, monkeypatch, "esa")


def test_detail_screen_cluster_vsan_osa(snap_compare, monkeypatch):
    """The same section on an OSA cluster whose Physical-disk check is red — the twin the
    website shows beside ESA, replayed from the anonymised OSA capture."""
    assert _cluster_page_with_vsan(snap_compare, monkeypatch, "osa")


def test_detail_screen_host_maintenance(snap_compare):
    """A host page with its evacuation pre-flight, which is what the maintenance-mode
    section is about — it was illustrated with the vMotion chooser, a neighbouring pane
    that answers a different question."""
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        host = pilot.app.session.cached("h")[0]
        pilot.app.push_screen(DetailScreen(host))
        await settle(pilot)

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run)


def test_a_view_is_on_screen_before_its_data(snap_compare, monkeypatch):
    """What 0.2.1 changed, as a picture: the pane exists before the answer does.

    Every list view used to fetch from vCenter and only then draw, so switching views
    paused on a round trip with nothing on screen to say why. They mount empty now and
    show this while the worker runs — frame, title, footer and all, so the pane is there
    to read and to leave.

    The spinner is frozen for the picture, as the task pane's is: it takes its frame from
    the clock, which is what makes it a spinner rather than a glyph, and a screenshot of
    one would differ on every run.
    """
    from rich.text import Text
    from textual.widgets import DataTable

    from zcli_vsphere.tui import widgets

    monkeypatch.setattr(widgets.Spinner, "render", lambda self: Text(" ⠋ loading …"))

    async def run_before(pilot):
        from textual.widgets import Static

        await pilot.press(_view_key("pg"))
        # The state a switch passes through: the screen is composed, the worker has not
        # landed. The demo session answers instantly, so the moment has to be held still
        # rather than waited for — table empty, summary empty, identifier line empty,
        # exactly as `ListScreen` mounts before `_load` returns.
        screen = pilot.app.screen
        screen.query_one("#rows", DataTable).clear()
        screen.query_one("#summary", Static).update("")
        screen.query_one("#idline").set_object("", "")
        screen.query_one("#rows", DataTable).loading = True
        await pilot.pause()

    assert snap_compare(_app(), terminal_size=SIZE, run_before=run_before)
