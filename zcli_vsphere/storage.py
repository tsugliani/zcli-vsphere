"""What a VM actually occupies, and under which policy.

The numbers vSphere reports about VM storage are easy to misread, and the tool was
misreading them. ``summary.storage.committed`` is space consumed *on the datastore* —
which on vSAN includes every replica the policy demands — while the disk's own
``capacityInKB`` is what the guest sees. Dividing one by the other, or committed by
committed+uncommitted, produces a percentage that means nothing and is red for every
thick-provisioned VM.

So this module reports the three quantities separately, names them, and leaves percentages
to the one place a percentage is real: the guest filesystems, as VMware Tools reports them.

Storage policy comes from SPBM, which lives on its own endpoint (``/pbm/sdk``) and needs
the vCenter session cookie handed to it explicitly. It is queried lazily and its absence is
never an error: plenty of accounts cannot reach it.
"""

from __future__ import annotations

import contextlib
import http.cookies
import ssl
import threading
from dataclasses import dataclass, field

from pyVmomi import vim

from .log import mod
from .objects import plural

log = mod("storage")

GB = 1024**3


def _now():
    """The current time, as a seam a recording can freeze. A snapshot's `age_days` is the
    one payload field measured from now rather than stored, so `tools/json_shots.py` patches
    this to the fixture's fixed clock, and the recorded number stays put instead of gaining
    one a night."""
    import datetime as dt

    return dt.datetime.now(dt.UTC)


@dataclass
class Mount:
    """One guest filesystem, as VMware Tools sees it."""

    path: str
    capacity: int
    free: int

    @property
    def used(self) -> int:
        return max(0, self.capacity - self.free)

    @property
    def pct(self) -> float:
        return (self.used / self.capacity * 100) if self.capacity else 0.0


@dataclass
class Policy:
    name: str
    rules: dict[str, str] = field(default_factory=dict)

    @property
    def ftt(self) -> int | None:
        value = self.rules.get("hostFailuresToTolerate")
        return int(value) if value is not None and str(value).isdigit() else None

    def _int(self, key: str) -> int:
        value = self.rules.get(key)
        return int(value) if value is not None and str(value).isdigit() else 0

    @property
    def raid(self) -> str | None:
        """The RAID level this policy resolves to, or None if it does not say.

        vCenter stores the choice as a phrase — ``RAID-1 (Mirroring) - Performance`` — and
        for erasure coding the level depends on FTT: one failure is RAID-5, two is RAID-6.
        """
        preference = self.rules.get("replicaPreference") or ""
        if "RAID-5/6" in preference or "Erasure" in preference:
            return "RAID-6" if (self.ftt or 0) >= 2 else "RAID-5"
        if "RAID-1" in preference or "Mirror" in preference:
            return "RAID-1"
        return None

    @property
    def auto_managed(self) -> bool:
        """vSAN ESA's auto-policy: the cluster picks the RAID level and FTT per object.

        The only rule such a policy carries is `autoManagedRAID`, which is why a page that
        reads FTT and the replica preference showed the policy's *name* and nothing else —
        on the estate where the question "is my data safe" is hardest to answer, because
        the answer is not written down anywhere a client can read it.
        """
        return str(self.rules.get("autoManagedRAID", "")).lower() == "true"

    @property
    def mirrored(self) -> bool:
        """Mirroring is vSAN's default, so an unstated preference is mirroring."""
        return self.raid not in ("RAID-5", "RAID-6")

    @property
    def copies(self) -> int:
        """FTT=1 keeps two copies, FTT=2 keeps three — under mirroring only.

        This is the factor that explains why a 50 GB disk consumes 100 GB of a vSAN
        datastore. Erasure coding tolerates the same failures without whole replicas,
        which is what ``factor`` is for.
        """
        ftt = self.ftt
        return (ftt + 1) if ftt is not None else 1

    @property
    def factor(self) -> float:
        """Datastore capacity consumed per gigabyte of disk.

        RAID-5 is 3+1 and RAID-6 is 4+2, hence 1.33 and 1.5 — a mirror of the same FTT
        would cost twice and three times. Quoting "2 copies" for an erasure-coded policy
        would be wrong by half.
        """
        if self.raid == "RAID-5":
            return 4 / 3
        if self.raid == "RAID-6":
            return 1.5
        return float(self.copies)

    def protection(self) -> str:
        """How the policy survives a failure, in the fewest words that stay true."""
        if self.mirrored:
            return f"{self.raid or 'RAID-1'} · {self.copies} copies"
        return f"{self.raid} · {self.factor:.2f}× capacity"

    def tags(self) -> list[tuple[str, str]]:
        """The policy as short facts, each with what kind of fact it is.

        ``(text, kind)`` where kind is ``ftt``, ``raid``, ``plain`` or ``warn`` — the
        surfaces decide how a kind looks, so the CLI and the TUI cannot drift.
        Deliberately not everything SPBM returns: a rule at its default value is noise on
        a page read to answer "why is this VM taking that much space".
        """
        out: list[tuple[str, str]] = []
        if self.auto_managed:
            # Not a gap in this tool: the policy genuinely does not say. What it costs is
            # measurable, and `VmStorage.scheme` measures it.
            out.append(("auto-managed RAID", "plain"))
        if self.ftt is not None:
            out.append((f"FTT={self.ftt}", "ftt"))
            out.append((self.protection(), "raid"))
        elif self.raid:
            out.append((self.raid, "raid"))

        sub = self._int("subFailuresToTolerate")
        if sub:
            # Stretched clusters only: failures tolerated *within* a site.
            out.append((f"site FTT={sub}", "plain"))

        stripe = self._int("stripeWidth")
        if stripe > 1:
            out.append((f"stripe {stripe}", "plain"))

        if "proportionalCapacity" in self.rules:
            reserve = self._int("proportionalCapacity")
            out.append(("thin" if not reserve else
                        "thick" if reserve >= 100 else f"{reserve}% reserved", "plain"))

        cache = self._int("cacheReservation")
        if cache:
            out.append((f"cache {cache}%", "plain"))

        iops = self._int("iopsLimit")
        if iops:
            out.append((f"IOPS ≤ {iops:,}", "plain"))

        if (self.rules.get("storageType") or "").lower() == "allflash":
            out.append(("all-flash", "plain"))

        # Both of these trade a guarantee for something else, which is worth seeing before
        # you wonder why an object went non-compliant or why corruption went unnoticed.
        if self.rules.get("forceProvisioning") == "True":
            out.append(("force-provisioned", "warn"))
        if self.rules.get("checksumDisabled") == "True":
            out.append(("checksum off", "warn"))
        return out

    def summary(self) -> str:
        return "  ·  ".join([self.name] + [text for text, _kind in self.tags()])


