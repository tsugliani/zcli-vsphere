"""The protected-objects guard: the declared list, the generalized guard, and the shield.

The recognised half (this session's vCenter, the management appliances) is covered by
`test_cli_commands.py`; these are about the half the operator declares. See
`design/protected.md`.
"""

from __future__ import annotations

from types import SimpleNamespace as N

import pytest

pytestmark = pytest.mark.unit


def _entry(moref="vm-812", type="vm", name="critical-vm-01", **kw):
    from zcli_vsphere.config import ProtectedEntry

    return ProtectedEntry(moref=moref, type=type, name=name, **kw)


def test_a_declared_entry_defaults_to_block_all_and_carries_a_date():
    entry = _entry()
    assert entry.verbs == [] and entry.read_only is False       # block-all by default
    assert entry.added is not None and entry.added.year >= 2026


def test_the_protected_list_survives_the_encrypted_store(tmp_path, monkeypatch):
    """It rides the same Fernet file as the environments, keyed by vCenter instanceUuid."""
    monkeypatch.setenv("ZCLI_VSPHERE_CONFIG_DIR", str(tmp_path))
    from zcli_vsphere import config

    cfg = config.Config()
    cfg.protected["uuid-A"] = [_entry(note="PCI scope")]
    cfg.vcenter_labels["uuid-A"] = "prod-a"
    config.save(cfg)

    back = config.load()
    assert back.vcenter_labels["uuid-A"] == "prod-a"
    assert back.protected["uuid-A"][0].name == "critical-vm-01"
    assert back.protected["uuid-A"][0].note == "PCI scope"


def test_the_registry_names_impacting_verbs_and_never_the_additive_ones():
    from zcli_vsphere import ops

    assert "rm" in ops.IMPACTING["vm"] and "off" in ops.IMPACTING["vm"]
    assert "unmount" in ops.IMPACTING["ds"] and "maintenance" in ops.IMPACTING["host"]
    # The additive verbs are allowed on a protected object, so they are never in the list.
    for verbs in ops.IMPACTING.values():
        assert "on" not in verbs and "mount" not in verbs and "snapshot create" not in verbs


def test_a_declared_moref_reads_as_protected_and_refuses(monkeypatch):
    from zcli_vsphere import ops
    from zcli_vsphere.errors import Protected, UsageError

    entry = _entry(moref="vm-812")
    ops.set_declared({"vm-812": entry})
    try:
        # The row-shaped twin, for the chip and the greyed verbs.
        assert ops.protection_of({"moref": "vm-812"}).startswith("Added: ")
        assert ops.protection_of({"moref": "vm-999"}) is None

        # The guard at the point of action, on the live object.
        vm = N(name="critical-vm-01", _moId="vm-812",
               config=N(vAppConfig=None, guestFullName="Ubuntu"),
               guest=N(hostName="", ipAddress="", net=[]),
               _stub=N(host="vcsa.example:443"))
        with pytest.raises(Protected) as raised:
            ops.refuse_if_protected(vm, "destroy")
        assert raised.value.exit_code == 2                      # a UsageError under the hood
        assert isinstance(raised.value, UsageError)
        assert raised.value.reason.startswith("Object was protected on")
        assert raised.value.lift == "zcli-vsphere protected rm critical-vm-01"

        # An object not on the list is not refused.
        clear = N(name="ordinary", _moId="vm-999", config=N(vAppConfig=None, guestFullName=""),
                  guest=N(hostName="", ipAddress="", net=[]), _stub=N(host="vcsa.example:443"))
        ops.refuse_if_protected(clear, "destroy")              # does not raise
    finally:
        ops.set_declared({})


def test_the_refusal_renders_as_the_shield_panel_on_stderr(capsys):
    """A guardrail refusal is the shield panel (`zcli_shield`), not the flat error line —
    on stderr, so a piped payload is untouched. See design/protected.md §Visual identity."""
    from zcli_vsphere import render, theme
    from zcli_vsphere.errors import Protected

    theme.use("dark")
    render.print_error(Protected(
        "critical-vm-01", verb="destroy", moref="vm-812", env="zcli-qa",
        reason="Object was protected on 2026-09-22",
        lift="zcli-vsphere protected rm critical-vm-01"))
    err = capsys.readouterr().err
    assert "PROTECTED" in err                                  # the panel title
    assert "Refused" in err and "destroy" in err
    assert "Object was protected on 2026-09-22" in err
    assert "critical-vm-01" in err
    # It is a box, not the flat "✗ usage" error line.
    assert "╭" in err or "│" in err


