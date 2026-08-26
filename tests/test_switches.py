"""Switches, both kinds: the rows, the tree they are the parent of, and the two pages.

A portgroup used to hang off a *string* in a column. The distributed switch behind it had
an object with three facts on its page — name, ports, hosts — and the standard one had no
object at all, because vCenter has no managed object for a vSwitch: it is a stanza in each
host's network config and exists once per host.

What is asserted here is mostly the difference between the two. A distributed switch has a
version, can be upgraded and is one thing across every host; a standard one has none of
that and has a security and teaming policy that is *this host's*. Two pages, not one page
with half its rows blank.
"""

from __future__ import annotations

import json

import pytest

from tests.clirun import demo_session, invoke
from zcli_vsphere import inventory, switches

pytestmark = pytest.mark.unit


def cli(monkeypatch, argv):
    return invoke(monkeypatch, argv, session=demo_session())


# ── the synthetic type ───────────────────────────────────────────────────────


def test_a_standard_switch_is_one_row_per_host():
    """`vSwitch0` on three hosts is three switches, not one with three hosts.

    They can differ — a different MTU, a different teaming policy, an uplink missing on one
    of them — and the disagreement is the bug somebody is looking for. A view that merged
    them could not show it.
    """
    session = demo_session()
    rows = inventory.rows_for(session, "vsw")

    assert rows, "the fixture's hosts have a standard switch"
    assert len({row["moref"] for row in rows}) == len(rows), "morefs must be unique"
    assert len({row["_host"] for row in rows}) == len(rows), "one row per host"
    for row in rows:
        assert switches.is_synthetic(row["moref"]), row["moref"]
        assert row["path"].endswith("/" + row["name"]), "the path says which host it is on"
        assert row["tag"] == "vsw"


def test_a_synthetic_moref_is_recognisable_as_one():
    """It is not a managed object reference and must never reach vCenter as one."""
    assert switches.is_synthetic(switches.vswitch_moref("host-12", "vSwitch0"))
    assert not switches.is_synthetic("host-12")
    assert not switches.is_synthetic("dvs-42")


def test_the_synthetic_types_are_never_primed():
    """`prime` overlaps *collector calls*, and these two have none.

    Priming `vsw` asked vSphere for `vim.HostSystem` — the class the descriptor borrows to
    have one — and finished the hosts as switches: rows tagged `vsw` carrying a host's name
    and moref, which the search pane then refused as duplicate keys.
    """
    assert set(inventory.SYNTHETIC) == {"vc", "vsw"}
    session = demo_session()
    inventory.prime(session, ["vsw", "vc", "h"])
    assert session.cached("vsw") == [] or all(
        row["tag"] == "vsw" for row in session.cached("vsw"))


# ── the listings ─────────────────────────────────────────────────────────────


def test_a_distributed_switch_lists_the_facts_it_is_opened_for(monkeypatch):
    result, out = cli(monkeypatch, ["network", "switch", "list"])

    assert result.exit_code == 0, out
    for column in ("VERSION", "MTU", "PORTS", "UPLINKS", "HOSTS", "PGS"):
        assert column in out, column
    assert "9.1.0" in out


def test_a_standard_switch_listing_says_which_host_each_is_on(monkeypatch):
    result, out = cli(monkeypatch, ["network", "vswitch", "list"])

    assert result.exit_code == 0, out
    assert "HOST" in out
    assert "esxi11" in out
    assert "standard switches" in out, "and it pluralises the noun properly"


def test_the_network_tree_puts_every_portgroup_under_its_switch(monkeypatch):
    """The thing that was asked for: a switch is the parent object of a portgroup.

    Drawn through the portgroup's own columns, the way the storage view draws a datastore
    cluster through the datastore's — a table has one header row.
    """
    result, out = cli(monkeypatch, ["network", "list", "--tree"])

    assert result.exit_code == 0, out
    lines = [line for line in out.splitlines() if line.strip()]
    switch_line = next(i for i, line in enumerate(lines)
                       if "mgmt-domain-cl01-vds01 " in line and "dvs" in line)
    assert "├─" in lines[switch_line + 1] or "└─" in lines[switch_line + 1], (
        "the portgroups are drawn under the switch")
    assert any("vsw" in line and "vSwitch-lab" in line for line in lines), (
        "and a standard switch is a parent too")


def test_a_flat_listing_is_still_the_default(monkeypatch):
    """`--tree` is a flag, not a change of behaviour: a script parsing the listing gets what
    it always got."""
    result, out = cli(monkeypatch, ["network", "list"])

    assert result.exit_code == 0, out
    assert "├─" not in out


def test_the_tree_flag_exists_only_where_something_contains_the_type():
    """Every other listing would have a flag that does nothing."""
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    tree = typer.main.get_command(cli_app)
    have = {" ".join(path): {opt for param in command.params for opt in param.opts}
            for path, command in (
                (["network", "list"], tree.commands["network"].commands["list"]),
                (["vm", "list"], tree.commands["vm"].commands["list"]),
                (["host", "list"], tree.commands["host"].commands["list"]))}
    assert "--tree" in have["network list"]
    assert "--tree" not in have["vm list"]
    assert "--tree" not in have["host list"]