# What a gigabyte of guest disk costs on vSAN under each scheme, and what that scheme
# survives. Erasure coding needs one host per stripe member plus the parity, which is what
# `hosts` is: a factor of 1.5 is RAID-5 (2+1) on a small cluster and RAID-6 (4+2) on a
# large one, and nothing else about the number tells them apart.
# The minimums are Broadcom's, not this tool's arithmetic: ESA's RAID-5 (4+1) needs six
# hosts rather than the five its stripe suggests.
# https://techdocs.broadcom.com/us/en/vmware-cis/vcf/vcf-9-0-and-later/9-1/vsan-deployment-administration-and-monitoring/administering-vmware-vsan/increasing-space-efficiency-in-a-vsan-cluster/using-raid-5-6-erasure-coding-in-vsan-cluster.html
RAID_SCHEMES: tuple[tuple[float, str, str, int], ...] = (
    (1.0, "no protection", "survives no host failure", 1),
    (1.25, "RAID-5 (4+1)", "survives one host failure", 6),
    (4 / 3, "RAID-5 (3+1)", "survives one host failure", 4),
    (1.5, "RAID-5 (2+1)", "survives one host failure", 3),
    (1.5, "RAID-6 (4+2)", "survives two host failures", 6),
    (2.0, "RAID-1 · 2 copies", "survives one host failure", 3),
    (3.0, "RAID-1 · 3 copies", "survives two host failures", 5),
)

# How far a measured factor may sit from a scheme's and still be that scheme. vSAN keeps a
# little metadata per object beside the data — measured at about 7% on an ESA lab — so the
# window is one-sided in practice and generous on purpose: naming the wrong scheme is worse
# than naming none.
SCHEME_TOLERANCE = 0.12


def schemes_for(factor: float, hosts: int = 0) -> list[tuple[str, str]]:
    """`(scheme, what it survives)` for every scheme a measured factor could be.

    Several, where the number cannot tell them apart, and the host count narrows it: a
    cluster of three cannot be running RAID-6, which needs six.
    """
    out = []
    for cost, scheme, survives, needs in RAID_SCHEMES:
        if abs(factor - cost) > SCHEME_TOLERANCE * cost:
            continue
        if hosts and hosts < needs:
            continue
        out.append((scheme, survives))
    return out


@dataclass
class Snapshot:
    """One node of a VM's snapshot tree."""

    name: str
    created: object  # datetime, as vSphere hands it over
    state: str  # the power state it was taken in: with memory, or not
    description: str = ""
    quiesced: bool = False
    current: bool = False
    depth: int = 0
    size: int | None = None  # None where a branched tree makes attribution a guess
    # vSphere's own number for this node, unique within the VM and stable for its life.
    # The only identifier that always says exactly one snapshot.
    snapshot_id: int = 0
    # `/Before patch/After patch`, built from the names above it. What somebody reads a
    # tree to find — and *not* unique: vSphere allows two children of one parent to carry
    # the same name, which is why `id` exists beside this and why anything destructive
    # resolves through `find_snapshot` rather than by matching a name.
    path: str = ""

    @property
    def age_days(self) -> int:
        if self.created is None:
            return 0
        return (_now() - self.created).days

    @property
    def has_memory(self) -> bool:
        return self.state == "poweredOn"


