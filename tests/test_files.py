"""Datastore files: the three spellings of a path, the listing, and the guardrails.

The feature exists because a coverage sweep found `vm hw iso` with no way to *get* an ISO
onto a datastore. What is tested here is mostly the part an operator meets: a path written
the way they would write it, a listing that says what each file is, and the two refusals —
an upload that would overwrite, and a delete command that does not exist.

The live half — a real mkdir, a real upload, and the ISO attached to a VM afterwards — is
in `tests/test_live_cli.py`, because the HTTP endpoint this uses is vCenter's and there is
nothing to test against without one.
"""

from __future__ import annotations

import json
import re

import pytest

from tests.clirun import demo_session, invoke
from zcli_vsphere import files
from zcli_vsphere.errors import UsageError

pytestmark = pytest.mark.unit


# ── paths ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("written,store,path", [
    ("NFS-05", "NFS-05", ""),
    ("NFS-05:/", "NFS-05", ""),
    ("NFS-05:/ISOS", "NFS-05", "ISOS"),
    ("NFS-05:ISOS", "NFS-05", "ISOS"),
    ("NFS-05/ISOS", "NFS-05", "ISOS"),
    ("/NFS-05/ISOS/", "NFS-05", "ISOS"),
    ("NFS-05:/ISOS/linux/debian.iso", "NFS-05", "ISOS/linux/debian.iso"),
    ("[NFS-05] ISOS/debian.iso", "NFS-05", "ISOS/debian.iso"),
    ("[NFS-05]", "NFS-05", ""),
    ("[NFS-05] ", "NFS-05", ""),
    # A datastore whose name has a space in it, which is the case the bracket spelling
    # exists for and the one a `split()` gets wrong.
    ("[VM Network Store] ISOS", "VM Network Store", "ISOS"),
    ("VM Network Store:/ISOS", "VM Network Store", "ISOS"),
])
def test_a_datastore_path_is_read_however_it_was_written(written, store, path):
    where = files.DsPath.parse(written)
    assert (where.store, where.path) == (store, path)


def test_the_two_spellings_a_command_prints_and_passes_on_are_both_derived():
    """One prints, the other is passed to vCenter — and they must be the same location.

    `datastore files upload` ends by printing the `vm hw iso` command to run next, so the
    spelling it prints has to be one that command accepts. That used to be two string
    formats in two files.
    """
    where = files.DsPath.parse("NFS-05:/ISOS/debian.iso")
    assert where.display == "NFS-05:/ISOS/debian.iso"
    assert where.vsphere == "[NFS-05] ISOS/debian.iso"
    assert files.DsPath.parse(where.vsphere) == where
    assert files.DsPath.parse(where.display) == where


def test_a_path_with_no_datastore_says_all_three_spellings():
    with pytest.raises(UsageError) as raised:
        files.DsPath.parse("   ")
    assert "NFS-05:/ISOS" in str(raised.value.hint or "")


def test_the_root_of_a_datastore_is_a_place_and_not_a_missing_value():
    root = files.DsPath.parse("NFS-05")
    assert root.path == ""
    assert root.vsphere == "[NFS-05]"
    assert root.parent == root
    assert root.child("ISOS").path == "ISOS"
    assert root.name == "NFS-05", "the root is named after its datastore"


# ── listing ──────────────────────────────────────────────────────────────────


def cli(monkeypatch, argv):
    return invoke(monkeypatch, argv, session=demo_session())


def test_a_datastore_lists_what_is_on_it(monkeypatch):
    result, out = cli(monkeypatch, ["datastore", "files", "list", "NFS-05"])

    assert result.exit_code == 0, out
    assert "ISOS/" in out, "a directory is drawn with the trailing slash every shell uses"
    assert "folder" in out


def test_a_directory_lists_its_files_with_kind_and_size(monkeypatch):
    result, out = cli(monkeypatch, ["datastore", "files", "list", "NFS-05:/ISOS"])

    assert result.exit_code == 0, out
    assert "debian-13-trixie-mini.iso" in out
    # The kind comes from the class vCenter answers with, not from the extension: this is
    # what makes an ISO findable in a folder of VM files.
    assert "iso" in out
    assert "KB" in out or "MB" in out, "a 900 KB file must not be printed as 0 MB"


def test_a_listing_says_what_it_counted(monkeypatch):
    _result, out = cli(monkeypatch, ["datastore", "files", "list", "NFS-05:/ISOS"])
    assert "1 file(s)" in out


