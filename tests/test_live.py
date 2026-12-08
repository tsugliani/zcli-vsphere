"""Live tests against a real vCenter.

Everything here is skipped unless both opt-ins are satisfied — see ``conftest_live.py``.
End-to-end tests additionally need ``--live-e2e``.

    uv run pytest -m "live and not e2e"     # reads only
    uv run pytest -m live --live-e2e        # + create / change / delete

Only behaviour a simulator cannot prove belongs here: the property collector against real
data, the NFC lease, real OVF property injection, the DVS backing branch, and tags.
"""

from __future__ import annotations

import contextlib

import pytest
from pyVmomi import vim

from tests.conftest_live import assert_ours, named, run_prefix, track
from zcli_vsphere import datasets, inventory, ops, rest, vapps

pytestmark = pytest.mark.live


# ── read-only ────────────────────────────────────────────────────────────────


def test_connects_and_reports_the_expected_api(live_session, live_config):
    about = live_session.content.about
    assert about.apiVersion == live_config["env"]["expect_api_version"]


def test_inventory_reads_cost_one_call_per_type(live_session):
    """The collector rule, checked against real data rather than asserted in a comment."""
    calls = {"n": 0}
    original = live_session.collect

    def counted(*args, **kwargs):
        calls["n"] += 1
        return original(*args, **kwargs)

    live_session.collect = counted
    live_session.invalidate()
    try:
        rows = inventory.rows_for(live_session, "vm")
        first = calls["n"]
        assert rows, "the lab should have VMs"
        # ManagedEntity path index + the VM view. Anything per-object would be far more.
        assert first <= 3, f"reading VMs took {first} collector calls"

        inventory.rows_for(live_session, "vm")
        assert calls["n"] == first, "a second read must come from the session cache"
    finally:
        live_session.collect = original


def test_paths_are_built_for_every_object(live_session):
    for tag in ("vm", "h", "ds", "pg", "cl"):
        for row in inventory.rows_for(live_session, tag):
            assert row["path"].startswith("/"), f"{tag} {row.get('name')} has no path"
            assert row["moref"]


def test_resolve_accepts_name_path_and_moref(live_session):
    rows = inventory.rows_for(live_session, "vm")
    sample = rows[0]
    for reference in (sample["name"], sample["path"], sample["moref"]):
        assert inventory.resolve_one(live_session, reference, "vm")["moref"] == sample["moref"]


def test_network_type_comes_from_the_object_not_the_name(live_session, live_config):
    """This lab has a DVPG literally called "VM Network" — a name-based guess fails here."""
    name = live_config["network"]["dvportgroup"]
    row = inventory.resolve_one(live_session, name, "pg")
    assert row["_kind"] == "dvpg"
    assert isinstance(row["obj"], vim.dvs.DistributedVirtualPortgroup)


def test_datastore_has_room_for_the_test_ova(live_session, live_config):
    row = inventory.resolve_one(live_session, live_config["target"]["datastore"], "ds")
    free_gb = row["summary.freeSpace"] / 1024**3
    assert free_gb > live_config["limits"]["max_transfer_gb"] * 2


def test_ovf_descriptor_contract(live_session, live_config):
    """The real zbox keys, asserted against the live URL so an upstream change is caught."""
    from zcli_vsphere import ovf

    spec = live_config["template"]
    descriptor = ovf.fetch(spec["url"])

    assert descriptor.ranged, "the ranged descriptor read should work on this host"
    assert descriptor.single_vm, "a single VirtualSystem, so it can be marked as a template"
    assert descriptor.product == spec["product"]
    assert [p.key for p in descriptor.properties] == spec["properties"]
    # Everything else is answered by the catalog. The one exception is stated in lab.toml
    # rather than here, because it is a fact about the OVA at that URL and it changed once
    # already — this assertion used to read "zbox ships no defaults".
    assert [p.key for p in descriptor.with_defaults] == spec.get("defaults", [])
    assert descriptor.disk_gb == pytest.approx(spec["disk_gb"])


def test_tags_reachable_over_rest(live_session):
    client = rest.client_for(live_session)
    assert isinstance(client.tags(), dict)  # authenticates lazily on first use


# ── end-to-end ───────────────────────────────────────────────────────────────

e2e = pytest.mark.e2e


def _net_map(live_config, descriptor) -> dict[str, str]:
    """Every network the OVA declares, onto the portgroup this lab actually has.

    The OVA calls its network `VM Network`, and one of the two labs has a portgroup with
    that name — so these tests passed against `cloud` while against `zcli-qa` the import
    refused with *no network chosen for 'VM Network'*. A mapping built from the lab file
    works on both, and the refusal it avoids is the tool behaving correctly.
    """
    target = live_config["network"]["dvportgroup"]
    return {name: target for name in (descriptor.networks or ["VM Network"])}


@e2e
def test_prefix_guard_refuses_foreign_objects(live_session):
    """Guard 2 itself: the guard must reject anything this run did not create."""
    with pytest.raises(AssertionError):
        assert_ours("vcsa")
    assert_ours(named("something"))


@e2e
def test_power_cycle(scratch_vm):
    assert_ours(scratch_vm.name)
    assert ops.power_on(scratch_vm) == "poweredOn"
    assert ops.power_on(scratch_vm) == "already on"
    assert ops.power_off(scratch_vm) == "poweredOff"


@e2e
def test_guest_shutdown_refuses_without_tools(scratch_vm):
    """It must never quietly fall back to pulling the cord."""
    from zcli_vsphere.errors import UsageError

    ops.power_on(scratch_vm)
    try:
        with pytest.raises(UsageError) as caught:
            ops.shutdown(scratch_vm)
        assert "Tools" in caught.value.message
        assert "vm off" in (caught.value.hint or "")
    finally:
        ops.power_off(scratch_vm)


@e2e

@e2e
def test_disk_add_grow_and_shrink_refusal(scratch_vm):
    from zcli_vsphere.errors import UsageError

    ops.add_disk(scratch_vm, 1)
    disks = ops.disks(scratch_vm)
    assert len(disks) == 1
    label = ops.disk_label(disks[0])

    grown = ops.grow_disk(scratch_vm, label, 2)
    assert grown["changed"] and grown["to_gb"] == 2

    with pytest.raises(UsageError) as caught:
        ops.grow_disk(scratch_vm, label, 1)
    assert "shrink" in caught.value.message


@e2e
def test_hot_add_branching(scratch_vm):
    ops.power_on(scratch_vm)
    try:
        results = ops.set_hardware(scratch_vm, cpu=2)
        # No hot-add on a bare VM, so the change must be deferred and explained.
        assert results and results[0]["applied"] is False
        assert "hot-add" in results[0]["reason"] or "reduce" in results[0]["reason"]
    finally:
        ops.power_off(scratch_vm)

    applied = ops.set_hardware(scratch_vm, cpu=2)
    assert applied[0]["applied"] is True


