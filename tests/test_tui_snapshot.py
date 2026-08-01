"""SVG snapshot tests for the TUI.

A layout regression shows up here as an image diff rather than as a bug report. The
fixture session means these need no vCenter, so they run in the default suite.

Update deliberately, never reflexively:  uv run pytest -m unit --snapshot-update
"""

from __future__ import annotations

import pytest

from zcli_vsphere.demo import DemoSession
from zcli_vsphere.tui.app import ZcliApp

pytestmark = [pytest.mark.unit, pytest.mark.snapshot]

SIZE = (100, 30)


def _app(*, icons: bool = True) -> ZcliApp:
    app = ZcliApp(DemoSession())
    # Snapshots must not depend on whatever is in the developer's own config.
    app.settings = app.settings.model_copy(update={"icons": icons, "hide_agent_vms": True})
    return app


def test_explorer_without_icons(snap_compare):
    """The fallback is the whole point of the setting, so it is snapshotted too."""
    assert snap_compare(_app(icons=False), terminal_size=SIZE)


def test_settings_screen(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, press=["f10"])


def test_explorer_hosts_and_clusters(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE)


def test_explorer_vms_and_folders(snap_compare):
    """`V` is the lens key. This pressed `tab` until the view bar claimed it, at which
    point the test kept passing while snapshotting the VM list instead."""
    assert snap_compare(_app(), terminal_size=SIZE, press=["V"])


def test_explorer_storage(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, press=["S"])


def test_explorer_networks(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, press=["N"])


def test_network_list(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, press=["2"])


def test_datastore_list(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, press=["3"])


def test_palette_groups_every_type(snap_compare):
    keys = ["ctrl+k", *"zpod"]
    assert snap_compare(_app(), terminal_size=SIZE, press=keys)


def test_palette_prefix_scopes_to_one_group(snap_compare):
    keys = ["ctrl+k", *"pg:mgmt"]
    assert snap_compare(_app(), terminal_size=SIZE, press=keys)


def test_compute_picker(snap_compare):
    """Compute is chosen from the explorer tree, with Enter meaning select."""
    from zcli_vsphere.tui.deploy import ComputePicker

    async def run(pilot):
        pilot.app.push_screen(ComputePicker(pilot.app.session))
        for _ in range(8):
            await pilot.pause()

    assert snap_compare(_app(), terminal_size=(110, 30), run_before=run)


def test_sync_placement_question(snap_compare):
    """`several datastores — choose one` used to be the end of the road."""
    from zcli_vsphere.tui.deploy import PlacementForm

    async def run(pilot):
        pilot.app.push_screen(PlacementForm(
            pilot.app.session, "sync → cloud", "several datastores — choose one"))
        for _ in range(8):
            await pilot.pause()

    assert snap_compare(_app(), terminal_size=(110, 30), run_before=run)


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
        for _ in range(8):
            await pilot.pause()

    assert snap_compare(_app(), terminal_size=(110, 40), run_before=run)


def test_palette_finds_a_mac_address(snap_compare):
    """Troubleshooting starts with what you have: a MAC off a switch port or a DHCP lease.

    MACs are not on the collected row, so the index behind this is built on the first
    MAC-shaped query and cached — one call, measured at 0.22 s for 77 VMs on production.
    """
    from zcli_vsphere import inventory

    mac = inventory.macs(DemoSession())["vm-2004"][0]
    assert snap_compare(_app(), terminal_size=SIZE, press=["ctrl+k", *mac])


def test_palette_finds_an_ip_address(snap_compare):
    """The other thing you have in your hand — from a firewall log or a ping that answered."""
    assert snap_compare(_app(), terminal_size=SIZE, press=["ctrl+k", *"10.60.20.4"])


def test_palette_finds_a_guest_hostname(snap_compare):
    """The guest's own name, which is not always the VM's. Every workload here reports a
    domain that appears nowhere in its VM name, so this matches on `guest.hostName` alone."""
    assert snap_compare(_app(), terminal_size=SIZE, press=["ctrl+k", *"zpod.lab"])


def test_palette_no_matches(snap_compare):
    keys = ["ctrl+k", *"zzzz"]
    assert snap_compare(_app(), terminal_size=SIZE, press=keys)