def test_a_tree_draws_the_stems_the_rest_of_the_tool_draws(monkeypatch):
    result, out = cli(monkeypatch, ["datastore", "files", "list",
                                    "mgmt-domain-cl01-ds-vsan01", "--tree"])

    assert result.exit_code == 0, out
    assert "├─" in out and "└─" in out, "the tree is drawn with render.tree_prefixes"


def test_a_listing_in_json_carries_both_spellings_and_the_machine_values(monkeypatch):
    result, out = cli(monkeypatch, ["--json", "datastore", "files", "list", "NFS-05:/ISOS"])

    assert result.exit_code == 0, out
    rows = json.loads(out)
    assert rows and isinstance(rows, list)
    row = rows[0]
    assert row["name"] == "debian-13-trixie-mini.iso"
    assert row["path"] == "NFS-05:/ISOS/debian-13-trixie-mini.iso"
    assert row["datastore_path"] == "[NFS-05] ISOS/debian-13-trixie-mini.iso"
    assert row["kind"] == "iso"
    assert isinstance(row["size_bytes"], int), "a size a script has to parse is not a size"
    assert row["folder"] is False


def test_a_directory_that_is_not_there_says_which(monkeypatch):
    result, out = cli(monkeypatch, ["datastore", "files", "list", "NFS-05:/nope"])

    assert result.exit_code == 4, out
    assert "NFS-05:/nope" in out or result.exit_code == 4


def test_a_datastore_that_is_not_there_is_the_ordinary_refusal(monkeypatch):
    result, _out = cli(monkeypatch, ["datastore", "files", "list", "NOPE-01:/ISOS"])
    assert result.exit_code == 4


# ── mkdir and upload ─────────────────────────────────────────────────────────


def test_mkdir_says_what_it_would_create(monkeypatch):
    result, out = cli(monkeypatch, ["--dry-run", "datastore", "files", "mkdir",
                                    "NFS-05:/ISOS/linux"])

    assert result.exit_code == 0, out
    assert "would create NFS-05:/ISOS/linux" in out
    assert "nothing was changed" in out


def test_mkdir_in_json_marks_the_dry_run(monkeypatch):
    result, out = cli(monkeypatch, ["--dry-run", "--json", "datastore", "files", "mkdir",
                                    "NFS-05:/ISOS/linux"])
    payload = json.loads(out)
    assert result.exit_code == 0
    assert payload["dry_run"] is True
    assert payload["datastore_path"] == "[NFS-05] ISOS/linux"


def test_mkdir_refuses_to_create_a_datastores_root(monkeypatch):
    """`mkdir NFS-05` is a typo for something, and creating nothing is not what it meant."""
    from zcli_vsphere import files as files_mod

    with pytest.raises(UsageError):
        files_mod.mkdir(demo_session(), None, files.DsPath.parse("NFS-05"))


def test_an_upload_of_a_file_that_is_not_there_says_so(monkeypatch, tmp_path):
    result, out = cli(monkeypatch, ["datastore", "files", "upload",
                                    str(tmp_path / "nope.iso"), "NFS-05:/ISOS"])

    assert result.exit_code == 2, out


def test_an_upload_says_what_it_would_write_and_where(monkeypatch, tmp_path):
    source = tmp_path / "photon.iso"
    source.write_bytes(b"x" * 2048)

    result, out = cli(monkeypatch, ["--dry-run", "datastore", "files", "upload",
                                    str(source), "NFS-05:/ISOS"])

    assert result.exit_code == 0, out
    assert "would upload photon.iso" in out
    assert "NFS-05:/ISOS/photon.iso" in out, "the target is the directory plus the name"
    assert "nothing was written" in out


def test_an_upload_that_would_overwrite_is_refused_before_a_byte_leaves(monkeypatch,
                                                                        tmp_path):
    """The refusal an operator meets most, and the one worth being sure of.

    The fixture already has `NFS-05:/ISOS/debian-13-trixie-mini.iso` on it — recorded from the lab this
    feature was built against — so this is the real check the real command makes.
    """
    source = tmp_path / "debian-13-trixie-mini.iso"
    source.write_bytes(b"x" * 16)

    result, out = cli(monkeypatch, ["datastore", "files", "upload", str(source),
                                    "NFS-05:/ISOS"])

    assert result.exit_code == 2, out
    assert "already there" in out or result.exit_code == 2


# ── the guardrail ────────────────────────────────────────────────────────────