@dataclass
class VmStorage:
    configured: int = 0  # the sum of the virtual disks' declared capacities
    committed: int = 0  # what the datastore has actually given up, replicas included
    uncommitted: int = 0  # what thin disks could still grow into
    mounts: list[Mount] = field(default_factory=list)
    policy: Policy | None = None
    tools_running: bool = False
    memory: int = 0  # configured memory, which is also the size of the swap object
    reservation: int = 0  # memory the VM is guaranteed, and therefore does not swap
    powered_on: bool = False
    # Measured from layoutEx rather than modelled: what each of the VM's files actually
    # takes, per kind. vSphere reports a vSAN disk under `diskDescriptor` and a VMFS or
    # NFS one under `diskExtent`, so both count as disk.
    disk_bytes: int = 0
    swap_bytes: int = 0
    other_bytes: int = 0
    layout_read: bool = False  # whether the figures above are measured or modelled
    # Every disk thick, and how many there are: a thick disk is fully allocated on the
    # datastore, so what it *occupies* divided by what it was *given* is the policy's
    # factor, measured. A thin disk's occupancy is the fill and the factor multiplied
    # together, and no arithmetic here can separate them.
    all_thick: bool = False
    disks: int = 0
    # `(capacity bytes, policy or None)` per virtual disk. The maximum is summed from this
    # rather than the whole VM times one factor, so a disk on FTT=0 in a VM whose home
    # policy mirrors is counted once, not twice.
    disk_specs: list = field(default_factory=list)
    snapshot_bytes: int = 0  # the delta disks and state files a snapshot chain holds
    snapshots: list = field(default_factory=list)

    @property
    def overhead(self) -> int:
        """Committed beyond the configured size: replicas, swap, snapshots, logs."""
        return max(0, self.committed - self.configured)

    @property
    def factor(self) -> float:
        return (self.committed / self.configured) if self.configured else 0.0

    @property
    def ceiling(self) -> int:
        """The most this VM can occupy: what it has, plus what it could still take.

        A thin disk's replica space is not reserved until it is written, so vCenter's
        ``uncommitted`` counts a single copy — and the per-disk replicated sum (a thin FTT=1
        disk at ×2, or a mirrored disk beside an FTT=0 one) can exceed that. Left alone it
        made the maximum smaller than its own disks term: "24 GB disks = 16.5 GB". Where the
        replicated disks are the larger figure, the ceiling is them plus the non-disk
        overhead (``base − configured``: swap, namespace, logs), so the total is never less
        than the disks that make it up. Where vCenter already counts the replicas — thick
        disks, whose ``committed`` includes them — ``base`` wins and this changes nothing.
        """
        base = max(self.committed + self.uncommitted, self.configured)
        replicated = self.per_disk_replicated
        if replicated > base:
            return replicated + max(0, base - self.configured)
        return base

    @property
    def measured_factor(self) -> float:
        """What a gigabyte of this VM's disk actually costs the datastore, or 0.

        Only where every disk is thick, and only from the disk *files* — the swap object
        and the namespace are not replicated the same way and are not disk usage by any
        reading an operator means.
        """
        if not (self.all_thick and self.configured and self.disk_bytes):
            return 0.0
        return self.disk_bytes / self.configured

    @property
    def per_disk_replicated(self) -> int:
        """Configured capacity with *each disk's own* replica factor applied — the honest
        maximum where disks differ, or 0 when no per-disk policy is known and the whole-VM
        factor is used instead.

        This is the fix for a VM of one mirrored and one un-mirrored disk: the home policy
        alone counted both at ×2, so an FTT=0 disk was charged for a replica it does not
        keep. Each disk carries its own factor here; a disk with no policy of its own falls
        back to the home policy, as it does on the datastore.
        """
        if not any(policy for _cap, policy in self.disk_specs):
            return 0
        total = 0
        for capacity, policy in self.disk_specs:
            factor = policy.factor if policy else (self.policy.factor if self.policy else 1.0)
            total += int(capacity * max(1.0, factor))
        return total

    @property
    def replica_factor(self) -> float:
        """What to divide the datastore-side figures by to get guest-side ones.

        The per-disk sum first, where the disks' policies are known and differ — a VM of an
        FTT=1 and an FTT=0 disk costs 1.5× its allocation, not 2×. Then the whole-VM policy,
        because a policy that states FTT and a replica preference is telling you exactly
        this. Then the measurement, for the policies that state nothing: vSAN ESA's
        auto-policy carries one rule — that the cluster decides — and under it a 50 GB thick
        disk reported 78.5 GB of usage against a 50 GB allocation, drawn as a bar at 100%
        because the number was clamped rather than explained.
        """
        replicated = self.per_disk_replicated
        if replicated and self.configured:
            return replicated / self.configured
        if self.policy is not None and self.policy.factor > 1.0:
            return self.policy.factor
        measured = self.measured_factor
        return measured if measured > 1.05 else (
            self.policy.factor if self.policy else 1.0)

    def schemes(self, hosts: int = 0) -> list[tuple[str, str]]:
        """The RAID schemes this VM's measured cost is consistent with."""
        factor = self.measured_factor
        if not factor:
            return []
        return schemes_for(factor, hosts)

    @property
    def on_datastore(self) -> int:
        """What the VM's disk files take on the datastore, replicas included.

        The disk files alone: not the swap object, not the namespace. "How full are the
        disks" is a question about disks, and on a VM with more memory than disk the swap
        file is the majority of every other figure vSphere reports.

        Falls back to ``committed`` where the file layout cannot be read — that is the
        same number plus a percent or two of namespace and logs.
        """
        return self.disk_bytes or self.committed

    @property
    def written(self) -> int:
        """What the guest has written, with the policy's replication divided back out.

        vSphere reports disk usage as datastore space, so under FTT=1 a VM whose thin
        disks are full reports twice its own allocation — 872 GB of disks reading 1.7 TB,
        which as a percentage of the allocation is 194% and as a sentence is nonsense. The
        allocation and the usage have to be in the same units, and the units an operator
        means by "how full is that disk" are the guest's.

        The datastore side is not lost: it is the first term of the maximum, where it is
        shown as the multiplication it is.
        """
        return int(self.on_datastore / self.replica_factor) if self.replica_factor else 0

    @property
    def written_pct(self) -> float:
        """Never above 100. A thin disk cannot hold more than it was given, and a figure
        that says otherwise is a unit error being shown to the operator rather than
        fixed — snapshots and other objects belong in the maximum, not in this bar.
        """
        if not self.configured:
            return 0.0
        return min(100.0, self.written / self.configured * 100)

    @property
    def swap(self) -> int:
        """The swap object, measured.

        vSphere creates it at power-on and removes it at power-off, which is why the same
        VM's maximum drops when you stop it. Where the layout cannot be read it is
        modelled as configured memory minus whatever is reserved, which is how big
        vSphere makes it.
        """
        if self.layout_read:
            # Measured, including measured as nothing: on NFS the swap file is sparse and
            # vSphere counts it as zero, which is also how it counts it in the ceiling.
            return self.swap_bytes
        return max(0, self.memory - self.reservation) if self.powered_on else 0

    def ceiling_terms(self) -> list[tuple[str, int, str]]:
        """Where the ceiling comes from, as ``(what it is, bytes, which part)``.

        The part is ``disks``, ``swap`` or ``other`` — the surfaces map it to a colour, so
        the same fact is the same colour on both and neither has to know the palette.

        Checked against fourteen VMs on a service-provider vCenter: disks times the
        policy's replica factor, plus the swap object, accounts for the figure vCenter
        reports to within a per-cent or two. The remainder is the VM's namespace, its logs
        and any snapshot metadata — real, unattributable from here, and named as such
        rather than quietly dropped so the terms add up to the total.

        This exists because the number is otherwise unexplainable: a 28 GB VM with three
        thin disks reporting a 104 GB ceiling looks like a bug until you notice 48 GB of
        it is a swap file.
        """
        # objects imports nothing from here, so this way round is safe — and the labels
        # have to be formatted the same way as the figures they sit beside.
        from .objects import human_bytes

        # The same factor the rest of the page divides by — the policy's where it states
        # one, the measured cost where it does not. It read the policy alone, so under
        # vSAN ESA's auto-policy the whole replication overhead fell into "other objects":
        # a 50 GB VM whose disks cost 78.5 GB reported 50 GB of disks and 28.4 GB of
        # something unnamed, which is the one term this block exists to avoid.
        factor = self.replica_factor
        # Summed per disk where their policies are known — so a VM of an FTT=1 and an FTT=0
        # disk reads 24 GB, not 16 GB × 2. Falls back to the whole-VM product where the
        # per-disk policies could not be read.
        per_disk = self.per_disk_replicated
        replicated = per_disk or int(self.configured * factor)
        # The term is the product, so the parenthetical says what it is a product of —
        # "56.0 GB disks × 2 copies" reads as though it should be multiplied again.
        # "× 2 copies" where the factor *is* copies, and a bare multiplier where it is
        # not: erasure coding at 1.33 keeps no whole second copy, and "1.33 copies" is a
        # sentence that has to be unlearned. And where the disks differ, it is not one
        # multiplication at all: say "mixed policies" rather than a factor no disk is on.
        distinct = {round(policy.factor, 2) for _cap, policy in self.disk_specs if policy}
        shown = f"{factor:.2f}".rstrip("0").rstrip(".")
        whole = abs(factor - round(factor)) < 0.01
        mirrored = self.policy is None or self.policy.mirrored
        if per_disk and len(distinct) > 1:
            label = "disks (mixed policies)"
        elif factor > 1.05:
            label = (f"disks ({human_bytes(self.configured)} × {shown}"
                     f"{' copies' if whole and mirrored else ''})")
        else:
            label = "disks"
        terms = [(label, replicated, "disks")]
        left = self.ceiling - replicated

        # Swap is claimed only where there is room for it in the total. vSphere counts the
        # swap object in what a vSAN VM could still take and does not on NFS or VMFS, and
        # asserting it either way produced a term of minus twenty-one gigabytes.
        if self.snapshot_bytes and left >= self.snapshot_bytes * 0.95:
            taken = min(self.snapshot_bytes, left)
            terms.append((plural(len(self.snapshots), "snapshot"), taken, "snapshots"))
            left -= taken

        if self.swap and left >= self.swap * 0.95:
            taken = min(self.swap, left)
            terms.append(("swap", taken, "swap"))
            left -= taken

        # A tenth of a gigabyte is below what the figures beside it are rounded to.
        if left >= GB // 10:
            terms.append(("other objects", left, "other"))
        return terms