def test_a_recognised_object_refuses_with_guidance_not_a_lift():
    """The vCenter and the appliances cannot be lifted — the panel points elsewhere instead
    of offering a `protected rm`."""
    from zcli_vsphere import ops
    from zcli_vsphere.errors import Protected

    appliance = N(name="nsx-mgr-01",
                  config=N(vAppConfig=N(product=[N(name="NSX", vendor="VMware, Inc.")]),
                           guestFullName="VMware Photon OS"),
                  guest=N(hostName="", ipAddress="", net=[]), _moId="vm-9",
                  _stub=N(host="vcsa.example:443"))
    with pytest.raises(Protected) as raised:
        ops.refuse_if_protected(appliance, "snapshot revert")
    assert "management appliance" in raised.value.reason and "NSX" in raised.value.reason
    assert raised.value.lift is None and raised.value.guidance


# ── the coverage test AGENTS.md §8b promises ─────────────────────────────────
#
# Enforcement is only as good as the commands that call it. This walks `ops.IMPACTING` and,
# for every (type, verb), names the CLI commands that carry the verb and the TUI entries
# that offer it — then reads each command for the guard and checks it comes before the
# plan and the prompt. A verb with no command yet says so, with the reason, so a new verb
# cannot be added to the registry and reach nothing.

# (type, verb) -> the CLI command paths that perform it.
CARRIED_BY: dict[tuple[str, str], tuple[str, ...]] = {
    ("vm", "off"): ("vm off",),
    ("vm", "shutdown"): ("vm shutdown",),
    ("vm", "restart"): ("vm restart",),
    ("vm", "reset"): ("vm reset",),
    ("vm", "hw upgrade"): ("vm hw upgrade",),
    ("vm", "rm"): ("vm rm",),
    ("vm", "snapshot revert"): ("vm snapshot revert",),
    ("vm", "snapshot rm"): ("vm snapshot rm",),
    ("vm", "disk grow"): ("vm disk grow",),
    ("vm", "disk add"): ("vm disk add",),
    ("vm", "net"): ("vm net set", "vm net connect", "vm net disconnect", "vm net add"),
    ("vm", "move"): ("vm move",),
    ("vm", "xvmotion"): ("vm xvmotion",),
    ("vm", "guest run"): ("vm guest run",),
    ("vm", "guest kill"): ("vm guest kill",),
    ("vm", "guest files rm"): ("vm guest files rm",),
    ("vm", "guest files mv"): ("vm guest files mv",),
    ("vm", "guest files upload"): ("vm guest files upload",),
    ("host", "maintenance"): ("host maintenance enter",),
    ("host", "service stop"): ("host service stop",),
    ("host", "service restart"): ("host service restart",),
    ("host", "settings"): ("host settings set",),
    # One command: `datastore rm` unmounts from the hosts named, or from all of them.
    ("ds", "unmount"): ("datastore rm",),
    ("ds", "rm"): ("datastore rm",),
    ("vapp", "off"): ("vapp off",),
    ("vapp", "shutdown"): ("vapp shutdown",),
    ("vapp", "suspend"): ("vapp suspend",),
    ("vapp", "restart"): ("vapp restart",),
    ("vapp", "rm"): ("vapp rm",),
    ("folder", "rm"): ("folder rm",),
    # `template rm` forgets a catalog entry; `unsync` is what destroys one on a vCenter.
    ("template", "rm"): ("template unsync",),
    ("cluster", "vsphere-ha disable"): ("cluster vsphere-ha disable",),
    ("cluster", "vsphere-ha reset"): ("cluster vsphere-ha reset",),
}

