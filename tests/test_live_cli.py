"""The live tier, driving the commands.

`tests/test_live.py` proves the *library* against a real vCenter: `ops.power_on` returns
"poweredOn", `vapps.members` reads an entity config, the NFC lease transfers a disk. All of
it is worth having and none of it runs a command. What an operator types is
`zcli-vsphere vm on web01`, and between that and `ops.power_on` sit the argument parsing,
the resolution of a name to an object, the confirmation, the exit code and the output —
which is where the faults an operator actually meets have all been.

So this file runs the console script. Same session, same lab, same guards; the difference
is that every assertion is about a command line: what it printed, what it exited with, and
what the vCenter looked like afterwards.

Everything that changes state happens to objects this run created — a VM, a vApp, a tag —
so the lab's own workloads are never touched. Four command groups cannot be covered that
way and are listed at the bottom of this file with the reason.
"""

from __future__ import annotations

import contextlib
import json
import time

import pytest

from tests.clirun import OK, USAGE, invoke
from tests.conftest_live import assert_ours, named, run_prefix, track, untrack

pytestmark = pytest.mark.live

e2e = pytest.mark.e2e


def cli(monkeypatch, live_session, argv: list[str], *, answers=None):
    """One command line, against the lab, exactly as the console script runs it."""
    return invoke(monkeypatch, argv, session=live_session, answers=answers)


def payload(monkeypatch, live_session, argv: list[str]):
    """The same, with `--json`, parsed."""
    result, out = cli(monkeypatch, live_session, ["--json", *argv])
    assert result.exit_code == 0, f"{' '.join(argv)} exited {result.exit_code}: {out[-400:]}"
    return json.loads(out)


def test_vm_protected_lists_the_appliances_the_guard_covers(monkeypatch, live_session):
    """The audit of what the tool refuses, read the same way the guard decides one VM. The
    lab runs its own vCenter and a set of management appliances, so both kinds show up: a
    row whose reason is the session's vCenter, and at least one with an OVF product."""
    rows = payload(monkeypatch, live_session, ["vm", "protected"])
    assert rows, "the lab runs at least its own vCenter"
    assert any(item["reason"] == "this session's vCenter" for item in rows), rows
    assert any(item["product"] for item in rows), "the lab runs management appliances"


def test_vsan_read_verbs_report_on_a_real_cluster(monkeypatch, live_session):
    """The four vSAN reads against a real cluster — each answers, and `--json` carries the
    same shape the offline captures replay. A read only: no verb here changes anything, so
    it runs in the read-only tier. Skipped where a lab runs no vSAN cluster."""
    from zcli_vsphere import inventory
    from zcli_vsphere import vsan as vsan_mod

    if not any(vsan_mod.is_vsan(row["obj"]) for row in inventory.rows_for(live_session, "cl")):
        pytest.skip("no vSAN cluster in this lab")

    health = payload(monkeypatch, live_session, ["vsan", "health"])
    assert health["overall"] and health["groups"]
    capacity = payload(monkeypatch, live_session, ["vsan", "capacity"])
    assert capacity["capacity_bytes"] > 0 and 0.0 <= capacity["used_percent"] <= 100.0
    resync = payload(monkeypatch, live_session, ["vsan", "resync"])
    assert resync["active"] is (resync["objects"] > 0)
    disks = payload(monkeypatch, live_session, ["vsan", "disks"])
    assert disks["architecture"] in {"OSA", "ESA", "mixed", "none"}
    # Grouped per host since the payload took the API's shape: `groups[].disks[]`.
    assert any(group["disks"] for group in disks["groups"]), "a running vSAN cluster has disks"

    # The same status is a section on the cluster page, the summary both surfaces read from
    # one `pageview` function — so `cluster info` carries it too, not only the `vsan` group.
    vsan_cluster = next(row["name"] for row in inventory.rows_for(live_session, "cl")
                        if vsan_mod.is_vsan(row["obj"]))
    result, out = cli(monkeypatch, live_session, ["cluster", "info", vsan_cluster])
    assert result.exit_code == OK, out[-400:]
    assert "VSAN" in out, "the cluster page shows the shared vSAN section"


# ── reads ────────────────────────────────────────────────────────────────────
#
# One case per listing, because a listing that breaks breaks for one type at a time: a
# property that stopped being collected, a column that reads a field the newer build
# renamed. The recorded estate cannot catch those — it *is* a recording of them.
LISTINGS = [
    ["vm", "list"], ["host", "list"], ["cluster", "list"], ["datastore", "list"],
    ["datastore", "cluster", "list"], ["network", "list"], ["pool", "list"],
    ["vapp", "list"], ["alarm", "list"], ["vm", "template", "list"],
    ["template", "list"], ["template", "status"], ["tag", "list"],
    ["ls", "/"], ["ls", "/", "--tree"],
]


@pytest.mark.parametrize("argv", LISTINGS, ids=[" ".join(a) for a in LISTINGS])
def test_a_listing_command_answers_a_real_vcenter(monkeypatch, live_session, argv):
    result, out = cli(monkeypatch, live_session, argv)
    assert result.exit_code == 0, f"exited {result.exit_code}: {out[-400:]}"
    assert out.strip(), "printed nothing"


@pytest.mark.parametrize("argv", LISTINGS, ids=[" ".join(a) for a in LISTINGS])
def test_a_listing_command_answers_in_json(monkeypatch, live_session, argv):
    """The payload is the surface a script depends on, and the one nobody looks at."""
    data = payload(monkeypatch, live_session, argv)
    assert isinstance(data, (list, dict)), f"{argv} returned {type(data).__name__}"


def test_the_detail_pages_print_for_every_type_the_lab_has(monkeypatch, live_session,
                                                           live_config):
    """`info` on one object of every type, by name, through the command line.

    The parity suite compares the CLI's sections with the TUI's against the fixture. This
    is the other half: the fixture cannot answer a host's configuration sections at all, so
    the only place `host info -s storage-devices` runs is here.
    """
    from zcli_vsphere import inventory

    printed = {}
    for tag, command in (("vm", ["vm", "info"]), ("h", ["host", "info"]),
                         ("cl", ["cluster", "info"]), ("ds", ["datastore", "info"]),
                         ("pg", ["network", "info"]), ("rp", ["pool", "info"]),
                         ("pod", ["datastore", "cluster", "info"]),
                         ("va", ["vapp", "info"])):
        rows = inventory.rows_for(live_session, tag)
        if not rows:
            continue
        name = rows[0]["name"]
        result, out = cli(monkeypatch, live_session, [*command, name])
        assert result.exit_code == 0, f"{command} {name} exited {result.exit_code}: {out[-400:]}"
        printed[tag] = out
    assert "vm" in printed and "h" in printed, "the lab should have VMs and hosts"


def test_every_section_a_real_host_offers_prints_on_its_own(monkeypatch, live_session,
                                                            live_config):
    """`-s <section>` for each of them, which is the form the documentation prints.

    `host info esxi11 -s storage-devices` is on the website and in the README, and until
    this test nothing ran it: the recorded estate has no storage adapters, so the unit
    sweep skips exactly the sections a reader is most likely to copy.
    """
    from zcli_vsphere import inventory
    from zcli_vsphere.cli import pages

    host = live_config["target"]["hosts"][0]
    result, _out = cli(monkeypatch, live_session, ["host", "info", host, "-s", "?"])
    assert result.exit_code == 2, "`-s ?` lists the sections and exits 2"

    # The names themselves come from the page builder rather than from that message: the
    # refusal is written by the logger to its own console, which this harness does not hold.
    row = inventory.resolve_one(live_session, host, "h")
    sections = pages._section_names(pages._host_blocks(row, live_session))
    assert len(sections) >= 6, f"only found {sections}"

    for section in sections:
        result, out = cli(monkeypatch, live_session, ["host", "info", host, "-s", section])
        assert result.exit_code == 0, f"-s {section} exited {result.exit_code}: {out[-300:]}"


ACTIVITY = [
    ["task", "-n", "5"],
    ["task", "-n", "60", "--since", "7d"],
    ["event", "-n", "8"],
    ["inspect"],
    ["find", "esxi"],
]


@pytest.mark.parametrize("argv", ACTIVITY, ids=[" ".join(a) for a in ACTIVITY])
def test_the_history_and_search_commands_run(monkeypatch, live_session, live_config, argv):
    """The commands whose whole subject is what the vCenter has been doing.

    `task` exits 5 against the recorded estate — the fixture has no task manager — so this
    is the only tier that runs it at all.
    """
    if argv[0] in ("event", "inspect"):
        argv = [argv[0], live_config["target"]["hosts"][0], *argv[1:]]
    result, out = cli(monkeypatch, live_session, argv)
    assert result.exit_code == 0, f"{argv} exited {result.exit_code}: {out[-400:]}"


def test_a_vms_own_subcommands_all_answer(monkeypatch, live_session):
    """Every read `vm` grew: devices, networks, snapshots, properties, tags, the guest.

    One VM, nine commands. Each of them resolves the same name and then asks the object a
    different question, which is where a renamed property shows up.
    """
    from zcli_vsphere import inventory

    name = inventory.rows_for(live_session, "vm")[0]["name"]
    for argv in (["vm", "info", name],
                 ["vm", "net", "list", name],
                 ["vm", "net", "targets", name],
                 ["vm", "disk", "list", name],
                 ["vm", "snapshot", "list", name],
                 ["vm", "snapshot", "tree", name],
                 ["vm", "props", "list", name],
                 ["vm", "tag", "list", name],
                 ["vm", "task", name, "-n", "5"],
                 ["vm", "event", name, "-n", "5"]):
        result, out = cli(monkeypatch, live_session, argv)
        assert result.exit_code == 0, f"{argv} exited {result.exit_code}: {out[-300:]}"


def test_the_host_service_and_adapter_reads_answer(monkeypatch, live_session, live_config):
    """Reads on a host's configuration. The `start`/`stop` half of `host service` is not
    here on purpose — see the note at the foot of this file."""
    host = live_config["target"]["hosts"][0]
    for argv in (["host", "service", "list", host], ["host", "vmknics", host]):
        result, out = cli(monkeypatch, live_session, argv)
        assert result.exit_code == 0, f"{argv} exited {result.exit_code}: {out[-300:]}"


def test_a_vsan_datastore_lists_by_the_names_a_person_knows(monkeypatch, live_session):
    """vSAN's root is object UUIDs and symlinks, and only a real vSAN datastore has one.

    The fixture carries a recording of this now, so the unit tier checks the *rendering* —
    but that the browser answers `friendlyName` at all, on the build the lab runs, is a fact
    about vCenter and belongs here.
    """
    from zcli_vsphere import files, inventory

    vsan = next((row for row in inventory.rows_for(live_session, "ds")
                 if (row.get("summary.type") or "").lower() == "vsan"), None)
    if vsan is None:
        pytest.skip("this lab has no vSAN datastore")

    rows = files.browse(live_session, vsan["obj"], files.DsPath(vsan["name"]))
    named_folders = [row for row in rows if row.is_dir and row.friendly]
    assert named_folders, "no folder came back with a friendly name"
    for row in named_folders:
        assert row.friendly != row.name, "the friendly name is the symlink, not the UUID"
        assert row.name.count("-") == 4, f"{row.name} is not an object UUID"


def test_storage_policies_join_onto_a_vsan_listing(monkeypatch, live_session):
    """Each vSAN object's SPBM policy, joined onto the file listing by VM and disk — the
    column the datastore browser cannot fill. Live because a recorded estate has no PBM
    endpoint to answer it."""
    from zcli_vsphere import inventory, policies

    vsan = next((row for row in inventory.rows_for(live_session, "ds")
                 if (row.get("summary.type") or "").lower() == "vsan"), None)
    if vsan is None:
        pytest.skip("this lab has no vSAN datastore")

    policy_map = policies.for_datastore(live_session, vsan["obj"], vsan["name"])
    assert policy_map, "SPBM returned no policy for anything on the vSAN datastore"
    assert any("Policy" in name or "policy" in name for name in policy_map.values())

    # The demo VM, if the lab still carries it: two disks, two different policies in one
    # folder — the case the feature exists for. A --json listing carries the key on every row.
    listed = cli(monkeypatch, live_session,
                 ["--json", "datastore", "files", "list", f"{vsan['name']}:zbox-policy-demo"])
    if listed[0].exit_code == 0:
        rows = json.loads(listed[1])
        disks = [row for row in rows if row["name"].endswith(".vmdk")]
        if len(disks) >= 2:
            assert len({row["storage_policy"] for row in disks}) >= 2, (
                "the demo VM's two disks should carry two different policies")


def test_a_walk_of_a_real_datastore_is_bounded_and_reports_progress(monkeypatch,
                                                                    live_session,
                                                                    live_config):
    """One `SearchDatastoreSubFolders_Task` over this lab's vSAN datastore takes minutes and
    says nothing while it does. The walk that replaced it is measured here rather than
    described: two levels, in parallel, reporting after each folder."""
    from zcli_vsphere import files, inventory

    store = live_config["target"]["files_datastore"]
    row = inventory.resolve_one(live_session, store, "ds")

    seen: list[tuple[int, int]] = []
    walk = files.tree(live_session, row["obj"], files.DsPath(store), depth=2,
                      on_progress=lambda folders, found: seen.append((folders, found)))

    assert seen, "the walk reported nothing while it ran"
    assert walk.searched == seen[-1][0]
    assert all(depth < 2 for depth, _entry in walk.rows), "a depth of 2 went deeper"


# ── writes, on objects this run made ─────────────────────────────────────────


@e2e
def test_the_power_commands_move_a_real_vm(monkeypatch, live_session, scratch_vm):
    """`vm on` and `vm off`, and the state read back with `vm info --json`.

    The library tier asserts `ops.power_on` returns "poweredOn". This asserts that typing
    the command reaches it: the resolution, the confirmation, the exit code, the payload.
    """
    name = scratch_vm.name
    assert_ours(name)

    result, out = cli(monkeypatch, live_session, ["vm", "on", name, "-y"])
    assert result.exit_code == 0, out[-400:]
    live_session.invalidate("vm")
    assert payload(monkeypatch, live_session, ["vm", "info", name])["power_state"] == "poweredOn"

    result, out = cli(monkeypatch, live_session, ["vm", "off", name, "-y"])
    assert result.exit_code == 0, out[-400:]
    live_session.invalidate("vm")
    assert payload(monkeypatch, live_session, ["vm", "info", name])["power_state"] == "poweredOff"


@e2e
def test_a_declined_confirmation_destroys_nothing(monkeypatch, live_session, scratch_vm):
    """The most important behaviour in the tool, against a real vCenter this time.

    The unit tier proves the prompt is asked and the stub is not called. Only here can the
    second half be checked: that the VM is still in the inventory afterwards.
    """
    name = scratch_vm.name
    assert_ours(name)

    result, out = cli(monkeypatch, live_session, ["vm", "rm", name], answers=[False])
    # The refusal itself is written by the logger to its own console; what this tier can
    # check — and the unit tier cannot — is that the VM is still there afterwards.
    assert result.exit_code != 0, f"a declined destroy exited 0: {out[-300:]}"
    assert "destroy" in out.lower(), "it did not even say what it was about to destroy"

    live_session.invalidate("vm")
    assert payload(monkeypatch, live_session, ["vm", "info", name])["name"] == name


