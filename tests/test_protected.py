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