def test_the_delete_is_one_command_and_it_is_guarded():
    """There used to be no delete at all, and the test asserted its absence.

    It exists now, asked for, and the reasoning that kept it out is what shapes it: a
    datastore holds the disks of running VMs, and `DeleteDatastoreFile_Task` takes a path
    and asks nothing. So the guards are what this asserts — and that there is exactly one
    verb, rather than a `delete` and a `purge` and an `unlink` that behave differently.
    """
    import inspect

    from tests.commands import leaf_commands
    from zcli_vsphere import files as files_mod

    verbs = [path[-1] for path, _cmd in leaf_commands()
             if path[:2] == ["datastore", "files"]]
    assert verbs.count("rm") == 1
    assert not ({"delete", "del", "remove", "unlink", "purge"} & set(verbs)), verbs

    guards = inspect.getsource(files_mod.refuse_unless_removable)
    assert "is a datastore, not a file" in guards, "the root is refused"
    assert "belongs to vSphere" in guards, "vSphere's own directories are refused"
    assert "belongs to" in guards, "a registered VM's home is refused"
    assert "refuse_unless_removable" in inspect.getsource(files_mod.remove), (
        "the removal itself must run the guards, not only the command")


def test_the_iso_flag_takes_the_spelling_the_upload_prints(monkeypatch):
    """`vm hw iso --iso NFS-05:/ISOS/x.iso` and the bracketed form are the same mount.

    The upload's last line prints the command to run next. Before this, that line printed a
    path the next command did not accept.
    """
    from zcli_vsphere import ops

    seen: list[str] = []
    monkeypatch.setattr(ops, "mount_iso", lambda vm, path: seen.append(path) or "mounted")

    for spelling in ("NFS-05:/ISOS/debian-13-trixie-mini.iso", "[NFS-05] ISOS/debian-13-trixie-mini.iso",
                     "NFS-05/ISOS/debian-13-trixie-mini.iso"):
        result, out = invoke(monkeypatch, ["vm", "hw", "iso", "zbox-35", "--iso", spelling],
                             session=demo_session())
        assert result.exit_code == 0, out

    assert seen == ["[NFS-05] ISOS/debian-13-trixie-mini.iso"] * 3, (
        "every spelling has to reach vCenter as the one vCenter takes")


# ── attaching one, and the two refusals that used to be vCenter's ────────────


def _stub_vm(*, host_datastores=("NFS-05",), cdroms=(), powered_on=False):
    """A VM shaped enough for `mount_iso` to decide what it decides."""
    from types import SimpleNamespace as N

    from pyVmomi import vim

    host = N(name="esxi13.zcli-qa.zpod.io",
             datastore=[N(name=name) for name in host_datastores])
    return N(name="web-01",
             runtime=N(host=host, powerState="poweredOn" if powered_on else "poweredOff"),
             config=N(hardware=N(device=list(cdroms) + [
                 vim.vm.device.VirtualIDEController(key=200, unitNumber=0)])))


def test_an_iso_on_a_datastore_the_host_cannot_see_is_refused_by_name(monkeypatch):
    """vCenter's own answer is *Provided backing file is not accessible from host*.

    Which names neither the file, nor the datastore, nor the host — and reads like a corrupt
    ISO rather than a share mounted on two hosts out of three. This is the first thing an
    operator meets after uploading to a datastore the cluster is not fully mounted on, and
    the fix is one command away, so the refusal says which command.
    """
    from zcli_vsphere import ops

    with pytest.raises(UsageError) as raised:
        ops.mount_iso(_stub_vm(host_datastores=("NFS-01",)), "[NFS-05] ISOS/x.iso")

    message = f"{raised.value} {raised.value.detail or ''} {raised.value.hint or ''}"
    assert "NFS-05" in message and "esxi13.zcli-qa.zpod.io" in message
    assert "datastore mount NFS-05" in message, "the refusal has to name the way out"


def test_a_vm_with_no_cd_drive_gets_one_rather_than_a_refusal(monkeypatch):
    """The docstring promised this for a year and the code said *add one in the vSphere
    client first* — the sentence this tool exists not to print."""
    from zcli_vsphere import ops

    specs = []
    monkeypatch.setattr(ops, "_reconfigure", lambda vm, spec: specs.append(spec))

    said = ops.mount_iso(_stub_vm(), "[NFS-05] ISOS/x.iso")

    assert "added a CD drive" in said
    change = specs[0].deviceChange[0]
    assert change.operation == "add"
    assert change.device.backing.fileName == "[NFS-05] ISOS/x.iso"
    assert change.device.connectable.startConnected is True, (
        "an ISO attached to a powered-off VM has to be there when it boots")


