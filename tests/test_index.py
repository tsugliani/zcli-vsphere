"""The cross-environment index: what it holds, what it refuses to hold, and how it ages.

Ctrl+K searches the vCenter you are connected to. Finding an object in one of the other
three means either logging into all of them on every keystroke, or keeping a small index
of the part of an inventory that barely moves. This is the second one, and the tests are
mostly about the promises it makes: no secrets, no fetching behind your back, and an
answer that says how old it is.
"""

from __future__ import annotations

import json

import pytest

from zcli_vsphere import index as index_mod

pytestmark = pytest.mark.unit


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_CONFIG_DIR", str(tmp_path))
    return tmp_path


ROWS = [
    {"name": "web01", "path": "/dc/vm/prod/web01", "moref": "vm-1", "tag": "vm",
     "guest.ipAddress": "10.0.0.5", "guest.hostName": "web01.example.net"},
    {"name": "esxi11", "path": "/dc/host/cl/esxi11", "moref": "host-1", "tag": "h"},
    {"name": "NFS-01", "path": "/dc/datastore/NFS-01", "moref": "ds-1", "tag": "ds"},
]


def test_an_index_round_trips_and_knows_its_age(store):
    written = index_mod.save("lab", ROWS)
    assert written.age < 5
    assert written.age_text().endswith("ago")

    read = index_mod.load("lab")
    assert len(read.rows) == 3
    assert read.rows[0]["name"] == "web01"
    assert read.fresh(ttl=900)


def test_an_environment_with_no_index_is_a_miss_not_an_error(store):
    empty = index_mod.load("never-seen")
    assert empty.rows == [] and empty.written == 0
    assert not empty.fresh(ttl=10**6), "and it is never fresh, however generous the ttl"


def test_a_corrupt_index_is_a_miss_too(store):
    index_mod.save("lab", ROWS)
    index_mod.path_for("lab").write_text("{not json")

    assert index_mod.load("lab").rows == [], "a cache that cannot be read is a cache miss"


def test_the_index_matches_names_and_addresses_but_never_paths(store):
    """The rule the live search follows. Matching paths makes `vm` select every object in
    a datacenter that has a /vm folder — the query stops being about the objects."""
    saved = index_mod.save("lab", ROWS)

    assert [r["name"] for r in index_mod.search(saved, "web")] == ["web01"]
    assert [r["name"] for r in index_mod.search(saved, "10.0.0.5")] == ["web01"]
    assert [r["name"] for r in index_mod.search(saved, "example.net")] == ["web01"]
    assert index_mod.search(saved, "prod") == [], "which is a folder, not a name"
    assert [r["name"] for r in index_mod.search(saved, "01", tags=("ds",))] == ["NFS-01"]


def test_the_index_holds_nothing_that_is_not_already_on_screen(store):
    """Names, paths, morefs and the addresses a search matches. No credentials, no
    properties nobody asked for — it sits beside the config and can be read by anything
    that can read the config."""
    index_mod.save("lab", ROWS)
    raw = json.loads(index_mod.path_for("lab").read_text())

    allowed = set(index_mod.FIELDS) | set(index_mod.EXTRA)
    for row in raw["rows"]:
        assert set(row) <= allowed, row
    assert index_mod.path_for("lab").stat().st_mode & 0o777 == 0o600


def test_searching_everywhere_skips_the_environment_you_are_in(store, monkeypatch):
    """It is live, it is already cached in the session, and an operator looking at a
    screen expects what is on it to be true."""
    from zcli_vsphere.config import Config, Environment

    cfg = Config(environments={
        name: Environment(name=name, host=f"{name}.invalid", user="x", password="")
        for name in ("lab", "prod", "dr")
    })
    monkeypatch.setattr("zcli_vsphere.config.load", lambda: cfg)

    index_mod.save("lab", ROWS)
    index_mod.save("prod", [{"name": "web01", "path": "/p/web01", "moref": "vm-9", "tag": "vm"}])

    hits, unindexed = index_mod.everywhere("web01", exclude="lab")

    assert [h["_env"] for h in hits] == ["prod"], "lab is excluded, dr has no index"
    assert hits[0]["_age"].endswith("ago")
    # Never connected to on the quiet: an environment with no index is reported as one.
    assert unindexed == ["dr"]


def test_the_builder_keeps_only_the_fields_the_index_declares(store):
    """A VM row carries fifty properties. Storing them would make the index a copy of the
    inventory, which is the thing it exists to avoid."""
    from zcli_vsphere.demo import DemoSession

    rows = index_mod.build(DemoSession())

    assert rows, "the demo has an inventory to index"
    allowed = set(index_mod.FIELDS) | set(index_mod.EXTRA)
    assert all(set(row) <= allowed for row in rows)
    assert any(row["tag"] == "vm" for row in rows)
    assert all(row.get("name") for row in rows), "an object with no name is not findable"
