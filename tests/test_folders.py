"""Inventory folders: the listing, the create, and the two things `rm` refuses.

The command exists because the tool created folders it could not remove — `vm deploy` and
`template sync` both make one when the path they are given does not exist — and a lab
collected twenty of them. So the tests worth having are the refusals: a folder with
anything in it, and the four folders vCenter owns.

The live half is in `tests/test_live_cli.py`, on a folder that run creates.
"""

from __future__ import annotations

import json

import pytest

from tests.clirun import demo_session, invoke
from zcli_vsphere import folders, inventory
from zcli_vsphere.errors import UsageError

pytestmark = pytest.mark.unit


def cli(monkeypatch, argv, **kwargs):
    return invoke(monkeypatch, argv, session=demo_session(), **kwargs)


def _row(session, path: str) -> dict:
    return inventory.resolve_one(session, path, "f")


# ── what a folder is, and what is in it ──────────────────────────────────────


def test_the_four_folders_a_datacenter_owns_are_recognised():
    """They are ordinary `vim.Folder` objects with ordinary morefs, and removing one is not
    something an operator can mean. Matched on the path shape rather than on the name: a
    folder somebody *called* `vm` three levels down is an ordinary folder."""
    assert folders.is_a_root({"path": "/mgmt-domain-dc01/vm"})
    assert folders.is_a_root({"path": "/mgmt-domain-dc01/host"})
    assert folders.is_a_root({"path": "/mgmt-domain-dc01/datastore"})
    assert folders.is_a_root({"path": "/mgmt-domain-dc01/network"})
    assert folders.is_a_root({"path": "/mgmt-domain-dc01"}), "a datacenter is not a folder"
    assert folders.is_a_root({"path": "/"}), "nor is the root"

    assert not folders.is_a_root({"path": "/mgmt-domain-dc01/vm/zcli-templates"})
    assert not folders.is_a_root({"path": "/mgmt-domain-dc01/vm/lab/vm"}), (
        "a folder called `vm` inside another folder is an ordinary folder")


def test_a_folders_kind_is_which_tree_it_lives_in():
    assert folders.kind_of({"path": "/dc/vm/lab"}) == "vm"
    assert folders.kind_of({"path": "/dc/network/edge"}) == "network"
    assert folders.kind_of({"path": "/dc"}) == "?"


def test_what_a_folder_holds_is_counted_by_type():
    session = demo_session()
    found = folders.contents(session, _row(session, "/mgmt-domain-dc01/vm/zcli-templates"))

    assert found.total > 0
    described = found.describe()
    assert any(word in described for word in ("template", "virtual machine", "folder")), (
        f"the refusal has to say what it found, and it said {described!r}")


# ── listing ──────────────────────────────────────────────────────────────────


def test_the_listing_shows_the_vm_tree_by_default(monkeypatch):
    result, out = cli(monkeypatch, ["folder", "list"])

    assert result.exit_code == 0, out
    assert "zcli-templates" in out
    assert "CHILDREN" in out
    assert "/mgmt-domain-dc01/network" not in out, (
        "the network tree's own folder is not a folder anybody organises")


def test_the_listing_can_be_scoped_to_a_path(monkeypatch):
    result, out = cli(monkeypatch, ["folder", "list", "/mgmt-domain-dc01/network"])
    assert result.exit_code == 0, out


def test_the_listing_answers_in_json_with_the_identifiers(monkeypatch):
    result, out = cli(monkeypatch, ["--json", "folder", "list"])

    assert result.exit_code == 0, out
    rows = json.loads(out)
    assert rows and {"name", "path", "moref"} <= set(rows[0])


# ── create ───────────────────────────────────────────────────────────────────


def test_create_says_what_it_would_make(monkeypatch):
    result, out = cli(monkeypatch, ["--dry-run", "folder", "create",
                                    "/mgmt-domain-dc01/vm/lab/2026"])

    assert result.exit_code == 0, out
    assert "would create /mgmt-domain-dc01/vm/lab/2026" in out
    assert "nothing was changed" in out


def test_create_refuses_a_path_above_the_folders_a_datacenter_holds():
    session = demo_session()
    with pytest.raises(UsageError) as raised:
        folders.create(session, "/mgmt-domain-dc01/vm")
    assert "already exist" in (raised.value.hint or "")

    with pytest.raises(UsageError):
        folders.create(session, "lab")     # not a path at all


# ── rm, which is all guard ───────────────────────────────────────────────────


def test_rm_refuses_a_folder_with_anything_in_it(monkeypatch):
    """The refusal that matters. vCenter's own `Destroy_Task` on a folder takes everything
    underneath it — VMs, disks, templates — and asks nothing, so this command never calls
    it on a folder that holds something."""
    result, out = cli(monkeypatch, ["folder", "rm", "/mgmt-domain-dc01/vm/zcli-templates"],
                      answers=[True])

    assert result.exit_code == 2, out
    session = demo_session()
    with pytest.raises(UsageError) as raised:
        folders.refuse_unless_removable(session,
                                        _row(session, "/mgmt-domain-dc01/vm/zcli-templates"))
    message = f"{raised.value} {raised.value.detail or ''} {raised.value.hint or ''}"
    assert "not empty" in message
    assert "vm rm" in message, "the refusal has to say what to do about it"


def test_rm_refuses_one_of_vcenters_own_folders(monkeypatch):
    result, out = cli(monkeypatch, ["folder", "rm", "/mgmt-domain-dc01/vm"], answers=[True])
    assert result.exit_code == 2, out


def test_rm_asks_before_removing_and_stops_when_the_answer_is_no(monkeypatch):
    """An empty folder in the fixture, declined. The confirmation is the last guard and the
    only one an operator can overrule."""
    from zcli_vsphere import folders as folders_mod

    session = demo_session()
    empty = next(row for row in folders.under(session)
                 if not (row.get("childEntity") or []))

    removed = []
    monkeypatch.setattr(folders_mod, "destroy",
                        lambda s, row: removed.append(row["name"]))

    result, out = cli(monkeypatch, ["folder", "rm", empty["path"]], answers=[False])

    assert removed == [], "it removed a folder after the operator said no"
    assert result.exit_code != 0
    assert "cancel" in out.lower() or result.exit_code != 0


def test_rm_says_what_it_would_remove(monkeypatch):
    session = demo_session()
    empty = next(row for row in folders.under(session)
                 if not (row.get("childEntity") or []))

    result, out = cli(monkeypatch, ["--dry-run", "folder", "rm", empty["path"]])

    assert result.exit_code == 0, out
    assert "would remove 1 folder" in out
    assert empty["path"] in out
    assert "nothing was changed" in out


def test_a_glob_that_catches_something_not_empty_refuses_the_whole_run(monkeypatch):
    """Every match is checked before anything is asked of vCenter, so a glob that caught one
    full folder does not remove the empty ones first and then stop half way."""
    result, out = cli(monkeypatch, ["--dry-run", "folder", "rm",
                                    "/mgmt-domain-dc01/vm/*"])
    assert result.exit_code == 2, out


def test_there_is_no_recursive_or_forcing_flag_on_folder_rm():
    """Asked for and asserted: the way to empty a folder is to move or remove what is in it,
    one decision per object. A flag that does all of them at once is the command this
    deliberately is not."""
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    command = typer.main.get_command(cli_app).commands["folder"].commands["rm"]
    flags = {opt for param in command.params for opt in param.opts}
    assert not flags & {"--force", "-f", "--recursive", "-r", "--all"}, flags
