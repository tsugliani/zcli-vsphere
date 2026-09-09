"""Storage policies, read the way an operator reads them.

The rule dictionaries below are verbatim from a service-provider vCenter's SPBM — the
policies vSphere ships with plus the ones a Kubernetes install adds. A policy is the
answer to "why does a 50 GB VM occupy 100 GB", so getting the arithmetic wrong is not a
cosmetic bug: quoting "2 copies" for an erasure-coded policy overstates its cost by half.
"""

from __future__ import annotations

import pytest

from zcli_vsphere.storage import GB, Policy

pytestmark = pytest.mark.unit

VSAN_DEFAULT = {
    "hostFailuresToTolerate": "1", "stripeWidth": "1", "forceProvisioning": "False",
    "proportionalCapacity": "0", "cacheReservation": "0",
}
KUBERNETES = {
    "cacheReservation": "0", "checksumDisabled": "False", "forceProvisioning": "False",
    "hostFailuresToTolerate": "1", "iopsLimit": "0", "proportionalCapacity": "0",
    "replicaPreference": "RAID-1 (Mirroring) - Performance", "stripeWidth": "2",
}
STRETCHED_RAID5 = {
    "cacheReservation": "0", "forceProvisioning": "False", "hostFailuresToTolerate": "1",
    "proportionalCapacity": "0",
    "replicaPreference": "RAID-5/6 (Erasure Coding) - Capacity",
    "storageType": "Allflash", "stripeWidth": "1", "subFailuresToTolerate": "1",
}
MANAGEMENT_LARGE = {
    "hostFailuresToTolerate": "2", "proportionalCapacity": "100",
    "replicaPreference": "RAID-1 (Mirroring) - Performance",
}


def labels(policy: Policy) -> list[str]:
    return [text for text, _kind in policy.tags()]


def test_the_default_policy_reads_as_three_facts():
    policy = Policy("vSAN Default Storage Policy", VSAN_DEFAULT)

    assert labels(policy) == ["FTT=1", "RAID-1 · 2 copies", "thin"]
    assert policy.factor == 2.0
    # Rules sitting at their default are left out: a page read to answer "why is this
    # taking so much space" should not have to be scanned past.
    assert "stripe 1" not in labels(policy)
    assert "cache 0%" not in labels(policy)


def test_a_rule_above_its_default_appears():
    assert "stripe 2" in labels(Policy("kubernetes-sp-FTT1", KUBERNETES))


def test_erasure_coding_is_not_quoted_as_copies():
    """FTT=1 under RAID-5 is 3+1 parity, not two whole replicas. Calling it "2 copies"
    would overstate what the VM costs the datastore by half."""
    policy = Policy("vSAN Stretched ESA Default Policy - RAID5", STRETCHED_RAID5)

    assert policy.raid == "RAID-5"
    assert not policy.mirrored
    assert round(policy.factor, 2) == 1.33
    assert labels(policy) == ["FTT=1", "RAID-5 · 1.33× capacity", "site FTT=1", "thin",
                              "all-flash"]

    # The same preference at FTT=2 is RAID-6, which is 4+2.
    raid6 = Policy("x", {**STRETCHED_RAID5, "hostFailuresToTolerate": "2"})
    assert raid6.raid == "RAID-6"
    assert raid6.factor == 1.5


def test_mirroring_is_assumed_when_the_policy_does_not_say():
    """vSAN's own default is mirroring, and the default policy states no preference."""
    policy = Policy("vSAN Default Storage Policy", VSAN_DEFAULT)

    assert policy.raid is None and policy.mirrored
    assert policy.protection() == "RAID-1 · 2 copies"


def test_reservation_is_named_rather_than_shown_as_a_percentage():
    assert "thick" in labels(Policy("Management Storage Policy - Large", MANAGEMENT_LARGE))
    assert "thin" in labels(Policy("x", {**MANAGEMENT_LARGE, "proportionalCapacity": "0"}))
    assert "25% reserved" in labels(
        Policy("x", {**MANAGEMENT_LARGE, "proportionalCapacity": "25"}))


