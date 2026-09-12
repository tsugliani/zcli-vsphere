"""`--json` is a contract, and these are the two halves of holding it.

The payloads in `tests/__json__/` are what every read-only command prints for the estate in
this repository. They are committed, which is the point: a change to a payload arrives in a
review as a diff rather than in a pipeline as an exception.

* **stale** — regenerate and compare. A change to the output rewrites the files, so nothing
  can move without being seen.
* **breaking** — compare against the last release. A key that vanished or changed type
  fails; a value that moved does not, because the estate is re-recorded from a lab that
  moves and that is what a recording is for.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))


def test_every_recorded_payload_is_current():
    """The committed `--json` is what the tool prints today.

    Fails the way the README's pictures do — by naming the command that fixes it — because
    a stale payload is a stale claim about a contract rather than a broken one.
    """
    import json_shots

    stale = []
    for name, argv in json_shots.SHOTS:
        path = json_shots.OUT / f"{name}.json"
        assert path.exists(), (
            f"{name} has never been recorded — run: uv run python tools/json_shots.py")
        if path.read_text() != json_shots.written(name, json_shots.payload(argv)):
            stale.append(name)

    recorded = {f"{name}.json" for name, _argv in json_shots.SHOTS}
    extra = sorted(p.stem for p in json_shots.OUT.glob("*.json")
                   if p.name not in recorded)
    assert not stale, ("these payloads have changed and the recording has not: "
                       f"{stale} — run: uv run python tools/json_shots.py")
    assert not extra, f"payloads recorded for commands that are gone: {extra}"


# Changes to the payload that are *meant*, each with the release it lands in and the reason
# it was worth breaking somebody's script for. This does not relax the guard: anything not
# named here still fails, every entry has to be observed or it fails too — a list that
# outlives the change it describes is a hole — and each one belongs in the changelog's
# Breaking section on the same commit.
# Empty between releases: the five `vm-info:sections.ovf-properties.guestinfo.*` breaks
# that lived here described zbox-35 shedding those OVF properties across 0.3.11→0.3.13, and
# went stale the moment v0.3.13 became the baseline — the payload no longer breaks that way
# against it. They stay in the changelog's Breaking section as the record; the guard below
# is what re-fills this dict, one declared break at a time, the next time a key is meant to
# move.
BREAKING: dict[str, str] = {
    'cluster-info:cpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:mem': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.capacity.hosts': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.capacity.hosts_effective': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.capacity.memory_bytes': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.per-host[].cpu_usage_mhz': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.per-host[].memory_bytes': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.per-host[].memory_usage_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.utilisation.cpu.percent': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.utilisation.cpu.total_mhz': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.utilisation.cpu.used_mhz': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.utilisation.memory.active_gb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.utilisation.memory.consumed_gb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.utilisation.memory.total_gb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.virtual-machines[].cpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.virtual-machines[].ip': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:sections.virtual-machines[].power': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-info:uptime': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-list:[].cpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-list:[].mem': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'cluster-list:[].uptime': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-cluster-info:capacity': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-cluster-info:free': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-cluster-info:used': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-cluster-list:[].capacity': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-cluster-list:[].free': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-cluster-list:[].used': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-files-list:[].size': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-files-tree:[].size': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-info:capacity': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-info:free': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-info:sections.attached.hosts': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-info:used': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-list:[].capacity': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-list:[].free': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'datastore-list:[].used': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'host-info:cpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'host-info:mem': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'host-info:sections.hardware.cpu_cores': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'host-info:sections.hardware.cpu_packages': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'host-info:sections.hardware.memory_bytes': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'host-info:sections.load.cpu_usage_mhz': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'host-info:sections.load.memory_usage_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'host-info:uptime': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'host-list:[].cpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'host-list:[].mem': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'host-list:[].uptime': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'network-info:sections.virtual-machines[].cpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'network-info:sections.virtual-machines[].ip': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'network-info:sections.virtual-machines[].power': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:cpu_limit': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:mem_limit': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.cpu.demand_mhz': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.cpu.limit': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.cpu.reservation': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.cpu.reserved_mhz': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.cpu.unreserved_mhz': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.cpu.usage_mhz': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.memory.ballooned_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.memory.configured_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.memory.guest_usage_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.memory.host_usage_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.memory.limit': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.memory.reservation': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.memory.reserved_bytes': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.memory.swapped_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.memory.unreserved_bytes': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.virtual-machines[].cpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.virtual-machines[].ip': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-info:sections.virtual-machines[].power': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-list:[].cpu_limit': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'pool-list:[].mem_limit': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'snapshot-info:age_days': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'snapshot-tree:[].tree[].age_days': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vapp-info:sections.virtual-machines[].cpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vapp-info:sections.virtual-machines[].ip': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vapp-info:sections.virtual-machines[].power': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:cpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:guest': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:mem': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:pwr': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:sections.resources.cpu.cores_per_socket': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:sections.resources.cpu.usage_mhz': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:sections.resources.cpu.vcpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:sections.resources.memory.active_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:sections.resources.memory.configured_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:sections.utilisation.cpu.max_mhz': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:sections.utilisation.cpu.mhz': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:sections.utilisation.cpu.percent': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:sections.utilisation.memory.active_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:sections.utilisation.memory.consumed_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-info:sections.utilisation.memory.total_mb': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-list:[].cpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-list:[].guest': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-list:[].mem': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-list:[].pwr': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-template-list:[].cpu': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-template-list:[].guest': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-template-list:[].mem': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
    'vm-template-list:[].size': "0.3.17 — payload keys aligned to the vSphere API property and an explicit unit; see design/cli.md §zcli_json",
}


def test_every_declared_break_is_a_break_that_happened():
    """The list of deliberate breaks cannot outlive the breaks. An entry left behind after
    its release is a key that may change type again with nothing to catch it."""
    import json_drift

    drift = json_drift.compare()
    if drift.ref is None:
        pytest.skip("no release to compare against")

    observed = set(drift.removed) | set(drift.retyped)
    stale = sorted(set(BREAKING) - observed)
    assert not stale, (
        "these are declared as deliberate breaks and the payload no longer breaks that "
        f"way — drop them from BREAKING: {stale}")


def test_no_key_has_vanished_or_changed_type_since_the_last_release():
    """The half that is about *versions*, which is the half nothing else asked.

    Holds: AGENTS.md §The five release-time rules

    A renamed key, a dropped field, a number that became a string: none of those fail a
    schema test — there is no schema — and none of them fail a test that compares the CLI
    with the pane, because both surfaces change together. They fail here, against the
    payloads as they stood at the last tag.

    Skipped where there is no baseline to read: a shallow clone, or a checkout with no
    tags. `svg_drift` answers the same question the same way.

    A break that is *meant* is named in `BREAKING`, with the release and the reason, and
    written into the changelog's Breaking section on the same commit. Everything else still
    fails here, which is the point: the guard exists so that breaking the API is a decision
    somebody made rather than something that happened.
    """
    import json_drift

    drift = json_drift.compare()
    if drift.ref is None:
        pytest.skip("no release to compare against")

    removed = [key for key in drift.removed if key not in BREAKING]
    retyped = [key for key in drift.retyped if key not in BREAKING]

    assert not removed, (
        "these keys were in the last release's payload and are gone — a script reading "
        f"one of them breaks on upgrade: {removed}")
    assert not retyped, (
        "these keys changed type, which a reader does not notice until it misbehaves: "
        f"{retyped}")


def test_a_payload_carries_both_identifiers_and_machine_values():
    """What `--json` promises everywhere, checked over every recorded listing rather than
    on one command somebody remembered.

    A name is not unique in vSphere, so a payload that carries only one is a payload a
    script cannot act on twice. And the values are the machine's: `poweredOn`, not a glyph
    and not the word the table draws.
    """
    import json

    import json_shots

    from zcli_vsphere.objects import TYPES

    for name, _argv in json_shots.SHOTS:
        data = json.loads((json_shots.OUT / f"{name}.json").read_text())
        rows = data if isinstance(data, list) else [data]
        for row in rows:
            # An inventory row, which is the shape this promise is about. An alarm carries
            # a `type` too and is not one — it is an event on an object, with the object
            # named beside it — and `ls`, `related` and the trees have shapes of their own.
            if not isinstance(row, dict) or row.get("type") not in TYPES:
                continue
            assert row.get("moref"), f"{name}: a row with no moref"
            assert row.get("path"), f"{name}: a row with no path"
            for key, value in row.items():
                # `sections` is deliberately not held to this: it is the detail *page* as
                # data, and the page draws bars. Whether that is the right contract is a
                # separate argument — what matters here is that it cannot change without
                # the drift check saying so.
                if key == "sections":
                    continue
                assert "●" not in str(value) and "░" not in str(value), (
                    f"{name}.{key} carries a drawing rather than a value: {value!r}")


DRAWINGS = set("█░▁▂▃▄▅▆▇●○✓✗↑↓—│├└┤┬─╭╮╰╯…")


def _values(node, path=""):
    """Every leaf in a payload, with the path that reaches it."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _values(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _values(value, f"{path}[{index}]")
    else:
        yield path, node


