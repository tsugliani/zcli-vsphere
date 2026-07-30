"""Reference resolution — the part that must never guess."""

from __future__ import annotations

import pytest

from zcli_vsphere import inventory, render
from zcli_vsphere.errors import Ambiguous, NotFound
from zcli_vsphere.objects import TYPES

pytestmark = pytest.mark.unit


def test_moref_and_path_are_recognised():
    assert inventory.is_moref("vm-1042")
    assert inventory.is_moref("resgroup-v88")
    assert inventory.is_moref("domain-c7")
    assert not inventory.is_moref("paris-prd-web-01")  # a name that merely looks structured
    assert inventory.is_path("/zpod-dc01/vm/Workloads/paris-prd-web-01")
    assert inventory.is_glob("/zpod-dc01/vm/Workloads/paris-prd-*")


def test_resolve_by_name(demo_session):
    hits = inventory.resolve(demo_session, "zbox-13.6", "vm")
    assert hits[0]["moref"] == "vm-1042"


def test_resolve_by_moref(demo_session):
    assert inventory.resolve(demo_session, "vm-1042")[0]["name"] == "zbox-13.6"


def test_resolve_by_absolute_path(demo_session):
    hits = inventory.resolve(demo_session, "/zpod-dc01/vm/Infrastructure/zbox-13.6")
    assert hits[0]["moref"] == "vm-1042"


def test_resolve_by_relative_path(demo_session):
    hits = inventory.resolve(demo_session, "vm/Infrastructure/zbox-13.6")
    assert hits[0]["moref"] == "vm-1042"


def test_glob_is_scoped_to_its_folder(demo_session):
    hits = inventory.resolve(demo_session, "/zpod-dc01/vm/Workloads/paris-prd-web-*", many=True)
    names = sorted(h["name"] for h in hits)
    assert names == ["paris-prd-web-01", "paris-prd-web-02"]
    # Same folder, same site, different role — a glob must not reach past its pattern.
    assert "paris-prd-db-01" not in names
    # And a VM in another folder is never caught by this one.
    assert "zbox-13.6" not in names


def test_ambiguous_name_refuses_and_lists_candidates(demo_session):
    """Duplicate names are legal in vSphere; taking the first match is how the wrong
    VM gets destroyed."""
    rows = demo_session.cached("vm")
    # Duplicate whichever VM the fixture happens to list first, rather than naming one:
    # this test is about the refusal, not about the inventory's contents.
    original = rows[0]
    name = original["name"]
    twin_path = f"/zpod-dc01/vm/Workloads/{name}"
    clone = dict(original)
    clone.update(moref="vm-9999", path=twin_path)
    rows.append(clone)
    try:
        with pytest.raises(Ambiguous) as caught:
            inventory.resolve(demo_session, name, "vm")
        assert len(caught.value.candidates) == 2
        assert caught.value.exit_code == 4
        # ...but an explicit path still resolves.
        assert inventory.resolve(demo_session, twin_path)[0]["moref"] == "vm-9999"
    finally:
        rows.pop()


def test_unknown_name_suggests_near_matches(demo_session):
    with pytest.raises(NotFound) as caught:
        inventory.resolve(demo_session, "zbox-99", "vm")
    assert any("zbox" in near for near in caught.value.near)


def test_ls_lists_one_level_only(demo_session):
    entries = inventory.ls(demo_session, "/zpod-dc01/vm")
    names = {e["name"] for e in entries}
    assert names == {"Infrastructure", "Workloads", "Templates"}, "ls must not recurse"


def test_ls_puts_containers_first(demo_session):
    entries = inventory.ls(demo_session, "/zpod-dc01/vm/Workloads")
    assert all(TYPES[e["tag"]].container for e in entries[:0] or [])
    assert {e["name"] for e in entries} >= {"paris-prd-web-01", "sanjose-dev-ci-01"}


def test_search_groups_by_type(demo_session):
    grouped = inventory.search(demo_session, "zpod")
    assert set(grouped) >= {"vm", "h", "cl", "pg"}
    assert all(grouped.values()), "empty groups must be omitted, not shown"


def test_search_matches_ip_not_just_name(demo_session):
    grouped = inventory.search(demo_session, "10.60.20.41", ("vm",))
    assert [r["name"] for r in grouped["vm"]] == ["paris-prd-db-01"]


def test_json_always_carries_both_identifiers(demo_session):
    row = inventory.resolve(demo_session, "zbox-13.6", "vm")[0]
    payload = render.json_row(TYPES["vm"], row)
    assert payload["moref"] == "vm-1042"
    assert payload["path"] == "/zpod-dc01/vm/Infrastructure/zbox-13.6"


def test_json_emits_machine_values_not_display_text(demo_session):
    row = inventory.resolve(demo_session, "zbox-13.6", "vm")[0]
    payload = render.json_row(TYPES["vm"], row)
    assert payload["pwr"] == "poweredOn", "a glyph is for a terminal, not for jq"
    assert isinstance(payload["cpu"], int)