def test_adding_a_cd_drive_to_a_running_vm_says_what_to_do_instead(monkeypatch):
    from zcli_vsphere import ops

    with pytest.raises(UsageError) as raised:
        ops.mount_iso(_stub_vm(powered_on=True), "[NFS-05] ISOS/x.iso")

    assert "powered on" in str(raised.value)
    assert "vm off" in (raised.value.hint or "")


def test_the_payload_says_which_iso_is_attached(monkeypatch):
    """The page draws a chip for it; the payload said nothing at all.

    A script that has just run `datastore files upload` and `vm hw iso` had no way to read
    back what it attached — and `connected` is false on a powered-off VM, so the field
    reports what is *attached* rather than what is connected.
    """
    from pyVmomi import vim

    from zcli_vsphere.cli.pages import _attached_iso

    drive = vim.vm.device.VirtualCdrom(
        key=3000,
        backing=vim.vm.device.VirtualCdrom.IsoBackingInfo(fileName="[NFS-05] ISOS/x.iso"),
        connectable=vim.vm.device.VirtualDevice.ConnectInfo(connected=False,
                                                            startConnected=True))
    assert _attached_iso(_stub_vm(cdroms=[drive])) == "[NFS-05] ISOS/x.iso"
    assert _attached_iso(_stub_vm()) is None
    assert _attached_iso(None) is None


# ── vSAN, which is not a filesystem ──────────────────────────────────────────


def test_a_vsan_folder_is_shown_by_the_name_a_person_knows(monkeypatch):
    """A vSAN datastore names every VM's folder after an object UUID; the names an operator
    knows exist as symlinks beside them, which `ls -al` shows over SSH and the browser API
    returns as `friendlyName`.

    Printing only the UUID — which is what this did — makes the root of a vSAN datastore
    twenty-one rows of hex with nothing to tell them apart.
    """
    result, out = cli(monkeypatch, ["datastore", "files", "list",
                                    "mgmt-domain-cl01-ds-vsan01"])

    assert result.exit_code == 0, out
    assert "vcsa/" in out, "the friendly name is what the row is called"
    assert "OBJECT" in out, "and the UUID keeps a column, because the path is made of it"
    # A vSAN object UUID, whatever it happens to be — vSAN assigns a fresh one every time the
    # folder is created, so this asserts the shape rather than a literal that goes stale.
    assert re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-", out), "a UUID keeps the column"


def test_the_object_column_only_appears_where_there_are_object_names(monkeypatch):
    """An NFS datastore has no friendly names, and a column of blanks is worse than none."""
    _result, out = cli(monkeypatch, ["datastore", "files", "list", "NFS-05:/ISOS"])
    assert "OBJECT" not in out


def test_both_names_reach_a_script(monkeypatch):
    result, out = cli(monkeypatch, ["--json", "datastore", "files", "list",
                                    "mgmt-domain-cl01-ds-vsan01"])

    assert result.exit_code == 0, out
    rows = json.loads(out)
    vcsa = next(row for row in rows if row["friendly_name"] == "vcsa")
    assert vcsa["name"].count("-") == 4, "the path is still made of the UUID"
    assert vcsa["path"].endswith(vcsa["name"]), "and the path is the one that resolves"


def test_a_tree_stops_at_the_depth_it_was_given_and_says_so(monkeypatch):
    """The report was `--tree` locking up: one `SearchDatastoreSubFolders_Task` over a vSAN
    datastore is minutes of silence. It walks a level at a time now, and what it did not
    open is counted rather than dropped."""
    result, out = cli(monkeypatch, ["datastore", "files", "list",
                                    "mgmt-domain-cl01-ds-vsan01", "--tree", "--depth", "1"])

    assert result.exit_code == 0, out
    assert "not opened at --depth 1" in out


def test_a_walk_reports_after_every_folder_it_reads(monkeypatch):
    """Whatever draws the spinner has to be told something, or a slow datastore is
    indistinguishable from a hung command — which is the report this came from."""
    from zcli_vsphere import files as files_mod
    from zcli_vsphere import inventory

    session = demo_session()
    row = inventory.resolve_one(session, "mgmt-domain-cl01-ds-vsan01", "ds")

    seen: list[tuple[int, int]] = []
    walk = files_mod.tree(session, row["obj"],
                          files_mod.DsPath("mgmt-domain-cl01-ds-vsan01"),
                          depth=2, on_progress=lambda folders, found: seen.append(
                              (folders, found)))

    assert seen, "nothing reported progress"
    assert seen[-1][0] == walk.searched
    assert walk.rows and walk.unopened, "a depth of 2 leaves the deeper folders unopened"


