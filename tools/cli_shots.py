#!/usr/bin/env python
"""Capture the CLI's own output as SVG, so the website can show both surfaces.

The TUI's pictures come out of the snapshot suite, which means a screen cannot appear on
the website unless a test renders it. The CLI had no equivalent: its examples were typed
by hand into the page, and one of them named a field that did not exist.

So these are captured the same way an operator would — by running the command with
`--svg`, against a real vCenter — and committed beside the TUI shots. A live environment
is needed to refresh them, like `tools/capture.py`; the site builds from what is committed.

    uv run python tools/cli_shots.py cloud
    uv run python tools/cli_shots.py cloud --only host-info

The pairing with a TUI shot is in `tools/site_data.py`: a use case names one of each, and
the website offers them as two tabs over the same question.
"""

from __future__ import annotations

import argparse
import html as html_mod
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "website" / "assets" / "cli"

# Only these estates may appear in a picture. They are nested, temporary labs built to
# validate this tool; anything else is somebody's actual infrastructure.
LAB_DOMAINS = (".zpod.io", ".zpod.lab", ".cloud.lab")

# The configuration these run against — deliberately not the operator's own. `env list`,
# `doctor` and `--all-envs find` print whatever is registered, so capturing against a
# personal config publishes every vCenter in it: two of them ended up in 42 files, the
# website, the build book and the search index, and stayed there for eight releases. A
# capture-only config cannot leak an estate it does not contain.
#
# `refuse_foreign_environments` is the half that does not depend on remembering this: it
# reads whichever config is actually in use and stops before the first shot if anything in
# it sits outside `LAB_DOMAINS`.
CAPTURE_CONFIG = Path(
    os.environ.get("ZCLI_VSPHERE_CAPTURE_CONFIG")
    or Path.home() / ".config" / "zcli-vsphere-captures"
)

def guest_login(env: str) -> dict[str, str]:
    """The guest OS login the `vm guest` captures run with, from `tests/lab.toml`.

    The same login the live tier uses, read from the one file that is the allow list, so a
    capture of a guest's processes is taken the way the test is — and a lab that names no
    guest in its target block simply gets no guest shots.
    """
    import tomllib

    spec = tomllib.loads((ROOT / "tests" / "lab.toml").read_text())
    target = ((spec.get("env") or {}).get(env) or {}).get("target") or {}
    if not target.get("guest_user"):
        return {}
    return {"ZCLI_VSPHERE_GUEST_USER": target["guest_user"],
            "ZCLI_VSPHERE_GUEST_PASSWORD": target.get("guest_password", "")}


def _capture_env(env: str) -> dict[str, str]:
    """What every capture subprocess runs under: the capture-only config, and the guest login."""
    return {**os.environ, "ZCLI_VSPHERE_CONFIG_DIR": str(CAPTURE_CONFIG), **guest_login(env)}


# How many captures run at once. Six because that is where the wall time stops falling on
# the machine this is refreshed from — past it the vCenter is not the limit and neither is
# the network, the box simply runs out of cores to start interpreters on. `--jobs` lowers
# it for an estate that would rather not answer six at a time.
JOBS = 6

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture_size import CLI_WIDTH  # noqa: E402

sys.path.insert(0, str(ROOT))
from rich.cells import cell_len  # noqa: E402
from rich.text import Text  # noqa: E402

from zcli_vsphere import config  # noqa: E402

# ── the one capture that changes an estate ───────────────────────────────────────────
#
# `vm hw upgrade` works once per machine. After it the VM is at the newest version and the
# same command answers "Virtual machine compatibility is already up-to-date" and exits 5 —
# so a capture pointed at a VM that stays produces a real picture once and a refusal at
# every refresh after. That is not hypothetical: this shot was pointed at `zbox-03`, went
# stale the moment `zbox-03` had been upgraded, and the website carried a hardware-upgrade
# picture from a previous generation until somebody noticed.
#
# So the machine is made for the picture. `zbox-13.8` deploys at vmx-14 and lands powered
# off, which is exactly the state the shot needs; the upgrade in the picture is a real one;
# and the VM is destroyed before the run ends. Nothing in the lab is left changed, and the
# next refresh takes the same picture rather than a photograph of a refusal.
#
# Deployed first and destroyed last, outside the pool: a `vm rm` racing the capture that
# needs the machine is the one ordering this must not get wrong.
STAGED_VM = "zbox-hwshot"

# The find-by-address shots search for zbox-35 — an address the recorded estate the TUI
# draws and the live lab this runs against both carry. These are tokens, not literals:
# `main` fills them in from the recorded estate for the capture environment just before the
# shot runs (`_zbox35_identity`). So the shot stays a real `find <address>` an operator could
# type, but the lab can renumber zbox-35 — a new subnet, a new adapter — with nothing to keep
# in step by hand, and a capture is never a picture of a search that found nothing.
ADDRESS_OF_ZBOX_35 = "{zbox35-address}"
MAC_OF_ZBOX_35 = "{zbox35-mac}"


def _zbox35_identity(env: str) -> tuple[str, str]:
    """zbox-35's guest address and MAC, read from the recorded estate for ``env``.

    The estate is recorded from the same lab these captures run against, so the values it
    holds are the ones the live lab will answer to — which is what lets reading them here,
    rather than writing them out, keep the find shots current across a re-record for free.
    """
    import json

    estate = ROOT / "zcli_vsphere" / "estates" / f"{env}.json"
    if not estate.exists():
        sys.exit(f"! no recorded estate for {env!r} — the find-by-address shots read "
                 f"zbox-35's address from {estate}; record it first")
    data = json.loads(estate.read_text())
    vm = next((r for r in data["rows"]["vm"] if r.get("name") == "zbox-35"), None)
    if vm is None or not vm.get("guest.ipAddress") or not data.get("macs", {}).get(vm["moref"]):
        sys.exit(f"! zbox-35 has no recorded address/MAC in {estate} — deploy it with "
                 "`lab_setup.py` and re-record before capturing the find-by-address shots")
    return vm["guest.ipAddress"], data["macs"][vm["moref"]]

# The other way a capture may name a mutating verb: because the picture *is* the tool
# refusing it. `vm-hw-refused` upgrades a running VM, which vSphere will not do, and the
# refusal is the whole content of the shot. Nothing changes, which is why it is safe — and
# what makes that checkable is the exit code, so a shot listed here must expect a non-zero
# one. A refusal capture that expects success is a capture that succeeded in changing
# something.
REFUSALS = frozenset({"vm-hw-refused", "protected-refused"})

STAGED: dict[str, dict[str, list[list[str]]]] = {
    "vm-hw-upgrade": {
        # `rm` first, so a run that died before its teardown does not leave a machine that
        # is already upgraded — which would make this shot fail exactly the way it fails
        # when it is pointed at a VM that stays.
        "make": [["vm", "rm", STAGED_VM, "-y"], ["vm", "deploy", "--template", "zbox-13.8",
                                                 "--name", STAGED_VM]],
        "drop": [["vm", "rm", STAGED_VM, "-y"]],
    },
}



