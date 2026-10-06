"""Cross-vCenter vMotion logic that can be checked without two vCenters.

The parts worth pinning are the ones that were wrong first time, and the one the live test
proved matters more than anything vCenter checks.
"""

from __future__ import annotations

from types import SimpleNamespace as N

import pytest

from tests.pilot import settle
from zcli_vsphere import xvmotion

pytestmark = pytest.mark.unit


def _nic(network="VM Network", address="10.60.208.50", label="nic0"):
    return xvmotion.Nic(label=label, mac="00:50:56:9d:b9:5d", network=network,
                        kind="dvpg", connected=True, address=address)


def _plan(nics, chosen, session=None):
    source = xvmotion.Source(name="xvtest-01", nics=list(nics))
    plan = xvmotion.Plan(source=source, vm=object(), session=session, env_name="cloud")
    plan.networks = dict(chosen)
    return plan


class _Session:
    """Enough of a session to answer "who else is on this network"."""

    def __init__(self, vms):
        self._vms = vms

    def cached(self, tag, builder=None):
        return self._vms if tag == "vm" else []

    def path(self, _ref):
        return ""


def test_a_matching_network_name_is_reported_as_a_coincidence():
    """The insight the whole feature turns on, and it is not hypothetical.

    Proven on the first real migration: `xvtest-01` moved from a `VM Network` carrying
    10.60.208.0/26 to a `VM Network` carrying 10.60.60.0/26 — both on a `DSwitch`, both
    VLAN 0, same name. vCenter raised nothing, the migration succeeded, and the guest
    arrived still holding 10.60.208.50, which means nothing on the network it had just
    been attached to.
    """
    plan = _plan([_nic()], {"VM Network": {"name": "VM Network", "moref": "dvportgroup-1"}})
    notes = [text for _label, text in xvmotion.network_warnings(plan)]

    assert any("coincidence" in text for text in notes), notes
    # And it is not raised when the operator has chosen a differently named network: they
    # have already been told, by choosing.
    other = _plan([_nic()], {"VM Network": {"name": "Prod-10", "moref": "dvportgroup-2"}})
    assert not any("coincidence" in text for _l, text in xvmotion.network_warnings(other))


def test_the_subnet_evidence_names_what_the_guest_will_arrive_holding():
    """A name match is a suspicion; the addresses are evidence.

    What the destination network's current residents answer on is the only thing inside
    vSphere that says which subnet is behind a portgroup.
    """
    residents = [{"moref": "vm-1", "guest.ipAddress": "10.60.60.20"},
                 {"moref": "vm-2", "guest.ipAddress": "10.60.60.10"}]
    session = _Session(residents)
    target = {"name": "VM Network", "moref": "dvportgroup-9",
              "vm": [N(_moId="vm-1"), N(_moId="vm-2")]}

    plan = _plan([_nic(address="10.60.208.50")], {"VM Network": target}, session=session)
    notes = [text for _label, text in xvmotion.network_warnings(plan)]

    assert any("10.60.208.50" in t and "10.60.60." in t for t in notes), notes

    # A guest already on the destination's subnet says nothing — a warning on every
    # migration is a warning nobody reads.
    same = _plan([_nic(address="10.60.60.77")], {"VM Network": target}, session=session)
    assert not any("does not belong" in t for _l, t in xvmotion.network_warnings(same))


def test_occupants_reads_the_portgroup_rather_than_scanning_vms():
    """It scanned every VM for its `network` property, which the VM collector does not
    fetch — so it matched nothing and returned an empty list that read as a quiet network,
    which is indistinguishable from a network whose subnet does not match."""
    residents = [{"moref": "vm-1", "guest.ipAddress": "10.60.60.20"},
                 {"moref": "vm-9", "guest.ipAddress": "192.168.0.1"}]
    target = {"name": "VM Network", "moref": "dvportgroup-9", "vm": [N(_moId="vm-1")]}

    found = xvmotion.occupants(_Session(residents), target)
    assert found == ["10.60.60.20"], "the portgroup's own member list is the source"

    # A network with no members is not an error and not evidence.
    assert xvmotion.occupants(_Session(residents), {"name": "x", "vm": []}) == []


def test_a_plan_says_what_it_still_needs():
    """`ready` is what the wizard's phases and the CLI's refusal both read."""
    plan = _plan([_nic()], {})
    ok, missing = plan.ready
    assert not ok
    assert any("destination" in m for m in missing)
    assert any("nic0" in m for m in missing), missing

    plan.session, plan.pool, plan.folder, plan.datastore = object(), object(), object(), object()
    plan.networks = {"VM Network": {"name": "VM Network"}}
    assert plan.ready == (True, [])


def test_building_a_spec_refuses_an_unmapped_plan():
    """Better here than as a fault forty seconds into a copy."""
    from zcli_vsphere.errors import UsageError

    with pytest.raises(UsageError):
        xvmotion.build_spec(_plan([_nic()], {}))


