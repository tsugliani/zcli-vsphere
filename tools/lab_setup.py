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

* the ``zbox-13.6`` template, synced to the target — run ``template sync zbox-13.6`` first,
  or this does it for you if the template is in the catalog;
* for ``zbox-iso-demo``'s CD-ROM, an ISO on the files datastore (``tests/lab.toml``'s
  ``iso``): without it the box is still built, just with an empty drive;
* for ``zbox-policy-demo``'s mixed-policy disks, the vSAN storage policy named below must
  exist — SPBM policies are a vCenter concern this tool does not reach into.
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
TEMPLATE = "zbox-13.6"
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
# zbox-policy-demo's second disk sits on it — the disk-to-policy assignment is still done in
# the client, but the policy itself is no longer a manual prerequisite.
FTT0_POLICY = "zpod-ftt0"

# The tag-based policy, the counterpart that matches a non-vSAN datastore (NFS-01). Creating
# it also creates the `tier` category and `standard` tag, datastore-associable. Tagging
# NFS-01 with it, and putting a zbox-policy-demo disk on it, are still client actions — the
# tool has no `datastore tag` or disk-policy-assign command yet.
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
        out = run.run("vm", "on", vm.name, check=False)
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
    if args.only and not wanted and args.only not in (VAPP, TEMPLATE, FTT0_POLICY, VSWITCH):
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

    print()
    print("standing objects ensured. Left to do by hand, because the CLI has no command:")
    print(f"  · the mixed-policy demo — tag NFS-01 with {TAG_RULE!r}, put one zbox-policy-demo "
          f"disk on {FTT0_POLICY!r} (vSAN) and one on {TAG_POLICY!r} (NFS-01). Both policies "
          "are created for you; tagging a datastore and assigning a disk's policy are client "
          "actions the tool has no command for yet")
    print("  · mount the file datastores (NFS-02/05) on the hosts — see tests/lab.toml")


if __name__ == "__main__":
    main()
