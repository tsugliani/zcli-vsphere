"""Storage policies on a datastore listing.

The SPBM join is live — a recorded estate has no PBM endpoint — so what is unit-tested is
everything around it: the pure lookup, the column that appears only when there is a policy
to show, and the graceful nothing when the estate cannot answer. The join itself is covered
against the lab in tests/test_live_cli.py.
"""

from __future__ import annotations

import pytest

from zcli_vsphere import policies

pytestmark = pytest.mark.unit


def test_home_dir_is_the_object_uuid_folder():
    assert policies._home_dir("[vsanDatastore] 851e936a-56ba-43a0/vm.vmx") == "851e936a-56ba-43a0"
    # A VM at the datastore root (no folder) has no home directory to key on.
    assert policies._home_dir("[NFS-01] vm.vmx") == ""


def test_of_looks_a_row_up_by_path_then_name():
    import types

    entry = types.SimpleNamespace(
        path=types.SimpleNamespace(vsphere="[vsan] 851e/disk.vmdk"), name="disk.vmdk")
    # By the full datastore path (a folder shown by its UUID).
    assert policies.of({"[vsan] 851e/disk.vmdk": "Gold"}, entry) == "Gold"
    # By bare name (the same folder shown by its friendly symlink, a different path).
    assert policies.of({"disk.vmdk": "Silver"}, entry) == "Silver"
    # Nothing known, and an empty map, are both just no policy — never an error.
    assert policies.of({"other": "x"}, entry) == ""
    assert policies.of({}, entry) == ""


def test_the_column_appears_only_when_a_policy_is_known(monkeypatch):
    from tests.clirun import demo_session, invoke

    # The estate has no SPBM, so nothing is known: the listing is exactly what it was, with
    # no empty column of dashes bolted on.
    result, out = invoke(monkeypatch, ["datastore", "files", "list", "NFS-05"],
                         session=demo_session())
    assert result.exit_code == 0, out
    assert "POLICY" not in out


def test_a_known_policy_becomes_the_last_column(monkeypatch):
    from tests.clirun import demo_session, invoke

    # Stand in for the live join: every row carries a policy, so the column appears last.
    monkeypatch.setattr(policies, "for_datastore", lambda *a, **k: {"seen": "yes"})
    monkeypatch.setattr(policies, "of", lambda _map, _entry: "Lab-wedontcare-FTT=0")
    result, out = invoke(monkeypatch, ["datastore", "files", "list", "NFS-05"],
                         session=demo_session())
    assert result.exit_code == 0, out
    header = next(line for line in out.splitlines() if "NAME" in line and "MODIFIED" in line)
    assert header.rstrip().endswith("POLICY")
    assert "Lab-wedontcare-FTT=0" in out


def test_json_carries_the_policy_key(monkeypatch):
    import json

    from tests.clirun import demo_session, invoke

    monkeypatch.setattr(policies, "of", lambda _map, entry: "Gold" if entry.name.endswith(".iso") else "")
    result, out = invoke(monkeypatch, ["--json", "datastore", "files", "list", "NFS-05"],
                         session=demo_session())
    payload = json.loads(out)
    assert payload, out
    # Every row has the key — null where there is no policy, so a script can rely on it.
    assert all("storage_policy" in entry for entry in payload)