@e2e
def test_hardware_and_devices_change_from_the_command_line(monkeypatch, live_session,
                                                           live_config, scratch_vm):
    """`vm hw set`, `vm disk add`, `vm net add` and the connect pair, then read back.

    Every one of these was reachable only through its library function before: the command
    that builds the spec from what was typed — a size with a unit on it, a network by name,
    a NIC by label — is the part that had never run.
    """
    name = scratch_vm.name
    assert_ours(name)
    network = live_config["network"]["dvportgroup"]

    result, out = cli(monkeypatch, live_session,
                      ["vm", "hw", "set", name, "--cpu", "2", "--memory", "256M"])
    assert result.exit_code == 0, out[-400:]

    result, out = cli(monkeypatch, live_session, ["vm", "disk", "add", name, "--size", "1G"])
    assert result.exit_code == 0, out[-400:]

    result, out = cli(monkeypatch, live_session,
                      ["vm", "net", "add", name, "--network", network])
    assert result.exit_code == 0, out[-400:]

    live_session.invalidate("vm")
    disks = payload(monkeypatch, live_session, ["vm", "disk", "list", name])
    assert disks, "the disk this command added is not in the listing"
    nics = payload(monkeypatch, live_session, ["vm", "net", "list", name])
    assert nics, "the NIC this command added is not in the listing"

    label = nics[0].get("nic") or nics[0].get("name") or "nic1"
    result, out = cli(monkeypatch, live_session,
                      ["vm", "net", "disconnect", name, "--nic", label])
    assert result.exit_code == 0, out[-400:]
    result, out = cli(monkeypatch, live_session,
                      ["vm", "net", "connect", name, "--nic", label])
    assert result.exit_code == 0, out[-400:]


@e2e
def test_a_vapp_is_created_filled_and_removed_from_the_command_line(monkeypatch,
                                                                    live_session,
                                                                    live_config, scratch_vm):
    """The whole `vapp` lifecycle, on a vApp this run creates.

    `vapp create`, `vapp vm add`, `vapp info`, `vapp vm rm`, `vapp rm` — five commands that
    nothing reached, and every one of them is a container operation an operator would run
    against production.
    """
    from zcli_vsphere import inventory

    # `vapp-cli`, not `vapp`: the library tier creates one called `…-vapp` in the same run,
    # and two objects with one name is a resolution that refuses — which is the tool being
    # right and the test being wrong, the same collision the scratch VM had.
    name = named("vapp-cli")
    cluster = live_config["target"]["cluster"]

    result, out = cli(monkeypatch, live_session,
                      ["vapp", "create", name, "--cluster", cluster])
    assert result.exit_code == 0, out[-400:]
    live_session.invalidate("va")
    row = next((r for r in inventory.rows_for(live_session, "va") if r["name"] == name), None)
    assert row is not None, f"{name} was not created"
    track("vapp", row["obj"])

    result, out = cli(monkeypatch, live_session, ["vapp", "vm", "add", name, scratch_vm.name])
    assert result.exit_code == 0, out[-400:]
    live_session.invalidate("va")
    live_session.invalidate("vm")

    members = payload(monkeypatch, live_session, ["vapp", "info", name])
    assert scratch_vm.name in json.dumps(members), "the member is not on the vApp's page"

    result, out = cli(monkeypatch, live_session, ["vapp", "vm", "rm", name, scratch_vm.name])
    assert result.exit_code == 0, out[-400:]

    result, out = cli(monkeypatch, live_session, ["vapp", "rm", name, "-y"])
    assert result.exit_code == 0, out[-400:]


@e2e
def test_a_storage_policy_is_created_inspected_updated_and_removed(monkeypatch, live_session):
    """The whole `policy` CRUD, on a vSAN policy this run creates.

    x —
    the FTT=0 policy a single-node zPod's storage wants, made and removed against a real
    SPBM endpoint, which no stub answers for. Wrapped so a failure mid-way still removes the
    named profile rather than leaving it on the vCenter.
    """
    name = named("policy-ftt0")
    result, out = cli(monkeypatch, live_session,
                      ["policy", "storage", "create", name, "--vsan-ftt", "0", "--rule", "stripeWidth=1",
                       "-d", "made by the live tier"])
    assert result.exit_code == 0, out[-400:]
    try:
        got = payload(monkeypatch, live_session, ["policy", "storage", "get", name])
        assert got["builtin"] is False
        assert {"id": "hostFailuresToTolerate", "value": 0} in got["rules"]
        assert got["in_use"]["count"] == 0

        listing = payload(monkeypatch, live_session, ["policy", "storage", "list"])
        assert any(policy["name"] == name for policy in listing), "the new policy is not listed"

        # `policy storage vms`, flat and as a tree — nothing is on this fresh policy, which is a
        # valid answer the command has to give without erroring.
        for extra in ([], ["--tree"]):
            result, out = cli(monkeypatch, live_session, ["policy", "storage", "vms", name, *extra])
            assert result.exit_code == 0, out[-400:]
        assert payload(monkeypatch, live_session, ["policy", "storage", "vms", name])["count"] == 0

        # Not in use, so update needs no confirmation.
        result, out = cli(monkeypatch, live_session,
                          ["policy", "storage", "update", name, "--vsan-ftt", "0", "--rule", "stripeWidth=2"])
        assert result.exit_code == 0, out[-400:]
        after = payload(monkeypatch, live_session, ["policy", "storage", "get", name])
        assert {"id": "stripeWidth", "value": 2} in after["rules"], "the update did not take"

        result, out = cli(monkeypatch, live_session, ["policy", "storage", "rm", name, "-y"])
        assert result.exit_code == 0, out[-400:]
        remaining = payload(monkeypatch, live_session, ["policy", "storage", "list"])
        assert not any(policy["name"] == name for policy in remaining), "rm left it behind"
    finally:
        # Best-effort: if an assertion above bailed before `rm`, take the profile out anyway.
        cli(monkeypatch, live_session, ["policy", "storage", "rm", name, "-y"])


@e2e
def test_a_tag_based_storage_policy_is_created_and_removed(monkeypatch, live_session):
    """A tag rule matches any datastore type, so `--tag` is the NFS/VMFS counterpart to the
    vSAN rules — it builds the rule and creates the category it names (datastore-associable)
    when missing. Proven against a real SPBM: create, read the tag rule back, remove; the
    category and tag this run made are cleaned up after.
    """
    from zcli_vsphere import rest

    category, policy = named("tier"), named("tagpol")
    try:
        result, out = cli(monkeypatch, live_session,
                          ["policy", "storage", "create", policy, "--tag", f"{category}:gold"])
        assert result.exit_code == 0, out[-400:]
        got = payload(monkeypatch, live_session, ["policy", "storage", "get", policy])
        assert any(rule.get("tag") == category and "gold" in rule.get("tags", [])
                   for rule in got["rules"]), "the tag rule did not read back"

        result, out = cli(monkeypatch, live_session, ["policy", "storage", "rm", policy, "-y"])
        assert result.exit_code == 0, out[-400:]
    finally:
        cli(monkeypatch, live_session, ["policy", "storage", "rm", policy, "-y"])
        rc = rest.client_for(live_session)
        found = next((c for c in rc.categories().values() if c.name == category), None)
        if found:
            rc.delete_category(found.id)


@e2e
def test_an_nfs_datastore_is_unmounted_from_a_host_and_mounted_back(monkeypatch, live_session):
    """`datastore mount` puts an existing share back on a host that lost it — the counterpart
    to `datastore add`, which mounts a new one on every host.

    A round trip proves it without disturbing any VM's storage: pick an NFS datastore nothing
    is registered on, mounted on more than one host; unmount it from one host (`datastore rm`
    with a host named removes it there only), confirm the host count dropped, mount it back,
    confirm it is restored. A `finally` remounts it if an assertion bailed in between.
    """
    from pyVmomi import vim

    from zcli_vsphere import inventory

    spare = next((row for row in inventory.rows_for(live_session, "ds")
                  if isinstance(row["obj"].info, vim.host.NasDatastoreInfo)
                  and not row["obj"].vm and len(row["obj"].host) >= 2), None)
    if spare is None:
        pytest.skip("no empty NFS datastore on 2+ hosts to cycle")
    name = spare["name"]
    host = spare["obj"].host[-1].key.name

    def host_count() -> int:
        live_session.invalidate("ds")
        return len(inventory.resolve_one(live_session, name, "ds")["obj"].host)

    before = host_count()
    try:
        result, out = cli(monkeypatch, live_session, ["datastore", "rm", name, host, "-y"])
        assert result.exit_code == 0, out[-400:]
        assert host_count() == before - 1, "the host still has the datastore after unmount"

        result, out = cli(monkeypatch, live_session, ["datastore", "mount", name, host])
        assert result.exit_code == 0, out[-400:]
        assert host_count() == before, "the datastore was not mounted back on the host"
    finally:
        cli(monkeypatch, live_session, ["datastore", "mount", name, host])


@e2e
def test_a_vapp_removed_takes_the_vms_in_it(monkeypatch, live_session, live_config):
    """Reported: `vapp rm` printed DESTRUCTIVE, listed its members as `relocate`, and left
    them running — because `destroyWithParent` is false for a VM moved into a vApp, which
    is how every vApp this tool builds is built.

    Proved against a vCenter rather than a stub, on a vApp and a VM this run creates: the
    flag is vCenter's, and so is the destroy that reads it.
    """
    from pyVmomi import vim

    from zcli_vsphere import inventory, ops

    name = named("vapp-rm")
    cluster = live_config["target"]["cluster"]
    result, out = cli(monkeypatch, live_session,
                      ["vapp", "create", name, "--cluster", cluster])
    assert result.exit_code == 0, out[-400:]
    live_session.invalidate()
    vapp = next(row for row in inventory.rows_for(live_session, "va") if row["name"] == name)
    track("vapp", vapp["obj"])

    member = named("vapp-member")
    spec = vim.vm.ConfigSpec(
        name=member, memoryMB=128, numCPUs=1, guestId="otherGuest",
        files=vim.vm.FileInfo(vmPathName=f"[{live_config['target']['datastore']}]"))
    # Created in the cluster's own pool and then moved in, because `CreateVM_Task` refuses
    # a vApp as its `pool` — and because that is how a vApp acquires members in practice,
    # which is exactly why their `destroyWithParent` is false.
    compute = inventory.resolve_one(live_session, live_config["target"]["cluster"], "cl")
    folder = compute["obj"].parent.parent.vmFolder
    made = ops.task(folder.CreateVM_Task(config=spec, pool=compute["obj"].resourcePool))
    track("vm", made)
    result, out = cli(monkeypatch, live_session, ["vapp", "vm", "add", name, member])
    assert result.exit_code == 0, out[-400:]
    live_session.invalidate()

    result, out = cli(monkeypatch, live_session, ["vapp", "rm", name, "-y"])
    assert result.exit_code == 0, out[-400:]
    assert member in out, "the member is named among what went"

    live_session.invalidate()
    assert not [row for row in inventory.rows_for(live_session, "vm")
                if row["name"] == member], "the VM in the vApp survived its destruction"
    assert not [row for row in inventory.rows_for(live_session, "va")
                if row["name"] == name]


@e2e
def test_tags_attach_and_detach_from_the_command_line(monkeypatch, live_session, scratch_vm):
    """`tag add`, `vm tag add`, `tag vms`, `vm tag rm`, `tag rm` — the REST half of the tool.

    Tags live behind a different API to everything else here, with its own session, and the
    commands that use it had no test that ran them.
    """
    # `category:tag` — the command creates the category too, and both are this run's.
    tag_name = f"{named('cat')}:{named('tag')}"

    result, out = cli(monkeypatch, live_session, ["tag", "add", tag_name])
    assert result.exit_code == 0, out[-400:]

    result, out = cli(monkeypatch, live_session, ["vm", "tag", "add", scratch_vm.name, tag_name])
    assert result.exit_code == 0, out[-400:]

    listed = payload(monkeypatch, live_session, ["vm", "tag", "list", scratch_vm.name])
    assert tag_name in json.dumps(listed), "the tag is not on the VM"

    tagged = payload(monkeypatch, live_session, ["tag", "vms", tag_name])
    assert scratch_vm.name in json.dumps(tagged), "the VM is not on the tag"

    result, out = cli(monkeypatch, live_session, ["vm", "tag", "rm", scratch_vm.name, tag_name])
    assert result.exit_code == 0, out[-400:]

    result, out = cli(monkeypatch, live_session, ["tag", "rm", tag_name, "-y"])
    assert result.exit_code == 0, out[-400:]


@e2e
def test_a_clone_is_made_and_destroyed_by_the_commands(monkeypatch, live_session, scratch_vm):
    """`vm clone` then `vm rm -y`, on a copy of this run's own VM.

    The pair is deliberate: a test that only creates leaves the lab dirtier every run, and
    `vm rm` is the command that most needs to have been run before an operator types it.
    """
    from zcli_vsphere import inventory

    copy = named("clone")
    result, out = cli(monkeypatch, live_session,
                      ["vm", "clone", scratch_vm.name, "--name", copy])
    assert result.exit_code == 0, out[-400:]
    live_session.invalidate("vm")

    row = next((r for r in inventory.rows_for(live_session, "vm") if r["name"] == copy), None)
    assert row is not None, f"{copy} was not created"
    track("vm", row["obj"])

    assert_ours(copy)
    result, out = cli(monkeypatch, live_session, ["vm", "rm", copy, "-y"])
    assert result.exit_code == 0, out[-400:]

    live_session.invalidate("vm")
    assert not [r for r in inventory.rows_for(live_session, "vm") if r["name"] == copy], (
        "vm rm exited 0 and the VM is still there")


@e2e
def test_the_dry_runs_the_recorded_estate_cannot_reach(monkeypatch, live_session,
                                                       live_config, target):
    """`template sync --dry-run` and `vm deploy --dry-run`, against a real placement.

    Both resolve a cluster, a pool, a datastore and a folder on the target and read the OVF
    descriptor from the catalogued URL, so the fixture can serve neither — tests/test_dry_run.py
    names them as covered here, and this is that coverage.
    """
    from tests.clirun import promises_nothing_happened
    from zcli_vsphere import config

    spec = live_config["template"]
    cfg = config.load()
    if spec["name"] not in cfg.templates:
        cfg.templates[spec["name"]] = config.Template(name=spec["name"], url=spec["url"])
        config.save(cfg)

    # The placement the wizard would ask for: cluster, datastore, and a destination for
    # every network the OVF names. Without them the command refuses rather than guessing,
    # which is the behaviour the live tier is here to prove.
    network = f"VM Network={live_config['network']['dvportgroup']}"
    result, out = cli(monkeypatch, live_session,
                      ["--dry-run", "template", "sync", spec["name"],
                       "--cluster", live_config["target"]["cluster"],
                       "--datastore", live_config["target"]["datastore"],
                       "--network", network])
    assert result.exit_code == 0, out[-500:]
    assert promises_nothing_happened(out), out[-300:]

    result, out = cli(monkeypatch, live_session,
                      ["--dry-run", "vm", "deploy", "--template", spec["name"],
                       "--name", named("deploy"),
                       "--cluster", live_config["target"]["cluster"],
                       "--datastore", live_config["target"]["datastore"]])
    assert result.exit_code == 0, out[-500:]
    assert promises_nothing_happened(out), out[-300:]


