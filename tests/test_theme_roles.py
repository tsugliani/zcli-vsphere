"""A thing is drawn in its role, not in a hue picked where it is drawn.

`theme.py` has a semantic role for every kind of value this app repeats — an environment,
a moref, a VLAN, an age, an available update — so that its colour is decided once and both
surfaces read it. The audit of 2026-10-06 found the roles declared and the call sites still
spelling hues: the update arrow green in four places after `UPDATE` was chosen orange, a
disconnected NIC in three colours, `●` meaning *default* on the command line and *connected*
in the TUI, the moref on every CLI page in plain ink. Each is asserted here against the role,
and a source sweep keeps the patterns that drifted from coming back.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[1] / "zcli_vsphere"


def _sources() -> dict[str, str]:
    return {str(path.relative_to(ROOT)): path.read_text() for path in ROOT.rglob("*.py")}


def test_the_update_arrow_wears_the_update_role_everywhere():
    """`theme.UPDATE` was chosen 2026-08-27 "against green, which is what `host list` and
    the env pane drew" — and both still drew it, with the host page, `lifecycle` and the
    releases pane beside them."""
    from types import SimpleNamespace as N

    from zcli_vsphere import lifecycle, objects, theme

    row = {"config.product.version": "8.0.3", "moref": "host-1"}
    orig = lifecycle.for_host  # the hook the column reads through
    try:
        lifecycle.for_host = lambda feed, r: N(name="8.0.3b")
        assert objects.host_version_style(row) == theme.UPDATE
        lifecycle.for_host = lambda feed, r: None
        assert objects.host_version_style(row) == theme.INK
    finally:
        lifecycle.for_host = orig

    # The sweep: a line that draws the arrow names the role, never a hue.
    offenders = []
    for name, source in _sources().items():
        for number, line in enumerate(source.splitlines(), 1):
            if "theme.UP}" in line or "theme.UP " in line:
                window = "\n".join(source.splitlines()[number - 1:number + 1])
                if re.search(r"theme\.(GREEN|CYAN|ORANGE)\b|style=\"(ok|info)\"", window):
                    offenders.append(f"{name}:{number}")
    assert not offenders, f"the update arrow drawn in a hue: {offenders}"


def test_identifiers_wear_moref_on_both_surfaces():
    from zcli_vsphere import theme
    from zcli_vsphere.cli.pages import _identity
    from zcli_vsphere.tui.detail import _copy_style

    _label, moref = _identity({"path": "/dc/vm/x", "moref": "vm-12"})[1]
    assert moref.style == theme.MOREF
    assert _copy_style("moref", "vm-12").style == theme.MOREF
    assert _copy_style("uuid", "4216").style == theme.MOREF
    assert _copy_style("pid", "612").style == theme.MOREF
    assert _copy_style("ip address", "10.0.0.1").style == theme.IP
    # Letters are not words: `description` is not an IP.
    assert _copy_style("description", "ships tonight").style == theme.INK


def test_a_disconnected_nic_is_one_colour_on_every_surface():
    """Orange in `vm info`, grey in `vm net list`, red in the TUI: three answers to one
    fact a reader scans for. The state word decides, through `theme.state_colour`."""
    from zcli_vsphere import theme

    sources = _sources()
    for name in ("cli/ops_cmds.py", "pageview.py", "tui/blocks.py"):
        source = sources[name]
        for number, line in enumerate(source.splitlines(), 1):
            if '"disconnected"' in line and "style" in line:
                assert "state_colour" in line or "state_colour" in source.splitlines()[number], \
                    f"{name}:{number} picks its own colour for a NIC state"
    assert "_vm_nic_rows" not in sources["cli/pages.py"], \
        "the dead copy of the NIC rows is back — the page draws them through pageview"
    assert theme.state_colour("disconnected") == theme.BAD


def test_env_list_marks_the_default_the_way_the_tui_does_and_ages_its_last_ok():
    """`●` meant *default* on the command line and *connected* in the TUI's pane; the
    first screen a new user sees disagreed with the TUI about what the dot means. And
    "last ok" was green — an age is context, not a verdict."""
    import inspect

    from zcli_vsphere.cli import env_cmds
    from zcli_vsphere.tui import envs

    cli = inspect.getsource(env_cmds.env_list)
    assert "theme.CURSOR" in cli and 'f"{theme.ON} "' not in cli
    assert "theme.AGE" in cli and 'style="ok" if env.last_ok' not in cli
    assert "theme.ENV" in cli and '"accent"' not in cli
    tui = inspect.getsource(envs)
    assert "theme.CURSOR}" in tui and "theme.AGE" in tui


def test_environments_and_ages_are_named_by_role_not_by_hue():
    """Same hue today, so invisible — until `ENV` or `AGE` changes and twenty sites stay
    where they were. A line that draws an environment name or an age names the role."""
    offenders = []
    env_words = re.compile(r"\b(_env|env\.name|over\.env|env_name|dst_env\.name|\.env\b)")
    age_words = re.compile(r"\b(_ago\(|last_ok|\.created|\.time\b|alarm\.time|entry\.time|"
                           r"_when\(|_clock|%Y-%m-%d|%H:%M)")
    for name, source in _sources().items():
        if name.startswith("theme") or name.startswith("demo"):
            continue
        for number, line in enumerate(source.splitlines(), 1):
            if env_words.search(line) and re.search(r'style="accent"|style=f?"bold accent"|'
                                                      r'theme\.AMBER\b', line):
                offenders.append(f"{name}:{number} env in a hue")
            if age_words.search(line) and re.search(r'style="muted"|style=theme\.MUTED\)', line) \
                    and "theme.AGE" not in line:
                offenders.append(f"{name}:{number} age in a hue")
    assert not offenders, "\n".join(offenders)


def test_vlans_go_through_the_one_function_that_knows_the_shades():
    """A trunk is blue, `mixed` is orange, an id is `theme.VLAN`: `objects.pg_vlan_style`
    decides, and a site that writes `theme.VLAN` flat shows a trunk in violet."""
    from zcli_vsphere import objects, theme

    assert objects.pg_vlan_style({"_vlan": "42"}) == theme.VLAN
    assert objects.pg_vlan_style({"_vlan": "pvlan 10"}) == theme.VLAN
    assert objects.pg_vlan_style({"_vlan": "0-4094"}) == theme.BLUE
    assert objects.pg_vlan_style({"_vlan": "mixed"}) == theme.ORANGE
    assert objects.pg_vlan_style({"_vlan": "0"}) == theme.MUTED

    offenders = []
    for name, source in _sources().items():
        if name in ("theme.py", "objects.py"):
            continue
        for number, line in enumerate(source.splitlines(), 1):
            # A portgroup row (`_vlan`) can be a trunk or `mixed`; a VMkernel port's VLAN
            # (`vmk.vlan`) is always a plain id, and the flat role is right there.
            if (re.search(r"theme\.VLAN\b", line) and "pg_vlan_style" not in line
                    and "_vlan" in line):
                offenders.append(f"{name}:{number}")
            if re.search(r"theme\.VIOLET\b", line) and "vlan" in line.lower():
                offenders.append(f"{name}:{number} violet for a vlan")
    assert not offenders, f"a VLAN coloured without pg_vlan_style: {offenders}"


def test_one_snapshot_age_ramp_and_one_task_state_table():
    from zcli_vsphere import theme

    assert theme.snapshot_age_colour(3) == theme.MUTED
    assert theme.snapshot_age_colour(8) == theme.WARNING
    assert theme.snapshot_age_colour(91) == theme.BAD
    sources = _sources()
    for name in ("cli/snapshot_cmds.py", "pageview.py", "cli/report_cmds.py"):
        for number, line in enumerate(sources[name].splitlines(), 1):
            if re.search(r"age_days\s*>\s*(7|90)\b", line) and "snapshot_age_colour" not in line:
                raise AssertionError(f"{name}:{number} has its own snapshot-age ramp")
    # Running is `TASK_RUNNING` wherever a task is drawn, not a cyan picked in the pane.
    panes = sources["tui/panes.py"]
    assert "theme.TASK_RUNNING" in panes
    for number, line in enumerate(panes.splitlines(), 1):
        assert not ("theme.CYAN" in line and "running" in line.lower()), \
            f"tui/panes.py:{number} draws a running task in cyan"


def test_a_single_choice_is_a_round_box_and_a_tick_is_a_result():
    """`(o)` is one-of-many, `[x]` is a boolean, `✓` is *this happened and it went well*
    (design/README.md §Glyphs). The option picker marked a pick with a tick; `env config
    show` drew a boolean as a power dot; the services pane ticked a running service."""
    sources = _sources()
    search = sources["tui/search.py"]
    assert 'out.append("(", style=theme.MUTED)' in search and "theme.OK} " not in search
    assert 'f"[{theme.CHECK}] on"' in sources["cli/env_cmds.py"]
    assert "theme.ON if svc.running" in sources["tui/services.py"]


def test_the_palette_draws_results_in_ink_and_cells_in_their_columns_colour():
    """Ctrl+K drew every row but the cursor's in muted, and every preview cell muted, so a
    list of hits read as a list of disabled entries and a datastore at 94% looked like one
    at 4%. Muted is for a value that is present but secondary; a result is the thing the
    pane is for, and a cell wears its column's colour as it does in every list view."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import theme
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import PaletteScreen, ZcliApp

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            await pilot.press("ctrl+k", *"zbox")
            await settle(pilot)
            screen = app.screen
            assert isinstance(screen, PaletteScreen)
            text = screen.query_one("#results").render()
            return text, list(screen._flat)

    text, rows = asyncio.run(drive())

    def rgb(hex_colour: str) -> str:
        # Textual re-spells a hex as `rgb(r,g,b)` on the way to the screen.
        r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
        return f"rgb({r},{g},{b})"

    plain = text.plain
    muted_names = []
    for row in rows:
        name = row.get("name", "")
        start = plain.find(name)
        assert start >= 0, f"{name} is not drawn"
        styles = {str(span.style) for span in text.spans if span.start <= start < span.end}
        if any(rgb(theme.MUTED) in style for style in styles):
            muted_names.append(name)
    assert not muted_names, f"results drawn in muted: {muted_names}"
    # And a power word carries the state colour rather than the muted of the row.
    colours = {str(span.style) for span in text.spans}
    assert any(rgb(theme.GOOD) in style for style in colours), \
        f"no preview cell carries a state colour: {sorted(colours)}"


def test_the_palette_shows_a_datastore_fullness_bar_sized_to_the_pane():
    """Asked after the colours landed: *why do hosts have a visualization but not
    datastores? and is it fixed, because it seems to not autosize?* Datastores fell to the
    default preview — TYPE, CAPACITY, FREE — and the hosts' bars came along only because
    theirs sit in those three; the bar was eleven cells on every terminal."""
    import asyncio

    from textual.widgets import Static

    from tests.pilot import settle
    from zcli_vsphere import objects, theme
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import PALETTE_BAR, ZcliApp

    assert "USED" in objects.TYPES["ds"].palette_preview

    async def bars_at(width: int) -> tuple[str, int]:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(width, 30)) as pilot:
            await pilot.press("ctrl+k", *"ds:")
            await settle(pilot)
            return app.screen.query_one("#results", Static).render().plain, objects.bar_cells()

    narrow, narrow_cells = asyncio.run(bars_at(100))
    wide, wide_cells = asyncio.run(bars_at(220))
    assert theme.BAR_FULL in narrow or theme.BAR_EMPTY in narrow, "no datastore bar drawn"
    assert PALETTE_BAR <= narrow_cells < wide_cells <= theme.BAR_MAX, (narrow_cells, wide_cells)