@e2e
def test_portgroup_backing_switch_both_ways(live_session, live_config, scratch_vm, target):
    """The classic silent failure: std and dvpg need entirely different backing objects.

    This lab has no standard portgroup, so one is created and removed again — exactly the
    gap recorded in live.toml.
    """
    network = live_config["network"]
    if not network.get("std_portgroup_switch"):
        pytest.skip(f"{live_config['env']['name']} has no standard switch — every uplink is "
                    "on the distributed one, and lab.toml says so")
    host = target["hosts"][0]["obj"]

    std_name = named("std")
    host.configManager.networkSystem.AddPortGroup(
        vim.host.PortGroup.Specification(
            name=std_name, vlanId=0, vswitchName=network["std_portgroup_switch"],
            policy=vim.host.NetworkPolicy(),
        )
    )
    track("portgroup", (host, std_name))

    dvpg = inventory.resolve_one(live_session, network["dvportgroup"], "pg")
    ops.add_nic(scratch_vm, dvpg["obj"])
    nic = ops.nic_label(ops.nics(scratch_vm)[0])
    assert ops.backing_kind(ops.nics(scratch_vm)[0]) == "dvpg"

    # vCenter needs a moment to notice a portgroup added on the host itself.
    std = inventory.await_object(live_session, std_name, "pg")
    result = ops.set_network(live_session, scratch_vm, nic, std["obj"])
    assert (result["was"], result["now"]) == ("dvpg", "std")
    assert ops.backing_kind(ops.nics(scratch_vm)[0]) == "std"

    back = ops.set_network(live_session, scratch_vm, nic, dvpg["obj"])
    assert (back["was"], back["now"]) == ("std", "dvpg")
    assert ops.backing_kind(ops.nics(scratch_vm)[0]) == "dvpg"


@e2e
def test_keystrokes_and_screenshot(live_session, scratch_vm):
    from zcli_vsphere import keystrokes

    ops.power_on(scratch_vm)
    try:
        sequence = keystrokes.encode(["root", "@enter", "@wait:200ms", "@f2"])
        assert keystrokes.send(scratch_vm, sequence, delay_ms=5) == 6

        path, png = ops.screenshot(live_session, scratch_vm)
        assert png.startswith(b"\x89PNG"), "a valid PNG, not an error page"
        assert str(path).endswith(".png")
    finally:
        ops.power_off(scratch_vm)


@e2e
def test_export_guard_fires_before_the_lease(live_session, scratch_vm):
    """Refusing must cost nothing: no lease, no transfer."""
    from zcli_vsphere.errors import UsageError

    ops.power_on(scratch_vm)
    try:
        running = vapps.export_guard(live_session, scratch_vm, is_vapp=False)
        assert running == [scratch_vm.name]
        with pytest.raises(UsageError) as caught:
            vapps.export(live_session, scratch_vm, __import__("pathlib").Path("/tmp/never.ova"))
        assert "powered on" in caught.value.message
    finally:
        ops.power_off(scratch_vm)


@e2e
def test_export_round_trips_through_our_own_parser(live_session, scratch_vm, tmp_path):
    from zcli_vsphere import ovf

    target = tmp_path / f"{run_prefix()}.ova"
    result = vapps.export(live_session, scratch_vm, target, is_vapp=False)
    assert target.exists()
    assert any(f["name"].endswith(".mf") for f in result["files"]), "a manifest is always written"

    descriptor = ovf.fetch(f"file://{target}")
    assert descriptor.single_vm
    assert descriptor.memory_mb == 128


@e2e
def test_template_sync_and_deploy(live_session, live_config, target, tmp_path):
    """The core workflow, end to end: import over a lease, mark, clone, inject properties."""
    from zcli_vsphere import config, importer

    spec = live_config["template"]
    template = config.Template(name=named("tpl"), url=spec["url"])
    descriptor = importer.ovf.fetch(spec["url"]) if hasattr(importer, "ovf") else None
    if descriptor is None:
        from zcli_vsphere import ovf

        descriptor = ovf.fetch(spec["url"])

    template.networks = list(descriptor.networks)
    template.properties = [
        p.model_copy(update={"value": spec["props"].get(p.key)}) for p in descriptor.properties
    ]

    folder_path = f"/{live_session.datacenter_name()}/vm/{named('folder')}"
    plan = importer.build_plan(
        live_session,
        template,
        cluster=target["cluster"]["name"],
        datastore=target["datastore"]["name"],
        folder_path=folder_path,
        network_map=_net_map(live_config, descriptor),
        method="stream",
    )
    assert plan.folder_exists is False, "the folder should be created by the plan"
    track("folder", plan.folder)

    entity = importer.import_ova(live_session, plan)
    track("template", entity)
    live_session.invalidate("tpl")

    row = inventory.resolve_one(live_session, named("tpl"), "tpl")
    assert row["config.template"] is True

    # Deploy and confirm the properties actually reached the clone.
    clone_name = named("clone")
    values = {p.key: (p.value or "", "catalog") for p in template.properties if p.value}
    from zcli_vsphere.cli.sync_cmds import _deploy_one

    vm = _deploy_one(
        live_session, row["obj"], clone_name, plan.folder, plan.pool,
        target["datastore"]["obj"], None, values, {}, power_on=False,
    )
    track("vm", vm)

    injected = dict((k, v) for k, v, _label in ops.vapp_properties(vm))
    assert injected["guestinfo.ipaddress"] == spec["props"]["guestinfo.ipaddress"]
    assert injected["guestinfo.netprefix"] == spec["props"]["guestinfo.netprefix"]

    types = ops.vapp_property_types(vm)
    assert types["guestinfo.password"] == "password", (
        "vCenter promotes password-ish keys and then withholds their value"
    )


@e2e
def test_the_catalog_sequence_the_website_prints_actually_runs(live_session, live_config,
                                                               target, tmp_path):
    """`template add` → `cache` → `sync` → `unsync`, driven as the commands, not the API.

    The library path is covered above. This is the *documented* one: the four commands the
    connect chapter prints, in order, against a real vCenter — and running it by hand is
    what found the boolean bug, because nothing in this suite had ever sent an OVA's own
    default through `CreateImportSpec`.

    A catalog of its own under `tmp_path`, so a test never touches the operator's.
    """
    from zcli_vsphere import config, importer, ovf

    spec = live_config["template"]
    name = named("cat")

    descriptor = ovf.fetch(spec["url"])
    template = config.Template(name=name, url=spec["url"],
                               networks=list(descriptor.networks),
                               properties=list(descriptor.properties))
    # Every property left as the OVA declares it — which is the case that failed: a
    # boolean with an `ova_default` of `false`, refused by vCenter as an invalid value.
    assert any(p.is_boolean and p.ova_default for p in template.properties), (
        "this OVA no longer carries a boolean default, so this test no longer covers "
        "the case it was written for")

    plan = importer.build_plan(
        live_session, template,
        cluster=target["cluster"]["name"],
        datastore=target["datastore"]["name"],
        folder_path=f"/{live_session.datacenter_name()}/vm/{named('cat-folder')}",
        network_map=_net_map(live_config, descriptor),
        method="stream",
    )
    track("folder", plan.folder)
    for prop in template.properties:
        if prop.is_boolean:
            assert plan.properties[prop.key][0] in ("True", "False"), (
                "a boolean reached the import spec in the OVF's own spelling, which "
                "vCenter refuses: " + repr(plan.properties[prop.key]))

    entity = importer.import_ova(live_session, plan)
    track("template", entity)
    live_session.invalidate("tpl")
    row = inventory.resolve_one(live_session, name, "tpl")
    assert row["config.template"] is True, "sync leaves a template, not a VM"

    # And the value vCenter kept is the one that was sent.
    kept = dict((key, value) for key, value, _label in ops.vapp_properties(row["obj"]))
    for prop in template.properties:
        if prop.is_boolean and prop.ova_default is not None:
            assert kept[prop.key] in ("True", "False"), kept[prop.key]