@e2e
def test_a_folder_is_created_filled_refused_and_then_removed(monkeypatch, live_session,
                                                             live_config, scratch_vm):
    """The command that closed the mess this test suite made.

    `vm deploy` and `template sync` create a folder when the path does not exist, nothing
    could remove one, and a lab collected twenty `zcli-vsphere-test-…-folder` entries. So
    the sequence here is the whole feature: create one, put this run's own VM in it, watch
    `folder rm` refuse *because* the VM is in it, take the VM out, and remove it.

    The refusal is the half worth proving live: vCenter's own destroy on a folder takes
    everything underneath it — VMs, disks, templates — and asks nothing.
    """
    from zcli_vsphere import folders, inventory

    path = f"/{live_config['target']['datacenter']}/vm/{named('dir')}"

    result, out = cli(monkeypatch, live_session, ["folder", "create", path])
    assert result.exit_code == 0, out[-400:]
    live_session.invalidate("f")
    row = inventory.resolve_one(live_session, path, "f")
    track("folder", row["obj"])

    # Doing it twice is documented as harmless, which is exactly the kind of promise that
    # quietly stops being true.
    result, out = cli(monkeypatch, live_session, ["folder", "create", path])
    assert result.exit_code == 0 and "already there" in out.lower(), out[-300:]

    assert_ours(scratch_vm.name)
    result, out = cli(monkeypatch, live_session,
                      ["vm", "move", scratch_vm.name, "--folder", path])
    assert result.exit_code == 0, out[-400:]
    live_session.invalidate("vm")
    live_session.invalidate("f")

    result, out = cli(monkeypatch, live_session, ["folder", "rm", path, "-y"])
    assert result.exit_code == 2, "a folder with a VM in it was not refused"
    assert inventory.resolve_one(live_session, path, "f"), "the folder was removed anyway"

    # Out again, to where it was: the datacenter's own vm folder.
    home = f"/{live_config['target']['datacenter']}/vm"
    result, out = cli(monkeypatch, live_session,
                      ["vm", "move", scratch_vm.name, "--folder", home])
    assert result.exit_code == 0, out[-400:]
    live_session.invalidate("vm")
    live_session.invalidate("f")

    result, out = cli(monkeypatch, live_session, ["folder", "rm", path, "-y"])
    assert result.exit_code == 0, out[-400:]

    live_session.invalidate("f")
    remaining = [item for item in folders.under(live_session) if item["path"] == path]
    assert not remaining, "folder rm exited 0 and the folder is still there"


@e2e
def test_a_vapp_and_a_folder_left_by_an_earlier_run_are_swept(monkeypatch, live_session,
                                                              live_config):
    """`sweep_stale` is what stops this suite littering the lab, so it is tested rather than
    trusted.

    Both objects are created here with this run's own prefix and then handed to the sweeper
    as though they belonged to an older one — which is the only way to test it without
    waiting for a run to be killed.
    """
    from tests.conftest_live import PREFIX_ROOT, sweep_stale
    from zcli_vsphere import inventory

    datacenter = live_config["target"]["datacenter"]
    folder_path = f"/{datacenter}/vm/{PREFIX_ROOT}-older-dir"
    vapp_name = f"{PREFIX_ROOT}-older-vapp"

    result, out = cli(monkeypatch, live_session, ["folder", "create", folder_path])
    assert result.exit_code == 0, out[-400:]
    result, out = cli(monkeypatch, live_session,
                      ["vapp", "create", vapp_name, "--cluster",
                       live_config["target"]["cluster"]])
    assert result.exit_code == 0, out[-400:]
    live_session.invalidate()

    swept = sweep_stale(live_session)

    assert vapp_name in swept and f"{PREFIX_ROOT}-older-dir" in swept, swept
    live_session.invalidate()
    assert not [row for row in inventory.rows_for(live_session, "va")
                if row["name"] == vapp_name]
    assert not [row for row in inventory.rows_for(live_session, "f")
                if row["path"] == folder_path]


# ── what this tier deliberately does not cover ───────────────────────────────
#
# Each of these acts on something the run cannot create, so there is no version of the test
# that leaves the lab as it found it:
#
#   host maintenance enter/exit   evacuates a lab host that is running other workloads.
#   host service start/stop/…     toggles a real service — SSH, NTP — on a shared host.
#   alarm ack / alarm clear       acknowledges somebody else's alarm; alarms cannot be
#                                 raised on demand.
#   datastore add / rm            needs an NFS export nothing here owns. The dry runs are
#                                 asserted in tests/test_dry_run.py against the fixture,
#                                 and the mount plan is what those commands compute.
#
# They are reached by unit tests against the recorded estate, and by their `--dry-run` where
# they have one. Anything better needs a lab that exists only for the suite.


# ── datastore files, which only exist on a real datastore ────────────────────


@e2e
def test_a_directory_is_made_a_file_uploaded_and_an_iso_attached(monkeypatch, live_session,
                                                                 live_config, scratch_vm,
                                                                 tmp_path):
    """The whole reason `datastore files` exists, end to end.

    A coverage sweep found `vm hw iso` with nothing able to put an ISO on a datastore, so
    this is the sequence that closed it: make a directory, upload into it, see the file in
    the listing with its kind read off the datastore browser, and attach it to a VM. The
    fixture can serve the listing — the estate recording carries a datastore's files now —
    but the mkdir and the upload talk to vCenter's file endpoint, which nothing stands in
    for.

    Everything happens under this run's own directory, and the teardown removes it through
    `FileManager` rather than through a command: there is deliberately no delete in the
    tool, and a test that needed one would be an argument for adding it.
    """
    from zcli_vsphere import files, inventory, ops

    store = live_config["target"]["files_datastore"]
    directory = files.DsPath(store, f"{run_prefix()}/iso")
    source = tmp_path / "zcli-test.iso"
    # Not a real ISO image: the datastore browser reads the type off the file's *name* for
    # `.iso`, and what is being tested is the transfer and the listing, not mkisofs.
    source.write_bytes(b"zcli-vsphere test payload\n" * 512)

    row = inventory.resolve_one(live_session, store, "ds")
    datastore = row["obj"]

    def sweep() -> None:
        try:
            ops.task(live_session.content.fileManager.DeleteDatastoreFile_Task(
                files.DsPath(store, run_prefix()).vsphere,
                ops._datacenter_of(live_session, datastore)))
        except Exception as exc:  # noqa: BLE001 - teardown must not mask the real result
            print(f"teardown: could not remove {run_prefix()} from {store}: {exc}")

    try:
        result, out = cli(monkeypatch, live_session,
                          ["datastore", "files", "mkdir", directory.display])
        assert result.exit_code == 0, out[-400:]

        # Twice, because it is documented as idempotent and that is exactly the kind of
        # promise that quietly stops being true.
        result, out = cli(monkeypatch, live_session,
                          ["datastore", "files", "mkdir", directory.display])
        assert result.exit_code == 0, out[-400:]
        assert "already there" in out.lower(), out[-200:]

        result, out = cli(monkeypatch, live_session,
                          ["datastore", "files", "upload", str(source), directory.display])
        assert result.exit_code == 0, out[-400:]
        assert directory.child(source.name).display in out

        listed = payload(monkeypatch, live_session,
                         ["datastore", "files", "list", directory.display])
        assert [row["name"] for row in listed] == [source.name]
        assert listed[0]["kind"] == "iso", "the browser reads the type, and this is an .iso"
        assert listed[0]["size_bytes"] == source.stat().st_size

        # The refusal, against a real file this time: the unit tier proves the check, and
        # only here can it be proved against a file that is genuinely on a datastore.
        result, out = cli(monkeypatch, live_session,
                          ["datastore", "files", "upload", str(source), directory.display])
        assert result.exit_code == 2, "an upload overwrote without --force"

        result, out = cli(monkeypatch, live_session,
                          ["datastore", "files", "upload", str(source), directory.display,
                           "--force"])
        assert result.exit_code == 0, out[-400:]

        # And the command the whole feature was built to feed.
        assert_ours(scratch_vm.name)
        result, out = cli(monkeypatch, live_session,
                          ["vm", "hw", "iso", scratch_vm.name,
                           "--iso", directory.child(source.name).display])
        assert result.exit_code == 0, out[-400:]

        info = payload(monkeypatch, live_session, ["vm", "info", scratch_vm.name])
        assert info["sections"]["identity"]["iso"] == directory.child(source.name).vsphere, (
            "the ISO this test attached is not on the VM's page")

        result, out = cli(monkeypatch, live_session,
                          ["vm", "hw", "iso", scratch_vm.name, "--eject"])
        assert result.exit_code == 0, out[-400:]
    finally:
        sweep()


@e2e
def test_files_and_a_directory_this_run_made_are_deleted_by_the_command(monkeypatch,
                                                                        live_session,
                                                                        live_config,
                                                                        tmp_path):
    """`datastore files rm`, on a tree this run builds and then removes.

    The guards are what makes the command safe and they are checked against the lab too:
    the datastore's root, one of the dotted directories vSphere keeps there, and a
    registered VM's home directory — that last one is the reason the command took so long
    to exist, so it is proved against a real VM rather than a fixture.
    """
    from zcli_vsphere import files, inventory

    store = live_config["target"]["files_datastore"]
    row = inventory.resolve_one(live_session, store, "ds")
    base = files.DsPath(store, f"{run_prefix()}/rm")
    source = tmp_path / "one.iso"
    source.write_bytes(b"zcli-vsphere delete me\n" * 64)

    # Trailing slashes: both are directories to put the file *in*, and without one the
    # first upload would create a file called `rm` — which is the rule working, and the
    # test asking for the wrong thing.
    for target in (f"{base.display}/", f"{base.display}/nested/"):
        result, out = cli(monkeypatch, live_session,
                          ["datastore", "files", "upload", str(source), target])
        assert result.exit_code == 0, out[-400:]

    # A single file first: one line, no tree, and it is gone afterwards.
    result, out = cli(monkeypatch, live_session,
                      ["datastore", "files", "rm", f"{base.display}/one.iso", "-y"])
    assert result.exit_code == 0, out[-400:]
    assert not files.exists(live_session, row["obj"], base.child("one.iso"))

    # Then the directory, whole, with what is under it drawn first.
    result, out = cli(monkeypatch, live_session,
                      ["--dry-run", "datastore", "files", "rm", base.display])
    assert result.exit_code == 0, out[-400:]
    assert "nested" in out and "one.iso" in out, out[-400:]
    assert files.exists(live_session, row["obj"], base), "a dry run deleted something"

    result, out = cli(monkeypatch, live_session,
                      ["datastore", "files", "rm",
                       files.DsPath(store, run_prefix()).display, "-y"])
    assert result.exit_code == 0, out[-400:]
    assert not files.exists(live_session, row["obj"], files.DsPath(store, run_prefix()))


@e2e
def test_the_delete_refuses_the_three_things_it_must(monkeypatch, live_session,
                                                     live_config, scratch_vm):
    """Against the lab, because two of the three are facts about a real vCenter: which
    directories vSphere keeps at a datastore's root, and where a registered VM's files are.
    """
    from zcli_vsphere import files, inventory

    store = live_config["target"]["files_datastore"]

    result, _out = cli(monkeypatch, live_session,
                       ["datastore", "files", "rm", f"{store}:/", "-y"])
    assert result.exit_code == 2, "a datastore's root was not refused"

    row = inventory.resolve_one(live_session, store, "ds")
    dotted = next((entry for entry in files.browse(live_session, row["obj"],
                                                   files.DsPath(store))
                   if entry.is_dir and entry.name.startswith(".")), None)
    if dotted is not None:
        result, _out = cli(monkeypatch, live_session,
                           ["datastore", "files", "rm", dotted.path.display, "-y"])
        assert result.exit_code == 2, f"{dotted.name} was not refused"

    # And this run's own VM, which is registered: its folder is exactly what the guard is
    # for, and the refusal has to name it.
    assert_ours(scratch_vm.name)
    home = files.DsPath.parse(str(scratch_vm.config.files.vmPathName)).parent
    result, out = cli(monkeypatch, live_session,
                      ["datastore", "files", "rm", home.display, "-y"])
    assert result.exit_code == 2, "a registered VM's home directory was not refused"


# ── switches, both kinds, created by this run ────────────────────────────────


@e2e
def test_a_standard_switch_this_run_creates_is_listed_and_read(monkeypatch, live_session,
                                                               live_config, target):
    """A standard vSwitch has no managed object, so everything about it is derived.

    Which makes it worth proving against a real host rather than against the recording: the
    row this tool synthesises, the portgroup that hangs off it, and the security and teaming
    policy the page shows all come from parsing one host's network config.
    """
    from pyVmomi import vim

    from zcli_vsphere import inventory

    host = target["hosts"][0]["obj"]
    network = host.configManager.networkSystem
    switch_name = named("sw")[:31]          # ESXi caps a vSwitch name at 32 characters
    group_name = named("pg")[:31]

    network.AddVirtualSwitch(
        vswitchName=switch_name,
        spec=vim.host.VirtualSwitch.Specification(numPorts=64, mtu=1500))
    track("vswitch", (host, switch_name))
    network.AddPortGroup(portgrp=vim.host.PortGroup.Specification(
        name=group_name, vlanId=0, vswitchName=switch_name,
        policy=vim.host.NetworkPolicy()))
    track("portgroup", (host, group_name))
    live_session.invalidate()

    # vCenter creates the `vim.Network` object for a standard portgroup a moment after the
    # host has it: the host answers immediately and the inventory does not. Waited for
    # rather than slept through, and it is normally there on the first look.
    for _ in range(20):
        if any(item["name"] == group_name for item in inventory.rows_for(live_session, "pg")):
            break
        time.sleep(1)
        live_session.invalidate("pg")

    rows = [row for row in inventory.rows_for(live_session, "vss")
            if row["name"] == switch_name]
    assert len(rows) == 1, "one row per host and switch"
    row = rows[0]
    assert row["_host"] == target["hosts"][0]["name"]
    assert row["_mtu"] == 1500

    result, out = cli(monkeypatch, live_session, ["network", "vss", "info", row["path"]])
    assert result.exit_code == 0, out[-400:]
    assert "SECURITY" in out and "TEAMING" in out
    assert group_name in out, "the portgroup on it is on its page"

    listed = payload(monkeypatch, live_session, ["network", "vss", "list"])
    assert any(item["name"] == switch_name for item in listed)

    # And the portgroup points back at it, which is what the network tree is built on.
    portgroup = next((item for item in inventory.rows_for(live_session, "pg")
                      if item["name"] == group_name), None)
    assert portgroup is not None, "vCenter has not seen the portgroup yet"
    assert portgroup.get("_switch") == switch_name
    assert portgroup.get("_switch_ref") == row["moref"]


@e2e
def test_a_switch_behind_on_versions_says_an_upgrade_is_available(monkeypatch,
                                                                  live_session,
                                                                  live_config, target):
    """Created at an older version on purpose, because the lab's own switch is current.

    "Is an upgrade available" is answered by comparing the switch's version with the newest
    `QueryAvailableDvsSpec` offers — the same list the client's own wizard offers — rather
    than by a table of versions written into this tool that would be wrong the next time
    vSphere ships one. A switch that is current must *not* claim one, which is the half a
    hard-coded answer gets wrong.
    """
    from pyVmomi import vim

    from zcli_vsphere import inventory, ops, switches

    newest = switches.newest_version(live_session)
    older = next((version for version in ("7.0.3", "8.0.0", "8.0.3")
                  if switches._version_key(version) < switches._version_key(newest)), "")
    if not older:
        pytest.skip(f"this vCenter offers nothing older than {newest}")

    datacenter = inventory.resolve_one(live_session, live_config["target"]["datacenter"],
                                       "dc")["obj"]
    name = named("vds")[:79]
    created = ops.task(datacenter.networkFolder.CreateDVS_Task(
        spec=vim.DistributedVirtualSwitch.CreateSpec(
            configSpec=vim.dvs.VmwareDistributedVirtualSwitch.ConfigSpec(name=name),
            productInfo=vim.dvs.ProductSpec(version=older))))
    track("vds", created)
    live_session.invalidate()

    row = next(item for item in inventory.rows_for(live_session, "vds")
               if item["name"] == name)
    assert row["_version"] == older
    assert row["_upgradable"] is True, f"{older} against {newest} is an upgrade"

    result, out = cli(monkeypatch, live_session, ["network", "vds", "info", name])
    assert result.exit_code == 0, out[-400:]
    assert newest in out and "available" in out, out[-400:]

    listed = payload(monkeypatch, live_session, ["network", "vds", "list"])
    ours = next(item for item in listed if item["name"] == name)
    assert ours["version"] == older

    # The lab's own switch is current, and must say nothing of the kind.
    current = next((item for item in inventory.rows_for(live_session, "vds")
                    if item["name"] != name), None)
    if current is not None:
        assert current["_upgradable"] is False, current["_version"]