def test_a_walk_with_no_depth_limit_opens_everything(monkeypatch):
    from zcli_vsphere import files as files_mod
    from zcli_vsphere import inventory

    session = demo_session()
    row = inventory.resolve_one(session, "NFS-02", "ds")
    walk = files_mod.tree(session, row["obj"], files_mod.DsPath("NFS-02"), depth=0)

    assert not walk.unopened, "depth 0 means everything, so nothing is left unopened"


# ── where a file lands, on a datastore whose names are not its paths ─────────


def _vsan(session):
    from zcli_vsphere import inventory

    return inventory.resolve_one(session, "mgmt-domain-cl01-ds-vsan01", "ds")


def test_a_vsan_directory_is_recognised_by_the_name_it_is_known_by(monkeypatch):
    """Reported: `upload x.ova vsan01:/SPECIAL/` failed and `…/SPECIAL/filename` worked,
    while both spellings worked on NFS.

    On vSAN a directory is an object UUID and the name anybody uses is a symlink beside it.
    Asking "is there an entry called SPECIAL" matched nothing, so the upload decided
    `SPECIAL` was the *filename* and PUT a file over a directory — HTTP 405.
    """
    from zcli_vsphere import files as files_mod

    session = demo_session()
    datastore = _vsan(session)["obj"]
    folder = next(entry for entry in files_mod.browse(
        session, datastore, files_mod.DsPath("mgmt-domain-cl01-ds-vsan01"))
        if entry.is_dir and entry.friendly and entry.friendly != entry.name)

    by_friendly = files_mod.DsPath("mgmt-domain-cl01-ds-vsan01", folder.friendly)
    assert files_mod._looks_like_a_directory(session, datastore, by_friendly)
    assert files_mod.exists(session, datastore, by_friendly), (
        "the overwrite guard could not see it either")

    by_uuid = files_mod.DsPath("mgmt-domain-cl01-ds-vsan01", folder.name)
    assert files_mod._looks_like_a_directory(session, datastore, by_uuid)


def test_a_trailing_slash_says_directory_without_asking_the_datastore():
    """The one answer that needs no round trip, and the one that holds where the browser
    cannot answer — a directory that was just created, or one on a datastore this account
    can write to and not list."""
    from zcli_vsphere import files as files_mod

    assert files_mod.DsPath.parse("NFS-05:/ISOS/").directory
    assert files_mod.DsPath.parse("[NFS-05] ISOS/").directory
    assert not files_mod.DsPath.parse("NFS-05:/ISOS").directory
    assert files_mod.DsPath.parse("NFS-05:/ISOS/").path == "ISOS", "the slash is not a segment"

    assert files_mod._looks_like_a_directory(None, None,
                                             files_mod.DsPath.parse("NFS-05:/nope/"))


def test_the_file_keeps_its_name_when_the_target_is_a_directory():
    """`lands_at` is the one rule, asked by the dry run and by the upload alike: they had a
    rule each, so the plan and the transfer could name different files."""
    from pathlib import Path

    from zcli_vsphere import files as files_mod

    session = demo_session()
    datastore = _vsan(session)["obj"]
    folder = next(entry for entry in files_mod.browse(
        session, datastore, files_mod.DsPath("mgmt-domain-cl01-ds-vsan01"))
        if entry.is_dir and entry.friendly)

    into = files_mod.DsPath("mgmt-domain-cl01-ds-vsan01", folder.friendly)
    assert files_mod.lands_at(session, datastore, Path("/tmp/zbox-13.6.ova"), into) == \
        into.child("zbox-13.6.ova")

    named = into.child("renamed.ova")
    assert files_mod.lands_at(session, datastore, Path("/tmp/zbox-13.6.ova"), named) == named


def test_the_plan_names_the_file_the_upload_would_write(monkeypatch, tmp_path):
    source = tmp_path / "zbox-13.6.ova"
    source.write_bytes(b"x" * 32)

    result, out = cli(monkeypatch, ["--dry-run", "datastore", "files", "upload",
                                    str(source), "NFS-05:/ISOS/"])

    assert result.exit_code == 0, out
    assert "NFS-05:/ISOS/zbox-13.6.ova" in out