@e2e
def test_tag_lifecycle_and_single_cardinality(live_session, live_config, scratch_vm):
    client = rest.client_for(live_session)

    category_id = client.create_category(named("cat"), cardinality="SINGLE")
    track("category", (client, category_id))
    first = client.create_tag(named("a"), category_id)
    track("tag", (client, first))
    second = client.create_tag(named("b"), category_id)
    track("tag", (client, second))

    tag_a = client.tags()[first]
    tag_b = client.tags()[second]

    assert client.attach(tag_a, scratch_vm._moId) == "attached"
    assert [t.id for t in client.tags_for(scratch_vm._moId)] == [first]

    # SINGLE cardinality replaces rather than accumulating, and says which tag it replaced.
    result = client.attach(tag_b, scratch_vm._moId)
    assert "replaced" in result
    assert [t.id for t in client.tags_for(scratch_vm._moId)] == [second]

    client.detach(tag_b, scratch_vm._moId)
    assert client.tags_for(scratch_vm._moId) == []


@e2e
def test_a_vapp_membership_round_trips(live_session, target, scratch_vm):
    """A VM put into a vApp is read back out of its entity config."""
    pool = target["cluster"]["obj"].resourcePool
    folder = target["cluster"]["obj"].parent.parent.vmFolder

    vapp = vapps.create(named("vapp"), pool, folder)
    track("vapp", vapp)
    live_session.invalidate("va")

    vapps.add_members(vapp, [scratch_vm])

    # What vCenter wrote into the entity config when the VM joined, read back. Setting the
    # start order is no longer something this tool does — the command was removed, and this
    # test kept calling `vapps.set_order` for a release after it went. What is still worth
    # asserting is the round trip that remains: a member added here is a member read back
    # there, with the start-order fields vCenter fills in on its own.
    members = vapps.members(live_session, vapp)
    assert [member.name for member in members] == [scratch_vm.name]
    assert members[0].order >= 0
    assert members[0].moref == scratch_vm._moId

    # Move it back out so the vApp teardown does not take the scratch VM with it.
    vapps.remove_members(pool, [scratch_vm])


# ── zbox guest verification, through VMware Tools ────────────────────────────
#
# zbox-init.sh decides its network from the injected OVF property:
#
#     if [[ -n "$OVF_IPADDRESS" ]]; then  ...static...  else  ...dhcp...  fi
#
# So the property is only truly proven by asking the *guest* what it ended up with, which
# means waiting for Tools rather than trusting the value we wrote into the config.

TOOLS_TIMEOUT = 420


def _wait_for_tools_ip(vm, *, timeout: int = TOOLS_TIMEOUT) -> str | None:
    """Wait for Tools to report a usable address.

    Link-local and loopback are ignored: Tools reports them long before DHCP finishes, and
    accepting one would make the DHCP test pass without a lease.
    """
    import time as _time

    deadline = _time.monotonic() + timeout
    while _time.monotonic() < deadline:
        guest = vm.guest
        if guest and guest.toolsRunningStatus == "guestToolsRunning":
            address = guest.ipAddress
            if address and not address.startswith(("169.254.", "127.")):
                return address
        _time.sleep(5)
    return None


@pytest.fixture(scope="module")
def zbox_template(live_session, live_config, target):
    """One imported zbox template, shared by the guest tests.

    Importing is the slow part (~1 minute for 0.94 GB), so it happens once and both the
    static and DHCP deployments clone from it.
    """
    from zcli_vsphere import config, importer, ovf

    spec = live_config["template"]
    descriptor = ovf.fetch(spec["url"])
    template = config.Template(
        name=named("zbox"),
        url=spec["url"],
        networks=list(descriptor.networks),
        properties=list(descriptor.properties),
    )

    plan = importer.build_plan(
        live_session,
        template,
        cluster=target["cluster"]["name"],
        datastore=target["datastore"]["name"],
        folder_path=f"/{live_session.datacenter_name()}/vm/{named('zboxfolder')}",
        network_map=_net_map(live_config, descriptor),
        method="auto",
    )
    track("folder", plan.folder)
    entity = importer.import_ova(live_session, plan)
    track("template", entity)
    live_session.invalidate("tpl")
    return {"row": inventory.resolve_one(live_session, named("zbox"), "tpl"), "plan": plan,
            "template": template}


def _deploy_zbox(live_session, zbox_template, target, name: str, props: dict[str, str]):
    """Clone the zbox template with the given property values and power it on."""
    from zcli_vsphere.cli.sync_cmds import _deploy_one

    values = {key: (value, "test") for key, value in props.items()}
    vm = _deploy_one(
        live_session,
        zbox_template["row"]["obj"],
        name,
        zbox_template["plan"].folder,
        zbox_template["plan"].pool,
        target["datastore"]["obj"],
        None,
        values,
        {},
        power_on=True,
    )
    track("vm", vm)
    return vm


@e2e
def test_zbox_static_ip_is_confirmed_by_tools(live_session, live_config, zbox_template, target):
    """A static address is only proven once the guest itself reports it."""
    props = dict(live_config["template"]["props"])
    wanted = props["guestinfo.ipaddress"]

    vm = _deploy_zbox(live_session, zbox_template, target, named("static"), props)
    reported = _wait_for_tools_ip(vm)

    assert reported is not None, (
        f"Tools never reported an address within {TOOLS_TIMEOUT}s — "
        "the guest did not boot, or Tools is not running"
    )
    assert reported == wanted, (
        f"guest reports {reported}, but guestinfo.ipaddress was {wanted}: "
        "the OVF property did not reach the guest"
    )

    # Prefix and gateway are worth confirming too — a right address on the wrong prefix is
    # a working test and a broken VM.
    addresses = [
        f"{a.ipAddress}/{a.prefixLength}"
        for nic in (vm.guest.net or [])
        for a in (nic.ipConfig.ipAddress if nic.ipConfig else [])
    ]
    assert f"{wanted}/{props['guestinfo.netprefix']}" in addresses, (
        f"expected {wanted}/{props['guestinfo.netprefix']}, guest has {addresses}"
    )


@e2e
def test_zbox_without_an_ip_falls_back_to_dhcp(live_session, live_config, zbox_template, target):
    """An empty guestinfo.ipaddress must make zbox-init configure DHCP.

    This is the branch that would silently produce an unreachable VM if the property were
    injected as the string "empty" or omitted incorrectly, so it is checked from the guest
    side rather than from the config we wrote.
    """
    props = dict(live_config["template"]["props"])
    static = props["guestinfo.ipaddress"]

    # Everything except the address, exactly as an operator would leave it for DHCP.
    props["guestinfo.ipaddress"] = ""
    props.pop("guestinfo.netprefix", None)
    props.pop("guestinfo.gateway", None)

    vm = _deploy_zbox(live_session, zbox_template, target, named("dhcp"), props)

    # The property must be genuinely empty, not the literal text "empty" or "(empty)".
    injected = dict((k, v) for k, v, _label in ops.vapp_properties(vm))
    assert injected["guestinfo.ipaddress"] in ("", None), (
        f"guestinfo.ipaddress was injected as {injected['guestinfo.ipaddress']!r}; "
        "zbox-init tests it with [[ -n ]] so anything non-empty selects static mode"
    )

    reported = _wait_for_tools_ip(vm)
    if reported is None:
        # No lease is an environment fact, not a defect in the tool: say which, and skip.
        pytest.skip(
            f"no DHCP address within {TOOLS_TIMEOUT}s on "
            f"{live_config['network']['dvportgroup']} — is there a DHCP server on this segment?"
        )

    assert reported != static, (
        f"guest reports the static address {static} despite an empty guestinfo.ipaddress — "
        "the DHCP branch was not taken"
    )
    assert not reported.startswith(("169.254.", "127.")), (
        f"{reported} is link-local: DHCP did not complete"
    )