def vm_storage(session, vm) -> VmStorage:
    """Every storage fact about one VM, from data the page already has to read."""
    out = VmStorage()
    summary = vm.summary.storage
    out.committed = summary.committed or 0
    out.uncommitted = summary.uncommitted or 0

    config = vm.config
    out.memory = (config.hardware.memoryMB or 0) * 1024**2
    out.reservation = (getattr(config.memoryAllocation, "reservation", 0) or 0) * 1024**2
    out.powered_on = vm.runtime.powerState == "poweredOn"

    # What the VM's files are, from vSphere rather than from arithmetic. `uwswap` is the
    # userworld swap the host keeps beside the VM; it belongs with the swap file, not with
    # anything anyone means by disk usage.
    layout = _layout(vm)
    out.layout_read = bool(layout.file if layout else None)
    base, delta = _disk_chains(layout)
    for entry in (layout.file if layout else []):
        size = entry.size or 0
        if entry.key in delta:
            # A redo log: the writes that happened *because* a snapshot is holding the
            # base file still. Not disk usage — the disks did not grow.
            out.snapshot_bytes += size
        elif entry.key in base or entry.type in ("diskExtent", "diskDescriptor"):
            out.disk_bytes += size
        elif entry.type in ("swap", "uwswap"):
            out.swap_bytes += size
        elif entry.type in ("snapshotData", "snapshotList"):
            out.snapshot_bytes += size
        else:
            out.other_bytes += size

    out.snapshots = _snapshots(vm, layout)

    home_policy, disk_policies = vm_and_disk_policies(session, vm)
    thick = 0
    for device in vm.config.hardware.device:
        if isinstance(device, vim.VirtualDisk):
            capacity = (device.capacityInKB or 0) * 1024
            out.configured += capacity
            out.disks += 1
            thick += 0 if getattr(device.backing, "thinProvisioned", False) else 1
            out.disk_specs.append((capacity, disk_policies.get(device.key)))
    out.all_thick = bool(out.disks) and thick == out.disks

    guest = vm.guest
    out.tools_running = guest.toolsRunningStatus == "guestToolsRunning"
    for disk in (guest.disk or []):
        out.mounts.append(
            Mount(path=disk.diskPath, capacity=disk.capacity or 0, free=disk.freeSpace or 0)
        )

    out.policy = home_policy
    return out


def _layout(vm):
    """The VM's file layout, or None.

    A second property on an object the page already holds. Never an error: an account may
    read a VM and not its layout, and the figures fall back to the modelled ones.
    """
    try:
        return vm.layoutEx
    except Exception as exc:  # noqa: BLE001
        log.debug(f"file layout unavailable: {exc}")
        return None


def _disk_chains(layout) -> tuple[set, set]:
    """File keys of the base disks, and of the redo logs stacked on top of them.

    ``layoutEx.disk[].chain`` is ordered: the first unit is the flat file the VM was
    created with, and every unit after it is a delta that exists because a snapshot is
    pinning the one below. Splitting them is what stops a snapshot being counted as disk
    growth — a real VM here has a 52 GB base disk under a 131 GB redo log.
    """
    base: set = set()
    delta: set = set()
    for disk in (getattr(layout, "disk", None) or []):
        for index, unit in enumerate(disk.chain or []):
            (base if index == 0 else delta).update(unit.fileKey or [])
    return base, delta


def _snapshots(vm, layout) -> list:
    """The snapshot tree, flattened depth-first, with sizes where they are unambiguous.

    Each redo log holds the writes made *after* its snapshot was taken, so on a linear
    chain the nth delta belongs to the nth snapshot. A branched tree has more deltas than
    that mapping can account for, and a size attributed to the wrong branch is worse than
    no size at all — so those are left unsized rather than guessed.
    """
    try:
        tree = vm.snapshot
    except Exception as exc:  # noqa: BLE001
        log.debug(f"snapshot tree unavailable: {exc}")
        return []
    if tree is None:
        return []

    out = _walk_tree(tree)

    sizes = {f.key: (f.size or 0) for f in (getattr(layout, "file", None) or [])}
    branched = any(len(node.childSnapshotList or []) > 1
                   for node in _flat_nodes(getattr(tree, "rootSnapshotList", None)))
    if not branched:
        deltas = []
        for disk in (getattr(layout, "disk", None) or []):
            for index, unit in enumerate(disk.chain or []):
                if index:
                    while len(deltas) < index:
                        deltas.append(0)
                    deltas[index - 1] += sum(sizes.get(k, 0) for k in unit.fileKey or [])
        state = {s.dataKey for s in (getattr(layout, "snapshot", None) or [])}
        for position, snapshot in enumerate(out):
            if position < len(deltas):
                snapshot.size = deltas[position]
        # The .vmsn files are the memory captured with a snapshot taken powered on.
        for snapshot, key in zip(out, sorted(state), strict=False):
            if snapshot.size is not None:
                snapshot.size += sizes.get(key, 0)
    return out