def test_what_trades_away_a_guarantee_is_flagged_as_such():
    """Force provisioning and disabled checksums both buy something at a cost, and the
    cost only shows up later — as a non-compliant object, or as corruption nobody caught.
    """
    policy = Policy("x", {**VSAN_DEFAULT, "forceProvisioning": "True",
                          "checksumDisabled": "True"})

    warned = {text for text, kind in policy.tags() if kind == "warn"}
    assert warned == {"force-provisioned", "checksum off"}


def test_an_empty_policy_says_nothing_rather_than_guessing():
    policy = Policy("VVol No Requirements Policy", {})

    assert labels(policy) == []
    assert policy.factor == 1.0
    assert policy.summary() == "VVol No Requirements Policy"


def storage_for(**kw):
    from zcli_vsphere.storage import VmStorage

    return VmStorage(**kw)


def test_an_auto_managed_policy_is_measured_rather_than_shrugged_at():
    """Reported against vSAN ESA: a 50 GB thick disk reading `78.5 GB of 50.0 GB · 100%`,
    a maximum with 28.4 GB of "other objects" in it, and a policy line that was a name and
    nothing else — on the question *is my data safe*.

    ESA's auto-policy carries one rule: that the cluster decides. So the protection is not
    readable from the policy at all. It is *measurable* where every disk is thick — the
    object is fully allocated, so what it occupies over what it was given is the factor —
    and a factor names a scheme.
    """
    from zcli_vsphere.storage import Policy, VmStorage, schemes_for

    GB = 1024 ** 3
    auto = Policy(name="cl01 - Optimal Datastore Default Policy - AutoRAID",
                  rules={"autoManagedRAID": "True"})
    assert auto.auto_managed
    assert auto.ftt is None and auto.factor == 1.0, "it states nothing, and says so"
    assert ("auto-managed RAID", "plain") in auto.tags(), (
        "a policy that delegates the decision must still say that it did")

    thick = VmStorage(configured=50 * GB, committed=int(78.5 * GB), disk_bytes=int(78.5 * GB),
                      all_thick=True, disks=1, policy=auto, layout_read=True)
    assert round(thick.measured_factor, 2) == 1.57
    # Which is what the page divides by, so the guest-side figure is the allocation again.
    assert round(thick.written / GB, 1) == 50.0
    assert thick.written_pct == 100.0, "a thick disk is fully allocated, and that is 100%"

    # Named, and narrowed by the cluster: 1.5× is RAID-5 (2+1) on three hosts and
    # RAID-6 (4+2) on six, and three hosts cannot be running the second.
    assert thick.schemes(hosts=3) == [("RAID-5 (2+1)", "survives one host failure")]
    assert len(thick.schemes(hosts=8)) == 2, "at eight hosts the number cannot tell them apart"

    # And the overhead is named in the maximum rather than falling into "other objects".
    labels = [what for what, _amount, _part in thick.ceiling_terms()]
    assert labels[0] == "disks (50.0 GB × 1.57)", labels
    assert "other objects" not in labels, labels

    # A thin disk cannot be measured this way — its occupancy is the fill and the factor
    # multiplied together — and the answer is to say so rather than to guess.
    thin = VmStorage(configured=50 * GB, committed=5 * GB, disk_bytes=5 * GB,
                     all_thick=False, disks=1, policy=auto, layout_read=True)
    assert thin.measured_factor == 0.0 and thin.schemes(hosts=3) == []

    # The table is a closed set with a window, not a lookup: naming the wrong scheme is
    # worse than naming none.
    assert schemes_for(2.0, hosts=3) == [("RAID-1 · 2 copies", "survives one host failure")]
    assert schemes_for(1.75, hosts=3) == [], "nothing costs 1.75×"