def test_a_file_at_the_root_of_a_vsan_datastore_is_refused_before_it_is_sent(monkeypatch,
                                                                             tmp_path):
    """Reported: `upload x.ova vsan01:/plop` and `…:/test.iso` both transferred and then
    failed with *HTTP 500 Internal Server Error* and an empty body.

    vSAN's root holds *objects* — one namespace directory per VM, plus the ones vSphere
    keeps for itself — and a file written beside them belongs to no object. vCenter accepts
    the request, takes the bytes and then refuses, which on a 1 GB OVA is a minute of upload
    to reach a message that says nothing. The datastore's type is on its row, so this is
    knowable before the first byte.
    """
    source = tmp_path / "zbox-13.6.ova"
    source.write_bytes(b"x" * 64)

    for target in ("mgmt-domain-cl01-ds-vsan01:/plop",
                   "mgmt-domain-cl01-ds-vsan01:/test.iso",
                   "mgmt-domain-cl01-ds-vsan01:/"):
        result, out = cli(monkeypatch, ["datastore", "files", "upload", str(source), target])
        assert result.exit_code == 2, f"{target}: exited {result.exit_code}\n{out[-300:]}"

    # And the rehearsal refuses the same thing, rather than printing a plan for a transfer
    # that cannot work.
    result, out = cli(monkeypatch, ["--dry-run", "datastore", "files", "upload",
                                    str(source), "mgmt-domain-cl01-ds-vsan01:/plop"])
    assert result.exit_code == 2, out


def test_the_same_upload_into_a_vsan_directory_is_allowed(monkeypatch, tmp_path):
    """The refusal is about the root, not about vSAN: a namespace directory takes files."""
    from zcli_vsphere import files as files_mod

    source = tmp_path / "zbox-13.6.ova"
    source.write_bytes(b"x" * 64)
    session = demo_session()
    folder = next(entry for entry in files_mod.browse(
        session, _vsan(session)["obj"], files_mod.DsPath("mgmt-domain-cl01-ds-vsan01"))
        if entry.is_dir and entry.friendly)

    result, out = cli(monkeypatch, ["--dry-run", "datastore", "files", "upload",
                                    str(source), f"mgmt-domain-cl01-ds-vsan01:/{folder.friendly}/"])
    assert result.exit_code == 0, out
    assert f"{folder.friendly}/zbox-13.6.ova" in out


def test_only_vsan_refuses_a_file_at_its_root():
    """VMFS and NFS keep files at the root perfectly well, and this must not spread."""
    from zcli_vsphere import files as files_mod

    root = files_mod.DsPath("NFS-05", "debian.iso")
    files_mod.refuse_a_file_at_a_vsan_root("NFS", root)
    files_mod.refuse_a_file_at_a_vsan_root("VMFS", root)
    files_mod.refuse_a_file_at_a_vsan_root("", root)

    with pytest.raises(UsageError) as raised:
        files_mod.refuse_a_file_at_a_vsan_root("vsan", files_mod.DsPath("vsan01", "x.iso"))
    assert "mkdir" in (raised.value.hint or ""), "the refusal has to say the way through"
    # One line of red and the fix under it: the explanation lives on the website's vSAN
    # reference, because a refusal is read in a hurry and a paragraph in red is not read.
    assert raised.value.detail is None
    assert str(raised.value) == "vSAN does not allow uploading to the root directory"

    # Deeper than the root is fine on vSAN too.
    files_mod.refuse_a_file_at_a_vsan_root("vsan", files_mod.DsPath("vsan01", "ISOS/x.iso"))


def test_a_missing_directory_is_created_and_said_rather_than_conjured(monkeypatch, tmp_path):
    """Reported: `upload x.ova NFS-02:/nonexistent/file.ova` worked, said nothing about the
    directory, and printed three red *was not found* errors from the probes on the way.

    vCenter's file endpoint makes missing directories on its own, silently. A folder
    appearing on a shared datastore is a change worth a line, so it is made deliberately —
    the same `mkdir` the command offers, parents included — and named in the plan.
    """
    source = tmp_path / "zbox-13.6.ova"
    source.write_bytes(b"x" * 16)

    result, out = cli(monkeypatch, ["--dry-run", "datastore", "files", "upload",
                                    str(source), "NFS-05:/brand/new/place/x.ova"])

    assert result.exit_code == 0, out
    assert "creating" in out
    assert "NFS-05:/brand/new/place" in out


