"""`cluster vsphere-ha` — the settle logic, the guard, and the four commands on the demo.

The live tier flips HA on a real cluster (tests/test_live_cli.py runs `info`; the mutations
are proven by hand — see the coverage ledger). This tier holds the parts that do not need a
vCenter: what "settled" means, how a host's cell reads, and that the guard and the no-op
answers fire before anything is asked of the cluster.
"""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.unit

CLUSTER = "mgmt-domain-cl01"


def _host(state, *, connected=True, maintenance=False):
    from zcli_vsphere.cli.ha_cmds import _Host

    return _Host(moref="host-1", name="esxi", state=state,
                 connected=connected, maintenance=maintenance)


def test_enabling_is_settled_only_after_the_election_names_a_master():
    from zcli_vsphere.cli.ha_cmds import _settled

    assert not _settled([_host("election"), _host("election")], enabled=True)
    # A master and the rest reporting to it is the settled shape.
    assert _settled([_host("master"), _host("connectedToMaster")], enabled=True)
    # Every host a slave with no master among them is not settled — nobody won yet.
    assert not _settled([_host("connectedToMaster"), _host("connectedToMaster")], enabled=True)


def test_disabling_is_settled_only_once_no_host_still_runs_an_agent():
    from zcli_vsphere.cli.ha_cmds import _settled

    assert not _settled([_host("master"), _host("connectedToMaster")], enabled=False)
    assert not _settled([_host("election")], enabled=False)
    assert _settled([_host(""), _host("uninitialized")], enabled=False)


def test_a_host_in_maintenance_or_disconnected_is_not_waited_on():
    from zcli_vsphere.cli.ha_cmds import _settled

    # One master, one host parked in maintenance: settled, because HA is not its to configure.
    assert _settled([_host("master"), _host("uninitialized", maintenance=True)], enabled=True)
    # A cluster whose hosts are all disconnected has nothing to wait for.
    assert _settled([_host("", connected=False)], enabled=True)


def test_the_host_cell_names_the_role_when_settled_and_spins_while_it_works():
    from zcli_vsphere.cli.ha_cmds import _host_cell

    primary = _host_cell(_host("master"), enabled=True, settled=True, t=0)
    assert "* primary" in primary.plain
    secondary = _host_cell(_host("connectedToMaster"), enabled=True, settled=True, t=0)
    assert "- secondary" in secondary.plain
    working = _host_cell(_host("election"), enabled=True, settled=False, t=0)
    assert "electing" in working.plain
    # Disabled and settled: a dash, not a role, because there is no election to report.
    off = _host_cell(_host(""), enabled=False, settled=True, t=0)
    assert "primary" not in off.plain and "secondary" not in off.plain


def test_disabling_and_resetting_a_cluster_are_the_impacting_verbs():
    from zcli_vsphere import ops

    assert ops.IMPACTING["cluster"] == ("vsphere-ha disable", "vsphere-ha reset")


def test_the_live_table_is_the_cluster_listing_with_only_ha_live():
    """Consistency: the reset/enable/disable table draws through the cluster listing's own
    columns, so the layout is the listing's — only the HA cell is swapped for a live one."""
    from zcli_vsphere import objects
    from zcli_vsphere.cli.ha_cmds import _LIVE_SPEC

    assert [c.header for c in _LIVE_SPEC.columns] == [c.header for c in objects.CLUSTER.columns]
    for live, base in zip(_LIVE_SPEC.columns, objects.CLUSTER.columns, strict=True):
        if live.header == "HA":
            assert live.get is not base.get, "the HA cell is the live one"
        else:
            assert live.get is base.get and live.style is base.style, f"{live.header} untouched"


def test_the_live_ha_cell_overrides_or_falls_back_and_never_breathes():
    from zcli_vsphere.cli.ha_cmds import _HA_WIDTH, _live_ha_style, _live_ha_text

    spinning = {"tag": "cl", "_ha": ("⠼ enabling", "warn")}
    assert "enabling" in _live_ha_text(spinning) and _live_ha_style(spinning) == "warn"
    # Padded to the HA column's own width, so it does not shove EVC/VMS about as the word
    # changes; every cell is the same width the listing measures.
    assert len(_live_ha_text(spinning)) == _HA_WIDTH
    # No override → the normal cluster cell answers off the row.
    off = {"tag": "cl", "configuration.dasConfig.enabled": False, "_ha": None}
    assert "off" in _live_ha_text(off)


def test_advanced_options_read_the_das_keys_and_format_their_values():
    """The `das.*` advanced options are read off `dasConfig.option`, sorted, and booleans
    printed as words — the knobs an admin sets by hand and nothing else here surfaces."""
    from types import SimpleNamespace

    from zcli_vsphere.cli.ha_cmds import _ha_options, _opt_str

    cluster = SimpleNamespace(configurationEx=SimpleNamespace(dasConfig=SimpleNamespace(
        option=[SimpleNamespace(key="das.isolationaddress0", value="10.0.0.1"),
                SimpleNamespace(key="das.usedefaultisolationaddress", value=False)])))
    assert _ha_options(cluster) == [("das.isolationaddress0", "10.0.0.1"),
                                    ("das.usedefaultisolationaddress", False)]
    assert _opt_str(True) == "true" and _opt_str(False) == "false"
    assert _opt_str("10.0.0.1") == "10.0.0.1"
    # No options, or no dasConfig, is an empty list rather than a crash.
    assert _ha_options(SimpleNamespace(configurationEx=None)) == []