# ── esxcli, over the SOAP API ─────────────────────────────────────────────────
#
# The reads need a real host — the recorded estate has no esxcli handler, which is why they
# are here and not in the unit suite. The one change is `system syslog reload`, chosen
# because it re-reads the running config and alters no persistent state: it exercises the
# confirmation-and-execute path without leaving the shared lab in a state nobody chose.


def test_esxcli_reads_a_host_without_an_ssh_session(monkeypatch, live_session):
    """The command the feature exists for: a host's own esxcli, over the API."""
    host = _a_host(live_session)
    version = payload(monkeypatch, live_session,
                      ["host", "esxcli", host, "--", "system", "version", "get"])
    assert version["result"]["Product"] == "VMware ESXi"
    assert version["result"]["Version"], "the host reported no version"

    adapters = payload(monkeypatch, live_session,
                       ["host", "esxcli", host, "--", "network", "ip", "interface", "ipv4", "get"])
    assert isinstance(adapters["result"], list) and adapters["result"], "no vmkernel adapters"
    assert all("IPv4Address" in row for row in adapters["result"])


def test_esxcli_lists_what_is_under_a_namespace(monkeypatch, live_session):
    """Discovery, live: stopping short of a command lists the namespaces and commands the
    host actually has — the reason the browse exists is that you cannot record it."""
    host = _a_host(live_session)
    top = payload(monkeypatch, live_session, ["host", "esxcli", host])
    assert {"network", "system", "storage"} <= set(top["namespaces"]), top["namespaces"]

    net = payload(monkeypatch, live_session, ["host", "esxcli", host, "--", "network"])
    assert {"ip", "firewall", "nic"} <= set(net["namespaces"]), net["namespaces"]

    version = payload(monkeypatch, live_session, ["host", "esxcli", host, "--", "system", "version"])
    assert any(item["name"] == "get" for item in version["commands"])
    assert all(item["description"] for item in version["commands"]), "commands carry esxcli's own text"


def test_esxcli_reads_every_host_in_a_cluster(monkeypatch, live_session, live_config):
    """A get fans out: the same command across a cluster, one result block per host."""
    cluster = live_config["target"]["cluster"]
    rows = payload(monkeypatch, live_session,
                   ["host", "esxcli", cluster, "--", "system", "version", "get"])
    assert isinstance(rows, list) and len(rows) > 1, "a cluster is more than one host"
    assert all(item["result"]["Product"] == "VMware ESXi" for item in rows)


@e2e
def test_esxcli_refuses_to_change_a_whole_cluster(monkeypatch, live_session, live_config):
    """A change may name only one host — a cluster-wide write is the split-brain to avoid.
    `@e2e` even though it asserts a refusal: it fires a change verb at a whole cluster
    and rests entirely on the fan-out guard holding, so if that guard ever regressed this
    would be the test writing to every host — it belongs behind the end-to-end gate."""
    cluster = live_config["target"]["cluster"]
    result, _out = cli(monkeypatch, live_session,
                       ["host", "esxcli", cluster, "--", "system", "syslog", "reload"])
    assert result.exit_code == USAGE


@e2e
def test_esxcli_runs_a_change_after_confirmation(monkeypatch, live_session):
    """The write path, on the safest verb there is: `system syslog reload` re-reads the
    running configuration and changes nothing that outlasts it, so `-y` and a real
    dispatch prove the confirmation-and-execute path without touching the lab's state."""
    host = _a_host(live_session)
    result, out = cli(monkeypatch, live_session,
                      ["-y", "host", "esxcli", host, "--", "system", "syslog", "reload"])
    assert result.exit_code == OK, f"reload exited {result.exit_code}: {out[-300:]}"


# ── a host's advanced settings ───────────────────────────────────────────────
#
# The one end-to-end case in this file that does not act on an object the run created,
# because there is no such thing as a test's own advanced setting: they are properties of
# a host the lab shares. So it is the least consequential key in the catalogue, moved by
# thirty seconds' worth of page-scanning period and put back in a `finally` — and the test
# fails rather than skips if the restore does not take, because a lab left with a setting
# somebody did not choose is worse than a red test.


def test_a_hosts_advanced_settings_read_with_their_defaults(monkeypatch, live_session):
    """The listing every audit starts from: values beside the defaults they came from."""
    host = _a_host(live_session)
    rows = payload(monkeypatch, live_session,
                   ["host", "settings", "list", host, "--filter", "Mem.Share"])

    assert rows, "no Mem.Share* settings on a real ESXi host"
    scan = next(item for item in rows if item["key"] == "Mem.ShareScanTime")
    assert isinstance(scan["value"], int), "a number stays a number in the payload"
    assert scan["min"] == 10 and scan["max"] == 600
    assert scan["type"] == "long"
    assert scan["summary"], "vSphere's own sentence about the setting"


def test_the_four_memory_settings_are_readable_one_at_a_time(monkeypatch, live_session):
    """The keys this was written for, each through `get`, on a real host."""
    host = _a_host(live_session)
    for key in ("Mem.ShareForceSalting", "Mem.ShareScanTime", "Mem.ShareScanGHz",
                "Mem.MemZipMaxPct"):
        item = payload(monkeypatch, live_session, ["host", "settings", "get", host, key])
        assert item["key"] == key
        assert item["type"] in ("long", "int"), item
        assert item["default"] is not None, f"{key} declares no default on this build"


def test_the_host_page_shows_what_was_changed_on_a_real_host(monkeypatch, live_session):
    """The parity half, live: the same rows the CLI's `--changed` finds, on the page.

    Live rather than unit because every section of a host's *configuration* is built from
    `hostinfo.gather`, and a recorded estate has no `HostConfigInfo` to gather from.
    """
    host = _a_host(live_session)
    page = payload(monkeypatch, live_session,
                   ["host", "info", host, "-s", "advanced-settings"])
    section = page["sections"]["advanced-settings"]
    listed = payload(monkeypatch, live_session,
                     ["host", "settings", "list", host, "--changed"])

    assert section, "a real host always has something off its default — a hostname at least"
    assert all(item["changed"] for item in section)
    assert {item["key"] for item in section} == {item["key"] for item in listed}, (
        "the page and the command disagree about what was changed")
    assert not any("Syslog.loggers." in item["key"] for item in section), (
        "per-logger syslog settings inherit; they are not changes")


def test_a_setting_this_host_already_has_is_not_written(monkeypatch, live_session):
    """No confirmation, no round trip, and exit 0: the outcome asked for already holds."""
    host = _a_host(live_session)
    now = payload(monkeypatch, live_session,
                  ["host", "settings", "get", host, "Mem.ShareScanTime"])

    result, out = cli(monkeypatch, live_session,
                      ["host", "settings", "set", host, "Mem.ShareScanTime",
                       str(now["value"])])

    assert result.exit_code == 0, out[-400:]
    assert "already" in out


def test_a_value_outside_the_range_is_refused_before_the_wire(monkeypatch, live_session):
    host = _a_host(live_session)
    result, out = cli(monkeypatch, live_session,
                      ["host", "settings", "set", host, "Mem.ShareScanTime", "9000"])

    # Exit 2 and nothing on stdout: the range is checked here rather than by the host, so
    # nothing reached the wire, and `zcli_error` writes to stderr — which is the contract
    # a script branches on. The wording is asserted in `tests/test_settings.py`, where the
    # refusal can be caught as the exception it is.
    assert result.exit_code == 2, out[-400:]
    assert out.strip() == "" or "600" in out


@e2e
def test_a_setting_is_written_and_read_back(monkeypatch, live_session):
    """The write, end to end, and then put back.

    `Mem.ShareScanTime` is the period over which ESXi scans a VM's pages for sharing
    candidates. Moving it from 60 minutes to 90 and back changes nothing an operator would
    notice and nothing a VM would, which is why it is this key and not one of the others.
    """
    host = _a_host(live_session)
    before = payload(monkeypatch, live_session,
                     ["host", "settings", "get", host, "Mem.ShareScanTime"])["value"]
    wanted = 90 if before != 90 else 120

    try:
        result, out = cli(monkeypatch, live_session,
                          ["host", "settings", "set", host, "Mem.ShareScanTime",
                           str(wanted)], answers=[True])
        assert result.exit_code == 0, out[-400:]
        assert str(wanted) in out

        after = payload(monkeypatch, live_session,
                        ["host", "settings", "get", host, "Mem.ShareScanTime"])
        assert after["value"] == wanted, "the host did not take the value"
        assert after["changed"] is True, "it differs from the default now and must say so"

        listed = payload(monkeypatch, live_session,
                         ["host", "settings", "list", host, "--changed"])
        assert any(item["key"] == "Mem.ShareScanTime" for item in listed), (
            "a setting that was just changed is missing from --changed")
    finally:
        restore, out = cli(monkeypatch, live_session,
                           ["host", "settings", "set", host, "Mem.ShareScanTime",
                            str(before)], answers=[True])
        assert restore.exit_code == 0, f"the lab was left at {wanted}: {out[-300:]}"

    assert payload(monkeypatch, live_session,
                   ["host", "settings", "get", host, "Mem.ShareScanTime"])["value"] == before


@e2e
def test_the_confirmation_can_be_declined(monkeypatch, live_session):
    """Nothing is written when the answer is no — asserted against the host, not the text."""
    host = _a_host(live_session)
    before = payload(monkeypatch, live_session,
                     ["host", "settings", "get", host, "Mem.ShareScanGHz"])["value"]

    result, _out = cli(monkeypatch, live_session,
                       ["host", "settings", "set", host, "Mem.ShareScanGHz",
                        str(before + 1)], answers=[False])

    assert result.exit_code != 0
    assert payload(monkeypatch, live_session,
                   ["host", "settings", "get", host, "Mem.ShareScanGHz"])["value"] == before


def _a_host(live_session) -> str:
    """The first connected host in the lab, by name."""
    from zcli_vsphere import inventory

    rows = [row for row in inventory.rows_for(live_session, "h")
            if row.get("runtime.connectionState") == "connected"]
    if not rows:
        pytest.skip("no connected host in this lab")
    return rows[0]["name"]


def test_a_cluster_names_every_host_in_it(monkeypatch, live_session):
    """The shape the audit is actually wanted in: one argument, every host, and a line
    saying whether they agree — instead of a shell loop over hostnames typed by hand."""
    from zcli_vsphere import inventory

    clusters = inventory.rows_for(live_session, "cl")
    if not clusters:
        pytest.skip("no cluster in this lab")
    cluster = clusters[0]["name"]
    hosts = {row["name"] for row in inventory.rows_for(live_session, "h")
             if str(row.get("path", "")).startswith(f"{clusters[0]['path']}/")}

    rows = payload(monkeypatch, live_session,
                   ["host", "settings", "list", cluster, "--filter", "Mem.ShareScanTime"])

    assert {row["host"] for row in rows} == hosts, (
        "every host in the cluster answers, and every row says which host it is from")
    assert all(row["key"] == "Mem.ShareScanTime" for row in rows)


@e2e
def test_a_setting_is_written_across_a_cluster_and_put_back(monkeypatch, live_session):
    """One command per cluster rather than per host, and idempotent: running it again
    writes nothing, which is what makes it safe in the script that builds a lab."""
    from zcli_vsphere import inventory

    clusters = inventory.rows_for(live_session, "cl")
    if not clusters:
        pytest.skip("no cluster in this lab")
    cluster = clusters[0]["name"]
    key = "Mem.ShareScanTime"
    before = {row["host"]: row["value"] for row in payload(
        monkeypatch, live_session, ["host", "settings", "list", cluster, "-f", key])}
    if len(set(before.values())) != 1:
        pytest.skip(f"the lab's hosts already disagree about {key}: {before}")
    was = next(iter(before.values()))
    wanted = 90 if was != 90 else 120

    try:
        result, out = cli(monkeypatch, live_session,
                          ["host", "settings", "set", cluster, key, str(wanted)],
                          answers=[True])
        assert result.exit_code == 0, out[-500:]

        after = payload(monkeypatch, live_session,
                        ["host", "settings", "list", cluster, "-f", key])
        assert {row["value"] for row in after} == {wanted}, after
        assert len(after) == len(before), "a host was missed"

        # Twice is a no-op, said rather than sent.
        again, text = cli(monkeypatch, live_session,
                          ["host", "settings", "set", cluster, key, str(wanted)])
        assert again.exit_code == 0, text[-400:]
        assert text.count("already") == len(before)
    finally:
        restore, text = cli(monkeypatch, live_session,
                            ["host", "settings", "set", cluster, key, str(was)],
                            answers=[True])
        assert restore.exit_code == 0, f"the lab was left at {wanted}: {text[-300:]}"

    assert {row["value"] for row in payload(
        monkeypatch, live_session,
        ["host", "settings", "list", cluster, "-f", key])} == {was}


def test_two_settings_are_written_across_a_cluster_in_one_form_and_put_back(
        monkeypatch, live_session):
    """`--set K=V` twice sets both keys on every host of the cluster in one command — the
    union `--filter` reads back — and the teardown restores each to what it was."""
    from zcli_vsphere import inventory

    clusters = inventory.rows_for(live_session, "cl")
    if not clusters:
        pytest.skip("no cluster in this lab")
    cluster = clusters[0]["name"]
    keys = ["Mem.ShareForceSalting", "Mem.AllocGuestLargePage"]

    before = {}
    for key in keys:
        vals = {row["host"]: row["value"] for row in payload(
            monkeypatch, live_session, ["host", "settings", "list", cluster, "-f", key])}
        if len(set(vals.values())) != 1:
            pytest.skip(f"the lab's hosts already disagree about {key}: {vals}")
        before[key] = next(iter(vals.values()))

    # A value away from where each key sits now, inside its 0-2 / 0-1 range.
    wanted = {"Mem.ShareForceSalting": 2 if before["Mem.ShareForceSalting"] != 2 else 1,
              "Mem.AllocGuestLargePage": 1 if before["Mem.AllocGuestLargePage"] != 1 else 0}
    try:
        result, out = cli(monkeypatch, live_session,
                          ["host", "settings", "set", cluster,
                           "--set", f"Mem.ShareForceSalting={wanted['Mem.ShareForceSalting']}",
                           "--set", f"Mem.AllocGuestLargePage={wanted['Mem.AllocGuestLargePage']}"],
                          answers=[True])
        assert result.exit_code == 0, out[-500:]
        for key in keys:
            after = payload(monkeypatch, live_session,
                            ["host", "settings", "list", cluster, "-f", key])
            assert {row["value"] for row in after} == {wanted[key]}, (key, after)
        # Both keys in one filter, the union — the reason the two go together.
        both = payload(monkeypatch, live_session,
                       ["host", "settings", "list", cluster, "-f", ", ".join(keys)])
        assert {row["key"] for row in both} == set(keys)
    finally:
        restore, text = cli(monkeypatch, live_session,
                            ["host", "settings", "set", cluster,
                             "--set", f"Mem.ShareForceSalting={before['Mem.ShareForceSalting']}",
                             "--set", f"Mem.AllocGuestLargePage={before['Mem.AllocGuestLargePage']}"],
                            answers=[True])
        assert restore.exit_code == 0, f"the lab was left changed: {text[-300:]}"