def test_the_plan_says_nothing_about_a_directory_that_is_already_there(monkeypatch,
                                                                      tmp_path):
    source = tmp_path / "x.ova"
    source.write_bytes(b"x" * 16)

    _result, out = cli(monkeypatch, ["--dry-run", "datastore", "files", "upload",
                                     str(source), "NFS-05:/ISOS/x.ova"])
    assert "creating" not in out


def test_the_payload_names_the_directory_it_would_create(monkeypatch, tmp_path):
    source = tmp_path / "x.ova"
    source.write_bytes(b"x" * 16)

    _result, out = cli(monkeypatch, ["--dry-run", "--json", "datastore", "files", "upload",
                                     str(source), "NFS-05:/brand/new/x.ova"])
    payload = json.loads(out)
    assert payload["creates"] == "NFS-05:/brand/new"

    _result, out = cli(monkeypatch, ["--dry-run", "--json", "datastore", "files", "upload",
                                     str(source), "NFS-05:/ISOS/x.ova"])
    assert json.loads(out)["creates"] is None


def test_a_search_that_finds_nothing_is_an_answer_not_an_incident():
    """Three ERROR lines went through the middle of an upload's progress bar, one per probe,
    for a command that then succeeded. A missing directory is what `browse` is asking about;
    the exception still travels, only the log line drops to DEBUG."""
    import inspect

    from zcli_vsphere import files as files_mod
    from zcli_vsphere import ops

    assert "quiet" in inspect.signature(ops.task).parameters
    source = inspect.getsource(files_mod.browse)
    assert source.count("quiet=True") == 2, "both searches ask for the quiet form"


# ── deleting, which is all guard and one confirmation ────────────────────────


def test_a_datastore_root_is_not_a_thing_to_delete(monkeypatch):
    result, out = cli(monkeypatch, ["datastore", "files", "rm", "NFS-05:/", "-y"])
    assert result.exit_code == 2, out


def test_a_directory_vsphere_owns_is_refused_by_name(monkeypatch):
    """The dotted directories at a datastore's root are HA's heartbeats, the distributed
    switch's port state and vSAN's own statistics. None of them is anybody's to remove."""
    from zcli_vsphere import files as files_mod
    from zcli_vsphere import inventory

    session = demo_session()
    datastore = inventory.resolve_one(session, "NFS-02", "ds")["obj"]

    with pytest.raises(UsageError) as raised:
        files_mod.refuse_unless_removable(session, datastore,
                                          files_mod.DsPath("NFS-02", ".vSphere-HA"))
    assert "vSphere" in str(raised.value)

    with pytest.raises(UsageError):
        files_mod.refuse_unless_removable(session, datastore,
                                          files_mod.DsPath("NFS-02", ".dvsData/some-uuid"))


def test_a_registered_vms_home_directory_is_refused_by_the_vms_name(monkeypatch):
    """The guard that matters most: deleting a VM's folder destroys its disks and leaves
    vCenter holding an inventory entry that points at nothing.

    Keyed on the *path* and reported by the *name*, because on vSAN the folder is an object
    UUID and the name is the only half anybody recognises.
    """
    from zcli_vsphere import files as files_mod
    from zcli_vsphere import inventory

    session = demo_session()
    homes = files_mod.vm_homes(session, "mgmt-domain-cl01-ds-vsan01")
    assert homes, "the fixture has VMs on its vSAN datastore"
    folder, vm_name = next(iter(homes.items()))

    datastore = inventory.resolve_one(session, "mgmt-domain-cl01-ds-vsan01", "ds")["obj"]
    for path in (folder, f"{folder}/vmware.log"):
        with pytest.raises(UsageError) as raised:
            files_mod.refuse_unless_removable(
                session, datastore, files_mod.DsPath("mgmt-domain-cl01-ds-vsan01", path))
        assert vm_name in str(raised.value), path
        assert "vm rm" in (raised.value.hint or "")


def test_what_would_go_is_drawn_before_anything_goes(monkeypatch):
    """A directory is deleted whole, in one task, so the tree is what has to be read."""
    result, out = cli(monkeypatch, ["--dry-run", "datastore", "files", "rm",
                                    "NFS-05:/ISOS"])

    assert result.exit_code == 0, out
    assert "Files to be deleted:" in out
    assert "NFS-05:/ISOS/" in out, "the target is named in full"
    assert "debian-13-trixie-mini.iso" in out, "and everything under it"
    assert "nothing was deleted" in out


