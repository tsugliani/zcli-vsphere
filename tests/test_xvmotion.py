"""Cross-vCenter vMotion logic that can be checked without two vCenters.

The parts worth pinning are the ones that were wrong first time, and the one the live test
proved matters more than anything vCenter checks.
"""

from __future__ import annotations

from types import SimpleNamespace as N

import pytest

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

    env = Environment(name="cloud", host="vcsa.cloud.zpod.io", user="admin", password="x")
    text = disclosure("timetest", env, connected=True).plain

    assert "username and password" in text
    assert "vcsa.cloud.zpod.io" in text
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

    Two faults, both invisible until a human opened it. The phase keys were `→` and `←`,
    which a `VerticalScroll` binds for scrolling — so the wizard's own body swallowed them
    and the phase never changed. And the screen's phase renderer was called `_render`,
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
            for _ in range(12):
                await pilot.pause()
            # The fixture's VM rows carry no managed object, which `describe` correctly
            # calls a blocker — and a blocked VM cannot leave phase 1, which is right and
            # would make this test measure the guard instead of the walk.
            row = {**rows_for(app.session, "vm")[0], "obj": None}
            screen = XvMotionWizard(app.session, row)
            screen.plan.source.blockers.clear()
            app.push_screen(screen)
            for _ in range(10):
                await pilot.pause()
            screen.plan.source.blockers.clear()

            seen = []
            for _ in range(len(PHASES)):
                content = screen.query_one("#xvm-content", Static).render()
                seen.append((screen.phase,
                             [f.id for f in screen.query(Choice) if f.display],
                             (content.plain if hasattr(content, "plain") else "").strip()))
                await pilot.press(">")
                for _ in range(4):
                    await pilot.pause()
            end = screen.phase
            for _ in range(len(PHASES)):
                await pilot.press("<")
                for _ in range(3):
                    await pilot.pause()
            return seen, end, screen.phase

    seen, end, back = asyncio.run(walk())

    assert [phase for phase, _fields, _text in seen] == list(range(len(PHASES))), (
        f"`>` did not advance the wizard: {[p for p, _f, _t in seen]}")
    assert end == len(PHASES) - 1, "it walked past the last phase"
    assert back == 0, "`<` did not walk back to the first phase"

    # Each phase shows its own fields and nobody else's.
    fields = {phase: names for phase, names, _text in seen}
    assert fields[0] == [], "phase 1 is a description, not a form"
    assert fields[1] == ["xvm-env"], fields[1]
    assert set(fields[2]) == {"xvm-pool", "xvm-folder", "xvm-host", "xvm-datastore"}, fields[2]

    # And each says something rather than rendering blank.
    assert "IDENTITY" in seen[0][2]
    assert "environment" in seen[1][2]
    assert "press r" in seen[4][2]