def test_a_listing_scoped_to_a_real_cluster(monkeypatch, live_session):
    """`--cluster` against a vCenter, where the hierarchy is vCenter's rather than a
    recording's: the hosts of a cluster, and the VMs running on them."""
    from zcli_vsphere import inventory

    clusters = inventory.rows_for(live_session, "cl")
    if not clusters:
        pytest.skip("no cluster in this lab")
    cluster = clusters[0]
    expected = {row["name"] for row in inventory.rows_for(live_session, "h")
                if str(row.get("path", "")).startswith(f"{cluster['path']}/")}

    hosts = payload(monkeypatch, live_session, ["host", "list", "--cluster", cluster["name"]])
    assert {row["name"] for row in hosts} == expected

    vms = payload(monkeypatch, live_session, ["vm", "list", "--cluster", cluster["name"]])
    every = payload(monkeypatch, live_session, ["vm", "list"])
    assert vms, "a cluster with hosts and no VMs at all would be a strange lab"
    assert len(vms) <= len(every)


def test_a_cluster_tree_names_the_ha_primary_on_a_real_cluster(monkeypatch, live_session):
    """One host in a cluster is the HA master and the rest report to it. Which one is a
    fact only vCenter has, it changes on its own after a failure, and no other listing in
    this tool says it."""
    from zcli_vsphere import inventory

    if not inventory.rows_for(live_session, "cl"):
        pytest.skip("no cluster in this lab")

    rows = payload(monkeypatch, live_session, ["cluster", "list", "--tree"])
    clusters = [row for row in rows if row["depth"] == 0]
    hosts = [row for row in rows if row["depth"] == 1]

    assert clusters and hosts, "a cluster with hosts drew none of them"
    assert all(row["type"] == "h" for row in hosts)
    # The role is the value vSphere reports, never the mark the table draws beside it.
    roles = [row.get("ha_role") for row in hosts]
    assert all(role is None or "*" not in str(role) for role in roles), roles
    if any(role for role in roles):
        assert roles.count("master") == 1, (
            f"exactly one host is the HA master in a healthy cluster: {roles}")

    drawn, out = cli(monkeypatch, live_session, ["cluster", "list", "--tree"])
    assert drawn.exit_code == 0, out[-400:]
    if "master" in roles:
        assert "* primary" in out and "- secondary" in out


def test_vsphere_ha_info_names_the_master_on_a_real_cluster(monkeypatch, live_session):
    """`cluster vsphere-ha info` reads the HA switch and each host's elected role — the same
    election `cluster list --tree` names, off the same `dasHostState`, so the two surfaces
    cannot disagree about which host is the master. The enable/disable/reset it sits beside
    flip HA on the lab's one cluster and are proven by hand — see the coverage ledger."""
    from zcli_vsphere import inventory

    clusters = inventory.rows_for(live_session, "cl")
    if not clusters:
        pytest.skip("no cluster in this lab")
    name = clusters[0]["name"]

    doc = payload(monkeypatch, live_session, ["cluster", "vsphere-ha", "info", name])
    assert isinstance(doc["enabled"], bool)
    roles = [h["state"] for h in doc["hosts"] if h["connected"] and not h["maintenance"]]
    if doc["enabled"] and roles:
        assert roles.count("master") == 1, f"one HA master in a healthy cluster: {roles}"

    drawn, out = cli(monkeypatch, live_session, ["cluster", "vsphere-ha", "info", name])
    assert drawn.exit_code == 0, out[-400:]
    assert "HIGH AVAILABILITY" in out


@e2e
def test_the_export_round_trip_runs_as_four_commands(monkeypatch, live_session, live_config,
                                                     target, tmp_path):
    """`vm export` → `template add` → `template sync` → `vm deploy`, against a real vCenter.

    The loop three separate reports came from, and none of the four commands had ever been
    run against the *output of the one before it* in this suite. Each fault was hiding
    behind the one in front:

    1. `capacity=0` in every `OvfFile`, so the descriptor said the disk had no size and
       `CreateImportSpec` refused its own vCenter's output.
    2. A CD-ROM with an ISO exported as a drive pointing at nothing, so the import went
       looking for the source's `_deviceImage-0.iso`.
    3. `template add x --url thing.ova` — the line `vm export` prints — catalogued a path
       that only `ovf.fetch` understood, and the sync handed it to httpx.
    4. The upload's HTTP verb overwrote the transfer method, then POSTed a file the host
       only takes by PUT.

    So the test is the loop, not any one of them. It builds its own VM — a thin disk and,
    where the lab names one, an ISO in the drive — because the fixture VM has neither, and
    a round trip with no files in it is the round trip that always passed.
    """
    from pyVmomi import vim

    from zcli_vsphere import config, inventory, ops

    datastore = target["datastore"]["name"]
    name = named("roundtrip")
    iso = (live_config["target"] or {}).get("iso")

    # ── the VM to export ─────────────────────────────────────────────────────
    controller = vim.vm.device.VirtualLsiLogicController(
        key=-101, busNumber=0, sharedBus="noSharing")
    disk = vim.vm.device.VirtualDisk(
        key=-102, unitNumber=0, controllerKey=-101, capacityInKB=64 * 1024,
        backing=vim.vm.device.VirtualDisk.FlatVer2BackingInfo(
            diskMode="persistent", thinProvisioned=True, fileName=f"[{datastore}]"))
    changes = [
        vim.vm.device.VirtualDeviceSpec(
            operation=vim.vm.device.VirtualDeviceSpec.Operation.add, device=controller),
        vim.vm.device.VirtualDeviceSpec(
            operation=vim.vm.device.VirtualDeviceSpec.Operation.add, device=disk,
            fileOperation=vim.vm.device.VirtualDeviceSpec.FileOperation.create),
    ]
    if iso:
        changes += [
            vim.vm.device.VirtualDeviceSpec(
                operation=vim.vm.device.VirtualDeviceSpec.Operation.add,
                device=vim.vm.device.VirtualIDEController(key=-200, busNumber=0)),
            vim.vm.device.VirtualDeviceSpec(
                operation=vim.vm.device.VirtualDeviceSpec.Operation.add,
                device=vim.vm.device.VirtualCdrom(
                    key=-201, controllerKey=-200, unitNumber=0,
                    backing=vim.vm.device.VirtualCdrom.IsoBackingInfo(fileName=iso),
                    connectable=vim.vm.device.VirtualDevice.ConnectInfo(
                        startConnected=True, connected=False, allowGuestControl=True))),
        ]

    source = ops.task(target["cluster"]["obj"].parent.parent.vmFolder.CreateVM_Task(
        config=vim.vm.ConfigSpec(
            name=name, memoryMB=128, numCPUs=1, guestId="otherGuest",
            files=vim.vm.FileInfo(vmPathName=f"[{datastore}]"), deviceChange=changes),
        pool=target["cluster"]["obj"].resourcePool))
    track("vm", source)
    live_session.invalidate("vm")

    # A NIC on the lab's own portgroup, through the same call `vm nic add` makes. Not
    # decoration: `template sync` refuses a catalog entry with no properties *and* no
    # networks as one that has never been read, and a VM with neither is not the shape
    # anybody exports anyway.
    ops.add_nic(source, inventory.resolve_one(
        live_session, live_config["network"]["dvportgroup"], "pg")["obj"])

    # ── 1 · export ───────────────────────────────────────────────────────────
    archive = tmp_path / f"{name}.ova"
    result, out = cli(monkeypatch, live_session, ["vm", "export", name, "-o", str(archive)])
    assert result.exit_code == 0, out[-600:]
    assert archive.exists()

    import tarfile

    with tarfile.open(archive) as tar:
        members = tar.getnames()
        descriptor = tar.extractfile(
            next(m for m in members if m.endswith(".ovf"))).read().decode()
    assert 'ovf:capacity="0"' not in descriptor, (
        "the disk is declared with no size, which is what made every exported OVA "
        "unimportable")
    if iso:
        assert any(m.endswith(".iso") for m in members), (
            f"the ISO in the drive was not transferred: {members}")
        assert "ovf:/file/" in descriptor, (
            "the drive points at nothing, so the import will go looking for the source's "
            "own `_deviceImage-0.iso`")

    if iso:
        # And the same export with the image left behind, which is what somebody making an
        # appliance OVA wants: the drive comes back a client device, so nothing on the
        # import side goes looking for the source's copy.
        bare = tmp_path / f"{name}-no-images.ova"
        result, out = cli(monkeypatch, live_session,
                          ["vm", "export", name, "-o", str(bare), "--no-images"])
        assert result.exit_code == 0, out[-600:]
        with tarfile.open(bare) as tar:
            bare_members = tar.getnames()
            bare_ovf = tar.extractfile(
                next(m for m in bare_members if m.endswith(".ovf"))).read().decode()
        assert not any(m.endswith(".iso") for m in bare_members), bare_members
        assert "vmware.cdrom.remotepassthrough" in bare_ovf and "cdrom.iso" not in bare_ovf

    # ── 2 · catalogue it, the way `vm export` says to ────────────────────────
    # A catalog of this run's own, and the relative path the export prints: an entry that
    # only resolves from the directory it was typed in is one the sync cannot read.
    monkeypatch.setenv("ZCLI_VSPHERE_CONFIG_DIR", str(tmp_path / "catalog"))
    monkeypatch.chdir(tmp_path)
    result, out = cli(monkeypatch, live_session,
                      ["template", "add", name, "--url", archive.name])
    assert result.exit_code == 0, out[-600:]
    stored = config.load().templates[name]
    assert stored.url.startswith("file:///") and stored.is_local, stored.url

    # ── 3 · sync it back in, from somewhere else entirely ────────────────────
    monkeypatch.chdir(tmp_path / "catalog")
    result, out = cli(monkeypatch, live_session,
                      ["template", "sync", name, "--datastore", datastore])
    assert result.exit_code == 0, f"{out[-600:]}{result.output[-600:]}"
    live_session.invalidate("tpl")
    row = inventory.resolve_one(live_session, name, "tpl")
    assert row["config.template"] is True, "sync leaves a template, not a VM"
    track("template", row["obj"])

    # ── 4 · deploy from what came back ───────────────────────────────────────
    clone = named("roundtrip-clone")
    result, out = cli(monkeypatch, live_session,
                      ["vm", "deploy", "--template", name, "--name", clone,
                       "--datastore", datastore, "-y"])
    assert result.exit_code == 0, out[-600:]
    live_session.invalidate("vm")
    deployed = inventory.resolve_one(live_session, clone, "vm")
    track("vm", deployed["obj"])
    assert_ours(deployed["name"])

    if iso:
        # The ISO the drive holds now is the one inside the archive, sitting beside the
        # deployed VM — not the path it was exported from.
        drives = [d for d in deployed["obj"].config.hardware.device
                  if isinstance(d, vim.vm.device.VirtualCdrom)]
        backing = drives[0].backing if drives else None
        assert isinstance(backing, vim.vm.device.VirtualCdrom.IsoBackingInfo), (
            f"the CD-ROM came back as {type(backing).__name__}")
        assert backing.fileName and backing.fileName != iso, (
            f"the deployed VM still points at the source's ISO: {backing.fileName}")

    # ── 5 · and out again, through the command rather than the API ───────────
    # `unsync` deletes the template from this vCenter and keeps the catalogue entry, which
    # is the half of the pair somebody runs when a template is stale. The teardown could
    # destroy the object directly — it did — and then nothing ran the command.
    result, out = cli(monkeypatch, live_session, ["template", "unsync", name, "-y"])
    assert result.exit_code == 0, out[-600:]
    # The command removed it, so teardown must stop holding the reference: a moref whose
    # object is gone is one vCenter may hand to the next thing created, and destroying it
    # then destroys somebody else's.
    untrack(row["obj"])
    live_session.invalidate("tpl")
    assert not [row for row in inventory.rows_for(live_session, "tpl")
                if row.get("name") == name], "unsync left the template on the vCenter"
    assert name in config.load().templates, "unsync keeps the catalogue entry — `rm` is the "\
        "other way round"

    # ── 6 · import the same OVA directly, the counterpart of step 1 ───────────
    # `vm import-spec` reads the archive and prints the placement skeleton; `vm import`
    # takes the path straight and leaves a VM (not a template, unlike sync). This is the
    # export's own output going back in through the direct command rather than the catalog,
    # and it is driven through an *edited spec file* — the govc `import.spec` → edit →
    # `import.ova -options` flow — so a value written into the spec is proven to reach the
    # resulting VM, not just the command line.
    import json as _json

    result, out = cli(monkeypatch, live_session, ["vm", "import-spec", str(archive)])
    assert result.exit_code == 0, out[-600:]
    spec = _json.loads(out[out.index("{"):out.rindex("}") + 1])
    assert spec["DiskProvisioning"] and "NetworkMapping" in spec

    imported = named("roundtrip-import")
    spec["Name"] = imported
    spec["NetworkMapping"][0]["Network"] = live_config["network"]["dvportgroup"]
    spec_file = tmp_path / "import-spec.json"
    spec_file.write_text(_json.dumps(spec))

    # No --name and no --network: the spec file alone carries them, which is what proves it
    # was read and applied.
    result, out = cli(monkeypatch, live_session,
                      ["vm", "import", str(archive), "--spec", str(spec_file),
                       "--datastore", datastore])
    assert result.exit_code == 0, out[-600:]
    live_session.invalidate("vm")
    brought_in = inventory.resolve_one(live_session, imported, "vm")
    track("vm", brought_in["obj"])
    assert brought_in["config.template"] is False, "vm import leaves a VM, not a template"
    assert brought_in["name"] == imported, "the spec file's Name did not reach the VM"