def snapshots(vm) -> list:
    """One VM's snapshot tree with sizes attributed from its file layout.

    `snapshots_across` sweeps the estate cheaply and leaves snapshots unsized, because sizes
    come out of `layoutEx` — a read per VM. A caller that wants the sizes pays that read
    here, one VM at a time, for the few that actually carry snapshots.
    """
    return _snapshots(vm, _layout(vm))


def snapshots_across(session, rows: list[dict]) -> dict[str, list[Snapshot]]:
    """`{moref: [Snapshot, …]}` for many VMs, in one batched read.

    Asking `vm_storage` per VM answers the same question and costs a round trip each —
    38 ms apiece against a production vCenter, so a hundred-VM estate is four seconds of
    nothing happening. The snapshot *tree* is a collectable property, so every VM's tree
    arrives together; sizes are not, because they come out of `layoutEx`, which is heavy
    enough that it stays where it was: on the page for one VM.

    A VM with no snapshots is absent rather than present-and-empty — the callers all want
    "which VMs have any", and an estate is mostly VMs that do not.
    """
    if not rows:
        return {}
    objs = [row["obj"] for row in rows if row.get("obj") is not None]
    if not objs:
        return {}
    try:
        collected = session.collect_for(objs, ("snapshot",))
    except Exception as exc:  # noqa: BLE001 - a listing survives a vCenter that will not say
        log.warning(f"could not read snapshot trees: {exc!r}")
        return {}

    out: dict[str, list[Snapshot]] = {}
    for moref, state in collected.items():
        tree = state.get("snapshot")
        if tree is None:
            continue
        found = _walk_tree(tree)
        if found:
            out[moref] = found
    return out


def _walk_tree(tree) -> list[Snapshot]:
    """One VM's snapshot tree, flattened depth-first. Sizes are left unset."""
    current = getattr(tree, "currentSnapshot", None)
    out: list[Snapshot] = []

    def walk(nodes, depth: int, parent: str) -> None:
        for node in nodes or []:
            name = node.name or ""
            path = f"{parent}/{name}"
            out.append(Snapshot(
                name=name,
                created=node.createTime,
                state=str(node.state or ""),
                description=(node.description or "").strip(),
                quiesced=bool(node.quiesced),
                current=node.snapshot == current,
                depth=depth,
                snapshot_id=int(getattr(node, "id", 0) or 0),
                path=path,
            ))
            walk(node.childSnapshotList, depth + 1, path)

    walk(getattr(tree, "rootSnapshotList", None), 0, "")
    return out


def snapshot_nodes(vm) -> list[tuple[str, int, object]]:
    """`(path, id, node)` for every snapshot on a VM, depth-first.

    The reading side works in values — `Snapshot` carries no object, so a payload cannot
    accidentally contain one — and anything that *acts* needs the `vim.vm.Snapshot`
    reference. This is the one place that hands both over together.
    """
    tree = getattr(vm, "snapshot", None)
    found: list[tuple[str, int, object]] = []

    def walk(nodes, parent: str) -> None:
        for node in nodes or []:
            path = f"{parent}/{node.name or ''}"
            found.append((path, int(getattr(node, "id", 0) or 0), node))
            walk(node.childSnapshotList, path)

    walk(getattr(tree, "rootSnapshotList", None), "")
    return found


def find_snapshot(vm, ref: str):
    """One snapshot on this VM, named the way a person would.

    Three spellings, in the order they are tried:

    * **an id** — `7` or `#7`, vSphere's own number, unique within the VM and the only
      form that cannot be ambiguous;
    * **a path** — `/Before patch/After patch`, which is what the tree prints;
    * **a name** — matched against every node's name, at any depth.

    The last two can match more than one node, because vSphere allows two snapshots of one
    VM to share a name — *including two children of the same parent*. An ambiguous
    reference is refused with every candidate's id, path and age rather than resolved by
    picking one, which for a delete is the difference between a command and an accident.
    """
    from .errors import Ambiguous, NotFound

    nodes = snapshot_nodes(vm)
    if not nodes:
        raise NotFound(f"{vm.name} has no snapshots")

    wanted = (ref or "").strip()
    if wanted.lstrip("#").isdigit():
        number = int(wanted.lstrip("#"))
        for path, snapshot_id, node in nodes:
            if snapshot_id == number:
                return path, snapshot_id, node
        raise NotFound(f"{vm.name} has no snapshot with id {number}",
                       near=[str(sid) for _p, sid, _n in nodes])

    if wanted.startswith("/"):
        hits = [item for item in nodes if item[0] == wanted.rstrip("/")]
    else:
        # The node's own name, not the tail of the path: a snapshot's name can contain a
        # slash — vCenter's default is `VM Snapshot 8/20/2026, 4:33:39 PM` — and splitting
        # the path on `/` to recover it hands back `2026, 4:33:39 PM`, which matches nothing
        # and, worse, is what the delete confirmation used to ask you to type.
        hits = [item for item in nodes if item[2].name == wanted]

    if not hits:
        raise NotFound(f"{vm.name} has no snapshot {wanted!r}",
                       near=[path for path, _sid, _n in nodes])
    if len(hits) > 1:
        raise Ambiguous(
            f"{len(hits)} snapshots on {vm.name} match {wanted!r}",
            candidates=[(str(sid), path, "") for path, sid, _n in hits],
            hint="name one by its id, which is unique: "
                 + ", ".join(str(sid) for _p, sid, _n in hits),
        )
    return hits[0]


def _flat_nodes(nodes):
    for node in nodes or []:
        yield node
        yield from _flat_nodes(node.childSnapshotList)


# ── SPBM ─────────────────────────────────────────────────────────────────────


_PBM_LOCK = threading.Lock()