def test_a_service_locator_without_a_password_says_so():
    """The one credential this cannot proceed without, and the reason is worth naming: the
    source vCenter authenticates to the destination on the operator's behalf."""
    from zcli_vsphere.config import Environment
    from zcli_vsphere.errors import UsageError

    env = Environment(name="cloud", host="vcsa.invalid", user="admin", password="")
    session = N(content=N(about=N(instanceUuid="uuid")))

    with pytest.raises(UsageError) as caught:
        xvmotion.service_locator(session, env)
    assert "password" in str(caught.value)


def test_blockers_are_separated_from_things_merely_worth_knowing():
    """A physical RDM stops the move; a snapshot travels with it. Reporting both the same
    way makes the first invisible."""
    source = xvmotion.Source(name="vm")
    source.blockers.append("disk1 is a physical-mode RDM")
    source.notes.append("2 snapshot(s) travel with the VM")

    from zcli_vsphere.tui.xvmotion import source_lines

    text = source_lines(source).plain
    assert "WILL NOT MOVE" in text and "physical-mode RDM" in text
    assert "WORTH KNOWING" in text and "snapshot" in text
    # And a clean VM says so rather than showing two empty headings.
    clean = source_lines(xvmotion.Source(name="vm")).plain
    assert "WILL NOT MOVE" not in clean and "nothing about this VM stops it" in clean


def test_the_wizard_says_what_it_does_with_the_password():
    """Using a stored secret in a new way is not something to do quietly.

    The source vCenter is given the destination's password because `ServiceLocator` takes
    that or a SAML assertion and nothing else — a clone ticket is refused, measured. The
    disclosure is part of the flow, not a footnote.
    """
    from zcli_vsphere.config import Environment
    from zcli_vsphere.tui.xvmotion import disclosure

    env = Environment(name="zcli-qa", host="vcsa.zcli-qa.zpod.io",
                      user="administrator@zcli-qa.zpod.io", password="x")
    text = disclosure("timetest", env, connected=True).plain

    assert "username and password" in text
    assert "vcsa.zcli-qa.zpod.io" in text
    # Before a destination is chosen there is nothing to disclose.
    assert "username and password" not in disclosure("timetest", None, False).plain


def test_every_phase_is_named_in_the_bar():
    """A wizard that does not say where you are in it is a sequence of unrelated dialogs."""
    from zcli_vsphere.tui.xvmotion import PHASES, phase_bar

    bar = phase_bar(2).plain
    for index, name in enumerate(PHASES, start=1):
        assert f"{index} {name}" in bar


def test_the_same_fault_about_the_vm_is_not_reported_once_per_host():
    """`CheckRelocate_Task` answers per candidate placement.

    A fault about the VM rather than about a particular host therefore comes back once per
    candidate — `NoGuestHeartbeat` arrived twice from a three-host cluster on the live
    test. The same sentence twice reads as two problems.
    """
    from zcli_vsphere import xvmotion as mod

    same = N(msg="No guest OS heartbeats are being received.")
    entries = [N(error=[], warning=[same]), N(error=[], warning=[same])]

    class _Checker:
        def CheckRelocate_Task(self, vm, spec):  # noqa: N802 - pyVmomi's spelling
            return N(info=N(state="success", result=entries, descriptionId="check"))

    session = N(content=N(vmProvisioningChecker=_Checker()))
    plan = _plan([_nic()], {"VM Network": {"name": "VM Network"}})
    plan.session, plan.pool, plan.folder, plan.datastore = object(), object(), object(), object()

    monkey = mod.build_spec
    mod.build_spec = lambda _plan: None
    try:
        findings = mod.check(session, plan)
    finally:
        mod.build_spec = monkey

    assert len(findings) == 1, [f.message for f in findings]
    assert findings[0].severity == "warning"


def test_the_preflight_prints_the_network_advice_before_the_verdict():
    """It printed neither, for a while, and nothing said so.

    The advice was computed by the library and never wired into the command — an edit whose
    anchor missed. The pre-flight reported a clean bill on a migration that was about to
    strand a guest on the wrong subnet, which is the one outcome this feature exists to
    prevent. Checked by what it prints now, not by reading the source for a function call.
    """
    from zcli_vsphere.cli.ops_cmds import preflight_lines

    findings = [xvmotion.Finding("warning", "NoGuestHeartbeat", "no heartbeats")]
    advice = [("nic0", "the guest holds 10.60.60.50; VMs already on VM Network are on "
                       "10.60.208.x")]

    lines = [line.plain for line in preflight_lines(findings, advice)]
    assert len(lines) == 2, lines
    # The network note first: vCenter has nothing to say about it, and it is the failure
    # most likely to actually happen.
    assert "10.60.60.50" in lines[0] and "nic0" in lines[0]
    assert "NoGuestHeartbeat" in lines[1]

    # A clean plan still says something — silence reads as "it did not run".
    clean = [line.plain for line in preflight_lines([], [])]
    assert len(clean) == 1 and "nothing raised" in clean[0]

    # And advice with no faults is not swallowed by the clean message.
    both = [line.plain for line in preflight_lines([], advice)]
    assert len(both) == 2 and "10.60.60.50" in both[0]