@e2e
def test_a_zbox_ova_imports_and_comes_up_on_the_network(monkeypatch, live_session, live_config,
                                                        target, tmp_path):
    """Import the appliance template OVA, power it on, and prove it configured its network.

    The round trip above checks a VM imports clean; it never checks the VM comes up on the
    wire, and one that imports clean can still boot with no address. So this deploys the
    real template twice — both on the lab's *untagged* portgroup, so DHCP is answered on
    the native VLAN — and reads back what VMware Tools reports:

    - **static**: the address is set through the `guestinfo.ipaddress` OVF property, and
      the guest must report back *exactly* that one — the property reaching the guest is
      the whole point.
    - **DHCP**: the property is left empty, and the guest must come up with an address in
      the subnet (and not the static one) — a lease, not a link-local self-assignment.

    Each address is pinged from here, because Tools reporting an address is not the same as
    the guest being reachable at it.
    """
    import ipaddress
    import subprocess

    from zcli_vsphere import config, inventory, ops

    template = live_config.get("template") or {}
    tmpl = template.get("name")
    if not tmpl or "guestinfo.ipaddress" not in (template.get("properties") or []):
        pytest.skip("no appliance template with a settable IP is configured for this lab")

    # The template OVA as a local file — `vm import` reads a file, and this is the one the
    # catalog's URL resolves to. Already present on a lab that has synced it; a one-time
    # download otherwise.
    ova = config.cache_dir() / f"{tmpl}.ova"
    if not ova.exists():
        result, out = cli(monkeypatch, live_session, ["template", "cache", tmpl])
        assert result.exit_code == OK, out[-400:]
    assert ova.exists(), f"{tmpl} did not cache to {ova}"

    # Subnet and a free static octet from what is already up on the lab — never invented,
    # because a static address that collides is worse than no test. The candidates sit
    # clear of the appliances (.3–.10), the VCF runtime (.38–.41) and the DHCP pool.
    used: set[int] = set()
    subnet: str | None = None
    for row in inventory.rows_for(live_session, "vm"):
        try:
            addr = ipaddress.ip_address(row.get("guest.ipAddress") or "")
        except ValueError:
            continue
        if addr.version == 4 and not addr.is_loopback and not addr.is_link_local:
            subnet, octet = str(addr).rsplit(".", 1)
            used.add(int(octet))
    if subnet is None:
        pytest.skip("no VM with an IPv4 to derive the subnet from")
    static_octet = next((n for n in (37, 34, 33, 32, 31, 30, 29, 28) if n not in used), None)
    assert static_octet, f"no free static octet in the safe range; used={sorted(used)}"
    static_ip = f"{subnet}.{static_octet}"
    network = ipaddress.ip_network(f"{subnet}.0/24")

    domain = (live_config["template"].get("props") or {}).get("guestinfo.domain", "lab.local")
    base = ["--props", "guestinfo.netprefix=26",
            "--props", f"guestinfo.gateway={subnet}.1",
            "--props", f"guestinfo.dns={subnet}.2",
            "--props", f"guestinfo.domain={domain}",
            "--props", "guestinfo.password=VMware1!"]

    def deploy_and_check(name: str, ip_value: str, *, static: bool) -> str:
        argv = ["vm", "import", str(ova), "--name", name,
                "--datastore", target["datastore"]["name"],
                "--network", f"VM Network={live_config['network']['dvportgroup']}",
                "--props", f"guestinfo.hostname={name}",
                "--props", f"guestinfo.ipaddress={ip_value}", *base, "--power-on"]
        result, out = cli(monkeypatch, live_session, argv)
        assert result.exit_code == OK, out[-600:]
        live_session.invalidate("vm")
        vm = inventory.resolve_one(live_session, name, "vm")["obj"]
        track("vm", vm)
        ip = ops.wait_for_ip(vm, timeout=420)
        assert ip, f"{name} never reported an address through VMware Tools"
        if static:
            assert ip == static_ip, (
                f"the static OVF property did not reach the guest: got {ip}, set {static_ip}")
        else:
            got = ipaddress.ip_address(ip)
            assert got in network and str(got) != static_ip, (
                f"DHCP did not lease an address in {network} (a lease that never came looks "
                f"like a 169.254 self-assignment): {ip}")
        try:
            reachable = subprocess.run(
                ["ping", "-c", "2", ip], capture_output=True, timeout=20).returncode == 0
        except subprocess.TimeoutExpired:
            reachable = False
        assert reachable, f"{name} reported {ip} but did not answer ping"
        return ip

    deploy_and_check(named("import-static"), static_ip, static=True)
    dhcp_ip = deploy_and_check(named("import-dhcp"), "", static=False)
    # Recorded, not asserted to a fixed range: the lab hands DHCP out of a pool the lab is
    # free to move, and "in the subnet, reachable, and not the static one" is the contract.
    print(f"static {static_ip} · DHCP {dhcp_ip}")


# ── the commands that hang off objects this run already builds ───────────────
#
# Each of these was uncovered for the same reason: it needs an object with something on it
# — a vApp with a property, a VM with a vApp property, a policy that can be read back — and
# the live suite already creates all three kinds. None of them is a new kind of test.


def _with_a_property(entity, *, key="guestinfo.covered", value="yes"):
    """Give a vApp or a VM one OVF property, the way an OVA would have.

    A vApp created empty has none, and neither does a VM built by `CreateVM_Task` — so the
    commands that read and write them had nothing to run against. This is the fixture that
    was missing rather than a fault in the commands.
    """
    from pyVmomi import vim

    from zcli_vsphere import ops

    spec = vim.vApp.VAppConfigSpec(property=[vim.vApp.PropertySpec(
        operation=vim.option.ArrayUpdateSpec.Operation.add,
        info=vim.vApp.PropertyInfo(key=1, id=key, type="string", label="Covered",
                                   description="added by the live suite",
                                   defaultValue=value, value=value, userConfigurable=True))])
    if isinstance(entity, vim.VirtualApp):
        entity.UpdateVAppConfig(spec=spec)
    else:
        ops.task(entity.ReconfigVM_Task(spec=vim.vm.ConfigSpec(vAppConfig=spec)))
    return key


@e2e
def test_vapp_properties_and_ip_policy_read_and_write(monkeypatch, live_session, target,
                                                      scratch_vm):
    """`vapp props list · set` and `vapp ip`, against a vApp this run makes."""
    from zcli_vsphere import vapps

    pool = target["cluster"]["obj"].resourcePool
    folder = target["cluster"]["obj"].parent.parent.vmFolder
    vapp = vapps.create(named("propvapp"), pool, folder)
    track("vapp", vapp)
    live_session.invalidate("va")
    key = _with_a_property(vapp)

    rows = payload(monkeypatch, live_session, ["vapp", "props", "list", vapp.name])
    assert [item["key"] for item in rows] == [key], rows
    assert rows[0]["value"] == "yes" and rows[0]["type"] == "string"

    result, out = cli(monkeypatch, live_session,
                      ["vapp", "props", "set", vapp.name, f"{key}=covered-now"])
    assert result.exit_code == OK, out[-400:]
    assert dict((item[0], item[1]) for item in
                [(p[0], p[1]) for p in vapps.properties(vapp)])[key] == "covered-now"

    # The allocation policy is read back off the vApp rather than out of the output: what
    # the command printed and what vCenter stored are the two different things worth
    # comparing, and only one of them is the estate. This is also what proves the spelling
    # — `vapp ip` sent `fixed` where vSphere wants `fixedPolicy`, so every invocation of it
    # came back *A specified parameter was not correct* and the command had never worked.
    result, out = cli(monkeypatch, live_session,
                      ["vapp", "ip", vapp.name, "--policy", "transient"])
    assert result.exit_code == OK, out[-400:]
    assert vapp.vAppConfig.ipAssignment.ipAllocationPolicy == "transientPolicy"

    # The API's own spelling is accepted too, because a value copied out of the
    # documentation should not be a usage error.
    result, out = cli(monkeypatch, live_session,
                      ["vapp", "ip", vapp.name, "--policy", "fixedPolicy"])
    assert result.exit_code == OK, out[-400:]
    assert vapp.vAppConfig.ipAssignment.ipAllocationPolicy == "fixedPolicy"

    result, out = cli(monkeypatch, live_session,
                      ["vapp", "ip", vapp.name, "--policy", "nonsense"])
    assert result.exit_code == USAGE, "an unknown policy is refused with the list"
    assert vapp.vAppConfig.ipAssignment.ipAllocationPolicy == "fixedPolicy", (
        "a refused policy must not have been sent")


@e2e
def test_a_vapp_clone_keeps_what_the_original_had(monkeypatch, live_session, target,
                                                  scratch_vm):
    """`vapp clone` copies the container, its members and the properties on it. The member
    here has no disk, so this costs seconds rather than gigabytes — what is being proven is
    that the clone arrives with the vApp's own configuration, not that vSphere can copy a
    disk."""
    from zcli_vsphere import inventory, vapps

    pool = target["cluster"]["obj"].resourcePool
    folder = target["cluster"]["obj"].parent.parent.vmFolder
    source = vapps.create(named("clonesrc"), pool, folder)
    track("vapp", source)
    live_session.invalidate("va")
    key = _with_a_property(source, value="from-the-original")

    # An empty vApp is nowhere yet, and `CloneSpec.location` is required — so the command
    # says which flag answers that rather than raising about a field nobody named.
    empty, out = cli(monkeypatch, live_session,
                     ["vapp", "clone", source.name, "--name", named("never"), "-y"])
    assert empty.exit_code == USAGE, out[-400:]

    vapps.add_members(source, [scratch_vm])

    clone_name = named("clonedst")
    result, out = cli(monkeypatch, live_session,
                      ["vapp", "clone", source.name, "--name", clone_name, "-y"])
    assert result.exit_code == OK, out[-600:]

    live_session.invalidate("va")
    live_session.invalidate("vm")
    clone = inventory.resolve_one(live_session, clone_name, "va")["obj"]
    track("vapp", clone)

    assert dict((item[0], item[1]) for item in vapps.properties(clone))[key] == \
        "from-the-original", "the clone did not carry the vApp's own properties"
    assert len(vapps.members(live_session, clone)) == 1, "the member did not come with it"

    # The clone goes now rather than at teardown: its copy of the member carries the same
    # name as the original, and a name that resolves to two VMs is exit 4 for every command
    # in the tests that follow. Tracked as well, in case an assertion above fails first.
    from zcli_vsphere import ops

    ops.task(clone.Destroy_Task())
    untrack(clone)
    live_session.invalidate("va")
    live_session.invalidate("vm")

    # And the original's member goes back to the plain pool, so teardown destroys the vApp
    # without taking a VM another test's fixture owns.
    vapps.remove_members(pool, [scratch_vm])


@e2e
def test_vm_vapp_properties_are_written_to_a_live_vm(monkeypatch, live_session, scratch_vm):
    """`vm props list · set` — the VM-level half of the same pair, on a VM this run built.

    Worth having beside the vApp one because they are different calls: a VM's properties
    live in its own `vAppConfig`, and a value set here is what the guest reads out of
    `guestinfo` at boot.
    """
    key = _with_a_property(scratch_vm)

    rows = payload(monkeypatch, live_session, ["vm", "props", "list", scratch_vm.name])
    assert [item["key"] for item in rows] == [key], rows

    result, out = cli(monkeypatch, live_session,
                      ["vm", "props", "set", scratch_vm.name, f"{key}=written"])
    assert result.exit_code == OK, out[-400:]

    from zcli_vsphere import ops

    assert dict((k, v) for k, v, _label in ops.vapp_properties(scratch_vm))[key] == "written"

    result, out = cli(monkeypatch, live_session,
                      ["vm", "props", "set", scratch_vm.name, "no.such.property=x"])
    assert result.exit_code != OK, "a property the VM does not have is refused"


def test_guest_info_says_what_tools_is_doing(monkeypatch, live_session, scratch_vm):
    """`vm guest info` is a read and answers for any VM — including one with no Tools at
    all, which is the case it has to be honest about rather than empty."""
    result, out = cli(monkeypatch, live_session, ["vm", "guest", "info", scratch_vm.name])
    assert result.exit_code == OK, out[-400:]
    assert "tools" in out.lower(), out[-400:]


@e2e
def test_a_nic_moves_between_networks_through_the_command(monkeypatch, live_session,
                                                          live_config, scratch_vm):
    """`vm net set`, driven as the command rather than through `ops.set_network`.

    The library half is proven in `tests/test_live.py`, and that is not the same claim: the
    argument parsing, the name resolution and the backing chosen from the *target's* type
    all sit between what an operator types and what the library does. `ops.set_network`
    carries a comment saying a backing of the wrong kind is accepted by vCenter and then
    does nothing — so what this asserts is what came back, not what was printed.

    `vm net add` and `vm net list` come along, because a NIC has to exist before it can be
    moved and the listing is how anybody checks it landed.
    """
    from pyVmomi import vim

    from zcli_vsphere import inventory, ops

    # Move between the lab's own VM portgroup and any other non-uplink one — not the first
    # two the inventory happens to return, which on a VDS with vmotion/vSAN/management
    # portgroups picked an infrastructure network to add a VM NIC to.
    first_name = live_config["network"]["dvportgroup"]
    others = [row for row in inventory.rows_for(live_session, "pg")
              if row.get("name") and not row.get("_uplink") and row["name"] != first_name]
    if not others:
        pytest.skip("this lab has only one portgroup to move a NIC between")
    second = others[0]

    # The NIC this run adds, told apart from any the module-scoped scratch VM already carries
    # by diffing the list — `listed[0]` is whichever NIC vCenter returns first, not the new
    # one, and a VM that arrives with a NIC already on it broke that assumption.
    before = {nic["nic"] for nic in
              payload(monkeypatch, live_session, ["vm", "net", "list", scratch_vm.name])}
    result, out = cli(monkeypatch, live_session,
                      ["vm", "net", "add", scratch_vm.name, "--network", first_name])
    assert result.exit_code == OK, out[-400:]

    listed = payload(monkeypatch, live_session, ["vm", "net", "list", scratch_vm.name])
    added = next((nic for nic in listed if nic["nic"] not in before), None)
    assert added and added["network"] == first_name, listed
    label = added["nic"]

    result, out = cli(monkeypatch, live_session,
                      ["vm", "net", "set", scratch_vm.name, "--nic", label,
                       "--network", second["name"]])
    assert result.exit_code == OK, out[-400:]

    device = ops.find_nic(scratch_vm, label)
    if isinstance(second["obj"], vim.dvs.DistributedVirtualPortgroup):
        assert isinstance(
            device.backing,
            vim.vm.device.VirtualEthernetCard.DistributedVirtualPortBackingInfo)
        assert device.backing.port.portgroupKey == second["obj"].key
    else:
        assert device.backing.deviceName == second["name"]
    assert ops.network_name(live_session, device) == second["name"]

    # And a network this vCenter does not have is a refusal, not a reconfigure.
    result, out = cli(monkeypatch, live_session,
                      ["vm", "net", "set", scratch_vm.name, "--nic", label,
                       "--network", "no-such-portgroup"])
    assert result.exit_code != OK
    assert ops.network_name(live_session, ops.find_nic(scratch_vm, label)) == second["name"]

    # The NIC stays: `scratch_vm` is module-scoped and the next test to want one finds it
    # already there, which is the same shape the fixture hands on for everything else.


# ── the amber band: commands that change an estate and had only unit tests ────
#
# Every fault this suite has found lived here — four in `vm export`, one each in `vapp
# export`, `datastore mount`, `vapp ip` and `vapp clone` — and each left the same way, by
# something running the command against a real vCenter. These are the rest of that band.
#
# Each test builds its own VM rather than borrowing `scratch_vm`: power state is the thing
# under test, and a module-scoped fixture handed on suspended or reset is a fixture the next
# test cannot trust.


def a_vm_of_our_own(live_session, target, suffix, *, megabytes=0, hardware=""):
    """A small VM this test owns, optionally with a disk or a named hardware version."""
    from pyVmomi import vim

    from zcli_vsphere import ops

    datastore = target["datastore"]["name"]
    changes = []
    if megabytes:
        changes = [
            vim.vm.device.VirtualDeviceSpec(
                operation=vim.vm.device.VirtualDeviceSpec.Operation.add,
                device=vim.vm.device.VirtualLsiLogicController(
                    key=-101, busNumber=0, sharedBus="noSharing")),
            vim.vm.device.VirtualDeviceSpec(
                operation=vim.vm.device.VirtualDeviceSpec.Operation.add,
                fileOperation=vim.vm.device.VirtualDeviceSpec.FileOperation.create,
                device=vim.vm.device.VirtualDisk(
                    key=-102, unitNumber=0, controllerKey=-101,
                    capacityInKB=megabytes * 1024,
                    backing=vim.vm.device.VirtualDisk.FlatVer2BackingInfo(
                        diskMode="persistent", thinProvisioned=True,
                        fileName=f"[{datastore}]"))),
        ]
    spec = vim.vm.ConfigSpec(
        name=named(suffix), memoryMB=128, numCPUs=1, guestId="otherGuest",
        files=vim.vm.FileInfo(vmPathName=f"[{datastore}]"), deviceChange=changes)
    if hardware:
        spec.version = hardware
    vm = ops.task(target["cluster"]["obj"].parent.parent.vmFolder.CreateVM_Task(
        config=spec, pool=target["cluster"]["obj"].resourcePool))
    track("vm", vm)
    live_session.invalidate("vm")
    return vm


