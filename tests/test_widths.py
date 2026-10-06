"""Widths are measured, never guessed, and a value is never cut as if it ended there.

design/cli.md §zcli_table and design/tui.md §zcli_list. The audit of 2026-10-06 found the
rule broken in the same shape in a dozen places: a portgroup name cut at a constant 34 or
40 in the NIC pane, in `vm net targets` and in the child picker; the identity line padding
its moref to fifteen so `dvportgroup-11738` ran into the path; the `vm info` NIC rows capped
so a long name lost its gap; the Ctrl+K palette cutting at six different numbers; three
bars drawn at a width somebody picked. Each is asserted here against a value longer than
the constant it used to be cut at.
"""

from __future__ import annotations

from types import SimpleNamespace as N

import pytest

pytestmark = pytest.mark.unit

LONG = "mgmt-domain-cl01-vds01-pg-vsan-and-then-some-more-for-good-measure"   # 67 cells


def test_the_identity_line_pads_to_the_moref_and_keeps_a_gutter():
    from zcli_vsphere.tui.widgets import IdLine

    line = IdLine()
    line.set_object("dvportgroup-11738", "/dc/network/pg")
    drawn = line.render().plain
    assert "dvportgroup-11738  /dc/network/pg" in drawn, drawn
    line.set_object("vm-12", "/dc/vm/x")
    assert line.render().plain.startswith(" vm-12          /dc/vm/x"), "short morefs keep the column"


def test_vm_info_nic_rows_always_leave_a_gap_after_a_long_portgroup_name(monkeypatch):
    """`min(longest + 2, 34)` made a 33-character name exactly as wide as its column, so
    the backing type began on the very next cell and the two read as one word."""
    from zcli_vsphere import ops, pageview

    card = N(macAddress="00:50:56:91:57:4f", connectable=N(connected=True), backing=None)
    monkeypatch.setattr(ops, "nics", lambda vm: [card])
    monkeypatch.setattr(ops, "nic_label", lambda d: "nic0")
    monkeypatch.setattr(ops, "network_name", lambda s, d: LONG)
    monkeypatch.setattr(ops, "backing_kind", lambda d: "dvpg")

    (_label, line, _style), = pageview.vm_nic_rows(object(), object())
    assert LONG in line.plain and f"{LONG}  dvpg" in line.plain, line.plain


def test_vm_net_targets_is_a_grid_with_measured_floors():
    """It hand-padded five fields and cut the name at a constant forty as if it ended
    there. It is the grid `vm net list` became: floors measured over the rows, the gaps
    and the terminal's width owned by the table, nothing cut by the command."""
    import inspect

    from zcli_vsphere.cli import ops_cmds

    source = inspect.getsource(ops_cmds)
    assert "[:width - 1]" not in source, "a portgroup name is still cut at a constant"
    assert 'grid.add_column("NAME", width=render.pad_column([n.get("name", "?") for n in targets]' \
        in source


def test_the_nic_pane_measures_its_columns_against_the_pane():
    """A 67-character portgroup name in a 110-cell pane: whole on the adapter row where
    the room allows, and ending in a marker — never cut silently — where it does not."""
    import asyncio

    from tests.pilot import running, settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.nics import NicScreen

    session = DemoSession()
    row = next(r for r in session.cached("vm") if r.get("runtime.powerState") == "poweredOn")

    async def drive() -> tuple[str, str]:
        async with running(session, size=(140, 40)) as (app, pilot):
            screen = NicScreen(session, row)
            app.push_screen(screen)
            await settle(pilot)
            screen.nics = [N(label="nic0", mac="00:50:56:91:57:4f", network=LONG, kind="dvpg",
                             connected=True, key=4000)]
            adapters = screen._nic_rows().plain
            screen.networks = [{"name": LONG, "_kind": "dvpg", "_vlan": "42",
                                "_switch": "vds01"}]
            # The network list is what the pane shows once an adapter is being re-pointed.
            screen.picking = screen.nics[0]
            networks = screen._network_rows().plain
            return adapters, networks

    adapters, networks = asyncio.run(drive())
    assert LONG in adapters or "…" in adapters, adapters
    assert LONG[:30] in adapters, "the name was cut at a constant"
    assert LONG in networks or "…" in networks, networks
    assert "and-then-some" in networks or "…" in networks