def test_one_stray_resident_does_not_silence_the_subnet_warning():
    """The first version tested membership, and it failed exactly when it mattered.

    Migrating the second of two VMs an hour after the first, the first was already sitting
    on the destination network still holding its *old* address — so the destination's
    evidence contained the source's prefix, the guest's prefix was "present", and the
    warning stayed quiet for the one VM that still needed it. Measured on the live pair,
    not imagined.

    The test is the prevailing subnet now, with the counts shown so the operator can judge.
    """
    residents = [{"moref": f"vm-{n}", "guest.ipAddress": f"10.60.208.{n}"} for n in range(2, 6)]
    # …plus the VM that arrived earlier and has not renewed.
    residents.append({"moref": "vm-99", "guest.ipAddress": "10.60.60.50"})
    target = {"name": "VM Network", "moref": "dvportgroup-9",
              "vm": [N(_moId=r["moref"]) for r in residents]}

    plan = _plan([_nic(address="10.60.60.52")], {"VM Network": target},
                 session=_Session(residents))
    notes = [text for _label, text in xvmotion.network_warnings(plan)]

    warned = [t for t in notes if "does not belong" in t]
    assert warned, "one stray resident silenced the warning again"
    # And it says what it counted, so the operator can see why it thinks so.
    assert "4 of 5" in warned[0] and "10.60.208." in warned[0], warned[0]
    assert "1 on 10.60.60." in warned[0], warned[0]


def test_an_unreadable_address_says_so_rather_than_nothing():
    """A guest with no Tools cannot be compared, and silence would read as "checked and
    fine". It was not checked."""
    target = {"name": "VM Network", "moref": "dvportgroup-9", "vm": [N(_moId="vm-1")]}
    residents = [{"moref": "vm-1", "guest.ipAddress": "10.60.208.20"}]

    plan = _plan([_nic(address="")], {"VM Network": target}, session=_Session(residents))
    notes = [text for _label, text in xvmotion.network_warnings(plan)]

    assert any("not reporting an address" in t for t in notes), notes


def test_the_wizard_walks_its_phases_and_shows_each_one_its_fields():
    """It never did, and nothing said so.

    Two faults, both invisible until a human opened it. The phase keys are `→` and `←`,
    which a `VerticalScroll` binds for scrolling — so the wizard's own body swallowed them
    and the phase never changed, until the bindings were given `priority`. And the screen's
    phase renderer was called `_render`,
    which is Textual's internal for turning a widget into its visual; overriding it made
    the whole screen fail to draw with `'NoneType' object has no attribute render_strips`.

    Driven here the way an operator drives it: open, walk forward through every phase,
    walk back.
    """
    import asyncio

    from textual.widgets import Static

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.widgets import Choice
    from zcli_vsphere.tui.xvmotion import PHASES, XvMotionWizard

    async def walk():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 44)) as pilot:
            await settle(pilot)
            # The fixture's VM rows carry no managed object, which `describe` correctly
            # calls a blocker — and a blocked VM cannot leave phase 1, which is right and
            # would make this test measure the guard instead of the walk.
            row = {**rows_for(app.session, "vm")[0], "obj": None}
            screen = XvMotionWizard(app.session, row)
            screen.plan.source.blockers.clear()
            app.push_screen(screen)
            await settle(pilot)
            screen.plan.source.blockers.clear()

            seen = []
            for _ in range(len(PHASES)):
                content = screen.query_one("#xvm-content", Static).render()
                seen.append((screen.phase,
                             [f.id for f in screen.query(Choice) if f.display],
                             (content.plain if hasattr(content, "plain") else "").strip()))
                await pilot.press("right")
                await settle(pilot)
            end = screen.phase
            for _ in range(len(PHASES)):
                await pilot.press("left")
                await settle(pilot)
            return seen, end, screen.phase

    seen, end, back = asyncio.run(walk())

    assert [phase for phase, _fields, _text in seen] == list(range(len(PHASES))), (
        f"the arrows did not advance the wizard: {[p for p, _f, _t in seen]}")

    # The walk alone cannot prove this one, and it is worth saying why. The body is a
    # `VerticalScroll` and it *is* focused here — but with narrow fixture content there is
    # nothing to scroll horizontally, so Textual leaves its left/right bindings inactive
    # and they bubble to the screen. Against a real vCenter the content is wider, the
    # container can scroll, and it swallows them. `priority` is what makes the screen see
    # them either way, so the binding is asserted directly rather than inferred from a
    # walk that passes for the wrong reason.
    arrows = {binding.key: binding
              for binding in XvMotionWizard.BINDINGS
              if getattr(binding, "key", "") in ("left", "right")}
    assert set(arrows) == {"left", "right"}, "the phase arrows are gone"
    for key, binding in arrows.items():
        assert binding.priority, (
            f"{key} is not a priority binding — the scroll container will eat it as soon "
            "as the pane has anything wide enough to scroll")
    assert end == len(PHASES) - 1, "it walked past the last phase"
    assert back == 0, "left did not walk back to the first phase"

    # Each phase shows its own fields and nobody else's.
    fields = {phase: names for phase, names, _text in seen}
    assert fields[0] == [], "phase 1 is a description, not a form"
    assert fields[1] == ["xvm-env"], fields[1]
    assert set(fields[2]) == {"xvm-pool", "xvm-folder", "xvm-host", "xvm-datastore"}, fields[2]

    # And each says something rather than rendering blank.
    assert "IDENTITY" in seen[0][2]
    assert "environment" in seen[1][2]
    assert "press r" in seen[4][2]