def _settles(vm, state, *, timeout=60):
    """Wait for a power state. vCenter reports the task done before the property moves."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if vm.runtime.powerState == state:
            return True
        time.sleep(0.5)
    return vm.runtime.powerState == state


@e2e
def test_the_vapp_power_verbs_against_a_vapp_this_run_owns(monkeypatch, live_session, target):
    """`vapp on · suspend · restart · shutdown · off`, as commands.

    All five were unit-only, and a recorded estate has no power state to change. The member
    has no guest and needs none: a vApp's ordered stop honours each member's *stop action*,
    which is `powerOff` unless somebody sets otherwise, so the graceful path runs here
    without VMware Tools being in the picture at all.
    """
    from zcli_vsphere import vapps

    pool = target["cluster"]["obj"].resourcePool
    folder = target["cluster"]["obj"].parent.parent.vmFolder
    vapp = vapps.create(named("powervapp"), pool, folder)
    track("vapp", vapp)
    live_session.invalidate("va")

    member = a_vm_of_our_own(live_session, target, "powermember")
    vapps.add_members(vapp, [member])

    result, out = cli(monkeypatch, live_session, ["vapp", "on", vapp.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert _settles(member, "poweredOn"), member.runtime.powerState
    assert vapps.state_of(live_session, vapp) == "poweredOn"

    result, out = cli(monkeypatch, live_session, ["vapp", "suspend", vapp.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert _settles(member, "suspended"), member.runtime.powerState

    result, out = cli(monkeypatch, live_session, ["vapp", "on", vapp.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert _settles(member, "poweredOn"), "a suspended vApp resumes rather than cold-boots"

    # `restart` is a stop and a start, in that order and in the vApp's own order.
    result, out = cli(monkeypatch, live_session, ["vapp", "restart", vapp.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert _settles(member, "poweredOn"), member.runtime.powerState

    result, out = cli(monkeypatch, live_session, ["vapp", "shutdown", vapp.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert _settles(member, "poweredOff"), "the ordered stop honours the member's stop action"

    cli(monkeypatch, live_session, ["vapp", "on", vapp.name, "-y"])
    _settles(member, "poweredOn")
    result, out = cli(monkeypatch, live_session, ["vapp", "off", vapp.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert _settles(member, "poweredOff"), "the hard stop ignores order and stops it anyway"

    vapps.remove_members(pool, [member])


@e2e
def test_the_vm_power_verbs_and_what_they_refuse_without_tools(monkeypatch, live_session,
                                                               target):
    """`vm reset`, and the two that need a guest agent to be honest about not having one.

    `vm shutdown` and `vm restart` ask the *guest*, so on a VM with no Tools they must
    refuse — naming the hard equivalent — rather than dispatching a request nothing will
    answer and reporting success. That refusal is the half a recorded estate cannot show:
    it has no Tools state that means anything.
    """
    vm = a_vm_of_our_own(live_session, target, "powervm")

    result, out = cli(monkeypatch, live_session, ["vm", "reset", vm.name, "-y"])
    assert result.exit_code != OK, "a powered-off VM cannot be reset"

    result, out = cli(monkeypatch, live_session, ["vm", "on", vm.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert _settles(vm, "poweredOn")

    result, out = cli(monkeypatch, live_session, ["vm", "reset", vm.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert vm.runtime.powerState == "poweredOn", "a reset leaves it running"

    result, out = cli(monkeypatch, live_session, ["vm", "shutdown", vm.name, "-y"])
    assert result.exit_code == USAGE, out[-400:]
    assert vm.runtime.powerState == "poweredOn", "a refused shutdown must not have run"

    result, out = cli(monkeypatch, live_session, ["vm", "restart", vm.name, "-y"])
    assert result.exit_code == USAGE, out[-400:]

    result, out = cli(monkeypatch, live_session, ["vm", "off", vm.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert _settles(vm, "poweredOff")


@e2e
def test_hardware_upgrade_moves_the_version_and_refuses_while_it_is_running(
        monkeypatch, live_session, target):
    """`vm hw upgrade` on a VM built deliberately old.

    The upgrade is one-way and the refusal is the guard: vSphere will not change the
    hardware version of a running machine, and the command has to say so before it tries.
    """
    vm = a_vm_of_our_own(live_session, target, "hwvm", hardware="vmx-14")
    assert vm.config.version == "vmx-14"

    cli(monkeypatch, live_session, ["vm", "on", vm.name, "-y"])
    assert _settles(vm, "poweredOn")
    result, out = cli(monkeypatch, live_session, ["vm", "hw", "upgrade", vm.name, "-y"])
    assert result.exit_code != OK, "a running VM cannot have its hardware upgraded"
    assert vm.config.version == "vmx-14"

    cli(monkeypatch, live_session, ["vm", "off", vm.name, "-y"])
    assert _settles(vm, "poweredOff")

    result, out = cli(monkeypatch, live_session, ["vm", "hw", "upgrade", vm.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert int(vm.config.version.removeprefix("vmx-")) > 14, vm.config.version


@e2e
def test_a_disk_grows_and_will_not_shrink(monkeypatch, live_session, target):
    """`vm disk grow`, which is irreversible in the direction it works and refused in the
    other — shrinking a virtual disk is how a filesystem is lost, and vSphere does not
    offer it."""
    vm = a_vm_of_our_own(live_session, target, "diskvm", megabytes=64)

    listed = payload(monkeypatch, live_session, ["vm", "disk", "list", vm.name])
    assert listed, "the VM was built with a disk"
    label = listed[0].get("disk") or listed[0].get("name") or "disk1"

    result, out = cli(monkeypatch, live_session,
                      ["vm", "disk", "grow", vm.name, "--disk", label, "--size", "256M"])
    assert result.exit_code == OK, out[-400:]

    from pyVmomi import vim

    disk = next(d for d in vm.config.hardware.device
                if isinstance(d, vim.vm.device.VirtualDisk))
    assert disk.capacityInKB == 256 * 1024, disk.capacityInKB

    result, out = cli(monkeypatch, live_session,
                      ["vm", "disk", "grow", vm.name, "--disk", label, "--size", "64M"])
    assert result.exit_code != OK, "a smaller size is refused rather than attempted"
    assert disk.capacityInKB == 256 * 1024


@e2e
def test_the_data_set_write_commands_against_a_real_vcenter(monkeypatch, live_session,
                                                            target):
    """`vm guest set · set-all · delete`, as commands.

    Data sets are REST rather than SOAP, so the fixture refuses them by design and the unit
    tier drives a stub — which leaves the commands themselves unproven. Hardware 20 is the
    precondition, and it is the one that makes this fail incomprehensibly elsewhere: a VM
    built without naming a version inherits the host's default.
    """
    from zcli_vsphere import datasets

    vm = a_vm_of_our_own(live_session, target, "dsetvm",
                         hardware=f"vmx-{datasets.MIN_HARDWARE + 1}")

    result, out = cli(monkeypatch, live_session,
                      ["vm", "guest", "set", vm.name, "address", "10.0.0.5/24"])
    assert result.exit_code == OK, out[-400:]

    result, out = cli(monkeypatch, live_session,
                      ["vm", "guest", "set-all", vm.name,
                       "--set", "gateway=10.0.0.1", "--set", "hostname=edge01"])
    assert result.exit_code == OK, out[-400:]

    # The payload is an object with the VM's identity and an `entries` array, not a bare
    # list: `get-all` answers *about a VM*, and a listing that lost which VM it was about
    # would be the sort of thing `--json` exists to prevent.
    written = payload(monkeypatch, live_session, ["vm", "guest", "get-all", vm.name])
    values = {item["key"]: item["value"] for item in written["entries"]}
    assert values["address"] == "10.0.0.5/24"
    assert values["gateway"] == "10.0.0.1" and values["hostname"] == "edge01"

    # One key, then the whole data set — both confirm, and both are asked here with -y.
    result, out = cli(monkeypatch, live_session,
                      ["vm", "guest", "delete", vm.name, "address", "-y"])
    assert result.exit_code == OK, out[-400:]
    left = payload(monkeypatch, live_session, ["vm", "guest", "get-all", vm.name])["entries"]
    assert "address" not in {item["key"] for item in left}
    assert {"gateway", "hostname"} <= {item["key"] for item in left}

    result, out = cli(monkeypatch, live_session, ["vm", "guest", "delete", vm.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert not payload(monkeypatch, live_session,
                       ["vm", "guest", "get-all", vm.name])["entries"]


@e2e
def test_keystrokes_reach_a_console_and_the_screen_can_be_read_back(monkeypatch,
                                                                    live_session, target,
                                                                    tmp_path):
    """`vm keys`, the one command here with no undo — it types into a machine's keyboard,
    which is why it asks first and why nothing had ever run it against a vCenter.

    The VM has no guest, so what is typed goes into a BIOS screen and changes nothing. What
    is being proven is the path: the sequence is encoded, accepted by the console API, and
    the screen can be read back afterwards — which is the only way to see what a keystroke
    did, since the console does not print to your terminal.
    """
    vm = a_vm_of_our_own(live_session, target, "keysvm")
    cli(monkeypatch, live_session, ["vm", "on", vm.name, "-y"])
    assert _settles(vm, "poweredOn")
    time.sleep(5)   # let the firmware get as far as a screen to type at

    result, out = cli(monkeypatch, live_session,
                      ["vm", "keys", vm.name, "hello", "@tab", "@enter", "-y"])
    assert result.exit_code == OK, out[-400:]

    # A sequence that cannot be encoded is refused before anything is sent.
    result, out = cli(monkeypatch, live_session,
                      ["vm", "keys", vm.name, "@nosuchkey", "-y"])
    assert result.exit_code != OK

    shot = tmp_path / "console.png"
    result, out = cli(monkeypatch, live_session,
                      ["vm", "screenshot", vm.name, "-o", str(shot)])
    assert result.exit_code == OK, out[-400:]
    assert shot.exists() and shot.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"

    cli(monkeypatch, live_session, ["vm", "off", vm.name, "-y"])


@e2e
def test_snapshots_are_taken_and_removed_by_the_one_you_meant(monkeypatch, live_session,
                                                              target):
    """`vm snapshot create` and `rm`, on a VM built for this and nothing else.

    The tree is deliberately nasty, because the danger in removing a snapshot is not the
    API call — it is naming the wrong node. vSphere allows two snapshots of one VM to carry
    the same name, so this builds exactly that: `checkpoint` under one parent and
    `checkpoint` under another. A tool that resolves a name by taking the first match
    deletes the wrong one and nobody finds out until they try to go back.

        /base
        /base/branch-a
        /base/branch-a/checkpoint
        /base/branch-b            (taken after reverting is not needed — a second child)
        /base/branch-b/checkpoint

    What is asserted: the ambiguous name is refused with both ids, the id and the path each
    resolve to exactly one node, `--dry-run` names what would go without touching anything,
    a wrong confirmation removes nothing, removing one leaves its children re-parented, and
    `--children` takes the subtree.
    """
    from zcli_vsphere import storage as storage_info

    vm = a_vm_of_our_own(live_session, target, "snapvm", megabytes=64)
    assert_ours(vm.name)  # before any destructive snapshot rm — Guard 2, not just the prefix

    def take(name, description=""):
        argv = ["vm", "snapshot", "create", vm.name, name]
        if description:
            argv += ["--description", description]
        result, out = cli(monkeypatch, live_session, argv)
        assert result.exit_code == OK, out[-400:]

    # A tree with two nodes of the same name in different branches. Each `create` hangs off
    # whatever is current, so the order is what builds the shape.
    take("base", "the one everything hangs off")
    take("branch-a")
    take("checkpoint")
    _, _sid, node = storage_info.find_snapshot(vm, "/base")
    ops_module = __import__("zcli_vsphere.ops", fromlist=["ops"])
    ops_module.task(node.snapshot.RevertToSnapshot_Task())   # back to base, to branch again
    take("branch-b")
    take("checkpoint")

    paths = [path for path, _sid, _n in storage_info.snapshot_nodes(vm)]
    assert paths == ["/base", "/base/branch-a", "/base/branch-a/checkpoint",
                     "/base/branch-b", "/base/branch-b/checkpoint"], paths

    # A name that matches two nodes is refused, and the message carries both ids.
    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "rm", vm.name, "checkpoint", "-y"])
    assert result.exit_code == 4, out[-500:]
    assert len(storage_info.snapshot_nodes(vm)) == 5, "an ambiguous name removed something"

    # The path resolves to one, and a dry run touches nothing.
    result, out = cli(monkeypatch, live_session,
                      ["--dry-run", "vm", "snapshot", "rm", vm.name,
                       "/base/branch-a/checkpoint", "-y"])
    assert result.exit_code == OK, out[-500:]
    assert "nothing was removed" in out
    assert len(storage_info.snapshot_nodes(vm)) == 5

    # A confirmation that is not the name removes nothing either. Typed at the prompt:
    # `--confirm NAME` went with the rule that `-y` is the only way past a confirmation.
    import typer

    monkeypatch.setattr(typer, "prompt", lambda *a, **k: "not-the-name")
    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "rm", vm.name, "/base/branch-a/checkpoint"])
    assert result.exit_code == USAGE, out[-500:]
    assert len(storage_info.snapshot_nodes(vm)) == 5

    # By id, with the right name typed: one goes, the rest stay. Bare, the way the tree
    # prints it — the `#` form is exercised by the revert test below.
    _path, target_id, _node = storage_info.find_snapshot(vm, "/base/branch-a/checkpoint")
    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "rm", vm.name, str(target_id), "-y"])
    assert result.exit_code == OK, out[-500:]
    paths = [path for path, _sid, _n in storage_info.snapshot_nodes(vm)]
    assert paths == ["/base", "/base/branch-a", "/base/branch-b",
                     "/base/branch-b/checkpoint"], paths

    # Removing a node with children keeps them, re-parented — which the command says before
    # it does it.
    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "rm", vm.name, "/base/branch-b", "-y"])
    assert result.exit_code == OK, out[-500:]
    paths = [path for path, _sid, _n in storage_info.snapshot_nodes(vm)]
    assert paths == ["/base", "/base/branch-a", "/base/checkpoint"], paths

    # And `--children` takes the subtree, which is the other instruction entirely.
    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "rm", vm.name, "/base", "--children", "-y"])
    assert result.exit_code == OK, out[-500:]
    assert not storage_info.snapshot_nodes(vm), "the whole tree should be gone"


@e2e
def test_snapshot_revert_returns_the_vm_to_the_snapshot_it_names(monkeypatch, live_session,
                                                                target):
    """`vm snapshot revert`, the whole lifecycle, on a VM built for this and torn down with
    the run — nothing that is carrying a workload is touched.

    Reverting is the verb the tool guards hardest, so this drives the guard as well as the
    act: a dry run touches nothing, a confirmation that is not the name reverts nothing, and
    the revert itself is checked by where `current` lands — the one property that says which
    state the VM is actually in. The VM stays powered off throughout, so every snapshot is
    disk-only and no power transition muddies the reading.

        create /base /base/work /base/work/more   (current: more)
        revert to base by id  -> current is base again, and a new snapshot branches from it
        revert to "work"      -> a unique name lands where it says
        rm /base --children                       -> the tree is gone
    """
    from zcli_vsphere import storage as storage_info

    vm = a_vm_of_our_own(live_session, target, "snap-revert")
    assert_ours(vm.name)  # before any destructive snapshot rm — Guard 2, not just the prefix

    def take(name):
        result, out = cli(monkeypatch, live_session,
                          ["vm", "snapshot", "create", vm.name, name])
        assert result.exit_code == OK, out[-400:]

    def current_name():
        return next((snap.name for snap in storage_info.vm_storage(live_session, vm).snapshots
                     if snap.current), None)

    take("base")
    take("work")
    take("more")
    assert current_name() == "more"

    _base_path, base_id, _node = storage_info.find_snapshot(vm, "/base")

    # A dry run names the target and reverts nothing. The `#id` form is passed here on
    # purpose — it is still accepted, it just needs quoting in a real shell — while the acts
    # below use the bare id the tree now prints.
    result, out = cli(monkeypatch, live_session,
                      ["--dry-run", "vm", "snapshot", "revert", vm.name, f"#{base_id}", "-y"])
    assert result.exit_code == OK, out[-500:]
    assert "nothing was reverted" in out
    assert current_name() == "more", "a dry run moved the current snapshot"

    # A confirmation that is not the name reverts nothing.
    import typer

    monkeypatch.setattr(typer, "prompt", lambda *a, **k: "not-the-name")
    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "revert", vm.name, str(base_id)])
    assert result.exit_code == USAGE, out[-500:]
    assert current_name() == "more"

    # By id, with the name typed: the VM is back at base.
    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "revert", vm.name, str(base_id), "-y"])
    assert result.exit_code == OK, out[-500:]
    assert current_name() == "base", "revert did not land on the snapshot it named"

    # Taking one now branches from base — the proof the VM is really there and not at `more`.
    take("other")
    paths = [path for path, _sid, _n in storage_info.snapshot_nodes(vm)]
    assert "/base/other" in paths, paths

    # A unique name reverts too, and lands where it says.
    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "revert", vm.name, "work", "-y"])
    assert result.exit_code == OK, out[-500:]
    assert current_name() == "work"

    # Clear the tree; the VM itself goes with the run's teardown.
    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "rm", vm.name, "/base", "--children", "-y"])
    assert result.exit_code == OK, out[-500:]
    assert not storage_info.snapshot_nodes(vm), "the whole tree should be gone"


@e2e
def test_a_disk_only_snapshot_of_a_running_vm_reverts_to_the_state_it_promises(
        monkeypatch, live_session, target):
    """`revert` tells you a snapshot 'comes back running, memory restored' or 'powered off',
    read from `Snapshot.has_memory` — the power state the snapshot recorded. The one case
    that could put the promise and the outcome out of step is a *disk-only* snapshot taken
    while the VM runs, which the other revert tests avoid by keeping the VM off throughout.
    This pins the contract directly: wherever the dry run says the VM will land, that is
    where the revert puts it."""
    from zcli_vsphere import storage as storage_info

    vm = a_vm_of_our_own(live_session, target, "snap-live")
    assert_ours(vm.name)

    result, out = cli(monkeypatch, live_session, ["vm", "on", vm.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    assert _settles(vm, "poweredOn"), vm.runtime.powerState

    # Snapshot the running VM *without* --memory: disk only, taken live — the untested case.
    result, out = cli(monkeypatch, live_session, ["vm", "snapshot", "create", vm.name, "live-disk"])
    assert result.exit_code == OK, out[-400:]
    _path, sid, _node = storage_info.find_snapshot(vm, "live-disk")

    # What reverting to it promises — running with memory restored, or powered off.
    plan = payload(monkeypatch, live_session,
                   ["--dry-run", "vm", "snapshot", "revert", vm.name, str(sid), "-y"])
    promised = "poweredOn" if plan["resumes_running"] else "poweredOff"

    # Move the live state, then revert and check it lands where the plan said it would.
    result, out = cli(monkeypatch, live_session, ["vm", "off", vm.name, "-y"])
    assert result.exit_code == OK, out[-400:]
    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "revert", vm.name, str(sid), "-y"])
    assert result.exit_code == OK, out[-400:]

    assert _settles(vm, promised), (
        f"the revert promised {promised} but the VM is {vm.runtime.powerState}")
    cli(monkeypatch, live_session, ["vm", "snapshot", "rm", vm.name, str(sid), "-y"])


@e2e
def test_a_snapshot_with_memory_needs_a_running_vm(monkeypatch, live_session, target):
    """`--memory` on a VM that is off has no memory to capture, and `--quiesce` without
    Tools produces a crash-consistent copy wearing a name that says otherwise. Both are
    refused rather than silently downgraded — and then the real one, with memory, on a VM
    that is running."""
    from zcli_vsphere import storage as storage_info

    vm = a_vm_of_our_own(live_session, target, "memsnap", megabytes=64)

    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "create", vm.name, "no-ram", "--memory"])
    assert result.exit_code == USAGE, out[-400:]
    assert not storage_info.snapshot_nodes(vm)

    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "create", vm.name, "no-tools", "--quiesce"])
    assert result.exit_code == USAGE, out[-400:]
    assert not storage_info.snapshot_nodes(vm)

    cli(monkeypatch, live_session, ["vm", "on", vm.name, "-y"])
    assert _settles(vm, "poweredOn")
    result, out = cli(monkeypatch, live_session,
                      ["vm", "snapshot", "create", vm.name, "mid-flight", "--memory"])
    assert result.exit_code == OK, out[-400:]

    taken = storage_info.vm_storage(live_session, vm).snapshots
    assert [snap.name for snap in taken] == ["mid-flight"]
    assert taken[0].has_memory, "a snapshot taken with --memory says so when it is read"

    cli(monkeypatch, live_session, ["vm", "snapshot", "rm", vm.name, "mid-flight", "-y"])
    cli(monkeypatch, live_session, ["vm", "off", vm.name, "-y"])


# ── inside the guest, over Tools ─────────────────────────────────────────────


def _said(result, out: str) -> str:
    """What a failed command printed, both streams: the refusal is on stderr, and an
    assertion message that shows only stdout shows nothing when a command refuses."""
    return (out + "\n" + (getattr(result, "stderr", "") or ""))[-600:]


def _guest(live_config, monkeypatch) -> str:
    """The lab's standing guest for these, with its login exported the way an operator
    would export it — or a skip where the lab names none."""
    target = live_config["target"]
    if not target.get("guest_vm"):
        pytest.skip("this lab names no guest_vm with Tools running")
    monkeypatch.setenv("ZCLI_VSPHERE_GUEST_USER", target["guest_user"])
    monkeypatch.setenv("ZCLI_VSPHERE_GUEST_PASSWORD", target["guest_password"])
    return target["guest_vm"]


def test_the_guests_processes_are_listed_through_tools(monkeypatch, live_session, live_config):
    """`vm guest ps` against a real vmtoolsd: pid 1 is there, every row has the machine
    values, and the login the lab sets through the OVF is the one the guest accepts."""
    vm = _guest(live_config, monkeypatch)
    data = payload(monkeypatch, live_session, ["vm", "guest", "ps", vm])
    assert data["vm"] == vm and data["moref"].startswith("vm-")
    pids = {proc["pid"] for proc in data["processes"]}
    assert 1 in pids, "a Linux guest has an init"
    assert any("vmtoolsd" in proc["name"] for proc in data["processes"]), "Tools answered this"
    result, out = cli(monkeypatch, live_session, ["vm", "guest", "ps", vm, "--filter", "vmtoolsd"])
    assert result.exit_code == OK and "vmtoolsd" in out, _said(result, out)


@e2e
def test_a_command_runs_in_the_guest_and_its_exit_code_comes_back(monkeypatch, live_session,
                                                                 live_config):
    """The capture protocol against a real guest: `uname -a` names the guest's kernel, the
    output arrives raw, the temporary file is gone afterwards, and a non-zero exit is the
    command's — the one passthrough of its kind (design/cli.md §zcli_error)."""
    vm = _guest(live_config, monkeypatch)
    result, out = cli(monkeypatch, live_session, ["vm", "guest", "run", vm, "uname -a", "-y"])
    assert result.exit_code == OK, _said(result, out)
    assert out.startswith("Linux"), out[:200]

    data = payload(monkeypatch, live_session, ["vm", "guest", "run", vm, "hostname", "-y"])
    assert data["exit_code"] == 0 and data["output"].strip()
    assert data["shell"] == "/bin/sh" and not data["timed_out"]

    result, out = cli(monkeypatch, live_session, ["vm", "guest", "run", vm, "exit 3", "-y"])
    assert result.exit_code == 3, _said(result, out)

    # Both streams, in order, from a compound line — the case that came back empty on the
    # first live run, because the redirect bound to the last simple command alone.
    # `--json` still exits with the guest's code, so this is not `payload()`.
    result, out = cli(monkeypatch, live_session,
                      ["--json", "vm", "guest", "run", vm,
                       "echo to-stdout; echo to-stderr 1>&2; exit 4", "-y"])
    assert result.exit_code == 4, _said(result, out)
    data = json.loads(out)
    assert data["exit_code"] == 4
    assert data["output"] == "to-stdout\nto-stderr\n", data["output"]

    # Nothing left behind: the capture file is deleted whether or not the command failed.
    listed = payload(monkeypatch, live_session, ["vm", "guest", "files", "list", vm, "/tmp",
                                                 "--match", "^zcli-"])
    assert listed["entries"] == [], "a run left its capture file in the guest"