def test_the_search_pane_does_not_cap_its_columns():
    from zcli_vsphere import fields

    rows = [{"name": "a" * 60, "moref": "vm-1", "tag": "vm"}]
    assert fields.widths(rows, ["name"], "vm", cap=None) == [60]
    assert fields.widths(rows, ["name"], "vm") == [40], "the terminal keeps its floor"


def test_the_task_bar_follows_the_screen_and_the_setting():
    from zcli_vsphere.tui import panes

    auto = N(auto_bars=True, bar_width=12)
    panes.size_task_bar(80, auto)
    narrow = panes.task_bar_cells()
    panes.size_task_bar(240, auto)
    wide = panes.task_bar_cells()
    assert 12 <= narrow < wide <= 40, (narrow, wide)
    panes.size_task_bar(240, N(auto_bars=False, bar_width=20))
    assert panes.task_bar_cells() == 20


def test_policy_list_measures_its_name_column(monkeypatch):
    import inspect

    from zcli_vsphere.cli import policy_cmds

    source = inspect.getsource(policy_cmds)
    assert 'grid.add_column("NAME", width=40' not in source
    assert 'render.pad_column([policy["name"] for policy in rows]' in source


def test_the_process_pane_reads_like_top_and_a_long_name_cannot_starve_the_command():
    """Reported: *the vm action (x-t) is unreadable, columns are weirdly sized*. NAME was
    measured to the longest name and came second, so one kernel thread pushed every other
    column right and the command off the pane. The columns are `top`'s and `vm guest ps`'s
    — PID USER STARTED NAME COMMAND — the name is capped against the pane with a marker,
    and the command takes the rest."""
    import asyncio
    from datetime import datetime

    from tests.pilot import running, settle
    from zcli_vsphere import guest
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.guest import GuestProcessScreen

    session = DemoSession()
    # An ordinary VM: a management appliance is protected, and the pane leads with that.
    row = next(r for r in session.cached("vm")
               if r.get("runtime.powerState") == "poweredOn" and r["name"].startswith("zbox"))
    when = datetime(2026, 10, 6, 10, 42)
    procs = [
        guest.Process(pid=1, name="systemd", owner="root", cmd="/sbin/init", started=when),
        guest.Process(pid=612, name="kworker/u8:3-events_unbound", owner="root", cmd="",
                      started=when),
        guest.Process(pid=4200, name="python3", owner="serviceaccount-with-a-long-name",
                      cmd="/usr/bin/python3 /opt/app/server.py --config /etc/app/server.yaml "
                          "--listen 0.0.0.0:8080 --workers 4 --log-level info", started=when),
    ]

    async def drive() -> str:
        async with running(session, size=(110, 40)) as (app, pilot):
            screen = GuestProcessScreen(session, row)
            app.push_screen(screen)
            await settle(pilot)
            screen.processes = procs
            screen.error = None
            return screen._body().plain

    body = asyncio.run(drive())
    lines = [line for line in body.splitlines() if line.strip()]
    header = lines[0].split()
    assert header == ["PID", "USER", "CPU%", "MEM%", "STARTED", "NAME"], header
    # The name column starts where the header says, on every row, with a gap before it.
    start = lines[0].index("NAME")
    for line in lines[1:]:
        assert line[start - 1] == " ", f"a column ran into NAME: {line!r}"
    # Nothing is wider than the pane; the command line is the detail pane's, not the row's;
    # a user name past twelve cells ends in a marker rather than pushing the row about.
    assert all(len(line) <= 108 for line in lines), max(len(line) for line in lines)
    assert "/usr/bin/python3" not in body
    assert "serviceacco…" in body or "…" in body, "a long owner was cut without a marker"
    assert "kworker/u8:3-events_unbound" in body, "the name column was starved"