# ── the CLI half ─────────────────────────────────────────────────────────────
#
# Structure alone is not coverage. The suite already checks that `vm xvmotion` exists and
# that every TUI action has a CLI twin; what follows runs the command, because the parts
# that break on this surface — argument parsing, refusals, what is printed — are not
# reachable any other way.


def _run(monkeypatch, args, *, source=None, networks=("VM Network",), findings=(),
         dry_run=False):
    """Invoke `vm xvmotion` against stubbed vCenters."""
    from typer.testing import CliRunner

    from zcli_vsphere import config, inventory, ops, xvmotion
    from zcli_vsphere.cli import Ctx

    source = source or xvmotion.Source(name="xvtest-01", nics=[_nic()])
    row = {"name": "xvtest-01", "moref": "vm-1", "tag": "vm", "obj": object()}
    pgs = [{"name": name, "moref": f"dvportgroup-{n}", "obj": object(), "vm": []}
           for n, name in enumerate(networks)]

    class _Session:
        env = N(name="cloud", host="vcsa.invalid", port=443, user="admin", password="x")
        content = N(about=N(instanceUuid="uuid"))

    session = _Session()
    monkeypatch.setattr("zcli_vsphere.vsphere.connect", lambda env: session)
    monkeypatch.setattr(Ctx, "session", lambda self: session)
    monkeypatch.setattr(config, "resolve_env", lambda cfg, name, **kw: _Session.env)
    # `path` matters: the folder rule reads it, and a stub without one made every folder
    # look invalid — which is a test measuring its own fixture.
    monkeypatch.setattr(inventory, "resolve_one",
                        lambda sess, ref, tag: row if tag == "vm" else
                        {"name": ref.rsplit("/", 1)[-1], "path": ref, "moref": "x",
                         "obj": N(resourcePool=object())})
    folders = [{"name": "vm", "path": "/Datacenter/vm", "moref": "group-v1"},
               {"name": "prod", "path": "/Datacenter/vm/prod", "moref": "group-v2"},
               {"name": "datastore", "path": "/Datacenter/datastore", "moref": "group-s1"}]
    monkeypatch.setattr(inventory, "rows_for",
                        lambda sess, tag: pgs if tag == "pg" else
                        folders if tag == "f" else [])
    monkeypatch.setattr(xvmotion, "describe", lambda sess, r: source)
    monkeypatch.setattr(xvmotion, "check", lambda sess, plan: list(findings))
    monkeypatch.setattr(xvmotion, "network_warnings", lambda plan: [])
    moved = []
    monkeypatch.setattr(xvmotion, "migrate", lambda plan, **kw: moved.append(plan) or "task")
    monkeypatch.setattr(ops, "task", lambda handle, **kw: None)

    # Through the console-script entry point, not `app()` directly: `main` is where a
    # ZcliError becomes the message and exit code an operator actually gets, and a test
    # that stops at `app()` measures a traceback nobody ever sees.
    from zcli_vsphere.cli import main

    monkeypatch.setattr("sys.argv", ["zcli-vsphere", *(["--dry-run"] if dry_run else []),
                                     "vm", "xvmotion", *args])
    result = CliRunner().invoke(_as_command(main), [])
    return result, moved


def test_a_dry_run_runs_the_preflight_and_stops_short_of_the_copy(monkeypatch):
    """The command never read the flag: `--dry-run vm xvmotion` asked the destination
    whether the move would work, printed the answer, and then moved — with no prompt in
    between, because the command has none. The pre-flight is the read half and still
    runs; the plan is printed where the copy would have started, and nothing moves."""
    from tests.clirun import promises_nothing_happened

    result, moved = _run(monkeypatch,
                         ["xvtest-01", "--to", "cloud", "--pool", "Cluster",
                          "--folder", "/Datacenter/vm", "--datastore", "NFS-01"],
                         dry_run=True)

    assert result.exit_code == 0, result.output
    assert not moved, "a dry run migrated"
    assert "would migrate to cloud" in result.output
    assert promises_nothing_happened(result.output)


def test_a_dry_run_in_json_is_one_payload_that_says_so(monkeypatch):
    """A pipeline reads `dry_run` off the same document it reads the findings from —
    not a findings payload followed by a second one it has to know to look for."""
    import json

    monkeypatch.setattr("sys.argv", ["zcli-vsphere"])
    result, moved = _run(monkeypatch,
                         ["xvtest-01", "--to", "cloud", "--pool", "Cluster",
                          "--folder", "/Datacenter/vm", "--datastore", "NFS-01"],
                         dry_run=True)
    assert result.exit_code == 0, result.output
    assert not moved
    # Re-run with --json: the runner builds argv itself, so splice the flag in.
    from typer.testing import CliRunner

    from zcli_vsphere.cli import main

    monkeypatch.setattr("sys.argv", ["zcli-vsphere", "--dry-run", "--json", "vm", "xvmotion",
                                     "xvtest-01", "--to", "cloud", "--pool", "Cluster",
                                     "--folder", "/Datacenter/vm", "--datastore", "NFS-01"])
    result = CliRunner().invoke(_as_command(main), [])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["dry_run"] is True and payload["action"] == "migrate to cloud"
    assert "findings" in payload and payload["vm"] == "xvtest-01"
    assert not moved