# Verbs the registry names ahead of a command: nothing in the CLI performs them yet, and
# the entry here is what keeps that a decision rather than a hole.
NO_COMMAND_YET: dict[tuple[str, str], str] = {
    ("pg", "rm"): "no command removes a portgroup; the registry is ready for the one that will",
    ("pg", "edit"): "no command edits a portgroup",
    ("template", "edit"): "`template edit` changes the local catalog entry, not the vCenter",
}

# (type, verb) -> the TUI action labels that must be `guarded`, keyed by inventory tag, or
# the pane module that refuses through `ops.protection_of` itself.
OFFERED_BY: dict[tuple[str, str], tuple[str, ...]] = {
    ("vm", "off"): ("vm:power off",),
    ("vm", "shutdown"): ("vm:shutdown guest",),
    ("vm", "restart"): ("vm:restart guest",),
    ("vm", "reset"): ("vm:reset",),
    ("vm", "hw upgrade"): ("vm:upgrade hardware",),
    ("vm", "rm"): ("vm:destroy",),
    ("vm", "disk grow"): ("vm:grow disk",),
    ("vm", "net"): ("vm:modify NIC connection",),
    ("vm", "move"): ("vm:vMotion", "vm:svMotion"),
    ("vm", "xvmotion"): ("vm:xvMotion",),
    ("vm", "guest run"): ("vm:run in guest",),
    ("vm", "guest kill"): ("pane:zcli_vsphere/tui/guest.py",),
    ("vm", "guest files rm"): ("pane:zcli_vsphere/tui/guest.py",),
    ("vm", "guest files mv"): ("pane:zcli_vsphere/tui/guest.py",),
    ("vm", "guest files upload"): ("pane:zcli_vsphere/tui/guest.py",),
    ("host", "maintenance"): ("h:enter maintenance",),
    ("host", "service stop"): ("pane:zcli_vsphere/tui/services.py",),
    ("host", "service restart"): ("pane:zcli_vsphere/tui/services.py",),
    ("ds", "unmount"): ("ds:remove from hosts",),
    ("ds", "rm"): ("ds:remove from hosts",),
    ("vapp", "off"): ("va:power off",),
    ("vapp", "shutdown"): ("va:shutdown",),
    ("vapp", "suspend"): ("va:suspend",),
    ("template", "rm"): ("tpl:delete template",),
}


def _cli_bodies() -> dict[str, str]:
    """`{"vm off": <source of the function that runs it>}` for every visible command."""
    import inspect

    import typer.main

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

    bodies = {}
    for path, cmd in walk(typer.main.get_command(cli_app)):
        callback = getattr(cmd, "callback", None)
        function = getattr(callback, "__wrapped__", callback)
        if function is not None:
            bodies[path] = inspect.getsource(function)
    return bodies


def test_every_impacting_verb_reaches_the_guard_before_its_plan_and_its_prompt():
    """The walk §8b describes. Each verb in the registry names what carries it, each
    command named exists, and its body calls the guard — `refuse_protected_rows` from the
    rows it holds, or `refuse_if_protected` on the object — *before* it reads the dry-run
    flag or asks anything. A refusal after the operator typed a name is the ceremony the
    guard exists to skip."""
    import re

    from zcli_vsphere import ops

    registry = {(kind, verb) for kind, verbs in ops.IMPACTING.items() for verb in verbs}
    mapped = set(CARRIED_BY) | set(NO_COMMAND_YET)
    assert registry == mapped, (
        f"registry and map disagree — in the registry only: {sorted(registry - mapped)}; "
        f"in the map only: {sorted(mapped - registry)}")
    assert not set(CARRIED_BY) & set(NO_COMMAND_YET)

    bodies = _cli_bodies()
    guard = re.compile(r"refuse_protected_rows\(|refuse_if_protected\(")
    ceremony = re.compile(r"\.dry_run\b|_confirm\(|typer\.confirm\(|_typer\.confirm\(|"
                          r"typer\.prompt\(|confirm_by_name\(")
    problems = []
    for (kind, verb), commands in CARRIED_BY.items():
        for command in commands:
            body = bodies.get(command)
            if body is None:
                problems.append(f"{kind}/{verb}: no command `{command}`")
                continue
            found = guard.search(body)
            if not found:
                problems.append(f"{kind}/{verb}: `{command}` never calls the guard")
                continue
            asks = ceremony.search(body)
            if asks and asks.start() < found.start():
                problems.append(f"{kind}/{verb}: `{command}` plans or asks before it refuses")
    assert not problems, "\n".join(problems)


