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
                groups=[NS(groupName=g["name"], groupHealth=g["health"]) for g in h["groups"]])
    cap = fixture["capacity"]
    space = NS(totalCapacityB=cap["total_bytes"], freeCapacityB=cap["free_bytes"])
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


def test_capacity_matches_the_capture(replay):
    cap = vsan.capacity(replay.session, replay.cluster)
    assert cap.total_bytes == replay.fixture["capacity"]["total_bytes"]
    assert cap.free_bytes == replay.fixture["capacity"]["free_bytes"]
    assert cap.used_bytes == cap.total_bytes - cap.free_bytes
    assert 0.0 <= cap.used_fraction <= 1.0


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
        "osa-cluster", "OSA", [vsan.Disk("esx-01", "cache disk", "cache", 1 << 40, "mounted")]))

    result, out = invoke(monkeypatch, ["--json", "vsan", "health"], session=DemoSession())
    assert result.exit_code == OK, out
    assert _json.loads(out)["overall"] == "red"

    result, out = invoke(monkeypatch, ["vsan", "disks"], session=DemoSession())
    assert result.exit_code == OK, out
    assert "OSA" in out and "cache disk" in out