def test_the_maximum_is_explained_rather_than_asserted():
    """The real case that prompted this: three thin disks totalling 28 GB on a VM with
    48 GB of memory, reporting a 104.4 GB maximum. Two thirds of that figure is not disk
    growth at all — 56 GB is the disks mirrored, 48 GB is the swap object — and the label
    said "if the thin disks fill", which was wrong by half.
    """
    info = storage_for(
        configured=28 * GB, committed=int(5.15 * GB), uncommitted=int(99.27 * GB),
        memory=48 * GB, powered_on=True,
        policy=Policy("vSAN Default Storage Policy", VSAN_DEFAULT),
    )

    assert round(info.ceiling / GB, 1) == 104.4
    labels = [what for what, _amount, _part in info.ceiling_terms()]
    amounts = {what: amount for what, amount, _part in info.ceiling_terms()}

    # "copies" only where the factor *is* copies: a mirror keeps two, and erasure coding
    # at 1.33 keeps no whole second copy of anything.
    assert labels[0] == "disks (28.0 GB × 2 copies)"
    assert amounts["disks (28.0 GB × 2 copies)"] == 56 * GB
    assert amounts["swap"] == 48 * GB
    # Whatever vCenter counts that this cannot attribute is named, not dropped: the terms
    # have to add up to the total or the line is just a different lie.
    assert sum(amounts.values()) == info.ceiling


def test_swap_is_only_there_while_the_vm_is_running():
    """vSphere creates the swap object at power-on and removes it at power-off, which is
    why the same VM's maximum drops when you stop it."""
    running = storage_for(configured=10 * GB, committed=10 * GB, memory=8 * GB,
                          powered_on=True)
    stopped = storage_for(configured=10 * GB, committed=10 * GB, memory=8 * GB)

    assert running.swap == 8 * GB
    assert stopped.swap == 0
    assert "swap" not in [what for what, _a, _p in stopped.ceiling_terms()]


def test_reserved_memory_does_not_swap():
    """A fully reserved VM has no swap object at all — which is exactly what the provider's
    edge appliances show, and why their maximum equals their disks."""
    info = storage_for(configured=196 * GB, committed=196 * GB,
                       memory=8 * GB, reservation=8 * GB, powered_on=True)

    assert info.swap == 0
    assert info.ceiling_terms() == [("disks", 196 * GB, "disks")]


def test_a_policy_that_keeps_one_copy_multiplies_by_nothing():
    info = storage_for(configured=100 * GB, committed=100 * GB, powered_on=False)

    assert info.ceiling_terms() == [("disks", 100 * GB, "disks")]


def test_swap_is_not_claimed_where_the_arithmetic_does_not_support_it():
    """On vSAN vCenter counts the swap object in `uncommitted`; on NFS and VMFS it does
    not. Asserting it either way produced a term of minus twenty-one gigabytes on the lab
    — a sum that does not add up is a different lie from the one it replaced.
    """
    nfs = storage_for(configured=741 * GB, committed=62 * GB,
                      uncommitted=(741 - 62) * GB, memory=21 * GB, powered_on=True)

    assert nfs.swap == 21 * GB, "the VM does have a swap file"
    assert nfs.ceiling_terms() == [("disks", 741 * GB, "disks")], "but it is not in the total"
    assert sum(amount for _what, amount, _part in nfs.ceiling_terms()) <= nfs.ceiling


def test_the_bar_shows_the_disks_and_not_the_swap_file():
    """"How full are the disks" is a question about disks. On a VM with more memory than
    disk — every nested ESXi host, for one — the swap object is the majority of every
    other figure vSphere reports, and it has no business in that bar.

    Measured from the file layout rather than modelled: vSphere reports a vSAN disk under
    `diskDescriptor` and a VMFS or NFS one under `diskExtent`.
    """
    info = storage_for(configured=28 * GB, committed=int(5.15 * GB),
                       disk_bytes=int(4.69 * GB), swap_bytes=48 * GB,
                       other_bytes=int(0.3 * GB), layout_read=True,
                       memory=48 * GB, powered_on=True)

    assert info.on_datastore == int(4.69 * GB), "the disk files alone"
    assert info.swap == 48 * GB, "which is not part of that figure"


def test_a_measured_zero_is_not_a_missing_measurement():
    """On NFS the swap file is sparse and vSphere reports it as nothing — which is also
    how it counts it in the ceiling. Falling back to the model there invented 21 GB."""
    measured = storage_for(memory=21 * GB, powered_on=True, layout_read=True,
                           disk_bytes=62 * GB)
    unreadable = storage_for(memory=21 * GB, powered_on=True, disk_bytes=0)

    assert measured.swap == 0
    assert unreadable.swap == 21 * GB, "modelled only where nothing could be measured"
    # And with no layout at all the written figure falls back to what vCenter totals.
    assert storage_for(committed=9 * GB).written == 9 * GB


