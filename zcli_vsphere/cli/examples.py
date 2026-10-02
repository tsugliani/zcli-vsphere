"""What each namespace is for, and three or four lines showing it.

`zcli-vsphere host -h` said `Hosts.` and then listed nine commands. That is a table of
contents, not an answer: somebody who has just installed this wants to know what a line
looks like, and the commands underneath are named for people who already do.

So each top-level namespace ends its help with examples — a comment saying what the example
answers, then the line to type. The comment carries the meaning and the command carries the
syntax, which is why they are separate: `zcli-vsphere host settings set esxi11
Mem.ShareForceSalting 0` says what it does to somebody who already knows, and
`# turn page sharing between VMs back on` says it to everybody else.

**A namespace that can change something says so.** The last line of a destructive
namespace's block is what protects you from it — `--dry-run`, the confirmation, the flag
that skips it — because the place to learn that a command asks first is before running it,
not from the prompt.

The examples are real command lines: `tests/test_examples.py` runs every one of them
against the recorded estate, so a flag renamed in the code is a failing test rather than a
help text that lies.
"""

from __future__ import annotations

# `(comment, command)` per namespace, in the order somebody meets them: what is there, one
# of them in full, then the thing the namespace is actually for.
#
# The names are the recorded lab's, so the sweep can run them and a reader sees a real
# shape rather than `<HOST>`: `esxi11.zcli-qa.zpod.io` is obviously a hostname, and
# `mgmt-domain-cl01` is obviously a cluster.
EXAMPLES: dict[str, tuple[tuple[str, str], ...]] = {
    "host": (
        ("every host in the default environment",
         "zcli-vsphere host list"),
        ("the same, against one you have registered",
         "zcli-vsphere host list -e cloud"),
        ("one host, in full — hardware, load, network, storage",
         "zcli-vsphere host info esxi11.zcli-qa.zpod.io"),
        ("every host in one cluster, rather than in the whole vCenter",
         "zcli-vsphere host list --cluster mgmt-domain-cl01"),
        ("an advanced setting across every host in a cluster",
         "zcli-vsphere host settings list mgmt-domain-cl01 --filter Mem.Share"),
        ("changing one asks first, and --dry-run shows the plan without asking",
         "zcli-vsphere --dry-run host settings set mgmt-domain-cl01 Mem.ShareScanTime 90"),
        ("a host's own esxcli, over the API — the command goes after --",
         "zcli-vsphere host esxcli esxi11.zcli-qa.zpod.io -- system version get"),
    ),
    "vm": (
        ("every VM, newest first is not the default — this is inventory order",
         "zcli-vsphere vm list"),
        ("the ones whose name contains a word",
         "zcli-vsphere vm list --filter zbox"),
        ("one VM, in full",
         "zcli-vsphere vm info zbox-35"),
        ("what it is attached to, and what that would cost to move",
         "zcli-vsphere vm info zbox-35 -s storage"),
        ("power on is confirmed like everything else that changes an estate",
         "zcli-vsphere --dry-run vm on zbox-35"),
        ("a snapshot before you change something, and the debt it leaves listed",
         "zcli-vsphere vm snapshot create zbox-35 \"before the 9.1 upgrade\""),
        ("removing one names it by id, because two snapshots may share a name",
         "zcli-vsphere --dry-run vm snapshot rm zbox-35 7"),
        ("and `vm rm` destroys the VM and its files — the plan first, always",
         "zcli-vsphere --dry-run vm rm zbox-35"),
        ("what is running inside a guest, through VMware Tools — no network to the VM needed",
         "zcli-vsphere vm guest ps zbox-35"),
        ("the guest's filesystem the same way, directories first",
         "zcli-vsphere vm guest files list zbox-35 /var/log"),
        ("run a command in the guest and get its output and exit code back; asks first",
         "zcli-vsphere --dry-run vm guest run zbox-35 \"uname -a\""),
        ("remember a guest login per VM, sealed with the config passphrase when one is set",
         "zcli-vsphere vm guest login zbox-35 -U root"),
    ),
    "cluster": (
        ("every cluster, with DRS, HA and what is in it",
         "zcli-vsphere cluster list"),
        ("the hosts under each one, and which one HA elected",
         "zcli-vsphere cluster list --tree"),
        ("one cluster, in full",
         "zcli-vsphere cluster info mgmt-domain-cl01"),
        ("across every environment you have registered",
         "zcli-vsphere cluster list --tree --all-envs"),
    ),
    "datastore": (
        ("every datastore, with how full each is",
         "zcli-vsphere datastore list"),
        ("one of them, in full",
         "zcli-vsphere datastore info NFS-01"),
        ("what is on a share, without an SSH session",
         "zcli-vsphere datastore files list NFS-05:/ISOS"),
        ("putting something there",
         "zcli-vsphere --dry-run datastore files upload ./debian.iso NFS-05:/ISOS"),
        ("`files rm` and `datastore rm` are guarded and confirmed — see the plan first",
         "zcli-vsphere --dry-run datastore files rm NFS-05:/ISOS/debian.iso"),
    ),
    "network": (
        ("every portgroup, with its VLAN and the switch it hangs off",
         "zcli-vsphere network list"),
        ("grouped under the switch instead of a column repeating it",
         "zcli-vsphere network list --tree"),
        ("one portgroup, in full",
         "zcli-vsphere network info mgmt-domain-cl01-vds01-pg-vm-mgmt"),
        ("the switches themselves — a distributed one has a version and can be upgraded",
         "zcli-vsphere network vds list"),
        ("what a switch carries, read from the switch's end",
         "zcli-vsphere network vds list --tree"),
        ("a standard switch is one host's own, so each host has its own row",
         "zcli-vsphere network vss list --tree"),
    ),
    "vapp": (
        ("every vApp, and how many VMs are in each",
         "zcli-vsphere vapp list"),
        ("one of them, with its members and its OVF properties",
         "zcli-vsphere vapp info zbox-lab"),
        ("`vapp rm` destroys the VMs in it as well — `--keep-vms` moves them out instead",
         "zcli-vsphere --dry-run vapp rm zbox-lab"),
    ),
    "pool": (
        ("every resource pool, with its shares and limits",
         "zcli-vsphere pool list"),
        ("one of them, in full",
         "zcli-vsphere pool info Resources"),
        ("the pools of one cluster",
         "zcli-vsphere pool list --cluster mgmt-domain-cl01"),
    ),
    "policy": (
        ("every storage policy on this vCenter, with its rules",
         "zcli-vsphere policy storage list"),
        ("one of them in full — its rules and everything that uses it",
         "zcli-vsphere policy storage get zpod-ftt0"),
        ("which VMs a policy is on — `--tree` breaks each down to the disks on it",
         "zcli-vsphere policy storage vms zpod-ftt0 --tree"),
        ("a zPod's single-node vSAN wants no redundancy — an FTT=0 policy",
         "zcli-vsphere policy storage create zpod-ftt0 --vsan-ftt 0 "
         "-d 'DANGER: no redundancy — one disk failure loses the data'"),
        ("a tag rule matches any datastore — NFS and VMFS, not only vSAN",
         "zcli-vsphere policy storage create nfs-standard --tag tier:standard"),
        ("`storage rm` refuses while anything uses it — `--dry-run` says what would go",
         "zcli-vsphere --dry-run policy storage rm zpod-ftt0"),
    ),
    "folder": (
        ("the VM folder tree, with what each holds",
         "zcli-vsphere folder list"),
        ("making one — parents are created with it",
         "zcli-vsphere --dry-run folder create /mgmt-domain-dc01/vm/lab/2026"),
        ("removing one is refused unless it is empty, and asks even then",
         "zcli-vsphere --dry-run folder rm /mgmt-domain-dc01/vm/lab-staging"),
    ),
    "alarm": (
        ("everything alarming on this vCenter",
         "zcli-vsphere alarm list"),
        ("only the ones nobody has acknowledged",
         "zcli-vsphere alarm list --unacknowledged"),
        ("across every environment at once",
         "zcli-vsphere alarm list --all-envs"),
    ),
    "tag": (
        ("every tag, with its category and how many objects carry it",
         "zcli-vsphere tag list"),
        ("which VMs carry one",
         "zcli-vsphere tag vms zbox"),
        ("attaching and detaching are `vm tag` — a tag is a thing you put *on* something",
         "zcli-vsphere vm tag list zbox-35"),
    ),
    "template": (
        ("the catalog this tool keeps, and whether each OVA is cached",
         "zcli-vsphere template list"),
        ("a synced column per vCenter, which is the fleet answer to *where is this*",
         "zcli-vsphere template list --all-envs"),
        ("one entry: its properties, your defaults, and what it would deploy",
         "zcli-vsphere template info zbox-13.6"),
        ("read any OVA's descriptor and OVF properties without cataloguing it — a ranged "
         "read of the archive, not a download",
         "zcli-vsphere template inspect https://cloud.tsugliani.fr/ova/zpodfactory.ova"),
        ("stage the OVA locally, so a sync does not download it again per vCenter",
         "zcli-vsphere template cache zbox-13.6"),
        ("push it into the current vCenter as a template",
         "zcli-vsphere --dry-run template sync zbox-13.6"),
        ("or into a named cluster and datastore, on a chosen network",
         "zcli-vsphere --dry-run template sync zbox-13.6 --cluster mgmt-domain-cl01 "
         "--datastore NFS-01 --network VM=VLAN42"),
        ("which of them are on this vCenter, and which are behind the catalog",
         "zcli-vsphere template status"),
        ("re-read the descriptors upstream and say what changed",
         "zcli-vsphere template refresh"),
        ("`unsync` deletes the template from the vCenter and keeps the catalog entry; "
         "`rm` is the other way round, and `cache --purge` only frees disk",
         "zcli-vsphere --dry-run template unsync zbox-13.6"),
    ),
    "env": (
        ("the vCenters this tool knows, and which is the default",
         "zcli-vsphere env list"),
        ("one of them, with what it answered last time",
         "zcli-vsphere env info zcli-qa"),
        ("what each is running, and what is available for it",
         "zcli-vsphere env version --all-envs"),
        ("adding one asks for the password rather than taking it on the line",
         "zcli-vsphere env add lab --host vcsa.lab.example.com --user administrator@vsphere.local"),
    ),
    "config": (
        ("where everything this tool writes actually lives — config, key, cache, log",
         "zcli-vsphere config path"),
        ("every display setting, what it is, and which you have changed",
         "zcli-vsphere config settings"),
        ("one of them in full: what it is for, and what it will take",
         "zcli-vsphere config settings theme"),
        ("changing one — the TUI reads the same file, so F10 shows it too",
         "zcli-vsphere config set icons off"),
        ("what is stored: environments, templates and macros, passwords redacted",
         "zcli-vsphere config show"),
        ("the whole file, for `jq` — piping it gives you this without the flag",
         "zcli-vsphere config show --json"),
    ),
    "index": (
        ("what the cross-environment search index holds, and how old it is",
         "zcli-vsphere index list"),
        ("rebuilding it — reads every registered vCenter",
         "zcli-vsphere index refresh"),
    ),
}


def help_for(name: str, summary: str) -> str:
    """One namespace's help: the sentence, then the examples, indented.

    Indented because that is what stops Click rewrapping them into a paragraph — see
    `cli._format_help_text`, which prints an indented block as it was typed and tints the
    comment lines.
    """
    lines = [summary]
    examples = EXAMPLES.get(name)
    if examples:
        # `Examples:` at column zero, and it earns its place twice. It is the label
        # somebody scans for — and it is what keeps the block indented: Click runs the help
        # through `inspect.cleandoc`, which strips the margin common to every line after
        # the first, so a body of nothing but four-space lines comes out flush against the
        # left and is rewrapped into one paragraph. One unindented line holds the margin at
        # zero and the examples keep their four.
        lines += ["", "Examples:", ""]
        for comment, command in examples:
            lines.append(f"    # {comment}")
            lines.append(f"    {command}")
    return "\n".join(lines)


__all__ = ["EXAMPLES", "help_for"]