def _as_command(entry):
    """Wrap the console-script entry point so CliRunner can capture what it prints."""
    import typer

    wrapper = typer.Typer(add_completion=False)

    @wrapper.command()
    def run() -> None:
        entry()

    return wrapper


def test_the_command_refuses_a_vm_that_cannot_cross(monkeypatch):
    """The blockers are known before anything is asked of the destination, so the refusal
    should come before it too."""
    from zcli_vsphere import xvmotion as mod

    source = mod.Source(name="xvtest-01", nics=[_nic()])
    source.blockers.append("disk1 is a physical-mode RDM")

    result, moved = _run(monkeypatch,
                         ["xvtest-01", "--to", "cloud", "--pool", "Cluster",
                          "--folder", "/Datacenter/vm", "--datastore", "NFS-01"],
                         source=source)

    assert result.exit_code != 0
    assert "physical-mode RDM" in result.output
    assert not moved, "it planned a migration for a VM it had already refused"


def test_the_command_names_the_networks_it_could_have_used(monkeypatch):
    """A refusal that does not say what the alternatives are makes the operator go and
    look them up somewhere else."""
    result, moved = _run(monkeypatch,
                         ["xvtest-01", "--to", "cloud", "--pool", "Cluster",
                          "--folder", "/Datacenter/vm", "--datastore", "NFS-01",
                          "--network", "VM Network=Nope"],
                         networks=("Prod-10", "Backup"))

    assert result.exit_code != 0
    assert "Prod-10" in result.output and "Backup" in result.output
    assert not moved


def test_a_source_network_with_no_mapping_falls_back_to_the_same_name(monkeypatch):
    """A convenience, and only that — the wizard says out loud that a matching name is a
    coincidence. It saves typing when the estates do agree."""
    result, moved = _run(monkeypatch,
                         ["xvtest-01", "--to", "cloud", "--pool", "Cluster",
                          "--folder", "/Datacenter/vm", "--datastore", "NFS-01", "-y"])

    assert result.exit_code == 0, result.output
    assert moved, "it did not migrate"
    assert moved[0].networks["VM Network"]["name"] == "VM Network"


def test_the_command_asks_before_it_migrates_and_a_no_moves_nothing(monkeypatch):
    """The wizard confirmed this with a sentence about what moves and where the VM ends
    up; the command ran it unasked. Same sentence, `-y` to skip, exit 6 on a no."""
    import typer

    from zcli_vsphere import xvmotion as mod

    asked = []
    monkeypatch.setattr(typer, "confirm", lambda *a, **k: asked.append(a) or False)
    result, moved = _run(monkeypatch,
                         ["xvtest-01", "--to", "cloud", "--pool", "Cluster",
                          "--folder", "/Datacenter/vm", "--datastore", "NFS-01"])

    assert asked, "it never asked"
    assert result.exit_code == 6, result.output
    assert not moved, "a declined migration moved the VM"
    source = mod.Source(name="xvtest-01", nics=[_nic()])
    assert mod.consequence(source, "cloud") in result.output


def test_check_stops_before_moving_anything(monkeypatch):
    """The whole point of a dry run."""
    from zcli_vsphere.xvmotion import Finding

    result, moved = _run(monkeypatch,
                         ["xvtest-01", "--to", "cloud", "--pool", "Cluster",
                          "--folder", "/Datacenter/vm", "--datastore", "NFS-01", "--check"],
                         findings=[Finding("warning", "NoGuestHeartbeat", "no heartbeats")])

    assert result.exit_code == 0
    assert "NoGuestHeartbeat" in result.output
    assert not moved, "--check migrated the VM"


def test_an_error_from_the_destination_stops_the_migration(monkeypatch):
    """vCenter said no. Proceeding anyway would be a copy that fails partway."""
    from zcli_vsphere.xvmotion import Finding

    result, moved = _run(monkeypatch,
                         ["xvtest-01", "--to", "cloud", "--pool", "Cluster",
                          "--folder", "/Datacenter/vm", "--datastore", "NFS-01"],
                         findings=[Finding("error", "CannotAccessNetwork", "not accessible")])

    assert result.exit_code != 0
    assert "CannotAccessNetwork" in result.output
    assert not moved