def test_usage_is_the_guest_view_and_never_passes_a_hundred_per_cent():
    """vSphere reports disk usage as datastore space, so under FTT=1 a VM whose thin disks
    are full reports twice its allocation: 872 GB of disks reading 1.7 TB, which as a
    percentage is 194% and as a sentence is nonsense.

    The real VM this came from reads 97% once the replication is divided back out, which
    is what a nearly-full set of thin disks should read.
    """
    full = storage_for(
        configured=872 * GB, disk_bytes=1691 * GB, layout_read=True,
        policy=Policy("vSAN Default Storage Policy", VSAN_DEFAULT),
    )

    assert full.on_datastore == 1691 * GB, "what the datastore holds, replicas included"
    assert round(full.written / GB) == 846, "what the guest wrote"
    assert 96 <= full.written_pct <= 98

    # And a figure that would still exceed the allocation is clamped rather than shown:
    # a thin disk cannot hold more than it was given, so anything above is another object.
    with_snapshots = storage_for(
        configured=100 * GB, disk_bytes=260 * GB, layout_read=True,
        policy=Policy("x", VSAN_DEFAULT),
    )
    assert with_snapshots.written_pct == 100.0

    # On a datastore that keeps one copy the two figures are the same number.
    nfs = storage_for(configured=300 * GB, disk_bytes=46 * GB, layout_read=True)
    assert nfs.written == nfs.on_datastore


def test_every_part_says_which_part_it_is():
    """The surfaces colour by part, so the part has to come from here — otherwise the CLI
    and the TUI each decide what a swap term looks like and they drift."""
    info = storage_for(configured=28 * GB, committed=int(5.15 * GB),
                       uncommitted=int(99.27 * GB), memory=48 * GB, powered_on=True,
                       policy=Policy("vSAN Default Storage Policy", VSAN_DEFAULT))

    assert [part for _what, _amount, part in info.ceiling_terms()] == [
        "disks", "swap", "other",
    ]


class Unit:
    def __init__(self, *keys):
        self.fileKey = list(keys)


class Chain:
    def __init__(self, key, *units):
        self.key, self.chain = key, list(units)


class File:
    def __init__(self, key, size, kind="diskDescriptor"):
        self.key, self.size, self.type = key, size, kind
        self.name = f"[ds] vm/file{key}.vmdk"


class Layout:
    def __init__(self, files, disks, snapshots=()):
        self.file, self.disk, self.snapshot = files, disks, list(snapshots)


def test_a_redo_log_is_not_disk_growth():
    """A real VM here has a 52 GB base disk under a 131 GB redo log. Counted as disk usage
    it reads as a VM that has written two and a half times its own allocation; counted as
    what it is, it reads as a snapshot nobody has deleted since last August.
    """
    from zcli_vsphere.storage import _disk_chains

    layout = Layout(
        files=[File(1, 52 * GB), File(2, 131 * GB), File(3, 2 * GB)],
        disks=[Chain(2000, Unit(1), Unit(2)), Chain(2001, Unit(3))],
    )
    base, delta = _disk_chains(layout)

    assert base == {1, 3}, "the flat files the VM was created with"
    assert delta == {2}, "and the log stacked on top by a snapshot"


def test_a_snapshot_is_a_part_of_the_maximum_like_swap_is():
    """Figures from the VM that prompted this: 580 GB of thin disks under a 131 GB redo
    log, on vSAN at FTT=1, with 44 GB of swap."""
    info = storage_for(configured=580 * GB, committed=230 * GB, uncommitted=1134 * GB,
                       disk_bytes=55 * GB, snapshot_bytes=131 * GB, swap_bytes=44 * GB,
                       layout_read=True, snapshots=[object()],
                       policy=Policy("vSAN Default Storage Policy", VSAN_DEFAULT))

    parts = {part: amount for _what, amount, part in info.ceiling_terms()}
    assert parts["disks"] == 1160 * GB, "the allocation, mirrored"
    assert parts["snapshots"] == 131 * GB
    assert parts["swap"] == 44 * GB
    assert sum(parts.values()) == info.ceiling, "and the terms add up"

    # The bar is the disks alone: without the split it would read 55 + 131 GB of writes
    # against a 580 GB allocation, which is a snapshot being reported as disk growth.
    assert round(info.written / GB) == 28, "55 GB of base disk, halved by the mirror"