# (name, [command], expected exit, environment). The terminal width is not part of a shot:
# it comes from `tools/capture_size.py`, which the TUI snapshots read too, because the two
# surfaces sit side by side on every page of the website and two widths there is the
# comparison arguing with itself. It was seven widths — 100, 104, 110, 118, 120, 124, 130 —
# each chosen by whoever hit a truncation that day, and the website scales a capture to its
# column, so they rendered at seven different zoom levels beside each other.
#
# The exit code is part of the shot. A `--section ?` listing and a refused value both exit
# 2 *by design*, and they are two of the outputs most worth showing: what this tool does
# when you ask it something it cannot answer is a feature, not a failure to screenshot.
SHOTS: list[tuple] = [
    ("vm-list", ["vm", "list", "--limit", "8"]),
    ("vm-info", ["vm", "info", "zbox-35", "-s", "identity, utilisation, vmware-tools"]),
    ("host-info", ["host", "info", "esxi11.zcli-qa.zpod.io",
                   "-s", "state, hardware, load"]),
    ("host-storage", ["host", "info", "esxi11.zcli-qa.zpod.io", "-s", "storage-devices"]),
    # The audit the command was written for: the page-sharing tunables on one host, with
    # the defaults beside them. Filtered rather than whole — thirteen hundred rows is not
    # a picture.
    ("host-settings-mem", ["host", "settings", "list", "esxi11.zcli-qa.zpod.io",
                           "--filter", "Mem.Share"]),
    ("host-settings-changed", ["host", "settings", "list", "esxi11.zcli-qa.zpod.io",
                               "--changed"]),
    # The two the nested-lab page is about, each through `get`, because the summary is the
    # half of the story a value cannot tell.
    ("host-settings-largepage", ["host", "settings", "get", "esxi11.zcli-qa.zpod.io",
                                 "Mem.AllocGuestLargePage"]),
    ("host-settings-salting", ["host", "settings", "get", "esxi11.zcli-qa.zpod.io",
                               "Mem.ShareForceSalting"]),
    ("host-settings-mem-after", ["host", "settings", "list", "esxi11.zcli-qa.zpod.io",
                                 "--filter", "Mem.", "--changed"]),
    # The cluster form: every host in one argument, and the line saying whether they agree.
    ("host-settings-cluster", ["host", "settings", "list", "mgmt-domain-cl01",
                               "--filter", "Mem.ShareForceSalting"]),
    # `host esxcli`, over the SOAP API: the same command the host's own shell runs, one host
    # or the whole cluster. `ipv4 get` is a narrow table, `ntp get` a block per host — the
    # layout the host's esxcli would choose — and a bare namespace lists what is under it.
    ("esxcli-ipv4", ["host", "esxcli", "esxi11.zcli-qa.zpod.io",
                     "--", "network", "ip", "interface", "ipv4", "get"]),
    ("esxcli-ntp", ["host", "esxcli", "mgmt-domain-cl01", "--", "system", "ntp", "get"]),
    ("esxcli-browse", ["host", "esxcli", "esxi11.zcli-qa.zpod.io", "--", "network"]),
    # Searching by the thing off a firewall log — an address — so the website can pair it
    # with the palette doing the same search rather than a different one. zbox-35's IP is in
    # both the recorded estate the TUI draws and the live lab this runs against.
    ("find-ip", ["find", ADDRESS_OF_ZBOX_35]),
    ("find-ip-all", ["--all-envs", "find", ADDRESS_OF_ZBOX_35]),
    # A VM's folder on the vSAN datastore, with the SPBM policy behind each file joined on
    # as the last column — two disks in one folder on two different policies.
    ("ds-files-policies", ["datastore", "files", "list",
                           "mgmt-domain-cl01-ds-vsan01:zbox-policy-demo"]),
    # The same VM from its detail page: each disk's policy in the disk list, and a maximum
    # summed per disk — the FTT=0 disk counted once, so the two disks read "mixed policies".
    ("vm-storage-policies", ["vm", "info", "zbox-policy-demo", "-s", "storage"]),
    # The policy side of the same story: every requirement policy on the vCenter, which are
    # its own, and the lab's `zpod-ftt0` (FTT=0, made with `policy storage create`) among them. Its
    # detail names the rules and reports what uses it.
    ("policy-list", ["policy", "storage", "list"]),
    ("policy-ftt0", ["policy", "storage", "get", "zpod-ftt0"]),
    # The reverse of the policy column: which VMs are on a policy, each broken down to the
    # disks that sit on it and the datastore they are on — zbox-policy-demo's second disk, on
    # the tag-based policy, which is what puts it on NFS-01 rather than the vSAN datastore.
    ("policy-vms-tree", ["policy", "storage", "vms", "nfs-standard", "--tree"]),
    # The cluster with its hosts under it, and which one HA elected — the question this
    # listing was grown for, and one nothing else in the tool answers in a line.
    ("cluster-tree", ["cluster", "list", "--tree"]),
    # A switch with what it carries — the one thing a switch listing is looked at for.
    ("vds-tree", ["network", "vds", "list", "--tree"]),
    ("vss-tree", ["network", "vss", "list", "--tree"]),
    ("host-network", ["host", "info", "esxi11.zcli-qa.zpod.io",
                      "-s", "network-topology, vmkernel-ports"]),
    ("ds-info", ["datastore", "info", "NFS-01"]),
    ("find", ["find", "zbox"]),
    ("updates", ["env", "version"]),
    ("events", ["event", "esxi11.zcli-qa.zpod.io", "-n", "8"]),
    # The top-level twin of `events`, which is where this question now lives.
    ("tasks", ["task", "-n", "8"]),
    # The filters, which are what turn a wall of history into an answer.
    ("tasks-filtered", ["task", "-n", "60", "--name", "nas", "--since", "7d"]),
    ("nic-targets", ["vm", "net", "targets", "zbox-35"]),
    ("inspect", ["inspect", "esxi11.zcli-qa.zpod.io"]),
    # One per page that had no picture. Read-only every one of them: a screenshot is not
    # worth changing an estate for, and a console URL is never captured at all because it
    # carries a one-shot ticket.
    ("find-all-envs", ["--all-envs", "find", "zbox"]),
    # By address, which is the other half of how anybody actually searches: a MAC off a
    # switch port or a DHCP lease, and no idea what the thing is called. It searches for
    # `zbox-35`'s MAC, resolved from the recorded estate at capture time (see the token
    # above) so the lab handing that VM a new adapter needs no edit here.
    ("find-mac", ["find", MAC_OF_ZBOX_35]),
    # Two named environments, which is the other half of the same idea and the one the
    # "two vCenters, one question" page is about.
    ("updates-two", ["-e", "zcli-qa, cloud", "env", "version"]),
    ("find-fields", ["find", "esxi", "--type", "h",
                     "--fields", "name,ver,cpu,mem", "--sort", "-cpu"]),
    ("find-sections", ["host", "info", "esxi11.zcli-qa.zpod.io", "--section", "?"], 2),
    ("vm-utilisation", ["vm", "info", "zbox-35", "-s", "utilisation, resources"]),
    ("vm-storage", ["vm", "info", "zbox-35", "-s", "storage, guest-filesystems"]),
    ("vm-network", ["vm", "info", "zbox-35", "-s", "network"]),
    ("cluster-info", ["cluster", "info", "mgmt-domain-cl01", "-s", "capacity, utilisation, per-host"]),
    ("cluster-drs", ["cluster", "info", "mgmt-domain-cl01", "-s", "drs, high-availability"]),
    ("vsphere-ha-info", ["cluster", "vsphere-ha", "info", "mgmt-domain-cl01"]),
    # The only lab with vSAN, so this one names its own environment.
    ("ds-vsan", ["datastore", "info", "mgmt-domain-cl01-ds-vsan01", "-s", "vsan"]),
    # The `vsan` group — the cluster's own storage, from the vSAN management endpoint. ESA
    # here (storage pools); the OSA twin on the website — disk groups — is rendered from an
    # anonymised capture, not a lab, by `tools/vsan_osa_shots.py`.
    ("vsan-disks", ["vsan", "disks"]),
    # The cluster's own storage read three ways: what is used and what dedup and
    # compression save (`capacity`), and the Skyline-health rollup with a colour per group
    # and the reason each non-green one is not (`health`).
    ("vsan-capacity", ["vsan", "capacity"]),
    ("vsan-health", ["vsan", "health"]),
    ("ds-list", ["datastore", "list"]),
    # The type the Storage view lists beside the datastores, on the other surface. A
    # cluster's page is where its members are named — the list says how many and how full,
    # which is the pair of questions a storage list is opened with.
    ("ds-cluster-list", ["datastore", "cluster", "list"]),
    ("ds-cluster-info", ["datastore", "cluster", "info", "sddc-ds-cluster"]),
    ("net-list", ["network", "list"]),
    ("host-list", ["host", "list"]),
    ("host-evacuation", ["host", "info", "esxi11.zcli-qa.zpod.io", "-s", "evacuation"]),
    ("template-list", ["template", "list"]),
    ("env-list", ["env", "list"]),
    # One read-only pass over an environment, laid out as one page: the counts, what needs
    # attention and why, and the capacity roll-up. The report the `env` group opens with.
    ("env-report", ["env", "report"]),
    # No `--json` shot: the tool refuses `--svg` alongside it, because machine output goes
    # straight to stdout and never reaches the recorder — the picture would be blank. The
    # website shows that payload as text, which is what it is.
    ("refused", ["vm", "info", "zbox-35", "--section", "nope"], 2),
    ("related", ["related", "zbox-35"]),
    ("ls", ["ls", "/"]),
    # The whole path tree in one answer, which is what the explorer draws — the front page
    # shows the two side by side and `ls /` alone is one level of it.
    ("ls-tree", ["ls", "/", "--tree"]),
    ("index", ["index", "list"]),
    ("alarms", ["alarm", "list"]),
    ("vapp-list", ["vapp", "list"]),
    # `zbox-lab` holds the two DHCP boxes. A vApp had to exist for this to be a picture of
    # anything: no lab had one, and the capture that stood here for releases was named
    # `vapp-info` and contained `vapp list` — a listing under a name the website used on a
    # page about reading *one*.
    ("vapp-info", ["vapp", "info", "zbox-lab"]),
    ("net-info", ["network", "info", "mgmt-domain-cl01-vds01-pg-vm-mgmt"]),
    # The switches, which are what a portgroup hangs off: the listing as a tree, the
    # distributed switch's page — version, uplinks, policies, hosts — and the standard
    # one's, which is a different page because a vSwitch is one host's own.
    ("net-tree", ["network", "list", "--tree"]),
    ("vds-list", ["network", "vds", "list"]),
    ("vds-info", ["network", "vds", "info", "mgmt-domain-cl01-vds01"]),
    ("vss-list", ["network", "vss", "list"]),
    ("vss-info", ["network", "vss", "info",
                      "/mgmt-domain-dc01/host/mgmt-domain-cl01/esxi11.zcli-qa.zpod.io/vSwitch-lab"]),
    ("pool-list", ["pool", "list"]),
    ("pool-info", ["pool", "info", "Resources"]),
    # No `--help` shot: Click prints it straight to stdout without going through the
    # console this records, so the picture would be blank. The keymap page shows the TUI's
    # help overlay instead, which is the same question answered by the other surface.
    ("doctor", ["doctor"]),
    # `vm snapshot list`, `tree` and `info` only read; `create`, `rm` and `revert` change a
    # tree and are refused by `REFUSED_VERBS`, so they are not captured. The tree is the one
    # worth a picture: the shape is the information.
    ("snapshot-list", ["-e", "zcli-qa, cloud", "vm", "snapshot", "list"]),
    # The tree and one node's detail, off zbox-snapshots — the fixture `tools/lab_setup.py`
    # builds a real three-deep tree on, so both are captured on the same lab as everything
    # else rather than borrowing another environment.
    ("snapshot-tree", ["-e", "zcli-qa", "vm", "snapshot", "tree"]),
    ("snapshot-info", ["-e", "zcli-qa", "vm", "snapshot", "info", "zbox-snapshots"]),
    # `vm protected` reads: the audit of what the guard refuses. zcli-qa runs a full set of
    # appliances — the vCenter, NSX, SDDC Manager, VCF Operations, the Cloud Proxy — every
    # one recognised from its OVF, so the picture is real without a second environment.
    ("protected", ["-e", "zcli-qa", "vm", "protected"]),
    # The same audit on the default lab, where the Photon-guest signal is what fires: the
    # sddcmgr, vcflicense and vcfservicesruntime-* VMs carry no OVF stamp and are listed
    # anyway, which is the picture the 0.3.15 rule exists for.
    ("protected-photon", ["vm", "protected"]),
    # The page's chip on the CLI: `vm info` on a Photon-guest appliance leads the flags
    # row with PROTECTED — the same renderer the TUI page draws.
    ("protected-info", ["vm", "info", "sddcmgr", "-s", "identity"]),
    # A refusal that comes before the ceremony: `vm rm` on a protected appliance is
    # blocked before any plan or prompt. Nothing changes, and the exit code proves it.
    ("protected-refused", ["vm", "rm", "sddcmgr"], 2),
    # The type markers, and the same listing without them.
    ("no-icons", ["--no-icons", "ls", "/"]),
    # Mounting is additive and this one is the read that precedes it; the mount itself is
    # a state change and is never captured — see `REFUSED_VERBS`.
    ("vmknics", ["host", "vmknics"]),
    # `--dry-run` is the only form of a mount a screenshot may be taken of: the verb
    # itself is refused below, and "this one would fail anyway" is exactly the reasoning
    # that shut a vCenter down once already.
    # Short enough that the echoed command fits one line at the capture width: it wrapped,
    # and the guard that the text half and the picture half of a capture agree reads the
    # first line of each.
    # The real filer and the real export path — `zcore` serves `zcli-qa` its NFS shares,
    # and `NFS-02` through `NFS-05` were mounted on every host with this command. A dry run
    # because there is no unmount, by refusal rather than omission: a capture that mounts
    # something is a capture that can only be taken once.
    ("ds-mount-plan", ["--dry-run", "datastore", "add", "NFS-06",
                       "--server", "zcore.zcli-qa.zpod.io",
                       "--folder", "/FILER/STORAGE01/NFS-06"]),
    # And the other direction, on the same terms: `rm` is a refused verb, so this is the
    # plan it would carry out — which is also the half worth showing, since the guards run
    # before the plan is printed and a share with anything registered on it never gets one.
    # NFS-02, since the day zbox-42 moved off it: the guard refuses a datastore with
    # anything registered, so this shot's subject is whichever share the lab keeps empty.
    ("ds-rm-plan", ["--dry-run", "datastore", "rm", "NFS-02"]),
    # The datastore browser: what is on a share, and the same thing as a tree. `NFS-05` is
    # the share the ISO story uses, and `zbox-42`'s folder is what a VM's files look like —
    # a `.vmdk` beside a `.vmx` beside the log nobody reads until they need it.
    ("ds-files-list", ["datastore", "files", "list", "NFS-05"]),
    ("ds-files-iso", ["datastore", "files", "list", "NFS-05:/ISOS"]),
    ("ds-files-tree", ["datastore", "files", "list", "NFS-02", "--tree"]),
    # vSAN, which is not a filesystem: every VM's folder is named after an object UUID and
    # the name anybody knows is a symlink beside it. Both columns are the picture.
    ("ds-files-vsan", ["datastore", "files", "list", "mgmt-domain-cl01-ds-vsan01"]),
    # And the write half, as plans: an upload that would land beside the ISO already there,
    # and the directory it would land in.
    ("ds-files-mkdir-plan", ["--dry-run", "datastore", "files", "mkdir",
                             "NFS-05:/ISOS/linux"]),
    ("ds-files-upload-plan", ["--dry-run", "datastore", "files", "upload",
                              "pyproject.toml", "NFS-05:/ISOS"]),
    # And the delete, as the plan: what would go, drawn as the tree it is. `rm` is refused
    # by verb like every other estate change, so the picture is the dry run — which is the
    # half worth showing anyway, since the guards run above it and the tree is the thing an
    # operator is meant to read before answering.
    ("ds-files-rm-plan", ["--dry-run", "datastore", "files", "rm", "NFS-05:/ISOS"]),
    # The other end of the story: a VM with that ISO in its drive. `flags` is the loud row
    # — a connected CD is why the VM will not vMotion — and `iso` is the same fact in the
    # payload, which is what a script reads back after attaching one.
    ("vm-iso-attached", ["vm", "info", "zbox-iso-demo", "-s", "identity"]),
    # Folders: the listing, and the removal as a plan. `rm` is refused by verb like every
    # other estate change, so the picture is the dry run — which is also the half worth
    # showing, since the emptiness check runs before the plan is printed.
    ("folder-list", ["folder", "list"]),
    ("folder-rm-plan", ["--dry-run", "folder", "rm", "/mgmt-domain-dc01/vm/lab-staging"]),
    # The hardware upgrade, which is a *change* and is captured deliberately — on a machine
    # made for the picture and destroyed after it. See `STAGED` below for why it cannot be
    # pointed at a VM that stays.
    ("vm-hw-upgrade", ["vm", "hw", "upgrade", STAGED_VM, "-y"]),
    ("vm-hw-refused", ["vm", "hw", "upgrade", "zbox-35", "-y"], 2),
    # `hw set` as the plan: it applied CPU and memory under `--dry-run` until 0.3.23, and the
    # nested-HV switch it gained then only changes with the VM off, so the plan is the shot.
    ("vm-hw-set-plan", ["--dry-run", "vm", "hw", "set", "zbox-35", "--cpu", "4",
                        "--nested-hv"]),
    # Data sets, read rather than written. The access columns are the point of the picture:
    # `GUEST` is what decides whether the feature does anything at all, and the one set to
    # NONE is there so the warning is in the shot rather than described beside it.
    ("guest-datasets", ["vm", "guest", "list", "zbox-35"]),
    # The other half of the bulk write: one `vm guest set-all` put this whole firewall
    # configuration on the VM, and this is it read back — including the nft rule, which is
    # the multi-line value most likely to have arrived as one line, and which happens to be
    # the rule that opens management ssh on a box you cannot yet reach.
    ("guest-bundle", ["vm", "guest", "get-all", "zbox-36", "-d", "com.zpod.fw"]),
    # The other direction. Both keys here were written *by the guest* with
    # `vmtoolsd --cmd datasets-set-entry`, over no network, and read back from vCenter.
    ("guest-beacon", ["vm", "guest", "get-all", "zbox-35", "-d", "com.zpod.beacon"]),
    # Inside the guest, over Tools: its processes, a read-only command and its answer, its
    # files. `run` is judged by `is_read_only` on the command's first word, as esxcli is on
    # its verb; the guest login comes from tests/lab.toml through `_capture_env`. zbox-35,
    # so each pairs with the pane picture the fixture draws over the same VM.
    # Filtered: a real guest lists a hundred kernel threads before its first daemon, and a
    # picture of them is a picture of nothing. `systemd` is the half-dozen that run the box.
    ("guest-ps", ["vm", "guest", "ps", "zbox-35", "--filter", "systemd"]),
    # One process: the command-line half of the detail pane, the same vmtoolsd the pane's
    # picture shows. Text, not `--json` — a payload is not a terminal and `--svg` says so.
    ("guest-ps-one", ["vm", "guest", "ps", "zbox-35", "--filter", "vmtoolsd"]),
    ("guest-run", ["vm", "guest", "run", "zbox-35", "uname -srm", "-y"]),
    ("guest-files", ["vm", "guest", "files", "list", "zbox-35", "/var/log"]),
    # Every environment's index, in inventory order, with what the index is for above it.
    ("index-refresh", ["index", "refresh", "--all-envs"]),
    # The two halves of the export choice, as plans: what an OVA of this template would
    # carry, and the same with whatever is mounted in a drive left behind. A template
    # because `vm export` takes one — a golden image is what people want an OVA of — and
    # because it is the same object every time this runs.
    ("vm-export-plan", ["vm", "export", "zbox-13.8", "-o", "zbox-13.8.ova", "--dry-run"]),
    ("vm-export-no-images", ["vm", "export", "zbox-13.8", "-o", "zbox-13.8.ova",
                             "--no-images", "--dry-run"]),
    # What the tool is set to, from the capture configuration rather than anybody's own —
    # which is also what makes this one safe to publish where `config path` is not: the
    # names and values are the shipped defaults, and the marked row is a setting the
    # capture config has changed.
    ("config-settings", ["config", "settings"]),
    # There was a `vm shutdown vcsa -y` here, captured for the power section on the
    # grounds that it refuses. It does not: `vcsa` is the appliance the environment is
    # served by, Tools was running, and the exit 5 in its expectation was the session
    # dying mid-call. It shut down a vCenter for three days and the picture of it was
    # published as a feature. The guard in `ops` stops the command; this list stops the
    # idea — see `REFUSED_VERBS` below.
    # No `config path` shot: it prints the operator's home directory, and a published
    # screenshot is not the place for one. `doctor` is the same information redacted.
]


