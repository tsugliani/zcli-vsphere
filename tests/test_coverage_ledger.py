"""Every command and every action is driven by the suite, or its excuse is written here.

The claim used to be prose — "106 of 142 proven, the six nothing runs are named with
their reasons" — and prose is where a number goes to drift. `tools/coverage_ledger.py`
derives both sides; these ledgers hold the excuses, one reason each, and the guards keep
the lists honest in both directions: an entry that stops existing fails, and an entry
the matcher starts finding fails too, so the lists can only shrink.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


# ── commands the live tier does not run, and why ─────────────────────────────
#
# Two kinds of entry, deliberately mixed in one ledger so nothing hides: *structural*
# excuses that will outlive us, and *debt* named with its date, which is an invitation.
COMMANDS_NOT_RUN_LIVE: dict[str, str] = {
    # Interactive by nature — they open something, and a terminal is not an assertion.
    "vm ssh": "opens an interactive SSH session into the guest",
    "host ssh": "opens an interactive SSH session onto the host",
    "vm console": "opens the local console — a desktop side effect, not an answer",
    "template edit": "opens $EDITOR on the catalog entry",
    # Cross-vCenter migration of a real VM: proven by hand against two labs when the
    # feature landed (the build book has the workbook); the suite's lab contract — leave
    # the estate as you found it — has no room for a migration that takes minutes and
    # cannot be rolled back by a teardown sweep.
    "vm xvmotion": "a real cross-vCenter migration — proven by hand, too big for teardown",
    # The lab has one host, and every other live test needs it answering.
    "host maintenance enter": "acts on the lab's one host, which the whole tier needs up",
    "host maintenance exit": "the other half of the same pair",
    "host service start": "starts a service on the host the whole tier depends on",
    "host service stop": "stopping one is how the tier stops answering",
    "host service enable": "changes host boot policy the teardown cannot restore",
    "host service disable": "changes host boot policy the teardown cannot restore",
    # Alarms: acknowledging one needs one raised, and raising a real alarm on purpose is
    # a fault injection the lab contract does not cover.
    "alarm ack": "acks an alarm the suite cannot deliberately raise",
    "alarm clear": "clears a state the suite cannot deliberately cause",
    # Local machine, no vCenter in the path: the unit tier is the honest tier, and the
    # suite redirects the config directory so these run against a real file safely.
    "env use": "writes the local default — unit-proven against the redirected config",
    "config path": "prints local paths",
    "config set": "writes the local config — unit-proven against the redirected config",
    "config settings": "reads the local config",
    "config show": "reads the local config",
    "config passphrase change": "rewrites the local config's passphrase — unit-proven against the redirected config",
    "config passphrase remove": "rewrites the local config — unit-proven against the redirected config",
    "config macro add": "writes the local macro table — unit-proven since 0.3.10",
    "config macro list": "reads the local macro table",
    "config macro rm": "writes the local macro table — unit-proven since 0.3.10",
    "index list": "reads the local search index",
    "index refresh": "rebuilds the local search index from rows the estate answers",
    "template refresh": "asks a release feed, not a vCenter — respx proves it in unit",
    # Debt, not decision — named 2026-08-29, when the cheap batch stopped here.
    "related": "not yet run live: a read, and the next cheap batch's first candidate",
    # A read-only overview composed of reads each already covered — alarms, vSAN health,
    # cluster and datastore load, snapshots, tasks; proven live by hand against zcli-qa.
    "env report": "composes reads each run live already — the next live batch's candidate",
    # vSphere HA on the lab's one cluster. Enabling and disabling it flip the failover
    # protection the rest of the tier assumes is up — the same reason `host maintenance` is
    # excused — and the operator's own `protected` entry on that cluster refuses disable
    # outright, so a standing automated flip would fight both. Proven by hand against zcli-qa
    # when the feature landed; the read, `cluster vsphere-ha info`, is run live in
    # tests/test_live_cli.py, and `reset` the matcher counts as run beside it.
    "cluster vsphere-ha enable": "flips HA on the lab's one cluster; proven by hand",
    "cluster vsphere-ha disable": "drops HA on the lab's one cluster, which its protected entry also refuses",
}

# ── actions no test drives, and why ──────────────────────────────────────────
#
# All four are the template screen's dispatch into operations whose *library* half the
# live CLI tier proves. The pane's own dispatch is undriven — a gap named 2026-08-29,
# not a decision. Driving them is a TUI test each: open the catalog, press the key,
# assert the op was asked for.
ACTIONS_NOT_DRIVEN: dict[str, str] = {
    "sync to this environment": "template sync runs live as a command; the pane's "
                                "dispatch is not yet driven",
    "force sync (replaces)": "same gap as sync, harder key",
    "set a property value": "template set runs live as a command; the pane's prompt "
                            "path is not yet driven",
    "refresh from its URL": "template refresh is unit-proven; the pane's dispatch is "
                            "not yet driven",
}


def test_every_command_is_run_live_or_its_excuse_is_written_here():
    """A new command cannot arrive quietly untested against a real vCenter.

    Holds: AGENTS.md §Testing tiers
    """
    from tools.coverage_ledger import commands_not_run_live

    unmatched = set(commands_not_run_live())
    unexcused = unmatched - set(COMMANDS_NOT_RUN_LIVE)
    assert not unexcused, (
        f"commands the live tier does not run and this ledger does not excuse: "
        f"{sorted(unexcused)} — give each a live test or an entry here with its reason")

    # And the ledger cannot rot: an entry the matcher now finds is an excuse for a
    # command that no longer needs one, and an entry naming no command excuses nothing.
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from tests.commands import leaf_commands

    names = {" ".join(path) for path, _cmd in leaf_commands()}
    stale = sorted(set(COMMANDS_NOT_RUN_LIVE) - names)
    assert not stale, f"ledger entries naming commands that are gone: {stale}"
    absolved = sorted(set(COMMANDS_NOT_RUN_LIVE) - unmatched)
    assert not absolved, (
        f"ledger entries for commands the live tier now runs: {absolved} — "
        f"delete them; the excuse outlived its subject")


def test_every_action_is_driven_or_its_excuse_is_written_here():
    """The actions pane is the door to everything irreversible; each entry gets a test
    that walks through it, or a written reason.

    Holds: design/tui.md §The four kinds
    """
    from tools.coverage_ledger import actions_not_driven, distinct_actions

    undriven = set(actions_not_driven())
    unexcused = undriven - set(ACTIONS_NOT_DRIVEN)
    assert not unexcused, (
        f"actions no test drives and this ledger does not excuse: {sorted(unexcused)}")

    labels = {row["label"] for row in distinct_actions()}
    stale = sorted(set(ACTIONS_NOT_DRIVEN) - labels)
    assert not stale, f"ledger entries naming actions that are gone: {stale}"
    absolved = sorted(set(ACTIONS_NOT_DRIVEN) - undriven)
    assert not absolved, (
        f"ledger entries for actions the suite now drives: {absolved} — delete them")