def test_an_expired_session_recovers(live_session):
    """The reported failure, reproduced and then survived.

    Logging out leaves the connection in exactly the state a thirty-minute idle timeout
    does: the stub is intact, the session behind it is gone, and every managed object
    already handed out raises NotAuthenticated. Nothing in the inventory is touched — the
    only thing this changes is our own session, which it puts back.
    """
    from pyVmomi import vim

    from zcli_vsphere import inventory

    vm = inventory.rows_for(live_session, "vm")[0]["obj"]
    assert vm.name, "a managed object reads before the drop"
    before = live_session.reconnects

    live_session.content.sessionManager.Logout()
    with pytest.raises(vim.fault.NotAuthenticated):
        vm.name  # noqa: B018 - the read is the assertion

    assert live_session.recover(vim.fault.NotAuthenticated(msg="expired")) is True
    assert live_session.reconnects == before + 1
    # The object fetched *before* the drop works again: that is the whole reason for
    # logging in on the existing stub rather than opening a new connection.
    assert vm.name

    live_session.invalidate()
    assert inventory.rows_for(live_session, "h"), "and the batched collector path too"


@pytest.mark.live
def test_the_release_notes_urls_actually_resolve():
    """The report was "the link does not work", and the only test that can catch that is
    one that fetches it.

    No vCenter fixture: it goes to Broadcom and virten and nowhere else, so requiring a
    lab to run it would be requiring the wrong thing. Marked live because it is
    the one class of fault a mocked feed can never show: a URL that parses, renders, and
    404s. Newest three on each product's line — enough to catch a pattern that has moved,
    without hammering somebody's documentation site.
    """
    import httpx

    from zcli_vsphere import lifecycle

    checked = []
    for product in ("vcenter", "esxi"):
        feed = lifecycle.refresh(product)
        newest = sorted(feed.releases.values(), key=lambda r: -r.build)[:3]
        for release in newest:
            response = httpx.get(release.notes_url, timeout=30, follow_redirects=True,
                                 headers={"user-agent": "Mozilla/5.0"})
            checked.append((product, release.name, release.notes_source,
                            response.status_code))

    broken = [row for row in checked if row[3] != 200]
    assert not broken, f"release notes urls that do not resolve: {broken}"


def test_every_esxi_9_notes_shape_resolves():
    """The newest three in the feed cover whatever shape is newest, and that is how 9.1's
    move went unnoticed until a 9.1 build topped the feed. One release per shape the
    derivation knows, fetched, so a page that moves under an older release fails here too.
    """
    import httpx

    from zcli_vsphere import lifecycle

    shapes = ("ESX 9.0.1.0", "ESX 9.0.2.0", "ESXi 9.0.0.0100",       # 9.0 updates, 9.0 patch
              "ESXi 9.1.1.0", "ESXi 9.1.1.0100")                     # 9.1 update, 9.1 patch
    checked = []
    for name in shapes:
        url = lifecycle.esxi_notes(name)
        assert url, name
        response = httpx.get(url, timeout=30, follow_redirects=True,
                             headers={"user-agent": "Mozilla/5.0"})
        checked.append((name, response.status_code, url))
    broken = [row for row in checked if row[1] != 200]
    assert not broken, f"derived esxi notes that do not resolve: {broken}"


def test_the_host_page_lists_its_storage_in_adapter_order(live_session):
    """Asked for after seeing it on a real host: sort the devices by vmhba, like the
    adapters. This needs a host with real storage — the demo fixture carries no host
    config at all, so the section it is about does not exist there.

    The reported host has twenty-six NVMe drives that differ only in a hex string; vCenter
    returned them as vmhba11, vmhba2, vmhba13, vmhba15, vmhba23. Driving the page rather
    than calling `gather`, because the ordering is only worth anything if it survives the
    trip to the screen.
    """
    import asyncio

    from zcli_vsphere import hostinfo
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    row = next((r for r in inventory.rows_for(live_session, "h")
                if r.get("runtime.connectionState") == "connected"), None)
    assert row is not None, "no connected host to read"

    async def drive():
        app = ZcliApp(live_session)
        async with app.run_test(size=(160, 48)) as pilot:
            for _ in range(10):
                await pilot.pause()
            screen = DetailScreen(row)
            app.push_screen(screen)
            for _ in range(40):
                await pilot.pause()
            # `str(title)`: a section heading is a Rich `Text` on this page, and a Text is
            # not hashable — so keying a dict on it fails against every real host.
            return {str(title): rows for title, rows in screen._blocks()}

    blocks = asyncio.run(drive())
    devices = blocks.get("STORAGE DEVICES") or []
    adapters = blocks.get("STORAGE ADAPTERS") or []
    if not devices:
        pytest.skip("host reports no storage devices")

    # The adapter is on the drawn line; read the order off the screen's own text.
    def adapters_named(text):
        return [word for word in text.split() if word.startswith("vmhba")]

    seen = [adapters_named(line.plain)[0] for _, line, _ in devices
            if adapters_named(line.plain)]
    assert seen == sorted(seen, key=hostinfo.adapter_key), seen
    # And the section it was asked to match is in the same order, so the two line up.
    listed = [device for device, _, _ in adapters]
    assert listed == sorted(listed, key=hostinfo.adapter_key), listed
    assert set(seen) <= set(listed), "a device on an adapter the section does not list"


def test_both_surfaces_carry_the_same_sections(live_session):
    """Asked for as a standing rule: what the TUI shows, the CLI must show — and it is on
    a real vCenter that the difference appears, because the demo fixture has no host
    configuration and a host's five configuration sections only exist against a live one.

    Compares the pages against the `info` commands for every type that has both, and
    checks the content lines up rather than only the headings: the VMs a cluster lists
    have to be the same VMs.
    """
    import asyncio
    import io
    from contextlib import redirect_stdout

    from zcli_vsphere.cli import pages
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    builders = {
        "vm": pages._vm_blocks,
        "h": pages._host_blocks,
        "cl": pages._cluster_blocks,
        "ds": pages._ds_blocks,
        "pg": pages._net_blocks,
        "rp": pages._pool_blocks,
    }

    def named(title) -> str:
        text = title.plain if hasattr(title, "plain") else str(title)
        return text.split("[")[0].split("(")[0].strip().lower()

    async def page(row):
        app = ZcliApp(live_session)
        async with app.run_test(size=(160, 48)) as pilot:
            for _ in range(10):
                await pilot.pause()
            screen = DetailScreen(row)
            app.push_screen(screen)
            for _ in range(50):
                await pilot.pause()
            return {named(title): rows for title, rows in screen._blocks() if named(title)}

    missing: dict[str, list[str]] = {}
    for tag, builder in builders.items():
        rows = inventory.rows_for(live_session, tag)
        if not rows:
            continue
        row = rows[0]
        on_screen = asyncio.run(page(row))
        with redirect_stdout(io.StringIO()):
            on_cli = {named(title): rows for title, rows in builder(row, live_session)}
        gap = [name for name in on_screen if name not in on_cli]
        if gap:
            missing[tag] = gap

        # Not only the headings: where both surfaces list objects, they must list the
        # same ones. A section that exists and is empty is the failure this catches.
        if "virtual machines" in on_screen and "virtual machines" in on_cli:
            def names(rows):
                found = set()
                for entry in rows:
                    text = entry[1]
                    plain = text.plain if hasattr(text, "plain") else str(text)
                    # Both surfaces put a glyph in front of a VM — power state on one,
                    # an expand marker on the other — and the name is what is compared.
                    word = plain.strip().lstrip("●○◐■□▸▾▪· ").split()
                    if word and word[0] != "nothing":
                        found.add(word[0])
                return found

            page_vms, cli_vms = names(on_screen["virtual machines"]), names(
                on_cli["virtual machines"])
            assert page_vms == cli_vms, (
                f"{tag}: the page lists {sorted(page_vms - cli_vms)[:4]} and `info` does not")

    assert not missing, (
        "these sections are on the detail page and not in `info`: " + repr(missing))


