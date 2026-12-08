#!/usr/bin/env python
"""Rebuild the standing test objects on a fresh lab, from the template.

The live tier and the website captures lean on a handful of objects that a VCF deploy does
not create — the `zbox-*` VMs, the `zbox-lab` vApp, their data sets and the ISO-attached
box. `tests/test_live_cli.py` builds and sweeps its *own* `zcli-vsphere-test-<runid>-*`
objects, but these standing ones were made by hand, and every env reset lost them.

This makes them a command instead. It is **idempotent**: an object that is already there is
left alone, so a run after a reset creates only what is missing, and a run against a lab
that already has everything does nothing. Each step is a real `zcli-vsphere` command — the
same ones an operator would type — so this doubles as a worked example of the deploy path.

    uv run python tools/lab_setup.py zcli-qa
    uv run python tools/lab_setup.py zcli-qa --only zbox-35   # one object
    uv run python tools/lab_setup.py zcli-qa --dry-run        # say what it would do

**Prerequisites the tool cannot make itself, checked and reported rather than assumed:**

* the ``zbox-13.8`` template, synced to the target — run ``template sync zbox-13.8`` first,
  or this does it for you if the template is in the catalog;
* ``NFS-02`` … ``NFS-05`` mounted on every host — zPodFactory makes the exports, and the
  closing note prints the three commands; the datastore cluster and the ISO need them;
* for ``zbox-iso-demo``'s CD-ROM, an ISO on the files datastore (``tests/lab.toml``'s
  ``iso``): without it the box is still built, just with an empty drive;
* for ``zbox-policy-demo``'s mixed-policy disks, the two storage policies named below —
  which ``ensure_policy`` creates for you, so this is only a prerequisite when that step is
  skipped with ``--only``.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The template every zbox is a clone of. The network answers are composed per env, from
# the subnet and domain this run discovers — so the tool is right on whatever lab it is
# pointed at, not just the one the addresses were written against.
TEMPLATE = "zbox-13.8"
NETPREFIX = "26"
ROOT_PASSWORD = "VMware1!"
# Where most of them live. `zcli-templates` is the folder the deploy creates on first use.
FOLDER = "/mgmt-domain-dc01/vm/zcli-templates"
# The lab has several datastores, so neither the sync nor the deploy can auto-pick — the
# running estate lives on the vSAN one.
DATASTORE = "mgmt-domain-cl01-ds-vsan01"

# The VCF management portgroup, the same name on every lab, and the network the OVA's
# declared "VM Network" is mapped onto when the template is synced. `vm deploy` inherits it
# from the synced template and so needs no mapping of its own.
DVPG = "mgmt-domain-cl01-vds01-pg-vm-mgmt"

# The vSAN storage policy the lab makes for itself: an FTT=0 policy, the redundancy a
# single-node zPod's vSAN wants, created idempotently with `policy storage create` since 0.3.17.
# zbox-policy-demo's first disk sits on it — `ensure_policy_demo` binds the disk to it through
# the API, since the CLI still has no disk-policy-assign command.
FTT0_POLICY = "zpod-ftt0"

# The tag-based policy, the counterpart that matches a non-vSAN datastore (NFS-01). Creating
# it also creates the `tier` category and `standard` tag, datastore-associable. `ensure_policy_demo`
# now tags NFS-01 with it and puts zbox-policy-demo's second disk there, through the REST tag
# API and the API — the CLI has no `datastore tag` or disk-policy-assign command.
TAG_POLICY = "nfs-standard"
TAG_RULE = "tier:standard"

# A real, public installer image for the ISO tests, small enough to fetch on every rebuild
# and cache between them: Debian 13 "trixie", the netboot mini.iso (~64 MB). Uploaded to the
# files datastore with `datastore files upload` and attached to zbox-iso-demo — the whole
# point of item 4 is that the test's ISO is a genuine public image put there by the tool.
ISO_URL = ("https://deb.debian.org/debian/dists/trixie/main/installer-amd64/"
           "current/images/netboot/mini.iso")
ISO_NAME = "debian-13-trixie-mini.iso"
ISO_DATASTORE = "NFS-05"      # tests/lab.toml's files_datastore for the zpod labs
ISO_DIR = "ISOS"
ISO_CACHE = Path.home() / ".cache" / "zcli-vsphere" / ISO_NAME

# The standing standard vSwitch every network capture shows, on each host. The CLI lists
# and inspects standard vSwitches but has no command to *create* one, so this is the single
# step that reaches the host API directly instead of shelling out to `zcli-vsphere` — the
# documented exception the closing note used to call "left to do by hand".
VSWITCH = "vSwitch-lab"
VSWITCH_MTU = 1500
# Portgroups carrying the SAME name on every host: the tree merges these into one row,
# counted `HOSTS 3`, which is the standard-vSwitch case worth showing. (name, vlanId); 0 is
# untagged.
VSWITCH_SHARED_PGS = [("lab-isolated", 0), ("lab-dmz", 20)]
# One portgroup unique to each host — the case where two hosts running a switch of the same
# name disagree, which a merged view must not hide. The suffix is derived from the host name
# so the name looks arbitrary yet is identical across runs: a truly random one would make
# this step create a new portgroup every time and break the idempotency the tool promises.
VSWITCH_PRIVATE_PREFIX = "lab-priv-"

# The duplicate-name pair: two VMs that share one name, in two folders (vSphere allows a
# name to repeat across folders). It exists so the TUI and the CLI can prove they mark a
# task on the *one* VM it ran against, by moref, not on its same-named twin — the bug that
# lit both spinners when the match was on the name vCenter reports. The demo's task list
# and two contract tests hard-require two rows with this exact name and distinct morefs.
DUP_NAME = "zbox-duplicate"
DUP_FOLDERS = ("/mgmt-domain-dc01/vm/dup-a", "/mgmt-domain-dc01/vm/dup-b")

# The mixed-storage-policy demo: a small VM whose two disks sit on two different policies,
# which is what the `policy storage` captures and the website's per-disk pages are of. The
# CLI cannot create a bare VM, tag a datastore or bind a disk to a policy, so this reaches
# the API — the work the closing note used to hand to an operator by hand. Disk 0 (8 GB) on
# the vSAN datastore under `zpod-ftt0`; disk 1 (8 GB) on NFS-01 under `nfs-standard`, whose
# tag rule needs NFS-01 carrying `tier:standard` first.
POLICY_DEMO = "zbox-policy-demo"
POLICY_DEMO_FOLDER = "/mgmt-domain-dc01/vm"     # the vm root, as the recording had it
POLICY_DEMO_DISK_GB = 8
POLICY_DEMO_NFS = "NFS-01"

# The child resource pool the "detail: resource pool" page is of — its shares, limits and
# reservations are the numbers that page exists to render, so they are set to match. Created
# through the API: the CLI reads resource pools but has no command to make one. It also holds
# two VMs, so its "configured memory" is a real sum rather than zero, the way the page shows it.
POOL_NAME = "zpod-workloads"
POOL_MEMBERS = ("zbox-41", "zbox-42")

# A standing empty VM folder, so the folder-removal pages and tests have a folder they are
# allowed to remove without taking a workload with it.
EMPTY_FOLDER = "/mgmt-domain-dc01/vm/lab-staging"

# The datastore cluster the Storage-DRS page is of: two NFS datastores under one StoragePod
# with SDRS on, in manual mode. Also API-only — `datastore cluster` lists and inspects, it
# does not create — and its members are the file datastores that must be mounted first.
DSCLUSTER_NAME = "sddc-ds-cluster"
DSCLUSTER_MEMBERS = ("NFS-02", "NFS-03")

# The VLAN-tagged distributed portgroups the network pages show beside the system ones — a
# few plain VLANs, the everyday case a VCF deploy does not create. API-only, like the switch:
# `network vds` lists and inspects a distributed switch, it does not add a portgroup to one.
VDS_NAME = "mgmt-domain-cl01-vds01"
VDS_VLAN_PGS = {"VLAN42": 42, "VLAN43": 43, "VLAN44": 44}
VDS_PG_PORTS = 8

# A zbox with a real snapshot tree, so the `vm snapshot tree` and `vm snapshot info` captures
# have a subject on this lab instead of borrowing another environment's. Three deep, the shape
# the demo synthesises for zbox-03: a base, a branch off it taken with memory, and the branch
# tip current.
SNAPSHOT_VM = "zbox-snapshots"


@dataclass
class Vm:
    """One standing VM: a clone of the template, resized, addressed, and maybe more."""

    name: str
    octet: int          # the host part of its address; the subnet is discovered per env
    cpu: int
    mem_gb: int
    folder: str = FOLDER
    vapp: str | None = None        # placed in this vApp instead of a folder
    # Off by default: a box is only powered on when a test or a capture reads its
    # guest-reported state — the IP, the hostname, the VMware Tools section — which needs
    # the guest running. The rest sit off, so the lab carries no load it is not being
    # asked for, and a size slip can never thrash a host it was never started on.
    power_on: bool = False
    # Data set entries: (dataset, key, value, host_access, guest_access, description).
    datasets: list[tuple] = field(default_factory=list)
    iso: bool = False              # attach the lab's Debian ISO to this box's CD-ROM
    note: str = ""                 # printed after it is built, for the objects with a catch


# The data sets `test_live_cli.py` and the captures read back off zbox-35 and zbox-36.
DS_35 = [
    ("com.zpod.beacon", "magic_token", "41", "READ_WRITE", "READ_WRITE",
     "the guest writes this; the CLI watches it change"),
    ("com.zpod.beacon", "written_at", "1787512748", "READ_WRITE", "READ_WRITE", ""),
    ("com.zpod.fw", "applied", "2026-08-24T18:07:00Z", "READ_WRITE", "READ_ONLY",
     "packet filter, applied at boot"),
    ("com.zpod.fw", "rule.https", "allow 443 from any", "READ_WRITE", "READ_ONLY", ""),
    ("com.zpod.fw", "rule.ssh", "allow 22 from 10.60.59.0/26", "READ_WRITE", "READ_ONLY", ""),
    ("com.example.audit", "last_scan", "2026-08-24T09:12:00Z", "READ_WRITE", "NONE",
     "host-side bookkeeping"),
]
DS_36 = DS_35[:5]  # zbox-36 has the beacon and fw sets, not the audit one


VMS: list[Vm] = [
    # On: `vm info zbox-35 -s "identity, utilisation, vmware-tools"` and the IP/MAC search
    # captures all read what a running guest reports.
    Vm("zbox-35", 35, 2, 4, power_on=True, datasets=DS_35),
    # Off: its capture is `vm guest get-all -d com.zpod.fw`, and data sets are read through
    # vCenter, not the guest — they answer the same with the box powered off.
    Vm("zbox-36", 36, 2, 4, datasets=DS_36),
    # Off: no test or capture reads its guest state.
    Vm("zbox-41", 59, 1, 2),
    # Off: the multi-disk export tests use vcsa-export-test, not this single-disk box.
    Vm("zbox-42", 42, 1, 2,
       note="the export round trips build their own VM; this box is a spare, left off"),
    # On: the two DHCP boxes the `vapp-info` capture shows with their addresses.
    Vm("zbox-03", 58, 2, 4, power_on=True, folder=FOLDER, vapp="zbox-lab"),
    Vm("zbox-04", 51, 2, 4, power_on=True, folder=FOLDER, vapp="zbox-lab"),
    # On: `vm info zbox-iso-demo -s identity` shows the address a running guest reports.
    # The Debian ISO is fetched, uploaded and attached for it — see `ensure_iso`.
    Vm("zbox-iso-demo", 60, 2, 4, power_on=True, iso=True),
]

VAPP = "zbox-lab"  # holds zbox-03 and zbox-04


class Runner:
    """Runs `zcli-vsphere` against one env, or prints what it would run."""

    def __init__(self, env: str, *, dry_run: bool):
        self.env = env
        self.dry_run = dry_run
        # The console script from the active venv — the same interpreter that is running
        # this tool, so `uv run python tools/lab_setup.py` needs nothing else on PATH.
        self.exe = str(Path(sys.executable).with_name("zcli-vsphere"))

    def run(self, *args: str, capture: bool = False, check: bool = True) -> str:
        cmd = [self.exe, "-e", self.env, *args]
        if self.dry_run and not capture:
            print(f"    would run: {' '.join(args)}")
            return ""
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)  # noqa: S603
        if check and result.returncode != 0:
            raise SystemExit(f"! {' '.join(args)}\n{result.stdout}{result.stderr}")
        return result.stdout

    def discover(self) -> tuple[str, str]:
        """The target's (subnet, domain), read from the env rather than hardcoded.

        The subnet is the /24 of vCenter's own appliance — every VCF lab puts its estate on
        one management network — and the domain is the vCenter's own, the host minus its
        `vcsa.` prefix. So the addresses a box is deployed with are right on whatever lab
        this is, which is the difference between rebuilding zcli-qa and quietly building it
        with another lab's IPs.
        """
        import json

        out = self.run("--json", "vm", "info", "vcsa", "-s", "identity",
                       capture=True, check=False)
        ip = json.loads(out).get("ip_address") if out.strip() else None
        if not ip:
            raise SystemExit("! could not read vCenter's own address to find the subnet")
        subnet = ip.rsplit(".", 1)[0]

        envs = self.run("--json", "env", "list", capture=True, check=False)
        host = next((e.get("host", "") for e in json.loads(envs)
                     if e.get("name") == self.env), "")
        domain = host.split(".", 1)[1] if "." in host else self.env
        return subnet, domain

    def exists(self, tag: str, name: str) -> bool:
        """Whether a VM (or vApp) of this name is already on the target."""
        out = self.run("--json", tag, "list", capture=True, check=False)
        import json

        try:
            rows = json.loads(out) if out.strip() else []
        except json.JSONDecodeError:
            rows = []
        return any(r.get("name") == name for r in rows)


def ensure_template(run: Runner) -> None:
    """Sync the template onto the target if it is catalogued but not there yet."""
    import json

    print(f"template {TEMPLATE}")
    out = run.run("--json", "template", "list", capture=True, check=False)
    catalog = json.loads(out) if out.strip() else []
    entry = next((t for t in catalog if t.get("name") == TEMPLATE), None)
    if entry is None:
        raise SystemExit(f"! {TEMPLATE} is not in the catalog — `template add {TEMPLATE} "
                         "--url …` first (it is normally in the committed config)")
    if entry.get("synced", {}).get(run.env):
        print("  ✓ already synced")
        return
    print(f"  syncing {TEMPLATE} to {DATASTORE}")
    run.run("template", "sync", TEMPLATE, "--datastore", DATASTORE,
            "--network", f"VM Network={DVPG}", "-y")


def ensure_vapp(run: Runner) -> None:
    print(f"vApp {VAPP}")
    if run.exists("vapp", VAPP):
        print("  ✓ already there")
        return
    print(f"  creating {VAPP}")
    run.run("vapp", "create", VAPP, "--folder", FOLDER)


def ensure_vapp_members(run: Runner, members: list[str]) -> None:
    """Move the vApp's VMs into it — `vapp vm add`, the command lab_setup used to punt on.

    A VM is deployed to the folder (the CLI resolves `--pool` as a resource pool and will
    not place into a vApp at deploy time), then moved in here. vCenter treats moving a VM
    already in the target as a no-op, so this is safe to run on every rebuild.
    """
    if not members:
        return
    print(f"vApp {VAPP}: members")
    run.run("vapp", "vm", "add", VAPP, *members)
    for name in members:
        print(f"  ✓ {name} in {VAPP}")


def ensure_policy(run: Runner) -> None:
    """Create the lab's two storage policies with `policy storage create`, once each is
    missing: the FTT=0 vSAN one, and a tag-based one that matches any datastore (NFS-01)."""
    listing = run.run("policy", "storage", "list", capture=True, check=False)

    print(f"policy {FTT0_POLICY}")
    if FTT0_POLICY in listing:
        print("  ✓ already there")
    else:
        print(f"  creating {FTT0_POLICY} (vSAN FTT=0)")
        run.run("policy", "storage", "create", FTT0_POLICY, "--vsan-ftt", "0",
                "-d", "DANGER: no redundancy — a single disk or host failure loses the data")

    print(f"policy {TAG_POLICY}")
    if TAG_POLICY in listing:
        print("  ✓ already there")
    else:
        print(f"  creating {TAG_POLICY} (tag {TAG_RULE})")
        run.run("policy", "storage", "create", TAG_POLICY, "--tag", TAG_RULE,
                "-d", "generic policy for a tagged datastore — NFS/VMFS or vSAN")


def ensure_vswitch(run: Runner) -> None:
    """Create the standing ``vSwitch-lab`` standard vSwitch on every host, idempotently.

    The one step that is *not* a ``zcli-vsphere`` command: the CLI lists and inspects
    standard vSwitches but cannot create one, so this reaches ``HostNetworkSystem``
    directly. It adds only what is missing — the switch if absent, then each portgroup if
    absent — so a second run against a lab that already has it does nothing.

    Two kinds of portgroup, on purpose. ``VSWITCH_SHARED_PGS`` carry the same name on all
    three hosts, so the network tree merges them into one row counted ``HOSTS 3`` — the
    standard-vSwitch case the captures exist to show. One private portgroup per host carries
    a name unique to that host (a stable suffix of the host name), the case where two hosts
    running a switch of the same name disagree, which a merged view must not quietly hide.
    """
    import hashlib

    from pyVmomi import vim

    from zcli_vsphere import config, log
    from zcli_vsphere.vsphere import connect

    print(f"vSwitch {VSWITCH}")
    if run.dry_run:
        shared = ", ".join(name for name, _ in VSWITCH_SHARED_PGS)
        print(f"    would ensure {VSWITCH} on every host, with portgroups {shared} "
              f"(shared) and one {VSWITCH_PRIVATE_PREFIX}<per-host> each")
        return

    log.setup(quiet=True)
    env = config.resolve_env(config.load(), run.env)
    session = connect(env)
    hosts = session.collect(vim.HostSystem, ("name", "config.network"))

    for host in sorted(hosts, key=lambda h: h.get("name", "")):
        name = host.get("name", "?")
        network = host.get("config.network")
        if network is None:
            print(f"  {name}: no network config — skipped")
            continue
        ns = host["obj"].configManager.networkSystem
        have_sw = {s.name for s in (network.vswitch or [])}
        have_pg = {p.spec.name for p in (network.portgroup or [])
                   if getattr(getattr(p, "spec", None), "name", None)}

        if VSWITCH not in have_sw:
            spec = vim.host.VirtualSwitch.Specification(numPorts=128, mtu=VSWITCH_MTU)
            ns.AddVirtualSwitch(vswitchName=VSWITCH, spec=spec)
            print(f"  {name}: created {VSWITCH}")
        else:
            print(f"  {name}: {VSWITCH} present")

        suffix = hashlib.sha1(name.encode()).hexdigest()[:6]  # noqa: S324 - a label, not a digest
        wanted = [*VSWITCH_SHARED_PGS, (f"{VSWITCH_PRIVATE_PREFIX}{suffix}", 0)]
        for pg_name, vlan in wanted:
            if pg_name in have_pg:
                continue
            pgspec = vim.host.PortGroup.Specification(
                name=pg_name, vlanId=vlan, vswitchName=VSWITCH,
                policy=vim.host.NetworkPolicy())
            ns.AddPortGroup(portgrp=pgspec)
            print(f"  {name}: added portgroup {pg_name} (vlan {vlan})")


def ensure_duplicates(run: Runner) -> None:
    """Deploy the two same-named ``zbox-duplicate`` VMs, one per folder, idempotently.

    A per-folder check, not ``run.exists``: that matches by name, and the whole point here
    is two VMs with one name, so the first would make it call the second "already there".
    Each copy is a plain clone of the template, left powered off — nothing reads its guest,
    only that two rows share the name with distinct morefs.
    """
    import json

    print(f"vm {DUP_NAME} (the duplicate-name pair)")
    listing = run.run("--json", "vm", "list", capture=True, check=False)
    try:
        rows = json.loads(listing) if listing.strip() else []
    except json.JSONDecodeError:
        rows = []
    folders = run.run("--json", "folder", "list", capture=True, check=False)
    try:
        have_folders = {f.get("path") for f in (json.loads(folders) if folders.strip() else [])}
    except json.JSONDecodeError:
        have_folders = set()

    # A standing empty folder, kept beside the duplicate pair because both are VM-tree
    # folders this tool owns. It carries nothing — that is the point; the folder-removal
    # pages need one that can be removed without taking a workload with it.
    if EMPTY_FOLDER not in have_folders:
        run.run("folder", "create", EMPTY_FOLDER)
        print(f"  created empty folder {EMPTY_FOLDER}")
    else:
        print(f"  ✓ empty folder {EMPTY_FOLDER} present")

    for folder in DUP_FOLDERS:
        if folder not in have_folders:
            run.run("folder", "create", folder)
            print(f"  created folder {folder}")
        here = any(r.get("name") == DUP_NAME
                   and (r.get("path") or "").rsplit("/", 1)[0] == folder for r in rows)
        if here:
            print(f"  ✓ {DUP_NAME} already in {folder}")
            continue
        run.run("vm", "deploy", "--template", TEMPLATE, "--name", DUP_NAME,
                "--datastore", DATASTORE, "--folder", folder, "-y")
        print(f"  deployed {DUP_NAME} into {folder}")


def ensure_policy_demo(run: Runner) -> None:
    """Create the mixed-storage-policy demo VM via the API, idempotently.

    The CLI has no command to make a bare VM, tag a datastore, or bind a disk to a storage
    policy, so this one reaches the vCenter directly — the work the closing note used to
    hand to an operator. It builds a small VM (1 vCPU, 512 MB, no guest) with two 8 GB
    disks: disk 0 on the vSAN datastore under ``zpod-ftt0``, disk 1 on NFS-01 under
    ``nfs-standard``, whose tag rule needs NFS-01 carrying ``tier:standard`` first. If the
    VM is already there it is left alone.
    """
    from pyVmomi import vim

    from zcli_vsphere import config, log, ops, policies, rest
    from zcli_vsphere.vsphere import connect

    print(f"vm {POLICY_DEMO}")
    if run.exists("vm", POLICY_DEMO):
        print("  ✓ already there")
        return
    if run.dry_run:
        print(f"    would create {POLICY_DEMO}: 1 vCPU/512 MB, disk0 {POLICY_DEMO_DISK_GB} GB "
              f"{DATASTORE} ({FTT0_POLICY}), disk1 {POLICY_DEMO_DISK_GB} GB {POLICY_DEMO_NFS} "
              f"({TAG_POLICY}); {POLICY_DEMO_NFS} tagged {TAG_RULE}")
        return

    log.setup(quiet=True)
    env = config.resolve_env(config.load(), run.env)
    session = connect(env)

    pm = policies.manager(session)
    ids = {name: pid for pid, name in policies._policy_names(pm).items()}
    ftt0, nfs = ids.get(FTT0_POLICY), ids.get(TAG_POLICY)
    if not ftt0 or not nfs:
        raise SystemExit(f"! missing storage policies — run ensure_policy first "
                         f"({FTT0_POLICY}={ftt0}, {TAG_POLICY}={nfs})")

    stores = {r["obj"].name: r["obj"] for r in session.collect(vim.Datastore, ("name",))}
    vsan, nfs_ds = stores.get(DATASTORE), stores.get(POLICY_DEMO_NFS)
    if vsan is None or nfs_ds is None:
        raise SystemExit(f"! datastore missing ({DATASTORE}={vsan}, {POLICY_DEMO_NFS}={nfs_ds})")

    # The tag the second disk's policy matches on. Attached to the datastore, not a VM.
    client = rest.client_for(session)
    client.attach(client.find_tag(TAG_RULE), nfs_ds._moId, kind="Datastore")
    print(f"  tagged {POLICY_DEMO_NFS} {TAG_RULE}")

    dc = session.collect(vim.Datacenter, ("name", "vmFolder"))[0]["obj"]
    host = session.collect(vim.HostSystem, ("name",))[0]["obj"]
    pool = host.parent.resourcePool  # the cluster's root resource pool

    kb = POLICY_DEMO_DISK_GB * 1024 * 1024
    scsi = vim.vm.device.VirtualDeviceSpec(
        operation="add",
        device=vim.vm.device.VirtualLsiLogicController(
            key=1000, busNumber=0, sharedBus="noSharing"))

    def _disk(key: int, unit: int, store, profile_id: str):
        return vim.vm.device.VirtualDeviceSpec(
            operation="add", fileOperation="create",
            device=vim.vm.device.VirtualDisk(
                key=key, controllerKey=1000, unitNumber=unit, capacityInKB=kb,
                backing=vim.vm.device.VirtualDisk.FlatVer2BackingInfo(
                    diskMode="persistent", thinProvisioned=True, datastore=store,
                    fileName=f"[{store.name}]")),
            profile=[vim.vm.DefinedProfileSpec(profileId=profile_id)])

    spec = vim.vm.ConfigSpec(
        name=POLICY_DEMO, guestId="otherGuest64", numCPUs=1, memoryMB=512,
        files=vim.vm.FileInfo(vmPathName=f"[{DATASTORE}]"),
        deviceChange=[scsi, _disk(-101, 0, vsan, ftt0), _disk(-102, 1, nfs_ds, nfs)])
    ops.task(dc.vmFolder.CreateVM_Task(config=spec, pool=pool, host=host))
    print(f"  created {POLICY_DEMO}: disk0 on {DATASTORE} ({FTT0_POLICY}), "
          f"disk1 on {POLICY_DEMO_NFS} ({TAG_POLICY})")

    session.invalidate()
    vm = next((r["obj"] for r in session.collect(vim.VirtualMachine, ("name",))
               if r["obj"].name == POLICY_DEMO), None)
    if vm is not None:
        ops.task(vm.PowerOnVM_Task())
        print("  powered on")


def ensure_pool(run: Runner) -> None:
    """Create the ``zpod-workloads`` child resource pool via the API, idempotently.

    The CLI reads resource pools but cannot make one. Its shares, limits and reservations
    are set to the values the detail page renders — a custom CPU share and a normal memory
    share, one expandable reservation and one not — so the picture stays the one that page
    was drawn against. If the pool is already there it is left alone.
    """
    import json

    from pyVmomi import vim

    from zcli_vsphere import config, log
    from zcli_vsphere.vsphere import connect

    print(f"resource pool {POOL_NAME}")
    listing = run.run("--json", "pool", "list", capture=True, check=False)
    try:
        rows = json.loads(listing) if listing.strip() else []
    except json.JSONDecodeError:
        rows = []
    if run.dry_run:
        verb = "ensure members of" if any(r.get("name") == POOL_NAME for r in rows) else "create"
        print(f"    would {verb} {POOL_NAME} ({', '.join(POOL_MEMBERS)})")
        return

    log.setup(quiet=True)
    session = connect(config.resolve_env(config.load(), run.env))
    cluster = session.collect(vim.ClusterComputeResource, ("name", "resourcePool"))[0]["obj"]
    root = cluster.resourcePool
    pool = next((child for child in root.resourcePool if child.name == POOL_NAME), None)
    if pool is None:
        spec = vim.ResourceConfigSpec(
            cpuAllocation=vim.ResourceAllocationInfo(
                reservation=8000, limit=48000, expandableReservation=True,
                shares=vim.SharesInfo(level=vim.SharesInfo.Level.custom, shares=8000)),
            memoryAllocation=vim.ResourceAllocationInfo(
                reservation=16384, limit=131072, expandableReservation=False,
                shares=vim.SharesInfo(level=vim.SharesInfo.Level.normal, shares=163840)))
        pool = root.CreateResourcePool(name=POOL_NAME, spec=spec)
        print(f"  created {POOL_NAME}")
    else:
        print(f"  ✓ {POOL_NAME} present")

    # Two VMs live in it, so the pool's "configured memory" is their sum rather than zero.
    here = {vm.name for vm in pool.vm}
    vms = {r["obj"].name: r["obj"] for r in session.collect(vim.VirtualMachine, ("name",))}
    move = [vms[m] for m in POOL_MEMBERS if m in vms and m not in here]
    if move:
        pool.MoveIntoResourcePool(list=move)
        print(f"  moved {', '.join(vm.name for vm in move)} into {POOL_NAME}")


def ensure_dscluster(run: Runner) -> None:
    """Create the ``sddc-ds-cluster`` datastore cluster via the API, idempotently.

    A StoragePod holding two NFS datastores with Storage DRS enabled in manual mode — the
    shape the Storage-DRS pages are of. The CLI lists and inspects datastore clusters but
    cannot make one, so this reaches the API: create the pod in the datastore folder, move
    the members in, then configure SDRS. Needs the member datastores mounted first (see the
    closing note). If the cluster is already there it is left alone.
    """
    import json

    from pyVmomi import vim

    from zcli_vsphere import config, log, ops
    from zcli_vsphere.vsphere import connect

    print(f"datastore cluster {DSCLUSTER_NAME}")
    listing = run.run("--json", "datastore", "cluster", "list", capture=True, check=False)
    try:
        rows = json.loads(listing) if listing.strip() else []
    except json.JSONDecodeError:
        rows = []
    if any(r.get("name") == DSCLUSTER_NAME for r in rows):
        print("  ✓ already there")
        return
    if run.dry_run:
        print(f"    would create {DSCLUSTER_NAME} with {', '.join(DSCLUSTER_MEMBERS)} + SDRS")
        return

    log.setup(quiet=True)
    session = connect(config.resolve_env(config.load(), run.env))
    stores = {r["obj"].name: r["obj"] for r in session.collect(vim.Datastore, ("name",))}
    missing = [m for m in DSCLUSTER_MEMBERS if m not in stores]
    if missing:
        raise SystemExit(f"! member datastore(s) not mounted: {', '.join(missing)} — mount "
                         "the file datastores first (see the closing note)")
    ds_folder = session.collect(vim.Datacenter, ("name", "datastoreFolder"))[0]["obj"].datastoreFolder
    pod = ds_folder.CreateStoragePod(name=DSCLUSTER_NAME)
    ops.task(pod.MoveIntoFolder_Task(list=[stores[m] for m in DSCLUSTER_MEMBERS]))
    srm = session.si.content.storageResourceManager
    spec = vim.storageDrs.ConfigSpec(podConfigSpec=vim.storageDrs.PodConfigSpec(
        enabled=True, defaultVmBehavior="manual", defaultIntraVmAffinity=True,
        ioLoadBalanceEnabled=False, loadBalanceInterval=480))
    ops.task(srm.ConfigureStorageDrsForPod_Task(pod=pod, spec=spec, modify=True))
    print(f"  created {DSCLUSTER_NAME} with {', '.join(DSCLUSTER_MEMBERS)} + SDRS (manual)")


def ensure_dvportgroups(run: Runner) -> None:
    """Create the VLAN-tagged distributed portgroups on the VDS, idempotently.

    ``network vds`` lists and inspects a distributed switch but cannot add a portgroup to
    one, so this reaches the API. Each is a static (early-binding) portgroup carrying one
    VLAN. Only the ones missing are added, so a second run does nothing.
    """
    import json

    from pyVmomi import vim

    from zcli_vsphere import config, log, ops
    from zcli_vsphere.vsphere import connect

    print(f"dvportgroups on {VDS_NAME}")
    listing = run.run("--json", "network", "list", capture=True, check=False)
    try:
        have = {r.get("name") for r in (json.loads(listing) if listing.strip() else [])}
    except json.JSONDecodeError:
        have = set()
    todo = {name: vlan for name, vlan in VDS_VLAN_PGS.items() if name not in have}
    if not todo:
        print("  ✓ already there")
        return
    if run.dry_run:
        print(f"    would create {', '.join(sorted(todo))} on {VDS_NAME}")
        return

    log.setup(quiet=True)
    session = connect(config.resolve_env(config.load(), run.env))
    dvs = next((r["obj"] for r in session.collect(vim.DistributedVirtualSwitch, ("name",))
                if r["obj"].name == VDS_NAME), None)
    if dvs is None:
        raise SystemExit(f"! distributed switch {VDS_NAME} not found")
    vmware = vim.dvs.VmwareDistributedVirtualSwitch
    specs = [
        vim.dvs.DistributedVirtualPortgroup.ConfigSpec(
            name=name, numPorts=VDS_PG_PORTS, type="earlyBinding",
            defaultPortConfig=vmware.VmwarePortConfigPolicy(
                vlan=vmware.VlanIdSpec(vlanId=vlan, inherited=False)))
        for name, vlan in sorted(todo.items())]
    ops.task(dvs.AddDVPortgroup_Task(specs))
    print(f"  created {', '.join(sorted(todo))}")


def ensure_snapshots(run: Runner) -> None:
    """Deploy the snapshot-tree fixture VM and take a three-deep tree on it, idempotently.

    Real snapshots, through the same ``vm snapshot create`` an operator runs — a base taken
    powered off, a branch taken with memory once it is on, and the tip current — so the
    ``vm snapshot tree`` and ``vm snapshot info`` captures have a subject on this lab rather
    than pointing at another environment. If the VM already carries snapshots it is left alone.
    """
    import json

    print(f"vm {SNAPSHOT_VM} (snapshot-tree fixture)")
    if run.exists("vm", SNAPSHOT_VM):
        listed = run.run("--json", "vm", "snapshot", "list", capture=True, check=False)
        try:
            rows = json.loads(listed) if listed.strip() else []
        except json.JSONDecodeError:
            rows = []
        if any(r.get("vm") == SNAPSHOT_VM for r in rows):
            print("  ✓ already there with snapshots")
            return
    if run.dry_run:
        print(f"    would deploy {SNAPSHOT_VM} and take a three-deep snapshot tree on it")
        return

    if not run.exists("vm", SNAPSHOT_VM):
        run.run("vm", "deploy", "--template", TEMPLATE, "--name", SNAPSHOT_VM,
                "--datastore", DATASTORE, "--folder", FOLDER, "-y")
        print(f"  deployed {SNAPSHOT_VM}")
    run.run("vm", "snapshot", "create", SNAPSHOT_VM, "base install",
            "--description", "the OVA, first boot")
    run.run("vm", "on", SNAPSHOT_VM, "-y", check=False)
    run.run("vm", "snapshot", "create", SNAPSHOT_VM, "before upgrade", "--memory",
            "--description", "before the 9.1 upgrade")
    run.run("vm", "snapshot", "create", SNAPSHOT_VM, "after upgrade",
            "--description", "after the 9.1 upgrade")
    print(f"  took a three-deep snapshot tree on {SNAPSHOT_VM}")


def ensure_iso(run: Runner) -> str | None:
    """Fetch the Debian ISO, upload it with `datastore files upload`, return its path.

    Idempotent both ways: the download is cached under ~/.cache, and the upload is skipped
    when the datastore already lists the file. The returned path is what `vm hw iso` mounts.

    Skips cleanly when the files datastore is not present — an env rebuild often stands the
    NFS datastores up separately, and the ISO box is the only object that needs one; the
    rest of the lab is built regardless, and this reruns once the datastore exists.
    """
    ds_dir = f"{ISO_DATASTORE}:/{ISO_DIR}"
    ds_path = f"{ds_dir}/{ISO_NAME}"
    print(f"iso {ISO_NAME}")
    if run.dry_run:
        print(f"  would fetch {ISO_URL}")
        print(f"  would upload to {ds_path}")
        return ds_path
    if ISO_DATASTORE not in run.run("datastore", "list", capture=True, check=False):
        print(f"  ! {ISO_DATASTORE} is not present — skipping the ISO; create it and rerun")
        return None
    # Idempotency check over --json, not the table: the table truncates a name this long,
    # and the call tolerates a folder that does not exist yet (the listing simply fails).
    listing = run.run("--json", "datastore", "files", "list", ds_dir, capture=True,
                      check=False)
    if ISO_NAME in listing:
        print("  ✓ already on the datastore")
        return ds_path
    if not ISO_CACHE.exists():
        print(f"  fetching {ISO_URL}")
        ISO_CACHE.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(ISO_URL, ISO_CACHE)  # noqa: S310 - a pinned https URL
    print(f"  uploading to {ds_path}")
    # To the full file path, not the folder: on a fresh datastore the ISOS folder does not
    # exist, and `upload <local> NFS-05:/ISOS` writes a *file* named ISOS rather than putting
    # the ISO inside a folder. Naming the destination file makes the tool create the folder.
    run.run("datastore", "files", "upload", str(ISO_CACHE), ds_path)
    return ds_path


def ensure_vm(run: Runner, vm: Vm, subnet: str, domain: str) -> None:
    print(f"vm {vm.name}")
    if run.exists("vm", vm.name):
        print("  ✓ already there")
        return

    # The gateway and resolver follow the lab's own convention — first and second host on
    # the management subnet — the same shape zcli-qa uses.
    props = {
        "guestinfo.hostname": vm.name,
        "guestinfo.ipaddress": f"{subnet}.{vm.octet}",
        "guestinfo.netprefix": NETPREFIX,
        "guestinfo.gateway": f"{subnet}.1",
        "guestinfo.dns": f"{subnet}.2",
        "guestinfo.domain": domain,
        "guestinfo.password": ROOT_PASSWORD,
    }
    # Always to a folder: the CLI resolves `--pool` as a resource pool, and a vApp is a
    # different kind of object it will not find there — placing a VM inside a vApp has no
    # command yet, so the two vApp members are deployed here and moved in by hand (noted
    # at the end).
    deploy = ["vm", "deploy", "--template", TEMPLATE, "--name", vm.name,
              "--datastore", DATASTORE, "--folder", vm.folder, "-y"]
    for key, value in props.items():
        deploy += ["--props", f"{key}={value}"]
    print(f"  deploying from {TEMPLATE}")
    run.run(*deploy)

    # The template is one size; each box is resized to what its test expects.
    run.run("vm", "hw", "set", vm.name, "--cpu", str(vm.cpu), "--memory", f"{vm.mem_gb}G", "-y")

    if vm.datasets:
        # Data sets need virtual hardware ≥ vmx-20; the template clones to vmx-14, so the
        # box is upgraded first (it is still powered off from the deploy, which is what the
        # upgrade wants).
        run.run("vm", "hw", "upgrade", vm.name, "-y")

    for dataset, key, value, host_access, guest_access, description in vm.datasets:
        args = ["vm", "guest", "set", vm.name, key, value, "-d", dataset,
                "--host-access", host_access, "--guest-access", guest_access]
        if description:
            args += ["--description", description]
        run.run(*args)

    if vm.power_on:
        # Non-fatal: a box that will not power on because the lab is short on memory is a
        # capacity problem, not a reason to abandon the rest of the rebuild. The object is
        # there; it can be started when there is room.
        out = run.run("vm", "on", vm.name, "-y", check=False)
        if "task failed" in out.lower() or "✗" in out:
            print(f"  ! could not power on {vm.name} (lab capacity?) — it is built, "
                  "start it when there is room")

    if vm.note:
        print(f"  note: {vm.note}")


def attach_iso(run: Runner, name: str, iso_path: str) -> None:
    """Mount the lab ISO on a box's CD-ROM — its own step, so it runs whether the VM was
    just built or was already there (mounting the same ISO again is a no-op).

    Non-fatal: the host connecting the CD needs the ISO's datastore mounted on it, and that
    mount is the one manual step this tool cannot do. A failure here says so rather than
    abandoning the rest of the rebuild.
    """
    print(f"vm {name}: iso")
    out = run.run("vm", "hw", "iso", name, "--iso", iso_path, check=False)
    if "task failed" in out.lower() or "✗" in out:
        print(f"  ! could not attach {ISO_NAME} — the host needs {ISO_DATASTORE} mounted "
              "to connect the CD (see the note below)")
    else:
        print(f"  ✓ {ISO_NAME} attached")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("env", help="the environment to build the objects on")
    parser.add_argument("--only", help="one object by name")
    parser.add_argument("--dry-run", action="store_true",
                        help="say what it would do, touch nothing")
    args = parser.parse_args()

    run = Runner(args.env, dry_run=args.dry_run)
    wanted = [vm for vm in VMS if not args.only or vm.name == args.only]
    if args.only and not wanted and args.only not in (
            VAPP, TEMPLATE, FTT0_POLICY, VSWITCH, DUP_NAME, POLICY_DEMO,
            POOL_NAME, DSCLUSTER_NAME, VDS_NAME, SNAPSHOT_VM):
        raise SystemExit(f"no object named {args.only!r} — have: "
                         + ", ".join(vm.name for vm in VMS))

    subnet, domain = run.discover()
    print(f"target {args.env}: subnet {subnet}.0/24, domain {domain}\n")

    if not args.only or args.only == TEMPLATE:
        ensure_template(run)
    if not args.only or args.only == VAPP or any(vm.vapp for vm in wanted):
        ensure_vapp(run)
    if not args.only or args.only == FTT0_POLICY:
        ensure_policy(run)
    if not args.only or args.only == VSWITCH:
        ensure_vswitch(run)
    if not args.only or args.only == DUP_NAME:
        ensure_duplicates(run)
    if not args.only or args.only == POLICY_DEMO:
        ensure_policy_demo(run)
    if not args.only or args.only == DSCLUSTER_NAME:
        ensure_dscluster(run)
    if not args.only or args.only == VDS_NAME:
        ensure_dvportgroups(run)
    if not args.only or args.only == SNAPSHOT_VM:
        ensure_snapshots(run)

    # The ISO is fetched and uploaded once, before the box that mounts it is built.
    iso_path = None
    if any(vm.iso for vm in wanted):
        iso_path = ensure_iso(run)

    for vm in wanted:
        ensure_vm(run, vm, subnet, domain)

    # The ISO is mounted after the boxes exist, its own idempotent step.
    if iso_path:
        for vm in wanted:
            if vm.iso:
                attach_iso(run, vm.name, iso_path)

    # The vApp members are deployed to the folder, then moved in — no longer by hand.
    ensure_vapp_members(run, [vm.name for vm in wanted if vm.vapp])

    # After the boxes, not before: the pool's members are two of them, and on a fresh lab a
    # pool made first was made empty — its page then had no configured memory to show.
    if not args.only or args.only == POOL_NAME:
        ensure_pool(run)

    print()
    print("standing objects ensured. Left to do by hand on a new lab, before this runs — the")
    print("filer is zPodFactory's, not vCenter's: NFS-02 … NFS-05, a small disk each on zcore,")
    print("exported to the lab subnet and mounted on every host. For each nn:")
    print("  · zcli zpod storage add <zpod> --size 20")
    print(f"  · zcli zpod nfs add <zpod> STORAGEnn NFS-nn --clients {subnet}.0/26")
    print(f"  · zcli-vsphere -e {args.env} datastore add NFS-nn --server zcore.{domain} "
          "--folder /FILER/STORAGEnn/NFS-nn -y")


if __name__ == "__main__":
    main()