# Nothing here may change an estate. A screenshot is not worth a power operation, and the
# judgement "this one refuses anyway" is exactly the judgement that was wrong: it read the
# expected exit code as proof of a refusal when it was proof of a disconnect. So the rule
# is on the verb, checked before anything runs, rather than on a reading of what the verb
# will do this time.
REFUSED_VERBS = frozenset({
    # `mount` and `add` put a datastore on a host. Additive, reversible only from the
    # client, and still an estate change — so they are refused here like every other one,
    # and the website shows `--dry-run` instead.
    "mount", "shutdown", "off", "on", "reset", "restart", "suspend", "resume", "rm",
    "destroy", "delete", "create", "deploy", "clone", "move", "migrate", "sync",
    "maintenance", "evacuate", "revert", "add", "edit", "set", "connect", "disconnect",
    "keys", "acknowledge", "ack", "enter", "exit",
    # `datastore files` puts things *on* a datastore. Refused by verb like the rest, and
    # the website shows the plans instead — a capture that uploads is a capture that can
    # only be taken once, and one that makes a directory leaves it behind.
    "mkdir", "upload",
    # `upgrade` was missing, and the one capture that changes an estate travelled through
    # this list unnoticed because of it — documented in a comment as an exception while
    # the guard believed it was an ordinary read. It is refused now, and the exception is
    # declared in `STAGED` below where a reader will find it.
    "upgrade",
    # `export` changes nothing on the estate and is refused all the same: it opens a lease
    # on a VM and pulls its disks down this machine, which is a gigabyte and several
    # minutes for a picture of a plan. The `--dry-run` form is what the page shows, and it
    # is the whole of what a reader needs — the plan is the part that differs.
    "export",
    # Inside a guest, over Tools. `run` executes an arbitrary command in somebody's guest and
    # `kill` ends a process in one; `mv` renames a file there; `login`/`logout` write the
    # local config. `download` is not here — it writes only to this machine — and `ps` and
    # `files list` are reads.
    "run", "kill", "mv", "login", "logout",
})