def test_heartbeat_datastores_read_the_runtime_selection_and_degrade_to_none(monkeypatch):
    """HA picks the heartbeat datastores automatically, so the runtime call — not the empty
    manual list — is what answers *which*; a cluster that will not report them (HA off, the
    fixture) degrades to none rather than raising."""
    from types import SimpleNamespace

    from zcli_vsphere import inventory
    from zcli_vsphere.cli.ha_cmds import _heartbeat_datastores

    rows = [{"moref": "ds-1", "name": "NFS-02"}, {"moref": "ds-2", "name": "NFS-04"}]
    monkeypatch.setattr(inventory, "rows_for",
                        lambda _session, tag: rows if tag == "ds" else [])

    def entry(moref, hosts):
        return SimpleNamespace(datastore=SimpleNamespace(_moId=moref), hosts=hosts)

    reporting = SimpleNamespace(RetrieveDasAdvancedRuntimeInfo=lambda: SimpleNamespace(
        heartbeatDatastoreInfo=[entry("ds-2", [1, 2, 3]), entry("ds-1", [1, 2, 3])]))
    assert _heartbeat_datastores(object(), reporting) == [("NFS-02", 3), ("NFS-04", 3)]

    def _boom():
        raise RuntimeError("HA is off; nothing to report")

    silent = SimpleNamespace(RetrieveDasAdvancedRuntimeInfo=_boom)
    assert _heartbeat_datastores(object(), silent) == []


def test_info_reports_the_switch_and_each_hosts_role(monkeypatch):
    from tests.clirun import demo_session, invoke

    result, out = invoke(monkeypatch, ["--json", "cluster", "vsphere-ha", "info", CLUSTER],
                         session=demo_session())
    assert result.exit_code == 0, out
    doc = json.loads(out)
    assert isinstance(doc["enabled"], bool)
    assert doc["hosts"] and all("role" in host for host in doc["hosts"])


def test_enabling_a_cluster_that_already_has_ha_changes_nothing(monkeypatch):
    from tests.clirun import demo_session, forbid_mutation, invoke

    forbid_mutation(monkeypatch)  # any reconfigure would trip the trap
    result, out = invoke(monkeypatch, ["cluster", "vsphere-ha", "enable", CLUSTER],
                         session=demo_session())
    assert result.exit_code == 0
    assert "already on" in out


def test_disable_refuses_a_protected_cluster_before_it_asks(monkeypatch):
    from tests.clirun import demo_session, forbid_mutation, invoke
    from zcli_vsphere import config, inventory, ops

    forbid_mutation(monkeypatch)
    session = demo_session()
    moref = inventory.resolve_one(session, CLUSTER, "cl")["moref"]
    entry = config.ProtectedEntry(moref=moref, type="cluster", name=CLUSTER)
    try:
        ops.set_declared({moref: entry})
        result, _out = invoke(monkeypatch, ["cluster", "vsphere-ha", "disable", CLUSTER],
                              session=session)
        # Refused with exit 2 before any reconfigure (the shield panel goes to stderr); had
        # it slipped through, `forbid_mutation` would have raised rather than returning 2.
        assert result.exit_code == 2
    finally:
        ops.set_declared({})


def test_the_disable_warning_names_the_vsan_dependency():
    """vSAN — OSA or ESA — relies on HA to restart a failed host's VMs, so disabling HA on a
    vSAN cluster earns a sharper warning than on a plain one; both say what is lost."""
    from types import SimpleNamespace

    from zcli_vsphere.cli.ha_cmds import _impact, _is_vsan

    def _cluster(vsan_on):
        return SimpleNamespace(configurationEx=SimpleNamespace(
            vsanConfigInfo=SimpleNamespace(enabled=vsan_on)))

    assert _is_vsan(_cluster(True)) and not _is_vsan(_cluster(False))
    vsan = _impact(_cluster(True))
    plain = _impact(_cluster(False))
    assert "failover protection" in vsan and "vSAN" in vsan
    assert "failover protection" in plain and "vSAN" not in plain


def test_disable_states_the_impact_before_it_asks(monkeypatch):
    from tests.clirun import demo_session, forbid_mutation, invoke

    forbid_mutation(monkeypatch)
    result, out = invoke(monkeypatch, ["cluster", "vsphere-ha", "disable", CLUSTER],
                         session=demo_session(), answers=[False])
    # Declined at the prompt — and the consequence was on screen before the question.
    assert "failover protection" in out
    assert result.exit_code != 0


def test_reset_of_a_disabled_cluster_says_there_is_nothing_to_reset(monkeypatch):
    """Reset re-runs configuration on a cluster that has HA; with HA off there is nothing to
    reset, and the tool says so rather than quietly turning it on."""
    from tests.clirun import demo_session, forbid_mutation, invoke
    from zcli_vsphere import ops

    forbid_mutation(monkeypatch)
    monkeypatch.setattr(ops, "cluster_ha_enabled", lambda _cluster: False)
    result, _out = invoke(monkeypatch, ["cluster", "vsphere-ha", "reset", CLUSTER],
                          session=demo_session())
    # A usage error (exit 2), not a mutation: `forbid_mutation` would have raised otherwise.
    assert result.exit_code == 2
