"""Offline vSAN tests, replayed from anonymised captures of two real clusters — an ESA lab
and an OSA production cluster — so both extraction branches run with no live vCenter.

The OSA capture is the one that earns its keep: it carries the *empty storage-pool beside
real disk groups* shape that made a pure-OSA cluster read as ``mixed``, so these pin that
fix where a lab with only ESA hardware never could.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from zcli_vsphere import vsan

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).parent / "fixtures"


def _phys(disk: dict) -> NS:
    """A HostScsiDisk as the extraction reads it: name plus block geometry. ``blockSize`` of
    1 makes ``block × blockSize`` reproduce the captured byte size exactly."""
    return NS(displayName=disk["name"], canonicalName=disk["canonical"],
              capacity=NS(block=disk["capacity_bytes"], blockSize=1))


def _host_info(entry: dict) -> NS:
    """The ``VsanManagedDisksInfo`` a host answers with — ESA storage pools or OSA disk
    groups, and for OSA the empty ``storagePools`` container the real API includes."""
    if entry["shape"] == "ESA":
        spds = [NS(disk=_phys(d), diskType=d["diskType"], isMounted=d["mounted"],
                   error=(RuntimeError() if d["error"] else None))
                for d in entry["pool_disks"]]
        return NS(storagePools=[NS(storagePoolDisks=spds)],
                  vSANDiskMapInfo=[], vSANDirectDisks=[])
    maps = [NS(mapping=NS(ssd=_phys(g["cache"]) if g["cache"] else None,
                          nonSsd=[_phys(d) for d in g["capacity"]]))
            for g in entry["diskGroups"]]
    pools = [NS(storagePoolDisks=[])] if entry.get("empty_pool") else []
    return NS(storagePools=pools, vSANDiskMapInfo=maps, vSANDirectDisks=[])


def _mos_for(fixture: dict) -> dict:
    infos = {h["name"]: _host_info(h) for h in fixture["hosts"]}
    h = fixture["health"]
    health = NS(overallHealth=h["overall"],
                groups=[NS(groupName=g["name"], groupHealth=g["health"],
                           groupTests=[NS(testName=t["name"], testHealth=t["health"],
                                          testShortDescription=t["reason"])
                                       for t in g.get("tests", [])])
                        for g in h["groups"]])
    cap = fixture["capacity"]
    space = NS(
        totalCapacityB=cap["total_bytes"], freeCapacityB=cap["free_bytes"],
        spaceOverview=NS(physicalUsedB=cap.get("physical_used_bytes", 0)),
        efficientCapacity=NS(esaDedupSpaceSaving=cap.get("dedup_saving_bytes", 0),
                             esaCompressionSpaceSaving=cap.get("compression_saving_bytes", 0)),
        spaceDetail=NS(spaceUsageByObjectType=[
            NS(objType=entry["obj_type"], usedB=entry["used_bytes"])
            for entry in cap.get("by_type", [])]))
    rs = fixture["resync"]
    resync = NS(totalObjectsToSync=rs["objects"], totalBytesToSync=rs["remaining_bytes"],
                totalRecoveryETA=rs["eta_seconds"])
    return {
        "vsan-cluster-health-system": NS(
            VsanQueryVcClusterHealthSummary=lambda cluster, fetchFromCache: health),
        "vsan-cluster-space-report-system": NS(VsanQuerySpaceUsage=lambda cluster: space),
        "vsan-cluster-object-system": NS(QuerySyncingVsanObjectsSummary=lambda cluster: resync),
        "vsan-disk-management-system": NS(QueryVsanManagedDisks=lambda host: infos[host.name]),
    }


def _cluster(fixture: dict) -> NS:
    return NS(name=fixture["cluster"],
              configurationEx=NS(vsanConfigInfo=NS(enabled=True)),
              host=[NS(name=h["name"]) for h in fixture["hosts"]])


def _replay(name: str, monkeypatch) -> NS:
    fixture = json.loads((FIXTURES / f"vsan-{name}.json").read_text())
    monkeypatch.setattr(vsan, "_mos", lambda session: _mos_for(fixture))
    return NS(fixture=fixture, cluster=_cluster(fixture), session=object())


def _expected_disks(fixture: dict) -> int:
    total = 0
    for host in fixture["hosts"]:
        total += len(host.get("pool_disks", []))
        for group in host.get("diskGroups", []):
            total += (1 if group["cache"] else 0) + len(group["capacity"])
    return total


@pytest.fixture(params=["esa", "osa"])
def replay(request, monkeypatch) -> NS:
    return _replay(request.param, monkeypatch)


def test_health_matches_the_captured_cluster(replay):
    report = vsan.health(replay.session, replay.cluster)
    assert report.overall == replay.fixture["health"]["overall"]
    assert [g.health for g in report.groups] == \
        [g["health"] for g in replay.fixture["health"]["groups"]]


def test_health_carries_the_reason_for_a_non_green_check(replay):
    """A group that is not green names its failing checks, each with vCenter's reason — the
    finding an operator can act on, rather than a bare colour."""
    report = vsan.health(replay.session, replay.cluster)
    by_name = {g["name"]: g for g in replay.fixture["health"]["groups"]}
    for group in report.groups:
        if by_name[group.name]["health"] != "green":
            assert group.checks, f"{group.name} is not green but names no check"
            assert all(check.reason for check in group.checks)
    attention = report.attention()
    assert attention and all(check.reason for _group, check in attention)


def test_cluster_rows_carry_the_reason(replay):
    """The summary both surfaces share (the cluster page and `cluster info`) names the
    failing check and its reason, not only a colour — so a yellow is explained, not just
    shown."""
    from zcli_vsphere import pageview

    rows = pageview.vsan_cluster_rows(replay.session, replay.cluster)
    text = " ".join(value.plain if hasattr(value, "plain") else str(value)
                    for _label, value, _colour in rows)
    for _group, check in vsan.health(replay.session, replay.cluster).attention():
        assert check.name in text
        assert not check.reason or check.reason in text


def test_capacity_matches_the_capture(replay):
    cap = vsan.capacity(replay.session, replay.cluster)
    assert cap.total_bytes == replay.fixture["capacity"]["total_bytes"]
    assert cap.free_bytes == replay.fixture["capacity"]["free_bytes"]
    assert cap.used_bytes == cap.total_bytes - cap.free_bytes
    assert 0.0 <= cap.used_fraction <= 1.0


def test_capacity_breaks_down_by_object_type(replay):
    """Capacity is more than one number: the breakdown by object type, what is physically on
    disk after dedup/compression, and what those two saved."""
    cap = vsan.capacity(replay.session, replay.cluster)
    assert cap.by_type, "the space report lists usage by object type"
    assert cap.by_type == sorted(cap.by_type, key=lambda entry: -entry.used_bytes)
    assert cap.by_type[0].obj_type == "vdisk"
    assert cap.physical_used_bytes > 0
    assert cap.saving_bytes > 0 and cap.saving_ratio > 1.0


def test_the_balance_table_expands_to_individual_disks(monkeypatch):
    """`b` on the cluster page expands the vSAN balance table — and the expansion is the
    individual capacity disks, fullest first, not just the group the spread already summed."""
    from zcli_vsphere import inventory, pageview
    from zcli_vsphere import storage as storage_info

    host = storage_info.HostDisks(host="esx-01", disks=2, capacity=200, used=77,
                                  percents=[22.0, 55.0])
    host.breakdown["pool"] = storage_info.DiskGroup(
        uuid="pool", disks=2, capacity=200, used=77, percents=[22.0, 55.0],
        disk_list=[storage_info.BalanceDisk("naa.low", 100, 22),
                   storage_info.BalanceDisk("naa.high", 100, 55)])
    monkeypatch.setattr(storage_info, "vsan_disk_balance", lambda s, h: [host])
    monkeypatch.setattr(inventory, "only_cached", lambda: False)
    monkeypatch.setattr(pageview, "cluster_hosts", lambda s, c: [{"name": "esx-01"}])

    collapsed = pageview._vsan_balance_rows(object(), {"name": "cl"}, esa=True, width=120)
    expanded = pageview._vsan_balance_rows(object(), {"name": "cl"}, esa=True, width=120,
                                           expanded=True)
    text = "\n".join(value.plain if hasattr(value, "plain") else str(value)
                     for _label, value, _colour in expanded)
    assert len(expanded) > len(collapsed), "expanding adds the per-disk rows"
    assert "naa.low" in text and "naa.high" in text
    assert "22%" in text and "55%" in text


def test_disks_arrive_in_groups(replay):
    """A disk belongs to a disk group (OSA) or a storage pool (ESA); the report keeps that
    shape rather than flattening it, and the flat view still counts every disk."""
    report = vsan.disks(replay.session, replay.cluster)
    assert report.groups and all(group.disks for group in report.groups)
    assert len(report.disks) == sum(len(group.disks) for group in report.groups)
    assert {group.kind for group in report.groups} <= {"disk group", "storage pool"}


def test_resync_reads_active_from_the_object_count(replay):
    res = vsan.resync(replay.session, replay.cluster)
    assert res.objects == replay.fixture["resync"]["objects"]
    assert res.active is (res.objects > 0)


def test_disks_report_the_captured_count(replay):
    report = vsan.disks(replay.session, replay.cluster)
    assert len(report.disks) == _expected_disks(replay.fixture)
    assert all(d.name and d.tier for d in report.disks)


def test_architecture_is_read_from_the_disks_not_the_container(replay):
    """The regression: an OSA host answers with an *empty* ``storagePools`` list beside its
    disk groups, and architecture keyed off that container's presence read a pure-OSA
    cluster as ``mixed``. Both captures must name their own architecture."""
    report = vsan.disks(replay.session, replay.cluster)
    assert report.architecture == replay.fixture["architecture"]


def test_osa_splits_cache_and_capacity_tiers(monkeypatch):
    """OSA disk groups are one cache SSD and N capacity disks each — the production capture
    is four hosts of four groups, so sixteen cache and eighty capacity."""
    replay = _replay("osa", monkeypatch)
    tiers = Counter(d.tier for d in vsan.disks(replay.session, replay.cluster).disks)
    assert tiers["cache"] == 16
    assert tiers["capacity"] == 80


def test_a_non_vsan_cluster_is_refused_by_name():
    cluster = NS(name="plain-cluster", configurationEx=NS(vsanConfigInfo=None))
    with pytest.raises(vsan.NotAVsanCluster, match="plain-cluster"):
        vsan.health(object(), cluster)


def test_the_shared_cluster_section_both_surfaces_read(replay):
    """`pageview.vsan_cluster_rows` is the one summary the cluster page and `cluster info`
    both draw. Covered from the captures so the section feeding two surfaces is tested with
    no live env — the lab is not always there to render it against."""
    from zcli_vsphere import pageview

    rows = {label: value for label, value, _style in
            pageview.vsan_cluster_rows(replay.session, replay.cluster)}
    assert rows["health"] == replay.fixture["health"]["overall"]
    assert "%" in str(rows["capacity"])
    assert rows["resync"] == "none"
    assert str(rows["disks"]).endswith(replay.fixture["architecture"])


def test_the_shared_section_is_empty_off_a_vsan_cluster():
    from zcli_vsphere import pageview

    cluster = NS(name="plain", configurationEx=NS(vsanConfigInfo=None))
    assert pageview.vsan_cluster_rows(object(), cluster) == []


def test_the_vsan_cli_renders_the_domain_layer_offline(monkeypatch):
    """The command surface with no vCenter in reach: the domain calls are stubbed with the
    captured shapes and the CLI must resolve the cluster from the recorded estate, render
    them, and answer `--json`."""
    import json as _json

    from tests.clirun import OK, invoke
    from zcli_vsphere.demo import DemoSession

    monkeypatch.setattr(vsan, "health", lambda s, c: vsan.Health(
        "osa-cluster", "red", [vsan.HealthGroup("Physical disk", "red")]))
    monkeypatch.setattr(vsan, "disks", lambda s, c: vsan.DisksReport(
        "osa-cluster", "OSA", [vsan.DiskGroup("esx-01", "disk group", [
            vsan.Disk("esx-01", "cache disk", "cache", 1 << 40, "mounted")])]))

    result, out = invoke(monkeypatch, ["--json", "vsan", "health"], session=DemoSession())
    assert result.exit_code == OK, out
    assert _json.loads(out)["overall"] == "red"

    result, out = invoke(monkeypatch, ["vsan", "disks"], session=DemoSession())
    assert result.exit_code == OK, out
    assert "OSA" in out and "cache disk" in out
