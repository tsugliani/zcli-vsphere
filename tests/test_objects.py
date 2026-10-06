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


def test_a_column_is_measured_against_its_rows_and_never_capped():
    """A list column is as wide as its longest value — design/tui.md §zcli_list: a
    `DataTable` scrolls sideways where a terminal would truncate, so a value is never cut.
    It was capped at forty for a name and at the declared width for everything else, and
    `dvportgroup-11738`, a long portgroup name and a guest with its version each lost their
    tail here and nowhere else."""
    from zcli_vsphere.objects import column_width

    name = next(c for c in TYPES["ds"].columns if c.header == "NAME")
    kind = next(c for c in TYPES["ds"].columns if c.header == "TYPE")
    used = next(c for c in TYPES["ds"].columns if c.grow)

    assert column_width(name, [{"name": "NFS-01"}]) == len("NFS-01")
    assert column_width(name, []) == len("NAME"), "an empty table still shows its heading"
    assert column_width(name, [{"name": "x"}]) == len("NAME"), "and never sizes below it"
    assert column_width(name, [{"name": "a" * 200}]) == 200, "a name is never cut"
    # The longest wins, not the first or the last.
    assert column_width(name, [{"name": "short"}, {"name": "a" * 30}]) == 30

    # A plain column shrinks to its content and grows past what it declared when a value
    # needs it: a VLAN trunk list is twenty-two characters in a column declared at ten.
    assert column_width(kind, [{"summary.type": "nfs"}]) == len("TYPE")
    assert column_width(kind, [{"summary.type": "x" * 40}]) == 40

    # A bar is not measured: its cells were decided before the row existed.
    assert column_width(used, [{}]) == used.width

    # The grouped views add the deepest stem to the name column, on top of the measure.
    assert column_width(name, [{"name": "NFS-01"}], extra=4) == len("NFS-01") + 4


def test_bar_never_shows_a_block_at_zero():
    assert theme.bar(0) == theme.BAR_EMPTY * 10
    assert theme.bar(0.4).startswith(theme.BAR_FULL), "a non-zero value must show something"
    assert theme.bar(100) == theme.BAR_FULL * 10


def test_style_names_all_resolve_to_hex():
    """The TUI has no Rich theme, so every name it might hex has to map to a literal.

    Over the map rather than a list of eight names typed out here: an entry added to
    STYLE_HEX with a name instead of a hex would resolve to itself and colour nothing.
    Whether a *descriptor* can return a name that is not in this map at all is the other
    half, and lives in test_tui_contract.py.
    """
    assert theme.STYLE_HEX, "the style map is empty"
    for name, value in theme.STYLE_HEX.items():
        assert value.startswith("#"), f"{name} maps to {value!r}, which is not a colour"
        assert theme.hexed(name) == value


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


@pytest.mark.unit
def test_the_hierarchy_order_runs_root_first_and_workload_last():
    """Asked for: the vCenter at the top and VMs at the bottom, wherever a listing has one
    of each type rather than a tree of them.

    Derived from the hierarchy table rather than written beside it — a pass over the four
    lenses, deepest path wins, ties broken by which lens a type belongs to — so an edge
    added there cannot leave this behind and go quietly wrong.
    """
    from zcli_vsphere.objects import TYPES, hierarchy_order

    order = hierarchy_order()

    assert set(order) == set(TYPES), "a type is missing from the order"
    assert order[0] == "vc", order
    assert order[-1] == "vm", order
    # Every containment edge in every lens: a parent is never listed after its child.
    from zcli_vsphere.objects import HIERARCHIES

    for lens in HIERARCHIES.values():
        for parent, children in lens.items():
            for child in children:
                if child == parent:
                    continue  # a folder inside a folder is the same rung
                assert order.index(parent) < order.index(child), (parent, child, order)


# ── snapshot identification ──────────────────────────────────────────────────


def _snapshot_tree():
    """A VM whose tree carries the same name twice, in two branches.

        /base
        /base/branch-a
        /base/branch-a/checkpoint     #3
        /base/branch-b
        /base/branch-b/checkpoint     #5
    """
    from types import SimpleNamespace as N

    def node(name, snapshot_id, children=()):
        return N(name=name, id=snapshot_id, childSnapshotList=list(children),
                 snapshot=N(_moId=f"snapshot-{snapshot_id}"), createTime=None,
                 state="poweredOff", description="", quiesced=False)

    root = node("base", 1, [
        node("branch-a", 2, [node("checkpoint", 3)]),
        node("branch-b", 4, [node("checkpoint", 5)]),
    ])
    return N(name="zbox-35", snapshot=N(rootSnapshotList=[root], currentSnapshot=None))