def test_a_thin_mirrored_disk_does_not_make_the_maximum_smaller_than_its_disks():
    """The bug the mixed-policy demo surfaced: a thin FTT=1 disk's replica is not reserved
    until it is written, so vCenter's ceiling counts one copy — 16.5 GB for two 8 GB disks —
    while the per-disk sum counts the mirror at 24 GB. The maximum read "24 GB disks =
    16.5 GB", a total smaller than its own first term, and the trailing terms fell off a
    negative remainder. The ceiling is lifted to the replicated disks plus the non-disk
    overhead now, so nothing is dropped and the terms add up.
    """
    mirror = Policy("vSAN Default Storage Policy", VSAN_DEFAULT)   # FTT=1, ×2
    single = Policy("nfs-standard", {})                            # a tag policy, ×1
    info = storage_for(configured=16 * GB, committed=GB // 2, uncommitted=16 * GB,
                       disk_specs=[(8 * GB, mirror), (8 * GB, single)])

    assert info.per_disk_replicated == 24 * GB               # 8×2 + 8×1
    assert info.ceiling >= 24 * GB                           # never below the disks term
    parts = {part: amount for _what, amount, part in info.ceiling_terms()}
    assert parts["disks"] == 24 * GB and "other" in parts    # the mixed sum, plus overhead
    assert sum(parts.values()) == info.ceiling               # and the terms add up


def test_a_partition_is_hosts_disagreeing_about_who_is_in_the_cluster():
    """The condition that halves your availability while every VM keeps running. Every
    node should see every other; one that sees fewer is on the wrong side of it."""
    from zcli_vsphere.storage import VsanNode, VsanStatus

    whole = VsanStatus(nodes=[VsanNode(host=f"esxi1{n}", health="healthy", members=3)
                              for n in range(3)])
    assert whole.healthy and not whole.partitioned

    split = VsanStatus(nodes=[
        VsanNode(host="esxi11", health="healthy", members=2),
        VsanNode(host="esxi12", health="healthy", members=2),
        VsanNode(host="esxi13", health="healthy", members=1),
    ])
    assert split.partitioned, "two nodes see each other, the third sees only itself"

    # And the subtler one: every node agrees, and agrees on the wrong number.
    short = VsanStatus(nodes=[VsanNode(host=f"esxi1{n}", health="healthy", members=2)
                              for n in range(3)])
    assert short.partitioned

    assert not VsanStatus(nodes=[VsanNode(host="a", health="unreachable")]).healthy


def test_resync_bytes_are_read_from_whichever_field_this_release_uses():
    """The shape of a syncing object has changed across vSAN releases. Recognising none of
    them and reporting nothing is honest; guessing at a total is not."""
    from zcli_vsphere.storage import _resync_bytes

    assert _resync_bytes({"a": {"bytesToSync": 100}, "b": {"bytesToSyncTotal": 50}}) == 150
    assert _resync_bytes({"a": {"components": {"c1": {"bytesToSync": 7}}}}) == 7
    assert _resync_bytes({"a": {"somethingElse": 1}}) == 0
    assert _resync_bytes({}) == 0


def test_cache_devices_are_not_counted_as_capacity():
    """In OSA the cache tier holds no data, so counting it would inflate the cluster's
    capacity by the size of every SSD in it. ESA has no cache tier and every device
    counts, which is why the architecture has to be passed in."""
    import inspect

    from zcli_vsphere import storage

    source = inspect.getsource(storage.vsan_status)
    assert "esa or not d.get(\"isSsd\")" in source