# Group names, not actions. `net list` and `vm net targets` read; `net` is refused only
# where a mutating leaf follows it, which the words above already catch.
# `snapshot` is here rather than above because every leaf under it reads: `list`, `tree`
# and `info`, and there is deliberately no fourth. Were one ever added it would be called
# `create`, `revert` or `rm`, and all three are refused by name above.
GROUPS = frozenset({"vm", "host", "cluster", "datastore", "network", "ds", "net",
                    "pool", "vapp", "template",
                    "env", "alarm", "config", "index", "snapshot",
                    # `vm guest` and `vm guest files`: the words are groups, and every leaf
                    # under them that changes a guest is refused by name above.
                    "guest", "files"})


# The verbs whose `--dry-run` is a print and a return, checked by reading the command
# rather than assumed: `ds mount` and `ds add` resolve the hosts, print the plan and stop
# before a single `CreateNasDatastore` is dispatched. Both conditions have to hold — the
# flag *and* membership here — because "it would not have changed anything" on its own is
# the reasoning that shut a vCenter down, and it was wrong for the same reason it looks
# right: it was a judgement about what the command would do rather than a fact about what
# it can do.
# `rm` joins them on the same terms, and the command was read before it did:
# `ds_cmds.ds_rm` resolves the datastore, runs `mounts.removable`, resolves the hosts and
# then — `if state.dry_run` — prints the plan and returns, above the confirmation and well
# above the first `RemoveDatastore`. The guard runs *before* the plan on purpose, so a dry
# run of something that would be refused says so rather than printing a tidy plan for an
# operation that cannot happen; that is also what makes this the half worth a picture.
# `mkdir` and `upload` join them, and both were read before they did: `files_mkdir`
# resolves the datastore and prints the plan above `files.mkdir`; `files_upload` resolves
# the datastore, stats the local file and prints the plan above `files.upload`, so the
# HTTP client is never constructed. The refusals both commands make — no such file, a file
# already there — happen either side of that line and are pictured by their own shots.
# `export` joins them, read the same way before it did: `_export` resolves the object, runs
# `export_guard` — so a powered-on VM is refused here as it would be for real — and then,
# `if state.dry_run`, prints the plan and returns, above `vapps.export` and therefore above
# `ExportVm()`. No lease is opened and no byte is transferred; what the shot captures is the
# plan, which is the half that differs between packing a drive's contents and leaving them.
# `run`, `kill` and `mv` under `vm guest` join them, each read before it did: `guest_run`,
# `guest_kill` and `files_mv` resolve the VM, refuse without Tools, refuse a protected VM and
# then — `if state.dry_run` — print the plan and return, above the confirmation and above
# `guest.start`, `guest.kill` and `guest.move`. A dry run never asks for the guest password
# either: `_credentials(prompt=False)` hands back `None` and the plan says *would prompt*.
DRY_RUN_SAFE = frozenset({"mount", "add", "rm", "mkdir", "upload", "export", "run", "kill", "mv"})