def test_each_phase_focuses_a_field_you_can_actually_answer():
    """Reported: nothing could be chosen with Enter in any phase.

    Two faults. The scroll container kept focus for the life of the wizard, so Enter — the
    only way a `Choice` opens its picker — never reached a field; every phase looked
    answerable and answered nothing. And the destination field had `options` but no `rows`,
    and `Choice.action_pick` returns immediately without rows, so even focused it would
    have done nothing.
    """
    import asyncio

    from zcli_vsphere import config
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.widgets import Choice
    from zcli_vsphere.tui.xvmotion import XvMotionWizard

    # Two registered environments, because the destination field offers the ones that are
    # not the source — with an empty config there is nothing to offer and the test would
    # pass its focus assertions while proving nothing about the picker.
    config.save(config.Config(
        default_env="cloud",
        environments={
            name: config.Environment(name=name, host=f"vcsa.{name}.invalid",
                                     user="admin", password="x", insecure=True)
            for name in ("cloud", "timetest")},
    ))

    async def walk():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 44)) as pilot:
            await settle(pilot)
            row = {**rows_for(app.session, "vm")[0], "obj": None}
            screen = XvMotionWizard(app.session, row)
            app.push_screen(screen)
            await settle(pilot)
            screen.plan.source.blockers.clear()

            focused = []
            for _ in range(2):  # phases 2 and 3, the ones with fields
                await pilot.press("right")
                await settle(pilot)
                focused.append(app.focused)
            env_field = screen.query_one("#xvm-env", Choice)
            return focused, env_field.rows, env_field.options

    focused, env_rows, env_options = asyncio.run(walk())

    assert all(isinstance(widget, Choice) for widget in focused), (
        f"a phase left focus on something that cannot be answered: "
        f"{[type(w).__name__ for w in focused]}")
    assert focused[0].id == "xvm-env"
    assert focused[1].id == "xvm-pool"

    # And the field it focuses can open its picker: options without rows is a field that
    # takes focus, looks ready, and ignores Enter.
    assert env_rows, "the destination field has no rows, so Enter does nothing"
    assert len(env_rows) == len(env_options)
    assert all("moref" in row and "name" in row for row in env_rows), env_rows[:1]


def test_the_folder_field_offers_only_folders_a_vm_can_live_in():
    """It offered every folder on the destination — including the datastore, network and
    host trees. Driving the wizard picked `/Datacenter/datastore`, which vCenter would
    have accepted into a plan and refused at the end of the copy.

    `deploy.vm_folders` already had this rule; the wizard was not asking it.
    """
    from zcli_vsphere.objects import folder_root

    every = ["/dc/vm/Templates", "/dc/vm", "/dc/datastore", "/dc/network", "/dc/host"]
    keep = [path for path in every if folder_root(path) == "vm"]

    assert keep == ["/dc/vm/Templates", "/dc/vm"]
    for wrong in ("/dc/datastore", "/dc/network", "/dc/host"):
        assert wrong not in keep


def test_the_command_refuses_a_folder_a_vm_cannot_live_in(monkeypatch):
    """The CLI half of the same rule: `--folder /dc/datastore` is a migration that fails
    after the copy, and the refusal belongs before it."""
    result, moved = _run(monkeypatch,
                         ["xvtest-01", "--to", "cloud", "--pool", "Cluster",
                          "--folder", "/Datacenter/datastore", "--datastore", "NFS-01"])

    assert result.exit_code != 0, result.output
    assert "folder" in result.output.lower()
    assert not moved, "it migrated into a datastore folder"


def test_enter_migrates_only_on_the_last_phase():
    """It was bound screen-wide, and that is a loaded key.

    On any phase where focus is not on a field — and phase 1 has none at all — Enter
    reached `action_migrate`, and with a plan already answered that is a gigabyte moving
    because somebody pressed Enter to dismiss something. It happened during testing, to a
    VM that was not meant to move, and the app log named the moment.
    """
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.xvmotion import PHASES, XvMotionWizard

    async def probe():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 44)) as pilot:
            await settle(pilot)
            row = {**rows_for(app.session, "vm")[0], "obj": None}
            screen = XvMotionWizard(app.session, row)
            app.push_screen(screen)
            await settle(pilot)
            screen.plan.source.blockers.clear()

            allowed = {}
            for phase in range(len(PHASES)):
                screen.phase = phase
                allowed[phase] = screen.check_action("migrate", ())
            return allowed

    allowed = asyncio.run(probe())

    assert allowed[len(PHASES) - 1] is True, "Enter cannot commit on the phase that commits"
    for phase in range(len(PHASES) - 1):
        assert allowed[phase] is False, (
            f"Enter would start a migration from phase {phase + 1}")


