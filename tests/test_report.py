"""`env report` — the whole-environment overview, offline against the demo estate.

The report composes many reads; these pin the shape of what it produces, the rule it is
built on (a finding always carries its reason), and that the `--json` document is full and
in the API's units, so a script written against it does not have to be rewritten next
release.
"""
import io
import json

import pytest
from rich.console import Console

from zcli_vsphere import report
from zcli_vsphere.cli.report_cmds import _overview_json, _render
from zcli_vsphere.demo import DemoSession

pytestmark = pytest.mark.unit


@pytest.fixture
def overview() -> report.Overview:
    return report.overview(DemoSession(), "demo")


def test_overview_counts_the_environment(overview):
    assert overview.hosts == 3
    assert overview.clusters == 1
    assert overview.vms_on + overview.vms_off == 20
    assert overview.datastores == 6
    assert overview.datastore_usage and overview.cluster_usage


def test_every_finding_carries_its_reason(overview):
    """The rule the report exists to enforce: a line that is not nominal names the finding
    that made it so. A finding with a blank reason is exactly the useless 'warning' with no
    'why' this was built to end."""
    assert overview.findings, "the demo estate has alarms and a failed task to surface"
    assert all(finding.reason for finding in overview.findings)
    assert all(finding.subject for finding in overview.findings)


def test_attention_is_worst_first(overview):
    rank = {"critical": 0, "warning": 1, "info": 2}
    severities = [rank[f.severity] for f in overview.attention]
    assert severities == sorted(severities)


def test_json_is_full_and_in_api_units(overview):
    payload = _overview_json(overview)
    assert set(payload) >= {"env", "vcenter", "version", "counts", "attention", "usage"}
    # Counts, not colours: a script filters on these.
    assert payload["counts"]["hosts"] == 3
    # Capacity is bytes and MHz, never a GB string — the units convention.
    store = payload["usage"]["datastores"][0]
    assert isinstance(store["capacity_bytes"], int) and store["capacity_bytes"] > 10**9
    cluster = payload["usage"]["clusters"][0]
    assert isinstance(cluster["cpu_usage_mhz"], int)
    assert "consumed_memory_mb" in cluster
    # A reason is carried whole — no ellipsis a paste would keep.
    for finding in payload["attention"]:
        assert finding["reason"] and "…" not in finding["reason"]


def test_hosts_hang_under_their_cluster(overview):
    """CPU/memory load is a tree: each cluster carries its hosts, on both surfaces."""
    cluster = overview.cluster_usage[0]
    assert cluster.hosts, "the demo cluster has hosts to show below it"
    assert all(host.cpu.total and host.memory.total for host in cluster.hosts)

    payload = _overview_json(overview)["usage"]["clusters"][0]
    assert payload["hosts"] and payload["hosts"][0]["name"]
    assert "cpu_usage_mhz" in payload["hosts"][0]

    console = Console(file=io.StringIO(), width=120, force_terminal=False)
    _render(console, overview)
    out = console.file.getvalue()
    assert cluster.hosts[0].name in out
    assert "├─" in out or "└─" in out, "the hosts render as a tree under the cluster"


def test_snapshot_total_size_is_reported(overview):
    """The report carries the snapshots' total size — the debt an old snapshot is."""
    payload = _overview_json(overview)
    assert "total_bytes" in payload["snapshots"]


def test_a_snapshot_finding_names_its_size(monkeypatch):
    """An old-snapshot finding shows its size beside the age — the sizes come from a
    per-VM file-layout read, which the report pays for the VMs that carry snapshots."""
    from datetime import timedelta

    from zcli_vsphere import inventory, storage
    from zcli_vsphere.objects import human_bytes

    session = DemoSession()
    vm = inventory.rows_for(session, "vm")[0]
    snap = storage.Snapshot(name="nightly", created=storage._now() - timedelta(days=382),
                            state="poweredOff", size=48 * 1024**3)
    monkeypatch.setattr(storage, "snapshots_across", lambda s, rows: {vm["moref"]: [snap]})
    monkeypatch.setattr(storage, "snapshots", lambda obj: [snap])

    over = report.overview(session, "demo")
    finding = next(f for f in over.findings
                   if f.category == "snapshot" and f.subject == vm["name"])
    assert "382d old" in finding.reason
    assert human_bytes(48 * 1024**3) in finding.reason
    assert over.snapshots.total_bytes == 48 * 1024**3