# What `vm guest run` may be told to run in a capture: commands that only read the guest.
# Judged on the first word of the line, the way esxcli is judged on its verb.
GUEST_READS = frozenset({"uname", "uptime", "hostname", "id", "cat", "ls", "df", "free",
                         "date", "whoami", "ps"})


def is_read_only(argv: list[str]) -> tuple[bool, str]:
    """Whether a shot only reads. Returns the offending word when it does not.

    A hyphenated verb is judged on its **first** word, because that is where the action is:
    `set-all` writes exactly as `set` does, and matching the whole token let it through
    this list the day it was added. `get-all` is unaffected — `get` is not a refused verb,
    and it is not refused for being hyphenated but for what it does.

    `esxcli` is the exception, and the reason the rest of this is a block-list at all: it is
    arbitrary passthrough to a host's own shell, so no list of refused verbs can enumerate
    what it might be told to do — `vm process kill`, `network firewall unload`, `software
    vib remove`. It is judged instead by esxcli's own allow-list, the same one the command
    uses: `get`/`list` read, a bare namespace browses, and everything else changes the host
    and is refused. A capture runs against the live lab, so this is the surface where a
    block-list would have let a destructive verb through.
    """
    if "esxcli" in argv:
        from zcli_vsphere import esxcli

        if "--" not in argv:
            return True, ""  # `esxcli <host>` with no command lists the top-level namespaces
        tail = argv[argv.index("--") + 1:]
        words = [token for token in tail if not token.startswith("-")]
        if len(words) < 2:
            return True, ""  # a namespace with no verb browses what is under it
        _ns, verb, _opts = esxcli.split_command(tail)
        return (esxcli.is_read(verb), "" if esxcli.is_read(verb) else f"esxcli {verb}")

    if "guest" in argv and "run" in argv and "--dry-run" not in argv:
        # The other passthrough: `vm guest run VM "<line>"` executes whatever the line says
        # inside somebody's guest, so like esxcli it is judged on what it is told to run
        # rather than on the verb `run` — an allow-list of commands that only read.
        tail = [token for token in argv[argv.index("run") + 1:] if not token.startswith("-")]
        line = tail[1] if len(tail) > 1 else ""
        head = line.split()[0] if line.split() else ""
        return (head in GUEST_READS, "" if head in GUEST_READS else f"guest run {head or '?'}")

    dry = "--dry-run" in argv
    # `vm hw set` alone among the `set` verbs, read before it was let through: `hw_set`
    # resolves the VM and — `if state.dry_run` — prints the plan and returns, above
    # `ops.set_hardware` and so above every reconfigure. The other `set`s were not read.
    if dry and "hw" in argv and argv[argv.index("hw") + 1:argv.index("hw") + 2] == ["set"]:
        return True, ""
    for word in argv:
        if word.startswith("-"):
            continue
        if word.lower() in GROUPS:
            continue
        action = word.lower().split("-", 1)[0]
        if action in REFUSED_VERBS:
            if dry and action in DRY_RUN_SAFE:
                continue
            return False, word
    return True, ""


def foreign_identities(environments) -> list[str]:
    """The identities in these environments that name something outside the lab domains.

    Both halves of an environment, not just the host. The account is written
    `administrator@<domain>` and `env list` prints it beside the host, so an estate can be
    named by the login even where every host is a lab — which is the field the reported
    leak actually travelled in. A bare local account with no `@` names no domain and is
    judged by its host alone.

    Pure, and separate from the refusal below, so a test can hand it rows and watch it
    answer rather than grep this file for the call.
    """
    out: set[str] = set()
    for env in environments:
        host = str(getattr(env, "host", "") or "")
        user = str(getattr(env, "user", "") or "")
        candidates = [host]
        if "@" in user:
            candidates.append(user.rsplit("@", 1)[-1])
        for candidate in candidates:
            named = candidate.strip().lower()
            if named and not named.endswith(LAB_DOMAINS):
                out.add(host if candidate is host else user)
    return sorted(out)