@e2e
def test_the_nic_pane_moves_a_real_nic_between_portgroups(live_session, scratch_vm, target):
    """The `x` `n` pane, against a real vCenter and its own scratch VM.

    Driven through the pane rather than through `ops.set_network`: the operation was
    already tested, and what was added is the pane that chooses for you — which portgroups
    it offers, and whether pressing Enter on one actually reconfigures the VM. A pane that
    lists the right things and applies nothing looks identical in a screenshot.
    """
    import asyncio

    from zcli_vsphere import ops, pageview
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.nics import NicScreen

    # A portgroup the scratch VM's host can see, chosen the way the pane chooses: the
    # live config names a cluster and hosts, not a network, and picking one by name here
    # would be this test knowing something the feature does not.
    first = pageview.reachable_networks(
        live_session, {"runtime.host": target["hosts"][0]["obj"]})
    if not first:
        pytest.skip("no portgroup is reachable from the target host")
    ops.add_nic(scratch_vm, first[0]["obj"])
    live_session.invalidate("vm")
    row = inventory.resolve_one(live_session, scratch_vm.name, "vm")

    targets = pageview.reachable_networks(live_session, row)
    assert targets, "the host offers no portgroup at all"
    assert all(not net.get("_uplink") for net in targets), "an uplink portgroup is offered"

    started = pageview.vm_nics(live_session, scratch_vm)
    assert started and started[0].mac, "the new NIC has no MAC"
    elsewhere = next((net for net in targets if net["name"] != started[0].network), None)
    spare = None
    if elsewhere is None:
        # A lab with one portgroup cannot demonstrate a move, and skipping would leave the
        # feature unverified against a real vCenter. So the test makes somewhere to move
        # to — a standard portgroup on this host, named with the run prefix like every
        # other object this suite creates, and removed in the `finally` below.
        host = scratch_vm.runtime.host
        switch = next((sw.name for sw in (host.config.network.vswitch or [])), None)
        if switch is None:
            pytest.skip("this host has no standard vSwitch to put a portgroup on")
        spare = named("pg")
        host.configManager.networkSystem.AddPortGroup(
            portgrp=vim.host.PortGroup.Specification(
                name=spare, vlanId=0, vswitchName=switch,
                policy=vim.host.NetworkPolicy()))
        # Both caches: the portgroup list is where the new network appears, and the host
        # rows are where the *reachability* comes from. vCenter takes a moment to reflect
        # a portgroup added on the host, so this waits rather than asserting on the first
        # read — which is a real property of the API and not test flakiness to paper over.
        import time

        elsewhere = None
        for _ in range(20):
            live_session.invalidate("pg")
            live_session.invalidate("h")
            targets = pageview.reachable_networks(live_session, row)
            elsewhere = next((net for net in targets if net["name"] == spare), None)
            if elsewhere is not None:
                break
            time.sleep(0.5)
        assert elsewhere is not None, "the portgroup this test created is not offered"

    async def drive():
        app = ZcliApp(live_session)
        async with app.run_test(size=(120, 34)) as pilot:
            screen = NicScreen(live_session, row)
            app.push_screen(screen)
            for _ in range(30):
                await pilot.pause()
            assert started[0].mac in screen._body().plain, "the MAC is not on the row"
            await pilot.press("enter")
            for _ in range(10):
                await pilot.pause()
            # Walk to the portgroup it is *not* on and take it.
            for _ in range(len(screen.networks)):
                if screen.networks[screen.cursor]["name"] == elsewhere["name"]:
                    break
                await pilot.press("down")
                for _ in range(4):
                    await pilot.pause()
            await pilot.press("enter")
            for _ in range(60):
                await pilot.pause()
            return screen.error

    try:
        error = asyncio.run(drive())
        assert error is None, f"the pane reported: {error}"

        # Read it back from vCenter rather than from the pane: the pane's own copy is what
        # would be wrong if the reconfigure had not actually happened.
        live_session.invalidate("vm")
        after = pageview.vm_nics(live_session, scratch_vm)
        assert after[0].network == elsewhere["name"], (
            f"the NIC is still on {after[0].network}")
    finally:
        if spare is not None:
            # The NIC goes back to where it started before the portgroup can be removed —
            # to *that* network, not to `targets[0]`, which is the list including the new
            # one. Getting this wrong left the portgroup behind on the first run, which is
            # exactly the failure the run-prefix rule exists to make visible.
            home = next((net for net in targets if net["name"] == started[0].network), None)
            with contextlib.suppress(Exception):
                if home is not None:
                    ops.set_network(live_session, scratch_vm, "nic0", home["obj"])
            networks = scratch_vm.runtime.host.configManager.networkSystem
            with contextlib.suppress(Exception):
                networks.RemovePortGroup(pgName=spare)
            # Asserted rather than hoped for: a test that leaves an object behind on a
            # real vCenter has broken the one rule this suite is built around. Polled for
            # the same reason the creation was — vCenter's network list lags a removal by
            # a second or two, and asserting on the first read reports a leak that is not
            # there.
            import time as _time

            for _ in range(20):
                live_session.invalidate("pg")
                if not [r for r in inventory.rows_for(live_session, "pg")
                        if r.get("name") == spare]:
                    break
                _time.sleep(0.5)
            else:
                raise AssertionError(f"the portgroup this test created is still there: {spare}")


def test_a_hosts_storage_devices_are_tagged_from_the_real_thing(live_session):
    """Verified by hand when it landed, and never since. The claims come from two places
    on the host config and a third — the partition table — for the devices the first two
    cannot explain, and none of that can be exercised against the demo fixture, which has
    no host configuration at all.
    """
    from zcli_vsphere import hostinfo, inspection

    row = next((r for r in inventory.rows_for(live_session, "h")
                if r.get("runtime.connectionState") == "connected"), None)
    assert row is not None, "no connected host to read"
    detail = hostinfo.gather(live_session, inspection.object_of(live_session, row))
    assert detail.luns, "the host reports no storage devices at all"

    for lun in detail.luns:
        # Every device says something. The empty string is the state this replaced.
        assert lun.tags or lun.partitions in (0, None), (
            f"{lun.name} has partitions and no claim")
        for tag in lun.tags:
            assert tag == tag.strip() and " " not in tag.strip(" ") or tag in (
                "vsan cache",), f"{lun.name} has a malformed tag {tag!r}"
        # A count is either a number or unknown — never a zero standing in for unknown.
        assert lun.partitions is None or lun.partitions >= 0

    # The one that needed a real host: a device carrying a filesystem is never `none`.
    claimed = [lun for lun in detail.luns if lun.tags]
    assert claimed, "no device on this host is claimed by anything"
    for lun in claimed:
        assert "none" not in lun.tags, f"{lun.name} is both claimed and unclaimed"