def _arm(session) -> str:
    """Put the vCenter session cookie where PBM looks for it, on *this* thread.

    pyVmomi's request context is thread-local. Doing this once during the handshake is not
    enough: the detail page hands the query to a worker thread, and a stub armed on another
    thread fails with a bare SecurityError — which reads exactly like "no permission" and
    made the policy silently disappear.
    """
    from pyVmomi import VmomiSupport

    token = session.si._stub.cookie.split('"')[1]
    VmomiSupport.GetRequestContext()["vcSessionCookie"] = token
    jar = http.cookies.SimpleCookie()
    jar["vmware_soap_session"] = token
    VmomiSupport.GetHttpContext()["cookies"] = jar
    return token


def _pbm(session):
    """PBM content for this session, or None.

    Cached, and behind a lock: the detail page renders on a worker thread while anything
    else may still be reading, and publishing a "None" sentinel *before* the handshake
    finished meant a concurrent caller saw failure and dropped the policy silently. The
    result is only published once it is known.
    """
    with _PBM_LOCK:
        if hasattr(session, "_pbm"):
            return session._pbm

    content = None
    try:
        from pyVmomi import SoapStubAdapter, pbm

        _arm(session)
        context = ssl._create_unverified_context() if session.env.insecure else None
        stub = SoapStubAdapter(
            host=session.env.host, version="pbm.version.version1", path="/pbm/sdk",
            poolSize=0, sslContext=context,
        )
        content = pbm.ServiceInstance("ServiceInstance", stub).RetrieveContent()
    except Exception as exc:  # noqa: BLE001 - plenty of accounts cannot reach SPBM
        log.debug(f"storage policy unavailable: {exc}")

    with _PBM_LOCK:
        session._pbm = content
    return content


def vm_and_disk_policies(session, vm) -> tuple[Policy | None, dict[int, Policy]]:
    """``(home policy, {disk device key: policy})`` for a VM, in one SPBM call.

    The home policy is what a whole-VM reading uses; the per-disk map is what makes the
    maximum honest — a VM whose home mirrors can still carry a disk on FTT=0, and counting
    that disk twice is exactly the overcount this exists to remove. Empty on any failure,
    which drops back to the single-policy behaviour rather than an error.

    Cached on the session by VM: a detail page reads it once for the storage summary and
    once for the disk list, and one SPBM round trip answers both.
    """
    cache = getattr(session, "_vm_policies", None)
    if cache is None:
        cache = {}
        with contextlib.suppress(Exception):
            session._vm_policies = cache
    if vm._moId in cache:
        return cache[vm._moId]

    content = _pbm(session)
    if content is None:
        cache[vm._moId] = (None, {})
        return None, {}
    try:
        from pyVmomi import pbm, vim

        _arm(session)
        manager = content.profileManager
        vc = session.content.about.instanceUuid
        refs = [pbm.ServerObjectRef(objectType="virtualMachine", key=vm._moId, serverUuid=vc)]
        disk_key: dict[str, int] = {}
        for device in vm.config.hardware.device:
            if isinstance(device, vim.VirtualDisk):
                key = f"{vm._moId}:{device.key}"
                refs.append(pbm.ServerObjectRef(objectType="virtualDiskId", key=key,
                                                serverUuid=vc))
                disk_key[key] = device.key

        associations = manager.PbmQueryAssociatedProfiles(entities=refs)
        wanted = {profile.uniqueId for assoc in associations
                  for profile in (assoc.profileId or [])}
        policy_by_id: dict[str, Policy] = {}
        if wanted:
            ids = [pbm.profile.ProfileId(uniqueId=uid) for uid in wanted]
            for profile in manager.PbmRetrieveContent(profileIds=ids):
                rules: dict[str, str] = {}
                for sub in (getattr(profile.constraints, "subProfiles", None) or []):
                    for capability in sub.capability:
                        for constraint in capability.constraint:
                            for prop in constraint.propertyInstance:
                                rules[prop.id] = str(prop.value)
                policy_by_id[profile.profileId.uniqueId] = Policy(name=profile.name, rules=rules)

        home: Policy | None = None
        disks: dict[int, Policy] = {}
        for assoc in associations:
            policy = next((policy_by_id[p.uniqueId] for p in (assoc.profileId or [])
                           if p.uniqueId in policy_by_id), None)
            if policy is None:
                continue
            if assoc.object.objectType == "virtualMachine":
                home = policy
            elif assoc.object.objectType == "virtualDiskId" and assoc.object.key in disk_key:
                disks[disk_key[assoc.object.key]] = policy
        cache[vm._moId] = (home, disks)
        return home, disks
    except Exception as exc:  # noqa: BLE001 - the per-disk figure is a bonus, never a blocker
        log.debug(f"per-disk policy lookup failed: {exc}")
        cache[vm._moId] = (None, {})
        return None, {}


# ── vSAN disk balance ────────────────────────────────────────────────────────


@dataclass
class BalanceDisk:
    """One capacity device's fill — what the expanded balance view itemises."""

    name: str
    capacity: int = 0
    used: int = 0

    @property
    def pct(self) -> float:
        return (self.used / self.capacity * 100) if self.capacity else 0.0


@dataclass
class DiskGroup:
    """One vSAN disk group: a cache device and the capacity devices behind it.

    The group is the unit that fails and the unit that rebuilds, so its own balance is
    the layer between "this host is fine" and "this disk is nearly full".
    """

    uuid: str = ""   # the cache disk's vSAN uuid: the only identifier guaranteed unique
    cache: str = ""  # the cache device, which is what vCenter names the group by
    disks: int = 0
    capacity: int = 0
    used: int = 0
    percents: list[float] = field(default_factory=list)
    disk_list: list[BalanceDisk] = field(default_factory=list)

    @property
    def pct(self) -> float:
        return (self.used / self.capacity * 100) if self.capacity else 0.0

    @property
    def low(self) -> float:
        return min(self.percents) if self.percents else 0.0

    @property
    def high(self) -> float:
        return max(self.percents) if self.percents else 0.0

    @property
    def spread(self) -> float:
        return self.high - self.low