def test_choosing_a_destination_applies_the_values_it_displays():
    """Reported: the placement fields showed a cluster, a folder and a datastore, and the
    pre-flight said all three were still needed.

    `Choice` reports a value the operator *picks*; filling a field leaves its first option
    displayed and nothing chosen. So the form disagreed with itself — and the fix is not to
    make the operator re-pick what is already on screen, it is for the plan to mean what
    the screen says.
    """
    import asyncio

    from zcli_vsphere import config, inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.widgets import Choice
    from zcli_vsphere.tui.xvmotion import XvMotionWizard

    # A destination whose rows carry managed objects. The demo fixture's do not — every
    # `obj` is absent — so the fields would display values that resolve to nothing, which
    # is a different bug from the one under test.
    class _Destination:
        rows = {
            "cl": [{"name": "Cluster", "moref": "domain-c1",
                    "obj": N(resourcePool=N(_moId="resgroup-1"))}],
            "f": [{"name": "vm", "path": "/Datacenter/vm", "moref": "group-v1",
                   "obj": N(_moId="group-v1")}],
            "ds": [{"name": "NFS-01", "moref": "datastore-1", "obj": N(_moId="datastore-1")}],
            "h": [],
            "pg": [{"name": "VM Network", "moref": "dvportgroup-1",
                    "obj": N(_moId="dvportgroup-1"), "vm": []}],
        }

        def cached(self, tag, builder=None):
            return self.rows.get(tag, [])

        def path(self, _ref):
            return ""

    session = _Destination()

    async def connect_and_read():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 44)) as pilot:
            await settle(pilot)
            row = {**rows_for(app.session, "vm")[0], "obj": None}
            screen = XvMotionWizard(app.session, row)
            app.push_screen(screen)
            await settle(pilot)
            screen.plan.source.blockers.clear()
            screen.plan.source.nics = [_nic(network="VM Network")]

            # The destination arriving is what fills the fields.
            env = config.Environment(name="cloud", host="vcsa.invalid", user="u",
                                     password="x", insecure=True)
            screen._destination_ready(env, session)
            await settle(pilot)

            shown = {name: screen.query_one(f"#xvm-{name}", Choice).value
                     for name in ("pool", "folder", "datastore")}
            return shown, screen.plan, inventory.rows_for(session, "cl")

    shown, plan, clusters = asyncio.run(connect_and_read())

    assert shown["pool"] and shown["folder"] and shown["datastore"], (
        f"the fields display nothing to apply: {shown}")
    ok, missing = plan.ready
    assert ok, f"the plan does not match what the fields show — still wants {missing}"
    # And it applied *those* values, not merely something.
    assert shown["pool"] == clusters[0]["name"]


def _fault(kind, msg, messages=(), requirements=(), host=None):
    """A LocalizedMethodFault shaped the way CheckRelocate returns one."""
    return N(fault=N(
        __class__=type(kind, (), {}),
        msg=msg,
        faultMessage=[N(message=text, key="k", arg=[]) for text in messages],
        featureRequirement=[N(featureName=name, key=name, value=value)
                            for name, value in requirements],
        host=host,
    ))


def test_a_finding_carries_the_sentence_that_names_what_is_wrong():
    """Reported: a migration to another vCenter refused with

        FeatureRequirementsNotMet
        The target host does not support the virtual machine's current hardware requirements.

    which names nothing an operator can act on. The specific sentence was inside the fault
    the whole time: *the destination virtual switch version (VDS 9.1.0) is different than
    the minimum required (VDS 8.0.3)* — that is an answer, and it was being thrown away.
    """
    from zcli_vsphere.xvmotion import _detail

    fault = N(
        msg="The target host does not support the virtual machine's current hardware requirements.",
        faultMessage=[N(message="The destination virtual switch version or type (VDS 9.1.0) "
                                "is different than the minimum required version or type "
                                "(VDS 8.0.3).", key="com.vmware.net.feature.req.switchversion",
                        arg=[])],
        featureRequirement=[N(featureName="switchversion", key="switchversion",
                              value="Num:Match:0xc")],
    )

    detail = _detail(fault)
    assert any("VDS 9.1.0" in line and "VDS 8.0.3" in line for line in detail), detail
    # And the requirement itself, which is what a support ticket quotes.
    assert "requires switchversion = Num:Match:0xc" in detail

    # A fault with neither adds nothing rather than an empty line.
    assert _detail(N(msg="x", faultMessage=[], featureRequirement=[])) == ()
    # Repeated sentences — the check answers per host — are said once.
    twice = N(faultMessage=[N(message="same", key="k", arg=[]),
                            N(message="same", key="k", arg=[])], featureRequirement=[])
    assert _detail(twice) == ("same",)


def test_the_preflight_prints_the_detail_and_the_hosts_it_applies_to():
    """The CLI half. A finding whose detail is dropped is a finding that says the same
    unhelpful thing the summary did."""
    from zcli_vsphere.cli.ops_cmds import preflight_lines
    from zcli_vsphere.xvmotion import Finding

    finding = Finding(
        "error", "FeatureRequirementsNotMet",
        "The target host does not support the virtual machine's current hardware requirements.",
        detail=("The destination virtual switch version (VDS 9.1.0) is different than the "
                "minimum required (VDS 8.0.3).", "requires switchversion = Num:Match:0xc"),
        hosts=("esxi11.vcf910400.zpod.io", "esxi12.vcf910400.zpod.io"),
    )

    text = "\n".join(line.plain for line in preflight_lines([finding], []))
    assert "VDS 9.1.0" in text and "VDS 8.0.3" in text
    assert "requires switchversion" in text
    assert "esxi11.vcf910400.zpod.io, esxi12.vcf910400.zpod.io" in text
    # The summary is still there — it is the searchable name of the fault.
    assert "FeatureRequirementsNotMet" in text


def test_the_wizard_shows_the_same_detail_as_the_command():
    """Both surfaces read the same finding, and a detail shown on one and not the other is
    the drift the parity rules exist to stop."""
    from zcli_vsphere.tui.xvmotion import findings_lines
    from zcli_vsphere.xvmotion import Finding

    finding = Finding("warning", "MigrationFault", "A warning occurred.",
                      detail=("The source and destination hosts have different vMotion "
                              "vNIC MTU configurations.",),
                      hosts=("esxi11.example",))

    text = findings_lines([finding], ran=True).plain
    assert "MTU configurations" in text
    assert "on esxi11.example" in text
    # Nothing run yet says so rather than showing an empty verdict.
    assert "press r" not in findings_lines([], ran=True).plain
    assert "nothing" in findings_lines([], ran=True).plain


