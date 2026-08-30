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
    rows = inventory.rows_for(session, "vss")

    assert rows, "the fixture's hosts have a standard switch"
    assert len({row["moref"] for row in rows}) == len(rows), "morefs must be unique"
    assert len({row["_host"] for row in rows}) == len(rows), "one row per host"
    for row in rows:
        assert switches.is_synthetic(row["moref"]), row["moref"]
        assert row["path"].endswith("/" + row["name"]), "the path says which host it is on"
        assert row["tag"] == "vss"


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
    assert set(inventory.SYNTHETIC) == {"vc", "vss"}
    session = demo_session()
    inventory.prime(session, ["vss", "vc", "h"])
    assert session.cached("vss") == [] or all(
        row["tag"] == "vss" for row in session.cached("vss"))


# ── the listings ─────────────────────────────────────────────────────────────


def test_a_distributed_switch_lists_the_facts_it_is_opened_for(monkeypatch):
    result, out = cli(monkeypatch, ["network", "vds", "list"])

    assert result.exit_code == 0, out
    for column in ("VERSION", "MTU", "PORTS", "UPLINKS", "HOSTS", "PGS"):
        assert column in out, column
    assert "9.1.0" in out


def test_a_standard_switch_listing_says_which_host_each_is_on(monkeypatch):
    result, out = cli(monkeypatch, ["network", "vss", "list"])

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
                       if "mgmt-domain-cl01-vds01 " in line and "vds" in line)
    assert "├─" in lines[switch_line + 1] or "└─" in lines[switch_line + 1], (
        "the portgroups are drawn under the switch")
    assert any("vss" in line and "vSwitch-lab" in line for line in lines), (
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
    result, out = cli(monkeypatch, ["network", "vds", "info",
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
    row = inventory.rows_for(session, "vss")[0]

    result, out = cli(monkeypatch, ["network", "vss", "info", row["path"]])

    assert result.exit_code == 0, out
    assert "SECURITY" in out and "TEAMING" in out
    assert "promiscuous" in out and "forged transmits" in out
    assert "version" not in out.split("SECURITY")[0], "a standard vSwitch has no version"


def test_a_switch_with_no_uplinks_says_so_rather_than_drawing_a_dash(monkeypatch):
    """An isolated vSwitch is how a lab network with no physical path is built on purpose,
    and `—` reads as missing data."""
    session = demo_session()
    row = inventory.rows_for(session, "vss")[0]

    _result, out = cli(monkeypatch, ["network", "vss", "info", row["path"]])
    assert "no physical uplinks" in out


def test_the_page_reads_the_config_the_listing_already_collected(monkeypatch):
    """A page that re-fetched `config` per switch would cost a round trip for something the
    row is carrying — and the fixture, whose `obj` is a bare reference, could not draw it
    at all."""
    session = demo_session()
    row = inventory.rows_for(session, "vds")[0]
    assert row.get("config") is not None

    detail = switches.vds_detail(session, row)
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
    detail = switches.VdsDetail(name="x", version=current, newest=newest)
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
    switch = inventory.rows_for(session, "vss")[0]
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
    assert "vds" in found


def test_every_portgroup_row_names_the_switch_it_hangs_off():
    """The column was already there; the *reference* is what the tree needed, and a standard
    portgroup had none — its switch is a host's, and that row did not exist."""
    session = demo_session()
    rows = inventory.rows_for(session, "pg")
    standard = [row for row in rows if row.get("_kind") == "std"]
    assert standard, "the fixture has a standard portgroup"
    for row in standard:
        assert row.get("_switch"), row.get("name")
        assert row.get("_switch_ref", "").startswith("vss-"), row.get("name")


# ── machine output ───────────────────────────────────────────────────────────


def test_both_switch_listings_answer_in_json(monkeypatch):
    for argv, wanted in ((["network", "vds", "list"], "PORTS"),
                         (["network", "vss", "list"], "HOST")):
        result, out = cli(monkeypatch, ["--json", *argv])
        assert result.exit_code == 0, out
        rows = json.loads(out)
        assert rows, argv
        assert {"name", "path", "moref"} <= set(rows[0]), argv
        assert wanted.lower() in {key.lower() for key in rows[0]}, (argv, rows[0].keys())


# ── the house colours, which are not per-command decisions ───────────────────


def test_an_mtu_is_amber_wherever_a_switch_draws_one():
    """The rule is older than these pages: `hostview.mtu_text` draws the word muted and the
    number amber, and the new listings printed both as ordinary text."""
    from zcli_vsphere import pageview, theme
    from zcli_vsphere.objects import TYPES

    session = demo_session()
    for tag in ("vds", "vss"):
        column = next(c for c in TYPES[tag].columns if c.header == "MTU")
        row = inventory.rows_for(session, tag)[0]
        assert column.style(row) == theme.AMBER, tag

    blocks = dict((title, rows) for title, rows in
                  pageview.vds_blocks(session, inventory.rows_for(session, "vds")[0]))
    mtu = next(item for item in blocks["SETTINGS"] if item[0] == "mtu")
    assert mtu[2] == theme.AMBER

    blocks = dict((title, rows) for title, rows in
                  pageview.vss_blocks(session, inventory.rows_for(session, "vss")[0]))
    mtu = next(item for item in blocks["SWITCH"] if item[0] == "mtu")
    assert mtu[2] == theme.AMBER


def test_a_vlan_on_a_switch_page_is_spelled_and_coloured_like_every_other_vlan():
    """`untagged` for zero, violet for an id, blue for a trunk — decided by `pg_vlan` and
    `pg_vlan_style`, which the network listing has always used. The page had its own
    formatting and said `vlan 0`."""
    from zcli_vsphere import pageview, theme
    from zcli_vsphere import switches as switch_info

    session = demo_session()
    row = inventory.rows_for(session, "vds")[0]
    block = pageview.switch_portgroup_block(session, row)[0]
    text = "\n".join(str(value) for _label, value, _style in block[1])

    assert "untagged" in text, "vlan 0 is not a VLAN and is not printed as one"
    uplink = next(item for item in switch_info.portgroups_of(session, row)
                  if item.get("_uplink"))
    from zcli_vsphere.objects import pg_vlan_style

    assert pg_vlan_style(uplink) == theme.BLUE, "a trunk keeps its own colour"


def test_an_untagged_portgroup_reports_the_same_thing_on_both_kinds_of_switch():
    """A standard portgroup carried the *word* on the row, so `--json` said `"untagged"`
    for it and `null` for a distributed portgroup in exactly the same state."""
    from zcli_vsphere.objects import pg_vlan, pg_vlan_raw

    session = demo_session()
    untagged = [row for row in inventory.rows_for(session, "pg")
                if pg_vlan(row) == "untagged"]
    assert len(untagged) >= 2, "the fixture has untagged portgroups of both kinds"
    assert {row.get("_kind") for row in untagged} >= {"std", "dvpg"}
    assert all(pg_vlan_raw(row) is None for row in untagged)


# ── navigating to and from a switch ──────────────────────────────────────────


def test_ls_of_a_switch_lists_the_portgroups_on_it(monkeypatch):
    """A portgroup's inventory path is the network folder's whichever switch it is on, and
    a standard vSwitch has no path at all — so `ls` of either listed nothing."""
    session = demo_session()
    for tag in ("vds", "vss"):
        row = inventory.rows_for(session, tag)[0]
        children = inventory.ls(session, row["path"])
        assert children, f"{tag}: nothing under {row['path']}"
        assert all(child["tag"] == "pg" for child in children)


def test_inspect_says_why_a_standard_switch_has_no_managed_object(monkeypatch):
    """It said only *no managed object to inspect*, which reads as a defect rather than as
    a fact about vSphere."""
    session = demo_session()
    row = inventory.rows_for(session, "vss")[0]

    result, out = cli(monkeypatch, ["inspect", row["path"]])

    assert result.exit_code == 2, out
    from zcli_vsphere import inspection
    assert inspection.object_of(session, row) is None

    from zcli_vsphere.cli import inspect_cmds
    source = __import__("inspect").getsource(inspect_cmds)
    assert "network vss info" in source, "the refusal has to say where to look instead"


def test_the_tree_carries_the_tree_in_json(monkeypatch):
    """`--tree --json` answered with the flat listing: a flag a script could pass and not
    notice."""
    result, out = cli(monkeypatch, ["--json", "network", "list", "--tree"])

    assert result.exit_code == 0, out
    rows = json.loads(out)
    assert {row["type"] for row in rows} >= {"pg", "vds", "vss"}
    parents = [row for row in rows if row["depth"] == 0]
    assert any(row["type"] == "vds" for row in parents)
    first = rows.index(next(row for row in rows if row["type"] == "vds"))
    assert rows[first + 1]["depth"] == 1, "the portgroups follow their switch"


def test_the_groups_are_named_after_the_products():
    """`vds` and `vss` are what anybody who administers them writes."""
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    network = typer.main.get_command(cli_app).commands["network"].commands
    assert {"vds", "vss"} <= set(network)
    assert "switch" not in network and "vswitch" not in network


# ── the switch listings, with what hangs off them ────────────────────────────


def test_a_distributed_switch_lists_the_portgroups_on_it(monkeypatch):
    """Asked for: `network vds list --tree`. A switch listing is looked at to find out what
    a switch carries, and that was the one thing it could not say.

    Matched through `switches.portgroups_of`, not by inventory path: a portgroup lives
    under `/dc/network/` wherever its switch is, and what ties the two together is
    `_switch_ref` for a distributed switch and the switch's own name for a standard one.
    """
    result, out = cli(monkeypatch, ["network", "vds", "list", "--tree"])

    assert result.exit_code == 0, out
    assert "mgmt-domain-cl01-vds01" in out
    assert "├─" in out or "└─" in out, "the stems every other tree in this tool draws"
    assert "pg-vmotion" in out, "a portgroup of that switch is missing from its tree"
    # The VLAN is the reason to look: a column only the children fill.
    assert "untagged" in out and "VLAN" in out


def test_a_standard_switch_lists_its_own_host_s_portgroups(monkeypatch):
    """A standard switch is one host's, so the same switch name on three hosts is three
    rows — and each carries its own host's portgroups rather than all of them."""
    result, out = cli(monkeypatch, ["network", "vss", "list", "--tree"])

    assert result.exit_code == 0, out
    body = [line for line in out.splitlines() if "─" in line]
    assert body, "no portgroup was drawn under any standard switch"
    assert all("lab-isolated" in line or "vSwitch" in line for line in body)


def test_a_portgroup_under_a_switch_borrows_no_switch_value(monkeypatch):
    """A version, an MTU, an uplink and a count of portgroups are facts about a switch. `—`
    would say *unknown* and `0` would say *none*; both answer a question the row was never
    asked."""
    from zcli_vsphere.objects import switch_only

    blank = switch_only(lambda _row: "should not be reached")
    assert blank({"tag": "pg"}) == ""
    assert blank({"tag": "vds"}) == "should not be reached"

    _result, out = cli(monkeypatch, ["network", "vds", "list", "--tree"])
    for line in out.splitlines():
        if "─ " in line and "pg-" in line:
            after_name = line.split("pg-", 1)[1]
            assert "9.1.0" not in after_name, "a portgroup is showing the switch's version"


def test_the_switch_tree_answers_in_json_with_each_row_as_itself(monkeypatch):
    """A portgroup under a switch is a portgroup, with a portgroup's fields, and `depth`
    saying where it sat."""
    import json

    result, out = cli(monkeypatch, ["--json", "network", "vds", "list", "--tree"])

    assert result.exit_code == 0, out
    rows = json.loads(out)
    assert rows[0]["depth"] == 0 and rows[0]["type"] == "vds"
    children = [row for row in rows if row["depth"] == 1]
    assert children and all(row["type"] == "pg" for row in children)
    assert all("switch" in row for row in children), "a portgroup payload names its switch"


def test_both_switch_listings_offer_the_tree_and_the_flat_one_is_unchanged(monkeypatch):
    """`--tree` is offered where there is something to nest. Without it, the listing is the
    one it always was — a flag a script can pass and not notice is the failure this avoids.
    """
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    root = typer.main.get_command(cli_app)
    for path in (("network", "vds", "list"), ("network", "vss", "list")):
        command = root
        for name in path:
            command = command.commands[name]
        assert "--tree" in {opt for param in command.params for opt in param.opts}, path

    _result, flat = cli(monkeypatch, ["network", "vds", "list"])
    assert "├─" not in flat and "└─" not in flat


def test_portgroup_children_puts_a_standard_portgroup_under_each_host_it_is_on():
    """The one matcher `network list --tree`, `ls --tree` and the explorer share. A standard
    switch exists per host, and vSphere folds the per-host copies of a portgroup into one
    object carrying the hosts it is on; matching on the single `_switch_ref` `objects` picks
    drew it under only the first host. Matched on name and host, it is under each — and a
    distributed portgroup is still matched by its switch reference."""
    from types import SimpleNamespace as N

    from zcli_vsphere import switches

    std = {"name": "lab-isolated", "moref": "pg-1", "_kind": "std", "_switch": "vSwitch-lab",
           "host": [N(_moId="host-12"), N(_moId="host-26")]}
    dvpg = {"name": "vm-mgmt", "moref": "pg-2", "_kind": "dvpg", "_switch_ref": "dvs-9",
            "host": []}
    rows = [std, dvpg]

    on_12 = {"tag": "vss", "name": "vSwitch-lab", "moref": "vss-h12", "_host_moref": "host-12"}
    on_27 = {"tag": "vss", "name": "vSwitch-lab", "moref": "vss-h27", "_host_moref": "host-27"}
    vds = {"tag": "vds", "name": "vds01", "moref": "dvs-9"}

    assert switches.portgroup_children(on_12, rows) == [std], "on the host it is on"
    assert switches.portgroup_children(on_27, rows) == [], "not on a host it is not on"
    assert switches.portgroup_children(vds, rows) == [dvpg], "distributed, matched by ref"
