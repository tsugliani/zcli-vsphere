"""Registry consistency.

The descriptor table is what makes six surfaces agree, so an inconsistency in it is a
bug in all six at once. These are the cheap checks that catch the class of mistake this
design is actually vulnerable to.
"""

from __future__ import annotations

import pytest

from zcli_vsphere import theme
from zcli_vsphere.objects import (
    HIERARCHIES,
    HIERARCHY_LABELS,
    PALETTE_ORDER,
    ROOT_FOR,
    TYPES,
)

pytestmark = pytest.mark.unit


def test_tags_are_unique_and_match_their_key():
    for tag, spec in TYPES.items():
        assert spec.tag == tag


def test_every_descriptor_is_complete():
    for spec in TYPES.values():
        assert spec.props, f"{spec.tag} declares no properties to fetch"
        assert spec.columns, f"{spec.tag} declares no columns"
        assert spec.plural.isupper(), f"{spec.tag} plural should be a group heading"
        assert "name" in spec.props, f"{spec.tag} must fetch name"


def test_search_fields_are_fetched():
    """A search field that is never collected silently matches nothing."""
    for spec in TYPES.values():
        for field in spec.search_fields:
            assert field in spec.props, f"{spec.tag} searches {field} but does not fetch it"


def test_palette_order_references_real_tags():
    for tag in PALETTE_ORDER:
        assert tag in TYPES


def test_hierarchies_reference_real_tags():
    for lens, table in HIERARCHIES.items():
        assert lens in HIERARCHY_LABELS
        for parent, children in table.items():
            assert parent in TYPES, f"{lens}: unknown parent tag {parent}"
            for child in children:
                assert child in TYPES, f"{lens}: unknown child tag {child}"


def test_root_mapping_references_real_tags():
    for tag, root in ROOT_FOR.items():
        assert tag in TYPES
        assert root in ("vm", "host", "datastore", "network")


def test_columns_render_from_an_empty_row():
    """Every getter must tolerate a missing property. vSphere omits unset properties, so
    a powered-off VM has no guest.ipAddress and a getter that assumes one crashes the
    whole list view."""
    for spec in TYPES.values():
        for column in spec.columns:
            value = column.get({})
            assert isinstance(value, str), f"{spec.tag}.{column.header} returned {type(value)}"
            if column.style:
                assert isinstance(column.style({}), str)
            if column.raw:
                column.raw({})


def test_alignment_values_are_valid():
    for spec in TYPES.values():
        for column in spec.columns:
            assert column.align in ("left", "right")
            assert column.width >= len(column.header), (
                f"{spec.tag}.{column.header} is narrower than its own heading"
            )


def test_a_column_is_measured_against_its_rows_and_bounded():
    """A name may pass its declared width — that number was chosen against one environment
    — up to the cap, because the name is the first column and an unbounded one pushes every
    column after it off the row. Everything else may only shrink."""
    from zcli_vsphere.objects import FIT_MAX, column_width

    name = next(c for c in TYPES["ds"].columns if c.header == "NAME")
    kind = next(c for c in TYPES["ds"].columns if c.header == "TYPE")
    used = next(c for c in TYPES["ds"].columns if c.grow)

    assert column_width(name, [{"name": "NFS-01"}]) == len("NFS-01")
    assert column_width(name, []) == len("NAME"), "an empty table still shows its heading"
    assert column_width(name, [{"name": "x"}]) == len("NAME"), "and never sizes below it"
    assert column_width(name, [{"name": "a" * 200}]) == FIT_MAX
    # The longest wins, not the first or the last.
    assert column_width(name, [{"name": "short"}, {"name": "a" * 30}]) == 30

    # A plain column shrinks to its content and stops at what it declared.
    assert column_width(kind, [{"summary.type": "nfs"}]) == len("TYPE")
    assert column_width(kind, [{"summary.type": "x" * 40}]) == kind.width

    # A bar is not measured at all: the cells were decided before the row was rendered.
    assert column_width(used, [{"name": "anything"}]) == used.width