def refuse_foreign_environments(config_dir: Path) -> list[str]:
    """Every environment the captures can see, or an exit naming the ones they must not.

    Fail closed, and before the first shot rather than after the fifty-second: a picture
    of somebody's production vCenter is not something you can take back once it is in a
    commit, a website and a search index. Reads whichever configuration is actually in
    use, so pointing this at the wrong directory is caught rather than trusted.
    """
    os.environ["ZCLI_VSPHERE_CONFIG_DIR"] = str(config_dir)
    try:
        environments = list(config.load().environments.values())
    except Exception as exc:  # noqa: BLE001 - a config that cannot be read is a refusal
        raise SystemExit(
            f"cannot read the capture configuration at {config_dir}\n"
            f"  {exc}\n"
            "  Create it with the lab environments only — copying your own config and "
            "removing everything else is enough:\n"
            f"    cp -a ~/.config/zcli-vsphere/. {config_dir}/\n"
            f"    ZCLI_VSPHERE_CONFIG_DIR={config_dir} zcli-vsphere env rm <the others>"
        ) from exc

    foreign = foreign_identities(environments)
    if foreign:
        raise SystemExit(
            "refusing to capture: the configuration these shots would run against holds "
            "an estate outside the lab domains\n"
            + "".join(f"    {named}\n" for named in foreign)
            + f"  Allowed: {', '.join('*' + d for d in LAB_DOMAINS)}\n"
            f"  Remove them from {config_dir} — `env list` and `doctor` print every "
            "registered environment, so a picture would carry them into the website, the "
            "build book and the search index."
        )
    return sorted(env.name for env in environments)


# The widest terminal this tool ever gives a command — to measure it or to take its picture.
# One bound, not two: the probe ran at 400 for a while, on the argument that a measurement
# is not a picture, and was asked down to 250, then to this. "Try to make every CLI capture
# fit into 120–160 width; the zoom level difference should be minimal for a user, and
# complex CLI output should all hold onto 160." The picture is the terminal (`render`
# draws the full width, not the content's), so with the floor at 120 and the bound here no
# two captures differ in zoom by more than a third. A table whose rows need more than this
# is captured at `CLI_WIDTH`, folded, and the fold is reported — `fitting` says how it tells
# that apart from a fit — and is a command whose output wants narrowing, not a wider shot.
MAX_WIDTH = 160
PROBE_WIDTH = MAX_WIDTH

# Commands whose long lines are prose, not rows: an event stream, a log. Prose wraps as a
# terminal would, and a wrapped sentence is not a folded row — so these are taken at
# `CLI_WIDTH`, unmeasured. Asked for: "events/logs should be limited at our default value of
# 120; that is inherently the life of a log in its verbose mode, and I don't want to alter
# the visualisation to 250 just for an SVG showing logs unreadable." By shot name, like the
# other exemptions in this file. `ds-vsan` wraps two notes under its capacity bar, and
# `policy-list` wraps each policy's rules — a cell that is a list joined by ` · ` wraps
# like a sentence and needs 200 columns not to; neither is a folded row.
PROSE = frozenset({"events", "ds-vsan", "policy-list"})


def content_width(text: str, terminal: int | None = None) -> int:
    """The widest line in some captured output, in terminal columns.

    Rich pads every line to the width it was given, so the content's own width is what is
    left when the padding comes off. Counted in cells rather than characters: an em dash is
    one column and three bytes, and this is a column count.

    `terminal` excludes the lines that are exactly as wide as the terminal they were drawn
    in. Those are panels and rules, which *expand* to whatever they are given: a `vm info`
    panel measured 400 columns wide at a 400-column probe, so it looked like the widest
    content in the repository and asked to be captured at 404. What a panel is worth
    measuring for is the text inside it, which wraps like prose and is not the thing this
    is protecting. A frame is left out by its shape as well (`is_frame`), so a panel drawn
    a cell short of the terminal does not slip through as the widest row.
    """
    return max((width for line in text.splitlines() if not line.startswith(LIVE_FRAME)
                for plain in [Text.from_ansi(line).plain.rstrip()] if not is_frame(plain)
                for width in [cell_len(plain)]
                if terminal is None or width < terminal), default=0)


# A live frame: the status spinner redraws its line by erasing it first, and a captured
# stream has no cursor to erase, so every redraw lands as a line of its own — one per tick,
# as many as the command took seconds. `vm guest run` and `env report` wait on something,
# and their two halves disagreed by one or two "lines" on every run for that reason alone.
LIVE_FRAME = "\x1b[2K"


def content_lines(text: str) -> int:
    """How many lines the output has, the spinner's redraws left out. A wrapped row is an
    extra one, which is the point."""
    return sum(1 for line in text.splitlines() if not line.startswith(LIVE_FRAME))


def _run(env: str, argv: list[str], width: int, html: Path | None = None) -> str:
    """The command's output at one terminal width, for measuring rather than for keeping."""
    extra = ["--html", str(html)] if html is not None else []
    # Before the subcommand, not after the argv — see `_shoot`: a `host esxcli … -- …`
    # would otherwise hand `--html` to esxcli as a passthrough option.
    return subprocess.run(
        ["uv", "run", "zcli-vsphere", "-e", env, *extra, *argv],
        cwd=ROOT, capture_output=True, text=True,
        env={**_capture_env(env),
             "COLUMNS": str(width)},
    ).stdout


def is_frame(plain: str) -> bool:
    """Whether a line is a panel's border or a rule rather than a row of output.

    A page's header panel paints its frame to the edge of any terminal it is given, and
    so does a rule; neither says anything about how wide the rows need to be. One line of
    box-drawing at both ends is what that looks like — the app's tables have no borders,
    so a row never starts and ends in the box-drawing block. `host info … -s
    storage-devices` was being captured folded at 120 "because its rows need more than
    160" when its widest row needs 141: the frame counted as the measured width, so no
    width under the bound was tried, and as a row reaching the last column, so every width
    that was tried read as a squeezed table.
    """
    line = plain.strip()
    return len(line) >= 2 and _box(line[0]) and _box(line[-1])


def _box(char: str) -> bool:
    return "\u2500" <= char <= "\u257f"


def styled_width(markup: str) -> int:
    """How wide the output is, counting the space a cell's background paints.

    `content_width` reads the plain text and takes trailing spaces off, which is right for
    padding the terminal adds and wrong for padding a *cell* owns. A tag is drawn as
    `" vsan "` — a space either side, inside the background — and stripping the line took
    the closing one off the measurement. The capture then came out one column short, and
    the widest tag in the column, `vnetworking`, lost the right half of its background
    while every narrower tag in the same column kept both. Reported from a browser, on a
    picture that had been through two rounds of getting the width right.

    Rich pads each line out to the terminal with *unstyled* spaces, so what a line actually
    owns ends where its last span ends. That is what this measures.
    """
    body = markup[markup.index("<pre"):]
    body = body[body.index(">") + 1:]
    widest = 0
    for line in body.split("\n"):
        if is_frame(html_mod.unescape(re.sub(r"<[^>]+>", "", line))):
            continue
        at, ends = 0, 0
        for chunk in re.split(r"(<span[^>]*>.*?</span>)", line):
            if not chunk:
                continue
            at += cell_len(html_mod.unescape(re.sub(r"<[^>]+>", "", chunk)))
            if chunk.startswith("<span"):
                ends = at
        widest = max(widest, ends)
    return widest


class Fit(NamedTuple):
    """Where a capture is taken: the width, the lines it must have there, and whether that
    is a fold accepted because the rows need more than `MAX_WIDTH`."""

    width: int
    lines: int
    folded: bool = False


def fitting_width(env: str, argv: list[str], floor: int) -> tuple[int, int]:
    """`fitting` as the `(width, lines)` pair the first callers took."""
    fit = fitting(env, argv, floor)
    return fit.width, fit.lines