def test_a_snapshot_is_found_by_id_or_by_path():
    """Two spellings that always mean one node, and the tree prints both."""
    from zcli_vsphere.storage import find_snapshot, snapshot_nodes

    vm = _snapshot_tree()
    assert [path for path, _sid, _n in snapshot_nodes(vm)] == [
        "/base", "/base/branch-a", "/base/branch-a/checkpoint",
        "/base/branch-b", "/base/branch-b/checkpoint"]

    path, snapshot_id, _node = find_snapshot(vm, "#3")
    assert (path, snapshot_id) == ("/base/branch-a/checkpoint", 3)
    assert find_snapshot(vm, "5")[0] == "/base/branch-b/checkpoint", "a bare number is an id"
    assert find_snapshot(vm, "/base/branch-b/checkpoint")[1] == 5
    assert find_snapshot(vm, "branch-a")[1] == 2, "a name that matches once is enough"


def test_a_name_that_matches_two_snapshots_is_refused_with_both():
    """The reason ids exist here at all. vSphere allows two children of one parent to carry
    the same name, so resolving `checkpoint` by taking the first match deletes a node
    somebody did not name — and they find out when they try to go back."""
    import pytest

    from zcli_vsphere.errors import Ambiguous, NotFound
    from zcli_vsphere.storage import find_snapshot

    vm = _snapshot_tree()
    with pytest.raises(Ambiguous) as caught:
        find_snapshot(vm, "checkpoint")
    # Bare ids, not `#3`/`#5`: `#` opens a comment in a shell, so the fix a user is told to
    # run has to paste cleanly. `#3` is still accepted as input (below); it is just not
    # what the message prints.
    assert {candidate[0] for candidate in caught.value.candidates} == {"3", "5"}
    assert (caught.value.hint or "").endswith("3, 5")

    with pytest.raises(NotFound):
        find_snapshot(vm, "no-such-snapshot")
    with pytest.raises(NotFound):
        find_snapshot(vm, "#99")
    with pytest.raises(NotFound):
        find_snapshot(vm, "99")  # bare, the way ids are printed


def test_a_snapshot_taken_with_memory_says_so_when_it_is_read():
    """`state` is the power state the snapshot was taken in, which is how a reader tells a
    resumable snapshot from a crash-consistent one — the flag itself is not stored."""
    from types import SimpleNamespace as N

    from zcli_vsphere.storage import _walk_tree

    tree = N(currentSnapshot=None, rootSnapshotList=[
        N(name="mid-flight", id=1, childSnapshotList=[], snapshot=N(),
          createTime=None, state="poweredOn", description="", quiesced=True)])
    snap = _walk_tree(tree)[0]
    assert snap.has_memory and snap.quiesced
    assert snap.snapshot_id == 1 and snap.path == "/mid-flight"


def test_a_host_row_in_the_networks_lens_reads_dash_not_a_count():
    """The Networks lens draws host→switch→portgroup, so a host is a parent row rendered
    through the network columns. HOSTS and VMS count a *network's* hosts and VMs — neither
    means anything of a host — so a host row reads `—`, not `0` and its own VM count, which
    answer a different question. Portgroup rows still show the counts."""
    from zcli_vsphere import objects, theme

    cols = {col.header: col for col in objects.NETWORK.columns}
    host = {"tag": "h", "name": "esxi11", "host": [], "vm": ["vm-1", "vm-2"]}
    pg = {"tag": "pg", "name": "lab-isolated", "host": ["h1", "h2", "h3"], "vm": ["vm-1"]}

    assert cols["HOSTS"].get(host) == theme.DASH and cols["HOSTS"].raw(host) is None
    assert cols["VMS"].get(host) == theme.DASH and cols["VMS"].raw(host) is None
    assert cols["HOSTS"].get(pg) == "3" and cols["HOSTS"].raw(pg) == 3
    assert cols["VMS"].get(pg) == "1" and cols["VMS"].raw(pg) == 1
