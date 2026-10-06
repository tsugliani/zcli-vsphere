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
    both close, `⏎` in a pane's footer, `enter` only in a screen's, `→←`, `n/esc`."""
    offenders = []
    for where, key, _label in _footer_pairs():
        if key in ("esc/q", "esc/q/←", "n / esc", "←→", "^R"):
            offenders.append(f"{where}: {key!r}")
        if key == "enter" and "pane_hints" in Path(TUI / where.split(":")[0]).read_text().splitlines()[int(where.split(":")[1]) - 1]:
            offenders.append(f"{where}: a pane footer spells enter as ⏎")
    assert not offenders, "\n".join(offenders)


def test_a_pane_says_q_esc_exactly_when_both_keys_close_it():
    """Derived from the panes themselves: every one the registry can build is opened, and
    its footer must say `q/esc` when the pane binds `q` beside `escape` and no field has
    focus — and must not when only `esc` leaves it, or when a field is focused and `q` is
    a letter typed rather than a key pressed. Twenty panes bound both and said `esc`."""
    from textual.widgets import Input, TextArea

    from tests import panes
    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def drive() -> list[str]:
        wrong = []
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            for name, build in sorted(panes.FACTORIES.items()):
                if build is None:
                    continue
                screen = build(app)
                app.push_screen(screen)
                await settle(pilot)
                hints = " ".join(h.render().plain for h in screen.query(".pane-hints"))
                keys = {k.strip() for b in type(screen).BINDINGS
                        for k in str(getattr(b, "key", b)).split(",")}
                typing = isinstance(app.focused, (Input, TextArea))
                busy = "…" in hints and "esc" not in hints
                both = "q" in keys and "escape" in keys and not typing
                if both and not busy and "q/esc" not in hints:
                    wrong.append(f"{name} binds q and escape, nothing is typing, footer: {hints!r}")
                if (not both) and "q/esc" in hints:
                    wrong.append(f"{name} says q/esc but q does not close it here: {hints!r}")
                app.pop_screen()
                await settle(pilot)
        return wrong

    wrong = asyncio.run(drive())
    assert not wrong, "\n".join(wrong)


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


def test_the_process_pane_pages_opens_on_one_enter_and_follows_its_cursor():
    """Reported, three at once: *page up/down don't work — Linux has many processes; Enter
    needs two presses, the first only selects; the indicator walks off the bottom of the
    list and scrolling does not follow it.* The last was true of every hand-drawn chooser,
    so the follow is one helper (`keep_cursor_in_view`) and the NIC, mount and storage
    vMotion panes call it too."""
    from datetime import datetime

    from tests.pilot import settle
    from zcli_vsphere import guest
    from zcli_vsphere.demo import GUEST_PASSWORD, GUEST_USER, DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.guest import GuestProcessDetail, GuestProcessScreen

    session = DemoSession()
    when = datetime(2026, 10, 6, 10, 0)
    many = [guest.Process(pid=100 + i, name=f"worker-{i:03}", owner="root", cmd=f"/bin/w {i}",
                          started=when, cpu_percent=float(i % 7), mem_percent=0.1)
            for i in range(80)]

    async def drive() -> dict:
        app = ZcliApp(session)
        async with app.run_test(size=(120, 30)) as pilot:
            row = next(r for r in app.session.cached("vm") if r["name"] == "zbox-35")
            screen = GuestProcessScreen(app.session, row,
                                        auth=guest.Credentials(GUEST_USER, GUEST_PASSWORD),
                                        source=lambda s, v, a: list(many))
            app.push_screen(screen)
            await settle(pilot)
            out = {}
            # One Enter from the filter opens the row under the cursor.
            await pilot.press("enter")
            await settle(pilot)
            out["after_one_enter"] = type(app.screen).__name__
            app.pop_screen()
            await settle(pilot)
            # A page moves by a screenful, not a row.
            before = screen.cursor
            await pilot.press("pagedown")
            await settle(pilot)
            out["page"] = screen.cursor - before
            # Walk down past the bottom of the pane: the cursor's line stays in view.
            for _ in range(30):
                await pilot.press("down")
            await settle(pilot)
            body = screen.query_one("#gps-body")
            drawn = screen.query_one("#gps-list").render().plain.split("\n")
            line = next(i for i, text in enumerate(drawn) if "▸" in text[:6])
            top, height = body.scroll_offset.y, body.size.height
            out["cursor_line"], out["top"], out["height"] = line, top, height
            await pilot.press("end")
            await settle(pilot)
            out["at_end"] = screen.cursor
            await pilot.press("home")
            await settle(pilot)
            out["at_home"] = screen.cursor
            return out

    state = asyncio.run(drive())
    assert state["after_one_enter"] == GuestProcessDetail.__name__, state
    assert state["page"] > 1, "page down moved by a row"
    assert state["top"] <= state["cursor_line"] < state["top"] + state["height"], state
    assert state["top"] > 0, "the pane never scrolled"
    assert state["at_end"] == 79 and state["at_home"] == 0


def test_every_hand_drawn_chooser_keeps_its_cursor_in_view():
    """The helper is called wherever a `Static` draws a `▸` cursor over a scroller: the
    panes with a long list and no list widget to scroll for them."""
    import re
    from pathlib import Path

    tui = Path(__file__).resolve().parents[1] / "zcli_vsphere" / "tui"
    for name in ("guest.py", "nics.py", "svmotion.py", "mount.py"):
        source = (tui / name).read_text()
        assert "keep_cursor_in_view(" in source, f"{name} draws a cursor and never scrolls to it"
    # And every call hands it the text it just drew, not something else.
    for name in ("guest.py", "nics.py", "svmotion.py", "mount.py"):
        source = (tui / name).read_text()
        for call in re.findall(r"keep_cursor_in_view\(self\.query_one\(\"#[\w-]+\"\), (\w+)\)", source):
            assert call in ("drawn", "out"), call


def test_the_guest_lists_show_the_spinner_while_they_read():
    """Reported: *x-t takes time to load and there is no feedback, which brings confusion.*
    Two round trips to a guest; while they run the body carries the app's spinner and the
    footer says `reading…`, on the process pane and the file browser alike."""
    import threading

    from tests.pilot import settle
    from zcli_vsphere import guest
    from zcli_vsphere.demo import GUEST_PASSWORD, GUEST_USER, DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.guest import GuestFilesScreen, GuestProcessScreen

    session = DemoSession()
    gate = threading.Event()

    def slow_processes(s, vm, auth):
        gate.wait(5)
        return guest.processes_with_usage(s, vm, auth)

    def slow_listing(s, vm, auth, folder):
        gate.wait(5)
        return guest.list_files(s, vm, auth, folder)

    async def drive() -> dict:
        app = ZcliApp(session)
        async with app.run_test(size=(120, 30)) as pilot:
            row = next(r for r in app.session.cached("vm") if r["name"] == "zbox-35")
            creds = guest.Credentials(GUEST_USER, GUEST_PASSWORD)
            out = {}
            for kind, screen in (("ps", GuestProcessScreen(app.session, row, auth=creds,
                                                             source=slow_processes)),
                                 ("files", GuestFilesScreen(app.session, row, auth=creds,
                                                            source=slow_listing))):
                gate.clear()
                app.push_screen(screen)
                await settle(pilot)
                out[f"{kind}_body"] = screen._body().plain
                out[f"{kind}_hints"] = screen._hints().plain
                # design/tui.md §zcli_wait: the spinner is the pane's own line. Reported
                # the day it landed: "not scoped to the x-t window but the whole screen" —
                # the flag was called `loading`, Textual's reactive, and the framework's
                # indicator covered the terminal.
                out[f"{kind}_overlay"] = len(screen.query("LoadingIndicator"))
                out[f"{kind}_textual_loading"] = bool(screen.loading)
                gate.set()
                await settle(pilot)
                for _ in range(20):
                    if not screen.reading:
                        break
                    await pilot.pause(0.1)
                out[f"{kind}_after"] = screen._body().plain
                out[f"{kind}_hints_after"] = screen._hints().plain
                app.pop_screen()
                await settle(pilot)
            return out

    state = asyncio.run(drive())
    assert "reading processes in zbox-35" in state["ps_body"], state["ps_body"]
    assert state["ps_hints"].strip() == "reading…", state["ps_hints"]
    assert "systemd" in state["ps_after"] and "reading" not in state["ps_hints_after"]
    assert "reading /" in state["files_body"], state["files_body"]
    assert state["files_hints"].strip() == "reading…", state["files_hints"]
    assert "reading" not in state["files_hints_after"]
    for kind in ("ps", "files"):
        assert state[f"{kind}_overlay"] == 0, f"{kind}: a LoadingIndicator over the screen"
        assert state[f"{kind}_textual_loading"] is False


def test_the_nic_pane_says_it_is_reading_rather_than_that_there_are_no_adapters(monkeypatch):
    """design/tui.md §zcli_wait: *nothing is read as absent while it is being read.* The
    NIC pane said "this VM has no network adapters" for the second vCenter took to answer,
    and the footer offered its keys as if the empty list were the truth."""
    import threading

    from tests.pilot import settle
    from zcli_vsphere import pageview
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.nics import NicScreen

    gate = threading.Event()
    real = pageview.vm_nics

    def slow_nics(session, vm):
        gate.wait(5)
        return real(session, vm)

    monkeypatch.setattr(pageview, "vm_nics", slow_nics)

    async def drive() -> dict:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 30)) as pilot:
            row = next(r for r in app.session.cached("vm") if r["name"] == "zbox-35")
            screen = NicScreen(app.session, row)
            app.push_screen(screen)
            await settle(pilot)
            out = {"body": screen._body().plain, "hints": screen._hints().plain,
                   "overlay": len(screen.query("LoadingIndicator")),
                   "textual_loading": bool(screen.loading)}
            gate.set()
            for _ in range(30):
                await pilot.pause(0.1)
                if not screen.reading:
                    break
            out["after"] = screen._body().plain
            out["hints_after"] = screen._hints().plain
            return out

    state = asyncio.run(drive())
    assert "reading the adapters of zbox-35" in state["body"], state["body"]
    assert "no network adapters" not in state["body"]
    assert state["hints"].strip() == "reading…", state["hints"]
    assert state["overlay"] == 0 and state["textual_loading"] is False
    assert "no network adapters" not in state["after"] and "reading" not in state["hints_after"]