def fitting(env: str, argv: list[str], floor: int) -> Fit:
    """The narrowest width this command draws itself whole at, and the lines it has there.

    A CLI has no width of its own: it draws to the terminal it is given, and the terminal
    wraps what does not fit. A capture has no terminal, so `COLUMNS` *is* the decision — and
    taking every shot at one number photographed the few commands whose rows are wider than
    it mid-wrap, with the last column folded onto a line of its own. That is a picture of a
    narrow terminal, not of the command.

    Measured rather than guessed, and then *checked*, because the content's own width is not
    the width it needs: a table asked for exactly its content reflows instead, dropping a
    column narrower and folding more rows than before — the events capture wanted 212
    columns of content and 216 of terminal, which is why it is prose now. So the widths
    above the content are tried in turn until the output has the same number of lines it
    has when nothing constrains it at all.

    Almost every capture still comes out at `CLI_WIDTH`: the median row is 95 columns, and a
    command that fits has nothing to search for.

    The fold test is the *line count at the floor*, never the measured width. A `vm info`
    panel and a `host settings` rule paint to the edge of whatever terminal they are given,
    so they measure as wide as the probe while folding nothing; keyed on width they were
    being taken at 400 columns for a line that would have been drawn at 120.

    Nothing is run wider than `MAX_WIDTH`, which is also the probe — so the probe is never a
    fit by itself (it would match its own line count), and a table whose rows need more
    than the bound is told apart by a second sign: Rich squeezes such a table to *fill* the
    terminal it is given, so its content reaches the last column at every width tried,
    where a table that fits stops short of it. A candidate that matches the probe's line
    count but fills the terminal is a fold that happens to fold the same way, not a fit.
    Past the bound the command is captured at the floor, folded, and the fold is reported
    rather than published as a picture nobody can read.
    """
    import tempfile

    with tempfile.TemporaryDirectory(prefix="zcli-measure-") as scratch:
        markup = Path(scratch) / "probe.html"
        whole = _run(env, argv, PROBE_WIDTH, html=markup)
        # Both measurements from the one unconstrained run: how many lines the output has
        # when nothing folds it, and how wide it is counting what the cells paint.
        needed = styled_width(markup.read_text()) if markup.exists() else 0
    wanted = content_lines(whole)
    needed = max(needed, content_width(whole, PROBE_WIDTH))
    # Checked at the floor, not assumed: content measured at exactly the floor still folds
    # there, because a grid needs a cell more than its content to stay on one line. `host
    # vmknics` measured 120 wide at a 120 floor, was handed the floor unchecked, and the
    # website showed every adapter's service tag folded onto a line of its own.
    at_floor = content_lines(_run(env, argv, floor))
    if at_floor == wanted:
        return Fit(floor, wanted)
    start = max(needed, floor + 1)
    candidates = [w for w in (start, start + 2, start + 4, start + 8, start + 16)
                  if w < MAX_WIDTH]
    if candidates and candidates[-1] < MAX_WIDTH - 1:
        candidates.append(MAX_WIDTH - 1)
    for width in candidates:
        out = _run(env, argv, width)
        if content_lines(out) == wanted and not fills(out, width):
            return Fit(width, wanted)
    # The rows need more than the widest picture this tool takes. The floor, folded, and
    # said so: `capture` reports it beside the tick rather than failing the shot.
    return Fit(floor, at_floor, folded=True)


def fills(text: str, terminal: int) -> bool:
    """Whether the output reaches the last column of the terminal it was drawn in.

    A table that fits stops short of the edge; one that Rich had to squeeze is sized to
    the terminal exactly, so its rows reach it — at every width narrower than the rows.
    That is what tells a fold from a fit when the probe is as wide as the bound.
    """
    return any(cell_len(plain) >= terminal
               for line in text.splitlines() if not line.startswith(LIVE_FRAME)
               for plain in [Text.from_ansi(line).plain.rstrip()] if not is_frame(plain))