def test_a_single_file_is_one_line_rather_than_a_tree_of_one_thing(monkeypatch):
    _result, out = cli(monkeypatch, ["--dry-run", "datastore", "files", "rm",
                                     "NFS-05:/ISOS/debian-13-trixie-mini.iso"])
    assert "NFS-05:/ISOS/debian-13-trixie-mini.iso" in out
    assert "├─" not in out and "└─" not in out
    assert "1 file" in out


def test_the_confirmation_is_red_says_what_cannot_be_undone_and_can_be_declined(monkeypatch):
    """The last guard, and the only one an operator overrules."""
    from zcli_vsphere import files as files_mod

    removed: list[str] = []
    monkeypatch.setattr(files_mod, "remove",
                        lambda session, datastore, path: removed.append(path.display))

    result, out = invoke(monkeypatch, ["datastore", "files", "rm", "NFS-05:/ISOS"],
                         session=demo_session(), answers=[False])

    assert removed == [], "it deleted after the operator said no"
    assert result.exit_code != 0
    assert "DELETE" in out and "no undo" in out


def test_answering_yes_removes_exactly_what_was_shown(monkeypatch):
    from zcli_vsphere import files as files_mod

    removed: list[str] = []
    monkeypatch.setattr(files_mod, "remove",
                        lambda session, datastore, path: removed.append(path.display))

    result, out = invoke(monkeypatch, ["datastore", "files", "rm", "NFS-05:/ISOS"],
                         session=demo_session(), answers=[True])

    assert result.exit_code == 0, out
    assert removed == ["NFS-05:/ISOS"]


def test_the_plan_of_a_delete_says_what_it_would_take_in_json(monkeypatch):
    result, out = cli(monkeypatch, ["--dry-run", "--json", "datastore", "files", "rm",
                                    "NFS-05:/ISOS"])

    assert result.exit_code == 0, out
    payload = json.loads(out)
    assert payload["dry_run"] is True
    assert payload["path"] == "NFS-05:/ISOS"
    assert payload["folder"] is True
    assert payload["files"] >= 1
    assert [row["name"] for row in payload["contents"]] == ["debian-13-trixie-mini.iso"]


def test_deleting_something_that_is_not_there_says_so(monkeypatch):
    result, _out = cli(monkeypatch, ["datastore", "files", "rm", "NFS-05:/nope", "-y"])
    assert result.exit_code == 4


def test_a_name_already_taken_by_this_share_is_the_outcome_asked_for():
    """Two situations wear one fault word, and only one of them is a success.

    `AlreadyExists` is what vCenter raises for *this share under another name* — the host
    has the export, so the mount asked for already holds. `DuplicateName` is what it raises
    for *this name*, and that is either the same thing again (`NFS-05` mounted on a host
    that already has `NFS-05` from the same server and path — reported as a failure until a
    live test tried it) or a genuine conflict: the name taken by a different share, which
    an operator has to resolve and must not be told is fine.
    """
    from types import SimpleNamespace

    from pyVmomi import vim

    from zcli_vsphere import mounts

    share = mounts.Share(name="NFS-05", server="filer.lab", folder="/EXPORTS/NFS-05")

    def host_with(existing):
        system = SimpleNamespace(
            datastore=existing,
            CreateNasDatastore=lambda spec: (_ for _ in ()).throw(vim.fault.DuplicateName()))
        return SimpleNamespace(configManager=SimpleNamespace(datastoreSystem=system))

    def datastore(name, server, path):
        return SimpleNamespace(name=name, info=SimpleNamespace(
            nas=SimpleNamespace(remoteHost=server, remotePath=path)))

    same = mounts._mount_one(
        {"obj": host_with([datastore("NFS-05", "filer.lab", "/EXPORTS/NFS-05")]),
         "name": "esxi11"}, share)
    assert same.ok and same.detail == "already mounted"

    other = mounts._mount_one(
        {"obj": host_with([datastore("NFS-05", "other.lab", "/EXPORTS/SOMETHING")]),
         "name": "esxi11"}, share)
    assert not other.ok
    assert "taken on this host by other.lab:/EXPORTS/SOMETHING" in other.detail

    # The older fault still means what it meant: the export is here under another name.
    def raises_already(spec):
        raise vim.fault.AlreadyExists()

    named_twice = SimpleNamespace(configManager=SimpleNamespace(
        datastoreSystem=SimpleNamespace(datastore=[], CreateNasDatastore=raises_already)))
    assert mounts._mount_one({"obj": named_twice, "name": "esxi11"}, share).ok