def test_every_impacting_verb_the_tui_offers_is_greyed_or_refused_in_its_pane():
    """The TUI half: an action carrying a registry verb is `guarded`, so the pane greys it
    from the row (`_guard_reason`) and never opens on an object the command would refuse;
    a pane that holds the verb itself reads `ops.protection_of` and refuses in place."""
    from pathlib import Path

    from zcli_vsphere.tui import actions as table

    labels = {(tag, action.label): action
              for tag, actions in table.ACTIONS.items() for action in actions}
    root = Path(__file__).resolve().parents[1]
    problems = []
    for (kind, verb), offers in OFFERED_BY.items():
        for offer in offers:
            if offer.startswith("pane:"):
                source = (root / offer[5:]).read_text()
                if "protection_of(" not in source:
                    problems.append(f"{kind}/{verb}: {offer} never asks protection_of")
                continue
            tag, label = offer.split(":", 1)
            action = labels.get((tag, label))
            if action is None:
                problems.append(f"{kind}/{verb}: no TUI action {offer}")
            elif not action.guarded:
                problems.append(f"{kind}/{verb}: TUI action {offer} is not guarded")
    assert not problems, "\n".join(problems)
    # And nothing is guarded that the registry does not name — a greyed verb that the
    # command would run is the opposite promise, and just as wrong.
    offered = {offer for offers in OFFERED_BY.values() for offer in offers}
    stray = sorted(f"{tag}:{a.label}" for (tag, _l), a in labels.items()
                   if a.guarded and f"{tag}:{a.label}" not in offered)
    assert not stray, f"guarded in the TUI, absent from the registry map: {stray}"


def test_a_declared_host_and_vapp_are_refused_before_anything_is_asked(monkeypatch):
    """Behaviour, not structure, for the two types the guard was a sieve on: a declared host
    is refused by `maintenance enter`, `service stop` and `settings set` before any plan,
    and a declared vApp by `shutdown` and `rm` — with the shield, exit 2, nothing done."""
    from tests.clirun import demo_session, forbid_mutation, invoke
    from zcli_vsphere import inventory, ops

    session = demo_session()
    host = next(r for r in inventory.rows_for(session, "h") if r["name"].startswith("esxi11"))
    vapp = next(r for r in inventory.rows_for(session, "va") if r["name"] == "zbox-lab")
    ops.set_declared({host["moref"]: _entry(moref=host["moref"], type="host", name="esxi11"),
                      vapp["moref"]: _entry(moref=vapp["moref"], type="vapp", name="zbox-lab")})
    forbid_mutation(monkeypatch)
    try:
        for argv in (["host", "maintenance", "enter", "esxi11"],
                     ["host", "service", "stop", "esxi11"],
                     ["host", "settings", "set", "esxi11", "Mem.ShareScanTime", "90"],
                     ["vapp", "shutdown", "zbox-lab", "-y"],
                     ["vapp", "off", "zbox-lab", "-y"],
                     ["vapp", "rm", "zbox-lab", "-y"],
                     # The dry run is refused too: a plan for what cannot happen is a lie.
                     ["--dry-run", "host", "maintenance", "enter", "esxi11"],
                     ["--dry-run", "vapp", "rm", "zbox-lab"]):
            result, out = invoke(monkeypatch, argv, session=session)
            assert result.exit_code == 2, f"{argv}: exit {result.exit_code}\n{out[-300:]}"
            assert "would" not in out.lower(), f"{argv} printed a plan:\n{out}"
        # What the registry leaves open still runs its plan.
        for argv in (["--dry-run", "host", "maintenance", "exit", "esxi11"],
                     ["--dry-run", "host", "service", "start", "esxi11"],
                     ["--dry-run", "vapp", "on", "zbox-lab"]):
            result, out = invoke(monkeypatch, argv, session=session)
            assert result.exit_code == 0, f"{argv}: exit {result.exit_code}\n{out[-300:]}"
    finally:
        ops.set_declared({})