def test_no_payload_carries_a_drawing_or_a_joined_column():
    """`--json` is read by a program, and a program cannot use `"used": "█░░░ 1%"`.

    The rule is older than this test — `pages.SECTION_DATA` exists precisely so a page's
    payload is built from values rather than from the rows it prints — and the switch pages
    arrived without one: `"ports": "6400   6380 free"` was two numbers in a sentence, an
    uplink section was a list of drawn lines under `lines`, and an em dash stood in for
    `null`. This walks every recorded payload rather than trusting the convention.
    """
    import json
    from pathlib import Path

    here = Path(__file__).resolve().parent / "__json__"
    offenders: list[str] = []
    for path in sorted(here.glob("*.json")):
        payload = json.loads(path.read_text())
        for where, value in _values(payload):
            if not isinstance(value, str):
                continue
            if set(value) & DRAWINGS:
                offenders.append(f"{path.stem}:{where} = {value[:40]!r}")
            elif "  " in value.strip():
                # Two spaces in a row is a column gap, which means two facts in one string.
                offenders.append(f"{path.stem}:{where} = {value[:40]!r} (joined columns)")
    assert not offenders, "payloads carrying a drawing: " + repr(offenders[:8])


def test_no_page_answers_with_the_rows_it_printed():
    """Every type with an `info` builds its payload from values.

    A type that falls through to the printed rows gets a `lines` list of drawn strings —
    which is what `datastore cluster info --json` answered with for a year, and what both
    switch pages answered with on the day they were written.
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from zcli_vsphere.cli.pages import PAGES, SECTION_DATA

    missing = sorted(set(PAGES) - set(SECTION_DATA))
    assert not missing, (
        "these pages answer --json with their printed rows — give them a builder in "
        f"pages.SECTION_DATA: {missing}")


def test_every_page_of_every_type_answers_in_values():
    """The same rule, exercised rather than asserted about a table: every page the fixture
    can draw, in JSON, with nothing drawn in it."""
    import json

    from _pytest.monkeypatch import MonkeyPatch

    from tests.clirun import demo_session, invoke
    from zcli_vsphere import inventory
    from zcli_vsphere.cli.pages import PAGES

    commands = {
        "vm": ["vm", "info"], "h": ["host", "info"], "ds": ["datastore", "info"],
        "pod": ["datastore", "cluster", "info"], "cl": ["cluster", "info"],
        "pg": ["network", "info"], "rp": ["pool", "info"], "va": ["vapp", "info"],
        "vds": ["network", "vds", "info"], "vss": ["network", "vss", "info"],
    }
    assert set(commands) == set(PAGES), "a page with no command in this sweep"

    session = demo_session()
    offenders: list[str] = []
    for tag, argv in commands.items():
        rows = inventory.rows_for(session, tag)
        if not rows:
            continue
        patch = MonkeyPatch()
        result, out = invoke(patch, ["--json", *argv, rows[0]["path"]], session=session)
        patch.undo()
        assert result.exit_code == 0, f"{argv} exited {result.exit_code}: {out[-300:]}"
        payload = json.loads(out)
        for where, value in _values(payload.get("sections", {})):
            if isinstance(value, str) and (set(value) & DRAWINGS or "  " in value.strip()):
                offenders.append(f"{tag}:{where} = {value[:40]!r}")
            if where.endswith("lines") or ".lines[" in where:
                offenders.append(f"{tag}:{where} is a drawn line")
    assert not offenders, "pages answering with drawings: " + repr(offenders[:8])


def test_no_payload_carries_a_display_unit_or_a_bare_metric():
    """The units convention, enforced so it cannot drift back (design/cli.md §zcli_json).

    A payload is source-true and self-describing: no `_gb` — GB is the display's, the
    payload is bytes — and no bare, unit-less metric a reader has to guess at. `capacity`
    became `capacity_bytes`, `used` became `used_percent`, `cpu` became `num_cpu`. The
    display side (never a raw byte count on a terminal) is held by the snapshot and CLI-shot
    captures and `test_no_info_section_carries_a_drawing`.
    """
    import json

    import json_shots

    # Numeric metrics that must carry a unit or the source's own name — bare, they are the
    # ambiguity this convention removed. Booleans and container objects are not metrics.
    bare = {"capacity", "free", "used", "cpu", "mem", "memory", "uptime", "size",
            "active", "consumed", "reserved", "limit", "reservation"}
    offences: list[str] = []

    def walk(node, name, path=""):
        if isinstance(node, dict):
            for key, value in node.items():
                if key.endswith("_gb"):
                    offences.append(f"{name}:{path}{key} — GB is the display's, the payload is bytes")
                if (key in bare and isinstance(value, (int, float))
                        and not isinstance(value, bool)):
                    offences.append(f"{name}:{path}{key} — a unit-less metric a reader must guess at")
                walk(value, name, f"{path}{key}.")
        elif isinstance(node, list):
            for item in node:
                walk(item, name, path)

    for shot, _argv in json_shots.SHOTS:
        walk(json.loads((json_shots.OUT / f"{shot}.json").read_text()), shot)
    assert not offences, "payloads breaking the units convention:\n  " + "\n  ".join(offences)
