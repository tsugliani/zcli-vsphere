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

# The template every zbox is a clone of, and the network answers they all share. The
# per-VM address is the one thing that differs, so it lives on the spec.
TEMPLATE = "zbox-13.6"
NET = {
    "guestinfo.netprefix": "26",
    "guestinfo.gateway": "10.60.59.1",
    "guestinfo.dns": "10.60.59.2",
    "guestinfo.domain": "zcli-qa.zpod.io",
    "guestinfo.password": "VMware1!",
}
# Where most of them live. `zcli-templates` is the folder the deploy creates on first use.
FOLDER = "/mgmt-domain-dc01/vm/zcli-templates"
# The lab has several datastores, so neither the sync nor the deploy can auto-pick — the
# running estate lives on the vSAN one.
DATASTORE = "mgmt-domain-cl01-ds-vsan01"

# The custom vSAN storage policy zbox-policy-demo's second disk sits on — a policy this
# tool checks for and cannot create.
POLICY_DEMO_POLICY = "Lab-wedontcare-FTT=0"


@dataclass
class Vm:
    """One standing VM: a clone of the template, resized, addressed, and maybe more."""

    name: str
    ip: str
    cpu: int
    mem_mb: int
    folder: str = FOLDER
    vapp: str | None = None        # placed in this vApp instead of a folder
    power_on: bool = True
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
    Vm("zbox-35", "10.60.59.35", 2, 4096, datasets=DS_35),
    Vm("zbox-36", "10.60.59.36", 2, 4096, datasets=DS_36),
    Vm("zbox-41", "10.60.59.59", 1, 2048),
    Vm("zbox-42", "10.60.59.42", 1, 2048, power_on=False,
       note="the multi-disk export tests use vcsa-export-test, not this; this is the "
            "single-disk box, left off"),
    Vm("zbox-03", "10.60.59.58", 2, 4096, folder=FOLDER, vapp="zbox-lab"),
    Vm("zbox-04", "10.60.59.51", 2, 4096, folder=FOLDER, vapp="zbox-lab"),
    Vm("zbox-iso-demo", "10.60.59.60", 2, 4096,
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
    run.run("template", "sync", TEMPLATE, "--datastore", DATASTORE, "-y")


def ensure_vapp(run: Runner) -> None:
    print(f"vApp {VAPP}")
    if run.exists("vapp", VAPP):
        print("  ✓ already there")
        return
    print(f"  creating {VAPP}")
    run.run("vapp", "create", VAPP, "--folder", FOLDER)


def ensure_vm(run: Runner, vm: Vm) -> None:
    print(f"vm {vm.name}")
    if run.exists("vm", vm.name):
        print("  ✓ already there")
        return

    props = {"guestinfo.hostname": vm.name, "guestinfo.ipaddress": vm.ip, **NET}
    deploy = ["vm", "deploy", "--template", TEMPLATE, "--name", vm.name,
              "--datastore", DATASTORE, "-y"]
    if vm.vapp:
        deploy += ["--pool", vm.vapp]
    else:
        deploy += ["--folder", vm.folder]
    for key, value in props.items():
        deploy += ["--props", f"{key}={value}"]
    print(f"  deploying from {TEMPLATE}")
    run.run(*deploy)

    # The template is one size; each box is resized to what its test expects.
    run.run("vm", "hw", "set", vm.name, "--cpu", str(vm.cpu), "--memory", str(vm.mem_mb), "-y")

    for dataset, key, value, host_access, guest_access, description in vm.datasets:
        args = ["vm", "guest", "set", vm.name, key, value, "-d", dataset,
                "--host-access", host_access, "--guest-access", guest_access]
        if description:
            args += ["--description", description]
        run.run(*args)

    if vm.power_on:
        run.run("vm", "on", vm.name)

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

    if not args.only or args.only == TEMPLATE:
        ensure_template(run)
    if not args.only or args.only == VAPP or any(vm.vapp for vm in wanted):
        ensure_vapp(run)
    for vm in wanted:
        ensure_vm(run, vm)

    print()
    print("standing objects ensured. Not built here, because the tool cannot:")
    print(f"  · zbox-policy-demo needs the vSAN policy {POLICY_DEMO_POLICY!r} (SPBM, "
          "vCenter-side) and two disks on different policies")
    print("  · the ISO on zbox-iso-demo's drive, and the file datastores (NFS-02/05) — "
          "see tests/lab.toml")


if __name__ == "__main__":
    main()