def test_the_update_check_answers_for_several_environments(live_session, live_config):
    """`updates` took `--all-envs`, ignored it, and printed a confident table for one
    vCenter. Covered by a stub test; this is the same question asked of real feeds and a
    real inventory."""
    from zcli_vsphere import lifecycle

    feeds = {product: lifecycle.load(product) for product in lifecycle.FEEDS}
    if not any(feeds.values()):
        pytest.skip("no release data cached — run `zcli-vsphere updates --refresh` first")

    about = lifecycle.about_of(live_session)
    assert about is not None, "the vCenter did not report its own version"
    update = lifecycle.for_session(feeds["vcenter"], live_session)
    # Either it is current, or what it is offered is on the same release line and is
    # genuinely newer — never a jump to the next major, and never a downgrade. Both were
    # real bugs: the first offered 8.0 to a 7.0 host, the second ordered by build alone
    # and put 8.0 U2e above 8.0 U3c.
    if update is not None:
        assert update.latest.build > update.running, (
            f"the vCenter runs {update.running} and was offered {update.latest.build}")
        assert str(update.line).split(".")[0] == str(about.version).split(".")[0], (
            f"{about.version} was offered the {update.line} line")

    for host in inventory.rows_for(live_session, "h"):
        newer = lifecycle.for_host(feeds["esxi"], host)
        if newer is None:
            continue
        running = str(host.get("config.product.version", ""))
        assert str(newer.line).split(".")[0] == running.split(".")[0], (
            f"{host['name']} on {running} was offered the {newer.line} line")
        assert newer.latest.build > newer.running, (
            f"{host['name']} was offered an older build than it runs")
        # `behind` is a count of what is between, so the two have to agree.
        assert newer.behind >= 1 and len(newer.between) == newer.behind, (
            f"{host['name']}: {newer.behind} behind but {len(newer.between)} listed")


def test_the_events_pane_pages_against_a_real_vcenter(live_session):
    """vCenter refuses a `ReadNextEvents` larger than a thousand rather than clamping it,
    which is why more than that is a paged read. The stub test proves the paging logic;
    this proves the number vCenter actually enforces has not changed."""
    from zcli_vsphere import ops

    row = next((r for r in inventory.rows_for(live_session, "h")
                if r.get("runtime.connectionState") == "connected"), None)
    assert row is not None

    first = ops.recent_events(live_session, row["obj"], 100)
    assert first, "the host has no events at all"
    assert len(first) <= 100

    # Newest first, and *actually* the newest: this test was written expecting ascending
    # order and instead found the tool reading from the wrong end of the history — 40
    # events from last July on a host with 26,000 of them, which looks exactly like a
    # working events pane unless somebody reads the dates.
    stamps = [item["time"] for item in first if item["time"]]
    assert stamps == sorted(stamps, reverse=True), "the events are not newest first"

    many = ops.recent_events(live_session, row["obj"], 1200)
    assert len(many) >= len(first)
    # A bigger read starts at the same place: more history, not different history.
    assert many[0]["time"] == first[0]["time"], (
        "a paged read starts somewhere else than a single read")
    if len(many) < 1200:
        pytest.skip("this host has less than one page of history")
    assert len(many) == 1200, f"a paged read returned {len(many)}"
    paged = [item["time"] for item in many if item["time"]]
    assert paged == sorted(paged, reverse=True), "the paged read is out of order"


# ── data sets ────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def dataset_vm(live_session, target, e2e):
    """A VM on hardware new enough to hold data sets.

    Its own rather than `scratch_vm` because the hardware version *is* the precondition:
    data sets need virtual hardware 20, and a VM created without naming a version inherits
    the host's default. That default is 21 on this lab and was 14 on the template the
    feature was first tried against — exactly the difference that makes a test pass in one
    place and fail incomprehensibly in another.
    """
    name = named("dsvm")
    spec = vim.vm.ConfigSpec(
        name=name,
        memoryMB=128,
        numCPUs=1,
        guestId="otherGuest",
        version=f"vmx-{datasets.MIN_HARDWARE + 1}",
        files=vim.vm.FileInfo(vmPathName=f"[{target['datastore']['name']}]"),
    )
    vm = ops.task(
        target["cluster"]["obj"].parent.parent.vmFolder.CreateVM_Task(
            config=spec, pool=target["cluster"]["obj"].resourcePool
        )
    )
    track("vm", vm)
    live_session.invalidate("vm")
    return vm


@e2e
def test_data_sets_round_trip_against_a_real_vcenter(live_session, dataset_vm):
    """The whole contract in one pass, because none of it exists in pyVmomi to be typed.

    Data sets are REST-only, so every field name and the shape of the entry body are
    agreements with a running vCenter and nothing else. This is the test that would have
    caught sending `{"value": …}` instead of a bare string, or spelling the access fields
    anything other than `host` and `guest`.
    """
    moref = dataset_vm._moId
    name = named("ds")
    assert_ours(name)

    if datasets.names(live_session, moref) is None:  # pragma: no cover - defensive
        pytest.skip("this vCenter has no data sets")

    datasets.create(live_session, moref, name, description="live suite",
                    host="READ_WRITE", guest="READ_ONLY")
    try:
        assert name in datasets.names(live_session, moref)

        # The two values most likely to be mangled by something well-meaning on the way
        # through: one with newlines, one with every shell metacharacter to hand.
        awkward = {
            "address": "10.0.0.5/24",
            "motd": "line one\nline two\nline three\n",
            "note": 'punctuation: a="b"; c$d, e|f & g\'h #10 (x)',
        }
        for key, value in awkward.items():
            datasets.put(live_session, moref, name, key, value)

        for key, value in awkward.items():
            assert datasets.get(live_session, moref, name, key) == value, f"{key} came back changed"

        item = datasets.info(live_session, moref, name)
        assert item.host == "READ_WRITE"
        assert item.guest == "READ_ONLY" and item.guest_readable
        assert sorted(item.keys) == sorted(awkward)
        # vCenter counts key and value bytes together; the exact total is its business,
        # but it must grow with the content rather than stay at zero.
        assert item.used >= sum(len(k) + len(v) for k, v in awkward.items())

        datasets.delete(live_session, moref, name, "note")
        assert "note" not in datasets.keys(live_session, moref, name)
    finally:
        datasets.delete_set(live_session, moref, name)

    assert name not in datasets.names(live_session, moref)


@e2e
def test_guest_access_none_is_visible_to_the_host_side(live_session, dataset_vm):
    """`guest=NONE` is the setting that makes the feature silently do nothing, so the
    reporting of it has to be right against a real vCenter rather than a stub: the entry is
    written, reads back fine from here, and the guest is refused it."""
    moref = dataset_vm._moId
    name = named("dsblind")
    assert_ours(name)

    datasets.create(live_session, moref, name, description="host only",
                    host="READ_WRITE", guest="NONE")
    try:
        datasets.put(live_session, moref, name, "apikey", "not-for-the-guest")
        item = datasets.info(live_session, moref, name)

        assert not item.guest_readable
        assert datasets.guest_blind([item]) == [name]
        # The trap in full: everything on this side succeeds.
        assert datasets.get(live_session, moref, name, "apikey") == "not-for-the-guest"

        # And the remedy works without recreating it.
        fixed, what = datasets.ensure(live_session, moref, name, guest="READ_ONLY")
        assert fixed.guest_readable and "guest" in what
    finally:
        datasets.delete_set(live_session, moref, name)