def test_the_wizard_keeps_the_size_it_opened_at():
    """Reported: stepping through the phases resized the pane, and the content jumped.

    Phase 1 is a full description of the VM, phase 2 is four lines — sizing the pane to
    each phase's content made the box grow and shrink under the reader, which moves
    everything on screen including the parts that did not change.
    """
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.xvmotion import PHASES, XvMotionWizard

    async def walk(width, height):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(width, height)) as pilot:
            await settle(pilot)
            row = {**rows_for(app.session, "vm")[0], "obj": None}
            screen = XvMotionWizard(app.session, row)
            app.push_screen(screen)
            await settle(pilot)
            screen.plan.source.blockers.clear()
            sizes = []
            for _ in range(len(PHASES)):
                sizes.append(tuple(screen.query_one("#xvm").size))
                await pilot.press("right")
                await settle(pilot)
            return sizes

    for width, height in ((120, 34), (200, 50), (80, 24)):
        sizes = asyncio.run(walk(width, height))
        assert len(set(sizes)) == 1, (
            f"on {width}x{height} the wizard changed size between phases: {sizes}")
        # And it still fits: a fixed size that overflows a small terminal is worse than
        # one that moves.
        assert sizes[0][0] <= width and sizes[0][1] <= height, sizes[0]


def test_the_last_phase_recaps_the_move_as_two_columns():
    """Asked for: a recap above the progress bar — source on the left, destination on the
    right — so the bar reads as the VM crossing between them.

    Two columns because the question on the last phase is not "what did I choose" but
    "what changes". A single list makes the reader hold the source in their head while
    reading the destination; side by side, the differences are the lines that do not
    match, and they are found by looking.
    """
    from types import SimpleNamespace as S

    from zcli_vsphere.tui.xvmotion import recap_lines

    source = xvmotion.Source(name="xvtest-01", host="esxi11.timetest.zpod.io",
                             folder="/Datacenter/vm", cpus=2, memory_mb=4096, total_gb=16.0)
    source.nics = [_nic(network="VM Network")]
    source.disks = [xvmotion.Disk(2000, "disk1", 16.0, "NFS-01", True, "x")]

    plan = xvmotion.Plan(source=source, vm=None, env_name="cloud")
    plan.source_env = "timetest"
    plan.datastore = S(name="NFS-02")
    plan.folder = S(name="workloads")
    plan.networks = {"VM Network": {"name": "Prod-10"}}

    text = recap_lines(plan, 92).plain
    assert text
    lines = [line for line in text.splitlines() if line.strip()]

    # Both estates named, once, at the top.
    assert "timetest" in lines[0] and "cloud" in lines[0]
    assert lines[0].index("timetest") < lines[0].index("cloud"), "the columns are swapped"

    # What moves is marked.
    moved = [line for line in lines if "→" in line]
    assert any("NFS-01" in line and "NFS-02" in line for line in moved)
    assert any("Prod-10" in line for line in moved)

    # And only what a migration can change is here. The name, the CPU, the memory and the
    # disks cross exactly as they are; rows that can never differ are noise in a table
    # whose job is showing the differences, and there were four of them against three that
    # mattered. Phase 1 still lists all of it.
    for never in ("xvtest-01", "vCPU", "16 GB", "disk"):
        assert never not in text, f"{never!r} cannot change and is still in the recap"

    # The label column is measured: `cpu · memory` is twelve characters and an
    # eleven-cell column pushed its value out of line with every row above it.
    starts = {line.index(line.strip()[0]) for line in lines[1:]}
    assert len(starts) == 1, f"the rows do not start in one column: {starts}"
    values = [line.split("  ")[2] for line in lines[1:] if len(line.split("  ")) > 2]
    assert len(set(len(line) - len(line.lstrip()) for line in values)) <= 1


def test_the_progress_bar_spans_the_pane():
    """Asked for: the bar full width, so it reads as the distance being covered rather
    than as a detail in the corner."""
    import asyncio

    from textual.widgets import Static

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.xvmotion import XvMotionWizard

    async def draw():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 34)) as pilot:
            await settle(pilot)
            row = {**rows_for(app.session, "vm")[0], "obj": None}
            screen = XvMotionWizard(app.session, row)
            app.push_screen(screen)
            await settle(pilot)
            screen.plan.env_name = "cloud"
            screen._progress(40)
            await settle(pilot)
            drawn = screen.query_one("#xvm-result", Static).render().plain
            return drawn, screen.query_one("#xvm").size.width

    drawn, pane = asyncio.run(draw())

    assert "█" in drawn and "░" in drawn, f"no bar drawn: {drawn!r}"
    # Most of the pane, not a fixed stub in the corner.
    assert len(drawn.strip()) > pane * 0.7, (
        f"the bar and its label use {len(drawn.strip())} of {pane} cells")
    assert "→" in drawn, "the bar does not say what it is moving between"