def test_bar_never_shows_a_block_at_zero():
    assert theme.bar(0) == theme.BAR_EMPTY * 10
    assert theme.bar(0.4).startswith(theme.BAR_FULL), "a non-zero value must show something"
    assert theme.bar(100) == theme.BAR_FULL * 10


def test_usage_thresholds():
    assert theme.usage_style(50) == "ok"
    assert theme.usage_style(80) == "warn"
    assert theme.usage_style(95) == "crit"


def test_style_names_all_resolve_to_hex():
    """The TUI has no Rich theme, so any style name a descriptor can return must map."""
    for name in ("ok", "warn", "crit", "muted", "info", "head", "accent", "ink"):
        assert theme.hexed(name).startswith("#")


def test_a_standard_portgroup_gets_its_vlan_from_the_hosts_that_define_it():
    """A standard portgroup is defined per host, so nothing on the network object says
    which VLAN it carries — the column read "—" for every one of them. The hosts know, in
    one batched call, and where they disagree that disagreement is the answer."""
    from pyVmomi import vim

    from zcli_vsphere.objects import enrich_networks

    class Spec:
        def __init__(self, name, vlan, switch):
            self.name, self.vlanId, self.vswitchName = name, vlan, switch

    class Portgroup:
        def __init__(self, *args):
            self.spec = Spec(*args)

    class Session:
        def collect(self, vim_type, _props):
            if vim_type is vim.HostSystem:
                return [
                    {"config.network.portgroup": [Portgroup("CustomerPrivate", 674, "vSwitch0"),
                                                  Portgroup("Local", 0, "Local vSwitch")]},
                    {"config.network.portgroup": [Portgroup("CustomerPrivate", 674, "vSwitch0"),
                                                  Portgroup("Split", 10, "vSwitch0")]},
                    {"config.network.portgroup": [Portgroup("Split", 20, "vSwitch0")]},
                ]
            return []  # no DVPGs and no switches in this environment

    rows = enrich_networks(Session(), [{"moref": "network-1", "name": "CustomerPrivate"},
                                       {"moref": "network-2", "name": "Local"},
                                       {"moref": "network-3", "name": "Split"},
                                       {"moref": "network-4", "name": "Unknown"}])
    by_name = {r["name"]: r for r in rows}

    assert by_name["CustomerPrivate"]["_vlan"] == "674"
    assert by_name["CustomerPrivate"]["_switch"] == "vSwitch0"
    assert by_name["Local"]["_switch"] == "Local vSwitch"
    # Two hosts, two different VLANs, one name: say so rather than pick one.
    assert by_name["Split"]["_vlan"] == "mixed"
    assert "_vlan" not in by_name["Unknown"], "a name no host defines stays unanswered"
    assert all(r["_kind"] == "std" for r in rows)


def test_an_uplink_portgroup_says_so_in_the_type_column():
    """It is a distributed portgroup as far as vCenter is concerned, and calling it one
    hides the only fact that changes what you may do with it."""
    from zcli_vsphere import theme
    from zcli_vsphere.objects import pg_kind, pg_kind_style

    uplink = {"_kind": "dvpg", "_uplink": True}
    assert pg_kind(uplink) == "uplink"
    assert pg_kind_style(uplink) == theme.ORANGE
    assert pg_kind({"_kind": "dvpg"}) == "dvpg"
    assert pg_kind({}) == "std"
    assert pg_kind_style({"_kind": "dvpg", "summary.accessible": False}) == theme.RED


def test_vlan_zero_is_not_a_vlan():
    from zcli_vsphere.objects import pg_vlan

    assert pg_vlan({"_vlan": "0"}) == "untagged"
    assert pg_vlan({"_vlan": "674"}) == "674"
    assert pg_vlan({"_vlan": "0-4094"}) == "0-4094"
    # One of the provider's networks is called "none", so that word is not available.
    assert "none" not in pg_vlan({"_vlan": "0"})