@e2e
def test_a_virtual_machine_too_old_for_data_sets_says_which(live_session, target, e2e):
    """The error an operator is most likely to meet first, and the one that used to arrive
    as `The operation is not supported.` with nothing to act on."""
    from zcli_vsphere.errors import UsageError

    name = named("dsold")
    spec = vim.vm.ConfigSpec(
        name=name, memoryMB=128, numCPUs=1, guestId="otherGuest", version="vmx-14",
        files=vim.vm.FileInfo(vmPathName=f"[{target['datastore']['name']}]"),
    )
    vm = ops.task(
        target["cluster"]["obj"].parent.parent.vmFolder.CreateVM_Task(
            config=spec, pool=target["cluster"]["obj"].resourcePool))
    track("vm", vm)

    with pytest.raises(UsageError) as caught:
        datasets.names(live_session, vm._moId)
    assert "cannot hold data sets" in str(caught.value)
    assert str(datasets.MIN_HARDWARE) in (caught.value.detail or "")


@pytest.mark.e2e
def test_an_export_descriptor_is_one_vcenter_will_take_back(live_session, live_config):
    """The round trip, on a real vCenter, without moving a byte.

    An export lease is opened, the descriptor is built exactly as `vapps.export` builds it,
    `CreateImportSpec` is asked whether it would accept it — which is the call that failed
    on a synced template — and the lease is aborted. No disk is transferred, and nothing on
    the estate changes.

    Marked end-to-end because it takes a lease on a VM, which is a lock other work can notice,
    not because it writes anything.
    """
    from pyVmomi import vim

    from zcli_vsphere import inventory
    from zcli_vsphere.vapps import _await_lease, _disk_capacities

    candidates = [row for row in inventory.rows_for(live_session, "vm")
                  if row.get("runtime.powerState") == "poweredOff"]
    if not candidates:
        pytest.skip("no powered-off VM to export from")
    vm = candidates[0]["obj"]

    lease = vm.ExportVm()
    try:
        _await_lease(lease)
        urls = [device for device in lease.info.deviceUrl if device.disk]
        if not urls:
            pytest.skip("that VM has no disks to export")
        capacities = _disk_capacities(vm, urls)
        assert all(capacity > 0 for capacity in capacities), capacities

        files = [vim.OvfManager.OvfFile(deviceId=device.key, path=f"probe-{index}.vmdk",
                                        size=1 << 20, capacity=capacity,
                                        populatedSize=1 << 20)
                 for index, (device, capacity) in enumerate(zip(urls, capacities,
                                                                strict=True))]
        # Every *other* file the lease offers, which for a VM holding an ISO is the CD-ROM
        # image. Declared without a capacity, because a capacity is what makes the OVF
        # schema call something a Disk — and undeclared, the drive comes out pointing at
        # the source datastore's `_deviceImage-0.iso`, which the import cannot find.
        files += [vim.OvfManager.OvfFile(deviceId=device.key, path=f"probe-file{index}.iso",
                                         size=device.fileSize or 1)
                  for index, device in enumerate(lease.info.deviceUrl) if not device.disk]
        made = live_session.content.ovfManager.CreateDescriptor(
            obj=vm, cdp=vim.OvfManager.CreateDescriptorParams(ovfFiles=files, name="probe"))
        assert not made.error, made.error
        assert 'ovf:capacity="0"' not in made.ovfDescriptor, (
            "the descriptor says the disk has no size, which is what made every exported "
            "OVA unimportable")
        # A CD-ROM that says `vmware.cdrom.iso` and points at nothing is the second half of
        # the same bug: on import vCenter resolves it to the source's own backing path.
        if "vmware.cdrom.iso" in made.ovfDescriptor:
            assert "ovf:/file/" in made.ovfDescriptor, (
                "an ISO drive in the descriptor with no file inside the archive")

        target = inventory.resolve_one(
            live_session, live_config["target"]["datastore"], "ds")["obj"]
        pool = inventory.rows_for(live_session, "rp")[0]["obj"]
        # Every network the descriptor declares, mapped to the lab's portgroup — exactly what
        # `importer._create_import_spec` does. Without it, CreateImportSpec on a VDS-only host
        # (no standard vSwitch to auto-map onto) answers `OvfNoHostNic: "Host did not have any
        # virtual network defined"`, which is a missing mapping, not a bad descriptor.
        import re

        dvpg = inventory.resolve_one(
            live_session, live_config["network"]["dvportgroup"], "pg")["obj"]
        net_names = re.findall(r'<Network ovf:name="([^"]+)"', made.ovfDescriptor)
        spec = live_session.content.ovfManager.CreateImportSpec(
            ovfDescriptor=made.ovfDescriptor, resourcePool=pool, datastore=target,
            cisp=vim.OvfManager.CreateImportSpecParams(
                entityName="zcli-import-probe",
                networkMapping=[vim.OvfManager.NetworkMapping(name=name, network=dvpg)
                                for name in net_names]))
        assert not spec.error, [getattr(e, "msg", str(e)) for e in spec.error]
    finally:
        lease.HttpNfcLeaseAbort()


@e2e
def test_a_vapp_export_gives_each_member_the_capacity_it_actually_has(
        live_session, target, tmp_path):
    """The multi-member half of the export, which nothing had ever run against a vCenter.

    `vm export` had four faults in it and every one of them is in code `vapp export` shares.
    The one that is *only* reachable here is the matching: a vApp leases the disks of
    several VMs at once, and `_disk_capacities` maps each back to its own member by the
    moref inside the lease's device key. Matched by position instead — which is what the
    code did before there was a reason to look — one member's capacity lands on another
    member's disk, and the OVA is wrong in a way that still imports.

    So the two members are built with **different** disk sizes on purpose. A mapping that
    is off by one shows up as a swapped pair rather than as nothing at all.
    """
    import re
    import tarfile

    from pyVmomi import vim

    from zcli_vsphere import ops

    datastore = target["datastore"]["name"]
    folder = target["cluster"]["obj"].parent.parent.vmFolder
    pool = target["cluster"]["obj"].resourcePool

    vapp = vapps.create(named("expvapp"), pool, folder)
    track("vapp", vapp)
    live_session.invalidate("va")

    # Sizes far enough apart that no rounding can confuse them, and small enough that an
    # empty thin disk exports in seconds.
    wanted = {named("expvm-a"): 64, named("expvm-b"): 192}
    built = []
    for name, megabytes in wanted.items():
        controller = vim.vm.device.VirtualLsiLogicController(
            key=-101, busNumber=0, sharedBus="noSharing")
        disk = vim.vm.device.VirtualDisk(
            key=-102, unitNumber=0, controllerKey=-101, capacityInKB=megabytes * 1024,
            backing=vim.vm.device.VirtualDisk.FlatVer2BackingInfo(
                diskMode="persistent", thinProvisioned=True, fileName=f"[{datastore}]"))
        member = ops.task(folder.CreateVM_Task(
            config=vim.vm.ConfigSpec(
                name=name, memoryMB=128, numCPUs=1, guestId="otherGuest",
                files=vim.vm.FileInfo(vmPathName=f"[{datastore}]"),
                deviceChange=[
                    vim.vm.device.VirtualDeviceSpec(
                        operation=vim.vm.device.VirtualDeviceSpec.Operation.add,
                        device=controller),
                    vim.vm.device.VirtualDeviceSpec(
                        operation=vim.vm.device.VirtualDeviceSpec.Operation.add, device=disk,
                        fileOperation=vim.vm.device.VirtualDeviceSpec.FileOperation.create),
                ]),
            pool=pool))
        track("vm", member)
        built.append(member)
    live_session.invalidate("vm")

    # Into the vApp the way the tool does it: a vApp is a resource pool, so joining one is
    # a pool move. Creating a VM *in* one is not — `CreateVM_Task` with a vApp as its pool
    # is refused with `A specified parameter was not correct: pool`.
    vapps.add_members(vapp, built)
    live_session.invalidate("va")

    members = vapps.members(live_session, vapp)
    assert sorted(member.name for member in members) == sorted(wanted), members

    archive = tmp_path / f"{run_prefix()}-vapp.ova"
    result = vapps.export(live_session, vapp, archive, is_vapp=True)
    assert archive.exists()
    assert sum(1 for f in result["files"] if f["name"].endswith(".vmdk")) == 2, result["files"]

    with tarfile.open(archive) as tar:
        descriptor = tar.extractfile(
            next(m for m in tar.getnames() if m.endswith(".ovf"))).read().decode()

    # A vApp is a VirtualSystemCollection, so both machines are in one descriptor — and
    # each `<Disk>` carries the capacity of the member it belongs to.
    units = {"byte * 2^20": 1024 ** 2, "byte * 2^30": 1024 ** 3, "byte": 1}
    sizes = []
    for element in re.findall(r"<Disk [^>]*/>", descriptor):
        capacity = int(re.search(r'ovf:capacity="(\d+)"', element).group(1))
        allocation = re.search(r'ovf:capacityAllocationUnits="([^"]+)"', element)
        sizes.append(capacity * units[allocation.group(1) if allocation else "byte"])

    assert sorted(sizes) == sorted(size * 1024 ** 2 for size in wanted.values()), (
        f"the disks came out as {sizes}, and the members were built as {wanted} — a "
        "capacity that landed on the wrong member is a mapping done by position")
    assert 'ovf:capacity="0"' not in descriptor

    # And the members come out of the vApp before teardown, so destroying it does not take
    # a VM this run also tracked and would then fail to find.
    vapps.remove_members(pool, built)