@dataclass
class HostDisks:
    """One host's contribution to a vSAN datastore, disk group by disk group."""

    host: str
    groups: int = 0
    disks: int = 0
    capacity: int = 0
    used: int = 0
    percents: list[float] = field(default_factory=list)
    breakdown: dict[str, DiskGroup] = field(default_factory=dict)

    @property
    def group_list(self) -> list[DiskGroup]:
        """Groups in a stable order — fullest first, which is the one you care about."""
        return sorted(self.breakdown.values(), key=lambda g: (-g.pct, g.uuid))

    @property
    def pct(self) -> float:
        return (self.used / self.capacity * 100) if self.capacity else 0.0

    @property
    def low(self) -> float:
        return min(self.percents) if self.percents else 0.0

    @property
    def high(self) -> float:
        return max(self.percents) if self.percents else 0.0

    @property
    def spread(self) -> float:
        """Difference between the fullest and emptiest capacity disk on this host.

        This is what vSAN health calls disk balance. It matters because a rebuild or a
        resync targets the disk, not the host: one disk at 90% while its neighbours sit at
        30% will refuse writes long before the host looks full.
        """
        return self.high - self.low


def vsan_disk_balance(session, hosts: list[dict]) -> list[HostDisks]:
    """Per-host, per-disk vSAN usage for a cluster.

    ``QueryPhysicalVsanDisks`` answers for the whole cluster from any one host, so this is
    a single call however many hosts there are. Disks are attributed by their ``owner``,
    which is the owning host's vSAN node UUID — read for every host in one batched
    property collection rather than one attribute access each.
    """
    import json

    live = [h for h in hosts if h.get("obj") is not None]
    if not live:
        return []

    configs = session.collect_for([h["obj"] for h in live], ("config.vsanHostConfig",))
    by_uuid: dict[str, HostDisks] = {}
    for host in live:
        config = configs.get(host["moref"], {}).get("config.vsanHostConfig")
        uuid = getattr(getattr(config, "clusterInfo", None), "nodeUuid", None)
        if not uuid:
            continue
        mappings = getattr(getattr(config, "storageInfo", None), "diskMapping", None) or []
        by_uuid[uuid] = HostDisks(host=host.get("name", "?"), groups=len(mappings))

    if not by_uuid:
        return []

    try:
        system = live[0]["obj"].configManager.vsanInternalSystem
        raw = system.QueryPhysicalVsanDisks(
            props=["uuid", "owner", "isSsd", "capacity", "capacityUsed",
                   # ssdUuid is the disk-group link: every capacity disk names its cache.
                   "ssdUuid", "devName"]
        )
        disks = json.loads(raw)
    except Exception as exc:  # noqa: BLE001 - an unreachable internal system is not fatal
        log.debug(f"vsan disk query failed: {exc}")
        return []

    # A cache device names its group and every capacity disk points back at it through
    # ``ssdUuid``, so one pass builds both layers.
    cache_names = {
        d.get("uuid"): _device_name(d.get("devName", ""))
        for d in disks.values() if d.get("isSsd")
    }

    for disk in disks.values():
        # Cache devices hold no capacity and are not part of the balance question.
        if disk.get("isSsd") or not disk.get("capacity"):
            continue
        entry = by_uuid.get(disk.get("owner", ""))
        if entry is None:
            continue
        capacity = int(disk["capacity"])
        used = int(disk.get("capacityUsed", 0))
        pct = used / capacity * 100 if capacity else 0.0

        entry.disks += 1
        entry.capacity += capacity
        entry.used += used
        entry.percents.append(pct)

        key = disk.get("ssdUuid", "") or "?"
        group = entry.breakdown.setdefault(
            key, DiskGroup(uuid=key, cache=cache_names.get(key, "?"))
        )
        group.disks += 1
        group.capacity += capacity
        group.used += used
        group.percents.append(pct)
        group.disk_list.append(BalanceDisk(_device_name(disk.get("devName", "")),
                                           capacity, used))

    for entry in by_uuid.values():
        # Prefer the count we actually saw over the one the config claimed.
        entry.groups = len(entry.breakdown) or entry.groups

    return sorted((h for h in by_uuid.values() if h.disks), key=lambda h: h.host)


def _device_name(raw: str) -> str:
    """Shorten a device id to something that still identifies it *uniquely*.

    ``t10.NVMe____WUS4CB032D7P3E4_________________________0020651083EE1400:2`` is unusable
    in a column. Four identical drives in a host share a model, so the serial is the only
    part that tells them apart — a first attempt kept six characters of it and printed the
    same label for two different groups.
    """
    cleaned = raw.split(":")[0].replace("_", " ").split()
    if not cleaned:
        return "?"
    return cleaned[-1][-10:] if len(cleaned) > 1 else cleaned[0][-10:]


# ── vSAN health, resync and capacity ─────────────────────────────────────────


@dataclass
class VsanNode:
    """One host's view of the vSAN cluster it belongs to."""

    host: str
    health: str = ""  # vSAN's own word: healthy, unhealthy, …
    state: str = ""  # master / backup / agent
    members: int = 0  # how many nodes *this* host can see


@dataclass
class VsanStatus:
    nodes: list = field(default_factory=list)
    resync_objects: int = 0
    resync_bytes: int = 0
    capacity: int = 0
    used: int = 0
    disks: int = 0
    esa: bool = False

    @property
    def healthy(self) -> bool:
        return bool(self.nodes) and all(n.health == "healthy" for n in self.nodes)

    @property
    def partitioned(self) -> bool:
        """Hosts that disagree about who is in the cluster.

        Every node should see every other. A host that sees fewer is on the wrong side of
        a partition — the condition that silently halves your availability while every
        VM keeps running, and the one an operator most wants to be told about.
        """
        seen = {node.members for node in self.nodes if node.members}
        return len(seen) > 1 or (bool(seen) and next(iter(seen)) != len(self.nodes))

    @property
    def free(self) -> int:
        return max(0, self.capacity - self.used)

    @property
    def used_pct(self) -> float:
        return (self.used / self.capacity * 100) if self.capacity else 0.0


