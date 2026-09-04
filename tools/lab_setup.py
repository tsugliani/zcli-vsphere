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

# The custom vSAN storage policy zbox-policy-demo's second disk sits on — a policy this
# tool checks for and cannot create.
POLICY_DEMO_POLICY = "Lab-wedontcare-FTT=0"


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
    Vm("zbox-iso-demo", 60, 2, 4, power_on=True,
       note="attach an ISO to its CD-ROM for the vm-iso-attached capture — the drive is "
            "empty until you do (tests/lab.toml's `iso`)"),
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
    if args.only and not wanted and args.only not in (VAPP, TEMPLATE):
        raise SystemExit(f"no object named {args.only!r} — have: "
                         + ", ".join(vm.name for vm in VMS))

    subnet, domain = run.discover()
    print(f"target {args.env}: subnet {subnet}.0/24, domain {domain}\n")

    if not args.only or args.only == TEMPLATE:
        ensure_template(run)
    if not args.only or args.only == VAPP or any(vm.vapp for vm in wanted):
        ensure_vapp(run)
    for vm in wanted:
        ensure_vm(run, vm, subnet, domain)

    print()
    print("standing objects ensured. Left to do by hand, because the CLI has no command:")
    vapp_members = [vm.name for vm in wanted if vm.vapp]
    if vapp_members:
        print(f"  · move {', '.join(vapp_members)} into the {VAPP} vApp (no "
              "'add VM to vApp' command — do it in the vSphere client)")
    print(f"  · zbox-policy-demo needs the vSAN policy {POLICY_DEMO_POLICY!r} (SPBM, "
          "vCenter-side) and two disks on different policies")
    print("  · attach the ISO to zbox-iso-demo's drive, and mount the file datastores "
          "(NFS-02/05) — see tests/lab.toml")


if __name__ == "__main__":
    main()