def _seed_catalog() -> None:
    """Give the template screen something to show, in the isolated test config."""
    from zcli_vsphere import config

    tpl = config.Template(
        name="zbox-13.6",
        url="https://cloud.tsugliani.fr/ova/zbox-13.6.ova",
        description="Amazing Linux Template",
        size=1006775808,
        product="zBox Appliance",
        version="13.6",
        vendor="Timo Sugliani",
        disk_gb=50.0,
        networks=["VM Network"],
        properties=[
            config.OvfProperty(key="guestinfo.hostname", label="Hostname", value="zcli-vsphere-test"),
            config.OvfProperty(key="guestinfo.ipaddress", label="IP Address"),
            config.OvfProperty(key="guestinfo.netprefix", label="Prefix", value="26"),
            config.OvfProperty(key="guestinfo.gateway", label="Gateway", value="10.60.60.1"),
            config.OvfProperty(key="guestinfo.dns", label="DNS", value="10.60.60.2"),
            config.OvfProperty(key="guestinfo.domain", label="Domain", value="cloud.zpod.io"),
            config.OvfProperty(key="guestinfo.password", label="Root Password", value="secret"),
            config.OvfProperty(key="guestinfo.sshkey", label="SSH Public Key"),
        ],
    )
    config.save(config.Config(templates={"zbox-13.6": tpl}))


def test_template_manager(snap_compare):
    _seed_catalog()
    assert snap_compare(_app(), terminal_size=SIZE, press=["ctrl+t"])


def test_template_manager_empty(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, press=["ctrl+t"])


def test_env_manager(snap_compare):
    """The environment manager with one environment registered."""
    from zcli_vsphere import config

    config.save(
        config.Config(
            default_env="cloud",
            environments={
                "cloud": config.Environment(
                    name="cloud",
                    host="vcsa.cloud.zpod.io",
                    user="administrator@cloud.zpod.io",
                    password="x",
                    insecure=True,
                    api_version="8.0.3.0",
                    # Deliberately unset: "LAST OK" is relative to now(), which would
                    # make this snapshot differ on every run. _ago() is unit-tested.
                    last_ok=None,
                )
            },
        )
    )
    assert snap_compare(_app(), terminal_size=SIZE, press=["ctrl+e"])


def test_env_manager_first_run(snap_compare):
    """Nothing configured: the app must offer a form, not an error."""
    from zcli_vsphere.tui.app import ZcliApp

    assert snap_compare(ZcliApp(None), terminal_size=SIZE)


def test_env_add_form(snap_compare):
    """Every field the CLI prompts for, including the TLS verify toggle."""
    from zcli_vsphere.tui.app import ZcliApp

    assert snap_compare(ZcliApp(None), terminal_size=SIZE, press=["a"])


def test_detail_screen_vm(snap_compare):
    """Enter on a VM opens its full view with the actions available."""
    assert snap_compare(_app(), terminal_size=SIZE,
                        press=["down", "down", "down", "down", "enter"])


def test_related_picker(snap_compare):
    """`v` on any object lists everything reachable from it, grouped by type."""
    assert snap_compare(_app(), terminal_size=SIZE,
                        press=["down", "down", "down", "down", "enter", "v"])


def test_detail_screen_vapp(snap_compare):
    """A vApp is a handful of VMs read together, so each member carries a CPU and a memory
    bar — the comparison is the reason you opened it."""
    from zcli_vsphere.tui.detail import DetailScreen

    async def run(pilot):
        vapp = max(pilot.app.session.cached("va"), key=lambda r: len(r.get("vm") or []))
        pilot.app.push_screen(DetailScreen(vapp))
        for _ in range(8):
            await pilot.pause()

    assert snap_compare(_app(), terminal_size=(150, 34), run_before=run)


def test_detail_screen_datastore(snap_compare):
    """A read-only type says so, rather than showing an empty actions pane."""
    assert snap_compare(_app(), terminal_size=SIZE, press=["S", "down", "enter"])


def test_alarm_pane(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, press=["4"])


def test_alarm_pane_hides_acknowledged(snap_compare):
    assert snap_compare(_app(), terminal_size=SIZE, press=["4", "a"])


def test_task_pane(snap_compare):
    """Also pins the footer text: a fixture session cannot be pushed to, so it must say
    it is polling rather than claim a liveness it does not have."""
    assert snap_compare(_app(), terminal_size=SIZE, press=["5"])


def test_search_pane(snap_compare):
    """Every object, filtered live. `esxi1` hits VMs, hosts and datastores at once, and
    each row carries the same type marker the tree uses."""
    assert snap_compare(_app(), terminal_size=SIZE, press=["6", *"esxi1"])


def test_search_view_options(snap_compare):
    """Ctrl+F: the three controls, with the rule that ties them stated on the row it
    applies to rather than left to be discovered by pressing enter."""
    assert snap_compare(_app(), terminal_size=SIZE, press=["6", "ctrl+f"])


def test_help_overlay(snap_compare):
    """The overlay exists because Ctrl+E and 8 were undiscoverable without it."""
    assert snap_compare(_app(), terminal_size=SIZE, press=["question_mark"])
