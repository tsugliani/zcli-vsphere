"""vSAN cluster queries: health, capacity, resync and disks.

The data comes from the vSAN management service — a second SOAP endpoint beside the one
every other command uses, reached through ``vsanapiutils`` (which pyvmomi ships itself, no
separate SDK). Two things make it awkward enough to hold behind this module rather than
call inline, both learned the hard way against a real vCenter:

- **The VMODL version has to be negotiated.** ``GetVsanVcMos`` binds a fixed default
  version, and a method added in a later vSAN release then reads as ``MethodNotFound``
  against a vCenter that in fact supports it. :func:`_mos` asks the endpoint what it speaks
  and binds that, so the same code reaches vSAN 7.0u3 through 9.x — the point of a
  retroactive API — on OSA and ESA alike.
- **Health, capacity and resync are cluster calls; the disk inventory is per host** and
  comes back as OSA disk groups *or* ESA storage pools from the same call, so one
  :func:`disks` reads both architectures.

A cluster that is not running vSAN answers nothing, so every entry point refuses one by
name rather than returning an empty shell.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .vsphere import unwrap

# The negotiated VMODL version, per vCenter host — one network round trip, then reused.
_version_cache: dict[str, str] = {}


def _vsanapiutils():
    """`vsanapiutils`, imported only when a vSAN command actually runs.

    pyvmomi ships it, but importing it at module load would tie the whole CLI's startup to
    a helper only the `vsan` group needs — and to any build that happens not to carry it.
    """
    try:
        import vsanapiutils
    except ImportError as exc:  # pragma: no cover - every supported pyvmomi ships it
        raise RuntimeError(
            "the vSAN management bindings (vsanapiutils) are not available in this "
            "pyvmomi build") from exc
    return vsanapiutils


class NotAVsanCluster(Exception):
    """A cluster named for a vSAN query is not running vSAN."""


def is_vsan(cluster) -> bool:
    """Whether a ClusterComputeResource has vSAN turned on."""
    cfg = getattr(getattr(cluster, "configurationEx", None), "vsanConfigInfo", None)
    return bool(cfg and cfg.enabled)


def _require_vsan(cluster):
    """The raw managed object behind a possible ``Cached`` proxy, validated as vSAN.

    The detail pages hold a cache, and pyVmomi type-checks every argument it serialises and
    refuses one — so unwrap here, at the edge, once, and every entry point reassigns the
    result before it reaches a vSAN call.
    """
    cluster = unwrap(cluster)
    if not is_vsan(cluster):
        raise NotAVsanCluster(f"{cluster.name} is not a vSAN cluster")
    return cluster


def _mos(session) -> dict:
    """The vSAN managed objects, bound to the version the endpoint actually speaks."""
    api = _vsanapiutils()
    host = session.si._stub.host.split(":")[0]
    version = _version_cache.get(host)
    if version is None:
        version = api.GetLatestVmodlVersion(host)
        _version_cache[host] = version
    return api.GetVsanVcMos(session.si._stub, context=None, version=version)


# ── health ───────────────────────────────────────────────────────────────────


@dataclass
class HealthCheck:
    name: str    # the individual test's name
    health: str  # green | yellow | red | info | skipped
    reason: str  # the test's short description — the plain-English why


@dataclass
class HealthGroup:
    name: str
    health: str  # green | yellow | red | info | skipped
    checks: list[HealthCheck] = field(default_factory=list)  # the non-green tests within it


@dataclass
class Health:
    cluster: str
    overall: str
    groups: list[HealthGroup]

    def attention(self) -> list[tuple[str, HealthCheck]]:
        """(group name, check) for every non-green check — what a reader has to look at.

        A colour with no finding beside it is noise; this is where the finding is, so both
        surfaces and the report can say *why* a group is not green rather than only that it
        is not.
        """
        return [(group.name, check) for group in self.groups for check in group.checks]


def health(session, cluster) -> Health:
    """The Skyline-health rollup: one overall colour and a colour per check group.

    ``fetchFromCache=True`` reads the last scheduled run rather than starting a fresh sweep,
    which is what a report or a glance wants — a full run is minutes and is the scheduler's
    job, not a CLI's.
    """
    cluster = _require_vsan(cluster)
    system = _mos(session)["vsan-cluster-health-system"]
    summary = system.VsanQueryVcClusterHealthSummary(cluster=cluster, fetchFromCache=True)
    groups = []
    for g in (summary.groups or []):
        # Only the tests that are not green: a group is flagged by the ones that failed, and
        # the healthy checks under it are the noise a reader is trying to see past.
        checks = [HealthCheck(t.testName, t.testHealth,
                              getattr(t, "testShortDescription", "") or "")
                  for t in (g.groupTests or [])
                  if t.testHealth not in ("green", "skipped")]
        groups.append(HealthGroup(g.groupName, g.groupHealth, checks))
    return Health(cluster.name, summary.overallHealth, groups)


# ── capacity ─────────────────────────────────────────────────────────────────


@dataclass
class UsageByType:
    obj_type: str
    used_bytes: int


@dataclass
class Capacity:
    cluster: str
    total_bytes: int
    free_bytes: int
    physical_used_bytes: int = 0        # bytes actually on disk, after dedup/compression
    dedup_saving_bytes: int = 0
    compression_saving_bytes: int = 0
    by_type: list[UsageByType] = field(default_factory=list)

    @property
    def used_bytes(self) -> int:
        return self.total_bytes - self.free_bytes

    @property
    def used_fraction(self) -> float:
        return self.used_bytes / self.total_bytes if self.total_bytes else 0.0

    @property
    def saving_bytes(self) -> int:
        return self.dedup_saving_bytes + self.compression_saving_bytes

    @property
    def saving_ratio(self) -> float:
        """How much dedup and compression stretch the physical bytes — 1.0 when off."""
        physical = self.physical_used_bytes
        return (physical + self.saving_bytes) / physical if physical else 1.0


def capacity(session, cluster) -> Capacity:
    """vSAN datastore capacity in full: total/free/used, what is physically on disk after
    dedup and compression, what those two saved, and the breakdown by object type."""
    cluster = _require_vsan(cluster)
    usage = _mos(session)["vsan-cluster-space-report-system"].VsanQuerySpaceUsage(cluster=cluster)
    cap = Capacity(cluster.name, int(usage.totalCapacityB), int(usage.freeCapacityB))
    overview = getattr(usage, "spaceOverview", None)
    if overview is not None:
        cap.physical_used_bytes = int(getattr(overview, "physicalUsedB", 0) or 0)
    efficient = getattr(usage, "efficientCapacity", None)
    if efficient is not None:
        cap.dedup_saving_bytes = int(getattr(efficient, "esaDedupSpaceSaving", 0) or 0)
        cap.compression_saving_bytes = int(getattr(efficient, "esaCompressionSpaceSaving", 0) or 0)
    detail = getattr(usage, "spaceDetail", None)
    if detail is not None:
        for entry in (getattr(detail, "spaceUsageByObjectType", None) or []):
            cap.by_type.append(UsageByType(str(getattr(entry, "objType", None) or "?"),
                                           int(getattr(entry, "usedB", 0) or 0)))
        cap.by_type.sort(key=lambda entry: -entry.used_bytes)
    return cap


# ── resync ───────────────────────────────────────────────────────────────────


@dataclass
class Resync:
    cluster: str
    objects: int
    remaining_bytes: int
    eta_seconds: int | None

    @property
    def active(self) -> bool:
        return self.objects > 0


def resync(session, cluster) -> Resync:
    """What vSAN is still rebuilding — objects and bytes left, with an ETA when it has one.

    Zero objects is the healthy answer and the common one; a non-zero count after a host
    left maintenance or a disk failed is the thing an operator waits on before the next
    change.
    """
    cluster = _require_vsan(cluster)
    system = _mos(session)["vsan-cluster-object-system"]
    summary = system.QuerySyncingVsanObjectsSummary(cluster=cluster)
    eta = getattr(summary, "totalRecoveryETA", None)
    return Resync(
        cluster.name,
        int(summary.totalObjectsToSync or 0),
        int(summary.totalBytesToSync or 0),
        int(eta) if eta else None,
    )


# ── disks ────────────────────────────────────────────────────────────────────


@dataclass
class Disk:
    host: str
    name: str
    tier: str  # cache | capacity | pool | direct
    capacity_bytes: int
    state: str
    encrypted: bool = False


@dataclass
class DiskGroup:
    """One OSA disk group (a cache disk over its capacity disks) or one ESA storage pool."""

    host: str
    kind: str  # "disk group" | "storage pool"
    disks: list[Disk] = field(default_factory=list)

    @property
    def capacity_bytes(self) -> int:
        """Usable capacity below the group — the cache tier is not vSAN capacity."""
        return sum(disk.capacity_bytes for disk in self.disks if disk.tier != "cache")


@dataclass
class DisksReport:
    cluster: str
    architecture: str  # OSA | ESA | mixed | none
    groups: list[DiskGroup] = field(default_factory=list)

    @property
    def disks(self) -> list[Disk]:
        """Every disk, flat — the count and the raw total are read from this."""
        return [disk for group in self.groups for disk in group.disks]


def _disk(host_name: str, phys, tier: str, state: str, encrypted: bool = False) -> Disk:
    """One physical disk. ``phys`` is a ``HostScsiDisk`` — the same type OSA and ESA hang the
    name and geometry off, so only the tier and state around it differ."""
    name = (getattr(phys, "displayName", None) or getattr(phys, "canonicalName", None)
            or getattr(phys, "vsanUuid", None) or "?")
    cap = getattr(phys, "capacity", None)  # HostDiskDimensionsLba: blocks × blockSize
    blocks, block = (getattr(cap, "block", 0) or 0), (getattr(cap, "blockSize", 0) or 0)
    return Disk(host_name, str(name), tier, int(blocks * block), state, encrypted)


def _state(disk_obj) -> str:
    if getattr(disk_obj, "error", None):
        return "error"
    return "mounted" if getattr(disk_obj, "isMounted", True) else "unmounted"


def disks(session, cluster) -> DisksReport:
    """Every physical disk vSAN owns, host by host — OSA disk groups or ESA storage pools.

    The one ``QueryVsanManagedDisks`` call returns whichever the host runs, so the
    architecture is read from which field comes back populated rather than asked for.
    """
    cluster = _require_vsan(cluster)
    system = _mos(session)["vsan-disk-management-system"]
    report = DisksReport(cluster.name, "none")
    seen_arch: set[str] = set()
    for host in cluster.host:
        info = system.QueryVsanManagedDisks(host=host)
        for pool in (getattr(info, "storagePools", None) or []):
            group = DiskGroup(host.name, "storage pool")
            for spd in (getattr(pool, "storagePoolDisks", None) or []):
                seen_arch.add("ESA")
                tier = str(getattr(spd, "diskType", None) or "pool")
                group.disks.append(_disk(host.name, spd.disk, tier, _state(spd),
                                         bool(getattr(spd, "isEncrypted", False))))
            if group.disks:
                report.groups.append(group)
        for mapping in (getattr(info, "vSANDiskMapInfo", None) or []):
            mp = getattr(mapping, "mapping", mapping)
            group = DiskGroup(host.name, "disk group")
            if getattr(mp, "ssd", None):
                seen_arch.add("OSA")
                group.disks.append(_disk(host.name, mp.ssd, "cache", "mounted"))
            for d in (getattr(mp, "nonSsd", None) or []):
                seen_arch.add("OSA")
                group.disks.append(_disk(host.name, d, "capacity", "mounted"))
            if group.disks:
                report.groups.append(group)
    # Architecture is read from where disks actually came, not from a container's presence:
    # an OSA host answers with an empty `storagePools` list beside its real disk groups, and
    # keying on that flipped a pure-OSA cluster to "mixed". vSANDirectDisks are left out
    # entirely — vSAN Direct is local storage for cloud-native workloads, not the vSAN
    # datastore. A cluster mid OSA→ESA migration can still legitimately show both.
    report.architecture = ("mixed" if len(seen_arch) > 1
                           else next(iter(seen_arch), "none"))
    return report
