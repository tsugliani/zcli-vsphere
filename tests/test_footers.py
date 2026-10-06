"""The footer tells the truth, and the pane goes quiet while it works.

design/tui.md §zcli_panel_hints: a footer names the keys that work *now*, in one spelling,
and while a task runs it says the one busy sentence and nothing else. The audit of
2026-10-06 found the xvMotion wizard offering its phase keys through a migration and never
leaving the busy state, the mount panes closable mid-task with a static footer, the alarms
footer promising `hide acknowledged` after it had hidden them, `r` bound and unlisted on two
screens, and five spellings of the way out.
"""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

TUI = Path(__file__).resolve().parents[1] / "zcli_vsphere" / "tui"


def _footer_pairs() -> list[tuple[str, str, str]]:
    """Every `("key", "label")` pair in a `pane_hints(...)` or `KeyHints([...])` call."""
    out = []
    for path in sorted(TUI.glob("*.py")):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if "pane_hints(" in line or "KeyHints(" in line or re.match(r'\s*\("', line):
                for key, _label in re.findall(r'\("([^"]*)",\s*"([^"]*)"\)', line):
                    out.append((f"{path.name}:{number}", key, _label))
    return out


def test_footers_spell_keys_one_way():
    """`esc/q`, `q/esc`, `esc/q/←`, `n / esc` were four spellings of leaving; `enter` and
    `⏎` two of confirming; `→←` and `←→` two of the same arrows. One each: `q/esc` where
    both close (tui.md §zcli_panel_hints names it), `⏎` in a pane's footer, `enter` only in
    a screen's, `→←`, `n/esc`."""
    offenders = []
    for where, key, _label in _footer_pairs():
        if key in ("esc/q", "esc/q/←", "n / esc", "←→", "^R"):
            offenders.append(f"{where}: {key!r}")
        if key == "enter" and "pane_hints" in Path(TUI / where.split(":")[0]).read_text().splitlines()[int(where.split(":")[1]) - 1]:
            offenders.append(f"{where}: a pane footer spells enter as ⏎")
    assert not offenders, "\n".join(offenders)


def test_the_xvmotion_wizard_goes_quiet_while_it_migrates_and_comes_back():
    """The footer kept offering `→← phase / enter migrate / r check again / esc close`
    during the copy, and `_moving` was never reset, so after one migration — or one
    failure — Enter only ever said "already running"."""
    from tests.pilot import running, settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.xvmotion import PHASES, XvMotionWizard

    session = DemoSession()
    row = {**next(r for r in session.cached("vm")), "obj": None}

    async def drive() -> tuple[list, list, list, bool, int]:
        async with running(session, size=(120, 40)) as (app, pilot):
            screen = XvMotionWizard(session, row)
            app.push_screen(screen)
            await settle(pilot)
            screen.phase = len(PHASES) - 1
            idle = screen._hints()
            screen._moving = True
            busy = screen._hints()
            phase_before = screen.phase
            screen.action_forward()
            screen.action_back()
            screen.action_close()
            still_open = app.screen is screen
            # The copy finishes: back to idle, with the result line saying so.
            screen._progress(100, True)
            after = screen._hints()
            return idle, busy, after, still_open, phase_before - screen.phase

    idle, busy, after, still_open, moved = asyncio.run(drive())
    assert ("⏎", "migrate") in idle
    assert busy == [("", "migrating…")], busy
    assert still_open, "esc closed the pane mid-migration"
    assert moved == 0, "the phase keys moved the wizard mid-migration"
    assert after == idle, "the footer never came back from busy"


def test_the_mount_and_remove_panes_say_what_they_are_doing_and_do_not_close():
    from tests.pilot import running, settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.mount import MountScreen, RemoveScreen

    session = DemoSession()
    row = next(r for r in session.cached("ds") if "NFS" in r.get("name", ""))

    async def drive() -> list[tuple[str, bool]]:
        out = []
        async with running(session, size=(120, 40)) as (app, pilot):
            for cls, flag in ((MountScreen, "_mounting"), (RemoveScreen, "_removing")):
                screen = cls(session, row)
                app.push_screen(screen)
                await settle(pilot)
                body = screen.query_one(f"#{'mount' if cls is MountScreen else 'remove'}-body")
                focusable = body.can_focus
                setattr(screen, flag, True)
                screen._paint()
                hints = screen.query_one(
                    f"#{'mount' if cls is MountScreen else 'remove'}-hints").render().plain
                screen.action_close()
                out.append((hints, app.screen is screen, focusable))
                setattr(screen, flag, False)
                screen.action_close()
                await settle(pilot)
        return out

    for hints, still_open, focusable in asyncio.run(drive()):
        assert "mounting…" in hints or "removing…" in hints, hints
        assert "⏎" not in hints and "esc" not in hints, "keys offered during the task"
        assert still_open, "esc closed the pane mid-task"
        assert not focusable, "the body steals the arrows once the host list overflows"


def test_the_alarms_footer_says_what_a_will_do_next():
    from tests.pilot import running, settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.panes import AlarmScreen
    from zcli_vsphere.tui.widgets import KeyHints

    async def drive() -> tuple[str, str]:
        async with running(DemoSession(), size=(120, 40)) as (app, pilot):
            screen = AlarmScreen()
            app.push_screen(screen)
            await settle(pilot)
            before = screen.query_one("#hints", KeyHints).render().plain
            screen.action_toggle_acked()
            after = screen.query_one("#hints", KeyHints).render().plain
            return before, after

    before, after = asyncio.run(drive())
    assert "hide acknowledged" in before and "show acknowledged" in after, (before, after)


def test_the_nic_pane_offers_the_toggle_that_applies():
    from types import SimpleNamespace as N

    from tests.pilot import running, settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.nics import NicScreen

    session = DemoSession()
    row = next(r for r in session.cached("vm") if r.get("runtime.powerState") == "poweredOn")

    async def drive() -> tuple[str, str]:
        async with running(session, size=(120, 40)) as (app, pilot):
            screen = NicScreen(session, row)
            app.push_screen(screen)
            await settle(pilot)
            screen.nics = [N(label="nic0", mac="00:50:56:91:57:4f", network="VLAN42",
                             kind="dvpg", connected=True, key=4000)]
            on = screen._hints().plain
            screen.nics[0].connected = False
            off = screen._hints().plain
            return on, off

    on, off = asyncio.run(drive())
    assert "disconnect" in on and " connect" not in on.replace("disconnect", ""), on
    assert "connect" in off and "disconnect" not in off, off
    assert "r refresh" in on and "^R" not in on


def test_the_filter_pane_binds_its_way_out():
    from zcli_vsphere.tui.app import FilterScreen

    keys = {k.strip() for b in FilterScreen.BINDINGS for k in b.key.split(",")}
    assert "escape" in keys
    assert not hasattr(FilterScreen, "on_key"), "escape is a binding, not an on_key"
