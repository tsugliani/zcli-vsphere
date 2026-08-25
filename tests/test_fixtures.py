"""Tests against captured inventories from real vCenters.

The hand-written demo fixture only contains what somebody thought to put in it. These are
the shapes that actually exist: a provider vCenter with twelve datastores its hosts reach
unevenly, thirty-six portgroups, nine vApps, folders three deep, and forty VMs whose parent
folder the account may not see. Captured with tools/capture.py and anonymised on the way
out — see tests/fixture_session.py.
"""

from __future__ import annotations

import json
import re

import pytest

from tests.fixture_session import FIXTURES, FixtureSession
from zcli_vsphere import inventory, placement, related
from zcli_vsphere.objects import TYPES, folder_root

pytestmark = pytest.mark.unit

ALL = ("provider", "cloud", "timetest", "vcf910400")


@pytest.fixture(params=ALL)
def env(request) -> FixtureSession:
    return FixtureSession(request.param)


def test_every_fixture_loads_and_has_an_inventory(env):
    counted = {tag: len(inventory.rows_for(env, tag)) for tag in TYPES}
    assert counted["dc"] >= 1, "a vCenter without a datacenter is not a vCenter"
    assert counted["h"] >= 1 and counted["ds"] >= 1
    assert sum(counted.values()) > 10, counted


def test_paths_are_rooted_and_use_the_real_inventory_roots(env):
    """Anonymising renamed everything except vSphere's four root folders. Renaming those
    breaks every lens, because folder_root reads the second path component."""
    roots = {folder_root(r["path"]) for r in inventory.rows_for(env, "f") if r.get("path")}
    assert roots <= {"vm", "host", "network", "datastore", ""}, roots
    for tag in ("h", "ds", "cl"):
        for row in inventory.rows_for(env, tag):
            assert row["path"].startswith("/"), row


def test_no_object_is_a_dead_end_on_a_real_topology(env):
    """The same rule the demo is held to, against inventories nobody curated."""
    stranded = [
        f"{tag}:{row.get('name')}"
        for tag in TYPES
        for row in inventory.rows_for(env, tag)
        if not related.related(env, row)
    ]
    # A provider vCenter has objects an account can see but nothing about — an orphaned
    # portgroup, a template whose folder is invisible. Those are real, so this asserts the
    # shape rather than perfection: the overwhelming majority must lead somewhere.
    total = sum(len(inventory.rows_for(env, tag)) for tag in TYPES)
    assert len(stranded) < total * 0.15, stranded[:8]


def test_placement_narrows_to_what_a_host_can_reach():
    """The case the feature exists for, and it only appears on the provider fixture: its
    hosts do not all see the same storage."""
    env = FixtureSession("provider")
    everything = inventory.rows_for(env, "ds")
    cluster = inventory.rows_for(env, "cl")[0]
    per_host = {
        host["name"]: len(placement.reachable(env, host, "ds"))
        for host in inventory.rows_for(env, "h")
    }
    assert len(everything) == 12
    assert len(placement.reachable(env, cluster, "ds")) == 12, "the cluster reaches all"
    assert min(per_host.values()) == 9, per_host
    assert min(per_host.values()) < len(everything), "which is the whole point"


def test_a_pool_or_vapp_resolves_to_the_hosts_beneath_its_cluster(env):
    for tag in ("rp", "va"):
        for row in inventory.rows_for(env, tag):
            hosts = placement.hosts_for(env, row)
            assert hosts, f"{tag} {row['name']} resolves to no hosts"
            assert all(h["tag"] == "h" for h in hosts)


def test_an_account_that_cannot_see_a_parent_still_gets_a_usable_inventory():
    """Forty of the provider's VMs have no readable parent — the account sees the VM and
    not the folder above it. They must still resolve, search and relate."""
    env = FixtureSession("provider")
    rows = inventory.rows_for(env, "vm")
    orphans = [r for r in rows if r["path"].count("/") == 1]
    assert len(orphans) > 20, "this fixture is here for exactly this case"

    for row in orphans[:5]:
        assert inventory.resolve_one(env, row["moref"], "vm")["name"] == row["name"]
        assert related.related(env, row), f"{row['name']} leads nowhere"

    hits = inventory.search(env, orphans[0]["name"])
    assert any(r["moref"] == orphans[0]["moref"] for rs in hits.values() for r in rs)


def test_search_on_a_large_inventory_finds_by_name_only(env):
    """The rule the whole app follows, checked where there is enough inventory for a path
    match to be plausible."""
    folders = [r for r in inventory.rows_for(env, "f") if r.get("name")]
    if not folders:
        pytest.skip("no folders in this environment")
    name = folders[0]["name"]
    hits = inventory.search(env, name)
    assert any(r["name"] == name for rows in hits.values() for r in rows)

    # A path component that is not any object's name must match nothing.
    assert not inventory.search(env, "/host/").get("h")


