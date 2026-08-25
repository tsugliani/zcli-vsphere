"""The inventory watcher's reading of an update set.

`WaitForUpdatesEx` returns a shape that is easy to get subtly wrong, and wrong here is
invisible: a tree that redraws on every quickStats tick, or one that never redraws at all.
Both look like a working app until you watch it for a minute.

No vCenter needed — the updates are built the way the collector emits them.
"""

from __future__ import annotations

import pytest
from pyVmomi import vim

from zcli_vsphere.watch import TAGS, WATCHED, InventoryWatcher

pytestmark = pytest.mark.unit


class _Update:
    def __init__(self, *objects):
        self.filterSet = [type("F", (), {"objectSet": list(objects)})()]


def _object(obj, kind="modify"):
    return type("O", (), {"obj": obj, "kind": kind})()


def test_a_moved_vm_invalidates_the_rows_that_hold_it():
    """The reported case: a VM migrated to another vCenter stayed drawn under the source.

    Both `vm` and `tpl` — they share `vim.VirtualMachine` and are split on
    `config.template`, so a VM becoming a template has to invalidate both or it appears
    twice or not at all.
    """
    change = InventoryWatcher.digest(_Update(_object(vim.VirtualMachine("vm-1"), "leave")))

    assert change.tags == {"vm", "tpl"}
    assert change.structural, "an object leaving moves branches, not just labels"
    assert bool(change)


def test_a_property_change_is_not_structural():
    """A rename or a power-off redraws labels in place; nothing moves."""
    change = InventoryWatcher.digest(_Update(_object(vim.HostSystem("host-1"), "modify")))

    assert change.tags == {"h"}
    assert not change.structural


def test_one_update_set_collapses_to_one_rebuild():
    """A migration emits a burst — the VM leaves, arrives, changes host, changes power
    state — and each type is named once however many objects of it moved."""
    change = InventoryWatcher.digest(_Update(
        _object(vim.VirtualMachine("vm-1"), "leave"),
        _object(vim.VirtualMachine("vm-2"), "modify"),
        _object(vim.HostSystem("host-1"), "modify"),
    ))

    assert change.tags == {"vm", "tpl", "h"}
    assert change.structural


def test_an_empty_update_asks_for_nothing():
    """A wait that returns with no object updates must not redraw the tree: that is a
    poll with extra steps."""
    assert not InventoryWatcher.digest(_Update())
    assert not InventoryWatcher.digest(type("U", (), {"filterSet": []})())


def test_every_watched_type_maps_to_a_tag():
    """A type watched but not mapped would wake the app and invalidate nothing — the worst
    of both: the cost of a push and the staleness of no push."""
    assert set(WATCHED) == set(TAGS), (
        f"watched but unmapped: {set(WATCHED) - set(TAGS)}; "
        f"mapped but unwatched: {set(TAGS) - set(WATCHED)}")


def test_only_properties_the_tree_draws_are_watched():
    """`summary.quickStats` moves constantly and the explorer shows none of it. Waking the
    app for a property no branch and no label is drawn from is a poll with extra steps."""
    # What a *view* draws, not only the tree: the watcher feeds the lists too, and the
    # lists show more than a label. `host` and `vm` are the attachment columns on the
    # storage and networks lists — where a datastore is mounted and what is on a
    # portgroup — and a change to either was invisible until something else redrew the
    # screen. Reported twice from the app: a share removed from one host, and a Networks
    # lens that never moved.
    drawn = {"name", "parent", "runtime.host", "runtime.powerState", "config.template",
             "runtime.connectionState", "runtime.inMaintenanceMode", "summary.accessible",
             "host", "vm", "summary.hostMember",
             # A datastore cluster's row on the Storage view: how many datastores are in
             # it, and how full they are between them. Both move when a share is added to
             # the cluster or taken out of it, which is the change that view exists to
             # show — and the whole row is drawn from these three.
             "childEntity", "summary.capacity", "summary.freeSpace",
             # A VM being cloned is registered before it is finished and gains its
             # instance uuid at the end. The tree draws a "creating" marker from its
             # absence, so its arrival is exactly when the label has to change.
             "config.instanceUuid"}
    for kind, paths in WATCHED.items():
        for path in paths:
            assert path in drawn, f"{kind.__name__} watches {path}, which the tree does not draw"