def test_a_datastore_is_broken_down_by_what_the_space_is():
    """vSphere reports usage as one number and the vSAN SDK breaks it down by vSAN's own
    object types. This does it from the VMs instead, in categories an operator can act on:
    a snapshot can be deleted, a swap file cannot.
    """
    from zcli_vsphere.storage import Breakdown

    breakdown = Breakdown(disks=400 * GB, snapshots=50 * GB, swap=150 * GB,
                          other=1 * GB, used=735 * GB, vms=10)

    assert breakdown.attributed == 601 * GB
    assert breakdown.unattributed == 134 * GB, "vSAN's own objects, templates, overhead"

    labels = [label for label, _size, _part in breakdown.parts()]
    assert labels == ["virtual disks", "snapshots", "swap", "logs, config", "unattributed"]
    # A category with nothing in it is a row nobody needs.
    assert [label for label, _s, _p in Breakdown(disks=10, used=10).parts()] == ["virtual disks"]
    # And the parts name the same four the VM page colours, so one palette serves both.
    from zcli_vsphere import theme

    assert all(part in theme.STORAGE_PART for _l, _s, part in breakdown.parts())


def test_a_vm_on_two_datastores_is_not_counted_twice():
    """`layoutEx` names files as `[datastore] folder/file`, which is the only link back to
    where they live — and the only thing stopping a straddling VM's whole footprint being
    charged to both."""
    from zcli_vsphere.storage import _on_datastore

    class File:
        def __init__(self, name):
            self.name = name

    here = {"name": "mgmt-domain-cl01-ds-vsan01"}
    assert _on_datastore(File("[mgmt-domain-cl01-ds-vsan01] vm/vm.vmdk"), here)
    assert not _on_datastore(File("[NFS-01] vm/vm_1.vmdk"), here)
    assert not _on_datastore(File(""), here)


# ── per-disk policy: the maximum a mixed-policy VM projects ───────────────────
def test_a_disk_on_ftt0_is_counted_once_not_at_the_home_policy():
    """A VM whose home mirrors can still carry a disk on FTT=0. The maximum used to apply
    the home factor to the whole VM, charging the un-mirrored disk for a replica it does
    not keep — 16 GB × 2 where it should be 8 GB × 2 + 8 GB × 1."""
    from zcli_vsphere.storage import VmStorage

    mirror = Policy("FTT1", {"hostFailuresToTolerate": "1"})   # 2 copies
    no_ftt = Policy("FTT0", {"hostFailuresToTolerate": "0"})   # 1 copy
    assert mirror.factor == 2.0 and no_ftt.factor == 1.0

    mixed = VmStorage(configured=16 * GB, policy=mirror,
                      disk_specs=[(8 * GB, mirror), (8 * GB, no_ftt)])
    assert mixed.per_disk_replicated == 24 * GB
    # And the weighted factor the guest-side figures divide by is 1.5, not 2.
    assert mixed.replica_factor == 1.5


def test_a_uniform_vm_is_the_old_whole_vm_product():
    from zcli_vsphere.storage import VmStorage

    mirror = Policy("FTT1", {"hostFailuresToTolerate": "1"})
    uniform = VmStorage(configured=16 * GB, policy=mirror,
                        disk_specs=[(8 * GB, mirror), (8 * GB, mirror)])
    assert uniform.per_disk_replicated == 32 * GB


def test_no_per_disk_policy_falls_back_to_the_whole_vm_factor():
    from zcli_vsphere.storage import VmStorage

    mirror = Policy("FTT1", {"hostFailuresToTolerate": "1"})
    unknown = VmStorage(configured=16 * GB, policy=mirror,
                        disk_specs=[(8 * GB, None), (8 * GB, None)])
    assert unknown.per_disk_replicated == 0          # nothing known per disk
    assert unknown.replica_factor == 2.0             # so the home policy is used, as before


def test_the_maximum_term_says_mixed_when_the_disks_differ():
    from zcli_vsphere.storage import VmStorage

    mirror = Policy("FTT1", {"hostFailuresToTolerate": "1"})
    no_ftt = Policy("FTT0", {"hostFailuresToTolerate": "0"})
    mixed = VmStorage(configured=16 * GB, committed=24 * GB, uncommitted=0, policy=mirror,
                      disk_specs=[(8 * GB, mirror), (8 * GB, no_ftt)])
    label, amount, part = mixed.ceiling_terms()[0]
    assert "mixed policies" in label
    assert amount == 24 * GB and part == "disks"