def test_the_display_names_the_reason(overview):
    """The rendered report shows the reason beside the finding, not only its severity."""
    console = Console(file=io.StringIO(), width=120, force_terminal=False)
    _render(console, overview)
    out = console.file.getvalue()
    assert "NEEDS ATTENTION" in out
    assert "COMPUTE" in out and "STORAGE" in out
    reason = overview.attention[0].reason
    assert reason.split()[0] in out


def test_networks_are_the_busiest_portgroups(overview):
    """NETWORKS ranks portgroups by how many VMs are on them, busiest first."""
    assert overview.networks, "the demo estate has VMs on portgroups"
    counts = [net.vms for net in overview.networks]
    assert counts == sorted(counts, reverse=True)
    assert all(net.vms > 0 for net in overview.networks)
    payload = _overview_json(overview)
    assert payload["networks"] and payload["networks"][0]["vms"] >= 1


def test_an_unreachable_environment_is_a_line_not_a_crash():
    console = Console(file=io.StringIO(), width=120, force_terminal=False)
    _render(console, report.Overview(env="down", reachable=False, error="connection refused"))
    out = console.file.getvalue()
    assert "down" in out and "unreachable" in out and "connection refused" in out


def test_command_runs_against_the_demo_estate(monkeypatch):
    """`env report` end to end: the command resolves the session, gathers, and prints."""
    import typer
    from typer.testing import CliRunner

    from zcli_vsphere.cli import Ctx, main

    monkeypatch.setattr(Ctx, "session", lambda self, name=None: DemoSession())
    monkeypatch.setattr("sys.argv", ["zcli-vsphere", "env", "report"])
    wrapper = typer.Typer(add_completion=False)
    wrapper.command()(main)
    result = CliRunner().invoke(wrapper, [])
    assert result.exit_code == 0, result.output
    assert "NEEDS ATTENTION" in result.output


def test_command_json_is_a_single_object_for_one_environment(monkeypatch):
    import typer
    from typer.testing import CliRunner

    from zcli_vsphere.cli import Ctx, main

    monkeypatch.setattr(Ctx, "session", lambda self, name=None: DemoSession())
    monkeypatch.setattr("sys.argv", ["zcli-vsphere", "--json", "env", "report"])
    wrapper = typer.Typer(add_completion=False)
    wrapper.command()(main)
    result = CliRunner().invoke(wrapper, [])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert isinstance(payload, dict) and payload["counts"]["hosts"] == 3


def test_a_cluster_row_never_wraps_its_density(overview, monkeypatch):
    """Reported from a 120-column terminal: the cluster's `mem 0.5:1` sat alone on the
    next line. The three bars were sized from what was left and drawn at their six-cell
    floor when that was less, so the row ran two cells long. The bars give way — three,
    two, one, none — and the ratios the row is read for stay on it, at every width."""
    from rich.cells import cell_len

    from zcli_vsphere import render
    from zcli_vsphere.cli.report_cmds import _density

    cluster = overview.cluster_usage[0]
    density = _density(cluster).strip()
    assert density, "the demo cluster carries a density to keep on the line"

    def cluster_line(width: int) -> str:
        monkeypatch.setenv("COLUMNS", str(width))
        render._console = None
        try:
            console = Console(file=io.StringIO(), width=width, force_terminal=False)
            _render(console, overview)
        finally:
            render._console = None
        lines = console.file.getvalue().splitlines()
        return next(line.rstrip() for line in lines if f" {cluster.name} " in line)

    gauges_seen = []
    for width in (80, 90, 100, 110, 120, 128, 140, 160):
        line = cluster_line(width)
        assert cell_len(line) <= width, f"at {width}: {cell_len(line)} cells\n{line}"
        assert density in line, f"at {width}: the density wrapped or vanished\n{line}"
        gauges_seen.append(sum(label in line for label in ("cpu █", "cpu ░", "mem", "act")))
    # Wider is never fewer bars, and the widest shows all three.
    assert gauges_seen == sorted(gauges_seen), gauges_seen
    assert "act" in cluster_line(160)