def vsan_status(session, hosts: list[dict], *, esa: bool = False) -> VsanStatus:
    """Health, resync and capacity for the vSAN cluster these hosts belong to.

    Three calls, none of them from the vSAN Management SDK: node status per host, one
    resync query, and one physical-disk query that answers for the whole cluster. What
    this cannot reach — the health check catalogue, dedup savings ratios, per-object
    compliance — stays out rather than being approximated.
    """
    import json

    out = VsanStatus(esa=esa)
    live = [h for h in hosts if h.get("obj") is not None]
    if not live:
        return out

    for host in live:
        try:
            status = host["obj"].configManager.vsanSystem.QueryHostStatus()
        except Exception as exc:  # noqa: BLE001 - a host that will not answer is a finding
            log.debug(f"vsan status for {host.get('name')}: {exc}")
            out.nodes.append(VsanNode(host=host.get("name", "?"), health="unreachable"))
            continue
        out.nodes.append(VsanNode(
            host=host.get("name", "?"),
            health=str(getattr(status, "health", "") or ""),
            state=str(getattr(getattr(status, "nodeState", None), "state", "") or ""),
            members=len(getattr(status, "memberUuid", None) or []),
        ))

    internal = live[0]["obj"].configManager.vsanInternalSystem
    try:
        syncing = json.loads(internal.QuerySyncingVsanObjects([]))
        objects = syncing.get("dom_objects", syncing) or {}
        out.resync_objects = len(objects)
        out.resync_bytes = _resync_bytes(objects)
    except Exception as exc:  # noqa: BLE001
        log.debug(f"vsan resync query failed: {exc}")

    try:
        disks = json.loads(internal.QueryPhysicalVsanDisks(
            props=["uuid", "isSsd", "capacity", "capacityUsed"]))
        # Cache devices hold no data in OSA, so counting them would inflate the capacity
        # by the size of every SSD in the cluster. ESA has no cache tier and every disk
        # counts, which `isSsd` reports as true for all of them.
        capacity = [d for d in disks.values() if esa or not d.get("isSsd")]
        out.disks = len(capacity)
        out.capacity = sum(d.get("capacity", 0) for d in capacity)
        out.used = sum(d.get("capacityUsed", 0) for d in capacity)
    except Exception as exc:  # noqa: BLE001
        log.debug(f"vsan disk query failed: {exc}")
    return out


def _resync_bytes(objects: dict) -> int:
    """Bytes still to copy, from whichever field this vSAN version reports it in.

    The shape of a syncing object has changed across releases and the field names differ
    between them, so this looks for what it recognises rather than assuming one layout —
    and reports nothing rather than a wrong number when it recognises none of it.
    """
    total = 0
    for entry in objects.values():
        if not isinstance(entry, dict):
            continue
        for key in ("bytesToSync", "bytesToSyncTotal", "recoveryBytesToSync"):
            value = entry.get(key)
            if isinstance(value, (int, float)):
                total += int(value)
                break
        else:
            for component in (entry.get("components") or {}).values():
                if isinstance(component, dict):
                    value = component.get("bytesToSync")
                    if isinstance(value, (int, float)):
                        total += int(value)
    return total


@dataclass
class Breakdown:
    """What is using a datastore, by what the space actually is."""

    disks: int = 0
    snapshots: int = 0
    swap: int = 0
    other: int = 0
    vms: int = 0
    used: int = 0  # what the datastore itself reports, for the unattributed remainder

    @property
    def attributed(self) -> int:
        return self.disks + self.snapshots + self.swap + self.other

    @property
    def unattributed(self) -> int:
        return max(0, self.used - self.attributed)

    def parts(self) -> list[tuple[str, int, str]]:
        """``(label, bytes, part)`` in the order they are worth reading, largest concern
        first. Empty categories are left out: a zero row is a row nobody needs."""
        # Short enough for the narrowest label column either surface uses: a label that
        # overflows runs into the bar beside it.
        out = [("virtual disks", self.disks, "disks"),
               ("snapshots", self.snapshots, "snapshots"),
               ("swap", self.swap, "swap"),
               ("logs, config", self.other, "other"),
               ("unattributed", self.unattributed, "other")]
        return [(label, size, part) for label, size, part in out if size]


def datastore_breakdown(session, store: dict, vms: list[dict]) -> Breakdown:
    """Where a datastore's space has gone, from one batched read of the VMs on it.

    vSphere reports a datastore's usage as one number and the vSAN Management SDK is what
    breaks it down by object type. This does it the other way round, from the VMs
    themselves: every file a VM owns is already classified for its own page, so summing
    that classification across the datastore answers the same question in terms an
    operator can act on — a snapshot can be deleted, a swap file cannot.

    One ``collect_for`` for every VM's layout rather than a read each: forty VMs on a
    datastore would otherwise be forty round trips on a page that has to draw now.
    """
    out = Breakdown(used=(store.get("summary.capacity", 0) or 0)
                    - (store.get("summary.freeSpace", 0) or 0))
    here = store.get("moref")
    objs = [vm["obj"] for vm in vms if vm.get("obj") is not None]
    if not objs:
        return out

    # Not on the first paint. This is one `collect_for` over every VM on the datastore, and
    # the page that asks for it draws on the UI thread — the totals above are already worth
    # showing, and the breakdown arrives with the second pass. It went to the wire here for
    # two releases without the guard noticing: the demo fixture's VM rows carried no managed
    # object, so `objs` was always empty and the line above returned first.
    from . import inventory

    if inventory.only_cached():
        return out

    try:
        layouts = session.collect_for(objs, ("layoutEx",))
    except Exception as exc:  # noqa: BLE001 - the totals above are still worth showing
        log.debug(f"datastore breakdown unavailable: {exc}")
        return out

    for vm in vms:
        layout = layouts.get(vm.get("moref"), {}).get("layoutEx")
        if layout is None:
            continue
        out.vms += 1
        base, delta = _disk_chains(layout)
        for entry in (getattr(layout, "file", None) or []):
            # Only the files on *this* datastore: a VM straddling two datastores would
            # otherwise count its whole footprint against each of them.
            if here and not _on_datastore(entry, store):
                continue
            size = entry.size or 0
            if entry.key in delta or entry.type in ("snapshotData", "snapshotList"):
                out.snapshots += size
            elif entry.key in base or entry.type in ("diskExtent", "diskDescriptor"):
                out.disks += size
            elif entry.type in ("swap", "uwswap"):
                out.swap += size
            else:
                out.other += size
    return out


def _on_datastore(entry, store: dict) -> bool:
    """Whether a file lives on this datastore, by the name in its path.

    ``layoutEx`` names files as ``[datastore] folder/file``, which is the only link it
    gives back to the datastore they sit on.
    """
    name = getattr(entry, "name", "") or ""
    return name.startswith(f"[{store.get('name', '')}]")