def test_networks_are_listed_by_switch():
    """You look for "the networks on this switch", and a name-sorted list interleaves two
    switches that have nothing to do with each other.

    Driven through a fake collector rather than the demo fixture: the demo hands back
    pre-built rows, so it never runs the builder this sort lives in.
    """
    from pyVmomi import vim

    from zcli_vsphere import inventory

    class Ref:
        def __init__(self, moid):
            self._moId = moid

    class Config:
        def __init__(self, switch):
            self.distributedVirtualSwitch = Ref(switch)

    class Session:
        def collect(self, vim_type, _props, *_a, **_kw):
            if vim_type is vim.Network:
                # Alphabetical, and deliberately alternating between the two switches.
                return [{"moref": f"dvportgroup-{i}", "name": name}
                        for i, name in enumerate(["alpha", "beta", "gamma", "delta"])]
            if vim_type is vim.dvs.DistributedVirtualPortgroup:
                return [
                    {"moref": "dvportgroup-0", "config.distributedVirtualSwitch": Ref("dvs-1")},
                    {"moref": "dvportgroup-1", "config.distributedVirtualSwitch": Ref("dvs-2")},
                    {"moref": "dvportgroup-2", "config.distributedVirtualSwitch": Ref("dvs-1")},
                    {"moref": "dvportgroup-3", "config.distributedVirtualSwitch": Ref("dvs-2")},
                ]
            if vim_type is vim.DistributedVirtualSwitch:
                return [{"moref": "dvs-1", "name": "switch-A"},
                        {"moref": "dvs-2", "name": "switch-B"}]
            return []

        def cached(self, _tag, builder):
            return builder()

        def path(self, _ref):
            return ""

    rows = inventory.rows_for(Session(), "pg")
    switches = [r["_switch"] for r in rows]

    assert switches == ["switch-A", "switch-A", "switch-B", "switch-B"]
    # And by name inside each switch, so the group is still scannable.
    assert [r["name"] for r in rows] == ["alpha", "gamma", "beta", "delta"]


def test_a_marked_scale_puts_each_value_where_it_falls():
    """Three numbers on one axis — written, allocated, and what the datastore would owe if
    every thin disk filled — because a bar alone answers "how full", which is the wrong
    question for a thin disk."""
    lines = theme.scale_lines(20, 100.0, [
        (25.0, "quarter", theme.GREEN),
        (50.0, "half", theme.INK),
        (100.0, "all", theme.MUTED),
    ])
    carets = lines[0].plain

    assert carets.index(theme.MARK) == 5, "a quarter of twenty cells"
    assert carets.count(theme.MARK) == 3
    # The last mark is the last cell, not one past it: a value equal to the total marks
    # the end of the bar rather than falling off it.
    assert carets.rstrip().endswith(theme.MARK) and len(carets) == 20

    labels = "".join(line.plain for line in lines[1:])
    for word in ("quarter", "half", "all"):
        assert word in labels


def test_labels_that_would_collide_go_on_the_next_line():
    """A label reads as a different fact when it runs into its neighbour."""
    lines = theme.scale_lines(20, 100.0, [
        (10.0, "a long label here", theme.INK),
        (15.0, "another long one", theme.INK),
    ])

    assert len(lines) == 3, "carets, then one line each"
    assert lines[1].plain.strip() == "a long label here"
    assert lines[2].plain.strip() == "another long one"


def test_a_scale_of_nothing_draws_nothing():
    assert theme.scale_lines(20, 0, [(1, "x", theme.INK)]) == []
    assert theme.scale_lines(0, 100, [(1, "x", theme.INK)]) == []


def test_two_labels_never_touch():
    """`46.6 GB written300.0 GB allocated` is what one missing cell reads like — and the
    first version of the packer tracked the cursor alongside the line instead of measuring
    the line, which put it exactly one cell out."""
    lines = theme.scale_lines(20, 300.0, [
        (46.6, "46.6 GB written", theme.GREEN),
        (300.0, "300.0 GB allocated", theme.INK),
    ])

    assert len(lines) == 2, "these two do fit on one line"
    assert "written 300.0" in lines[1].plain, "with a cell between them"
    # And each label still starts under its own caret.
    carets = lines[0].plain
    assert carets.index(theme.MARK) == lines[1].plain.index("46.6")
    assert carets.rindex(theme.MARK) == lines[1].plain.index("300.0")