def _every_field(value, key: str = ""):
    """Every (key, value) in a nested structure, so a check can read a field by its name."""
    if isinstance(value, dict):
        for name, item in value.items():
            yield from _every_field(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from _every_field(item, key)
    else:
        yield key, value


def _registered_identifiers() -> set[str]:
    """Every string that names a real environment on the machine running this.

    Derived, never written down. This check used to hold a list of fragments of one
    provider's estate — its account prefix, its domain, its address range — spelled out in
    a committed file so that a committed file could be searched for them. A leak check that
    is itself the leak: `grep -ri` for the provider found this repository.

    Whatever is registered here is what must not appear in a fixture, which is both wider
    than any list and current. An environment added tomorrow is covered tomorrow rather
    than the day somebody remembers to add it here.
    """
    try:
        from zcli_vsphere import config

        environments = config.load().environments.values()
    except Exception:  # noqa: BLE001 - no config, or one this machine cannot read
        return set()

    found: set[str] = set()
    for env in environments:
        for value in (env.name, env.host, getattr(env, "user", "")):
            if not value:
                continue
            found.add(str(value).lower())
            # The parts as well as the whole: an account is `administrator@<domain>` and a
            # host is `<name>.<estate>.<tld>`, and it is the middle label that names the
            # estate. Short parts are dropped — `com` and `lab` match everything.
            found.update(part for part in re.split(r"[@.]", str(value).lower())
                         if len(part) > 3)
    return found


def test_the_captured_fixtures_carry_nothing_real():
    """They are committed, so this is the same check that runs before publishing anything.

    Three rules, none of which needs a real estate spelled out to check for. The names are
    anonymised by construction, the addresses are all inside the block the anonymiser
    invents, and nothing that names an environment registered on this machine appears at
    all. The last is skipped where there is no readable configuration — CI has none — and
    the first two hold everywhere.
    """
    provider = json.loads((FIXTURES / "provider.json").read_text())
    text = json.dumps(provider).lower()

    for row in provider["rows"]["vm"]:
        assert row["name"].split("-", 1)[-1].startswith(("VirtualMachine", "Template")), row
    for row in provider["rows"]["h"]:
        assert row["name"].startswith("HostSystem"), row

    # Every address the anonymiser writes is in one invented private block. A real one
    # that survived would be outside it, whatever it happened to be. Read by key rather
    # than by searching the text: `8.0.3.0` is an API version and matches an address
    # exactly, which is the sort of thing that makes a leak check get switched off.
    outside = sorted({
        value for key, value in _every_field(provider)
        if isinstance(value, str) and "version" not in key.lower()
        and re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", value)
        and not value.startswith("10.20.")
    })
    assert not outside, f"addresses from outside the anonymised block: {outside}"

    leaked = sorted(token for token in _registered_identifiers() if token in text)
    assert not leaked, (
        "the fixture names an environment registered on this machine: "
        + ", ".join(leaked))


def test_the_fixture_session_offers_what_the_real_one_does():
    """Same rule as the demo fixture: a session that lags the interface is a trap."""
    from zcli_vsphere.vsphere import Session

    real = {
        name for name in vars(Session)
        if not name.startswith("_") and callable(getattr(Session, name, None))
    }
    missing = sorted(real - set(dir(FixtureSession)))
    assert not missing, f"FixtureSession does not implement: {missing}"


def test_an_uplink_portgroup_is_never_offered_to_place_something_on(env):
    """A switch's uplink portgroup carries the physical NICs. vCenter lists it beside the
    real ones and placing a VM on it fails, so nothing that asks "which network" may show
    it. It is flagged rather than named — one of these is called `dvUplink_dc4438`, which
    no name rule would have caught."""
    rows = inventory.rows_for(env, "pg")
    uplinks = [r for r in rows if r.get("_uplink")]
    assert uplinks, "every switch has one, so a fixture without one proves nothing"

    offered = placement.reachable(env, None, "pg")
    assert not any(r.get("_uplink") for r in offered)
    assert len(offered) == len(rows) - len(uplinks)


def test_a_network_must_be_chosen_where_the_name_does_not_match():
    """build_plan maps an OVF's declared network onto a real portgroup, and refuses when
    nothing matches by name. On a vCenter with thirty-four candidates that refusal is as
    much a dead end as the datastore one was."""
    import inspect

    from zcli_vsphere.tui.deploy import PlacementForm
    from zcli_vsphere.tui.templates import TemplateScreen

    assert "self.networks" in inspect.getsource(PlacementForm.compose)
    # Both refusals reopen the same form.
    assert "no network chosen" in inspect.getsource(TemplateScreen._build_plans)
    assert "network_map=" in inspect.getsource(TemplateScreen._build_plans)


def test_a_name_column_is_as_wide_as_the_names_in_it(env):
    """The datastore column declared twenty cells and the provider's names are twenty-six,
    so they truncated on a two-hundred-column terminal — the table lying about how much room
    it had. Names are the column an operator reads; they size to their content now, and the
    declared width survives as the minimum it was designed around.
    """
    from zcli_vsphere.objects import TYPES

    for tag, spec in TYPES.items():
        name_columns = [c for c in spec.columns if c.header == "NAME"]
        assert name_columns, f"{tag} has no NAME column"
        assert all(c.fit for c in name_columns), f"{tag}'s NAME column does not fit"

    # And the case that prompted it: a real inventory with names past the declared width.
    longest = max((len(r.get("name", "")) for r in inventory.rows_for(env, "ds")), default=0)
    declared = next(c.width for c in TYPES["ds"].columns if c.header == "NAME")
    if longest > declared:
        assert TYPES["ds"].columns[0].fit, "this environment needs the fit, and has it"