@e2e
def test_files_go_into_the_guest_and_come_back_out(monkeypatch, live_session, live_config,
                                                   tmp_path):
    """The file verbs on a directory this run makes under /tmp and removes again: mkdir
    twice (idempotent), upload, the refusal over itself, download, mv, rm — and the root and
    a full directory refused before anything is asked."""
    vm = _guest(live_config, monkeypatch)
    base = f"/tmp/{run_prefix()}"
    source = tmp_path / "note.txt"
    source.write_text("zcli-vsphere live test\n")

    try:
        for _ in range(2):
            result, out = cli(monkeypatch, live_session, ["vm", "guest", "files", "mkdir", vm, base])
            assert result.exit_code == OK, _said(result, out)
        assert "already there" in out.lower()

        result, out = cli(monkeypatch, live_session,
                          ["vm", "guest", "files", "upload", vm, str(source), base])
        assert result.exit_code == OK, _said(result, out)
        result, out = cli(monkeypatch, live_session,
                          ["vm", "guest", "files", "upload", vm, str(source), base])
        assert result.exit_code == USAGE, "an upload overwrote without --force"

        listed = payload(monkeypatch, live_session, ["vm", "guest", "files", "list", vm, base])
        assert [entry["name"] for entry in listed["entries"]] == ["note.txt"]
        assert listed["entries"][0]["size_bytes"] == source.stat().st_size
        assert listed["entries"][0]["owner"] == live_config["target"]["guest_user"]

        back = tmp_path / "back"
        back.mkdir()
        result, out = cli(monkeypatch, live_session,
                          ["vm", "guest", "files", "download", vm, f"{base}/note.txt", str(back)])
        assert result.exit_code == OK, _said(result, out)
        assert (back / "note.txt").read_bytes() == source.read_bytes()

        result, out = cli(monkeypatch, live_session,
                          ["vm", "guest", "files", "mv", vm, f"{base}/note.txt",
                           f"{base}/renamed.txt", "-y"])
        assert result.exit_code == OK, _said(result, out)

        # The guards, against the real thing: the root, and the directory while it is full.
        result, out = cli(monkeypatch, live_session, ["vm", "guest", "files", "rm", vm, "/", "-y"])
        assert result.exit_code == USAGE
        result, out = cli(monkeypatch, live_session, ["vm", "guest", "files", "rm", vm, base, "-y"])
        assert result.exit_code == USAGE, "a directory with a file in it was deleted"

        result, out = cli(monkeypatch, live_session,
                          ["vm", "guest", "files", "rm", vm, f"{base}/renamed.txt", "-y"])
        assert result.exit_code == OK, _said(result, out)
        result, out = cli(monkeypatch, live_session, ["vm", "guest", "files", "rm", vm, base, "-y"])
        assert result.exit_code == OK, _said(result, out)
        result, out = cli(monkeypatch, live_session, ["vm", "guest", "files", "list", vm, base])
        assert result.exit_code == 4, "the directory is still there"
    finally:
        # Best effort: whatever the assertions above left, the guest does not keep.
        from zcli_vsphere import guest, inventory

        row = inventory.resolve_one(live_session, vm, "vm")
        creds = guest.Credentials(live_config["target"]["guest_user"],
                                  live_config["target"]["guest_password"])
        for path in (f"{base}/note.txt", f"{base}/renamed.txt", base):
            # Teardown must not mask the real result.
            with contextlib.suppress(Exception):
                guest.remove(live_session, row["obj"], creds, guest.GuestPath.parse(path))


def test_a_wrong_guest_login_exits_3_and_a_kill_of_pid_one_is_refused_by_the_guest(
        monkeypatch, live_session, live_config):
    """Two refusals that are the guest's own, read through the fault table: a wrong
    password is `3` with the login command as the hint, and killing init is `5` — permission
    denied inside the guest — rather than a dead VM."""
    vm = _guest(live_config, monkeypatch)
    monkeypatch.setenv("ZCLI_VSPHERE_GUEST_PASSWORD", "not-the-password")
    result, out = cli(monkeypatch, live_session, ["vm", "guest", "ps", vm])
    assert result.exit_code == 3, _said(result, out)

    _guest(live_config, monkeypatch)
    result, out = cli(monkeypatch, live_session, ["vm", "guest", "kill", vm, "1", "-y"])
    assert result.exit_code == 5, _said(result, out)


def test_a_guest_login_is_saved_sealed_and_forgotten(monkeypatch, live_session, live_config,
                                                     tmp_path):
    """`vm guest login` tests the account against the real guest and saves it in a config of
    this test's own; the commands then run with no variable set; `logout` forgets it.

    The live tier connects under the operator's real config, and `config.save` refuses to
    write that one from under pytest — rightly. So the config directory is redirected here,
    for the two commands that write it."""
    monkeypatch.setenv("ZCLI_VSPHERE_CONFIG_DIR", str(tmp_path))
    vm = _guest(live_config, monkeypatch)
    result, out = cli(monkeypatch, live_session,
                      ["vm", "guest", "login", vm, "-U", live_config["target"]["guest_user"]])
    assert result.exit_code == OK, _said(result, out)

    monkeypatch.delenv("ZCLI_VSPHERE_GUEST_USER")
    monkeypatch.delenv("ZCLI_VSPHERE_GUEST_PASSWORD")
    result, out = cli(monkeypatch, live_session, ["vm", "guest", "ps", vm])
    assert result.exit_code == OK, "the saved login did not carry the command"
    result, out = cli(monkeypatch, live_session, ["vm", "guest", "login", "--list"])
    assert result.exit_code == OK and vm in out
    assert live_config["target"]["guest_password"] not in out

    result, out = cli(monkeypatch, live_session, ["vm", "guest", "logout", vm])
    assert result.exit_code == OK, _said(result, out)
    result, out = cli(monkeypatch, live_session, ["vm", "guest", "logout", vm])
    assert result.exit_code == 4