@e2e
def test_a_nic_moved_between_networks_lands_on_the_right_backing(live_session, live_config,
                                                                 scratch_vm):
    """The failure this guards against is silent, and `ops.set_network` says so in a comment:
    a backing object of the wrong *kind* is accepted by vCenter and then does nothing.

    A distributed portgroup needs a `DistributedVirtualPortBackingInfo` carrying the switch
    UUID and the portgroup key; a standard one needs a `NetworkBackingInfo` with a device
    name. Send the second where the first belongs and `ReconfigVM_Task` succeeds, the
    command prints what it meant to do, and the NIC is on the network it was already on. No
    unit test can see that — the recorded estate accepts whatever it is handed, exactly as
    the real one does.

    So this asserts what came *back*: the backing kind, the identifier inside it, and the
    network name read through the tool's own reader, which is what a listing would show.
    """
    from pyVmomi import vim

    from zcli_vsphere import ops

    # `_uplink` is the field the listing draws its kind from, and an uplink portgroup is
    # not something a VM NIC may be connected to — vCenter refuses the reconfigure, which
    # is how this test first failed.
    networks = [row for row in inventory.rows_for(live_session, "pg")
                if row.get("name") and not row.get("_uplink")]
    if len(networks) < 2:
        pytest.skip("this lab has fewer than two portgroups to move between")

    first, second = networks[0], networks[1]
    ops.add_nic(scratch_vm, first["obj"])
    nic = ops.nics(scratch_vm)[0]
    label = ops.nic_label(nic)

    moved = ops.set_network(live_session, scratch_vm, label, second["obj"], connect=False)
    assert moved["network"] == second["name"]

    device = ops.find_nic(scratch_vm, label)
    if isinstance(second["obj"], vim.dvs.DistributedVirtualPortgroup):
        assert isinstance(
            device.backing,
            vim.vm.device.VirtualEthernetCard.DistributedVirtualPortBackingInfo), (
            f"a dvpg got {type(device.backing).__name__}, which vCenter accepts and ignores")
        assert device.backing.port.portgroupKey == second["obj"].key
    else:
        assert isinstance(device.backing,
                          vim.vm.device.VirtualEthernetCard.NetworkBackingInfo)
        assert device.backing.deviceName == second["name"]

    # And the name the tool reads back off the device is the one it was moved to — the
    # listing and the reconfigure agreeing is the whole of what an operator sees.
    assert ops.network_name(live_session, device) == second["name"]

    # Back where it started, so the fixture VM is handed on as it was found.
    ops.set_network(live_session, scratch_vm, label, first["obj"], connect=False)
    assert ops.network_name(live_session, ops.find_nic(scratch_vm, label)) == first["name"]


@e2e
def test_what_a_mount_does_before_it_mounts(live_session, live_config, target):
    """`datastore mount` and `datastore rm` against real hosts, for everything that can be
    proven without a share this lab does not have.

    What is **not** covered here, and why: a genuinely new mount needs an export the filer
    serves and vSphere has not mounted, and there is not one — `/FILER/STORAGE01/NFS-06` is
    answered with *The NFS server denied the mount request*. Add an idle export to the lab
    filer and the missing half of this test is ten lines. Until then these four paths are
    the ones that actually run in anger, and all four are real calls to a real vCenter:

    * the share is read off an existing datastore, which is what `ds mount` copies;
    * a share already mounted is reported as such rather than mounted twice;
    * a datastore holding VMs refuses to be removed, and names what is in the way;
    * a share the server denies fails per host, with the server's own sentence.
    """
    from zcli_vsphere import mounts
    from zcli_vsphere.errors import UsageError

    name = live_config["target"]["files_datastore"]
    datastore = inventory.resolve_one(live_session, name, "ds")["obj"]

    share = mounts.share_of(datastore)
    assert share.server and share.folder.startswith("/"), share
    assert share.name == name

    # Every host that has it, and every host that does not — the two halves a plan is made
    # of. In this lab the second is empty, and that is the assertion: a share on all three
    # hosts leaves nothing to do.
    with_it = mounts.hosts_with(live_session, datastore)
    without = mounts.hosts_without(live_session, datastore)
    assert with_it, f"{name} is mounted nowhere"
    assert not [row for row in without if row in with_it]

    # Mounting what is already there is the outcome asked for, so it succeeds and changes
    # nothing. Run against one host to keep it quick.
    plan = mounts.Plan(share=share, hosts=with_it[:1])
    results = mounts.mount(plan)
    assert results and all(item.ok for item in results), results
    assert any("already" in (item.detail or "") for item in results), results

    # And the guard, which is the reason `datastore rm` is safe to have at all.
    if mounts.registered_on(datastore):
        with pytest.raises(UsageError) as caught:
            mounts.removable(datastore)
        assert "still has" in caught.value.message
        assert "VM" in caught.value.message or "template" in caught.value.message


@e2e
def test_a_share_the_server_denies_fails_per_host_and_creates_nothing(live_session,
                                                                      live_config, target):
    """The other half of a mount, and the half an operator meets more often: a path the NFS
    server will not serve. It must fail *per host*, say what the server said, and leave no
    datastore behind — exit 7, partial, not a traceback."""
    from zcli_vsphere import mounts

    real = mounts.share_of(
        inventory.resolve_one(live_session, live_config["target"]["files_datastore"], "ds")["obj"])
    nowhere = mounts.Share(name=named("nfs"), server=real.server,
                           folder=f"{real.folder.rsplit('/', 1)[0]}/{named('export')}")

    hosts = mounts.hosts_with(
        live_session,
        inventory.resolve_one(live_session, live_config["target"]["datastore"], "ds")["obj"])[:1]
    results = mounts.mount(mounts.Plan(share=nowhere, hosts=hosts))

    assert results and not any(item.ok for item in results), results
    assert any(item.detail for item in results), "the server's own sentence is the useful part"

    live_session.invalidate("ds")
    assert not [row for row in inventory.rows_for(live_session, "ds")
                if row.get("name") == nowhere.name], "a failed mount left a datastore behind"