def _shoot(env: str, name: str, argv: list[str], width: int, suffixes: tuple[str, ...],
           expect: int, expect_lines: int | None) -> tuple[bool, str, dict]:
    """One run of one command, written to one or both of its files.

    `--svg` and `--html` write on every exit path — deliberately, because the reason to want
    a picture of a terminal is usually that something went wrong in it. That makes them
    exactly the wrong thing to point straight at a committed capture: a lab that went
    unreachable mid-refresh replaced a good one with a picture of a connection error, and
    the website showed it. Each file is written beside its target and moved over it only
    when the run ended the way the shot says it should.
    """
    import shutil
    import tempfile

    OUT.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="zcli-shot-"))
    finals = {suffix: OUT / f"{name}.{suffix}" for suffix in suffixes}
    targets = {suffix: staging / f"{name}.{suffix}" for suffix in suffixes}
    flags = [flag for suffix in suffixes for flag in (f"--{suffix}", str(targets[suffix]))]
    # `-e cloud --all-envs find vcsa` is a contradiction on the face of it: it names one
    # environment and then asks for all of them. The picture carries the command now, so
    # a shot that says which environments it wants does not get the default prefixed to
    # it — what is in the image has to be a line somebody would actually type.
    names_its_own = "--all-envs" in argv or "-e" in argv or "--env" in argv
    prefix = [] if names_its_own else ["-e", env]
    # `--svg`/`--html` go *before* the subcommand, with the other globals, not after the
    # argv. A command whose own arguments come after `--` — `host esxcli … -- network …` —
    # would otherwise hand the capture flag to esxcli as one of its options. `command_line`
    # strips them wherever they sit, so the echoed line is the same either way.
    result = subprocess.run(
        ["uv", "run", "zcli-vsphere", *prefix, *flags, *argv],
        cwd=ROOT, capture_output=True, text=True,
        # The CLI draws to the terminal width it is told about; a capture has no terminal.
        env={**_capture_env(env),
             "COLUMNS": str(width)},
    )
    kept = " (kept the previous one)" if any(f.exists() for f in finals.values()) else ""

    if result.returncode != expect or not all(path.exists() for path in targets.values()):
        shutil.rmtree(staging, ignore_errors=True)
        return False, (f"  ! {name}: exit {result.returncode}{kept} "
                       f"{result.stderr.strip()[:110]}"), {}
    # The capture must be of the command, not of a terminal that was too narrow for it. A
    # row that did not fit is folded onto a line of its own, so the output has more lines
    # than the same command has when nothing constrains it — which is what was measured.
    if expect_lines is not None and content_lines(result.stdout) != expect_lines:
        shutil.rmtree(staging, ignore_errors=True)
        return False, (f"  ! {name}: wrapped at {width} columns — "
                       f"{content_lines(result.stdout)} lines against {expect_lines}{kept}"), {}

    for suffix, path in targets.items():
        shutil.move(str(path), finals[suffix])
    shutil.rmtree(staging, ignore_errors=True)
    return True, "", {s: finals[s].stat().st_size // 1024 for s in suffixes}


def capture(env: str, name: str, argv: list[str], expect: int = 0,
            *, measure: bool = True) -> tuple[bool, str]:
    """Take one shot: both halves from one run, at the width the command needs.

    A CLI has no width of its own — it draws to the terminal it is given and the *terminal*
    wraps what does not fit — so a capture folded at 120 columns shows the reader a property
    of the capture rather than of the tool. The width is measured (`fitting`), and then the
    **picture** (`--svg`, for the README and `svg_drift.py`) and the **text** (`--html`, for
    the website, where it sits in a `white-space: pre` block the reader's window scrolls) are
    written by the same invocation. One run, one output: two runs a minute apart is where
    "the numbers disagree" came from, and the picture used to be taken at the standard
    width unchecked — `host vmknics` sat in the repository folded for a release.

    Almost every capture is at `CLI_WIDTH`, so the pictures compare at one zoom. One that
    needs more is taken at the narrowest width under `MAX_WIDTH` that holds its rows, and
    one whose rows need more than that is taken at `CLI_WIDTH`, folded, with the fold
    reported beside its tick. A command in `PROSE` is not measured at all: its long lines
    are sentences, and a sentence wraps at `CLI_WIDTH` the way it would in a terminal.

    Returns whether it worked and the line to print for it, rather than printing: several of
    these run at once, and a caller that owns the printing can keep the report in the order
    the shots are declared instead of the order they happen to finish.
    """
    ok, verb = is_read_only(argv)
    # The exemption is by shot name, never by verb: the refused list stays complete, and a
    # capture is let through only when `STAGED` says this tool built the machine it changes
    # and will destroy it in the same run. A new mutating shot is refused until somebody
    # writes down how it stages itself, which is the question that matters.
    if not ok and name not in STAGED and name not in REFUSALS:
        return False, (f"  ! {name}: refused — `{verb}` can change an estate, and a "
                       "screenshot is not a reason to")

    if not measure:
        # A shot that changes something, or that is a picture of a refusal. Running it a
        # second time is one hardware upgrade too many, so both files come from one run at
        # the standard width — and both are narrow anyway, being a result rather than a
        # table.
        ok, said, sizes = _shoot(env, name, argv, CLI_WIDTH, ("svg", "html"), expect, None)
        return ok, said or f"  ✓ {name}  ({sizes['svg']} KB + {sizes['html']} KB)"

    if name in PROSE:
        ok, said, sizes = _shoot(env, name, argv, CLI_WIDTH, ("svg", "html"), expect, None)
        return ok, said or (f"  ✓ {name}  ({sizes['svg']} KB + {sizes['html']} KB, "
                            f"wraps at {CLI_WIDTH} — prose)")

    fit = fitting(env, argv, CLI_WIDTH)
    ok, said, sizes = _shoot(env, name, argv, fit.width, ("svg", "html"), expect, fit.lines)
    if not ok:
        return False, said

    if fit.folded:
        at = f", folds at {CLI_WIDTH} — its rows need more than {MAX_WIDTH} columns"
    else:
        at = "" if fit.width == CLI_WIDTH else f", at {fit.width}"
    return True, f"  ✓ {name}  ({sizes['svg']} KB + {sizes['html']} KB{at})"


def stage(env: str, argv: list[str]) -> tuple[bool, str]:
    """Run one staging command against the lab.

    Deliberately not `capture`: these are the commands `is_read_only` exists to refuse, and
    they are allowed here because they are not pictures — they build the machine a picture
    needs and then remove it. Nothing they do is written to `site/`.
    """
    result = subprocess.run(
        ["uv", "run", "zcli-vsphere", "-e", env, *argv],
        cwd=ROOT, capture_output=True, text=True,
        env={**_capture_env(env),
             "COLUMNS": str(CLI_WIDTH)},
    )
    return result.returncode == 0, (result.stderr or result.stdout).strip()[:110]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("env", help="which registered environment to capture against")
    parser.add_argument("--only", help="one shot by name")
    parser.add_argument("--jobs", type=int, default=JOBS, metavar="N",
                        help=f"how many captures to run at once (default {JOBS})")
    args = parser.parse_args()

    wanted = [shot for shot in SHOTS if not args.only or shot[0] == args.only]
    if not wanted:
        sys.exit(f"no shot named {args.only!r} — have: "
                 + ", ".join(shot[0] for shot in SHOTS))

    # Fill the find-by-address tokens from the recorded estate for this environment, so the
    # shots search for the address the lab actually assigned zbox-35 rather than a literal
    # that goes stale on a re-record — see `_zbox35_identity`.
    if any(shot[0] in ("find-ip", "find-ip-all", "find-mac") for shot in wanted):
        address, mac = _zbox35_identity(args.env)
        fill = {ADDRESS_OF_ZBOX_35: address, MAC_OF_ZBOX_35: mac}
        wanted = [(shot[0], [fill.get(arg, arg) for arg in shot[1]], *shot[2:])
                  for shot in wanted]

    known = refuse_foreign_environments(CAPTURE_CONFIG)
    print(f"capturing {len(wanted)} CLI shots against {args.env}, {args.jobs} at a time")
    print(f"  config {CAPTURE_CONFIG} · environments: {', '.join(known)}")
    # Each shot is its own `uv run zcli-vsphere`, and most of what that costs is starting
    # Python: measured against zcli-qa, one invocation takes 1.0 s of which 0.8 s is uv,
    # the interpreter and the imports. Fifty-three of them in a row spent 43 of their 69
    # seconds doing nothing else. They are all reads — `is_read_only` above refuses
    # anything that is not, and a test holds it to that — and none of them touches another
    # one's files, so there is no reason to make them wait for each other. Six at a time
    # takes the same run to 18 s.
    failed = []
    staging = {name: STAGED[name] for name, *_ in wanted if name in STAGED}

    # Any leftover from a run that died before its teardown, removed before a single
    # picture is taken. A staged machine is visible to every other command against that
    # vCenter, so one left lying about turns up in captures that have nothing to do with
    # it.
    for plan in staging.values():
        for argv in plan["make"]:
            if argv[:2] == ["vm", "rm"]:
                stage(args.env, argv)

    plain = [shot for shot in wanted if shot[0] not in staging]
    try:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            started = []
            for shot in plain:
                name, argv = shot[0], shot[1]
                expect = shot[2] if len(shot) > 2 else 0
                env = shot[3] if len(shot) > 3 else args.env
                started.append((name, pool.submit(
                    capture, env, name, argv, expect,
                    measure=name not in REFUSALS)))
            # Reported in the order the shots are declared, not the order they finish: this
            # list is read against `SHOTS` when a picture looks wrong, and a jumbled one is
            # the same list with the useful part taken out.
            for name, future in started:
                ok, line = future.result()
                print(line)
                if not ok:
                    failed.append(name)

        # And the staged ones last, one at a time, with nothing else running.
        #
        # The machine a staged shot builds exists on the vCenter while it is being
        # photographed, and every other capture is a picture *of that vCenter*. Running it
        # alongside the pool put `zbox-hwshot` into `find zbox`, into `--all-envs find` and
        # into the VM list of a portgroup — three pictures on the website showing a machine
        # that exists for four seconds a year. Renaming it would have fixed two of those:
        # `net-info` lists whatever is attached to the network, whatever it is called.
        for shot in wanted:
            name = shot[0]
            if name not in staging:
                continue
            plan, built = staging[name], True
            for argv in plan["make"]:
                ok, said = stage(args.env, argv)
                if not ok and argv[:2] != ["vm", "rm"]:
                    print(f"  ! {name}: could not be staged — {' '.join(argv)}: {said}")
                    failed.append(name)
                    built = False
            if not built:
                continue
            print(f"  · staged {name} on {STAGED_VM}")
            expect = shot[2] if len(shot) > 2 else 0
            env = shot[3] if len(shot) > 3 else args.env
            ok, line = capture(env, name, shot[1], expect, measure=False)
            print(line)
            if not ok:
                failed.append(name)
    finally:
        # However the run ended, including a keyboard interrupt: a machine left behind is
        # both litter in somebody's lab and the thing that makes the next run fail, since
        # a leftover is already upgraded.
        for plan in staging.values():
            for argv in plan["drop"]:
                ok, said = stage(args.env, argv)
                print(f"  · removed {STAGED_VM}" if ok
                      else f"  ! {STAGED_VM} could not be removed: {said}")
    if failed:
        sys.exit(f"{len(failed)} failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
