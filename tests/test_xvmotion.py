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
