"""What `--dry-run` promises, on every command that offers it.

The promise is one sentence — *say what would happen and change nothing* — and it was
asserted on two commands out of twenty-three. That is the shape of gap nobody notices,
because a dry run that quietly does the work still prints something plausible, and a dry
run that quietly does *nothing at all* prints something plausible too. `vm export` had the
second kind: the flag parsed, the command ignored it, and the export started.

So this sweeps the flag rather than sampling it. Every command whose implementation reads
`state.dry_run` is either run here against the recorded estate — with every path to vCenter
booby-trapped, so acting is a failed test rather than a slow one — or named in
`COVERED_ELSEWHERE` with the reason and where it is covered instead. A new dry run cannot
be added without appearing in one of the two: the first test derives the list from the
source rather than reading it from here.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit

# ── what the sweep runs ──────────────────────────────────────────────────────
#
# Real objects from the recorded estate, because a dry run's whole job is to resolve what
# it would act on: invented names would exit before reaching the branch under test.
# `zbox-42` is powered off, which is what the export commands require.
PLANS: dict[str, list[str]] = {
    "vm on":            ["vm", "on", "zbox-35"],
    "vm off":           ["vm", "off", "zbox-35"],
    "vm shutdown":      ["vm", "shutdown", "zbox-35"],
    "vm restart":       ["vm", "restart", "zbox-35"],
    "vm reset":         ["vm", "reset", "zbox-35"],
    "vm clone":         ["vm", "clone", "zbox-35", "--name", "zbox-35-copy"],
    "vm net set":       ["vm", "net", "set", "zbox-35", "--network", "VLAN42"],
    "vm disk grow":     ["vm", "disk", "grow", "zbox-35", "--size", "200G"],
    "vm keys":          ["vm", "keys", "zbox-35", "root", "@enter"],
    "vm hw iso":        ["vm", "hw", "iso", "zbox-35", "--iso", "NFS-05:/ISOS/zcli-demo.iso"],
    # zbox-03 is the fixture VM with a snapshot tree, so the dry runs resolve a real node
    # and print the plan without dispatching — where they used to refuse at `find_snapshot`
    # for want of any snapshot at all. The live tier still exercises the acting path.
    "vm snapshot rm":     ["vm", "snapshot", "rm", "zbox-03", "3"],
    "vm snapshot revert": ["vm", "snapshot", "revert", "zbox-03", "1"],
    "vm export":        ["vm", "export", "zbox-42", "-o", "zbox-42.ova"],
    # The one that made this sweep earn its keep in reverse: the command never read the
    # flag, so `--dry-run vm move` resolved its targets, waited on the task and reported
    # "moved" — against a real lab, where it emptied NFS-02. The sweep derives its list
    # from the read that was missing, which is why nothing here could have caught it
    # until the read existed.
    "vm move":          ["vm", "move", "zbox-35", "--datastore", "NFS-01"],
    # The second command found the same way, a year on: it listed the disk and the
    # snapshots that would go, asked y/N, and a yes destroyed the VM under `--dry-run`.
    "vm rm":            ["vm", "rm", "zbox-35"],
    # The fourteen the audit of 2026-10-06 found the same way, all at once: each reached a
    # mutating call and never read the flag. The guard below derives that list now, so the
    # next one is a red test rather than an audit.
    "vm net add":        ["vm", "net", "add", "zbox-35", "--network", "VLAN42"],
    "vm net connect":    ["vm", "net", "connect", "zbox-35"],
    "vm net disconnect": ["vm", "net", "disconnect", "zbox-35"],
    "vm disk add":       ["vm", "disk", "add", "zbox-35", "--size", "10G"],
    "vm hw upgrade":     ["vm", "hw", "upgrade", "zbox-35"],
    # It applied CPU, memory and nested HV under `--dry-run` until nested HV was added.
    "vm hw set":         ["vm", "hw", "set", "zbox-35", "--cpu", "4", "--nested-hv"],
    "host maintenance enter": ["host", "maintenance", "enter", "esxi11"],
    "host maintenance exit":  ["host", "maintenance", "exit", "esxi11"],
    "host service start":   ["host", "service", "start", "esxi11"],
    "host service stop":    ["host", "service", "stop", "esxi11"],
    "host service restart": ["host", "service", "restart", "esxi11"],
    "host service enable":  ["host", "service", "enable", "esxi11"],
    "host service disable": ["host", "service", "disable", "esxi11"],
    "vapp rm":     ["vapp", "rm", "zbox-lab"],
    "vapp vm add": ["vapp", "vm", "add", "zbox-lab", "zbox-35"],
    "vapp vm rm":  ["vapp", "vm", "rm", "zbox-lab", "zbox-35"],
    # By key: the fixture raises two alarms, and a name that matches more than one is
    # refused by the command — correctly, and before the flag.
    "alarm ack":   ["alarm", "ack", "alarm-Datastore usage on disk-NFS-01"],
    "alarm clear": ["alarm", "clear", "alarm-Datastore usage on disk-NFS-01"],
    # `zbox-13.6` is a template *and* a VM in the fixture, and the name-only fallback of
    # `find_synced` (no synced folder is configured here) finds the template.
    "template unsync": ["template", "unsync", "zbox-13.6"],
    "vapp on":          ["vapp", "on", "zbox-lab"],
    "vapp off":         ["vapp", "off", "zbox-lab"],
    "vapp shutdown":    ["vapp", "shutdown", "zbox-lab"],
    "vapp restart":     ["vapp", "restart", "zbox-lab"],
    "vapp suspend":     ["vapp", "suspend", "zbox-lab"],
    "datastore add":    ["datastore", "add", "NFS-06", "--server", "10.60.59.2",
                         "--folder", "/export/nfs06"],
    "folder create":    ["folder", "create", "/mgmt-domain-dc01/vm/lab-staging/2026"],
    "folder rm":        ["folder", "rm", "/mgmt-domain-dc01/vm/lab-staging"],
    "datastore files mkdir":  ["datastore", "files", "mkdir", "NFS-05:/ISOS/linux"],
    "datastore files upload": ["datastore", "files", "upload", "{iso}", "NFS-05:/ISOS"],
    "datastore files rm":     ["datastore", "files", "rm", "NFS-05:/ISOS"],
    # A value the fixture's host does not already hold, or the command answers "already"
    # and there is no plan to assert — which is the right answer and the wrong test.
    "host settings set": ["host", "settings", "set", "esxi11", "Mem.ShareScanTime", "90"],
    # A change verb — anything but get/list — is confirmed and may name only one host, so
    # the dry run resolves that host and prints the wire call it would send. The plan stops
    # before the ManagedMethodExecuter, which is why the recorded estate can serve it.
    "host esxcli": ["host", "esxcli", "esxi11", "--", "system", "syslog", "config",
                    "set", "--loghost", "udp://x"],
    "datastore mount":  ["datastore", "mount", "NFS-01"],
    # Whichever share the estate keeps empty: `datastore rm` refuses a datastore with
    # anything registered on it — which is the guard working, and a dry run that never
    # reaches the flag. NFS-04 held that role until zbox-13.6 was restored onto it and
    # zbox-42 moved off NFS-02, which is also the story of the ds-rm-plan capture.
    "datastore rm":     ["datastore", "rm", "NFS-02"],
    "vm snapshot create": ["vm", "snapshot", "create", "zbox-35", "before-the-upgrade"],
    "vm guest set":     ["vm", "guest", "set", "zbox-35", "k", "v"],
    "vm guest set-all": ["vm", "guest", "set-all", "zbox-35", "--set", "k=v"],
    # Inside the guest, over Tools. Each resolves the VM, refuses without Tools, refuses a
    # protected VM and prints its plan above the confirmation and above the library call —
    # and a dry run never asks for the guest password. The fixture's guests answer the
    # lab's own login, which `invoke` exports, so `kill` can name the process and `rm` the
    # file it would take.
    "vm guest kill":         ["vm", "guest", "kill", "zbox-35", "612"],
    "vm guest run":          ["vm", "guest", "run", "zbox-35", "uname -a"],
    "vm guest files mkdir":  ["vm", "guest", "files", "mkdir", "zbox-35", "/tmp/zcli"],
    "vm guest files upload": ["vm", "guest", "files", "upload", "zbox-35", "{iso}", "/tmp"],
    "vm guest files rm":     ["vm", "guest", "files", "rm", "zbox-35", "/var/log/dpkg.log"],
    "vm guest files mv":     ["vm", "guest", "files", "mv", "zbox-35", "/etc/hosts", "/tmp/hosts"],
    # The fixture's cluster carries its recorded HA config, so both resolve a real cluster
    # with HA on and print the plan without touching it. `enable` is additive and offers no
    # dry run; these two drop protection and do.
    "cluster vsphere-ha disable": ["cluster", "vsphere-ha", "disable", "mgmt-domain-cl01"],
    "cluster vsphere-ha reset":   ["cluster", "vsphere-ha", "reset", "mgmt-domain-cl01"],
}

# `--json` is not on every one of them: the two that print a table of what they would send
# — the keystroke encoding and the data-set plan — have their own machine output, and the
# ones that print a plan of hosts print it as text only.
NO_JSON = {"vm keys", "vm guest set", "vm guest set-all", "datastore mount", "vapp export"}

COVERED_ELSEWHERE: dict[str, str] = {
    # Every member of the fixture's vApp is powered on, so the export refuses before it
    # reaches the flag — which is the right order, and is asserted below.
    "vapp export": "the fixture's vApp is powered on, so the export refuses first",
    # Deletes a data set through the REST API, which the fixture refuses on purpose (see
    # `_RefusedRest`). tests/test_datasets.py runs it against a stub that answers.
    "vm guest delete": "REST-only; the dry run is asserted in tests/test_datasets.py",
    # Both resolve placement — a pool, a host, a folder — on the *target* vCenter and then
    # read the OVF descriptor from the catalogued URL. The recorded estate has neither, so
    # these are the two dry runs the live tier owns; see tests/test_live_cli.py.
    "vm deploy": "needs a real placement and a fetched descriptor — covered live",
    "template sync": "needs a real placement and a fetched descriptor — covered live",
    # The same shape as `vm deploy`, and excused for the same reason: a dry run reads the
    # OVA and resolves placement objects it then names, which the recorded estate cannot
    # provide (its `obj`s have no live `.name`). The whole export→import round trip was
    # proven by hand against the lab when the command landed.
    "vm import": "needs a real OVA and a live placement — round trip proven by hand",
    # Every `policy` write resolves through SPBM before it reaches the flag — create reads
    # the catalog to refuse a taken name, update and rm resolve the profile — and the
    # recorded estate has no /pbm/sdk endpoint. The CRUD dry runs are asserted live, in
    # tests/test_live_cli.py's create→update→rm lifecycle.
    "policy storage create": "resolves through SPBM, which the fixture has no endpoint for — live",
    "policy storage update": "resolves through SPBM, which the fixture has no endpoint for — live",
    "policy storage rm": "resolves through SPBM, which the fixture has no endpoint for — live",
    # Logs into the destination vCenter before it reaches the flag, and the fixture is one
    # vCenter. The dry run is asserted against two stubbed sessions in tests/test_xvmotion.py.
    "vm xvmotion": "connects to the destination first — asserted in tests/test_xvmotion.py",
}

# ── what changes an estate ───────────────────────────────────────────────────
#
# The calls a command body reaches when it changes something: the funnels `forbid_mutation`
# traps, plus the two CLI helpers every VM verb goes through. A command whose body names one
# of these and never reads `state.dry_run` is `vm rm` before 2026-10-06 — the flag parses,
# the plan is skipped, and the operation runs. The sweep above could not see it, because it
# derives its list from the read that was missing; this reads the other side.
#
# The honest limit is the one `commands_reading_the_dry_run_flag` has: a command that
# reaches a funnel only through a function handed in from outside its body is not seen.
# `host service` named its calls in the body for exactly this reason.
MUTATING_CALLS = (
    r"\b_bulk\(|\b_report\(state|\bops\.task\(|\bops\.progress\(|\b_reconfigure\(|"
    r"\bsettings(_mod)?\.write\(|\bops\.(clone|destroy|relocate|move_to_folder|maintenance|"
    r"service_(start|stop|restart|set_policy)|upgrade_hardware|add_nic|add_disk|"
    r"set_nic_connected|grow_disk|acknowledge_alarm|clear_alarms)\(|"
    r"\bmounts\.(mount|remove)\(|\bvapps\.(power_on|power_off|shutdown|suspend|restart|destroy|"
    r"add_members|remove_members)\(|\bdatasets\._ask\(|"
    r"\bguest\.(start|kill|upload|remove|move|mkdir|run)\(|\bxvmotion\.migrate\(|"
    r"\bimporter\.(unsync_template|sync|deploy)\("
)

# A command that reaches one of those and deliberately offers no dry run, with the reason.
# Empty today, and meant to stay short: the bar for an entry is "a plan would be a lie",
# not "nobody wrote one".
NO_DRY_RUN: dict[str, str] = {}


def test_every_command_that_changes_the_estate_reads_the_flag():
    """The other half of the derivation: not "every dry run is swept" but "every mutation
    has a dry run". `vm rm` read nothing and destroyed under `--dry-run`; so did `vm move`
    once, and the audit that found `vm rm` found fourteen more in the same afternoon. A
    mutating command joins this tool with a dry run, or with its name and a reason in
    `NO_DRY_RUN` — never silently."""
    import inspect
    import re

    import typer.main

    from tests.clirun import commands_reading_the_dry_run_flag
    from zcli_vsphere.cli import app as cli_app

    def walk(cmd, path=()):
        subs = getattr(cmd, "commands", None)
        if subs:
            for name, sub in subs.items():
                if getattr(sub, "hidden", False) and getattr(sub, "commands", None):
                    continue
                yield from walk(sub, (*path, name))
            return
        if not getattr(cmd, "hidden", False):
            yield " ".join(path), cmd

    pattern = re.compile(MUTATING_CALLS)
    reads = set(commands_reading_the_dry_run_flag())
    silent = []
    for path, cmd in walk(typer.main.get_command(cli_app)):
        callback = getattr(cmd, "callback", None)
        function = getattr(callback, "__wrapped__", callback)
        if function is None:
            continue
        body = inspect.getsource(function)
        if pattern.search(body) and path not in reads and path not in NO_DRY_RUN:
            silent.append(path)

    assert not silent, (
        "these change the estate and never read --dry-run — the flag parses and the "
        "operation runs: " + repr(sorted(silent)))
    stale = sorted(set(NO_DRY_RUN) & reads)
    assert not stale, f"excused, and yet they read the flag now: {stale}"


def dry_run(monkeypatch, argv: list[str], *, as_json: bool = False):
    """The command line, run in this process against the recorded estate — with every path
    to vCenter booby-trapped, so acting is a failed test rather than a slow one."""
    from tests.clirun import demo_session, forbid_mutation, invoke

    forbid_mutation(monkeypatch)
    return invoke(monkeypatch,
                  ["--dry-run", *(["--json"] if as_json else []), *argv],
                  session=demo_session())


def test_every_command_that_offers_a_dry_run_is_swept_or_says_why_not():
    """The list below is derived from the source; the two above are written by hand.

    So a command that grows a `--dry-run` branch fails here until somebody either adds it
    to the sweep or writes down where it is covered instead — which is the whole difference
    between a guard and a list of tests somebody remembered to write.
    """
    from tests.clirun import commands_reading_the_dry_run_flag

    offered = set(commands_reading_the_dry_run_flag())
    swept = set(PLANS) | set(COVERED_ELSEWHERE)

    assert not offered - swept, (
        "these honour --dry-run and nothing asserts it: " + repr(sorted(offered - swept)))
    assert not swept - offered, (
        "these are swept and no longer read the flag: " + repr(sorted(swept - offered)))


def argv_for(command: str, tmp_path) -> list[str]:
    """`{iso}` stands for a local file the sweep has to make: an upload resolves its source
    before it resolves anything on the vCenter, and a dry run that stops at "no such file"
    would be a passing test of nothing."""
    source = tmp_path / "photon.iso"
    if not source.exists():
        source.write_bytes(b"x" * 4096)
    return [token.replace("{iso}", str(source)) for token in PLANS[command]]


@pytest.mark.parametrize("command", sorted(PLANS))
def test_a_dry_run_changes_nothing_and_says_what_it_would_do(monkeypatch, command, tmp_path):
    """Both halves, on every command: it printed a plan, and it acted on nothing.

    The trap is what makes this worth running — without it the test would pass for a
    command that did the work and then printed the plan, which is the failure mode that
    matters and the one a human reading output cannot see.
    """
    result, out = dry_run(monkeypatch, argv_for(command, tmp_path))

    assert result.exit_code == 0, f"{command} exited {result.exit_code}: {out[-400:]}"
    assert out.strip(), f"{command} printed nothing at all"
    from tests.clirun import promises_nothing_happened

    assert promises_nothing_happened(out), (
        f"{command} printed no plan — a dry run has to say what it would do:\n{out[:400]}")


@pytest.mark.parametrize("command", sorted(set(PLANS) - NO_JSON))
def test_a_dry_run_says_so_in_json(monkeypatch, command, tmp_path):
    """`dry_run: true` in the payload, because a script cannot read "would".

    The flag reaching the output is the part that matters: a pipeline that runs the tool
    with `--dry-run` and gets an ordinary payload back has no way to tell that nothing
    happened.
    """
    import json

    result, out = dry_run(monkeypatch, argv_for(command, tmp_path), as_json=True)

    assert result.exit_code == 0, f"{command} exited {result.exit_code}: {out[-400:]}"
    payload = json.loads(out)
    assert payload.get("dry_run") is True, f"{command} did not mark the payload: {payload}"


def test_a_dry_run_refuses_what_the_real_command_would_refuse(monkeypatch):
    """The guard runs first, and the plan second.

    `vapp export` requires everything powered off, and the fixture's vApp is running. A dry
    run that answered "would export" here would be the most expensive kind of wrong: the
    operator schedules the real one at 2am on the strength of it.
    """
    result, out = dry_run(monkeypatch, ["vapp", "export", "zbox-lab", "-o", "zbox-lab.ova"])

    # Exit 2 is the usage refusal — its wording is asserted where the guard itself is
    # tested; what matters here is that the dry run did not print a plan instead of it. The
    # message goes to the logger's own stderr console, which this harness does not hold.
    assert result.exit_code == 2, f"the powered-on guard did not fire: {out[:300]}"
    assert "would export" not in out.lower()