# ── the two pages ────────────────────────────────────────────────────────────


def test_the_distributed_switch_page_answers_what_a_switch_is_opened_for(monkeypatch):
    result, out = cli(monkeypatch, ["network", "switch", "info",
                                    "mgmt-domain-cl01-vds01"])

    assert result.exit_code == 0, out
    for row in ("version", "mtu", "uplinks", "discovery", "network i/o control"):
        assert row in out, row
    assert "HOSTS (3)" in out, "and which hosts are actually attached"
    assert "PORTGROUPS (" in out


def test_the_standard_switch_page_is_not_the_other_page_with_gaps(monkeypatch):
    """No version, no upgrade, no discovery protocol — and a security and teaming policy
    the distributed page does not show per host."""
    session = demo_session()
    row = inventory.rows_for(session, "vsw")[0]

    result, out = cli(monkeypatch, ["network", "vswitch", "info", row["path"]])

    assert result.exit_code == 0, out
    assert "SECURITY" in out and "TEAMING" in out
    assert "promiscuous" in out and "forged transmits" in out
    assert "version" not in out.split("SECURITY")[0], "a standard vSwitch has no version"


def test_a_switch_with_no_uplinks_says_so_rather_than_drawing_a_dash(monkeypatch):
    """An isolated vSwitch is how a lab network with no physical path is built on purpose,
    and `—` reads as missing data."""
    session = demo_session()
    row = inventory.rows_for(session, "vsw")[0]

    _result, out = cli(monkeypatch, ["network", "vswitch", "info", row["path"]])
    assert "no physical uplinks" in out


def test_the_page_reads_the_config_the_listing_already_collected(monkeypatch):
    """A page that re-fetched `config` per switch would cost a round trip for something the
    row is carrying — and the fixture, whose `obj` is a bare reference, could not draw it
    at all."""
    session = demo_session()
    row = inventory.rows_for(session, "dvs")[0]
    assert row.get("config") is not None

    detail = switches.dvs_detail(session, row)
    assert detail.version and detail.mtu and detail.uplinks


@pytest.mark.parametrize("current,newest,expected", [
    ("8.0.3", "9.1.0", True),
    ("9.1.0", "9.1.0", False),
    ("9.1.0", "8.0.3", False),
    ("6.6.0", "7.0.3", True),
    ("", "9.1.0", True),
    ("9.1.0", "", False),
])
def test_an_upgrade_is_offered_only_when_something_newer_exists(current, newest, expected):
    """Version comparison by number, not by string: `9.1.0` is newer than `10.0` only if you
    compare them as text, which is the bug this avoids."""
    detail = switches.DvsDetail(name="x", version=current, newest=newest)
    assert detail.upgradable is expected


def test_the_version_key_orders_double_digit_releases_correctly():
    assert switches._version_key("10.0.0") > switches._version_key("9.1.0")
    assert switches._version_key("7.0.3") > switches._version_key("7.0.2")


# ── the parent relationship ──────────────────────────────────────────────────


def test_a_switch_reaches_its_host_and_its_portgroups():
    """Both directions of the thing being added: a switch is where a portgroup lives, and a
    standard switch is one host's."""
    from zcli_vsphere import related

    session = demo_session()
    switch = inventory.rows_for(session, "vsw")[0]
    found = {tag: [row.get("name") for row in rows]
             for tag, rows in related.related(session, switch)}

    assert "h" in found, "a standard switch belongs to exactly one host"
    assert any(name.startswith("esxi") for name in found["h"])


def test_a_portgroup_reaches_the_switch_it_is_defined_on():
    from zcli_vsphere import related

    session = demo_session()
    portgroup = next(row for row in inventory.rows_for(session, "pg")
                     if row.get("_kind") == "dvpg")
    found = {tag for tag, _rows in related.related(session, portgroup)}
    assert "dvs" in found


def test_every_portgroup_row_names_the_switch_it_hangs_off():
    """The column was already there; the *reference* is what the tree needed, and a standard
    portgroup had none — its switch is a host's, and that row did not exist."""
    session = demo_session()
    rows = inventory.rows_for(session, "pg")
    standard = [row for row in rows if row.get("_kind") == "std"]
    assert standard, "the fixture has a standard portgroup"
    for row in standard:
        assert row.get("_switch"), row.get("name")
        assert row.get("_switch_ref", "").startswith("vsw-"), row.get("name")


# ── machine output ───────────────────────────────────────────────────────────


def test_both_switch_listings_answer_in_json(monkeypatch):
    for argv, wanted in ((["network", "switch", "list"], "PORTS"),
                         (["network", "vswitch", "list"], "HOST")):
        result, out = cli(monkeypatch, ["--json", *argv])
        assert result.exit_code == 0, out
        rows = json.loads(out)
        assert rows, argv
        assert {"name", "path", "moref"} <= set(rows[0]), argv
        assert wanted.lower() in {key.lower() for key in rows[0]}, (argv, rows[0].keys())
