"""Guard against shadowing Textual's own methods.

Defining a method whose name Textual already owns silently hijacks framework behaviour:
``_attach`` is called during widget registration, ``_add_children`` during mount. Both
produced confusing crashes far from the definition, so the rule is enforced rather than
remembered.
"""

from __future__ import annotations

import inspect

import pytest
from textual.app import App
from textual.screen import ModalScreen, Screen
from textual.widget import Widget

from tests.shapes import shaped
from zcli_vsphere.tui import app as tui_app
from zcli_vsphere.tui import envs, templates, widgets

pytestmark = pytest.mark.unit

# Names we override on purpose, with the framework's own meaning intact.
# Overriding these is the documented way to extend Textual, not an accident.
# `get_loading_widget` is the hook every `widget.loading = True` resolves through.
# `get_css_variables` is Textual's own hook for exactly this: the palette, handed to the
# stylesheet as `$zc-` variables. Overriding it is how it is meant to be used.
DELIBERATE = {"compose", "on_mount", "render", "notify", "get_loading_widget",
              "get_css_variables"}


def _view_key(target: str) -> str:
    """The digit that opens a view, read from the bar the app reads it from.

    A test that names the digit is testing its own memory of the view bar, and stopped
    being true the first time a view was inserted before the one it meant.
    """
    return str([tag for tag, _label in widgets.VIEW_BAR].index(target) + 1)


def _framework_names() -> set[str]:
    names: set[str] = set()
    for base in (Widget, Screen, ModalScreen, App):
        names |= set(dir(base))
    return names


def test_no_method_shadows_a_textual_internal():
    framework = _framework_names()
    offenders: dict[str, list[str]] = {}

    for module in (tui_app, envs, templates, widgets):
        for name, obj in vars(module).items():
            if not (inspect.isclass(obj) and issubclass(obj, (Widget, App))):
                continue
            if obj.__module__ != module.__name__:
                continue
            own = {k for k, v in vars(obj).items() if callable(v) and not k.startswith("__")}
            clash = sorted((own & framework) - DELIBERATE)
            if clash:
                offenders[f"{module.__name__}.{name}"] = clash

    assert not offenders, f"these shadow Textual methods: {offenders}"


def test_ago_formatting_is_stable_and_readable():
    """Relative timestamps are why one snapshot had to drop its LAST OK value."""
    import datetime as dt

    from zcli_vsphere.tui.envs import _ago

    now = dt.datetime.now(dt.UTC)
    assert _ago(None) == "never"
    assert _ago((now - dt.timedelta(seconds=12)).isoformat()) == "12s ago"
    assert _ago((now - dt.timedelta(minutes=5)).isoformat()) == "5m ago"
    assert _ago((now - dt.timedelta(hours=7)).isoformat()) == "7h ago"
    assert _ago((now - dt.timedelta(days=3)).isoformat()) == "3d ago"


def test_enter_opens_rather_than_toggles():
    """Textual's Tree binds Enter to expand/collapse. It must be rebound to open."""
    from zcli_vsphere.tui.app import ObjectTree

    keys = {b.key: b.action for b in ObjectTree.BINDINGS}
    assert keys.get("enter") == "open_object", "Enter must open the object, not toggle the node"
    assert keys.get("space") == "toggle_node", "expansion belongs on space and the arrows"


def test_every_action_is_wired_and_declares_its_preconditions():
    from zcli_vsphere.tui import actions

    for tag, entries in actions.ACTIONS.items():
        seen: set[str] = set()
        for action in entries:
            assert action.key not in seen, f"{tag}: duplicate key {action.key!r}"
            seen.add(action.key)
            assert callable(action.run)
            assert action.label
            if action.needs is not None:
                # A state, or several where more than one is legitimate — and every name
                # has to be one the availability rule knows, or the action is greyed out
                # for ever on a typo nobody would see.
                wanted = ((action.needs,) if isinstance(action.needs, str)
                          else action.needs)
                known = {"poweredOn", "poweredOff", "suspended", *actions.CONDITIONS}
                assert set(wanted) <= known, f"{tag}/{action.label}: {wanted}"


def test_destructive_actions_all_confirm():
    """Anything that destroys must state its consequence before running."""
    from zcli_vsphere.tui import actions

    for tag, entries in actions.ACTIONS.items():
        for action in entries:
            if any(word in action.label for word in ("destroy", "delete", "power off", "reset")):
                assert action.confirm, f"{tag}.{action.label} is destructive but does not confirm"


def test_action_availability_reads_power_state():
    from zcli_vsphere.tui import actions

    power_on = next(a for a in actions.VM_ACTIONS if a.label == "power on")
    assert actions.available(power_on, {"runtime.powerState": "poweredOff"})
    assert not actions.available(power_on, {"runtime.powerState": "poweredOn"})

    console = next(a for a in actions.VM_ACTIONS if a.key == "l")
    assert actions.available(console, {}), "an action with no precondition is always available"


def test_help_lists_both_managers():
    """The overlay is the fix for a discoverability bug; assert it still names them."""
    from zcli_vsphere.tui.help import SECTIONS

    flat = " ".join(f"{k} {v}" for _h, rows in SECTIONS for k, v in rows)
    assert "Ctrl+E" in flat and "Connection manager" in flat
    assert "Template manager" in flat
    assert "Ctrl+T" in flat, "the template manager binding must be discoverable"
    assert "Enter" in flat


def test_toggle_state_is_a_glyph_not_a_colour():
    """Textual's Checkbox draws the same glyph in both states and distinguishes them by
    colour alone. That misled a real reader, so our Toggle must differ in text.

    The *mark* is what has to differ, and that is all this asks. It used to also require a
    trailing `yes` / `no`, which was a second answer to a question the box had already
    answered — in a colour that made the redundant half the loudest thing on the row. The
    rule was never "say it twice"; it was "do not say it in hue alone", and `[x]` against
    `[ ]` is a difference in shape.
    """
    from zcli_vsphere import theme
    from zcli_vsphere.tui.widgets import Toggle

    off = Toggle("box", value=False).render().plain
    on = Toggle("box", value=True).render().plain
    assert off != on, "the two states must be distinguishable without colour"
    assert "[ ]" in off and f"[{theme.CHECK}]" in on, (off, on)

    # And the label is the only other thing on the row.
    assert off.strip() == "[ ] box" and on.strip() == f"[{theme.CHECK}] box", (off, on)


def test_every_box_in_the_app_is_the_same_box():
    """One mark, `[x]`, wherever a box is drawn — and the framework's checkbox nowhere.

    Reported against the NFS wizard: its host step draws `[x]` beside every host and its
    fields step drew Textual's `▐X▌`, two steps apart in one pane. The mark now has a name
    in `theme` so it is written once, and the framework's `Checkbox` is not imported at
    all — it cannot be styled to match, having been tried, and a widget reached for
    mid-task is exactly how the second box got in.
    """
    import ast
    import pathlib

    from zcli_vsphere import theme
    from zcli_vsphere.tui.widgets import Toggle, checkbox

    assert theme.CHECK == "x"
    assert theme.CHECK != theme.OK, "the tick reports what happened; a box holds a decision"

    for drawn in (Toggle("a", value=True).render().plain, checkbox("a", True).plain):
        assert f"[{theme.CHECK}]" in drawn, drawn

    root = pathlib.Path(__file__).resolve().parent.parent / "zcli_vsphere"
    for path in root.rglob("*.py"):
        body = path.read_text()
        assert "import Checkbox" not in body and "Checkbox(" not in body, (
            f"{path.name} reaches for the framework's checkbox — `Toggle` is the app's")
        # And nobody spells the mark themselves. The CLI's pool page wrote `[x]` while the
        # TUI's wrote `theme.OK` through `checkbox()`, so one field printed two different
        # boxes depending on which surface you asked — for a release, unnoticed.
        #
        # Strings that reach a terminal, not prose: a docstring explaining the rule has to
        # be able to name the mark, and a guard that forbids that is a guard people
        # delete. `[` and `]` around `theme.CHECK` in an f-string is not a literal box.
        tree = ast.parse(body)
        prose = {id(node.body[0].value) for node in ast.walk(tree)
                 if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                      ast.AsyncFunctionDef))
                 and ast.get_docstring(node) is not None}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in prose):
                assert "[✓]" not in node.value and "[x]" not in node.value, (
                    f"{path.name}:{node.lineno} spells the box out — "
                    "it comes from `theme.CHECK`")
    assert "Checkbox" not in (root / "tui" / "style.tcss").read_text(), (
        "the stylesheet still carries rules for a widget the app does not use")


def test_verify_toggle_maps_to_insecure_inverted():
    """`verify certificate` is the inverse of `insecure`; getting it backwards silently
    turns TLS checking on or off."""
    import asyncio

    from zcli_vsphere import config
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.envs import EnvFormScreen
    from zcli_vsphere.tui.widgets import Toggle

    async def check(insecure: bool) -> tuple[bool, bool]:
        env = config.Environment(name="t", host="h", user="u", password="p", insecure=insecure)
        app = ZcliApp(None)
        async with app.run_test(size=(90, 24)) as pilot:
            await pilot.pause()
            app.push_screen(EnvFormScreen(env))
            await pilot.pause()
            shown = app.screen.query_one("#f-verify", Toggle).value
            return shown, app.screen._collect().insecure

    for insecure in (True, False):
        shown, round_tripped = asyncio.run(check(insecure))
        assert shown is (not insecure), f"insecure={insecure} must show verify={not insecure}"
        assert round_tripped is insecure, "saving must not flip the value"


def test_env_form_strips_a_pasted_url_in_the_host_field():
    """A pasted vCenter URL in the host field is reduced to the bare FQDN, and a pasted
    port moves into Port — the same cleanup the CLI gets, since both build the model."""
    import asyncio

    from textual.widgets import Input

    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.envs import EnvFormScreen

    async def check() -> tuple[str, int]:
        app = ZcliApp(None)
        async with app.run_test(size=(90, 24)) as pilot:
            await pilot.pause()
            app.push_screen(EnvFormScreen())
            await pilot.pause()
            app.screen.query_one("#f-name", Input).value = "t"
            app.screen.query_one("#f-host", Input).value = "https://vcsa.test.com:8443/ui"
            app.screen.query_one("#f-user", Input).value = "u"
            env = app.screen._collect()
            return env.host, env.port

    assert asyncio.run(check()) == ("vcsa.test.com", 8443)


def test_env_form_strips_a_pasted_url_live_in_the_field():
    """Pasting a URL updates the visible host field at once — not only on save — so the
    operator sees the bare FQDN rather than feeling they must fix the string by hand. The
    port in the URL lands in Port."""
    import asyncio

    from textual.widgets import Input

    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.envs import EnvFormScreen

    async def check() -> tuple[str, str]:
        app = ZcliApp(None)
        async with app.run_test(size=(90, 24)) as pilot:
            await pilot.pause()
            app.push_screen(EnvFormScreen())
            await pilot.pause()
            host = app.screen.query_one("#f-host", Input)
            host.value = "https://longtest.example.com:8443/websso"  # a paste
            await pilot.pause()
            return host.value, app.screen.query_one("#f-port", Input).value

    assert asyncio.run(check()) == ("longtest.example.com", "8443")


def test_env_form_has_no_datacenter_field():
    """Removed deliberately: it is auto-detected, and only multi-datacenter vCenters need
    an override, which the CLI flag covers."""
    from zcli_vsphere.tui.envs import FIELDS

    assert "datacenter" not in [key for key, _label, _default in FIELDS]


def test_vm_detail_reports_tools_properly():
    """Tools status, version and currency are three separate facts an operator reads before
    trusting a guest shutdown, so the raw enum must be decoded."""
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    session = DemoSession()
    # Any VM with Tools running; naming one couples this test to fixture contents.
    row = next(r for r in session.cached("vm")
               if r.get("guest.toolsRunningStatus") == "guestToolsRunning")

    async def render() -> str:
        app = ZcliApp(session)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.push_screen(DetailScreen(row))
            await pilot.pause()
            return app.screen._sections().plain

    text = render_text = asyncio.run(render())
    assert "VMWARE TOOLS" in text
    assert "13312" in text, "the Tools build must be shown, not just running/not running"
    assert "unmanaged" in text
    assert "guest ops" in render_text


def test_datatable_screens_handle_row_selected():
    """A focused DataTable consumes Enter for its own `select_cursor`, so a screen-level
    `enter` binding never fires. Every screen with a table must handle the message instead —
    this is what made Enter appear to do nothing in the environment manager."""
    from zcli_vsphere.tui.app import ListScreen
    from zcli_vsphere.tui.envs import EnvScreen

    for screen in (EnvScreen, ListScreen):
        assert hasattr(screen, "on_data_table_row_selected"), (
            f"{screen.__name__} declares an enter binding but never handles RowSelected"
        )


def test_env_manager_keybinds():
    from zcli_vsphere.tui.envs import EnvScreen

    keys = {b.key: b.action for b in EnvScreen.BINDINGS}
    assert keys.get("s") == "make_default", "set-default is bound to s"
    assert "asterisk" not in keys, "the old * binding is gone"
    assert keys.get("enter") == "connect"


def test_env_reload_keeps_the_cursor():
    """Rebuilding the table resets the cursor to row 0. Left unhandled, pressing s or t
    moved the selection back to the top and the next Enter connected to the wrong env."""
    import asyncio

    from zcli_vsphere import config
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.envs import EnvScreen

    def two_envs():
        return config.Config(
            default_env="a",
            environments={
                name: config.Environment(name=name, host=f"{name}.example", user="u", password="p")
                for name in ("a", "b")
            },
        )

    async def check() -> tuple[str, str]:
        config.save(two_envs())
        app = ZcliApp(None)
        async with app.run_test(size=(90, 24)) as pilot:
            await pilot.pause()
            screen = app.screen
            assert isinstance(screen, EnvScreen)
            await pilot.press("down")
            await pilot.pause()
            before = screen._current().name
            screen.reload()
            await pilot.pause()
            return before, screen._current().name

    before, after = asyncio.run(check())
    assert before == "b"
    assert after == before, "reload must not move the selection"


def test_tree_binds_the_arrow_keys():
    """Textual's Tree ships no plain left/right bindings — only shift+left/right for parent
    navigation — so the arrows genuinely did nothing while the footer advertised them."""
    from zcli_vsphere.tui.app import ObjectTree

    keys = {b.key: b.action for b in ObjectTree.BINDINGS}
    assert keys.get("right") == "expand_or_descend"
    assert keys.get("left") == "collapse_or_ascend"


def test_numbered_views_have_no_duplicates():
    """1 and 2 used to open the same screen, which wasted a key."""
    from zcli_vsphere.tui.app import ZcliApp

    numbered = [b for b in ZcliApp.BINDINGS if b.key.isdigit()]
    actions = [b.action for b in numbered]
    assert len(actions) == len(set(actions)), f"two number keys do the same thing: {actions}"
    # And the digits come from the bar itself, so a view cannot be on one and not the other.
    from zcli_vsphere.tui.widgets import VIEW_BAR

    assert [b.action for b in numbered] == [f"goto('{t}')" for t, _label in VIEW_BAR]


def test_alarm_and_task_panes_are_bound():
    from zcli_vsphere.tui.app import ZcliApp

    keys = {b.key: b.action for b in ZcliApp.BINDINGS}
    assert keys.get("4") == "goto('alarms')"
    assert keys.get("5") == "goto('tasks')"


def test_alarm_severity_colours():
    """Critical red, warning **orange**, unknown blue — the rule the whole app follows,
    from the one table that holds it.

    A warning was amber on this surface and orange on the other, out of three severity
    tables in three files that disagreed about two of their four values. `theme.SEVERITY`
    is the only one now, and both surfaces read it — which is what makes changing what a
    warning looks like a one-line change rather than a search.
    """
    from zcli_vsphere import theme
    from zcli_vsphere.tui.panes import severity_colour

    assert severity_colour("critical") == theme.RED
    assert severity_colour("warning") == theme.ORANGE, "amber is the accent, not a warning"
    assert severity_colour("unknown") == theme.BLUE
    assert severity_colour("ok") == theme.GREEN
    # vCenter's own words for the same four, which is what an alarm row actually carries.
    assert severity_colour("red") == theme.RED
    assert severity_colour("yellow") == theme.ORANGE
    assert severity_colour("green") == theme.GREEN
    # And anything it has never heard of is the unknown colour rather than an error.
    assert severity_colour("chartreuse") == theme.UNKNOWN


def test_one_table_decides_each_kind_of_colour():
    """The audit that produced these roles found the same value drawn two ways in fifteen
    places. A role is what stops that: the colour of a kind of thing is decided once, in
    `theme`, and both surfaces read it — so tuning the palette is one file.
    """
    from zcli_vsphere import theme

    for name in ("ENV", "MOREF", "VLAN", "PROTOCOL", "DEVICE", "RATE", "AGE", "UPDATE",
                 "FREE_SPACE", "TASK_RUNNING", "DATASTORE_NAME", "PORTGROUP",
                 "PORTGROUP_KIND", "PORTGROUP_UPLINK"):
        assert getattr(theme, name, ""), f"theme.{name} is not set"

    # And they follow a palette switch, which is the whole point of deriving them.
    dark = {name: getattr(theme, name) for name in ("ENV", "MOREF", "VLAN")}
    try:
        theme.use("light")
        light = {name: getattr(theme, name) for name in ("ENV", "MOREF", "VLAN")}
    finally:
        theme.use("dark")
    assert dark != light, "the semantic roles were captured, not derived"

    for table in (theme.SEVERITY, theme.LOG_LEVEL, theme.TASK_STATE):
        assert table and all(value.startswith("#") for value in table.values())


def test_task_progress_bar_is_not_the_usage_gradient():
    """A task at 90% is nearly done — good news. A datastore at 90% is nearly full. The
    same number means opposite things, so they must not share a colour ramp."""
    from zcli_vsphere.tui.panes import progress_bar

    assert "100%" in progress_bar(100).plain
    assert "  0%" in progress_bar(0).plain
    assert progress_bar(150).plain == progress_bar(100).plain, "clamped"
    assert progress_bar(-5).plain == progress_bar(0).plain


def test_alarms_sort_worst_first():
    from zcli_vsphere.metrics import Alarm, _sorted

    alarms = [
        Alarm(name="c", severity="warning", entity="e", entity_type="t"),
        Alarm(name="a", severity="critical", entity="e", entity_type="t", acknowledged=True),
        Alarm(name="b", severity="critical", entity="e", entity_type="t"),
    ]
    order = [a.name for a in _sorted(alarms)]
    assert order == ["b", "a", "c"], "critical first, unacknowledged before acknowledged"


def test_q_on_the_root_view_exits_immediately():
    """One `q` on the dashboard must quit, not strand the app on an empty screen.

    ``screen_stack`` always carries Textual's own default screen at the bottom, so the root
    view sits at depth 2. Treating depth 1 as the root popped onto that blank screen — a
    black terminal that took a second `q` to leave.
    """
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def check() -> bool:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(90, 24)) as pilot:
            await pilot.pause()
            assert len(app.screen_stack) == 2, "root view should sit above the default screen"
            await pilot.press("q")
            await pilot.pause()
            return app.is_running

    assert asyncio.run(check()) is False, "q on the root view left the app running"


def test_q_on_a_pushed_screen_goes_back_instead_of_quitting():
    """The other half of the rule: `q` inside an object view returns to where you were."""
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    async def check() -> tuple[bool, int]:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(90, 24)) as pilot:
            await pilot.pause()
            row = next(r for r in DemoSession().cached("vm"))
            app.push_screen(DetailScreen(row))
            await pilot.pause()
            await pilot.press("q")
            await pilot.pause()
            return app.is_running, len(app.screen_stack)

    running, depth = asyncio.run(check())
    assert running, "q on a detail page must not quit the app"
    assert depth == 2, "q on a detail page should return to the root view"


def test_the_tui_offers_no_way_to_change_a_snapshot():
    """Snapshots are visible on a VM page but not mutable from the TUI.

    Reverting or deleting a snapshot destroys state that nothing else recovers, and a
    single keystroke in a list is too small a gesture for it. The read-only view stays,
    because a VM sitting on a snapshot chain is a storage fact worth seeing.
    """
    from zcli_vsphere.tui import actions

    labels = " ".join(a.label for a in actions.VM_ACTIONS).lower()
    # By label, not by letter. This used to assert `"n" not in keys` — which was the key
    # "new snapshot" had once had, so the test was guarding a keystroke rather than the
    # decision, and it refused `n` for anything at all forever after. What must stay true
    # is that no action on this page creates, reverts or deletes a snapshot.
    assert "snapshot" not in labels
    assert "suspend" not in labels, "suspend was removed as unused in practice"


def test_console_urls_are_shortened_for_display():
    """A ~200-character URL wrapped over three unselectable terminal lines."""
    from zcli_vsphere.tui.detail import _shorten

    url = "https://vcsa.zcli-qa.zpod.io/ui/webconsole.html?vmId=vm-25&vmName=vcd&" + "t" * 160
    short = _shorten(url)
    assert len(short) < len(url)
    assert short.startswith("https://vcsa.zcli-qa.zpod.io")
    assert url[-16:] in short, "the tail identifies which ticket this is"
    # One line, and nothing but the URL: the character count was visual noise, and the
    # copy hint belongs once at the foot of the panel rather than after every link.
    assert "\n" not in short
    assert "chars" not in short

    # A short URL is left exactly as it is.
    assert _shorten("https://short/x") == "https://short/x"


def test_the_console_links_are_the_two_that_work():
    """The HTML5 console link never opened, and is gone.

    Every parameter present, the thumbprint right, and a browser already holding a vSphere
    session — and `webconsole.html` still answered *Input is required*. That page expects
    state a link cannot carry, so no amount of building the URL more carefully was going to
    fix it. A link that does not work is worse than one that is not offered: it looks like
    the feature.

    What is offered instead is the page an operator would have navigated to by hand —
    `/ui/app/vm;nav=h/urn:vmomi:VirtualMachine:<moref>:<instance uuid>/summary` — which is
    a plain deep link, works from any browser that can log in, and has the console one
    click away. Plus `vmrc://`, which was always the one that worked.
    """
    from types import SimpleNamespace

    from zcli_vsphere import ops

    session = SimpleNamespace(
        env=SimpleNamespace(host="vcsa.lab.local"),
        content=SimpleNamespace(
            sessionManager=SimpleNamespace(AcquireCloneTicket=lambda: "cst-VCT-1234"),
            about=SimpleNamespace(instanceUuid="2c8f1b07-19b9-4b4b-97bc-ca1c9dbe341c")))
    vm = SimpleNamespace(_moId="vm-1040", name="aaaa")

    urls = ops.console_url(session, vm)

    assert set(urls) == {"vmrc", "ui"}, urls
    assert "webconsole" not in urls["ui"] and "thumbprint" not in urls["ui"], urls["ui"]
    assert urls["ui"] == (
        "https://vcsa.lab.local/ui/app/vm;nav=h/"
        "urn:vmomi:VirtualMachine:vm-1040:2c8f1b07-19b9-4b4b-97bc-ca1c9dbe341c/summary")
    # The ticket belongs to the console, which is the only link that can use one.
    assert urls["vmrc"] == "vmrc://clone:cst-VCT-1234@vcsa.lab.local/?moid=vm-1040"


def test_ctrl_c_quits_unless_there_is_something_to_copy():
    """Asked for: "make Ctrl+C behave like Ctrl+Q".

    Textual 8 took the key for copy-selection and put a notification in its place —
    *press Ctrl+Q to quit* — which is an answer to a question nobody asked: the muscle
    memory for "get me out of this" predates both this app and Textual. It quits.

    It still copies when there is a selection, because that is the one case where the
    other meaning is the one that was wanted, and quitting on a keystroke somebody pressed
    to copy is the more expensive of the two mistakes.
    """
    import asyncio

    from textual.widgets import Static

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def press_with_selection(select: bool) -> tuple[bool, list[str]]:
        app = ZcliApp(DemoSession())
        copied: list[str] = []
        async with app.run_test(size=(96, 30)) as pilot:
            await pilot.pause()
            app.copy_to_clipboard = copied.append
            if select:
                # What dragging the mouse across a pane produces, set directly: the
                # gesture is a mouse-down, a drag and a mouse-up, and none of the three is
                # what this test is about.
                from textual.geometry import Offset
                from textual.selection import Selection

                target = app.screen.query(Static).first()
                app.screen.selections = {target: Selection(Offset(0, 0), Offset(6, 0))}
                await pilot.pause()
            await pilot.press("ctrl+c")
            await settle(pilot)
            return app._running, copied

    running, copied = asyncio.run(press_with_selection(False))
    assert not running, "ctrl+c did not quit"
    assert not copied

    running, copied = asyncio.run(press_with_selection(True))
    assert copied, "ctrl+c quit with text selected instead of copying it"
    assert running, "ctrl+c copied and quit"


def test_the_mouse_can_be_handed_back_to_the_terminal():
    """Asked for: a setting that disables mouse support completely — "mouse support should
    not be managed by the App at all".

    So it is not handled here and then ignored: it is never asked for. Textual's driver
    takes a `mouse` flag, and with it off the tracking sequences are never written, which
    is the whole of the feature — the terminal keeps its own selection, its own scrollback
    and its own middle-click paste. An app that captured the mouse and then dropped the
    events would have taken all three away first.

    Toggling it in F10 reaches the running driver rather than waiting for a restart, and
    the order matters in one direction: the driver gates both calls on the same flag, so
    stopping the tracking has to happen before the flag goes down.
    """
    import asyncio

    from zcli_vsphere import config
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp, run
    from zcli_vsphere.tui.settings import OPTIONS

    option = next(o for o in OPTIONS if o.attr == "mouse")
    assert option.section == "INPUT", option.section
    assert not option.numeric and not option.choices, "it is a yes or a no"
    assert config.Settings().mouse is True, "the mouse is on unless somebody says otherwise"

    # What the launcher hands Textual. Nothing else in this app can turn the tracking off,
    # because nothing else writes to the terminal that early.
    asked: dict = {}

    class Fake(ZcliApp):
        def run(self, **kw):
            asked.update(kw)

    import zcli_vsphere.tui.app as module

    saved_app, saved_settings = module.ZcliApp, config.load().settings.mouse
    try:
        module.ZcliApp = Fake
        cfg = config.load()
        cfg.settings.mouse = False
        config.save(cfg)
        run(type("S", (), {"session": staticmethod(lambda: DemoSession())})())
        assert asked == {"mouse": False}, asked

        cfg.settings.mouse = True
        config.save(cfg)
        run(type("S", (), {"session": staticmethod(lambda: DemoSession())})())
        assert asked == {"mouse": True}, asked
    finally:
        module.ZcliApp = saved_app
        cfg = config.load()
        cfg.settings.mouse = saved_settings
        config.save(cfg)

    # `--no-mouse`, for one run. Absent, the saved setting decides — a flag defaulting to
    # "on" would override the operator's own choice every time they launched without it,
    # which is why the launcher takes `None` rather than `True` for "not given".
    from types import SimpleNamespace

    from _pytest.monkeypatch import MonkeyPatch

    from zcli_vsphere.cli.tui_cmds import tui_cmd

    handed: list = []
    patch = MonkeyPatch()
    # The command itself rather than the whole entry point: invoking that would set up
    # logging and write this run's own lines into the buffer the log viewer's snapshots
    # render, which is a picture of this test rather than of the log viewer.
    patch.setattr(module, "run", lambda state, *, mouse=None: handed.append(mouse))
    try:
        for given, expected in ((True, False), (False, None)):
            handed.clear()
            context = SimpleNamespace(obj=SimpleNamespace(_said_where=False))
            tui_cmd(context, no_mouse=given)
            assert handed == [expected], (given, handed)
            assert context.obj._said_where, "the TUI would announce its environment"
    finally:
        patch.undo()

    # And the live switch, against a driver that records what it was told.
    class Driver:
        def __init__(self):
            self._mouse = True
            self.did: list[str] = []

        def _enable_mouse_support(self):
            self.did.append("enable" if self._mouse else "enable-while-off")

        def _disable_mouse_support(self):
            self.did.append("disable" if self._mouse else "disable-while-off")

    app = ZcliApp(DemoSession())
    driver = Driver()
    app._driver = driver
    assert app.set_mouse(False) is True
    assert app.set_mouse(True) is True
    assert driver.did == ["disable", "enable"], (
        f"the driver was told {driver.did} — stopping the tracking has to happen before "
        "the flag goes down, or the call returns early and the terminal is still "
        "reporting every move")
    assert driver._mouse is True

    # A driver with no such thing — the headless one the tests run under — says so, and
    # the pane tells the operator rather than pretending the setting took hold.
    app._driver = object()
    assert app.set_mouse(False) is False
    del asyncio


def _fake_ds_row(hosts_with: tuple[str, ...] = ()):
    """A datastore row whose object answers like an NFS one, mounted where it is told."""
    from types import SimpleNamespace

    nas = SimpleNamespace(remoteHost="zcore.example", remotePath="/FILER/NFS-02",
                          type="NFS", accessMode="readWrite")
    mounted = [SimpleNamespace(key=SimpleNamespace(_moId=moref)) for moref in hosts_with]
    return {"name": "NFS-02", "moref": "datastore-2", "tag": "ds",
            "path": "/dc/datastore/NFS-02", "summary.type": "NFS",
            "obj": SimpleNamespace(name="NFS-02", info=SimpleNamespace(nas=nas),
                                   host=mounted)}


def _fake_hosts(monkeypatch, names=("esxi11", "esxi12", "esxi13")):
    """Three hosts with two adapters each, in the shape the panes read."""
    from types import SimpleNamespace

    from zcli_vsphere import inventory, mounts

    rows = [{"name": f"{name}.lab", "moref": f"host-{index}", "tag": "h",
             "obj": SimpleNamespace(name=f"{name}.lab")}
            for index, name in enumerate(names)]
    monkeypatch.setattr(inventory, "rows_for",
                        lambda session, tag: rows if tag == "h" else [])
    monkeypatch.setattr(mounts, "vmknics", lambda host: ["vmk0", "vmk1"])
    return rows


def test_the_mount_pane_lists_the_hosts_that_do_not_have_it(monkeypatch):
    """Asked for: select a datastore in the Storage lens and mount it on the hosts it is
    missing from.

    The list is the hosts *missing* it, not every host with the mounted ones ticked — a
    ticked box reads as something you could untick, and unticking would mean unmount,
    which this tool does not do.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import mounts
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.mount import MountScreen

    _fake_hosts(monkeypatch)
    # The first host already has it; the pane should offer the other two.
    row = _fake_ds_row(hosts_with=("host-0",))

    asked: list = []

    def fake_mount(plan, report=None):
        asked.append(plan)
        out = []
        for index, host in enumerate(plan.hosts):
            result = mounts.Mounted(host=host["name"], ok=index == 0,
                                    detail="" if index == 0 else
                                    "The NFS server denied the mount request")
            out.append(result)
            if report:
                report(result)
        return out

    monkeypatch.setattr(mounts, "mount", fake_mount)

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 32)) as pilot:
            await pilot.pause()
            screen = MountScreen(app.session, row)
            app.push_screen(screen)
            await settle(pilot)
            offered = [item["name"] for item in screen.hosts]

            # Nothing selected: Enter says so rather than mounting on everything.
            await pilot.press("enter")
            await pilot.pause()
            untouched = not asked

            await pilot.press("ctrl+a")      # all of them
            await pilot.press("enter")
            for _ in range(200):
                await pilot.pause()
                if not screen._mounting:
                    break
            drawn = screen.query_one("#mount-results").render().plain
            return offered, untouched, drawn

    offered, untouched, drawn = asyncio.run(drive())

    assert offered == ["esxi12.lab", "esxi13.lab"], offered
    assert untouched, "Enter with nothing selected mounted something"
    assert asked and [host["name"] for host in asked[0].hosts] == offered

    # A tick, a cross, and the host's own words — which is the whole reason to do this
    # here rather than in the client, where the same failure is a task id.
    assert "✓ esxi12.lab" in drawn, drawn
    assert "✗ esxi13.lab" in drawn, drawn
    assert "The NFS server denied the mount request" in drawn, drawn


def test_the_add_wizard_asks_in_order_and_refuses_what_cannot_work(monkeypatch):
    """The five steps, and the gates between them.

    Each gate is a failure that would otherwise land as four hosts reporting *the NFS
    server denied the mount request* with no clue which of two spellings was wrong: 4.1 is
    not implemented, a field is empty, no host is selected, an adapter was asked for and
    not chosen.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import mounts
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.mount import STEPS, AddDatastoreWizard

    _fake_hosts(monkeypatch)
    plans: list = []
    monkeypatch.setattr(mounts, "mount",
                        lambda plan, report=None: plans.append(plan) or [])

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await pilot.pause()
            wizard = AddDatastoreWizard(app.session)
            app.push_screen(wizard)
            await settle(pilot)

            # Step 1: 4.1 is offered and refused, so nobody wonders whether it was missed.
            await pilot.press("down", "space")     # NFS 4.1
            await pilot.press("right")
            await pilot.pause()
            blocked_by_protocol = wizard.step == 0 and wizard._blocked()

            await pilot.press("up", "space")       # back to NFS 3
            await pilot.press("right")
            await pilot.pause()

            # Step 2: empty fields do not pass.
            await pilot.press("right")
            await pilot.pause()
            blocked_by_fields = wizard.step == 1 and wizard._blocked()

            wizard.query_one("#nfs-name").value = "NFS-02"
            wizard.query_one("#nfs-server").value = "zcore.example"
            wizard.query_one("#nfs-folder").value = "FILER/NFS-02"    # no leading slash
            await pilot.pause()
            blocked_by_path = wizard._blocked()
            wizard.query_one("#nfs-folder").value = "/FILER/NFS-02"
            # Tab to the checkbox and space it, which is what a text field on the same
            # step forces: an `Input` types a space rather than toggling anything.
            await pilot.press("tab", "tab", "tab")
            await pilot.pause()
            await pilot.press("space")
            await pilot.pause()
            bound = wizard.bind_vmknic
            typed = wizard.query_one("#nfs-name").value
            await pilot.press("right")
            await pilot.pause()

            # Step 3: no hosts, no progress.
            await pilot.press("right")
            await pilot.pause()
            blocked_by_hosts = wizard.step == 2 and wizard._blocked()

            await pilot.press("space", "down", "space")   # two hosts
            await pilot.press("right")
            await pilot.pause()
            at_adapters = wizard.step

            # Step 4: an adapter was asked for, so one has to be chosen.
            await pilot.press("right")
            await pilot.pause()
            blocked_by_adapter = wizard.step == 3 and wizard._blocked()

            await pilot.press("tab")               # the per-host tab
            await pilot.press("space", "down", "space")
            await pilot.press("right")
            await pilot.pause()
            recap = wizard.query_one("#add-ds-content").render().plain
            await pilot.press("enter")
            for _ in range(200):
                await pilot.pause()
                if wizard._done:
                    break
            return (blocked_by_protocol, blocked_by_fields, blocked_by_path,
                    blocked_by_hosts, at_adapters, blocked_by_adapter, recap,
                    bound, typed)

    (protocol, fields, path, hosts, at_adapters, adapter, recap,
     bound, typed) = asyncio.run(drive())

    assert bound, "tab and space did not reach the checkbox"
    assert typed == "NFS-02", f"a keystroke was typed into the name field: {typed!r}"

    assert "not implemented" in protocol
    assert "every field is needed" in fields
    assert "starting with /" in path
    assert "at least one host" in hosts
    assert at_adapters == STEPS.index("adapters")
    # The first tab is showing, so the gate is that tab's: one adapter for all of them.
    assert "pick an adapter" in adapter

    # The recap reads back every decision, because this is the last moment a typo is cheap.
    for expected in ("NFS-02", "zcore.example:/FILER/NFS-02", "NFS", "read-write",
                     "per host", "esxi11.lab", "vmk0"):
        assert expected in recap, (expected, recap)

    assert plans and len(plans[0].hosts) == 2
    assert plans[0].per_host, "the per-host adapters were not carried into the plan"
    assert set(plans[0].per_host.values()) <= {"vmk0", "vmk1"}


def test_the_adapter_step_is_skipped_when_nothing_is_being_bound(monkeypatch):
    """A step that can only be walked past is a step that should not have been shown."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.mount import STEPS, AddDatastoreWizard

    _fake_hosts(monkeypatch)

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await pilot.pause()
            wizard = AddDatastoreWizard(app.session)
            app.push_screen(wizard)
            await settle(pilot)
            await pilot.press("right")             # to the fields, NFS 3 kept
            wizard.query_one("#nfs-name").value = "NFS-02"
            wizard.query_one("#nfs-server").value = "zcore.example"
            wizard.query_one("#nfs-folder").value = "/FILER/NFS-02"
            await pilot.pause()
            await pilot.press("right")             # hosts
            await pilot.press("space")
            await pilot.press("right")             # skips adapters
            await pilot.pause()
            landed = wizard.step
            await pilot.press("left")              # and back the same way
            await pilot.pause()
            return landed, wizard.step

    landed, back = asyncio.run(drive())
    assert landed == STEPS.index("recap"), STEPS[landed]
    assert back == STEPS.index("hosts"), STEPS[back]


def test_the_theme_setting_repaints_the_app():
    """F10 offers dark / light / auto, and choosing one has to be visible immediately.

    Textual resolves CSS variables when it *parses*, so the Python side follows on the
    next draw by itself — everything reads `theme.X` at draw time — while the stylesheet
    does not until it goes round again. A setting that saves and changes nothing on screen
    is the same as a setting that does not work.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import config, theme
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.settings import OPTIONS, SettingsScreen

    option = next(o for o in OPTIONS if o.attr == "theme")
    assert option.choices == ("auto", "dark", "light"), option.choices
    assert option.section == "APPEARANCE", option.section

    async def switch() -> tuple[str, str, str]:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(96, 30)) as pilot:
            await pilot.pause()
            was = app.get_css_variables()["zc-panel"]

            screen = SettingsScreen()
            app.push_screen(screen)
            await pilot.pause()
            # Through the pane's own save path, not by calling `theme.use` — the question
            # is whether choosing it in the UI repaints, not whether the palette can move.
            screen._save("theme", "light")
            await settle(pilot)
            # The screen *underneath* the pane, which is the whole point: reported as "it
            # only applies to the F10 panel — going back to the explorer it still has the
            # old theme, I have to quit and relaunch".
            underneath = str(app.screen_stack[-2].styles.background)
            app.pop_screen()
            await settle(pilot)
            # Read off the parsed stylesheet rather than off the palette: the question is
            # whether the CSS went round again.
            painted = next(
                str(rule.styles.background.hex).upper()
                for rule in app.stylesheet.rules
                if ".pane-modal" in str(rule.selector_names) and rule.styles.background)
            return (was, painted, theme.active(), underneath,
                    str(app.screen.styles.background))

    saved = config.load().settings.theme
    try:
        before, after, active, underneath, back_on_top = asyncio.run(switch())
    finally:
        # This writes to the real config, like every other setting in the pane.
        cfg = config.load()
        cfg.settings.theme = saved
        config.save(cfg)
        theme.use("dark")

    assert before.upper() == theme.PALETTES["dark"]["PANEL"], before
    assert after.upper() == theme.PALETTES["light"]["PANEL"], after
    assert active == "light"

    # The view behind the pane, while the pane was open, and again once it closed.
    light = theme.PALETTES["light"]["PANEL"].lstrip("#")
    expected = f"Color({int(light[0:2], 16)}, {int(light[2:4], 16)}, {int(light[4:6], 16)})"
    assert underneath == expected, (
        f"the view behind the settings pane stayed {underneath} — it repainted the pane "
        "and nothing else")
    assert back_on_top == expected, back_on_top


def test_datastore_disks_collapse_to_one_line_per_vm():
    """A datastore holding a 17-disk VM buried the VM names under its disk lines.

    Collapsed, each VM is one row that still answers the datastore page's question: how
    many of this VM's disks are *here*, and how much space they take.
    """
    from types import SimpleNamespace

    from pyVmomi import vim

    from zcli_vsphere.tui.detail import DetailScreen

    def disk(store, gb):
        return SimpleNamespace(
            backing=SimpleNamespace(fileName=f"[{store}] vcsa/vcsa.vmdk"),
            capacityInKB=gb * 1024 * 1024,
            deviceInfo=SimpleNamespace(label=f"Hard disk {gb}"),
            unitNumber=0,
            controllerKey=1000,
        )

    # A mounted ISO whose file is on *this* datastore — real pyVmomi types, so the
    # attachment and label paths run for real, not a stub that would hide a regression.
    def iso(store, name):
        return vim.vm.device.VirtualCdrom(
            backing=vim.vm.device.VirtualCdrom.IsoBackingInfo(fileName=f"[{store}] iso/{name}.iso"),
            connectable=vim.vm.device.VirtualDevice.ConnectInfo(connected=True),
            deviceInfo=vim.Description(label="CD/DVD drive 1"),
        )

    # Two disks here, one parked on another datastore — the straddling case — plus an ISO
    # this datastore holds: the reason a share with none of the VM's disks still lists it.
    disks = [disk("NFS-01", 40), disk("NFS-01", 60), disk("NFS-02", 10)]
    cdroms = [iso("NFS-01", "photon")]

    screen = DetailScreen.__new__(DetailScreen)
    screen.row = {"name": "NFS-01"}
    screen._attached_rows = lambda: [{"name": "vcsa", "moref": "vm-1"}]
    screen._load_devices = lambda rows: None
    screen._disks_for = lambda vm: disks
    screen._cdroms_for = lambda vm: cdroms

    screen._disks_expanded = False
    collapsed = screen._datastore_vms()
    assert len(collapsed) == 1, "a collapsed VM must be exactly one row"
    text = collapsed[0][1].plain
    assert "2 of 3 disks" in text, f"straddling VM should say so: {text!r}"
    assert "100 GB here" in text, f"only the disks on this datastore count: {text!r}"
    assert "1 ISO here" in text, f"an ISO on this datastore is counted too: {text!r}"

    # Deliberately NOT stubbing _disk_line / _cdrom_line: the previous version of this test
    # did, and that is exactly why nobody noticed when the method disappeared in a refactor.
    # Only the data source is faked; every rendering path under test is the real one.
    screen._disks_expanded = True
    expanded = screen._datastore_vms()
    assert len(expanded) == 1 + len(disks) + len(cdroms), "expanded shows every disk and ISO"

    rendered = " ".join(row[1].plain for row in expanded)
    assert "40 GB" in rendered and "60 GB" in rendered, "disks show their real size"
    assert "NFS-01" in rendered and "NFS-02" in rendered, "and which datastore holds them"
    assert "cdrom1" in rendered and "photon.iso" in rendered, "the ISO is shown, not hidden"


def test_vm_consumed_memory_is_not_on_the_usage_gradient():
    """A VM using all of its configured memory is the steady state, not a warning.

    The gradient means "closer to red is worse". That holds for CPU, active memory and
    storage; it does not hold for a VM's consumed memory, which sits at 100% on every
    long-running guest. Always-on red stops carrying information.
    """
    from zcli_vsphere import theme

    # The gradient interpolates, so it returns lowercase hex rather than the constant.
    assert theme.gradient(100).lower() == theme.RED.lower()
    assert theme.gradient(100).lower() != theme.CYAN.lower(), "flat cyan must be distinct"


def test_vm_disk_counters_are_the_ones_a_vm_reports():
    """`disk.usage` returns nothing for a VM — it reports its virtual disks instead.

    Measured against the live vCenter: every VM reported 0 for `disk.usage.average` while
    `virtualDisk.write.average` reported real traffic. A permanently-zero row is worse
    than no row.
    """
    from zcli_vsphere.metrics import COUNTERS

    assert COUNTERS["vdisk.read"][0] == "virtualDisk.read.average"
    assert COUNTERS["vdisk.write"][0] == "virtualDisk.write.average"


def test_throughput_uses_the_unit_that_shows_it():
    """10 KB/s rendered as 0.01 MB/s is indistinguishable from idle."""
    from zcli_vsphere.pageview import _rate

    assert _rate(6) == "6 KB/s"
    assert _rate(0) == "0 KB/s"
    assert _rate(3820) == "3.73 MB/s"


def test_continued_rows_align_under_the_value_column():
    """A second address must sit under the first, not in the label column.

    A blank label means "full width, draws its own alignment" — the topology diagram needs
    that. A continued value needs the opposite, so it says so with `CONTINUED`.
    """
    from zcli_vsphere.tui.detail import DetailScreen
    from zcli_vsphere.tui.layout import CONTINUED

    screen = DetailScreen.__new__(DetailScreen)
    screen._alarm_block = lambda: []
    screen._blocks = lambda: [
        ("VMWARE TOOLS", [
            ("addresses", "10.60.60.40/26", None),
            (CONTINUED, "192.168.1.40/26", None),
        ])
    ]

    lines = [line for line in screen._sections().plain.split("\n") if "/26" in line]
    assert len(lines) == 2
    assert lines[0].index("10.60.60.40") == lines[1].index("192.168.1.40"), (
        f"addresses are not aligned:\n{lines[0]!r}\n{lines[1]!r}"
    )


def test_copy_menu_offers_the_values_worth_pasting():
    """IPs, MACs and hostnames are what get retyped into SSH commands and tickets.

    Against `pageview.copyables` rather than a `DetailScreen`: this used to build a screen
    with `__new__` to reach a private method on it, which is the shape of the problem the
    three list screens had — all of them constructed one of these to get a list of strings.
    """
    from zcli_vsphere import pageview

    row = {
        "tag": "vm",
        "name": "zbox-01",
        "path": "/Datacenter/vm/zbox-01",
        "moref": "vm-42",
        "guest.ipAddress": "10.60.60.60",
        "guest.hostName": "zbox-01.zcli-qa.zpod.io",
        "config.uuid": "4218-133a",
        "obj": None,
    }

    items = dict(pageview.copyables(None, row))
    assert items["ip address"] == "10.60.60.60"
    assert items["dns name"] == "zbox-01.zcli-qa.zpod.io"
    assert items["moref"] == "vm-42"
    # An address is what you reach for; a moref is what a script already has.
    labels = [label for label, _v in pageview.copyables(None, row)]
    assert labels.index("ip address") < labels.index("moref")


def test_copy_menu_never_offers_a_blank_or_duplicate():
    """Copying an empty string silently puts nothing on the clipboard and claims success."""
    from zcli_vsphere import pageview

    row = {
        "tag": "vm", "name": "zbox-01", "path": "/dc/vm/zbox-01", "moref": "vm-42",
        "guest.ipAddress": "", "guest.hostName": None, "config.uuid": "", "obj": None,
    }

    values = [value for _label, value in pageview.copyables(None, row)]
    assert all(value.strip() for value in values), "a blank value must not be offered"
    assert len(values) == len(set(values)), "the same value must not appear twice"


def test_footers_do_not_advertise_keys_that_do_nothing():
    """The Template Manager's footer listed a, e, R, S, F and D. None of them existed.

    This is the third time a footer promised a key nothing bound — the tree's arrow keys,
    then both managers — so the rule is a test rather than a habit.

    It used to visit two screens and check one widget class, which is how it went on
    passing while the explorer advertised `g` that nothing bound and the identifier line
    offered `y` and `Y` on every screen in the app, years after Ctrl+Y replaced them. It
    walks every reachable screen now, and the app's own bindings are read from the app
    rather than kept as a list here — a list of "keys that work anywhere" is one more
    thing to go stale.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui import actions as action_table
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.widgets import KeyHints

    spelled = {"q/esc": "escape", "esc": "escape", "q/esc/←": "escape", "^Y": "ctrl+y",
               # The older spellings, so a footer that slips back to one still resolves —
               # the spelling itself is held to `q/esc` by test_footers_spell_keys_one_way.
               "esc/q": "escape", "esc/q/←": "escape",
               "^A": "ctrl+a", "^K": "ctrl+k", "^E": "ctrl+e", "^T": "ctrl+t",
               "^S": "ctrl+s", "^F": "ctrl+f", "^O": "ctrl+o", "F9": "f9", "F10": "f10",
               "F12": "f12", "?": "question_mark", "⏎": "enter", "→←": "right",
               "↑↓": "up", "PgUp/PgDn": "pagedown", "+ -": "plus", "/": "slash",
               # Keys handled by the focused widget rather than by a binding: a table
               # moves its own cursor, an input takes its own text.
               "type": None, "click a heading to sort": None, "click": None}
    # Multi-key hints: every key in them must work.
    grouped = {"H V S N": ("H", "V", "S", "N"), "y  Y": ("y", "Y"),
               "tab": ("tab",), "space": ("space",)}

    def bound_keys(screen, app) -> set[str]:
        """Every key this screen can actually receive.

        Three sources, because a key reaches the operator through any of them: the app,
        the screen, and the widgets currently on it — `Enter` on the explorer is bound by
        the tree, not by the screen around it, and a footer that names it is telling the
        truth.
        """
        sources = [type(app), *type(screen).__mro__]
        sources += [t for widget in screen.query("*") for t in type(widget).__mro__]
        keys = set()
        for source in sources:
            for binding in getattr(source, "BINDINGS", []) or []:
                key = getattr(binding, "key", binding if isinstance(binding, str) else "")
                keys.update(k.strip() for k in str(key).split(","))
        # The actions pane binds its letters from the action table rather than as
        # Bindings — but only *inside* that pane. Adding them everywhere made this test
        # blind to the fault it exists for: `g` is an object action, so the explorer's
        # footer promising `g related` looked bound while nothing on that screen bound it.
        if type(screen).__name__ == "ActionScreen":
            keys.update(action.key
                        for group in action_table.ACTIONS.values() for action in group)
        return keys

    async def check() -> list[str]:
        missing: list[str] = []
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)

            # Every surface with a footer, reached the way an operator reaches it.
            journeys = [
                [],                        # the explorer
                ["2"], ["3"], ["4"], ["5"], ["6"],   # the view bar
                ["ctrl+t"], ["ctrl+e"], ["f10"], ["f12"],
                ["enter"],                 # a detail page
            ]
            for keys in journeys:
                app.pop_screen() if len(app.screen_stack) > 2 else None
                for key in keys:
                    await pilot.press(key)
                await settle(pilot)
                screen = app.screen
                bound = bound_keys(screen, app)
                for hints in screen.query(KeyHints):
                    for advertised, _label in hints._hints:
                        for part in grouped.get(advertised, (advertised,)):
                            name = spelled.get(part, part)
                            if name is None:
                                continue
                            if name not in bound and part not in bound:
                                missing.append(
                                    f"{type(screen).__name__} (via {keys or 'start'}): "
                                    f"{advertised}")
        return missing

    missing = asyncio.run(check())
    assert not missing, f"footers advertise keys nothing binds: {sorted(set(missing))}"


def test_the_identifier_line_offers_no_keys_of_its_own():
    """It ended with `y yank path  Y yank moref` on every screen that shows it.

    Nothing had bound either since Ctrl+Y replaced them with a pane listing everything
    copyable — and on Advanced Search, whose filter box is always focused, pressing either
    just typed a letter into it. The footer of every one of those screens already names
    `^Y identifiers`; a hint that appears twice is a hint that goes stale in one of the
    two places.
    """
    from zcli_vsphere.tui.widgets import IdLine

    line = IdLine()
    line.set_object("vm-101", "/dc/vm/zbox-01")
    rendered = line.render().plain

    assert "vm-101" in rendered and "/dc/vm/zbox-01" in rendered
    for gone in ("yank", "y ", "Y "):
        assert gone not in rendered.replace("/dc/vm/zbox-01", ""), (
            f"{gone!r} is still advertised on the identifier line: {rendered!r}")


def test_the_help_overlay_only_names_keys_that_exist():
    """Same rule as the footers, for the one screen whose entire job is telling you what
    the keys are.

    It had drifted: after operations moved behind `x`, the overlay still listed `p` `o`
    `s` `k` `c` `l` `m` `D` as if they worked on the object view. They are accelerators
    inside the actions pane, and the section now says so — which this checks by accepting
    an action's key as bound.
    """
    from zcli_vsphere.tui import actions as action_table
    from zcli_vsphere.tui.help import SECTIONS

    bound: set[str] = set()
    for module in _tui_modules():
        for screen in vars(module).values():
            for binding in getattr(screen, "BINDINGS", []) or []:
                key = getattr(binding, "key", "")
                bound.update(k.strip() for k in key.split(","))
    # Every letter inside the actions pane, which binds them from the action table rather
    # than as Bindings. Through `for_row`, because the entries offered on every type are
    # appended there rather than repeated in each table.
    bound.update(action.key for group in action_table.ACTIONS.values() for action in group)
    bound.update(action.key for action in action_table.for_row({"tag": "vm"}))

    spelled = {"Ctrl+K": "ctrl+k", "Ctrl+E": "ctrl+e", "Ctrl+T": "ctrl+t",
               "Ctrl+Y": "ctrl+y", "Ctrl+F": "ctrl+f", "^F": "ctrl+f",
               # Textual lowercases the function keys; the overlay shows them as printed
               # on the keyboard.
               "F9": "f9", "F10": "f10", "F12": "f12",
               "Esc": "escape", "Enter": "enter", "Space": "space", "Tab": "tab",
               "?": "question_mark", "→ ←": "right", "y  Y": "y",
               # Textual spells it `slash`; the overlay shows the key an operator presses.
               "/": "slash"}

    missing = []
    for _heading, rows in SECTIONS:
        for advertised, _label in rows:
            if not advertised:
                continue  # a continuation line, not a key
            name = spelled.get(advertised, advertised)
            for part in name.split():
                if part not in bound:
                    missing.append(advertised)
                    break

    assert not missing, f"the help overlay names keys nothing binds: {missing}"


def _tui_modules():
    import importlib
    import pkgutil

    import zcli_vsphere.tui as package

    return [importlib.import_module(f"zcli_vsphere.tui.{m.name}")
            for m in pkgutil.iter_modules(package.__path__)]


def test_toggle_leaves_enter_to_the_form():
    """A Toggle that binds Enter silently disarms the submit of the form it sits in."""
    from zcli_vsphere.tui.widgets import Toggle

    keys = {k.strip() for b in Toggle.BINDINGS for k in b.key.split(",")}
    assert "space" in keys
    assert "enter" not in keys, "Enter belongs to the form, not to the toggle"


def test_managers_return_to_the_dashboard_on_q():
    """`q` in a manager used to quit the app: they are switched to, not pushed, so the
    app saw the root screen and exited."""
    from zcli_vsphere.tui.envs import EnvScreen
    from zcli_vsphere.tui.templates import TemplateScreen

    for cls in (TemplateScreen, EnvScreen):
        keys = {k.strip() for b in cls.BINDINGS for k in b.key.split(",")
                if b.action == "leave"}
        assert "q" in keys, f"{cls.__name__} must handle q itself"




def test_host_services_expose_state_and_policy_separately():
    """Running now and coming back after a reboot are different facts.

    Starting SSH without setting its policy leaves it off again after the next reboot,
    which is the classic "I enabled SSH and it went away" surprise.
    """
    from zcli_vsphere import ops

    running_only = ops.Service(key="TSM-SSH", label="SSH", running=True, policy="off")
    assert running_only.running and not running_only.enabled

    for policy in ("on", "automatic"):
        assert ops.Service(key="x", label="x", running=False, policy=policy).enabled


def test_service_keys_accept_govc_names_and_aliases():
    """govc takes `TSM-SSH`; nobody remembers that, so `ssh` works too."""
    from zcli_vsphere import ops

    assert ops.service_key("ssh") == "TSM-SSH"
    assert ops.service_key("TSM-SSH") == "TSM-SSH"
    assert ops.service_key("shell") == "TSM"
    assert ops.service_key(None) == "TSM-SSH", "SSH is the default, as it is what gets asked for"
    # An unknown key passes through so the host can be the one to reject it.
    assert ops.service_key("weirdd") == "weirdd"


def test_service_screen_offers_every_operation():
    """They live in the actions pane now rather than on five letters that mean other things
    two screens away — `e` and `d` are edit and delete everywhere else in the app."""
    from zcli_vsphere.tui.services import ServiceScreen

    methods = {method for _key, _label, method in ServiceScreen.OPERATIONS}
    assert methods == {"action_start", "action_stop", "action_restart",
                       "action_enable", "action_disable"}
    assert "x" in {b.key for b in ServiceScreen.BINDINGS}
    for method in methods:
        assert callable(getattr(ServiceScreen, method, None)), method


def test_no_snapshot_surface_remains_anywhere():
    """The feature was removed from both surfaces, not just hidden in one."""
    from zcli_vsphere import ops
    from zcli_vsphere.cli import app

    for gone in ("snapshot_create", "snapshot_revert", "snapshot_remove", "snapshot_remove_all"):
        assert not hasattr(ops, gone), f"{gone} should have been removed"

    groups = {g.name for g in app.registered_groups}
    assert "snap" not in groups, "the snap command group should be gone"


def test_sync_progress_line_uses_fields_progress_actually_has():
    """The first sync died with `'Progress' object has no attribute 'stage'`.

    The formatting lived in a closure inside a worker thread, so an invented field only
    surfaced as a failed transfer. It is a plain function now, and this pins it to the
    real dataclass.
    """
    from zcli_vsphere.importer import Progress
    from zcli_vsphere.tui.templates import progress_line

    progress = Progress(total=1000, sent=250, method="stream", item="disk-0.vmdk")
    line = progress_line("zbox-13.6", progress)

    assert "zbox-13.6" in line
    assert "disk-0.vmdk" in line
    assert "25%" in line
    assert "stream" in line


def test_ovf_secrets_are_masked_in_the_editor_too():
    """The catalog sheet masked passwords; the form that edits them must agree."""
    from zcli_vsphere.tui.templates import _is_secret

    assert _is_secret("guestinfo.password")
    assert _is_secret("admin_SECRET")
    assert not _is_secret("guestinfo.hostname")


def test_delete_and_unsync_are_different_operations():
    """`d` removes the local catalog entry; `u` removes the copy on the vCenter.

    Conflating them is how you either lose a recipe you wanted to keep or leave a
    gigabyte behind on a lab you thought you had cleaned.
    """
    from zcli_vsphere.tui.templates import TemplateScreen

    actions = {b.key: b.action for b in TemplateScreen.BINDINGS}
    assert actions.get("d") == "delete"
    # Removing the copy on the vCenter is an operation, so it lives in the actions pane —
    # with a label that says which one it is, since the distinction is the whole point.
    unsync = [op for op in TemplateScreen.OPERATIONS if op[2] == "action_unsync"]
    assert unsync, "unsync must still be reachable"
    assert "vCenter" in unsync[0][1], unsync


def test_unsync_refuses_when_linked_clones_depend_on_the_template():
    """A linked clone's disks live inside the template, so this is not a confirmable risk.

    Same refusal force-sync already makes, for the same reason.
    """
    import inspect

    from zcli_vsphere import importer

    source = inspect.getsource(importer.unsync_template)
    assert "linked_clone_dependents" in source
    assert "Destroy_Task" in source
    # The guard has to come first, or the check runs after the damage.
    assert source.index("linked_clone_dependents") < source.index("Destroy_Task")


def test_progress_bar_formats_fractional_percentages():
    """vCenter reports task progress as an int; a transfer reports 27.808992192."""
    from zcli_vsphere.tui.panes import progress_bar

    assert "28%" in progress_bar(27.808992192).plain
    assert "27.80" not in progress_bar(27.808992192).plain
    assert "100%" in progress_bar(100).plain
    assert "  0%" in progress_bar(0).plain


def test_sync_jobs_survive_leaving_the_screen():
    """A worker owned by a screen dies with it, and dying mid-lease leaves a half-imported
    VM. The registry lives on the app for that reason."""
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    app = ZcliApp(DemoSession())
    assert hasattr(app, "sync_jobs"), "the registry belongs to the app, not a screen"

    job = app.sync_jobs.start("zbox-13.6", "cloud")
    assert app.sync_jobs.busy_with("zbox-13.6", "cloud")
    assert job.running

    job.state = "done"
    assert not app.sync_jobs.busy_with("zbox-13.6", "cloud")
    assert app.sync_jobs.running() == []


def test_several_templates_can_sync_at_once():
    """The point of moving status onto the row: one status line can only describe one."""
    from zcli_vsphere.tui.jobs import Registry

    registry = Registry()
    registry.start("a", "cloud")
    registry.start("b", "cloud")
    assert len(registry.running()) == 2

    registry.jobs[("a", "cloud")].state = "failed"
    assert [j.template for j in registry.running()] == ["b"]


def test_one_template_syncing_to_two_vcenters_is_two_jobs():
    """A template is pushed to several environments, and each push is its own transfer.

    Keyed by the template name alone, the second `start` replaced the first: its worker
    went on copying into a job the screen could no longer find, so the bar vanished from
    the row while a gigabyte was still moving, `running()` stopped listing it, and the
    "a job just finished" reload fired early. The Template Manager also drew one
    environment's progress on another's column and refused the second sync outright.
    """
    from zcli_vsphere.tui.jobs import Registry

    registry = Registry()
    first = registry.start("zbox-13.6", "cloud")
    second = registry.start("zbox-13.6", "zcli-qa")

    assert first is not second, "the second push replaced the first"
    assert len(registry.running()) == 2
    assert registry.get("zbox-13.6", "cloud") is first
    assert registry.get("zbox-13.6", "zcli-qa") is second

    first.percent = 41.2
    assert registry.get("zbox-13.6", "zcli-qa").percent == 0.0, (
        "one environment's progress was drawn on another's row")

    first.state = "done"
    assert not registry.busy_with("zbox-13.6", "cloud")
    # And the refusal is per environment: the other vCenter never had this template.
    assert registry.busy_with("zbox-13.6", "zcli-qa")
    assert not registry.busy_with("zbox-13.5", "cloud")


def test_cluster_hosts_come_back_sorted_by_name():
    """The per-host table is read by comparing one host against another down the column.

    The collector's order is not defined, so it was only sorted by luck — and a list that
    reorders itself between refreshes is unreadable.

    Called rather than read. The source-scanning version asserted that the word `sorted(`
    appeared somewhere in the function, and went on passing with `reverse=True` added to
    the very call it was pointing at. The shared fixture deliberately carries no managed
    objects — a `_Ref` that is not a real `vim.HostSystem` makes pages fail in new ways —
    so this builds the two things `cluster_metrics` reads and leaves that alone.
    """
    import pytest as _pytest

    from zcli_vsphere import metrics

    class Session:
        def cached(self, _tag, builder=None):
            return [
                {"moref": f"host-{n}", "name": name, "obj": object(),
                 "path": f"/dc/host/cl01/{name}"}
                # Deliberately out of order, and mixed case: the key lowercases.
                for n, name in enumerate(("esxi13", "Esxi11", "esxi12"))
            ]

    with _pytest.MonkeyPatch.context() as patch:
        patch.setattr(metrics, "sample_entities", lambda *a, **k: {})
        result = metrics.cluster_metrics(Session(), {"path": "/dc/host/cl01"})

    # Each entry is (name, sample, capacity, memory) — the name is what the column shows.
    names = [entry[0] for entry in result.hosts]
    assert names == ["Esxi11", "esxi12", "esxi13"], f"not sorted by name: {names}"


def test_explorer_sorts_children_by_name_with_containers_first():
    """Hosts before vApps under a cluster, VMs by name under a host."""
    from zcli_vsphere.objects import TYPES

    rows = [
        {"tag": "vm", "name": "zbox-02"},
        {"tag": "vm", "name": "Alpha"},
        {"tag": "h", "name": "esxi13"},
        {"tag": "h", "name": "esxi11"},
    ]
    rows.sort(key=lambda r: (not TYPES[r["tag"]].container, r.get("name", "").lower()))

    assert [r["name"] for r in rows] == ["esxi11", "esxi13", "Alpha", "zbox-02"], (
        "containers first, then everything by name, case-insensitively"
    )


def test_cluster_vm_list_is_sorted_by_name():
    """You arrive at a cluster knowing a VM name far more often than knowing its host."""
    import inspect

    from zcli_vsphere import pageview

    source = inspect.getsource(pageview.vm_list_rows)
    assert 'key=lambda r: r.get("name", "").lower()' in source
    # Grouping by host would answer a question the per-host table already answers.
    assert "sorted(rows" in source


def test_a_cluster_shows_vm_names_in_full_and_drops_columns_instead():
    """The name was cut at twenty-five characters by a slice, on a pane with room for
    forty. Where the pane genuinely cannot hold every column the columns give way from the
    right — the host is in the table above, and a name is what you arrive here knowing."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import pageview
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    long_name = "vcfinstaller.vcf910latest.zpod.io"  # 33, past the old cut
    session = DemoSession()
    cluster = session.cached("cl")[0]
    hosts = {r["moref"] for r in session.cached("h")}
    vm = next(r for r in session.cached("vm")
              if getattr(r.get("runtime.host"), "_moId", None) in hosts)
    # The demo rows are a module-level table shared by every DemoSession, so this borrows
    # a name and gives it back — leaving it renamed changed what other tests snapshot.
    original = vm["name"]
    vm["name"] = long_name

    # The rest of the cluster page needs a live managed object; this block does not.
    async def render(width: int) -> str:
        app = ZcliApp(session)
        async with app.run_test(size=(width, 40)) as pilot:
            await pilot.pause()
            app.push_screen(DetailScreen(cluster))
            await settle(pilot)
            rows, _agents = pageview.cluster_vm_rows(
                app.session, cluster,
                width=app.screen.content_width() - 3 - 16 - 2)
            return "\n".join(line.plain for _label, line, _style in rows)

    try:
        wide, narrow = asyncio.run(render(200)), asyncio.run(render(100))
    finally:
        vm["name"] = original

    assert long_name in wide, "a wide pane shows the whole name"
    assert "vCPU" in wide, "and every column beside it"
    assert long_name in narrow, "a narrow one still shows the whole name"
    assert "vCPU" not in narrow, "having dropped the columns instead"


def test_vapp_heading_is_not_title_cased():
    """`"VAPPS".title()` is `Vapps`. vApp is a product name, not a word."""
    from zcli_vsphere.objects import TYPES

    assert TYPES["va"].title == "vApps"
    # Everything else still gets title case for free.
    assert TYPES["vm"].title == "Virtual Machines"
    assert TYPES["ds"].title == "Datastores"


def test_cluster_children_are_ordered_by_type_then_name():
    """Hosts, then resource pools, then vApps, then every VM — each group by name.

    The order comes from the hierarchy table itself rather than a second rule sitting
    beside it, so changing the shape changes the order with it.
    """
    from zcli_vsphere.objects import HIERARCHIES

    order = HIERARCHIES["hosts"]["cl"]
    assert order == ("h", "rp", "va", "vm")

    rows = [
        {"tag": "vm", "name": "zbox"}, {"tag": "vm", "name": "Alpha"},
        {"tag": "va", "name": "app1"}, {"tag": "rp", "name": "Resources"},
        {"tag": "h", "name": "esxi13"}, {"tag": "h", "name": "esxi11"},
    ]
    rows.sort(key=lambda r: (order.index(r["tag"]), r.get("name", "").lower()))
    assert [r["name"] for r in rows] == [
        "esxi11", "esxi13", "Resources", "app1", "Alpha", "zbox",
    ]


def test_vms_hang_off_the_cluster_not_the_host():
    """DRS moves a VM between hosts; the cluster is the stable place for it.

    Which host it is on right now is a column on the row, not its position in the tree.

    A host is a leaf in the Hosts & Clusters lens — that lens is about compute, and a host
    that opened onto anything read as though it contained it. Its one belonging, the
    standard vSwitch that exists once per host, is a networking concern: it hangs off the
    host in the *networks* lens, not here.
    """
    from zcli_vsphere.objects import HIERARCHIES

    assert "vm" in HIERARCHIES["hosts"]["cl"]
    # A host is a leaf here: it is not a key in the hosts hierarchy at all.
    assert "h" not in HIERARCHIES["hosts"]
    # The per-host standard switch lives in the networks lens, under its host.
    assert HIERARCHIES["networks"]["h"] == ("vss",)


def test_agent_vms_are_recognised_through_the_api():
    """vCLS VMs report managedBy = ("VirtualCenter", "vcls-entity") on the real vCenter.

    Matching on a "vCLS-" name prefix would break on a renamed agent and, worse, would
    hide a workload VM that happened to be named that way.
    """
    from types import SimpleNamespace

    from zcli_vsphere.objects import VM_PROPS, is_agent

    assert "config.managedBy" in VM_PROPS, "it has to be collected to be usable"

    managed = SimpleNamespace(extensionKey="VirtualCenter", type="vcls-entity")
    assert is_agent({"tag": "vm", "config.managedBy": managed})
    assert not is_agent({"tag": "vm", "config.managedBy": None})
    assert not is_agent({"tag": "vm", "name": "vCLS-lookalike"})
    # A host is never an agent VM, whatever else it carries.
    assert not is_agent({"tag": "h", "config.managedBy": managed})


def test_agents_are_hidden_only_in_hosts_and_clusters():
    """They are infrastructure in a "what runs where" view and inventory in a "show me
    everything" view. Hiding them in both would make them unreachable."""
    import inspect

    from zcli_vsphere.tui.app import ExplorerScreen

    source = inspect.getsource(ExplorerScreen._index)
    assert 'self.lens == "hosts"' in source and "is_agent(row)" in source
    # And it is a setting, not a hard rule — F10 turns it off.
    assert "hide_agent_vms" in source


def test_hidden_agents_are_counted_on_the_cluster_page():
    """"5 VMs" when vCenter says 7 is a discrepancy the reader has to explain away.

    Still read out of the source, and that is a fixture problem rather than a preference:
    the demo cluster resolves to no hosts and no VMs — its own snapshot shows `hosts 0` —
    so the heading this is about never renders. Driving it needs a cluster fixture with
    members, which is worth having and is not this test's job to invent.
    """
    import inspect

    from zcli_vsphere.tui.detail import DetailScreen

    assert "agent VMs hidden" in inspect.getsource(DetailScreen._cluster_blocks)


def test_root_resource_pool_is_recognised_by_its_parent():
    """Every cluster carries a pool named "Resources" that *is* the cluster.

    Its parent is the compute resource; a pool somebody created is parented by another
    pool. Matching on the name would hide a user pool that happened to be called that.
    """
    from pyVmomi import vim

    from zcli_vsphere.objects import is_root_pool

    cluster = vim.ClusterComputeResource("domain-c9")
    assert is_root_pool({"tag": "rp", "name": "Resources", "parent": cluster})
    # A standalone host's root pool is the same shape.
    assert is_root_pool({"tag": "rp", "name": "Resources",
                         "parent": vim.ComputeResource("domain-s1")})

    # A pool someone made, even if they named it Resources.
    assert not is_root_pool({"tag": "rp", "name": "Resources",
                             "parent": vim.ResourcePool("resgroup-10")})
    assert not is_root_pool({"tag": "cl", "parent": cluster})


def test_root_pool_stays_in_the_inventory():
    """It is hidden from the tree, not removed: it is the pool sync and deploy
    auto-select when a cluster has no others, and filtering it out of the rows would make
    `template sync` fail with "this environment has no resource pool"."""
    import inspect

    from zcli_vsphere import inventory
    from zcli_vsphere.tui.app import ExplorerScreen

    assert "is_root_pool" not in inspect.getsource(inventory)
    assert "is_root_pool(row)" in inspect.getsource(ExplorerScreen._index)


def _template_screen(names):
    """A TemplateScreen with just enough state to exercise selection."""
    from zcli_vsphere import config
    from zcli_vsphere.tui.templates import TemplateScreen

    screen = TemplateScreen.__new__(TemplateScreen)
    screen.selected = set()
    screen._templates = [config.Template(name=n, url="https://x/y.ova") for n in names]
    return screen


def test_an_ovf_property_and_its_field_share_a_line_and_a_column():
    """Reported: the deploy form put the key on one line and its box on the next.

    Eight properties then filled sixteen lines, and a form that is one decision — hostname,
    address, gateway, DNS — read as a list of unrelated boxes. Every other form in this app
    puts the label left and the field right in a `.field` row; this one had never been
    converted, and the catalog's own property sheet had been.

    The column is measured from the keys and capped, and the colon is what makes a column
    of keys read as a column of questions rather than two lists side by side. `Toggle` and
    `Choice` render a leading space of their own, so they carry no left padding where a
    text field does — equal padding put their first cell one to the right of every input's.
    """
    import asyncio

    from textual.widgets import Input

    from tests.pilot import settle
    from zcli_vsphere import config
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.templates import PropertyForm

    def _prop(key, **kw):
        return config.OvfProperty(key=key, type="string", user_configurable=True, **kw)

    template = config.Template(
        name="zbox-13.6", url="https://x/y.ova",
        properties=[_prop("guestinfo.hostname"), _prop("guestinfo.ipaddress"),
                    config.OvfProperty(key="guestinfo.ssh_enabled", type="boolean",
                                       user_configurable=True),
                    config.OvfProperty(key="guestinfo.disk_mode", type="string",
                                       user_configurable=True,
                                       choices=["thin", "thick"])])

    async def measure():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 34)) as pilot:
            await settle(pilot)
            app.push_screen(PropertyForm(template))
            await settle(pilot)
            rows = []
            for holder in app.screen.query(".field"):
                label = next(iter(holder.query(".flabel")))
                field = next(w for w in holder.children if w is not label)
                # Where the *eye* sees the field start, which is not the content box:
                # `Toggle` and `Choice` render a leading space inside theirs, so the two
                # kinds line up on screen at different content offsets.
                drawn = "" if isinstance(field, Input) else str(field.render())
                inset = len(drawn) - len(drawn.lstrip())
                rows.append((str(label.render()), label.region,
                             field.content_region.x + inset, isinstance(field, Input)))
            return rows

    rows = asyncio.run(measure())
    assert len(rows) == 4, rows

    # One line each: the label and its field share a row, so four properties are four rows.
    for text, label_region, _field, _is_input in rows:
        assert label_region.height == 1, text
        assert text.rstrip().endswith(":"), f"no colon pairing the key with its field: {text!r}"

    # And every field starts in the same column, whatever kind of widget it is.
    starts = {start for _t, _l, start, _i in rows}
    assert len(starts) == 1, f"fields start in {len(starts)} different columns: {starts}"

    # The keys are padded to one width, so the colons line up too.
    colons = {text.index(":") for text, _l, _f, _i in rows}
    assert len(colons) == 1, f"colons in {len(colons)} different columns: {colons}"


def test_deploy_from_the_catalog_uses_the_template_in_hand():
    """Reported: `x` then `d` on a template asked *which template*.

    Every other operation on that screen applies to `_targets()` — the selection, or the
    row under the cursor — and this one alone ignored both and opened a picker over the
    whole catalog. A pane opened on a row and then asking which row reads as a pane that
    lost the row, and the answer was on screen behind it.

    The picker is still right when the question is real: several templates selected, or a
    template that is not on this vCenter to deploy from.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import config
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.deploy import DeployForm
    from zcli_vsphere.tui.detail import ChildPicker
    from zcli_vsphere.tui.templates import TemplateScreen

    # `zbox-13.6` is in the demo's synced folder; `zbox-99.9` is catalogued and not synced.
    config.save(config.Config(templates={
        name: config.Template(name=name, url=f"https://x/{name}.ova")
        for name in ("zbox-13.6", "zbox-99.9")}))

    async def deploy(cursor: str, selected: set[str] | None = None):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 36)) as pilot:
            await settle(pilot)
            app.push_screen(TemplateScreen())
            await settle(pilot)
            screen = app.screen
            screen._current = lambda: next(
                t for t in screen._templates if t.name == cursor)
            screen.selected = set(selected or ())
            screen.action_deploy()
            await settle(pilot)
            return type(app.screen).__name__, getattr(app.screen, "row", {}).get("name")

    # The row under the cursor, straight to the form. No question asked.
    pane, name = asyncio.run(deploy("zbox-13.6"))
    assert pane == DeployForm.__name__, f"asked which template with one in hand: {pane}"
    assert name == "zbox-13.6", name

    # Catalogued but not on this vCenter: named, rather than a picker quietly offering a
    # different template than the one the operator was standing on.
    pane, _name = asyncio.run(deploy("zbox-99.9"))
    assert pane not in (DeployForm.__name__, ChildPicker.__name__), pane

    # Several selected and the question is genuine, so it is asked.
    pane, _name = asyncio.run(deploy("zbox-13.6", {"zbox-13.6", "zbox-99.9"}))
    assert pane == ChildPicker.__name__, pane


def test_template_selection_drives_sync_targets():
    """The catalog drew a checkbox gutter that nothing ever ticked.

    With a selection, S applies to all of it; without one, to the row under the cursor —
    so the common single-template case needs no selecting at all.
    """
    screen = _template_screen(["a", "b", "c"])
    screen._current = lambda: screen._templates[0]

    assert screen._targets() == ["a"], "no selection means the cursor row"

    screen.selected = {"a", "c"}
    assert screen._targets() == ["a", "c"], "a selection wins over the cursor"
    # Order follows the catalog, not the order things were ticked.
    screen.selected = {"c", "a"}
    assert screen._targets() == ["a", "c"]


def test_select_all_toggles_both_ways():
    """One key for select-all and clear: with everything ticked, A is how you untick."""
    screen = _template_screen(["a", "b"])
    screen.reload = lambda: None

    screen.action_select_all()
    assert screen.selected == {"a", "b"}
    screen.action_select_all()
    assert screen.selected == set()


def test_selection_survives_a_reload():
    """Rows are keyed by template name, not index: the table is rebuilt on every tick
    while a sync runs, and an index-based selection would drift under the transfer."""
    screen = _template_screen(["a", "b"])
    screen.selected = {"b"}
    assert screen._gutter("b").plain == "[x]"
    assert screen._gutter("a").plain == "[ ]"


def test_arrow_keys_actually_work_on_every_node():
    """Pressing them, not asserting the bindings exist.

    The binding test passed while left-arrow raised `AttributeError: no attribute
    'get_node_line'` on any leaf — a method Textual does not have. A test that checks a
    key is *bound* says nothing about whether it works.
    """
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def walk() -> None:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            # Open the tree fully, then sweep it with every navigation key. Any handler
            # that raises fails the test, because Textual re-raises inside run_test.
            for key in ("right", "right", "right", "right", "right", "right"):
                await pilot.press(key)
            await pilot.pause()
            for key in ("down", "down", "down", "left", "left", "left", "left",
                        "up", "right", "space", "left", "left"):
                await pilot.press(key)
                await pilot.pause()

    asyncio.run(walk())


def test_type_marker_is_the_same_width_either_way():
    """A tree must not reflow when the setting changes."""
    from zcli_vsphere.objects import TYPES
    from zcli_vsphere.tui.widgets import type_marker

    for tag in TYPES:
        assert len(type_marker(tag, True).plain) == 4, tag
        assert len(type_marker(tag, False).plain) == 4, tag


def test_icons_come_from_the_stable_nerd_font_range():
    """Font Awesome (U+F000–U+F2FF) has been in every Nerd Font release since v1.

    The Material Design icons everyone reaches for first were renumbered wholesale in the
    v2→v3 migration, so a glyph chosen from there renders as a box for anyone on the other
    side of that split.
    """
    from zcli_vsphere.objects import TYPES

    for tag, spec in TYPES.items():
        if not spec.icon:
            continue
        assert len(spec.icon) == 1, f"{tag} icon must be a single codepoint"
        assert 0xF000 <= ord(spec.icon) <= 0xF2FF, (
            f"{tag} uses U+{ord(spec.icon):04X}, outside the stable Font Awesome range"
        )


def test_every_type_is_distinguishable_without_icons():
    """The fallback has to carry the same information the glyphs do."""
    from zcli_vsphere.objects import TYPES

    icons = [s.icon for s in TYPES.values() if s.icon]
    assert len(icons) == len(set(icons)), "two types share a glyph"
    # Colour need not be unique — the three-letter tag disambiguates — but where one is
    # set it has to name a palette role that exists, or Rich renders the row unstyled and
    # silently. A role rather than a hex because the palette can change after this module
    # is imported: a hex written here came out in the dark theme's colours on a light one.
    from zcli_vsphere import objects, theme

    for tag, spec in TYPES.items():
        assert tag, "every type needs a tag for the icon-less fallback"
        if spec.colour:
            assert spec.colour in theme.PALETTES["dark"], f"{tag}: {spec.colour}"
            resolved = objects.tint(spec.colour)
            assert resolved.startswith("#") and len(resolved) == 7, f"{tag}: {resolved}"


def test_settings_round_trip_through_the_encrypted_store():
    """A settings screen you can lose changes in is worse than none."""
    from zcli_vsphere import config

    cfg = config.load()
    before = cfg.settings.icons
    try:
        cfg.settings.icons = not before
        config.save(cfg)
        assert config.load().settings.icons is (not before)
    finally:
        cfg.settings.icons = before
        config.save(cfg)


def test_f10_opens_settings_and_space_toggles():
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.settings import SettingsScreen

    async def check() -> tuple[bool, bool]:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(96, 30)) as pilot:
            await pilot.pause()
            await pilot.press("f10")
            await pilot.pause()
            assert isinstance(app.screen, SettingsScreen)
            # To the icons row by name rather than by position: the first row is whichever
            # option happens to be listed first, and space is for the toggles.
            rows = app.screen._options()
            app.screen.cursor = next(i for i, option in enumerate(rows)
                                     if getattr(option, "attr", "") == "icons")
            await pilot.pause()
            before = app.settings.icons
            await pilot.press("space")
            await pilot.pause()
            after = app.settings.icons
            # Put it back so the test leaves no trace in the real config.
            await pilot.press("space")
            await pilot.pause()
            return before, after

    before, after = asyncio.run(check())
    assert before is not after, "space must toggle the highlighted option"


def test_tree_rows_align_with_siblings_and_nest_under_parents():
    """Textual draws the expand arrow inside the row, so an expandable node's label starts
    two cells right of a leaf's at the same depth.

    Left alone, siblings do not line up — and a child lands level with its own parent,
    which is what made folder contents look like folder peers. Padding the leaves fixes
    both at once.
    """
    from rich.text import Text

    from zcli_vsphere.tui.app import indented

    leaf = indented(Text("f   datastore"), leaf=True)
    branch = indented(Text("f   vm"), leaf=False)

    # A leaf carries the two cells the branch spends on its arrow, so both start level.
    assert leaf.plain.startswith("  ")
    assert not branch.plain.startswith("  ")

    # Under a cluster, everything that is not a host takes one further step.
    assert indented(Text("vm  nsx"), leaf=True, extra=True).plain.startswith("    ")


def test_the_type_marker_is_used_by_every_surface():
    """A type should look the same wherever you meet it — tree, list, palette, detail."""
    import inspect

    from zcli_vsphere.tui import app as tui_app
    from zcli_vsphere.tui import detail

    tree_and_palette = inspect.getsource(tui_app)
    assert tree_and_palette.count("type_marker(") >= 2, "tree and palette rows"
    assert "spec.icon" in tree_and_palette, "list pane titles"
    assert "self.spec.icon" in inspect.getsource(detail.DetailScreen._pane_title)


def test_storage_pod_is_not_also_a_folder():
    """`vim.StoragePod` subclasses `vim.Folder`, exactly as `VirtualApp` subclasses
    `ResourcePool`, so a folder view returns every datastore cluster as well.

    Against a real vCenter that drew `DatastoreCluster-SSD` twice — once per type, each
    with the same four datastores under it.

    Was a grep of `rows_for`'s source, and broke the moment that function was split in two
    with the rule intact — which is the whole case against testing code by reading it. It
    filters now: two objects in, one out, and the one that is dropped is the pod.
    """
    from pyVmomi import vim

    from zcli_vsphere import inventory

    class _Session:
        def path(self, _ref):
            return ""

        def collect(self, *_a, **_kw):
            return []

    folder = vim.Folder("group-v1", None)
    pod = vim.StoragePod("group-p1", None)
    rows = [{"moref": "group-v1", "name": "templates", "obj": folder},
            {"moref": "group-p1", "name": "DatastoreCluster-SSD", "obj": pod}]

    kept = inventory._finish(_Session(), "f", rows)
    assert [r["moref"] for r in kept] == ["group-v1"], (
        "a datastore cluster is being listed as a folder as well")


def test_folders_nest_inside_folders_in_every_lens():
    """A vCenter that organises storage or networks into folders showed almost nothing,
    because the hierarchy table had no folder→folder edge."""
    from zcli_vsphere.objects import HIERARCHIES

    for lens in ("vms", "storage", "networks"):
        assert "f" in HIERARCHIES[lens]["f"], f"{lens} cannot nest folders"

    # And a datastore cluster holds datastores.
    assert HIERARCHIES["storage"]["pod"] == ("ds",)


def _vapp_children(lens_key: str) -> list[list[str]]:
    """For each vApp node the tree drew, the tags of its children."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def check():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press(lens_key)
            await settle(pilot)

            found: list[list[str]] = []

            def walk(node):
                for child in node.children:
                    data = child.data or {}
                    if data.get("tag") == "va":
                        found.append([(c.data or {}).get("tag") for c in child.children])
                    walk(child)

            walk(app.screen.query_one("#tree").root)
            return found

    return asyncio.run(check())


def test_a_vapp_owns_its_vms_in_both_lenses():
    """A vApp member's inventory path sits under a *folder*, so the path can never reveal
    the edge — which is why every vApp rendered as an empty container.

    Built and looked at, rather than grepped for the name of a local variable: that version
    passed or failed on a rename — and did fail on one — while saying nothing about whether
    a vApp actually has its VMs beneath it.
    """
    from zcli_vsphere.objects import HIERARCHIES

    assert HIERARCHIES["hosts"]["va"] == ("vm",)
    assert HIERARCHIES["vms"]["va"] == ("vm",)

    for lens_key in ("H", "V"):
        vapps = _vapp_children(lens_key)
        assert vapps, f"no vApps drawn at all in the {lens_key} lens"
        assert any(children for children in vapps), (
            f"every vApp is an empty container in the {lens_key} lens")
        assert all(set(children) <= {"vm"} for children in vapps), (
            "a vApp holds VMs and nothing else")


def test_a_standard_portgroup_hangs_under_every_hosts_copy_of_its_switch():
    """vCenter folds the per-host copies of a standard portgroup into one network object
    whose `_switch_ref` names a single switch — the first host's, whichever that is — so
    parenting by it drew a portgroup on three hosts under only one of them. The networks
    lens places portgroups through `switches.portgroup_children`, the matcher `ls --tree`
    and the network view already share, and the estate's `lab-isolated` sits on every
    host's `vSwitch-lab`.

    Built and looked at, like the vApp test above: the tree is driven to the N lens and
    each drawn switch is read with its children.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def check():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.press("N")
            await settle(pilot)

            found: list[tuple[str, list[str]]] = []

            def walk(node):
                for child in node.children:
                    data = child.data or {}
                    if data.get("tag") == "vss":
                        found.append((data.get("name", ""),
                                      [(c.data or {}).get("name") for c in child.children]))
                    walk(child)

            walk(app.screen.query_one("#tree").root)
            return found

    switches = asyncio.run(check())
    labs = [children for name, children in switches if name == "vSwitch-lab"]
    assert len(labs) == 3, f"one vSwitch-lab per host, not {len(labs)}"
    assert all("lab-isolated" in children for children in labs), (
        f"the portgroup is missing under some host's switch: {labs}")


def test_hidden_nodes_reparent_their_children_whatever_the_row_order():
    """Hiding a node must re-parent its children, not orphan them.

    Rows arrive sorted by name, so "Admin Storages" was parented before "datastore" was
    even seen — and a one-pass version dropped whichever children sorted ahead of the node
    they hang from. On the production vCenter exactly one folder vanished, which is the
    kind of bug that looks like a permissions problem.
    """
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.objects import is_root_folder, is_root_pool
    from zcli_vsphere.tui.app import ExplorerScreen

    # Built for real and inspected, rather than grepped for: the source-scanning version
    # asserted the order of two statements, which is not the property that matters and
    # broke the moment a local was renamed.
    screen = ExplorerScreen.__new__(ExplorerScreen)
    screen.lens = "storage"
    from zcli_vsphere import config

    screen.__dict__["_settings"] = config.Settings()
    index = ExplorerScreen._index(screen, DemoSession())

    placed = [row for children in index.children.values() for row in children]
    assert placed, "nothing was parented at all"
    # Nothing hidden may be a parent, and nothing may be lost by hiding it.
    hidden = [r for r in placed if is_root_folder(r) or is_root_pool(r)]
    assert not hidden, f"hidden nodes were drawn: {[r['name'] for r in hidden]}"


def test_folders_belong_to_one_lens_only():
    """Storage sprouted the host and network folders the moment folders could nest."""
    from zcli_vsphere.objects import LENS_ROOT, folder_root, is_root_folder

    assert folder_root("/dc/datastore/Admin Storages") == "datastore"
    assert LENS_ROOT["storage"] == "datastore"
    assert LENS_ROOT["networks"] == "network"

    # vSphere's four inventory roots are plumbing and are never drawn.
    assert is_root_folder({"tag": "f", "path": "/dc/datastore"})
    assert is_root_folder({"tag": "f", "path": "/dc/network"})
    assert not is_root_folder({"tag": "f", "path": "/dc/datastore/Shared Storages"})


def test_portgroups_hang_off_their_switch_not_their_folder():
    """A DVPG shares a folder with its switch, so the path makes them siblings; vCenter
    shows the portgroups inside the switch.

    Asserted on the built index rather than by grepping the source for `_switch_ref` —
    that version passed on the string being present, and the edge now comes from
    `switches.portgroup_children`, shared with `ls --tree` and the network view. What
    matters is where a portgroup lands.
    """
    from zcli_vsphere import config, inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ExplorerScreen

    screen = ExplorerScreen.__new__(ExplorerScreen)
    screen.lens = "networks"
    screen.__dict__["_settings"] = config.Settings()
    session = DemoSession()
    index = ExplorerScreen._index(screen, session)

    dvpgs = [r for r in inventory.rows_for(session, "pg") if r.get("_kind") == "dvpg"]
    assert dvpgs, "the estate has no distributed portgroups to place"
    switches = {r["moref"] for r in inventory.rows_for(session, "vds")}
    for pg in dvpgs:
        parents = {parent for parent, children in index.children.items()
                   if any(child["moref"] == pg["moref"] for child in children)}
        assert parents and parents <= switches, (
            f"{pg['name']} is not under its switch: {sorted(parents)}")


def test_detail_pages_batch_their_device_reads():
    """Touching vm.config.hardware.device object by object costs a round trip each.

    Measured against a production vCenter: 38 ms per VM, so a datastore holding 52 VMs
    froze the UI for two seconds. Scoped to those VMs in one call it is 0.1 s.
    """
    import inspect

    from zcli_vsphere.tui.detail import DetailScreen
    from zcli_vsphere.vsphere import Session

    assert hasattr(Session, "collect_for"), "the scoped collector is the fix"
    source = inspect.getsource(DetailScreen._load_devices)
    assert "collect_for" in source
    # And nothing may go back to per-VM reads.
    page = inspect.getsource(DetailScreen._datastore_vms)
    assert "ops.disks(" not in page


def test_a_page_never_builds_on_the_ui_thread():
    """"It looks frozen for two seconds" is a UX bug even when the query is fast."""
    import inspect

    from zcli_vsphere.tui.detail import DetailScreen

    source = inspect.getsource(DetailScreen.render_all)
    assert ".loading = True" in source, "the pane must show it is working"
    assert "_build()" in source
    assert "thread=True" in inspect.getsource(DetailScreen._build)


def test_short_host_keeps_addresses_intact():
    """Splitting on the first dot turns 10.0.0.50 into "172"."""
    from zcli_vsphere.objects import short_host

    assert short_host("esxi11.zcli-qa.zpod.io") == "esxi11"
    assert short_host("10.0.0.50") == "10.0.0.50"
    assert short_host("esxi11") == "esxi11"


def test_plural_agrees_with_its_count():
    from zcli_vsphere.objects import plural

    assert plural(1, "disk") == "1 disk"
    assert plural(3, "disk") == "3 disks"
    assert plural(0, "disk group") == "0 disk groups"


def test_the_storage_view_lists_the_clusters_with_the_datastores_in_them():
    """Reported: the Storage view shows datastores and no sign of the cluster three of
    them are in — only the explorer drew one.

    One list rather than a seventh lens: they are one question. A cluster row is followed
    by its own datastores and the shares in no cluster come last, which is the order the
    tree draws and the order the question is asked in. The type marker in the gutter is
    what tells the two apart at a glance — `cluster` in the TYPE column is one reading
    away from a datastore *called* cluster.
    """
    import asyncio

    from tests.pilot import running, settle
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.objects import TYPES

    session = DemoSession()
    pod = inventory.rows_for(session, "pod")[0]
    members = [d["name"] for d in inventory.rows_for(session, "ds")
               if d.get("_cluster") == pod["name"]]
    assert len(members) > 1, "a one-datastore cluster proves nothing about the order"

    async def drive():
        async with running(DemoSession(), size=(120, 34)) as (app, pilot):
            await pilot.press("3")           # Storage
            await settle(pilot)
            screen = app.screen
            table = screen.query_one("#rows")
            rows = [[cell.plain if hasattr(cell, "plain") else str(cell)
                     for cell in table.get_row_at(index)]
                    for index in range(table.row_count)]
            return rows, [r.get("tag") for r in screen._rows], screen._counted(
                screen._rows, len(screen._rows))

    drawn, tags, summary = asyncio.run(drive())
    names = [cells[1] for cells in drawn]

    assert pod["name"] in names, f"the datastore cluster is not on the Storage view: {names}"
    assert tags[0] == "pod", f"the cluster does not come first: {tags}"
    where = names.index(pod["name"])
    under = names[where + 1:where + 1 + len(members)]
    # Each member sits under the cluster by indentation, the way the explorer nests a child
    # under its parent — no `├─`/`│` guides, which over a one-level grouping read as a
    # second tree. The cluster row itself is flush.
    assert not names[where].startswith(" "), (
        f"the cluster row is indented as though it were a child: {names[where]!r}")
    assert all(name.startswith("  ") for name in under), (
        f"the members are not indented under their cluster: {under}")
    stripped = [name.strip() for name in under]
    assert stripped == sorted(members, key=str.lower), (
        f"the cluster's own datastores are not under it: {names}")

    # It is drawn through the datastore columns, because one table has one header row —
    # so what a cluster does not have, the column has to say it does not have.
    assert drawn[where][2] == "cluster", (
        f"the TYPE column does not say what the row is: {drawn[where]}")
    assert TYPES["pod"].icon in drawn[where][0], (
        f"the gutter carries no type marker: {drawn[where][0]!r}")
    assert TYPES["ds"].icon in drawn[where + 1][0]

    assert "1 datastore cluster" in summary and "datastores" in summary, (
        f"the count is of something that is not on the screen: {summary}")


def test_a_storage_change_reloads_the_view_that_lists_it():
    """A cluster created in the client belongs on the Storage view, and it arrives under
    its own tag — which the view was not listening for, having only ever drawn one type.
    """
    import inspect

    from pyVmomi import vim

    from zcli_vsphere.tui.app import ListScreen
    from zcli_vsphere.watch import TAGS, WATCHED

    assert vim.StoragePod in WATCHED, "a datastore cluster is not watched at all"
    assert TAGS[vim.StoragePod][0] == "pod"
    # Before the folder it subclasses: the first match wins, so a cluster reported as a
    # folder would invalidate the tree and leave the storage list holding what it had.
    kinds = list(TAGS)
    assert kinds.index(vim.StoragePod) < kinds.index(vim.Folder)
    assert "ds" in TAGS[vim.StoragePod], (
        "which cluster a datastore is in is on the datastore's page, so both go stale")

    source = inspect.getsource(ListScreen.on_inventory_changed)
    assert "self.also" in source, "the view reloads for its own type only"


def test_a_cluster_page_reads_capacity_utilisation_drs_ha_per_host_vms():
    """Asked for, in those words. How a cluster is *set up* belongs beside what it is
    doing, and both were under the VM list — on a cluster of eighteen guests the reader
    scrolled past every one of them to find out whether HA was even on, which is how it
    was reported as having no HA section at all.

    The two long, scrolling blocks go last for the same reason they were in the way.
    """
    import re

    from tests.pilot import page_text

    # Section headings are the lines with a single leading space; a table's own header row
    # is indented three, which is how `HOST  CPU  MEM …` is not mistaken for one.
    page = page_text("cl", size=(120, 70))
    order = [line[1:] for line in page.splitlines()
             if re.fullmatch(r" [A-Z][A-Z ]+(\(\d+\).*)?", line.rstrip())]
    headings = [name.strip() for name in order]
    assert headings[:5] == ["CAPACITY", "UTILISATION", "DRS", "HIGH AVAILABILITY",
                            "PER HOST"], headings
    assert headings[5].startswith("VIRTUAL MACHINES"), headings


def test_a_host_that_vcenter_cannot_reach_is_not_green_anywhere():
    """Asked for: connected green, maintenance orange, disconnected or not responding red.

    The column had those colours from `state_colour` and the tree did not: it drew every
    host's `runtime.powerState`, which stays `poweredOn` on a host vCenter has lost — the
    machine is on, vCenter simply cannot reach it — so a disconnected host wore the same
    green dot as a healthy one in the one view where a whole cluster is read at a glance.
    """
    import asyncio

    from tests.pilot import running, settle
    from zcli_vsphere import inventory, theme
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.objects import TYPES, host_state_glyph, host_state_style

    wanted = {
        "connected": (theme.ON, theme.GREEN),
        "notResponding": (theme.PARTIAL, theme.RED),
        "disconnected": (theme.OFF, theme.RED),
    }
    for state, (glyph, colour) in wanted.items():
        row = {"runtime.connectionState": state, "runtime.powerState": "poweredOn"}
        assert host_state_glyph(row) == glyph, state
        assert host_state_style(row) == colour, (state, host_state_style(row))

    maintenance = {"runtime.connectionState": "connected",
                   "runtime.inMaintenanceMode": True}
    assert host_state_style(maintenance) == theme.ORANGE
    assert host_state_glyph(maintenance) == theme.PARTIAL

    # The same two, in the tree, on a real row.
    async def marks():
        async with running(DemoSession(), size=(120, 40)) as (app, pilot):
            await settle(pilot)
            row = dict(inventory.rows_for(app.session, "h")[0])
            drawn = {}
            for state in wanted:
                row["runtime.connectionState"] = state
                label = app.screen._label("h", row)
                drawn[state] = (label.plain[-1], label.spans[-1].style)
            return drawn

    for state, (glyph, colour) in asyncio.run(marks()).items():
        assert (glyph, colour) == (wanted[state][0], wanted[state][1]), (state, glyph, colour)

    # And the column the tree borrows them from still agrees.
    column = next(c for c in TYPES["h"].columns if c.header == "STATUS")
    assert column.style({"runtime.connectionState": "notResponding"}) == theme.RED


def test_a_cluster_page_says_which_host_ha_elected():
    """Asked for: a mark beside the primary and the secondaries, and a legend to read it by.

    vCenter reports the role per *host* — `runtime.dasHostState.state` — so the cluster's
    own HA block cannot say who the master is, and this is the only table where the answer
    fits. The mark rides inside the name rather than in a column of its own: a column would
    have cost the three usage bars eight cells between them, which is the difference
    between this table and its two-line fallback on the width a detail pane has.
    """
    from zcli_vsphere import inventory, pageview, theme
    from zcli_vsphere.demo import DemoSession

    session = DemoSession()
    cluster = inventory.rows_for(session, "cl")[0]
    (_utilisation, (_title, rows)) = pageview.cluster_load(
        session, cluster, bar_cells=8, width=120)

    labels = [label for label, _value, _style in rows if getattr(label, "plain", "")]
    marks = {label.plain[label.plain.index("(") + 1]: label
             for label in labels if "(" in label.plain}
    assert set(marks) == {"*", "-"}, (
        f"one primary and its secondaries is what HA reports: "
        f"{[label.plain for label in labels]}")
    assert sum(1 for label in labels if "(*)" in label.plain) == 1, "HA elects one master"

    # In the ink the legend uses, which is what makes it a legend and not a sentence.
    inks = {mark: {style.style for style in label.spans
                   if style.start == label.plain.index(f"({mark})") + 1}
            for mark, label in marks.items()}
    assert inks["*"] == {theme.AMBER}, inks
    assert inks["-"] == {theme.VIOLET}, inks

    legend = rows[-1][1]
    assert "HA primary" in legend.plain and "secondary" in legend.plain, legend.plain
    assert {span.style for span in legend.spans} >= {theme.AMBER, theme.VIOLET}, (
        "the legend's marks are not drawn in the colours the rows use")

    # Uptime is a column with a heading over it, not a figure glued to the host's name:
    # it was the second, untitled, for one release. The heading is the table's own header
    # row, which is the first row of the section.
    header = rows[0][1].plain
    assert header.rstrip().endswith("UP"), header
    assert all(label.plain.rstrip().endswith(")") or "(" not in label.plain
               for label in labels), f"the name column carries something else: {labels}"


def test_a_host_says_how_long_it_has_been_up():
    """Asked for: short and obvious — `22h`, `3 days` — on the host and in the cluster's
    per-host table.

    `runtime.bootTime` had been collected for years and drawn nowhere. This reads vCenter's
    own `summary.quickStats.uptime` instead: two clocks, and the one on this laptop is not
    the one the host booted by.
    """

    from tests.pilot import page_text
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.objects import TYPES, uptime_short, uptime_text

    assert uptime_text(0) == "—" and uptime_short(None) == "—"
    assert uptime_text(43 * 60) == "43m"
    assert uptime_text(22 * 3600) == "22h"
    assert uptime_text(3 * 86400) == "3 days"
    assert uptime_text(86400) == "1 day", "one day is not 1 days"
    # The table's form is a letter shorter, because it rides beside the host's name.
    assert uptime_short(3 * 86400) == "3d" and uptime_short(22 * 3600) == "22h"

    session = DemoSession()
    host = inventory.rows_for(session, "h")[0]
    assert host.get("summary.quickStats.uptime"), "the recording carries no uptime"

    page = page_text("h", host["name"])
    assert "uptime" in page, f"the host page does not say how long it has been up: {page}"

    column = next(c for c in TYPES["h"].columns if c.header == "UPTIME")
    assert column.get(host) == uptime_text(host["summary.quickStats.uptime"])
    # And `--json` gets the **seconds**, which is what vCenter reports and what a script
    # can do arithmetic on. It was a `125:56:05` clock for a while, on the argument that a
    # raw count has to be divided twice before it means anything — true of a *reader*, and
    # a reader has the column beside it. A payload is read by a program, and `151:06:24` is
    # a string it has to parse before it can ask whether a host has been up a week.
    raw = column.raw(host)
    assert raw == host["summary.quickStats.uptime"]
    assert isinstance(raw, int), f"a duration is a number, not {type(raw).__name__}"
    # Absent rather than zero where a host does not report one: never booted and no answer
    # are different facts, and `0` reads as the first.
    assert TYPES["h"].columns[-1].raw({}) is None


def test_datastore_clusters_have_a_page_of_their_own():
    """The type existed but opening one showed nothing at all.

    Drawn rather than read out of the method's source, which is how this test passed while
    the members section rendered empty: the page looked for its datastores by resolving the
    cluster's `childEntity`, and a list of managed objects is recorded as its length, so
    the fixture matched none of them for as long as it has had a cluster in it.
    """
    from tests.pilot import page_text

    page = page_text("pod")
    for section in ("CAPACITY", "STORAGE DRS", "DATASTORES"):
        assert section in page, f"the datastore cluster page drew no {section}: {page}"
    assert "enabled" in page, "Storage DRS is the reason this is a cluster and not a folder"
    assert "NFS-0" in page, (
        f"the cluster's own datastores are not on its page: {page}")


def test_left_arrow_goes_back_like_escape_and_q():
    """On a screen you only read, all three ways back work.

    Not on a screen with a text field: there `q` is a letter and the left arrow moves the
    caret, so only escape can mean "back". A binding that silently stops working once a
    field has focus is worse than no binding, which is why the picker keeps escape alone.
    """
    from textual.widgets import Input

    from zcli_vsphere.tui.detail import ChildPicker, DetailScreen

    assert {"escape", "q", "left"} <= _back_keys(DetailScreen)
    assert _back_keys(ChildPicker) == {"escape"}
    assert "Input(" in __import__("inspect").getsource(ChildPicker.compose), \
        "the picker keeps escape alone because it has a filter field"
    del Input


def _back_keys(cls) -> set[str]:
    return {k.strip() for b in cls.BINDINGS for k in b.key.split(",")
            if b.action in ("leave", "close")}


def test_related_objects_are_openable():
    """Every type reaches its neighbours, not the five that happened to be wired.

    The old version of this asserted five type tags appeared in the source of one method,
    which is how a VM page could name its host, its datastores and its portgroups and offer
    none of them: the assertion was about the code, not about what you can get to.
    """
    from zcli_vsphere import related
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for

    session = DemoSession()
    # What an operator would expect to reach, per type. Not exhaustive — a floor.
    expected = {
        "vm": {"h", "cl", "ds", "pg"},
        "tpl": {"ds", "pg"},
        "h": {"vm", "cl", "ds", "pg", "vds"},
        "cl": {"h", "vm", "rp"},
        "ds": {"vm", "h"},
        "pg": {"h", "vds"},
        "va": {"vm"},
        "rp": {"vm", "cl"},
        "pod": {"ds"},
        "vds": {"pg", "h"},
        "f": {"vm"},
        "dc": {"cl"},
    }
    for tag, wanted in expected.items():
        rows = rows_for(session, tag)
        assert rows, f"the fixture has no {tag} to test with"
        # The first row of a type may be an outlier; any row satisfying the floor is enough
        # to prove the edges exist, and the sweep below covers the rest.
        reached = set()
        for row in rows:
            reached |= {t for t, group in related.related(session, row) if group}
            if wanted <= reached:
                break
        assert wanted <= reached, f"from a {tag} you cannot reach {sorted(wanted - reached)}"


def test_no_object_is_a_dead_end():
    """Whatever you open, there is a way onward. A page with nothing to open is where
    navigation stops and the explorer has to be used instead."""
    from zcli_vsphere import related
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.objects import TYPES

    session = DemoSession()
    stranded = [
        f"{tag}:{row.get('name')}"
        for tag in TYPES
        for row in rows_for(session, tag)
        if not related.related(session, row)
    ]
    assert not stranded, f"nothing to open from: {stranded[:6]}"


def test_related_never_costs_a_round_trip_per_object():
    """The rule the whole tool is built on. Every reference is already on the row and every
    target comes from the per-session cache, so this must touch the collector only through
    inventory.rows_for — never a bare attribute on a managed object."""
    import inspect

    from zcli_vsphere import related

    source = inspect.getsource(related)
    assert "session.collect" not in source
    assert ".obj." not in source, "touching a managed object attribute is a SOAP call each"
    assert source.count("inventory.rows_for") >= 1


def test_storage_quantities_are_named_not_divided():
    """`committed / (committed + uncommitted)` is not a usage percentage.

    On the production vCenter a 50 GB thick-provisioned VM reported "96% of 106 GB" in
    red. It was allocated exactly what it asked for; the committed side simply includes
    the second vSAN replica its policy requires.
    """
    from zcli_vsphere.storage import Policy, VmStorage

    info = VmStorage(configured=50 * 2**30, committed=102 * 2**30, uncommitted=4 * 2**30)
    assert round(info.factor, 1) == 2.0
    assert info.overhead == 52 * 2**30

    policy = Policy(name="vSAN Default Storage Policy", rules={"hostFailuresToTolerate": "1"})
    assert policy.ftt == 1
    assert policy.copies == 2, "FTT=1 keeps two copies — the factor of two above"
    assert "FTT=1" in policy.summary()


def test_guest_usage_is_the_only_real_percentage():
    """Everything else on the page is an allocation figure; this is usage."""
    from zcli_vsphere.storage import Mount

    root = Mount(path="/", capacity=40 * 2**30, free=34 * 2**30)
    assert root.used == 6 * 2**30
    assert 14 < root.pct < 16

    # A mount with no capacity must not divide by zero.
    assert Mount(path="/none", capacity=0, free=0).pct == 0.0


def test_policy_lookup_survives_being_called_from_a_worker():
    """pyVmomi's request context is thread-local.

    Arming it once during the handshake was not enough: the detail page renders on a
    worker, and a stub armed on another thread fails with a bare SecurityError — which
    reads like "no permission" and made the policy silently disappear.
    """
    import inspect

    from zcli_vsphere import storage

    assert "_arm(session)" in inspect.getsource(storage.vm_and_disk_policies)
    assert "_arm(session)" in inspect.getsource(storage._pbm)
    # And the cache must not publish a failure sentinel before it knows.
    source = inspect.getsource(storage._pbm)
    assert source.index("content = None") < source.index("session._pbm = content")


def test_storage_policy_absence_is_never_an_error():
    """Plenty of accounts cannot reach SPBM at all."""
    import inspect

    from zcli_vsphere import storage

    assert "return None, {}" in inspect.getsource(storage.vm_and_disk_policies)
    assert "except Exception" in inspect.getsource(storage._pbm)


def test_every_self_method_a_screen_calls_actually_exists():
    """`e` on a datastore crashed with "no attribute '_disk_line'".

    The method was lost in a refactor. It is reachable only behind a keystroke, and the
    test covering that path stubbed it out — so nothing noticed. This walks the source of
    every screen class and checks each `self.foo(...)` call resolves, which catches the
    whole family: code only reachable by pressing something.
    """
    import ast
    import inspect

    from textual.screen import Screen

    from zcli_vsphere.tui import app, detail, envs, panes, services, settings, templates

    missing: list[str] = []
    for module in (app, detail, envs, panes, services, settings, templates):
        tree = ast.parse(inspect.getsource(module))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            cls = getattr(module, node.name, None)
            if not (isinstance(cls, type) and issubclass(cls, Screen)):
                continue
            for call in ast.walk(node):
                if not isinstance(call, ast.Call):
                    continue
                func = call.func
                if (isinstance(func, ast.Attribute)
                        and isinstance(func.value, ast.Name)
                        and func.value.id == "self"
                        and not hasattr(cls, func.attr)):
                    missing.append(f"{node.name}.{func.attr}()")

    assert not missing, "screens call methods that do not exist: " + ", ".join(sorted(set(missing)))


def test_loading_states_use_textuals_animated_indicator():
    """A static glyph pretending to spin is worse than no spinner: it reads as hung.

    Textual's `Widget.loading` swaps the widget for a real animated LoadingIndicator, so
    every pane that has nothing to show yet uses that rather than painting a character.
    """
    import inspect

    from zcli_vsphere.tui import detail, panes, services

    for module, widget in (
        (detail.DetailScreen.render_all, "#info"),
        (panes.AlarmScreen.reload, "#alarms"),
        (services.ServiceScreen.reload, "#services"),
    ):
        source = inspect.getsource(module)
        assert ".loading = True" in source, widget

    # And each one clears it when the data arrives, or the pane spins forever.
    for painter in (detail.DetailScreen._paint, panes.AlarmScreen._paint,
                    panes.TaskScreen._paint, services.ServiceScreen._paint):
        assert ".loading = False" in inspect.getsource(painter)

    # No hand-rolled spinner left in a loading message.
    assert "SPINNER} reading" not in inspect.getsource(detail)


def test_the_loading_widget_is_a_real_rich_spinner():
    """Rich's spinner advances a *character*, so it reads as motion on any terminal.

    Textual's stock indicator pulses five dots by colour, which does nothing visible
    without one. Every `loading = True` in the app resolves through App.get_loading_widget.
    """
    import inspect

    from rich.spinner import Spinner as RichSpinner

    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.widgets import Spinner

    assert "get_loading_widget" in dir(ZcliApp)
    assert "Spinner()" in inspect.getsource(ZcliApp.get_loading_widget)

    widget = Spinner.__new__(Spinner)
    widget._spinner = RichSpinner("dots")
    # Ten frames, and the renderable picks one from the clock.
    frames = {str(widget._spinner.render(t / 10)) for t in range(12)}
    assert len(frames) > 3, f"the spinner does not advance: {frames}"


def test_the_cli_spinner_is_the_same_rich_component_as_the_tui():
    """One animation for one idea, on both surfaces.

    `rich.console.status` drives the same `rich.spinner.Spinner` the TUI renders in its
    loading panes, so a wait looks identical whichever way you drove it.
    """
    import inspect

    from zcli_vsphere import render

    source = inspect.getsource(render.working)
    assert 'spinner="dots"' in source
    assert "status(" in source


def test_the_cli_spinner_is_silent_when_output_is_piped():
    """A status line writes to stdout and would land inside a --json payload."""
    from zcli_vsphere import render

    with render.working("noisy", quiet=True):
        pass  # must not raise, must not print

    import inspect

    source = inspect.getsource(render.working)
    assert "if quiet:" in source


def test_every_bulk_operation_waits_visibly():
    """Power, reconfigure, relocate, device edits — all wait on a vCenter task and none
    can report a percentage, so they share one spinner rather than each remembering."""
    import inspect

    from zcli_vsphere.cli import ops_cmds

    source = inspect.getsource(ops_cmds)
    assert "def _bulk(" in source
    # No command may call the raw helper and wait in silence.
    body = source[source.index("def _report("):]
    assert "ops.apply_to_many(" not in body, "a bulk call bypasses the spinner"


def test_alarm_rows_put_free_text_last():
    """An alarm name is arbitrary prose and cannot be given a column width.

    "High pNic error rate detected. Check the host's vSAN performance view for details"
    overran its padding and shoved the timestamp off the end, while short names left a
    gap — so the dates did not line up with each other at all.
    """
    import datetime
    from types import SimpleNamespace

    import zcli_vsphere.metrics as metrics
    from zcli_vsphere.tui.detail import DetailScreen

    # `app` is a read-only property on every Textual widget, so it is supplied by a
    # subclass rather than assigned.
    class Screen(DetailScreen):
        app = property(lambda self: SimpleNamespace(session=None))

    screen = Screen.__new__(Screen)
    screen.row = {"obj": object()}

    def alarm(name, severity, minute):
        return metrics.Alarm(
            name=name, severity=severity, entity="esxi11", entity_type="HostSystem",
            time=datetime.datetime(2026, 7, 28, 2, minute),
        )

    original = metrics.alarms_for
    metrics.alarms_for = lambda session, obj: [
        alarm("Host memory status", "critical", 11),
        alarm("High pNic error rate detected. Check the host's vSAN performance view "
              "for details", "warning", 39),
    ]
    try:
        rows = screen._alarm_block()
    finally:
        metrics.alarms_for = original

    lines = [row[1].plain for row in rows]
    assert len(lines) == 2
    # Every timestamp starts in the same column, whatever follows it.
    starts = [line.index("2026-07-28") for line in lines]
    assert starts[0] == starts[1], f"dates misaligned: {lines}"
    # And the name is last, so nothing can be pushed off the end by it.
    for line in lines:
        assert line.rstrip().endswith(("status", "details")), line


def test_vsan_disk_balance_measures_the_spread_not_just_the_total():
    """A host at 22% can still be about to refuse writes.

    A rebuild targets a *disk*, so one device at 90% beside neighbours at 30% fills long
    before the host figure looks worrying. vSAN health calls that gap disk balance.
    """
    from zcli_vsphere.storage import HostDisks

    even = HostDisks(host="esxi11", capacity=1000, used=220, percents=[21.0, 22.0, 23.0])
    assert round(even.pct) == 22
    assert even.spread == 2.0

    lopsided = HostDisks(host="esxi12", capacity=1000, used=220,
                         percents=[8.0, 12.0, 91.0])
    # Same host-level usage, wildly different risk.
    assert round(lopsided.pct) == 22
    assert lopsided.spread == 83.0

    empty = HostDisks(host="esxi13")
    assert empty.pct == 0.0 and empty.spread == 0.0


def test_disk_balance_is_one_call_for_the_whole_cluster():
    """`QueryPhysicalVsanDisks` answers cluster-wide from any host, and the node UUIDs
    that attribute each disk are read in one batched collection rather than per host."""
    import inspect

    from zcli_vsphere import storage

    source = inspect.getsource(storage.vsan_disk_balance)
    assert "collect_for" in source, "node UUIDs must be batched"
    # The call, not the docstring that names it.
    assert source.count("QueryPhysicalVsanDisks(") == 1
    # Cache devices have no capacity to balance.
    assert 'disk.get("isSsd")' in source


def test_double_click_opens_what_enter_opens():
    """Mouse users get the same gesture as everywhere else.

    A single click already moves the cursor — Textual does that — so the second click is
    free to mean "open this", which is what a double click means in every file manager and
    in the vSphere client itself. Driven with real clicks, because a binding test proves
    nothing about a handler (issue 76).
    """
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    async def check() -> tuple[str, str, str]:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            tree = app.screen.query_one("#tree")
            for _ in range(6):
                await pilot.press("right")
            await pilot.pause()

            await pilot.click(tree, offset=(6, 3))
            await pilot.pause()
            single = type(app.screen).__name__

            await pilot.click(tree, offset=(6, 3), times=2)
            await pilot.pause()
            double = type(app.screen).__name__

            await pilot.press("escape")
            await pilot.press("2")
            await pilot.pause()
            await pilot.click(app.screen.query_one("#rows"), offset=(10, 3), times=2)
            await pilot.pause()
            return single, double, type(app.screen).__name__

    single, double, from_list = asyncio.run(check())
    assert single == "ExplorerScreen", "one click selects, it must not open"
    assert double == "DetailScreen", "two clicks open the object"
    assert from_list == "DetailScreen", "and the same in a flat list"
    assert DetailScreen  # imported for the names above


def test_disk_groups_are_the_layer_between_host_and_disk():
    """A group is the unit that fails and rebuilds, so it gets its own balance figure."""
    from zcli_vsphere.storage import DiskGroup, HostDisks

    host = HostDisks(host="esxi11", capacity=400, used=100,
                     percents=[10.0, 20.0, 40.0, 30.0])
    host.breakdown = {
        "aaa": DiskGroup(uuid="aaaa1111", cache="serial-a", disks=2, capacity=200,
                         used=30, percents=[10.0, 20.0]),
        "bbb": DiskGroup(uuid="bbbb2222", cache="serial-b", disks=2, capacity=200,
                         used=70, percents=[30.0, 40.0]),
    }
    # Fullest group first: it is the one that runs out.
    assert [g.uuid for g in host.group_list] == ["bbbb2222", "aaaa1111"]
    assert round(host.group_list[0].pct) == 35
    assert host.group_list[0].spread == 10.0
    assert host.group_list[1].spread == 10.0


def test_disk_groups_are_labelled_by_something_unique():
    """Four identical drives in a host share a model and even a serial suffix.

    A first attempt shortened the device name and printed the same label for two different
    groups on the same host, which is worse than no label.
    """
    import inspect

    from zcli_vsphere import pageview
    from zcli_vsphere.storage import _device_name

    # The uuid is what reaches the screen.
    assert "group.uuid[:8]" in inspect.getsource(pageview._vsan_balance_rows)

    # And the device shortener keeps the end of the serial, where drives differ.
    raw = "t10.NVMe____WUS4CB032D7P3E4_________________________0020651083EE1400:2"
    assert _device_name(raw).endswith("83EE1400")
    assert ":" not in _device_name(raw), "the partition suffix is not part of the device"


def test_bar_track_is_a_background_not_a_pattern():
    """The eighth-block glyphs paint only part of their cell.

    Over the terminal background the rest of that cell showed through as a black notch cut
    into the bar. Every cell — fill, the partial one, and the empty run — carries the track
    colour as a real background instead.
    """
    from zcli_vsphere import theme

    bar = theme.bar_text(22.4, 14, theme.gradient(22.4))
    assert len(bar.plain) == 14
    assert all("on " in str(span.style) for span in bar.spans), (
        f"a cell with no background will show the terminal through it: {bar.spans}"
    )
    # Full and empty are still exact.
    assert theme.bar_text(100, 10, "#fff").plain == "█" * 10
    assert theme.bar_text(0, 10, "#fff").plain == " " * 10


def test_balance_columns_yield_before_the_bar_does():
    """A wrapped bar is worse than a short one.

    The row is indented to the value column, so the space left is smaller than it looks.
    The optional columns — the spread range, the group uuid — are dropped first.
    """
    import inspect

    from zcli_vsphere import pageview
    from zcli_vsphere.tui.detail import DetailScreen

    source = inspect.getsource(pageview._vsan_balance_rows)
    assert "show_spread" in source and "show_uuid" in source
    assert "theme.bar_cells(" in source, "and the bar takes what the columns leave"
    # The budget is shared; the width it is budgeting against is the surface's own, and
    # on this one it is the measured widget rather than the terminal.
    assert "self.content_width()" in inspect.getsource(DetailScreen._ds_blocks)


def test_eighth_blocks_distinguish_values_a_plain_bar_rounds_together():
    """Every vSAN disk group on a healthy cluster lands between 16% and 35%.

    A whole-cell bar spends most of its width on range nobody is using: at fourteen cells,
    20% · 22% · 24% · 25% · 27% all round to the same three blocks, so the bar said nothing
    the number beside it had not already said.

    Tests `bar_text`, which is what every bar in the app now draws with. There used to be a
    plain-string `fine_bar` beside it with the same arithmetic, kept alive by this test and
    called by nothing — the partial cell needs a real background colour or it reads as a
    notch cut into the bar, and that is what `bar_text` adds.
    """
    from zcli_vsphere import theme

    band = [18, 20, 22, 24, 25, 27, 29]
    plain = {theme.bar(p, 14) for p in band}
    fine = {theme.bar_text(p, 14, theme.CYAN).plain for p in band}
    assert len(plain) < len(band), "the plain bar collapses this range (that is the bug)"
    assert len(fine) == len(band), "every value in the band must look different"

    # Width is exact whatever the fraction, or the columns after it move.
    for pct in (0, 0.4, 33.3, 99.9, 100):
        assert len(theme.bar_text(pct, 14, theme.CYAN).plain) == 14, pct

    assert theme.bar_text(100, 10, theme.CYAN).plain == "█" * 10
    # An empty bar is all track, and the track is drawn as spaces on a background colour
    # rather than as a dotted glyph — that is the whole difference from `bar`.
    assert theme.bar_text(0, 10, theme.CYAN).plain == " " * 10


def test_disk_groups_collapse_by_default():
    """Four hosts × four groups is twenty rows before the VM list even starts.

    The host line answers the usual question; the groups are the drill-down, so `b`
    reveals them the same way `e` reveals per-VM disks on the same page.
    """
    import inspect

    from zcli_vsphere import pageview
    from zcli_vsphere.tui.detail import DetailScreen

    source = inspect.getsource(DetailScreen.on_key)
    assert 'event.key == "b"' in source
    assert "_groups_expanded" in source

    rows = inspect.getsource(pageview._vsan_balance_rows)
    assert "if not expanded:" in rows, "groups are hidden until asked for"
    assert "indent=6" in rows, "and indented under their host when shown"


def test_the_expand_hint_lives_in_the_block_heading():
    """Two earlier attempts put it where it broke the layout.

    In the row label it widened the measured label column for every row on the page; in
    the header row it overflowed a line already sized to the pane. The block heading is
    free-width and affects nothing.
    """
    import inspect

    from zcli_vsphere import pageview
    from zcli_vsphere.tui.detail import DetailScreen

    heading = inspect.getsource(DetailScreen._vsan_heading)
    assert "collapse" in heading and "expand" in heading

    rows = inspect.getsource(pageview._vsan_balance_rows)
    # The hint text, not the word: `_groups_expanded` is the state and belongs here.
    assert "to expand" not in rows and "to collapse" not in rows, (
        "the hint must not be in a row or a header"
    )


def test_bar_width_follows_the_terminal():
    """Textual reports the terminal size from the driver — the same value `tput cols`
    gives, and it updates on resize — so the bar is measured, never assumed."""
    import inspect

    from zcli_vsphere import theme
    from zcli_vsphere.config import Settings
    from zcli_vsphere.tui.detail import DetailScreen

    assert "self.content_width()" in inspect.getsource(DetailScreen._ds_blocks)

    auto = Settings()
    assert auto.auto_bars, "auto-size is the default — one layout for every terminal"
    # More room means a wider bar, up to a ceiling; less room means a narrower one, down
    # to a floor. Both bounds exist because a bar outside them stops carrying information.
    assert theme.bar_cells(30, auto) > theme.bar_cells(12, auto)
    assert theme.bar_cells(500, auto) == theme.BAR_MAX
    assert theme.bar_cells(1, auto) == theme.BAR_MIN


def test_collapsed_rows_say_so_on_the_row():
    """A hint in a heading tells you a key exists; a triangle tells you *this line* opens.

    The hint alone was missed entirely — the rows gave no sign there was anything behind
    them, which is the only place the reader is actually looking.
    """
    import inspect

    from zcli_vsphere import pageview
    from zcli_vsphere.tui.detail import DetailScreen

    balance = inspect.getsource(pageview._vsan_balance_rows)
    assert '"▾" if expanded else "▸"' in balance

    vms = inspect.getsource(DetailScreen._datastore_vms)
    assert '"▸ "' in vms and '"▾ "' in vms, "the VM rows that `e` opens need it too"


def test_a_heading_may_carry_a_styled_key():
    """The key in a heading is coloured like every other key in the app.

    Headings were plain strings, so a hint inside one rendered in the heading's own colour
    and read as prose rather than as something you press.
    """
    import inspect

    from zcli_vsphere.tui.detail import DetailScreen

    assert "isinstance(heading, Text)" in inspect.getsource(DetailScreen._sections)
    assert "key_hint" in inspect.getsource(DetailScreen._heading_with_hint)


def test_inline_shortcuts_share_one_convention():
    """`[b to expand disk groups]` — brackets muted, the key in the footers' amber.

    Without the brackets a hint reads as part of the heading beside it, which is how the
    first version of this went unnoticed entirely.
    """
    from zcli_vsphere import theme
    from zcli_vsphere.tui.widgets import key_hint

    hint = key_hint("b", "expand disk groups")
    assert hint.plain == "[b to expand disk groups]"

    keyed = [sp for sp in hint.spans if theme.AMBER in str(sp.style)]
    assert len(keyed) == 1, "exactly the key is amber"
    assert hint.plain[keyed[0].start:keyed[0].end] == "b"


def test_widths_are_measured_from_the_widget_not_the_terminal():
    """Textual takes the terminal size from the driver — `shutil.get_terminal_size()`,
    i.e. TIOCGWINSZ, refreshed on SIGWINCH — then lays the CSS out on top of it.

    So the number a block should size itself against is the width of the widget it is
    drawn into, which Textual has already computed. Subtracting a hardcoded pane width
    from the terminal width duplicates the stylesheet in Python, and was one cell wrong at
    every terminal size.
    """
    import inspect

    from zcli_vsphere.tui.detail import DetailScreen

    source = inspect.getsource(DetailScreen.content_width)
    assert '"#info"' in source and ".size.width" in source, "it must ask the widget"
    assert "info_width(self.app.size.width)" in source, "with the estimate as a fallback"

    # The consumers use the measurement.
    for method in (DetailScreen._ds_blocks, DetailScreen._cluster_blocks):
        assert "self.content_width()" in inspect.getsource(method)


def test_auto_size_bars_is_a_setting_on_both_surfaces():
    """The parity rule applies to settings too: F10 and `config set` write the same field.

    Auto-size covers the range the tool is actually used across — a 80x24 serial console
    to a 240-column ultrawide — and turning it off pins a width for anyone who wants the
    picture identical between terminals.
    """
    import typer.main

    from zcli_vsphere.cli import app as cli_app
    from zcli_vsphere.config import Settings
    from zcli_vsphere.tui.settings import OPTIONS

    assert {"auto_bars", "bar_width"} <= set(Settings.model_fields)
    assert Settings().auto_bars, "auto-size is the default"

    on_f10 = {option.attr for option in OPTIONS}
    assert set(Settings.model_fields) == on_f10, "every stored setting is reachable on F10"

    config_group = typer.main.get_command(cli_app).commands["config"]
    assert "set" in config_group.commands, "and every one of them from the CLI"
    assert "settings" in config_group.commands, "which must also be able to show them"


def test_the_palette_draws_the_same_bar_whatever_was_on_screen_before():
    """A usage bar reads its cell count from a module global — a Column.get takes only a
    row, so how wide the output may be cannot travel with it. The palette renders columns
    through the same descriptors, so it drew a host's bar at the Storage view's width and
    this field then chopped it mid-bar. Only running the two tests in one process
    showed it, which is why it is asserted rather than snapshotted.
    """
    import asyncio

    from textual.widgets import Static

    from tests.pilot import settle
    from zcli_vsphere import objects, theme
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import PALETTE_BAR, ZcliApp

    async def palette_after(before: list[str]) -> str:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            for key in [*before, "ctrl+k", *"h:"]:
                await pilot.press(key)
            await settle(pilot)
            return app.screen.query_one("#results", Static).render().plain

    # Straight to Ctrl+K, or through the Storage list — which sizes bars for its own
    # table, wider than this field, and used to leave them that way.
    direct = asyncio.run(palette_after([]))
    after_storage = asyncio.run(palette_after(["5"]))

    assert theme.BAR_FULL in direct, "the host hits show their CPU and memory usage"
    assert direct == after_storage, "and show it identically whatever drew last"
    # The bar is sized from the pane, never under the old fixed width.
    assert PALETTE_BAR <= objects.bar_cells() <= theme.BAR_MAX


def test_a_list_view_measures_every_column_against_its_rows():
    """Declared widths were the table telling the terminal how much room it had, and being
    wrong in both directions: TYPE took seven cells to say `dvpg`, NAME truncated at twenty
    with a hundred and eighty to spare. One helper decides all of them now, so a column
    cannot acquire a private sizing rule here."""
    import inspect

    from zcli_vsphere.tui.app import ListScreen

    source = inspect.getsource(ListScreen._populate)
    # One helper decides every width. It may be told the indent in front of the name column
    # (a grouped view's stem), but the sizing rule itself stays in `objects.column_width`.
    assert "objects.column_width(column, rows" in source
    assert "column.width" not in source, "no column may size itself in the view"


def test_a_hand_edited_config_cannot_draw_an_absurd_bar():
    """The store is a file an operator can edit. The clamp lives on the model, so it holds
    however the value arrives — F10, `config set`, or a text editor."""
    from zcli_vsphere.config import Settings

    assert Settings(bar_width=9000).bar_width == theme_bar_max()
    assert Settings(bar_width=-5).bar_width == theme_bar_min()


def theme_bar_max() -> int:
    from zcli_vsphere import theme

    return theme.BAR_MAX


def theme_bar_min() -> int:
    from zcli_vsphere import theme

    return theme.BAR_MIN


def test_a_fixed_width_still_yields_to_the_pane():
    """A fixed width is a request, not a guarantee.

    Honouring 40 cells in a pane that has 12 wraps the line, which loses more than the
    bar was worth — so the space wins, and the settings screen says why rather than
    showing a number that disagrees with the setting above it.
    """
    from zcli_vsphere import theme
    from zcli_vsphere.config import Settings

    pinned = Settings(auto_bars=False, bar_width=40)
    assert theme.bar_cells(100, pinned) == 40, "given room, the request is honoured"
    assert theme.bar_cells(12, pinned) == 12, "in a 12-cell space it takes 12"

    import asyncio

    from textual.widgets import Static

    from tests.pilot import open_screen, running
    from zcli_vsphere.tui.settings import SettingsScreen

    async def preview() -> str:
        # Narrow enough that 40 cells cannot be honoured, which is the case the note is
        # for. Read off the rendered widget: the sentence existing in `_paint_preview` and
        # the sentence appearing under the bar are different claims, and only the second
        # one is the promise.
        async with running(size=(70, 30)) as (app, pilot):
            app.settings = Settings(auto_bars=False, bar_width=40)
            screen = await open_screen(app, pilot, SettingsScreen())
            drawn = screen.query_one("#settings-text", Static).render()
            return getattr(drawn, "plain", str(drawn))

    line = next(row for row in asyncio.run(preview()).splitlines() if "cells" in row)
    assert "18 cells" in line, line
    assert "40 will not fit this terminal" in line, line


def test_figures_give_way_before_the_bar_does():
    """At 80 columns "7.8 GB used of 27.0 GB" and a bar do not both fit.

    Order of sacrifice: the prose first, then the bar down to its floor, and the name
    column never — a truncated mount path or datastore name is the one thing on the line
    that cannot be inferred from the rest of it.
    """
    import inspect

    from zcli_vsphere import pageview
    from zcli_vsphere.tui.detail import DetailScreen

    source = inspect.getsource(DetailScreen.fit_figures)
    assert "theme.BAR_MIN" in source, "the prose goes only once the bar is at its floor"

    # The VM page's three fits are handed to the shared builder from here. The datastore
    # cluster's page makes the same choice in `pageview`, where the command line makes it
    # too — it was a copy of this rule on one surface, and `info` had no page at all.
    assert "fit_figures" in inspect.getsource(DetailScreen._vm_blocks)
    assert "theme.BAR_MIN" in inspect.getsource(pageview.pod_blocks), (
        "the cluster page's figures no longer give way before its bar does")


def test_the_action_pane_narrows_on_a_small_terminal():
    """At 80 columns a 40-cell action pane left the information pane 38 — not enough for a
    table with a label column. The actions are a keyed list and lose far less by narrowing.
    """
    import inspect
    from pathlib import Path

    from zcli_vsphere.tui.detail import COMPACT_ACTIONS, NARROW_TERMINAL, DetailScreen

    assert 80 < NARROW_TERMINAL <= 100 and COMPACT_ACTIONS < 40
    css = Path("zcli_vsphere/tui/style.tcss").read_text()
    assert "#actionpane.compact" in css, "the width lives in the stylesheet, not in Python"
    assert f"width: {COMPACT_ACTIONS}" in css, "and the constant agrees with it"
    assert "compact" in inspect.getsource(DetailScreen._fit_panes)
    # Applied on mount as well as on resize: starting small must look like resizing small.
    assert "_fit_panes" in inspect.getsource(DetailScreen.on_mount)


def test_a_resize_rebuilds_once_not_per_event():
    """Every width on the page is baked into text, so a resize changes content and not
    just layout — and rebuilding re-reads performance counters. Dragging a window across
    twenty columns must cost one rebuild, not twenty."""
    import inspect

    from zcli_vsphere.tui.detail import DetailScreen

    source = inspect.getsource(DetailScreen.on_resize)
    assert "set_timer" in source and ".stop()" in source, "the redraw is coalesced"


def test_palette_arrows_move_the_cursor_and_enter_opens_it():
    """Real keys, not a binding table.

    The arrows did nothing at all in the first palette, and a test asserting the binding
    existed would have passed — that mistake has already cost one crash on the left arrow
    in the tree. So this drives the keyboard and reads back what the pane selected.
    """
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import PaletteScreen, ZcliApp

    async def check():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.push_screen(PaletteScreen())
            await pilot.pause()
            screen = app.screen
            first = screen._flat[0]["moref"]

            await pilot.press("down", "down")
            await pilot.pause()
            moved = screen.cursor
            selected = screen._flat[screen.cursor]["moref"]

            await pilot.press("up")
            await pilot.pause()
            back = screen.cursor

            # And the arrow reaches the screen rather than the focused Input: Textual
            # resolves bindings from the focused widget upward, which is why the expand key
            # cannot be Ctrl+E — Input binds that to end-of-line and wins.
            for _ in range(200):
                await pilot.press("up")
            await pilot.pause()
            return first, moved, selected, back, screen.cursor

    first, moved, selected, back, clamped = asyncio.run(check())
    assert moved == 2, "two downs move two rows"
    assert selected != first, "and the selection follows the cursor"
    assert back == 1, "up comes back"
    assert clamped == 0, "and stops at the top rather than going negative"


def test_palette_enter_opens_the_selected_row_not_the_first():
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def check():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            # Opened through the app rather than pushed directly: the callback that turns a
            # dismissal into an open lives in ZcliApp.action_palette, so a test that pushes
            # the screen itself proves the palette works and nothing about the jump.
            await pilot.press("ctrl+k")
            await pilot.pause()
            await pilot.press("down", "down")
            await pilot.pause()
            wanted = app.screen._flat[app.screen.cursor]["moref"]
            await pilot.press("enter")
            await settle(pilot)
            return wanted, getattr(app.screen, "row", {}).get("moref"), type(app.screen).__name__

    wanted, opened, screen = asyncio.run(check())
    assert opened == wanted, f"enter must open what the cursor is on (landed on {screen})"


def test_palette_groups_expand_on_a_control_key():
    """Typing is what drives this pane, so a plain letter cannot be the expand key.

    Ctrl+E was the obvious choice and is doubly taken: Textual's Input binds it to
    end-of-line and wins as the focused widget, and Ctrl+E is the connection manager
    everywhere else in the app.
    """
    import asyncio

    from textual.widgets import Input

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import PaletteScreen, ZcliApp

    keys = {b.key for b in PaletteScreen.BINDINGS}
    assert "ctrl+o" in keys and "ctrl+e" not in keys
    input_keys = {k for b in Input.BINDINGS for k in str(getattr(b, "key", b)).split(",")}
    assert not (keys & input_keys), f"the palette must not fight the Input: {keys & input_keys}"

    async def check():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            app.push_screen(PaletteScreen())
            await pilot.pause()
            screen = app.screen
            # Land the cursor on a group that actually has hidden rows.
            while screen.cursor < len(screen._flat) - 1 and not screen._hidden.get(
                    screen._tags[screen.cursor]):
                await pilot.press("down")
                await pilot.pause()
            tag = screen._tags[screen.cursor]
            before = len(screen._flat)
            await pilot.press("ctrl+o")
            await pilot.pause()
            opened = len(screen._flat)
            await pilot.press("ctrl+o")
            await pilot.pause()
            return tag, before, opened, len(screen._flat), screen._hidden.get(tag)

    tag, before, opened, closed, hidden = asyncio.run(check())
    assert opened > before, f"ctrl+o must reveal the hidden {tag} rows"
    assert closed == before, "and collapse them again"
    assert hidden, "the fixture must actually have a capped group for this to prove anything"


def test_palette_says_what_is_hidden_and_how_to_see_it():
    """A count alone is not an affordance. The group header carries the state marker and
    names the key beside it — the same convention the vSAN page uses.

    Read off the drawn list. This used to assert `'f"   ▸ {hidden} hidden"' in source`,
    which is a claim about a formatting literal: it breaks on a space nobody can see and
    passes if the header stops being drawn at all.
    """
    import asyncio

    from textual.widgets import Input, Static

    from tests.pilot import open_screen, running
    from zcli_vsphere.tui.app import PaletteScreen

    async def drawn() -> list[str]:
        async with running(size=(100, 30)) as (app, pilot):
            screen = await open_screen(app, pilot, PaletteScreen())
            # The hint sits on the header of the group the cursor is *in*. The cursor opens
            # on the first group, which — with the VMs last in the order — need not be a
            # capped one, so land it on a row of the first group that is.
            first_capped = next(index for index, tag in enumerate(screen._tags)
                                if screen._hidden.get(tag))
            screen.cursor = first_capped
            screen._repaint(screen.query_one(Input).value, keep_cursor=True)
            results = screen.query_one("#results", Static).render()
            return getattr(results, "plain", str(results)).splitlines()

    lines = asyncio.run(drawn())
    capped = [line for line in lines if "hidden" in line]
    assert capped, f"no group was capped, so nothing proves the marker: {lines[:6]}"

    # The marker sits at the end of the header, not in the left gutter: that column is the
    # row cursor's, and it is the same triangle.
    for line in capped:
        assert "▸" in line, line
        assert line.index("▸") > line.index("hidden") - 12, (
            f"the marker belongs beside the count, not in the cursor column: {line}")

    # And the key sits beside the count on the one group the cursor is in, in the bracketed
    # form used everywhere else — a number with no way to act on it is not an affordance,
    # and the same key on every group is the same key three times on one screen.
    hinted = [line for line in capped if "^O" in line]
    assert len(hinted) == 1, f"the key belongs on exactly the cursor's group: {hinted}"
    assert "[^O to expand]" in hinted[0], hinted[0]


def test_palette_does_not_research_on_every_arrow_press():
    """Moving the cursor repaints, and a repaint must not re-match the whole inventory: the
    answer is identical and on a large vCenter the list is thousands of rows."""
    import inspect

    from zcli_vsphere.tui.app import PaletteScreen

    plan = inspect.getsource(PaletteScreen._plan)
    assert "self._searched" in plan, "the result is cached against the query it came from"
    assert "_move" not in plan
    assert "keep_cursor=True" in inspect.getsource(PaletteScreen._move)


def test_expanding_a_group_with_nothing_hidden_is_a_no_op():
    """Otherwise the header claims a state the group cannot be in — "all 3 shown" on a
    group that was never capped."""
    import inspect

    from zcli_vsphere.tui.app import PaletteScreen

    source = inspect.getsource(PaletteScreen.action_expand)
    assert "self._hidden.get(tag)" in source and "return" in source


def test_palette_rows_respond_to_the_mouse():
    """The results are one Static, so there is nothing for Textual to make clickable — the
    line the pointer landed on has to be looked up in the maps built while drawing.

    Single click selects, double click opens: the same pair as the explorer tree, rather
    than a second gesture to learn. Verified while scrolled, because a Static's coordinate
    space is the whole rendered body and getting that wrong would select the wrong object —
    silently, and only once the list is long enough to scroll.
    """
    import asyncio

    from textual.geometry import Offset

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def check():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 20)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+k")
            await pilot.pause()
            screen = app.screen

            # Expand and walk down far enough that the pane is genuinely scrolled.
            await pilot.press("ctrl+o")
            await pilot.pause()
            for _ in range(24):
                await pilot.press("down")

            # Wait for the layout to settle rather than assuming one pause was enough. Read
            # under load, `size.height` can still be 0 and the scroll offset unapplied, and
            # this test then clicked a line computed from a state that no longer held — a
            # flake that only appeared in a full run, roughly one time in four.
            # Wait for the layout to settle rather than assuming one pause was enough. Read
            # under load, `size.height` can still be 0 and the scroll offset unapplied, and
            # this test then clicked a line computed from a state that no longer held — a
            # flake that only appeared in a full run, roughly one time in four.
            #
            # The scroll is animated, so the wait has to be for the animation and not for
            # the event loop: settling first and reading after is what makes the reading
            # below the one the click is computed from. A second loop that watched for two
            # consecutive readings to agree stood here instead, and did not help — it never
            # re-read `visible`, so the stale line was still the line that got clicked.
            pane = screen.query_one("#palette-results")
            await pilot.wait_for_scheduled_animations()
            await settle(pilot)
            top, height = pane.scroll_offset.y, pane.size.height
            visible = [ln for ln in sorted(screen._row_at) if top <= ln < top + height]
            assert top > 0, "the pane must actually be scrolled for this to prove anything"
            assert len(visible) >= 2, "and show at least two clickable rows"

            line = visible[1]
            wanted = screen._row_at[line]
            await pilot.click("#results", offset=Offset(20, line))
            await settle(pilot)
            selected = screen.cursor

            moref = screen._flat[screen.cursor]["moref"]
            await pilot.click("#results", offset=Offset(20, line), times=2)
            await settle(pilot)
            return wanted, selected, moref, getattr(app.screen, "row", {}).get("moref")

    wanted, selected, moref, opened = asyncio.run(check())
    assert selected == wanted, "a click selects the row under the pointer, scrolled or not"
    assert opened == moref, "and a double click opens it"


def test_palette_groups_open_on_a_click_too():
    """Whatever a key can do here the mouse can do: the header carries the triangle, and the
    "+N more" line is the one that says rows are missing, so both open the group."""
    import asyncio

    from textual.geometry import Offset

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def check(which: str):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+k")
            await pilot.pause()
            screen = app.screen
            # A group with rows actually hidden — the first group is not always capped now
            # that the VMs, the big group, sit last in the order.
            tag = next(t for t in screen._tags if screen._hidden.get(t))
            lines = sorted(ln for ln, t in screen._group_at.items() if t == tag)
            # The header is the first line of the group; the "+N more" line is the last.
            line = lines[0] if which == "header" else lines[-1]
            before = len(screen._flat)
            await pilot.click("#results", offset=Offset(10, line))
            await pilot.pause()
            return before, len(screen._flat), tag in screen._expanded

    for which in ("header", "more"):
        before, after, expanded = asyncio.run(check(which))
        assert after > before, f"clicking the {which} must reveal the hidden rows"
        assert expanded


def test_the_palette_fits_the_terminal_it_is_drawn_on():
    """The results pane was a fixed 24 lines, so on a 24-row terminal the footer — the moref,
    the path and the hints — was pushed off the bottom of the screen entirely."""
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def check(rows: int):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, rows)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+k")
            await pilot.pause()
            footer = app.screen.query_one("#palette-preview")
            return footer.region.y + footer.region.height

    for rows in (20, 24, 30, 40):
        bottom = asyncio.run(check(rows))
        assert bottom <= rows, f"at {rows} rows the palette footer ends at {bottom}"


def test_a_click_in_the_palette_does_not_take_the_keyboard():
    """A scrollable container takes focus when clicked, and then owns the keyboard.

    That silently broke the pane: after any click, typing no longer reached the Input and
    the arrows scrolled the results instead of moving the cursor. Neither raised anything —
    the mouse tests passed and the pane was unusable.
    """
    import asyncio

    from textual.geometry import Offset
    from textual.widgets import Input

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def check():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+k")
            await pilot.pause()
            screen = app.screen

            await pilot.click("#results", offset=Offset(20, screen._lines[2]))
            await pilot.pause()
            focused = type(app.focused).__name__

            await pilot.press("e", "s", "x")
            await pilot.pause()
            typed = screen.query_one(Input).value

            before = screen.cursor
            await pilot.press("down")
            await pilot.pause()
            return focused, typed, before, screen.cursor

    focused, typed, before, after = asyncio.run(check())
    assert focused == "Input", "the Input keeps focus for the whole life of this pane"
    assert typed == "esx", "typing after a click must still filter"
    assert after == before + 1, "and the arrow must still move the cursor, not scroll"


def test_the_picker_navigates_and_opens_by_arrow_and_mouse():
    """Two ways in: the arrows and the mouse.

    Checked while scrolled, for the same reason as the palette: the list is one Static, so a
    click carries a content line and mistaking it for a viewport line selects the wrong
    object as soon as the list is long enough to scroll.
    """
    import asyncio

    from textual.geometry import Offset

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.detail import DetailScreen

    async def check():
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        # A host: enough related objects that the picker has to scroll.
        host = rows_for(session, "h")[0]
        async with app.run_test(size=(110, 32)) as pilot:
            await pilot.pause()
            app.push_screen(DetailScreen(host))
            await settle(pilot)
            await pilot.press("g")
            await pilot.pause()
            picker = app.screen
            assert len(picker.rows) > 12, "a list worth scrolling"

            for _ in range(20):
                await pilot.press("down")
            await pilot.pause()
            pane = picker.query_one("#picker-body")
            top, height = pane.scroll_offset.y, pane.size.height
            assert top > 0, "the picker must actually be scrolled here"

            line = [ln for ln in sorted(picker._row_at) if top <= ln < top + height][1]
            wanted = picker._row_at[line]
            await pilot.click("#picker-list", offset=Offset(20, line))
            await pilot.pause()
            clicked = picker.cursor

            moref = picker.rows[picker.cursor]["moref"]
            await pilot.click("#picker-list", offset=Offset(20, line), times=2)
            await settle(pilot)
            return wanted, clicked, moref, getattr(app.screen, "row", {}).get("moref")

    wanted, clicked, moref, opened = asyncio.run(check())
    assert clicked == wanted, "a click selects the row under the pointer"
    assert opened == moref, "and a double click opens it"


def test_navigation_chains_from_one_object_to_the_next():
    """The whole point: a vApp to one of its VMs, that VM to its datastore, and onward. One
    hop working proves nothing if the page you land on is a dead end."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.detail import DetailScreen

    async def check():
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        vapp = rows_for(session, "va")[0]
        visited = []
        async with app.run_test(size=(110, 32)) as pilot:
            await pilot.pause()
            app.push_screen(DetailScreen(vapp))
            await settle(pilot)
            for _ in range(3):
                await pilot.press("g")
                await pilot.pause()
                picker = app.screen
                if not getattr(picker, "rows", None):
                    break
                await pilot.press("enter")
                await settle(pilot)
                visited.append((app.screen.row["tag"], app.screen.row["moref"]))
        return visited

    visited = asyncio.run(check())
    assert len(visited) == 3, f"three hops, got {visited}"
    # vApp to a member VM, that VM to the cluster it sits in — clusters lead the related
    # order now, so they are the first hop from a VM — and on toward a host. The third hop
    # is allowed to come back (a host's VMs are genuinely related, the one just left
    # included), so the assertion is on the route, not on never repeating.
    assert [tag for tag, _moref in visited][:2] == ["vm", "cl"], visited


def test_related_is_reachable_from_the_cli_too():
    """Parity: the same resolver behind the TUI's `v` and `zcli-vsphere related`."""
    import inspect

    import typer.main

    from zcli_vsphere.cli import app as cli_app
    from zcli_vsphere.cli.find_cmds import related_cmd

    assert "related" in typer.main.get_command(cli_app).commands
    assert "related.related(" in inspect.getsource(related_cmd)


def test_the_picker_filters_as_you_type():
    """A host on a busy cluster has a hundred related objects, and scrolling to one of them
    is not navigation. The filter is always on — no key to press first — and the arrows keep
    working on whatever is left.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.detail import DetailScreen

    async def check():
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        host = rows_for(session, "h")[0]
        async with app.run_test(size=(110, 30)) as pilot:
            await pilot.pause()
            app.push_screen(DetailScreen(host))
            await settle(pilot)
            await pilot.press("g")
            await pilot.pause()
            picker = app.screen
            everything = len(picker.rows)
            focused = type(app.focused).__name__

            for char in "vsan":
                await pilot.press(char)
            await pilot.pause()
            narrowed = [r.get("name") for r in picker.rows]

            # The arrows must still move the cursor, not the text caret.
            await pilot.press("down")
            await pilot.pause()
            moved = picker.cursor

            # And Enter opens what the cursor is on, from the filtered list.
            wanted = picker.rows[picker.cursor]["moref"]
            await pilot.press("enter")
            await settle(pilot)
            opened = getattr(app.screen, "row", {}).get("moref")

            return everything, focused, narrowed, moved, wanted, opened

    everything, focused, narrowed, moved, wanted, opened = asyncio.run(check())
    assert focused == "Input", "the filter has focus from the moment the pane opens"
    assert everything > len(narrowed) > 0, f"'vsan' should narrow {everything} rows"
    assert all("vsan" in name for name in narrowed), narrowed
    assert moved == 1, "the arrow moves the row cursor, not the text caret"
    assert opened == wanted, "enter opens the selection from the filtered list"


def test_the_picker_filter_takes_a_type_prefix():
    """`ds:` restricts to one type — the shorthand Ctrl+K already uses, so it is one
    convention rather than two."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.detail import DetailScreen

    async def check():
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        async with app.run_test(size=(110, 30)) as pilot:
            await pilot.pause()
            app.push_screen(DetailScreen(rows_for(session, "h")[0]))
            await settle(pilot)
            await pilot.press("g")
            await pilot.pause()
            picker = app.screen
            for char in ("p", "g", ":"):
                await pilot.press(char)
            await pilot.pause()
            tags = {tag for tag, _rows in picker.groups}
            for char in "zzz":
                await pilot.press(char)
            await pilot.pause()
            return tags, picker.rows, picker.query_one("#picker-hint").render().plain

    tags, rows_left, hint = asyncio.run(check())
    assert tags == {"pg"}, f"a pg: prefix must leave only networks, got {tags}"
    assert not rows_left, "and a query matching nothing leaves nothing"
    assert "nothing matches" in hint, "said out loud rather than as an empty pane"


def _framework_private() -> set[str]:
    """Every `self._x` Textual's own base classes assign in their constructors.

    Not `dir(Screen)`: `_closed` is an *instance* attribute set in `MessagePump.__init__`
    and never appears on the class, so a name-based check cannot see the one collision
    that has actually happened here — a set assigned over it, which the framework replaced
    with a bool the moment the screen closed.
    """
    import ast
    import inspect
    import textwrap

    from textual.screen import Screen
    from textual.widget import Widget

    names: set[str] = set()
    for base in {*Screen.__mro__, *Widget.__mro__}:
        init = base.__dict__.get("__init__")
        if init is None:
            continue
        try:
            source = textwrap.dedent(inspect.getsource(init))
        except (OSError, TypeError):
            continue
        for node in ast.walk(ast.parse(source)):
            targets = (node.targets if isinstance(node, ast.Assign)
                       else [node.target] if isinstance(node, ast.AnnAssign) else [])
            names.update(
                t.attr for t in targets
                if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                and t.value.id == "self" and t.attr.startswith("_")
                and not t.attr.startswith("__")
            )
    return names


def test_no_widget_may_shadow_a_textual_dom_attribute():
    """Twice now: `self.query = ""` on a Screen shadowed the DOM lookup and blew up at push
    time; `self.display = [...]` on a widget shadowed Textual's own visibility property and
    failed to render with a CSS error. Both times the traceback pointed inside Textual.

    So this checks every Screen *and* every Widget, and everything the base classes define —
    properties and reactives as well as methods, which is why the first version missed
    `display`.
    """
    from textual.screen import Screen
    from textual.widget import Widget

    def reserved_on(base) -> set[str]:
        out = set()
        for name in dir(base):
            if name.startswith("_"):
                continue
            attr = getattr(base, name, None)
            if callable(attr) or isinstance(attr, property) or hasattr(attr, "__get__"):
                out.add(name)
        return out

    # Names a screen or widget is meant to set are not shadowing: Textual's own __init__
    # takes them, and its reactives exist to be assigned.
    allowed = {"name", "id", "classes", "title", "sub_title", "loading", "disabled",
               "tooltip", "expand", "shrink", "markup", "can_focus", "border_title",
               "border_subtitle", "auto_refresh", "styles",
               # `display` is a reactive like `loading` beside it: assigning it is how a
               # widget is shown and hidden, which the inline spinner does.
               "display"}
    reserved = (reserved_on(Screen) | reserved_on(Widget)) - allowed

    # Every module in the package, walked rather than listed. The hand-written list is
    # what let this through a third time: `nics.py` was written months after the guard and
    # nobody thought to add it, so `self.query = ""` shadowed the DOM lookup again and the
    # traceback pointed inside Textual's compose. A guard that has to be remembered is a
    # guard that is not enforcing anything.
    import importlib
    import pkgutil

    import zcli_vsphere.tui as tui_package

    modules = [importlib.import_module(f"zcli_vsphere.tui.{info.name}")
               for info in pkgutil.iter_modules(tui_package.__path__)]
    assert len(modules) > 10, f"only {len(modules)} TUI modules found — is the walk working?"

    for module in modules:
        for name in dir(module):
            obj = getattr(module, name)
            if not isinstance(obj, type) or not issubclass(obj, (Screen, Widget)):
                continue
            # Ours, not Textual's own classes imported here: the framework is entitled to
            # its own privates, and reading them as offences finds `Input._selecting`.
            if not obj.__module__.startswith("zcli_vsphere"):
                continue
            # Every method, not just `__init__`: the collision that cost the most —
            # `self._nodes`, which is Textual's own child list — was assigned in the
            # method that fills the tree, and a guard reading constructors walked past it.
            methods = [v for v in vars(obj).values() if callable(v)]
            if not methods:
                continue
            import ast
            import inspect as _inspect
            import textwrap as _textwrap

            def _self_targets(node):
                """Every `self.x` this statement assigns to.

                Annotated assignments included. `self._closed: set[str] = set()` is an
                `AnnAssign` and not an `Assign`, so reading only the latter walked past
                the one line this test exists to catch.
                """
                if isinstance(node, ast.Assign):
                    targets = node.targets
                elif isinstance(node, ast.AnnAssign):
                    targets = [node.target]
                else:
                    return []
                return [t.attr for t in targets
                        if isinstance(t, ast.Attribute)
                        and isinstance(t.value, ast.Name) and t.value.id == "self"]

            assigned = set()
            for method in methods:
                try:
                    source = _textwrap.dedent(_inspect.getsource(method))
                except (OSError, TypeError):
                    continue
                for node in ast.walk(ast.parse(source)):
                    assigned.update(_self_targets(node))
            clash = assigned & reserved
            assert not clash, f"{obj.__name__} shadows Textual's {sorted(clash)}"
            # And the private half, which this test skipped until a `self._closed` set
            # was assigned over `Screen`'s own flag: the framework replaced it with a
            # bool the moment the screen closed, and the failure read as "argument of
            # type 'bool' is not iterable" from a line that mentions no bool.
            private = _framework_private()
            hidden = assigned & private
            assert not hidden, f"{obj.__name__} shadows Textual's private {sorted(hidden)}"


def test_a_debounced_rebuild_cannot_outlive_its_screen():
    """The resize rebuild is on a timer, and a page left during the wait leaves the timer
    holding a screen whose widgets are gone — NoMatches from inside Textual, with nothing in
    the traceback to say which screen or why. It surfaced only when two tests ran in the same
    session, which is the worst way to find out."""
    import inspect

    from zcli_vsphere.tui.detail import DetailScreen

    assert "_rebuild_after_resize" in inspect.getsource(DetailScreen.on_resize)
    guard = inspect.getsource(DetailScreen._rebuild_after_resize)
    assert "self.is_mounted" in guard


def test_no_filter_in_the_app_matches_the_inventory_path():
    """A filter is about the objects, not about where they live.

    Matching the path too makes `vm` select every object in a datacenter with a /vm folder
    above it, and `storage` select a whole tree — the query stops meaning what it says. Every
    filter goes through each type's `search_fields`, and none of them may name `path`.
    """
    import inspect

    from zcli_vsphere.objects import TYPES
    from zcli_vsphere.tui.detail import ChildPicker

    for tag, spec in TYPES.items():
        assert "path" not in spec.search_fields, f"{tag} would filter on its path"

    # Every filter now goes through one function, so that is where the rule is checked.
    from zcli_vsphere import inventory

    assert "inventory.matches(" in inspect.getsource(ChildPicker._filter), \
        "the picker must use the shared rule rather than its own"
    assert 'get("path"' not in inspect.getsource(inventory.matches)


def test_the_picker_filter_ignores_the_path():
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.detail import DetailScreen

    async def check():
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        async with app.run_test(size=(110, 30)) as pilot:
            await pilot.pause()
            app.push_screen(DetailScreen(rows_for(session, "h")[0]))
            await settle(pilot)
            await pilot.press("g")
            await pilot.pause()
            picker = app.screen
            # A folder some related VMs sit under, and which no object is called.
            assert any("/zcli-templates" in r.get("path", "") for r in picker.rows), "fixture"
            for char in "Workloads":
                await pilot.press(char)
            await pilot.pause()
            return [r.get("name") for r in picker.rows]

    assert asyncio.run(check()) == [], "a path fragment must match nothing"


def test_a_mac_address_finds_the_vm_that_owns_it():
    """What you have in your hand when a switch port or a DHCP lease is what led you here.

    MACs are not on the collected row — they live in `config.hardware.device` — so the index
    is built on the first MAC-shaped query and cached after. Measured against production: one
    call, 0.22 s for 77 VMs and 168 NICs, then 1 ms per search.
    """
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession

    session = DemoSession()
    index = inventory.macs(session)
    assert index, "the fixture must have NICs for this to prove anything"
    moref, macs = next((m, v) for m, v in index.items() if v)
    mac = macs[0]

    by_name = {r["moref"]: r.get("name") for r in inventory.rows_for(session, "vm")}
    for query in (mac, mac.upper(), mac[3:], mac.replace(":", "")):
        hits = [r["moref"] for rows in inventory.search(session, query).values() for r in rows]
        assert moref in hits, f"{query!r} should find {by_name.get(moref)}"


def test_only_a_mac_shaped_query_reads_virtual_hardware():
    """The index costs a call no other filter needs, so a plain name search must never
    trigger it — otherwise every keystroke in the palette pays for hardware nobody asked
    about."""
    from zcli_vsphere import inventory

    for query in ("00:50:56:00:00:01", "50:56:00", "005056", "0:50:5", "beef"):
        assert inventory.looks_like_a_mac(query), query
    for query in ("esxi11", "ssd", "zpod", "vm", "s", "10.60.60.12", ""):
        assert not inventory.looks_like_a_mac(query), query


def test_every_surface_filters_by_the_same_rule():
    """`vm list --filter X` and `vm off --filter X` must act on the same set. Two filters
    that disagree is the worst possible surprise for a power operation."""
    import inspect

    from zcli_vsphere.cli import inv_cmds, ops_cmds
    from zcli_vsphere.tui import app as app_module
    from zcli_vsphere.tui.detail import ChildPicker

    for source in (
        inspect.getsource(inv_cmds),
        inspect.getsource(ops_cmds),
        inspect.getsource(app_module.ListScreen),
        inspect.getsource(ChildPicker._filter),
    ):
        assert "inventory.matches(" in source or "matches(" in source


def test_no_config_key_in_the_live_files_is_unread():
    """A config key nothing reads is worse than no key: it documents behaviour that does not
    exist. `folder = "zclitest"` claimed every created object went there, and
    `teardown_required = true` claimed the suite enforced it — neither was ever read.
    """
    import re
    import tomllib
    from pathlib import Path

    here = Path(__file__).parent
    sources = "".join(p.read_text() for p in here.glob("*.py"))

    def leaves(node, path=""):
        for key, value in node.items():
            where = f"{path}.{key}" if path else key
            if isinstance(value, dict):
                yield from leaves(value, where)
            else:
                yield where, key

    # Sections handed to a caller whole rather than key by key: every property under
    # template.props is passed through as one dict, so its leaves are all in play.
    wholesale = ("template.props",)

    # Read as a set rather than one at a time: `_credentials` hands these straight to
    # `config.Environment(**raw)`, so no literal `["host"]` appears anywhere.
    as_a_set = ("host", "user", "password", "port", "insecure")

    unread = []
    for name in ("lab.toml",):
        if not (here / name).exists():          # the sdist leaves the credentials out
            continue
        config = tomllib.loads((here / name).read_text())
        for where, key in leaves(config):
            # Every lab hangs under `env.<name>.`; the paths above are written without it.
            where = where.split(".", 2)[2] if where.startswith("env.") else where
            if where.startswith(wholesale) or key in as_a_set:
                continue
            # Read as `spec["key"]`, or as `.get("key")` where a default is wanted.
            quoted = re.escape(key)
            if re.search(rf'''(\[\s*|\.get\(\s*)["']{quoted}["']''', sources):
                continue
            unread.append(f"{name}:{where}")
    assert not unread, f"nothing reads: {unread}"


def test_a_cli_render_cannot_change_what_the_tui_draws():
    """The usage-bar width is a module-level value on `objects`, because a Column.get takes
    only a row. So whatever rendered last owns it — and the CLI's table renderer, which sizes
    bars from the terminal, lives in the same process. A list view must set it from its own
    geometry before reading a cell, or its bars are whatever the CLI last decided.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import inventory, objects, render
    from zcli_vsphere.demo import DemoSession

    async def check(columns: int):
        from zcli_vsphere.tui.app import ListScreen, ZcliApp

        session = DemoSession()
        # A wide CLI table first, which leaves the global at its own width.
        render.table(objects.TYPES["ds"], inventory.rows_for(session, "ds"))
        leaked = objects.bar_cells()
        # And a value nothing computes, so inheriting is distinguishable from deciding.
        objects.set_bar_cells(17)

        app = ZcliApp(DemoSession())
        async with app.run_test(size=(columns, 30)) as pilot:
            await pilot.pause()
            app.push_screen(ListScreen("ds"))
            await settle(pilot)
            return leaked, objects.bar_cells()

    leaked, in_tui = asyncio.run(check(100))
    assert leaked > 20, "the CLI table should have widened the global (that is the hazard)"
    assert in_tui != 17, "the list view drew with whatever was left in the global"

    # Decided from its own geometry, which is what makes it a decision rather than a
    # coincidence: a narrower terminal gives a narrower bar.
    _leaked, narrower = asyncio.run(check(80))
    assert narrower < in_tui, (narrower, in_tui)


def test_opening_a_page_builds_it_once():
    """The initial layout arrives as a resize event, so the debounced resize rebuild fired on
    every open: two builds per page, the second re-reading performance counters."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.detail import DetailScreen

    async def check():
        from zcli_vsphere.tui.app import ZcliApp

        app = ZcliApp(DemoSession())
        row = inventory.rows_for(app.session, "h")[0]
        builds = []
        original = DetailScreen.render_all

        def counting(self):
            builds.append(1)
            return original(self)

        DetailScreen.render_all = counting
        try:
            async with app.run_test(size=(100, 30)) as pilot:
                await pilot.pause()
                app.push_screen(DetailScreen(row))
                await settle(pilot)
                # Past the 0.2 s debounce, so a stray rebuild would have landed.
                await asyncio.sleep(0.4)
                await settle(pilot)
                return len(builds)
        finally:
            DetailScreen.render_all = original

    assert asyncio.run(check()) == 1, "one open, one build"


def test_the_demo_session_implements_everything_the_real_one_offers():
    """Twice now a method was added to Session and the fixture lagged behind it.

    `collect_for` made the datastore page raise only on the demo; `keep_alive` failed every
    TUI test at once, because the app calls it on mount. Both were found by running the
    suite rather than by reading, which is luck rather than a check — a fixture that does
    not offer what the app may call is a trap waiting for the next method.
    """
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.vsphere import Session

    real = {
        name for name in vars(Session)
        if not name.startswith("_") and callable(getattr(Session, name, None))
    }
    missing = sorted(real - set(dir(DemoSession)))
    assert not missing, f"DemoSession does not implement: {missing}"


def test_the_template_manager_can_deploy_what_it_synced():
    """The catalog could put a template on a vCenter and then had nothing to say about
    using it: deploying meant finding the template in the explorer, or the CLI."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.templates import TemplateScreen

    # Deploy is an operation now, reached through `x` like every other one.
    assert "x" in {b.key for b in TemplateScreen.BINDINGS}
    assert any(op[2] == "action_deploy" for op in TemplateScreen.OPERATIONS)

    async def check():
        from zcli_vsphere.tui.app import ZcliApp

        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 40)) as pilot:
            await pilot.pause()
            app.push_screen(TemplateScreen())
            await settle(pilot)
            await pilot.press("x")
            await settle(pilot)
            await pilot.press("d")          # deploy, inside the actions pane
            await settle(pilot)
            name = type(app.screen).__name__
            said = "" if name == "ChildPicker" else app.screen.query_one(
                "#result").render().plain
            title = app.screen.query_one("#picker-title").render().plain if (
                name == "ChildPicker") else ""
            return name, title, said

    screen, title, said = asyncio.run(check())
    # With nothing synced, the fixture cannot open a picker — it must say so rather than
    # offer an empty list, and it must not blow up either.
    assert screen in ("TemplateScreen", "ChildPicker"), screen
    if screen == "ChildPicker":
        assert "deploy which template" in title
    else:
        assert "synced" in said or "connect" in said, f"it must explain itself: {said!r}"


def test_only_templates_present_on_this_vcenter_can_be_deployed():
    """The catalog is a local file and says nothing about what an environment has.
    Offering a template that was never synced here is the one thing this must not do."""
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.deploy import synced_rows

    session = DemoSession()
    on_vcenter = {r["name"] for r in rows_for(session, "tpl")}
    assert on_vcenter, "the fixture must have templates for this to prove anything"

    # A catalog naming one real template and one that was never synced. `zbox-13.6` is
    # the one in this vCenter's synced folder; the VCF services template sits elsewhere on
    # the same vCenter and must not be offered on a name match alone.
    real = "zbox-13.6"
    rows = synced_rows(session, {real: object(), "never-synced-anywhere": object()})
    assert [r["name"] for r in rows] == [real]


def test_the_deploy_form_offers_real_placement_and_prefilled_properties():
    """Placement comes from this vCenter, not from a text field: an operator picking a
    datastore should not have to remember its name, and a typo should not be possible."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.deploy import DeployForm
    from zcli_vsphere.tui.widgets import Choice

    async def check():
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        row = rows_for(session, "tpl")[0]
        async with app.run_test(size=(110, 40)) as pilot:
            await pilot.pause()
            app.push_screen(DeployForm(session, row))
            await settle(pilot)
            form = app.screen
            return {c.label: c.options for c in form.query(Choice)}, row

    choices, row = asyncio.run(check())
    # Compute is chosen from the explorer tree rather than a flat list, so its own options
    # are empty until something is picked — the tree is the list.
    assert "compute" in choices, "a clone needs somewhere to run"
    assert "datastore" in choices
    # Optional fields start blank: no datastore override means "wherever the template is".
    assert choices["datastore"][0] == ""
    assert "folder" in choices


def test_a_deploy_does_not_leave_the_new_vm_pathless():
    """Paths are indexed across the whole inventory, so anything that creates an object
    invalidates that index. Leaving it made a freshly deployed VM show an empty path
    everywhere — it did not exist when the index was built."""
    import inspect

    from zcli_vsphere.vsphere import Session

    source = inspect.getsource(Session.invalidate)
    assert "_paths.clear()" in source and "_names.clear()" in source


def test_a_password_property_is_not_printed_on_screen():
    """This form is read over shoulders and pasted into tickets, and the CLI's dry run
    already masks these. vCenter promotes a key whose name says password to a password type
    on import for the same reason."""
    import inspect

    from zcli_vsphere.tui.deploy import DeployForm

    source = inspect.getsource(DeployForm.compose)
    assert 'password" in key.lower()' in source
    assert "password=secret" in source


def test_an_ambiguous_sync_asks_instead_of_giving_up(monkeypatch):
    """`several datastores — choose one` was the end of the road in the TUI.

    build_plan is right to refuse — guessing which of twelve datastores a template lands on
    is not a decision a tool should make — but reporting that refusal and stopping left an
    operator on a real vCenter unable to sync at all. The refusal has to become a question.
    """
    import asyncio
    import types

    from tests.pilot import settle
    from tests.test_tui_snapshot import _seed_catalog
    from zcli_vsphere import importer
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.errors import UsageError
    from zcli_vsphere.tui.templates import TemplateScreen
    from zcli_vsphere.tui.widgets import Choice

    calls: list[dict] = []

    def fake_build_plan(session, template, **kw):
        calls.append(kw)
        if not kw.get("datastore"):
            raise UsageError("several datastores — choose one", detail="a, b, c")
        return types.SimpleNamespace(
            template=template, entity_name=template.name, replaces=None,
            folder_path=kw["folder_path"], folder_exists=True,
            datastore=types.SimpleNamespace(name=kw["datastore"]), method="auto",
        )

    monkeypatch.setattr(importer, "build_plan", fake_build_plan)

    async def check():
        from zcli_vsphere.tui.app import ZcliApp

        _seed_catalog()
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 40)) as pilot:
            await pilot.pause()
            app.push_screen(TemplateScreen())
            await settle(pilot)
            await pilot.press("x")
            await settle(pilot)
            await pilot.press("s")          # sync, inside the actions pane
            await settle(pilot)
            asked = type(app.screen).__name__
            if asked != "PlacementForm":
                return asked, None, calls

            options = {c.label: len(c.options) for c in app.screen.query(Choice)}
            for choice in app.screen.query(Choice):
                if choice.label == "datastore":
                    choice.index = 1
            await pilot.press("ctrl+s")
            await settle(pilot)
            return asked, options, calls

    asked, options, made = asyncio.run(check())
    assert asked == "PlacementForm", f"the refusal must become a question, got {asked}"
    assert options["datastore"] > 1, "and the question must list what to choose between"
    assert made[0].get("datastore") in (None, ""), "the first attempt auto-selects"
    assert made[-1].get("datastore"), "the retry carries the answer"


def test_the_placement_question_is_asked_once_for_a_batch():
    """Five templates going to one vCenter is one decision. Asking per template would be
    the same question five times, and nobody spreads a batch across five datastores."""
    import inspect

    from zcli_vsphere.tui.templates import TemplateScreen

    source = inspect.getsource(TemplateScreen._ask_placement)
    assert "self._build_plans(names, force, answers)" in source, "the answer covers the batch"


def test_the_placement_form_says_why_it_is_asking():
    """A form that appears with no explanation reads as a step someone added. The reason —
    vCenter's own words — is what makes it obviously a consequence of pressing sync."""
    import inspect

    from zcli_vsphere.tui.deploy import PlacementForm
    from zcli_vsphere.tui.templates import TemplateScreen

    assert "self.problem" in inspect.getsource(PlacementForm.compose)
    assert "ambiguous" in inspect.getsource(TemplateScreen._build_plans)


def test_reachability_decides_what_placement_offers():
    """A datastore is only a candidate if the hosts that would run the VM can see it.

    On a service-provider vCenter one host sees nine of twelve datastores. Offering the
    other three is offering a clone that fails at the end of the copy — so compute is chosen
    first and the rest of the form follows from it.
    """
    from zcli_vsphere import placement
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for

    session = DemoSession()
    everything = rows_for(session, "ds")
    assert len(everything) > 1, "the fixture needs several datastores to prove anything"

    # Nothing chosen yet: everything, because a form that starts empty looks broken.
    assert len(placement.reachable(session, None, "ds")) == len(everything)

    host = rows_for(session, "h")[0]
    assert placement.hosts_for(session, host) == [host]

    cluster = rows_for(session, "cl")[0]
    assert len(placement.hosts_for(session, cluster)) == len(rows_for(session, "h"))

    # A pool and a vApp carry no hosts of their own; the owning cluster is walked to.
    for tag in ("rp", "va"):
        rows = rows_for(session, tag)
        if rows:
            assert placement.hosts_for(session, rows[0]), f"{tag} must resolve to hosts"


def test_each_kind_of_compute_target_tells_the_planner_the_right_thing():
    """A cluster is a cluster, a pool and a vApp are both pools, a host is a constraint on
    top of one. Getting this wrong deploys somewhere the operator did not point at."""
    from zcli_vsphere import placement

    assert placement.plan_kwargs({"tag": "cl", "name": "c"}) == {"cluster": "c"}
    assert placement.plan_kwargs({"tag": "rp", "name": "p"}) == {"pool": "p"}
    assert placement.plan_kwargs({"tag": "va", "name": "v"}) == {"pool": "v"}
    assert placement.plan_kwargs({"tag": "h", "name": "h"}) == {"host": "h"}
    assert placement.plan_kwargs(None) == {}


def test_compute_is_chosen_from_a_tree_of_targets_only():
    """Compute is the one placement answer with a shape — a pool inside a cluster — so it is
    a tree. A modal one: the first version pushed the whole explorer over the form that
    asked the question, which covered everything and read as the app restarting rather than
    as answering a field.

    And only the four legal types. A tree with datastores and VMs in it invites picking one.
    """
    import inspect

    from textual.screen import ModalScreen

    from zcli_vsphere.tui.deploy import ComputeChoice, ComputePicker

    assert issubclass(ComputePicker, ModalScreen), "it must not cover the form it serves"
    source = inspect.getsource(ComputePicker)
    assert "placement.COMPUTE_TAGS" in source, "only a cluster, host, pool or vApp"
    assert "self.dismiss(row)" in source
    assert '"h", "rp", "va"' in source, "hosts, pools and vApps hang under their cluster"
    assert "ComputePicker(self.session)" in inspect.getsource(ComputeChoice.action_pick)


def test_the_root_pool_is_not_offered_twice():
    """Every cluster has a "Resources" pool that *is* the cluster — the explorer hides it
    for that reason. Dropping it alone would strand the vApps beneath it, so its children
    are re-pointed at the cluster."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.deploy import ComputePicker

    async def check():
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        async with app.run_test(size=(110, 34)) as pilot:
            await pilot.pause()
            app.push_screen(ComputePicker(session))
            await settle(pilot)
            tree = app.screen.query_one("#computetree")
            labels, tags = [], []
            for node in tree.root.children:
                for child in node.children:
                    labels.append(str(child.label))
                    tags.append((child.data or {}).get("tag"))
            return labels, tags

    labels, tags = asyncio.run(check())
    assert labels, "the fixture must have something under a cluster"
    assert not any("Resources" in label for label in labels), labels
    assert "va" in tags, "and the vApps that hung under it are still reachable"


def test_choosing_compute_re_offers_the_dependent_fields():
    """The whole point: pick a host, and the datastores narrow to what it can see."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.deploy import PlacementForm
    from zcli_vsphere.tui.widgets import Choice

    async def check():
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        async with app.run_test(size=(110, 34)) as pilot:
            await pilot.pause()
            app.push_screen(PlacementForm(session, "sync → demo", "several datastores"))
            await settle(pilot)
            form = app.screen
            datastore = next(c for c in form.query(Choice) if c.label == "datastore")
            before = list(datastore.options)
            # Selecting compute goes through the same callback the picker uses.
            form._compute_chosen(rows_for(session, "h")[0])
            await pilot.pause()
            return before, list(datastore.options)

    before, after = asyncio.run(check())
    assert before, "everything is offered until compute is chosen"
    assert after, "and something is still offered afterwards"
    assert set(after) <= set(before), "the list narrows, it never grows"


def test_the_template_folder_is_offered_rather_than_assumed():
    """Sync used the configured template folder silently — usually one that does not exist
    yet. It is the right default and it should still be visible and changeable, marked so
    nobody has to work out that it is about to be created."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.deploy import PlacementForm
    from zcli_vsphere.tui.widgets import Choice

    async def check(wanted):
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        async with app.run_test(size=(110, 34)) as pilot:
            await pilot.pause()
            app.push_screen(PlacementForm(session, "sync → demo", "", default_folder=wanted))
            await settle(pilot)
            folder = next(c for c in app.screen.query(Choice) if c.label == "folder")
            return folder.value, folder.options, folder.labels

    # A folder that does not exist yet — the usual case on a fresh environment.
    missing = "/mgmt-domain-dc01/vm/not-created-yet"
    value, options, labels = asyncio.run(check(missing))
    assert value == missing, "preselected"
    assert options[0] == missing, "and offered first"
    assert "(created)" in labels[0], "and says it does not exist yet"
    assert len(options) > 1, "without losing the folders that do"

    # And one that does. The fixture syncs into the folder a default install resolves to,
    # so this is the ordinary case, and marking an existing folder "(created)" would be a
    # small lie about what pressing enter is going to do.
    wanted = "/mgmt-domain-dc01/vm/zcli-templates"
    value, options, labels = asyncio.run(check(wanted))
    assert value == wanted, "preselected"
    assert wanted in options
    assert "(created)" not in labels[options.index(wanted)]


def test_a_folder_field_shows_the_name_not_the_path():
    """The path is what a clone needs; the name is what an operator recognises. A form full
    of /dc/vm/Infrastructure/Templates is a form of plumbing."""
    from zcli_vsphere.tui.deploy import folder_labels

    paths = ["", "/dc/vm/Infrastructure", "/dc/vm/Workloads"]
    assert folder_labels(paths) == ["", "Infrastructure", "Workloads"]

    # Two folders can share a name in different branches, and then the name alone is a coin
    # toss — so just enough of the path is kept to tell them apart, and no more.
    ambiguous = ["/dc/vm/a/Templates", "/dc/vm/b/Templates"]
    assert folder_labels(ambiguous) == ["a/Templates", "b/Templates"]


def test_every_vcenter_worker_can_survive_a_dropped_connection():
    """`resilient.py` says every worker that talks to vCenter runs through `guarded`. It
    said that while twenty of thirty-seven could not reconnect at all.

    Twelve had no decorator. The other eight had one and it could never fire: a pane shows
    its faults in the pane, so it wraps its work in `except Exception` — which catches the
    dropped socket too, and a guard above a handler that catches everything is decoration.
    That is the half an audit reading decorators does not see, so this reads the handlers.

    A worker satisfies this by doing one of four things, each of which is a decision:

    * `@guarded` and no catch-all — the guard sees everything;
    * `@guarded` and a catch-all that re-`raise`s when `transient(exc)` — reads, which are
      safe to run again;
    * `remade(self, exc)` — changes, which are not: the session is put back and the work is
      never repeated, because a dropped socket does not say whether it was applied;
    * named below, with a reason.
    """
    import ast
    import pathlib

    import zcli_vsphere.tui as package

    # Workers whose subject is not the app's session, each named rather than left to be
    # re-derived by whoever next runs an audit over the decorators.
    EXEMPT = {
        # The environment manager connects to a vCenter you are *adding*. "Cannot reach
        # vcsa.lab" is the answer the form exists to give; retrying it silently and then
        # reporting would be the pane failing at its one job.
        "envs.py:_probe", "envs.py:_connect", "envs.py:_connect_into_tree",
        # These two fetch over HTTPS from somewhere that is not vCenter — the release feed
        # and an OVA descriptor — so there is no session to remake.
        "releases.py:_fetch", "templates.py:_fetch_descriptor",
    }

    unprotected = []
    for path in sorted(pathlib.Path(package.__path__[0]).glob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            decorators = [ast.unparse(d) for d in node.decorator_list]
            if not any("work(" in d for d in decorators):
                continue
            if f"{path.name}:{node.name}" in EXEMPT:
                continue
            body = ast.unparse(node)
            catch_all = any(
                isinstance(handler.type, ast.Name) and handler.type.id == "Exception"
                for statement in ast.walk(node) if isinstance(statement, ast.Try)
                for handler in statement.handlers)
            guarded = any("guarded" in d for d in decorators)
            hands_back = "raise" in body and "transient(" in body
            never_repeats = "remade(" in body or "recover(" in body
            if never_repeats:
                continue
            if guarded and (not catch_all or hands_back):
                continue
            unprotected.append(f"{path.name}:{node.lineno} {node.name}")

    assert not unprotected, (
        "these workers cannot survive a dropped connection — see resilient.py for the "
        f"four ways to fix it: {unprotected}")


def test_every_progress_bar_answers_to_the_bar_setting():
    """Reported: the storage vMotion pane drew a fixed twelve cells where the host vMotion
    beside it took the width of the pane — and neither answered to F10's bar width, which
    governs every bar on every detail page.

    Two rules, because there are two kinds of bar. A *usage* bar is capped: a datastore's
    fullness is a shape you read at a glance and forty cells is as much shape as it has. A
    *progress* bar is the subject of the pane it is in — the one thing on screen saying
    "still working" — so it takes the room it is given. What both obey is a width somebody
    pinned deliberately.
    """
    from zcli_vsphere.config import Settings
    from zcli_vsphere.tui.panes import progress_bar

    def cells(bar) -> int:
        return len(bar.plain.split(" ")[0])

    auto = Settings()
    assert auto.auto_bars
    # Auto keeps the room, past the ceiling a usage bar would stop at.
    assert cells(progress_bar(50, 90, settings=auto)) == 90
    assert cells(progress_bar(50, 10, settings=auto)) == 10

    pinned = Settings(auto_bars=False, bar_width=20)
    assert cells(progress_bar(50, 90, settings=pinned)) == 20, "a pinned width is a width"
    # And never wider than the space it was given, wherever it is drawn.
    assert cells(progress_bar(50, 10, settings=pinned)) == 10


def test_every_pane_that_shows_progress_passes_its_settings():
    """The rule above is only worth having if every caller opts in — which is how the two
    migration panes came to disagree in the first place."""
    import ast
    import pathlib

    import zcli_vsphere.tui as package

    missing = []
    for path in sorted(pathlib.Path(package.__path__[0]).glob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", "") or getattr(node.func, "attr", "")
            if name != "progress_bar":
                continue
            if not any(kw.arg == "settings" for kw in node.keywords):
                missing.append(f"{path.name}:{node.lineno}")

    assert not missing, f"these draw a bar that ignores the bar setting: {missing}"


def test_no_tui_module_passes_a_rich_style_name():
    """Build-book entry #2, given a mechanism.

    The column descriptors in `objects.py` return style *names* — `ok`, `muted` — because
    one descriptor table feeds both surfaces. Rich resolves a name through a `Theme`; the
    CLI console is built with `theme.RICH_THEME` and Textual's console has no theme at all,
    so the same name means a colour on one surface and nothing on the other.

    "Nothing" takes two forms, and the quiet one is why this test exists:

    * Anywhere the style is resolved eagerly — a Rich `Table` column, a `DataTable` cell —
      it is `rich.errors.MissingStyle: Failed to get style 'ok'`, a crash on the frame that
      first draws it. That is how it was found: the explorer rendered a coloured cell.
    * Anywhere it is not — `Static(Text(..., style="ok"))` — there is no error at all. The
      text simply renders uncoloured, and a snapshot only catches it if that pane happens
      to be captured with that value in it.

    `theme.hexed()` is the answer and thirteen sites use it. Nothing made the fourteenth
    obligatory, and the bug was reintroduced in `tui/mount.py` this month.
    """
    import ast
    import pathlib

    import zcli_vsphere.tui as tui_package
    from zcli_vsphere import theme

    names = set(theme.RICH_THEME.styles) - {"none"}
    offenders: list[str] = []

    for path in sorted(pathlib.Path(tui_package.__path__[0]).glob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                if keyword.arg != "style" or not isinstance(keyword.value, ast.Constant):
                    continue
                value = keyword.value.value
                if not isinstance(value, str):
                    continue
                # `bold`, `dim`, `reverse` and a `#rrggbb` are Rich's own vocabulary and
                # need no theme. Only the words this app invented do.
                named = [word for word in value.split() if word in names]
                if named:
                    offenders.append(f"{path.name}:{node.lineno} style={value!r}")

    assert not offenders, (
        "Rich style names do not resolve under Textual — pass them through theme.hexed(): "
        + ", ".join(offenders))


def test_every_style_a_descriptor_returns_can_be_hexed():
    """The other half: the names arrive at runtime, so no scan of `tui/` can see them.

    A descriptor's `style=` is a lambda over the row, which is exactly why one table can
    feed both surfaces — but `theme.hexed()` maps an unknown name to `INK` rather than
    raising, so a descriptor returning a name that is not in `STYLE_HEX` paints its column
    the ordinary text colour and says nothing. Same silent failure, one level further back.

    Read from the lambda's own source rather than by calling it: a first version evaluated
    each lambda against the demo fixture and passed while a deliberately broken descriptor
    sat in the tree, because the fixture has no cluster with DRS enabled and the bad branch
    was never taken. What a lambda *can* return is a property of the code, not of the data
    that happens to be around.
    """
    import ast
    import pathlib

    from zcli_vsphere import objects, theme

    def returned(node) -> list[str]:
        """The string literals this expression can evaluate to, where that is knowable."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return [node.value]
        if isinstance(node, ast.IfExp):
            return returned(node.body) + returned(node.orelse)
        if isinstance(node, ast.BoolOp):
            return [name for value in node.values for name in returned(value)]
        # A call — `theme.gradient(...)` — returns a hex and is the sanctioned way to give
        # a column a continuous colour. Nothing to check.
        return []

    source = pathlib.Path(objects.__file__).read_text()
    unmappable: list[str] = []
    checked = 0

    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            if keyword.arg != "style" or not isinstance(keyword.value, ast.Lambda):
                continue
            for name in returned(keyword.value.body):
                checked += 1
                if name not in theme.STYLE_HEX:
                    unmappable.append(f"objects.py:{keyword.value.lineno} -> {name!r}")

    assert checked, "no descriptor style lambdas were read — has the shape changed?"
    assert not unmappable, (
        "theme.hexed() maps these to INK and the column loses its colour in the TUI — "
        f"add them to theme.STYLE_HEX: {sorted(set(unmappable))}")


def test_no_key_means_two_different_things():
    """The check that would have caught the whole mess, at the moment each one appeared.

    Sixteen keys had conflicting meanings before the overhaul — `e` was edit and also
    *reset a VM*, `d` was delete-a-catalog-entry and also *destroy a VM*. Screens are
    allowed to reuse a key for the same idea (`r` refresh, `esc` back); they may not reuse
    one for different ideas.

    The gesture map, the exception list and the walk all live in `tools/keymap.py` now —
    the shortcuts page and the design guide read the same tables, so a key cannot mean one
    thing to this guard and another to the website. The app's own bindings stay out of the
    comparison: a global key's screen-side twin is the toggle that closes what it opened
    (`?` on the help pane, `F10` on settings, `F12` on logs), which is one idea wearing
    two action names, not a conflict.

    Holds: design/tui.md §One meaning everywhere
    """
    import collections

    from tools.keymap import EXCEPTIONS, screen_bindings

    meanings = collections.defaultdict(set)
    for row in screen_bindings():
        if row["screen"] == "ZcliApp":
            continue
        if (row["key"], row["surface"]) in EXCEPTIONS:
            continue
        meanings[row["key"]].add(row["gesture"])

    clashing = {key: sorted(actions) for key, actions in meanings.items()
                if len(actions) > 1}
    assert not clashing, (
        f"keys with more than one meaning: {clashing} — a screen may reuse a key only "
        f"for the same gesture (design/tui.md §One meaning everywhere); a genuine "
        f"context key goes in tools/keymap.py EXCEPTIONS *and* design/tui.md §Context "
        f"keys, with its reason")


def test_context_keys_are_written_down_in_both_places():
    """An exception cannot arrive without a written reason.

    `tools/keymap.py` holds the pairs the conflict guard exempts; `design/tui.md
    §Context keys` holds the reasons. Either list gaining an entry the other lacks is
    how an exception drifts into folklore — the pair everybody knows about and nobody
    can say why.

    Holds: design/tui.md §Context keys
    """
    import re
    from pathlib import Path

    from tools.keymap import EXCEPTIONS

    text = Path("design/tui.md").read_text()
    section = text.split("## Context keys")[1].split("\n## ")[0]
    # A context key may be uppercase: `M` orders the process list by memory, as in `top`.
    documented = set(re.findall(r"`([A-Za-z+]+)` on `([a-z]+)`", section))

    assert documented == EXCEPTIONS, (
        f"design/tui.md §Context keys and tools/keymap.py EXCEPTIONS disagree — "
        f"only in the doc: {sorted(documented - EXCEPTIONS)}, "
        f"only in the code: {sorted(EXCEPTIONS - documented)}")


def test_no_operation_can_be_run_by_a_single_letter():
    """Destructive actions used to sit on unshifted letters that meant something harmless

    Holds: design/tui.md §Nothing irreversible on a bare letter
    one screen away. Every operation now goes through the actions pane, so nothing
    irreversible is one keystroke from a reflex."""
    from textual.screen import Screen

    from zcli_vsphere.tui import app as app_module
    from zcli_vsphere.tui import detail, panes, services, templates
    from zcli_vsphere.tui.actions import ACTIONS

    action_keys = {a.key for acts in ACTIONS.values() for a in acts}
    bound = set()
    for module in (app_module, detail, panes, services, templates):
        for name in dir(module):
            obj = getattr(module, name)
            if isinstance(obj, type) and issubclass(obj, Screen):
                for binding in obj.__dict__.get("BINDINGS", []):
                    bound |= {k.strip() for k in str(binding.key).split(",")}

    # `x` and `g` are the two that reach objects, and neither does anything by itself.
    # `V` and `S` are here on the same grounds and no others: the explorer binds them for
    # the VMs and Storage lenses, and in the actions pane they open the vMotion and
    # svMotion choosers — which run nothing. Reaching one by reflex costs a pane you press
    # escape on. An entry that *acted* on a letter another screen already uses does not
    # belong in this list.
    #
    # `n` opens the NIC pane, and elsewhere is `no` on a confirmation — a decline, which
    # is the harmless half of a dialog that is modal anyway, so the two can never be on
    # screen together. Same grounds as `V` and `S`: it opens something and runs nothing.
    overlap = action_keys & bound - {"x", "g", "r", "d", "e", "s", "p", "c", "l", "k", "u",
                                     "m", "n", "o", "D", "V", "S"}
    assert not overlap, f"object actions still reachable by a bare key: {sorted(overlap)}"

    from zcli_vsphere.tui.detail import ActionScreen, DetailScreen

    assert "x" in {b.key for b in DetailScreen.BINDINGS}
    assert ActionScreen, "the pane every operation goes through"


def test_the_actions_pane_is_as_wide_as_its_actions():
    """A list of ten short labels stretched across a 200-column terminal reads as a screen
    rather than a menu. Auto width needs the children to be auto as well, or a Static
    claiming 100% of an auto parent has nothing to resolve against."""
    import asyncio
    from pathlib import Path

    from tests.pilot import settle
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.detail import DetailScreen

    css = Path("zcli_vsphere/tui/style.tcss").read_text()
    assert "#actions {" in css and "width: auto" in css.split("#actions {")[1][:120]

    async def check(width: int) -> int:
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        async with app.run_test(size=(width, 30)) as pilot:
            await pilot.pause()
            app.push_screen(DetailScreen(inventory.rows_for(session, "vm")[0]))
            await settle(pilot)
            await pilot.press("x")
            await settle(pilot)
            return app.screen.query_one("#actions").size.width

    narrow, wide = asyncio.run(check(90)), asyncio.run(check(160))
    assert narrow == wide, "the width comes from the content, not the terminal"
    assert wide < 70, f"and it is nowhere near the terminal width: {wide}"


def test_a_pane_listing_keys_says_how_to_use_them():
    """The detail page still shows what can be done to an object, but those letters only
    work inside the actions pane. A title that does not say so is the same lie a footer
    advertising an unbound key tells."""
    import asyncio

    from tests.pilot import open_screen, running
    from zcli_vsphere.tui.detail import DetailScreen

    async def title() -> str:
        async with running() as (app, pilot):
            row = app.session.cached("vm")[0]
            screen = await open_screen(app, pilot, DetailScreen(row))
            return screen.query_one("#actionpane").border_title

    # Read off the widget rather than out of `compose`: a title assigned to a pane that is
    # never composed reads the same in the source and says nothing on screen. The `x` is
    # coloured with markup so the key an operator has to press stands out in the title.
    from zcli_vsphere import theme

    title_text = asyncio.run(title())
    assert title_text.startswith("Actions · ")
    assert f"[{theme.AMBER}]x[" in title_text, "the x key is named and coloured in the title"


def test_a_resource_pool_page_shows_what_a_resource_pool_is():
    """The page used to show a name and nothing else, because the type collected nothing
    else. A pool *is* its two allocations and what draws against them."""
    from tests.pilot import page_text
    from zcli_vsphere.objects import TYPES

    props = TYPES["rp"].props
    for needed in ("config.cpuAllocation", "config.memoryAllocation",
                   "runtime.cpu", "runtime.memory"):
        assert needed in props, needed

    page = page_text("rp", "zpod-workloads", size=(96, 40))
    for expected in ("CPU", "MEMORY", "shares", "reservation", "limit", "in use"):
        assert expected in page, f"{expected!r} missing from the pool page"
    assert "custom 8000" in page, "a share weight somebody set is worth showing as set"
    assert "48.0 GHz" in page and "128 GB" in page, "limits in the units an operator reads"


def test_unlimited_is_said_in_words_not_as_minus_one():
    """vSphere spells "no limit" as -1. Printing that is printing the wire format."""
    from zcli_vsphere.objects import mb_limit, mhz_limit, shares_text

    class _Alloc:
        def __init__(self, limit, level="normal", shares=4000):
            self.limit = limit
            self.shares = type("S", (), {"level": level, "shares": shares})()

    assert mhz_limit(_Alloc(-1)) == "unlimited"
    assert mb_limit(_Alloc(-1)) == "unlimited"
    assert mhz_limit(_Alloc(48000)) == "48.0 GHz"
    assert mhz_limit(_Alloc(500)) == "500 MHz"
    assert mb_limit(_Alloc(131072)) == "128 GB"
    assert shares_text(_Alloc(-1, "custom", 8000)) == "custom 8000"
    assert shares_text(_Alloc(-1, "normal")) == "normal"
    assert mhz_limit(None) and mb_limit(None) and shares_text(None), "no crash on absent"


def test_a_pool_lists_what_sits_inside_it():
    """A pool with children that shows none of them is a page you leave to go and look."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.detail import DetailScreen

    async def check() -> str:
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        async with app.run_test(size=(96, 40)) as pilot:
            await pilot.pause()
            root = next(r for r in inventory.rows_for(session, "rp")
                        if r["name"] == "Resources")
            screen = DetailScreen(root)
            app.push_screen(screen)
            await settle(pilot)
            return screen._sections().plain

    page = asyncio.run(check())
    assert "zpod-workloads" in page, "the child pool must appear on its parent's page"


def test_a_boolean_reads_as_a_box_not_as_a_word():
    """`expandable` is the difference between a guarantee and a preference, so it sits
    beside the number it changes as a box — the same `[x]`/`[ ]` the settings screen and the
    environment form use, carrying the state in the glyph rather than in colour alone."""
    from zcli_vsphere.tui.widgets import checkbox

    assert checkbox("expandable", True).plain == "[x] expandable"
    assert checkbox("expandable", False).plain == "[ ] expandable"


def test_a_pool_shows_what_the_h5_client_shows():
    """Shares, floor, ceiling, what is spoken for, what is happening — in that order."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.detail import DetailScreen

    async def page(name: str) -> str:
        from zcli_vsphere.tui.app import ZcliApp

        session = DemoSession()
        app = ZcliApp(session)
        async with app.run_test(size=(96, 40)) as pilot:
            await pilot.pause()
            row = next(r for r in inventory.rows_for(session, "rp") if r["name"] == name)
            screen = DetailScreen(row)
            app.push_screen(screen)
            await settle(pilot)
            return screen._sections().plain

    workloads = asyncio.run(page("zpod-workloads"))
    # `configured` and `demand` are back, `zpod-workloads` having two guests in it now.
    # `pressure` is not, and should not be: ballooning and swapping appear when a host has
    # started taking memory back, and "0 MB ballooned" beside a real swap figure is a row
    # readers learn to skip.
    for expected in ("shares", "reservation", "limit", "configured", "reserved",
                     "in use", "demand", "consumed"):
        assert expected in workloads, f"{expected!r} missing"
    assert "[ ] expandable" in workloads, "this pool is capped, and should say so"
    assert "unreserved" in workloads

    # Ballooning and swapping only appear when the host has started taking memory back,
    # which an empty pool on a lab with spare memory never is. The rule is that the line
    # is *absent* rather than reading zero: "0 MB ballooned" beside a real swap figure is
    # noise, and a pane that always shows it teaches a reader to skip the row.
    assert "pressure" not in workloads, (
        "an empty pool under no memory pressure should not carry the pressure line")

    root = asyncio.run(page("Resources"))
    assert "[x] expandable" in root, "the root pool borrows from the cluster"
    assert "pressure" not in root, "a healthy pool says nothing about pressure"


def test_pressure_names_only_what_is_happening():
    """"0 MB ballooned" beside a real swap figure reads as two problems where there is
    one."""
    import inspect

    from zcli_vsphere.tui.detail import DetailScreen

    source = inspect.getsource(DetailScreen._allocation_rows)
    assert "if balloon:" in source and "if swapped:" in source


def test_search_offers_fields_only_once_a_type_is_chosen():
    """The rule the pane is built around: fields belong to a type. Rather than a key that
    does nothing, the row says why it cannot be changed — the same shape as an action that
    states what it needs."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.search import OptionsScreen, SearchScreen

    async def check() -> tuple[list, list]:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 32)) as pilot:
            await pilot.press(_view_key("search"))
            await settle(pilot)
            search = app.screen
            assert isinstance(search, SearchScreen)
            options = OptionsScreen(search)
            app.push_screen(options)
            await pilot.pause()
            before = options._rows()

            search.set_type("vm")
            await pilot.pause()
            return before, options._rows()

    before, after = asyncio.run(check())

    # Row 0 is the scope, row 1 the type, row 2 the fields, row 3 the sort.
    assert before[2][2], "with no type chosen, the fields row says why"
    assert "type" in before[2][2]
    assert not after[2][2], "with a type chosen it is available"
    # And the columns became that type's own, rather than staying generic.
    assert "PWR" in after[2][1]


def test_search_sorting_reverses_when_you_choose_the_same_field_twice():
    """What clicking a heading twice does in every table anyone has used."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def check() -> list[tuple[str, bool]]:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 32)) as pilot:
            await pilot.press(_view_key("search"))
            await settle(pilot)
            screen = app.screen
            out = [(screen.sort_key, screen.sort_desc)]
            screen.set_sort("path")
            out.append((screen.sort_key, screen.sort_desc))
            screen.set_sort("path")
            out.append((screen.sort_key, screen.sort_desc))
            screen.set_sort("name")
            out.append((screen.sort_key, screen.sort_desc))
            return out

    assert asyncio.run(check()) == [
        ("name", False), ("path", False), ("path", True), ("name", False),
    ]


def test_search_and_find_offer_the_same_fields():
    """Two surfaces, one rule. The CLI names a field the way the TUI heads its column, and
    both get the list from the same place — which is what stops them drifting."""
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    find = typer.main.get_command(cli_app).commands["find"]
    options = {p.name for p in find.params}

    assert {"fields_", "sort", "type_"} <= options, f"find is missing controls: {options}"


def test_a_thin_disk_reads_as_written_against_allocated():
    """The bar answers one question — how full are the disks — and carries both figures.

    Not the swap object: on a VM with more memory than disk it is the majority of every
    other figure vSphere reports, so it has its own line. Not the maximum either; that is
    mostly swap too, and a caret on the axis claimed it was how far the disks could grow.
    The arithmetic for it goes underneath instead.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import pageview
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.storage import Policy, VmStorage
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    session = DemoSession()
    row = next(r for r in session.cached("vm") if r.get("summary.storage.committed"))
    thin = VmStorage(
        configured=28 * 1024**3, committed=int(5.2 * 1024**3),
        uncommitted=int(99.2 * 1024**3), memory=48 * 1024**3, powered_on=True,
        disk_bytes=int(4.7 * 1024**3), swap_bytes=48 * 1024**3, layout_read=True,
        policy=Policy("vSAN Default Storage Policy", {"hostFailuresToTolerate": "1"}),
    )

    async def render() -> str:
        app = ZcliApp(session)
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            screen = DetailScreen(row)
            app.push_screen(screen)
            await settle(pilot)
            screen._storage_cache = thin
            rows = pageview.vm_storage_rows(
                app.session, row, vm=row.get("obj"), read=lambda: thin,
                cells_for=lambda figures: screen.bar_cells_for(16, [figures]))
            return "\n".join(line.plain for _label, line, _style in rows
                              if hasattr(line, "plain"))

    text = asyncio.run(render())

    # 4.7 GB on the datastore is 2.3 GB written under FTT=1 — the guest's own view, which
    # is the only one where the allocation is the right denominator.
    assert "2.3 GB of 28.0 GB" in text, "the disks, against what they were allocated"
    assert "8%" in text
    assert "(max" not in text, "the arithmetic below says it; the bar does not repeat it"
    assert "▲" not in text, "no caret for a figure the axis cannot honestly carry"
    # Swap on its own line, and in the arithmetic for the maximum — but nowhere near the
    # bar, which is what "disk usage" means to the person reading it.
    lines = text.splitlines()
    written = next(line for line in lines if "of 28.0 GB" in line)
    assert "48.0 GB" not in written
    assert any(line.startswith("48.0 GB") for line in lines), "its own line"
    assert "48.0 GB swap" in text, "and a term in the maximum"


def test_a_vapp_shows_a_bar_per_member_when_the_pane_can_hold_them():
    """A vApp is a handful of VMs read together, and "which one is working" is what you
    open it to find out. A column of percentages makes the reader do that comparison."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import pageview
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    session = DemoSession()
    vapp = max(session.cached("va"), key=lambda r: len(r.get("vm") or []))

    async def render(width: int) -> tuple[str, int]:
        app = ZcliApp(session)
        async with app.run_test(size=(width, 40)) as pilot:
            await pilot.pause()
            screen = DetailScreen(vapp)
            app.push_screen(screen)
            await settle(pilot)
            rows, count = pageview.vapp_member_rows(
                app.session, vapp, width=screen.content_width() - 3,
                settings=app.settings)
            return "\n".join(line.plain for _l, line, _s in rows), count

    wide, count = asyncio.run(render(160))
    narrow, _ = asyncio.run(render(90))

    assert "CPU" in wide and "MEM ACTIVE" in wide, "a header naming the two bars"
    assert "░" in wide, "and a bar per member"
    assert "MEM ACTIVE" not in narrow, "a narrow pane keeps the sizes and drops the bars"
    assert "░" not in narrow
    assert "vCPU" in narrow
    # The header row is a row; counting rows made a six-member vApp read as seven.
    assert count == len(vapp.get("vm") or [])


def test_a_vapp_member_row_never_outgrows_the_width_it_was_given():
    """`vapp info zbox-lab` at 120 columns wrapped every member's `GB` onto a line of its
    own: the figures at the end of a row were budgeted at 15 cells and drawn at 17, so the
    bars were sized two cells too wide and the row spilled. Reported as "this looks awful",
    which it did. Every row, and the heading over the bars, has to fit the width the
    builder was given — at every width, since the bars are sized from what is left — and
    the `SIZE` heading has to end where the figures under it end."""
    from zcli_vsphere import pageview
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    session = DemoSession()
    vapp = max(session.cached("va"), key=lambda r: len(r.get("vm") or []))
    app = ZcliApp(session)
    for width in (80, 90, 100, 112, 116, 120, 140, 160):
        rows, _count = pageview.vapp_member_rows(session, vapp, width=width,
                                                 settings=app.settings)
        lines = [line.plain.rstrip() for _l, line, _s in rows]
        too_wide = [line for line in lines if len(line) > width]
        assert not too_wide, f"at {width}: {too_wide[0]!r} is {len(too_wide[0])} wide"
        if "SIZE" in lines[0]:
            assert len(lines[0]) == len(lines[1]), (
                f"at {width}: the heading ends at {len(lines[0])}, the row at {len(lines[1])}")


def test_both_surfaces_read_the_same_two_percentages():
    """The vApp page and `vapp info` answer the same question, so they must not compute it
    twice — the CLI drew a bar from one formula and the TUI from another once already."""
    import inspect

    from zcli_vsphere import pageview
    from zcli_vsphere.cli import pages
    from zcli_vsphere.tui import blocks

    # One builder now, and both surfaces call it — which is the strongest form of "they
    # cannot compute it two ways", since there is only one place left that computes it.
    source = inspect.getsource(pageview.vapp_member_rows)
    assert "vm_cpu_pct" in source and "vm_mem_pct" in source
    for module in (pages, blocks):
        assert "vapp_member_rows" in inspect.getsource(module), module.__name__


def test_the_parts_of_a_vm_s_space_are_the_same_colour_on_both_surfaces():
    """Disks, swap and everything else each have one colour, and it comes from the theme
    rather than from whichever surface is drawing. Two places deciding what a swap figure
    looks like is two places for it to drift."""
    import inspect

    from zcli_vsphere import pageview, theme
    from zcli_vsphere.cli import pages
    from zcli_vsphere.tui import detail

    assert set(theme.STORAGE_PART) == {"disks", "snapshots", "swap", "other"}
    assert len(set(theme.STORAGE_PART.values())) == 4, "one colour each, none shared"

    # One builder now, which is the strongest form of "they cannot drift": both surfaces
    # reach these colours through it and neither has a copy left to disagree with.
    source = inspect.getsource(pageview.vm_storage_rows)
    assert "theme.STORAGE_PART[part]" in source
    assert "theme.SWAP" in source, "the swap row too"
    assert "theme.DISK" in source, "and the allocation"
    assert "pageview.vm_blocks" in inspect.getsource(pages._vm_blocks)
    assert "pageview.vm_blocks" in inspect.getsource(detail.DetailScreen._vm_blocks)


def test_a_snapshot_is_shown_and_never_offered():
    """Read-only, deliberately. A snapshot operation on the wrong VM is unrecoverable and
    this tool has no business putting one two keystrokes from an operator — so the tree is
    on the page and there is no create, revert or delete anywhere in the app."""
    import inspect

    from zcli_vsphere import pageview
    from zcli_vsphere.tui import actions

    shown = inspect.getsource(pageview.vm_snapshot_rows)
    assert "snapshot.age_days" in shown and "with memory" in shown
    # The id `rm`/`revert` take is on the page too, so it is read where it is acted on.
    assert "snapshot.snapshot_id" in shown

    every_action = " ".join(a.label.lower() for group in actions.ACTIONS.values()
                            for a in group)
    for forbidden in ("snapshot", "revert", "consolidate"):
        assert forbidden not in every_action, f"{forbidden} must not be an action"


def test_the_snapshot_section_shows_the_id_beside_each_node():
    """The id `rm` and `revert` take is drawn on the VM's own page now — the same bare number
    the CLI tree prints — so reading it off the detail page is one copy-paste from acting."""
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace as N

    from zcli_vsphere import pageview
    from zcli_vsphere.storage import Snapshot

    now = datetime.now(UTC)
    snaps = [Snapshot(name="base", created=now - timedelta(days=3), state="poweredOff",
                      snapshot_id=1, depth=0, path="/base"),
             Snapshot(name="work", created=now - timedelta(days=1), state="poweredOn",
                      current=True, snapshot_id=2, depth=1, path="/base/work")]
    rows = pageview.vm_snapshot_rows(N(snapshots=snaps, snapshot_bytes=0))
    lines = {t.plain.split(name, 1)[1]: name
             for _k, t, _ in rows if hasattr(t, "plain")
             for name in ("base", "work") if name in t.plain}
    after_base = next(rest for rest, name in lines.items() if name == "base")
    after_work = next(rest for rest, name in lines.items() if name == "work")
    assert "1" in after_base and "2" in after_work


def test_a_connected_cd_device_is_flagged_loudly():
    """It stops the VM migrating and nothing else in the tool says so. A client device is
    worse than an ISO: the drive belongs to whichever workstation had the console open."""
    from pyVmomi import vim

    from zcli_vsphere import ops

    def cdrom(backing, connected):
        device = vim.vm.device.VirtualCdrom()
        device.backing = backing
        device.connectable = vim.vm.device.VirtualDevice.ConnectInfo(connected=connected)
        return device

    iso = cdrom(vim.vm.device.VirtualCdrom.IsoBackingInfo(fileName="[ds] x/y.iso"), True)
    client = cdrom(vim.vm.device.VirtualCdrom.RemotePassthroughBackingInfo(deviceName=""), True)
    empty = cdrom(vim.vm.device.VirtualCdrom.RemotePassthroughBackingInfo(deviceName=""), False)

    assert ops.cdrom_attachment(iso) == ("[ds] x/y.iso", True)
    assert ops.cdrom_attachment(client) == ("client device", True)
    assert ops.cdrom_attachment(empty)[0] == "", "an empty drive is not an attachment"


def test_a_shared_datastore_iso_does_not_pin_the_vm():
    """The warning was wrong for the common case. An ISO on a datastore every host mounts
    travels with a vMotion — it pins nothing — so only a *local* datastore's ISO earns the
    warning, and one we cannot resolve is left silent rather than falsely flagged."""
    from pyVmomi import vim

    from zcli_vsphere import ops

    def cdrom(backing, connected=True):
        device = vim.vm.device.VirtualCdrom()
        device.backing = backing
        device.connectable = vim.vm.device.VirtualDevice.ConnectInfo(connected=connected)
        return device

    def iso(store):
        return cdrom(vim.vm.device.VirtualCdrom.IsoBackingInfo(fileName=f"[{store}] iso/x.iso"))

    datastores = {"NFS-05": True, "local-esx11": False}  # multipleHostAccess

    assert ops.cdrom_pin_note(iso("NFS-05"), datastores) == "", "a shared ISO pins nothing"
    assert ops.cdrom_pin_note(iso("local-esx11"), datastores) == "pins this VM to its host"
    assert ops.cdrom_pin_note(iso("gone"), datastores) == "", "an unseen datastore is not flagged"
    assert ops.cdrom_pin_note(iso("NFS-05"), None) == "", "no datastore map means no false claim"

    client = cdrom(vim.vm.device.VirtualCdrom.RemotePassthroughBackingInfo(deviceName=""))
    assert ops.cdrom_pin_note(client, datastores) == "pins this VM to the console's workstation"

    disconnected = iso("local-esx11")
    disconnected.connectable.connected = False
    assert ops.cdrom_pin_note(disconnected, datastores) == "", "a disconnected drive pins nothing"


def test_a_datastore_missing_from_one_host_is_flagged_and_a_local_one_is_not():
    """Three hosts of four is a placement trap: everything works until HA or DRS puts a VM
    on the fourth. A local disk on one host of four is not — it is a local disk, and a
    check that cries wolf about those is one nobody reads."""
    from zcli_vsphere import pageview

    session = shaped(local_datastore=True)
    shared = next(r for r in session.cached("ds")
                  if r.get("summary.multipleHostAccess") and len(r.get("host") or []) < 3)
    whole = next(r for r in session.cached("ds")
                 if r.get("summary.multipleHostAccess") and len(r.get("host") or []) == 3)
    local = next(r for r in session.cached("ds") if r["name"].startswith("storageLocal-"))

    # Against `pageview`, which both surfaces now build this section from — it was a
    # method on the detail screen, so the command line said "hosts 3" where the page said
    # which three and which one was missing.
    def gaps(row) -> list[str]:
        return [str(getattr(value, "plain", value))
                for _label, value, _style in pageview._ds_gaps(session, row)]

    flagged = gaps(shared)
    assert flagged and "2 of 3 hosts" in flagged[0]
    assert "esxi13" in flagged[0], "and says which host cannot see it"

    assert gaps(whole) == [], "a datastore every host mounts is silent"
    assert gaps(local) == [], "and so is a local disk"


def test_a_drs_fault_is_readable_without_being_reworded():
    """`VmToHostAntiAffinityRuleViolation` is unreadable and precise. Spacing it keeps the
    precision; translating it into something friendlier would lose it."""
    from zcli_vsphere.tui.detail import _spaced

    assert _spaced("VmToHostAntiAffinityRuleViolation") == (
        "Vm To Host Anti Affinity Rule Violation"
    )
    assert _spaced("NoCompatibleHost") == "No Compatible Host"


def test_a_protected_vm_wears_the_chip_and_its_pane_greys_the_guarded_verbs():
    """The guard was invisible until it refused: nothing on the page or the pane said a VM
    was a management appliance, so the first sign was the refusal after the verb was
    picked. The page now leads its flags with `PROTECTED · <product>`, and the pane greys
    exactly the verbs `refuse_if_protected` stops — saying `protected`, running nothing —
    while everything unguarded stays available.

    Built and looked at: the detail page is driven for real, `x` opens the pane on it, and
    both are read back as text.
    """
    import asyncio
    from types import SimpleNamespace as N

    from tests.pilot import open_screen, running, settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.detail import ActionScreen, DetailScreen

    session = DemoSession()
    row = next(r for r in session.cached("vm")
               if r.get("runtime.powerState") == "poweredOn")
    row["config.vAppConfig.product"] = [N(name="NSX", vendor="VMware, Inc.")]

    async def drive() -> tuple[str, str]:
        async with running(session, size=(110, 40)) as (app, pilot):
            screen = await open_screen(app, pilot, DetailScreen(row))
            page = screen._sections().plain
            await pilot.press("x")
            await settle(pilot)
            pane = app.screen
            assert isinstance(pane, ActionScreen), "x did not open the actions pane"
            listed = pane.query_one("#actions-list").render().plain
            return page, listed

    page, pane = asyncio.run(drive())
    assert "PROTECTED · NSX (VMware, Inc.)" in page

    from zcli_vsphere.tui import actions as action_table

    guarded = [a for a in action_table.VM_ACTIONS if a.guarded]
    # `run in guest` is the one guest-operations door that is guarded: a command inside a
    # management appliance is an outage by another route. The process and file panes are
    # reads that grey their own write keys instead (`ops.protection_of`).
    # The three migrations joined on 2026-10-06: `move` and `xvmotion` were in the registry
    # and the command refused, and the panes that share it opened on the same row.
    assert sorted(a.label for a in guarded) == sorted(
        ("shutdown guest", "restart guest", "power off", "reset", "upgrade hardware",
         "destroy", "grow disk", "modify NIC connection", "run in guest",
         "vMotion", "svMotion", "xvMotion")), \
        "the guarded set is the guard's own verb list"
    for action in guarded:
        assert not action_table.available(action, row), action.label
        # One reason per row: `upgrade hardware` on this powered-on VM is blocked by its
        # power state first, and the pane's rule is to never name the second reason.
        expected = "" if action.label == "upgrade hardware" else "protected"
        assert action_table.blocked_by(action, row) == expected, action.label
    # And the pane the operator sees says so, without repeating the product six times.
    assert "protected" in pane
    # What the guard leaves alone is still offered: powering on is the direction the
    # estate wants, and a console is how you would look at an appliance.
    on = next(a for a in action_table.VM_ACTIONS if a.label == "power on")
    links = next(a for a in action_table.VM_ACTIONS if a.label == "console links")
    assert action_table.blocked_by(on, row) == ""
    assert action_table.available(links, row)


def test_a_vm_blocked_on_a_question_is_collected_and_flagged():
    """It is powered on, frozen, and looks perfectly healthy in every list — so the
    property has to be collected, or the flag can never fire."""
    import inspect

    from zcli_vsphere import pageview
    from zcli_vsphere.objects import TYPES

    assert "runtime.question" in TYPES["vm"].props
    assert "runtime.question" in inspect.getsource(pageview.vm_flag_rows)


def test_the_alarm_pane_offers_what_vsphere_can_actually_do():
    """There is no per-alarm reset. `AlarmManager` acknowledges one alarm and clears by
    *filter* — status, entity type, trigger type, with no entity field — so "reset this
    one to green" is not a thing the API can be asked for. The first version of this pane
    called a method that does not exist, and the operator got `unexpected error`.
    """
    import inspect

    from pyVmomi import vim

    from zcli_vsphere.tui.panes import AlarmScreen

    assert not hasattr(vim.alarm.AlarmManager, "SetAlarmStatus"), (
        "the method this was written against"
    )
    assert hasattr(vim.alarm.AlarmManager, "ClearTriggeredAlarms")
    assert "entity" not in {f.name for f in vim.alarm.AlarmFilterSpec._GetPropertyList()}

    keys = {b.key for b in AlarmScreen.BINDINGS}
    assert "x" in keys, "the same key operations live behind everywhere else"

    source = inspect.getsource(AlarmScreen.action_actions)
    assert "ops.acknowledge_alarm" in source and "ops.clear_alarms" in source
    # It says how many it will clear, and confirms — because it is not the operation the
    # row under the cursor suggests.
    assert "of this kind" in source and "confirm=" in source
    assert "stays red" in source, "acknowledging does not fix anything"


def test_an_alarm_carries_what_vcenter_needs_to_act_on_it():
    """Names identify an alarm for a reader. AlarmManager wants the two managed objects,
    and without them the pane can list alarms it cannot touch."""
    from zcli_vsphere.metrics import Alarm

    fields = Alarm.__dataclass_fields__
    assert "alarm_ref" in fields and "entity_ref" in fields

    import pytest as _pytest

    from zcli_vsphere import ops
    from zcli_vsphere.errors import UsageError

    with _pytest.raises(UsageError):
        ops.acknowledge_alarm(None, Alarm(name="x", severity="critical", entity="y",
                                          entity_type="HostSystem"))


def test_events_are_scoped_to_the_object_and_the_enum_is_spelled_vspheres_way():
    """`self`, not `self_`. pyVmomi keeps vSphere's own spelling for this enum even though
    it shadows the keyword, and the trailing underscore raised an AttributeError for every
    per-object query — which is every query the events pane makes, and the reason
    `vm events <ref>` had never worked on the CLI either.
    """
    import inspect

    from pyVmomi import vim

    from zcli_vsphere import ops

    assert not hasattr(vim.event.EventFilterSpec.RecursionOption, "self_")
    assert hasattr(vim.event.EventFilterSpec.RecursionOption, "self")

    for reader in (ops.recent_events, ops.recent_tasks):
        source = inspect.getsource(reader)
        assert "RecursionOption.self\n" in source or "RecursionOption.self " in source
        assert "RecursionOption.self_" not in source, reader.__name__

    assert not hasattr(vim.TaskFilterSpec.RecursionOption, "self_")


def test_events_are_one_key_from_any_detail_page():
    """"What happened to this object" is the question after "why is it like that", and it
    was on the CLI only."""
    from zcli_vsphere.tui.detail import DetailScreen, EventScreen

    keys = {b.key: b.action for b in DetailScreen.BINDINGS}
    # `v`, not `e`: `e` is catalog edit, and no key may carry two meanings.
    assert keys.get("v") == "events"
    assert keys.get("e") is None
    assert EventScreen.BINDINGS, "and the pane can be left again"

    # The datastore page's own expansion moved to space, which is what expands everywhere
    # else in the app — a key cannot mean events here and expand-this-list there.
    import inspect

    source = inspect.getsource(DetailScreen.on_key)
    assert 'event.key == "space"' in source
    assert 'event.key == "e"' not in source


def test_ssh_goes_somewhere_defensible_or_says_why_not():
    """The tool knows the address; retyping it off a screen is where transcription errors
    come from. But it will not guess a username for a guest: ESXi has one interactive
    account worth assuming and a VM belongs to somebody else."""
    from zcli_vsphere import ops

    host = {"tag": "h", "name": "esxi11.zcli-qa.zpod.io"}
    assert ops.ssh_target(host) == ("ssh root@esxi11.zcli-qa.zpod.io", "")

    running = {"tag": "vm", "runtime.powerState": "poweredOn", "guest.ipAddress": "10.0.0.5"}
    assert ops.ssh_target(running) == ("ssh 10.0.0.5", "")

    # A name is the fallback, because a name that resolves is the common case and one
    # that does not is a DNS problem an operator would rather see than have hidden.
    named = {"tag": "vm", "runtime.powerState": "poweredOn", "guest.hostName": "web01"}
    assert ops.ssh_target(named)[0] == "ssh web01"

    for row, why in (
        ({"tag": "vm", "runtime.powerState": "poweredOff"}, "not running"),
        ({"tag": "vm", "runtime.powerState": "poweredOn"}, "VMware Tools"),
        ({"tag": "ds", "name": "NFS-01"}, "only hosts and VMs"),
    ):
        command, reason = ops.ssh_target(row)
        assert command == "" and why in reason


def _ssh_from_the_pane(monkeypatch, *, typed: str, exit_code=0, missing=False):
    """Press `h` on a running VM's page, answer the prompt, and report what came of it.

    The screen is driven rather than the method called: the fault this guards is in what
    the operator is left looking at after the session ends, and only the screen knows that.

    Both halves are watched. `subprocess.call` is what ssh was actually asked to do, and
    `print` is what the terminal was shown while the app had let go of it — capsys cannot
    see that, because a running Textual app owns `sys.stdout`.
    """
    import asyncio
    import builtins
    import subprocess

    from tests.pilot import running, settle
    from zcli_vsphere.tui.detail import DetailScreen

    seen: list[list[str]] = []
    shown: list[str] = []
    picked: dict[str, str] = {}

    def call(argv, *_a, **_kw):
        seen.append(list(argv))
        if missing:
            raise FileNotFoundError(2, "No such file or directory: 'ssh'")
        return exit_code

    real_print = builtins.print
    monkeypatch.setattr(subprocess, "call", call)
    monkeypatch.setattr(builtins, "print",
                        lambda *a, **kw: shown.append(" ".join(str(x) for x in a)))

    async def run():
        async with running() as (app, pilot):
            row = next(r for r in app.session.cached("vm")
                       if r.get("guest.ipAddress")
                       and r.get("runtime.powerState") == "poweredOn")
            picked["ip"] = row["guest.ipAddress"]
            app.push_screen(DetailScreen(row))
            await settle(pilot)
            page = app.screen
            await pilot.press("h")
            await settle(pilot)
            for key in typed:
                await pilot.press("space" if key == " " else key)
            await pilot.press("enter")
            await settle(pilot)
            return page.query_one("#result").render()

    said = asyncio.run(run())
    monkeypatch.setattr(builtins, "print", real_print)
    return seen, said.plain, _style_of(said), "\n".join(shown), picked["ip"]


def _style_of(content) -> str:
    """The colour the result line was painted in, whatever Textual wraps it in today."""
    spans = getattr(content, "spans", None)
    if spans:
        return str(spans[0].style)
    return str(getattr(content, "style", ""))


def test_a_refused_ssh_says_so_instead_of_reporting_a_round_trip(monkeypatch):
    """Reported against a lab VM whose address the operator's machine cannot route to:
    opening ssh from the TUI "just shows `back from ssh <user>@<address>`".

    That is what it did, whatever happened. `subprocess.call`'s return value was thrown
    away, so a refused connection and an hour of work ended on the same line — and in the
    same green, since the message went through `_say` with no `warn`. Worse, ssh writes
    *why* onto the normal screen and Textual's resume immediately covers that screen with
    the app's alternate one, so the single sentence explaining it was visible for a few
    milliseconds and then gone. The operator is told the truth now, in the colour of a
    failure, and a failure holds the screen so ssh's own message can be read first."""
    from zcli_vsphere import theme

    seen, said, style, printed, _ip = _ssh_from_the_pane(
        monkeypatch, typed="root", exit_code=255)

    assert seen and seen[0][0] == "ssh", "the session never ran"
    assert "255" in said, f"a refused connection must say so, not {said!r}"
    assert "back from" not in said, f"a failure reported as a round trip: {said!r}"
    assert style == theme.RED, "a failed connection must not be reported in the ok colour"
    assert "press enter to return" in printed, (
        "ssh's own message is about to be covered by the app; the screen must be held")


def test_a_session_that_worked_still_reports_a_round_trip(monkeypatch):
    """The other half: a clean exit is the ordinary case and must stay quiet and green."""
    from zcli_vsphere import theme

    seen, said, style, printed, ip = _ssh_from_the_pane(monkeypatch, typed="root")

    assert seen == [["ssh", f"root@{ip}"]], seen
    assert said.strip() == f"back from ssh root@{ip}", said
    assert style == theme.GREEN
    assert "press enter" not in printed, "a session that worked must not hold the screen"


def test_the_tui_hands_ssh_an_argument_list_and_not_a_split_string(monkeypatch):
    """The box has always accepted anything, and the command was a string put back through
    `split()`. `ssh a b@address` is a connection to a host called `a` running the remote
    command `b@address` — a machine nobody named, running something nobody typed."""
    seen, said, _style, _printed, ip = _ssh_from_the_pane(monkeypatch, typed="a b")
    assert seen == [["ssh", f"a b@{ip}"]], (
        f"a username with a space must stay one argument, not {seen!r}")

    # And `shlex.join` quotes what a shell would need quoting, so the line the pane echoes
    # is one that can be pasted back rather than one that would be re-split differently.
    assert f"'a b@{ip}'" in said, said


def test_ssh_that_is_not_installed_says_that_rather_than_nothing(monkeypatch):
    from zcli_vsphere import theme

    _seen, said, style, _printed, _ip = _ssh_from_the_pane(
        monkeypatch, typed="root", missing=True)
    assert "not on PATH" in said, said
    assert style == theme.RED


def test_an_empty_ssh_prompt_is_answered_rather_than_ignored(monkeypatch):
    """A VM's box opens blank by design. Pressing enter on it ran the callback's `else
    None` branch — the pane closed, nothing happened, and nothing was said, which reads
    exactly like a broken key. Escape still says nothing, because cancelling is an answer;
    telling the two apart is why the prompt returns `None` for one and `""` for the other."""
    seen, said, _style, _printed, _ip = _ssh_from_the_pane(monkeypatch, typed="")
    assert seen == [], "an empty box must not connect as nobody"
    assert "no user given" in said, f"an empty answer was ignored silently: {said!r}"


def test_escaping_the_ssh_prompt_says_nothing(monkeypatch):
    import asyncio
    import subprocess

    from tests.pilot import running, settle
    from zcli_vsphere.tui.detail import DetailScreen

    monkeypatch.setattr(subprocess, "call",
                        lambda *a, **k: pytest.fail("escape must not connect"))

    async def run():
        async with running() as (app, pilot):
            row = next(r for r in app.session.cached("vm")
                       if r.get("guest.ipAddress")
                       and r.get("runtime.powerState") == "poweredOn")
            app.push_screen(DetailScreen(row))
            await settle(pilot)
            page = app.screen
            await pilot.press("h")
            await settle(pilot)
            await pilot.press("escape")
            await settle(pilot)
            return page.query_one("#result").render().plain

    assert asyncio.run(run()).strip() == "", "cancelling is an answer, and needs no report"


def test_ssh_address_suggests_a_user_rather_than_assuming_one():
    """The TUI's `h` action asks before connecting — it needs the address and a default to
    prefill separately, not a finished command, so it can let the operator confirm or
    change the account rather than sending root, or their own login, unannounced."""
    from zcli_vsphere import ops

    host = {"tag": "h", "name": "esxi11.zcli-qa.zpod.io"}
    assert ops.ssh_address(host) == ("esxi11.zcli-qa.zpod.io", "root", "")

    running = {"tag": "vm", "runtime.powerState": "poweredOn", "guest.ipAddress": "10.0.0.5"}
    assert ops.ssh_address(running) == ("10.0.0.5", "", "")


def test_ssh_action_prompts_before_connecting():
    """A one-key action ran ssh straight off the object's address, which for a VM meant
    whoever's local account launched this app — never announced, and usually wrong. It
    must ask first, the same way every other prompting action in this pane does."""
    import inspect

    from zcli_vsphere.tui.detail import DetailScreen

    source = inspect.getsource(DetailScreen.action_shell)
    assert "PromptScreen" in source
    assert "subprocess" not in source


def test_the_tui_suspends_rather_than_spawning():
    """ssh inheriting a screen in raw mode is a session you cannot type into. Textual's
    suspend restores the terminal first and takes it back afterwards."""
    import inspect

    from zcli_vsphere.tui.detail import DetailScreen

    source = inspect.getsource(DetailScreen._run_ssh)
    assert "self.app.suspend()" in source
    assert "subprocess.call" in source

    keys = {b.key: b.action for b in DetailScreen.BINDINGS}
    assert keys.get("h") == "shell"


def test_the_search_palette_refuses_to_open_without_a_session():
    """Ctrl+K on a bare first run — nothing configured yet, `self.app.session` still
    `None` — pushed the palette anyway, which then crashed the worker's first search in
    `inventory.search`: there was no session to hand it. `action_goto` already refuses
    every other view under the same condition; `action_palette` must refuse the same way."""
    import asyncio

    from zcli_vsphere.tui.app import PaletteScreen, ZcliApp

    async def check() -> str:
        app = ZcliApp(None)
        async with app.run_test(size=(90, 24)) as pilot:
            await pilot.pause()
            app.action_palette()
            await pilot.pause()
            return type(app.screen).__name__

    screen_name = asyncio.run(check())
    assert screen_name != PaletteScreen.__name__, "no session, no palette"


def test_the_evacuation_pre_flight_names_what_would_strand_a_vm():
    """vCenter tells you a VM cannot be migrated at the moment it fails to migrate it,
    with the host half evacuated and DRS retrying. The three reasons that account for
    almost all of it are knowable before you start."""
    from zcli_vsphere import hostinfo, ops

    class Ref:
        def __init__(self, moid):
            self._moId = moid

    peers_networks = {"pg-1"}
    peers_stores = {"ds-shared"}

    class Session:
        """Enough for the name lookup, which falls back to the moref it cannot name."""

        def cached(self, _tag, builder=None):
            return []

    def why(vm):
        return hostinfo._stranded(Session(), vm, peers_networks, peers_stores, ops)

    assert "disks on" in why({"datastore": [Ref("ds-local")], "network": [Ref("pg-1")]})
    assert "network" in why({"datastore": [Ref("ds-shared")], "network": [Ref("pg-9")]})
    assert why({"datastore": [Ref("ds-shared")], "network": [Ref("pg-1")]}) == ""


def test_a_connected_iso_strands_a_vm_only_when_no_peer_mounts_its_datastore():
    """An ISO on a datastore the other hosts also mount travels with the VM — vMotion and a
    maintenance evacuation are unaffected — so flagging every connected ISO is a false alarm.
    What pins the VM is an ISO on a local datastore no peer can reach, or a client / host
    device with no datastore at all."""
    from pyVmomi import vim

    from zcli_vsphere import hostinfo, ops

    def cdrom(backing, connected=True):
        device = vim.vm.device.VirtualCdrom()
        device.backing = backing
        device.connectable = vim.vm.device.VirtualDevice.ConnectInfo(connected=connected)
        return device

    def iso(ds_moref):
        backing = vim.vm.device.VirtualCdrom.IsoBackingInfo(fileName="[ds] iso/x.iso")
        backing.datastore = vim.Datastore(ds_moref)
        return cdrom(backing)

    peers = {"ds-shared"}
    assert hostinfo._cdrom_strands(iso("ds-shared"), peers, ops) == "", "a shared ISO travels"
    assert "no other host mounts" in hostinfo._cdrom_strands(iso("ds-local"), peers, ops)
    client = cdrom(vim.vm.device.VirtualCdrom.RemotePassthroughBackingInfo(deviceName=""))
    assert hostinfo._cdrom_strands(client, peers, ops) != "", "a client device pins the VM"
    disconnected = iso("ds-local")
    disconnected.connectable.connected = False
    assert hostinfo._cdrom_strands(disconnected, peers, ops) == "", "disconnected pins nothing"


def test_the_pre_flight_says_whether_the_memory_fits():
    """"Will they fit" is the other half of the question, and it is arithmetic nobody
    should be doing off two other panes."""
    from zcli_vsphere.hostinfo import Evacuation

    assert Evacuation(memory_needed=300, memory_free=400).fits
    assert not Evacuation(memory_needed=500, memory_free=400).fits
    # A host alone in its cluster has nowhere to send anything, which the page says
    # instead of showing an encouraging green tick.
    assert Evacuation(peers=0).peers == 0


def test_the_palette_widens_to_other_environments_on_a_prefix():
    """`@` rather than a modifier key: every letter in that pane belongs to the query, and
    a chord for something you do occasionally is one more thing to remember."""
    import inspect

    from zcli_vsphere.tui.app import PaletteScreen

    source = inspect.getsource(PaletteScreen._search)
    assert 'text.startswith("@")' in source

    elsewhere = inspect.getsource(PaletteScreen._elsewhere)
    assert "index_mod.everywhere" in elsewhere
    assert "exclude=here" in elsewhere, "the connected environment stays live"
    assert '"_remote": True' in elsewhere


def test_opening_a_hit_from_another_environment_connects_to_it():
    """Answering "where is this VM" and leaving you to reconnect by hand answers half the
    question. The index's copy is a photograph, so the page is drawn from the live object
    after the connection, not from the row that was clicked."""
    import inspect

    from zcli_vsphere.tui.app import ZcliApp

    jump = inspect.getsource(ZcliApp._jump)
    assert 'row.get("_remote")' in jump

    follow = inspect.getsource(ZcliApp._follow)
    assert "connect(env)" in follow
    assert "resolve_one(session, row[\"moref\"]" in follow, "by moref, not by name"

    arrive = inspect.getsource(ZcliApp._arrive)
    assert "switch_screen" in arrive, "the screens underneath belong to the old vCenter"


def test_a_vcenter_hit_from_another_environment_opens_its_page(monkeypatch):
    """The jump itself, end to end on fixtures: a remote hit on a vCenter's own row —
    moref `vcenter`, the one this tool mints — connects, resolves it live, switches the
    session and lands on the vCenter's detail page. It landed on an error toast instead,
    because the resolver did not recognise that moref; see the inventory test."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import config as config_mod
    from zcli_vsphere import inventory, vsphere
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    here, there = DemoSession(), DemoSession()
    hit = {**inventory.vcenter_row(there), "_env": "demo803", "_age": "1h ago",
           "_remote": True}

    cfg = config_mod.Config()
    cfg.environments["demo803"] = config_mod.Environment(
        name="demo803", host="vcsa.demo803.zpod.io", user="u", password="p")
    monkeypatch.setattr(config_mod, "load", lambda: cfg)
    monkeypatch.setattr(vsphere, "connect", lambda env: there)

    async def jump() -> tuple:
        app = ZcliApp(here)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app._jump(hit)
            await app.workers.wait_for_complete()
            await settle(pilot)
            screen = app.screen
            return (isinstance(screen, DetailScreen), screen.row.get("tag"),
                    screen.row.get("name"), app.session is there)

    assert asyncio.run(jump()) == (True, "vc", hit["name"], True)


def test_advanced_search_spans_every_environment_by_default():
    """Ctrl+K stays local unless you type `@`, because that pane is about getting
    somewhere fast. This view is where you go when the question is shaped rather than
    "where is that thing", and a shaped question is rarely about one vCenter — so the
    wider scope is the default and narrowing it is a choice on Ctrl+F."""
    import inspect

    from zcli_vsphere.tui.search import OptionsScreen, SearchScreen

    source = inspect.getsource(SearchScreen.__init__)
    assert 'self.scope = "all"' in source

    rows = inspect.getsource(OptionsScreen._rows)
    assert "every environment" in rows and "this environment only" in rows

    # A moref is unique within one vCenter and this table holds several.
    reload_source = inspect.getsource(SearchScreen.reload)
    assert "f\"{row.get('_env', '')}:{row['moref']}\"" in reload_source

    # And a row from elsewhere opens by connecting, not by drawing the index's copy.
    open_source = inspect.getsource(SearchScreen.action_open)
    assert 'row.get("_remote")' in open_source and "self.app._jump(row)" in open_source


def test_the_vsan_block_says_where_the_rest_is_and_what_is_not_read():
    """The page once said the health catalogue and dedup savings were "reported only by
    the vSAN Management API, which this tool does not speak" — and kept saying it for a
    release after `vsan health` and `vsan capacity` started speaking it. Naming the gap is
    better than an operator assuming the page is complete; naming a gap that is closed
    sends them to the vSphere client for something one command away. The note points at
    the two commands and still names what no command reads."""
    import inspect

    from zcli_vsphere import pageview

    source = inspect.getsource(pageview.vsan_blocks)
    assert "vsan health" in source and "vsan capacity" in source
    assert "not read" in source, "what is still not read is still named"
    assert "does not speak" not in source

    health = inspect.getsource(pageview._vsan_health_rows)
    for expected in ("nodes", "partition", "resyncing", "raw capacity"):
        assert expected in health
    # The capacity figure is raw, before replication — a distinction that matters, since
    # a VM's own storage figures already account for its policy.
    assert "before the policy's" in health


def test_a_dropped_connection_never_reaches_the_screen():
    """Textual reports an exception inside a worker by replacing the screen with a
    traceback. That is right for a bug and wrong for plumbing: the operator was told about
    `http.client` when the honest answer is that the connection dropped and was remade.
    """
    import http.client

    from zcli_vsphere.tui.resilient import guarded

    class FakeSession:
        def __init__(self):
            self.recovered = 0

        def recover(self, exc):
            self.recovered += 1
            return True

    class FakeApp:
        def __init__(self):
            self.session = FakeSession()

        def call_from_thread(self, fn, *args, **kwargs):
            return fn(*args, **kwargs)

    class Screen:
        def __init__(self, failures):
            self.app = FakeApp()
            self.failures = failures
            self.calls = 0
            self.told = []

        def notify(self, message, severity="information"):
            self.told.append((message, severity))

        @guarded
        def work(self):
            self.calls += 1
            if self.calls <= self.failures:
                raise http.client.RemoteDisconnected("Remote end closed connection")
            return "rendered"

    once = Screen(failures=1)
    assert once.work() == "rendered", "the work runs again on the connection it just remade"
    assert once.calls == 2 and once.app.session.recovered == 1
    assert once.told == [], "and the operator is told nothing, because nothing happened"

    # A failure that survives the reconnect is a real failure: one line, no traceback, and
    # no second reconnect — retrying a broken vCenter in a loop is how a TUI hangs.
    twice = Screen(failures=5)
    assert twice.work() is None
    assert twice.calls == 2
    assert twice.told and twice.told[0][1] == "error"
    assert "Remote end closed" in twice.told[0][0]


def test_every_worker_that_talks_to_vcenter_is_guarded():
    """One unguarded worker is one traceback over somebody's inventory."""
    import inspect
    import re

    from zcli_vsphere.tui import app, deploy, detail, panes, services, templates

    for module in (app, deploy, detail, panes, services, templates):
        source = inspect.getsource(module)
        for match in re.finditer(r"@work\(thread=True[^\n]*\)\n(\s*)(@\w+\n\s*)?def (\w+)",
                                 source):
            decorator, name = match.group(2), match.group(3)
            assert decorator and "guarded" in decorator, (
                f"{module.__name__}.{name} is a threaded worker with no guard"
            )


def test_clearing_names_every_alarm_it_will_take_with_it():
    """The filter has no entity field, so clearing one red host alarm clears every
    event-triggered red host alarm on the vCenter. That has to be visible before it runs,
    not discovered afterwards."""
    from zcli_vsphere import ops
    from zcli_vsphere.metrics import Alarm

    def alarm(severity, entity_type, name):
        return Alarm(name=name, severity=severity, entity="x", entity_type=entity_type)

    everything = [
        alarm("critical", "HostSystem", "memory"),
        alarm("critical", "HostSystem", "storage"),
        alarm("warning", "HostSystem", "pnic"),
        alarm("critical", "VirtualMachine", "cpu"),
    ]
    also = ops.clears_with(everything[0], everything)

    assert [a.name for a in also] == ["memory", "storage"], "same status, same entity kind"

    spec = ops.clear_filter(everything[0])
    assert list(spec.status) == ["red"] and spec.typeEntity == "entityTypeHost"
    # Metric alarms are excluded: vCenter re-evaluates those within seconds, so clearing
    # one is a flicker that hides a condition which is still true.
    assert spec.typeTrigger == "triggerTypeEvent"


def test_an_action_note_is_cut_only_where_there_is_no_room():
    """Both renderings of the action list padded to twenty and cut at twenty, so
    "stays red, records who" lost three characters and a label exactly twenty characters
    long ran into the word beside it. The modal is auto-width and has no reason to cut;
    the detail page's column is fixed and has every reason to."""
    from zcli_vsphere.tui.actions import Action
    from zcli_vsphere.tui.detail import _action_note

    plain = Action("a", "acknowledge", lambda *_: "", note="stays red, records who")
    assert _action_note(plain, True)[0] == "stays red, records who", "in full, in the modal"

    cut, _colour = _action_note(plain, True, limit=12)
    assert cut.endswith("…") and len(cut) <= 12, "and marked where it had to be cut"

    # A confirm short enough to read says what it will do; a long one says "confirms",
    # because half a warning is worse than a word that means "read this first".
    short = Action("m", "enter maintenance", lambda *_: "", confirm="evacuates first")
    assert _action_note(short, True)[0] == "evacuates first"
    long = Action("g", "clear", lambda *_: "", confirm="x" * 80)
    assert _action_note(long, True)[0] == "confirms"

    # An action blocked by a *state* says nothing, whatever the room. It used to print
    # `needs off`, which restates what greying the row already said, in the column that is
    # otherwise carrying what an action does — and a list where half the notes explain
    # absence reads as a list of problems rather than a list of operations.
    blocked = Action("p", "power on", lambda *_: "", needs="poweredOff")
    assert _action_note(blocked, False)[0] == ""

    # An action blocked by something the page does *not* show says which condition, in the
    # greyed ink rather than a warning colour: one unavailable row, not an alarm.
    from zcli_vsphere import theme

    said, colour = _action_note(blocked, False, blocked="requires VMware Tools")
    assert said == "requires VMware Tools" and colour == theme.LINE

    # And a note beats a confirmation where an action has both: what running it means is
    # what you need while choosing, and the confirmation is shown in full one keystroke
    # later.
    both = Action("n", "modify NIC connection", lambda *_: "",
                  note="portgroup per adapter", confirm="disconnects the leg")
    assert _action_note(both, True)[0] == "portgroup per adapter"


def test_connecting_an_environment_does_not_switch_to_it():
    """`c` in the manager adds a vCenter to the tree; `Enter` switches to one. Connecting
    three and then going to look at the tree must not have moved the active session three
    times on the way."""
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def check():
        first = DemoSession()
        app = ZcliApp(first)
        async with app.run_test(size=(110, 30)) as pilot:
            await pilot.pause()
            # The registry directly, not `connect_env`: that one opens a real socket, and
            # what is under test here is what happens to the *active* session when another
            # environment joins the tree.
            other = DemoSession()
            other.env.name = "lab"
            app.sessions["lab"] = other
            await pilot.pause()
            return app.session is first, set(app.sessions)

    unchanged, names = asyncio.run(check())
    assert unchanged, "connecting another environment moved the active session"
    assert names == {"zcli-qa", "lab"}


def test_the_active_environment_cannot_be_dropped():
    """It is what the header names and what everything without a row of its own reads."""
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    session = DemoSession()
    app = ZcliApp(session)
    app.disconnect_env("zcli-qa")
    assert app.sessions.get("zcli-qa") is session
    assert app.session is session


def test_a_row_carries_the_vcenter_it_came_from():
    """Morefs are unique within one vCenter and not across several, so a page opened from
    a row has to read against the vCenter that row came from — and by the time it is
    opened, nothing else knows which that was."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ExplorerScreen, ZcliApp

    async def check():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 30)) as pilot:
            other = DemoSession()
            other.env.name, other.env.host = "lab", "vcsa.lab.zpod.io"
            app.sessions["lab"] = other
            app.switch_screen(ExplorerScreen())
            await settle(pilot)
            roots = [node.data for node in app.screen.query_one("#tree").root.children]
            return roots, other

    roots, other = asyncio.run(check())
    assert [r["tag"] for r in roots] == ["vc", "vc"], "one root per connected environment"
    assert roots[1]["_session"] is other
    assert [r["_session"].env.name for r in roots] == ["zcli-qa", "lab"]


def _two_vcenter_tree(lens_key: str = ""):
    """The explorer with two connected environments, walked to depth."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ExplorerScreen, ZcliApp

    async def check():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            other = DemoSession()
            other.env.name, other.env.host = "lab", "vcsa.lab.zpod.io"
            app.sessions["lab"] = other
            app.switch_screen(ExplorerScreen())
            await settle(pilot)
            if lens_key:
                await pilot.press(lens_key)
                await settle(pilot)

            def walk(node, out):
                for child in node.children:
                    out.append(child.data)
                    walk(child, out)
                return out

            roots = list(app.screen.query_one("#tree").root.children)
            return [(root.data, walk(root, [])) for root in roots]

    return asyncio.run(check())


@pytest.mark.parametrize("lens_key,lens", [("H", "hosts"), ("V", "vms"),
                                           ("S", "storage"), ("N", "networks")])
def test_each_vcenter_fills_its_own_subtree(lens_key, lens):
    """The bug this exists for: the parenthood maps lived on the *screen*, so building the
    second environment's index overwrote the first's. Every host was then looked up in the
    other estate's cluster map, found nothing, and the tree went empty below the cluster.

    Both fixture vCenters number their objects identically, which is the worst case and
    the point: nothing may be reached without saying which vCenter it is for.
    """
    trees = _two_vcenter_tree(lens_key)
    assert len(trees) == 2, "one root per connected environment"
    for root, descendants in trees:
        assert root["tag"] == "vc"
        # Four, not six: the storage lens over a recorded estate is a datacenter, its
        # datastores and the cluster they hang from. What is under test is that the
        # subtree is *there* — it went empty entirely — not how large the lab is.
        assert len(descendants) >= 4, f"{root['name']} is empty in the {lens} lens"


def test_no_row_is_attributed_to_the_wrong_vcenter():
    """Every row under a root must carry that root's session. Rows were shared between
    fixture sessions, so the first vCenter's rows claimed to belong to the second — which
    would send an action to the wrong estate."""
    for root, descendants in _two_vcenter_tree():
        owner = root["_session"]
        wrong = [d["name"] for d in descendants if d.get("_session") is not owner]
        assert not wrong, f"under {root['name']}, these came from another vCenter: {wrong[:5]}"


def test_only_pools_and_vapps_start_closed():
    """Everything else in the tree is structure and starts open.

    A resource pool and a vApp are units you open when you mean to; the cluster above them
    already lists every VM they hold, so opening them by default buries the hosts and pools
    the view is for. Everything else — datacenters, clusters, folders, switches — is the
    shape of the estate, and a tree that hides the machines behind two more keystrokes is a
    tree you have to work to read. The rule is the same however many vCenters are connected:
    it briefly was not, and collapsing the datacenters to make room made the tree unreadable
    for the one environment most people have.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.config import Settings
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.objects import EXPANDABLE
    from zcli_vsphere.tui.app import ExplorerScreen, ZcliApp

    closed = set(EXPANDABLE) - set(Settings().tree_expanded)

    async def check(count: int):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            if count > 1:
                other = DemoSession()
                other.env.name, other.env.host = "lab", "vcsa.lab.zpod.io"
                app.sessions["lab"] = other
                app.switch_screen(ExplorerScreen())
            await settle(pilot)

            shut: list[str] = []
            opened: list[str] = []

            def walk(node):
                for child in node.children:
                    tag = (child.data or {}).get("tag", "?")
                    if child.children:
                        (shut if not child.is_expanded else opened).append(tag)
                    walk(child)

            walk(app.screen.query_one("#tree").root)
            return set(shut), set(opened)

    for count in (1, 2):
        shut, opened = asyncio.run(check(count))
        assert shut <= closed, f"{count} env(s): unexpectedly closed: {shut - closed}"
        assert "dc" in opened and "cl" in opened, f"{count} env(s): structure must start open"


def test_the_settings_arrows_move_the_selection_not_the_scrollbar():
    """The body became a scroll container when the list grew sections, and a focusable one
    takes `up`/`down` for its own scrolling — so the cursor sat on the first setting while
    the pane scrolled underneath it. The keys did something, just not the thing the footer
    promises."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.settings import tabs

    async def check(tab_steps: int):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.press("f10")
            await settle(pilot)
            # The cursor walks the settings *in the current section* — the sections are
            # tabs now, and a cursor that wandered out of the one on screen would be the
            # same fault this test was written for, one level up.
            for _ in range(tab_steps):
                await pilot.press("right")
                await pilot.pause()
            count = len(app.screen._options())
            for _ in range(count - 1):
                await pilot.press("down")
            await pilot.pause()
            body = app.screen.query_one("#settings-body")
            return (app.screen.cursor, count, app.screen._line_of[app.screen.cursor],
                    body.scroll_offset.y, body.size.height)

    # The longest section, which is the one that scrolls.
    for steps in range(len(tabs())):
        cursor, count, line, top, height = asyncio.run(check(steps))
        assert cursor == count - 1, "the arrows never reached the last setting"
        assert top <= line < top + height, "the selected setting scrolled out of view"


def test_every_expandable_type_can_be_toggled_and_nothing_else_is_offered():
    """The toggles are built from the hierarchy table rather than listed by hand, so an
    edge added there cannot leave the settings pane behind."""
    from zcli_vsphere.objects import EXPANDABLE
    from zcli_vsphere.tui.settings import OPTIONS

    offered = [o.member for o in OPTIONS if o.attr == "tree_expanded"]
    assert sorted(offered) == sorted(EXPANDABLE)
    assert "vc" not in offered, "the root cannot start closed — that is an empty tree"


def test_toggling_expansion_changes_the_tree():
    """The setting is the thing the tree reads, not a preference recorded beside it."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ExplorerScreen, ZcliApp

    async def closed_tags(expanded: list[str]) -> set[str]:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            app.settings = app.settings.model_copy(update={"tree_expanded": expanded})
            app.switch_screen(ExplorerScreen())
            await settle(pilot)

            shut: set[str] = set()

            def walk(node):
                for child in node.children:
                    if child.children and not child.is_expanded:
                        shut.add((child.data or {}).get("tag", "?"))
                    walk(child)

            walk(app.screen.query_one("#tree").root)
            return shut

    assert "cl" not in asyncio.run(closed_tags(["cl", "dc", "f", "pod", "vds"]))
    assert "cl" in asyncio.run(closed_tags(["dc"])), "unticking a type must close it"


def test_changing_a_setting_rebuilds_the_view_behind_it():
    """Reported: applying a setting did nothing visible, and closing the pane did not help
    either. Icons, bar widths and which nodes start open are all decided while a screen is
    *built*, so the screen has to be built again — saving a setting and seeing nothing
    happen is the same as the setting not working."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.settings import OPTIONS, SettingsScreen, tab_of, tabs

    async def check():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)

            def closed_clusters() -> int:
                """Counted on the explorer, not on `app.screen` — with the settings pane
                open that is the modal, which has no tree."""
                found = 0

                def walk(node):
                    nonlocal found
                    for child in node.children:
                        if (child.data or {}).get("tag") == "cl" and not child.is_expanded:
                            found += 1
                        walk(child)

                walk(app.screen_stack[1].query_one("#tree").root)
                return found

            before = closed_clusters()
            await pilot.press("f10")
            await settle(pilot)
            # Walk to the Clusters toggle and untick it with space. Its section is a tab
            # now, so the walk is to the tab first and then down within it — the same two
            # moves an operator makes.
            wanted = next(o for o in OPTIONS if o.member == "cl")
            # Bounded, and with the key that walks sections: `right` adjusts the value
            # under the cursor now, so a `while` on the tab name spun forever — the whole
            # suite hung rather than one test failing, which is the worse of the two.
            for _ in range(len(tabs()) + 1):
                if app.screen.tab == tab_of(wanted):
                    break
                await pilot.press("tab")
                await pilot.pause()
            assert app.screen.tab == tab_of(wanted), "Tab does not reach the section"
            target = app.screen._options().index(wanted)
            for _ in range(target):
                await pilot.press("down")
            await pilot.press("space")
            await settle(pilot)
            live = closed_clusters()

            # `esc` closes. Enter used to, which was a second name for the same thing:
            # everything in this pane is saved the moment it changes, so there was never
            # anything to submit — and Enter is now what opens a value list.
            await pilot.press("escape")
            await settle(pilot)
            # What the assertion means, rather than a stack depth that also counts
            # Textual's own base screen underneath everything.
            still_open = isinstance(app.screen, SettingsScreen)
            return before, live, closed_clusters(), still_open

    before, live, after, still_open = asyncio.run(check())
    assert before == 0, "clusters start open by default"
    assert live > 0, "the view behind the pane did not follow the setting"
    assert after > 0, "closing the pane lost the change"
    assert not still_open, "escape must close the pane"


def test_every_view_can_reapply_its_settings():
    """One convention, held here rather than remembered: a screen that draws anything a
    setting decides has to be able to draw it again."""
    from textual.screen import Screen

    from zcli_vsphere.tui import app as app_module
    from zcli_vsphere.tui import envs, panes, search, templates

    missing = []
    for module in (app_module, envs, panes, search, templates):
        for name in dir(module):
            obj = getattr(module, name)
            if (isinstance(obj, type) and issubclass(obj, Screen)
                    and obj.__module__.startswith("zcli_vsphere")
                    and getattr(obj, "view_name", None) is not None
                    and not hasattr(obj, "apply_settings")):
                missing.append(f"{module.__name__}.{name}")
    assert not missing, f"views that cannot reapply settings: {missing}"


def test_event_messages_wrap_rather_than_being_cut():
    """Reported: events on the vCenter are truncated.

    They were cut at ninety characters — a number with no relation to the pane they were
    drawn in — which lost exactly the events worth reading, since the long ones are the
    informative ones: a login records the account, the source address and the API it came
    in in that order, and everything past the account was gone.
    """
    from zcli_vsphere.pageview import event_lines

    message = (
        "User administrator@vsphere.local@10.60.10.44 logged in as VMware vim-java "
        "1.0; session 52a1c0de-9f3b-4a7c-8e21-6d5f0b2c9a11 established over vSphere API"
    )
    lines = event_lines([{"time": None, "user": "administrator", "type": "UserLoginSession",
                          "message": message}], width=100).plain.rstrip("\n").split("\n")

    assert len(lines) > 1, "a message this long has to wrap"
    joined = " ".join(line.strip() for line in lines)
    for word in ("logged", "52a1c0de-9f3b-4a7c-8e21-6d5f0b2c9a11", "vSphere", "API"):
        assert word in joined, f"{word!r} was lost"
    # Continuations line up under the message rather than under the timestamp — measured
    # off the first line rather than against a constant, because the user column is sized
    # to the users present and no fixed number is right for every set of events.
    indent = lines[0].index("User administrator")
    assert all(line.startswith(" " * indent) and line[indent] != " " for line in lines[1:])
    assert all(len(line) <= 100 for line in lines), "wrapped past the width it was given"


def test_a_service_account_name_costs_the_messages_nothing():
    """Asked for: drop the user column — a name like `vpxd-extension-3f2b1c9a` eats the
    pane, and the message names the account anyway.

    The column was sized to the accounts present, so a single service account in a set of
    forty events narrowed every message in the set. This asserts the shape rather than the
    absence: the same events wrap into the same number of lines whoever recorded them.
    """
    from zcli_vsphere.pageview import EVENT_INDENT_TIME, event_lines

    message = "Task: Reconfigure virtual machine " + "detail " * 20

    def drawn(user):
        return event_lines([{"time": None, "user": user, "type": "", "message": message}],
                           width=100).plain.rstrip("\n").split("\n")

    plain = drawn("administrator@vsphere.local")
    service = drawn("vpxd-extension-3f2b1c9a-7d41-4e52-9b60-1c8ea45d0f37")

    assert len(plain) == len(service), "the account still changes the wrapping"
    assert "vpxd-extension" not in " ".join(service), "the account is still drawn"
    # The message starts where the timestamp column ends — there is nothing between them.
    assert all(line.index("Task:" if "Task:" in line else "detail") == EVENT_INDENT_TIME
               for line in service[:1])
    # And it uses the pane: a 100-cell pane wraps at ~98, not at ~60 as it did with a long
    # account in the column.
    assert max(len(line) for line in service) > 90


def test_event_wrapping_follows_the_pane_width():
    """The old cut was a constant. A wider terminal has to mean fewer lines, or the number
    is still arbitrary — just arbitrary somewhere else."""
    from zcli_vsphere.pageview import event_lines

    item = [{"time": None, "user": "u", "type": "", "message": "word " * 60}]
    narrow = event_lines(item, width=80).plain.count("\n")
    wide = event_lines(item, width=200).plain.count("\n")
    assert wide < narrow


def test_the_events_pane_takes_the_screen():
    """Asked for: make the events pane about 90% of the available space.

    It is the one pane holding prose rather than fields, and the reason to open it is
    usually the long line — so it is also the one that overrides `.pane-modal`\'s 96-cell
    ceiling, which exists to stop a *form* becoming ultrawide. Driven rather than read off
    the stylesheet: a rule that loses to a more specific one is still in the file.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen, EventScreen

    async def measured(width: int, height: int) -> tuple[int, int, int, int]:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(width, height)) as pilot:
            app.push_screen(DetailScreen(vcenter_row(app.session)))
            await settle(pilot)
            await pilot.press("v")
            await settle(pilot)
            assert isinstance(app.screen, EventScreen)
            pane = app.screen.query_one("#events")
            return pane.size.width, pane.size.height, app.screen.size.width, app.screen.size.height

    for terminal in ((140, 45), (200, 60)):
        pane_w, pane_h, screen_w, screen_h = asyncio.run(measured(*terminal))
        # Against the area a percentage is actually of: the screen less the one-cell
        # border the modal draws on each side.
        assert pane_w >= int((screen_w - 2) * 0.95), f"{pane_w} of {screen_w}"
        assert pane_h >= int((screen_h - 2) * 0.9), f"{pane_h} of {screen_h}"

    # The wide terminal is the point of the override: under the shared ceiling this pane
    # stopped at 96 cells however much room it was given.
    wide, _, _, _ = asyncio.run(measured(200, 60))
    assert wide > 96, "the pane is still capped at the form-sized ceiling"


def test_the_vcenter_can_show_its_events():
    """`v` on the tree's root. There is no managed object to scope to and none is wanted:
    an unscoped filter is every event on the vCenter, which is what the root should show.
    Every other type still needs its reference, or the query silently widens from "this
    VM" to "everything".

    Pressed, not grepped — the first version of this asserted a condition string appeared
    in the function, which is the habit this suite has just been audited for.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen, EventScreen

    async def opens(row: dict) -> bool:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            app.push_screen(DetailScreen(row))
            await settle(pilot)
            await pilot.press("v")
            await settle(pilot)
            return isinstance(app.screen, EventScreen)

    session = DemoSession()
    assert asyncio.run(opens(vcenter_row(session))), "v on the vCenter must open its events"
    # A row with no reference and no excuse still refuses, or the query would widen from
    # "this object" to "the whole vCenter" without saying so.
    orphan = {"tag": "vm", "name": "ghost", "moref": "vm-1", "path": "/x", "obj": None}
    assert not asyncio.run(opens(orphan))


def test_the_release_pane_is_offered_only_where_there_is_a_release_line():
    """A vCenter and a host have one; a VM, a datastore and a network do not, and an entry
    that opens an empty pane is worse than no entry.

    This replaced a `U` key on the detail page. The key is gone, so the page cannot be the
    place that fetches release data any more — the pane is."""
    from zcli_vsphere.tui import actions as action_table
    from zcli_vsphere.tui.detail import DetailScreen

    def offers(tag):
        return any(a.opens == "releases" for a in action_table.for_row({"tag": tag}))

    assert offers("vc") and offers("h"), "the two things with a release line"
    assert not any(offers(tag) for tag in ("vm", "ds", "pg", "cl", "tpl", "va")), (
        "offered where there is no release line")

    keys = {k for b in DetailScreen.BINDINGS for k in str(b.key).split(",")}
    assert "U" not in keys, "the old update key is still on the page"
    for gone in ("action_check_updates", "_fetch_releases", "_releases_fetched"):
        assert gone not in DetailScreen.__dict__, f"{gone} outlived the key that used it"


def _property_form(props, inspect=None):
    """Open the OVF property sheet on these properties and run `inspect` inside the app.

    The callback runs *while the app is alive*: a query after the context exits finds an
    empty DOM, which is a test that cannot fail rather than a screen that is empty.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import config
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.templates import PropertyForm

    template = config.Template(name="t", url="file:///t.ova", properties=props)

    async def run():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            form = PropertyForm(template)
            app.push_screen(form)
            await settle(pilot)
            kinds = [type(app.screen.query_one(f"#prop-{i}")).__name__
                     for i in range(len(props))]
            extra = inspect(form, app) if inspect else None
            return kinds, extra

    return asyncio.run(run())


def test_a_property_is_drawn_as_whatever_it_is():
    """The descriptor says what a property is, so the form should not make the operator
    read the word `boolean` and translate it into a text field they type `true` into.

    This is why the `type` column went: it was telling you what the widget now shows you.
    """
    from zcli_vsphere import config

    kinds, _ = _property_form([
        config.OvfProperty(key="guestinfo.hostname"),
        config.OvfProperty(key="guestinfo.ssh", type="boolean", ova_default="false"),
        config.OvfProperty(key="disk.mode", choices=["thin", "thick"], ova_default="thin"),
        config.OvfProperty(key="guestinfo.password"),
    ])
    assert kinds == ["Input", "Toggle", "Choice", "Input"]


def test_a_boolean_property_is_saved_the_way_vcenter_spells_it():
    """`True`/`False`, which is what `CreateImportSpec` accepts.

    This asserted the opposite for as long as it has existed — the OVF spec's lowercase
    word — and the belief was written in a comment beside the code it was testing. A real
    vCenter refused it: *Invalid value \'false\' specified for property
    guestinfo.zboxtui*, and the whole import failed with it. Found by running the sequence
    the website prints, which nothing had done end to end.

    The conversion is on the property rather than in the form, because only the property
    knows its type — a *string* whose value happens to be the word `true` must not be
    capitalised on its way to vCenter.
    """
    from zcli_vsphere import config

    props = [config.OvfProperty(key="guestinfo.ssh", type="boolean", ova_default="false"),
             config.OvfProperty(key="disk.mode", choices=["thin", "thick"],
                                ova_default="thick")]

    def submit(form, app):
        saved: dict = {}
        form.dismiss = saved.update
        app.screen.query_one("#prop-0").value = True
        form.action_submit()
        return saved

    _kinds, values = _property_form(props, submit)
    assert values["guestinfo.ssh"] == "True", (
        "a boolean must reach vCenter in the spelling vCenter accepts")
    assert values["disk.mode"] == "thick", "an enumeration keeps the value that was chosen"


def test_the_property_sheet_puts_the_field_beside_its_label():
    """One line per property, not two. Stacking the label above the field spent a whole
    row on something eight characters wide, which halved how many properties fit."""
    from zcli_vsphere import config

    def shape(form, _app):
        rows = form.query(".field")
        # Label and field are siblings in one horizontal row, as they are in the
        # environment form — so the two screens read as the same kind of thing.
        return [len(row.children) for row in rows]

    _kinds, rows = _property_form(
        [config.OvfProperty(key=f"guestinfo.p{n}") for n in range(4)], shape)

    assert rows == [2, 2, 2, 2], "one row per property, label beside field"


def test_the_vcenters_own_alarms_reach_its_page():
    """Reported: a Certificate Status alarm showed in the Alarms view and nowhere else.

    Certificate expiry, database health, a full log partition — these hang off the root of
    the inventory rather than off anything in it. Every other page asks its managed object
    for its alarms, and the vCenter row has no managed object to ask, so its own alarms
    belonged to no page at all. They are the ones least likely to be noticed and most
    likely to matter.
    """
    from zcli_vsphere import metrics
    from zcli_vsphere.demo import DemoSession

    session = DemoSession()
    everywhere = {alarm.name for alarm in metrics.all_alarms(session)}
    assert "Certificate Status" in everywhere, "the fixture must carry one to test with"

    mine = {alarm.name for alarm in metrics.vcenter_alarms(session)}
    assert "Certificate Status" in mine, "the vCenter's own alarm did not reach its page"
    # And only its own: a page that listed every VM's alarm would bury the four that are
    # actually about the vCenter.
    assert "Host connection and power state" not in mine
    assert "Datastore usage on disk" not in mine


def test_alarms_on_the_root_folder_are_collected():
    """`CreateContainerView(rootFolder, ...)` returns what is *inside* the container — the
    container is never a member of its own view.

    So every entity in the inventory was read except the one the vCenter's own alarms hang
    from, and a critical Certificate Status alarm sat in red in the vSphere client and
    appeared in this tool nowhere at all. Reported from a production vCenter.

    The fixture cannot catch this — it supplies its alarms directly rather than going
    through the collector — so this stands in a session that behaves like the real one:
    a container view that excludes its own root, and a root that has an alarm on it.
    """
    from types import SimpleNamespace

    from zcli_vsphere import metrics

    root = SimpleNamespace(
        name="Datacenters",
        triggeredAlarmState=[SimpleNamespace(
            key="alarm-root-1", overallStatus="red", time=None, acknowledged=False,
            acknowledgedByUser=None, alarm=SimpleNamespace(info=SimpleNamespace(
                name="Certificate Status", description="")),
            entity=SimpleNamespace(name="Datacenters"))],
    )

    class Session:
        content = SimpleNamespace(rootFolder=root)

        def collect(self, _vim_type, _props):
            # What the view actually returns: the contents, never the container.
            return [{"name": "esxi11", "triggeredAlarmState": []}]

    names = [alarm.name for alarm in metrics.all_alarms(Session())]
    assert "Certificate Status" in names, (
        "the root folder's own alarms were not collected — a container view does not "
        "contain its container"
    )


def _events_pane(keys=()):
    """The events pane, open on the vCenter, after these keys."""
    import asyncio

    from textual.widgets import Static

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import EventScreen

    async def run():
        app = ZcliApp(DemoSession())
        # Short on purpose. The pane is 90% of the terminal and the messages now have the
        # width the account column used to take, so on a tall terminal the fixture fits
        # and a scrolling test proves nothing.
        async with app.run_test(size=(120, 12)) as pilot:
            app.push_screen(EventScreen(app.session, vcenter_row(app.session)))
            await settle(pilot)
            body = app.screen.query_one("#events-body")
            before = body.scroll_offset.y
            for key in keys:
                await pilot.press(key)
                await settle(pilot)
            return {
                "before": before,
                "after": body.scroll_offset.y,
                "max": body.max_scroll_y,
                "text": app.screen.query_one("#events-list", Static).render().plain,
                "title": app.screen.query_one("#events-title", Static).render().plain,
                "focused": type(app.focused).__name__,
            }

    return asyncio.run(run())


def test_page_keys_scroll_the_events_pane():
    """Reported: PageUp and PageDown do nothing there.

    The scroll container had `can_focus = False` — right for the settings pane, where the
    arrows move a cursor, and wrong here, where there is no cursor and nothing else for
    the page keys to reach. A pane most likely to run past a screenful was the one pane
    that could not be paged.
    """
    state = _events_pane(["pagedown"])
    assert state["max"] > 0, "the fixture has more events than fit, or this proves nothing"
    assert state["after"] > state["before"], "PageDown did not scroll the events"


def test_events_can_be_filtered():
    """Forty events is where "the one about that VM" is worth finding without reading past
    the others. `/` is filter everywhere else in this app."""
    filtered = _events_pane(["slash", *"migrated"])

    assert "DRS migrated" in filtered["text"]
    assert "powered on" not in filtered["text"], "the filter kept something it should not"
    # What was hidden, not only what is left: a filtered pane showing its own count reads
    # as an object with very little history.
    assert " of " in filtered["title"], f"no count in the title: {filtered['title']!r}"


def test_ctrl_f_focuses_the_filter_on_every_screen_that_has_one():
    """Reported: `/` does nothing.

    It works here and it works on a QWERTY terminal, which is the trap. `/` needs a
    modifier on other layouts — AZERTY produces it as Shift over the colon key — and a
    terminal speaking the kitty keyboard protocol reports the physical key and the
    modifier rather than the character, so a binding on `slash` is never matched. Ctrl+F
    is the same keystroke on every layout.

    Both screens with a filter box are checked together, because the fault worth catching
    is not "the key is unbound" but "the key is bound on one of them".
    """
    import asyncio

    from textual.widgets import Input

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import EventScreen
    from zcli_vsphere.tui.widgets import VIEW_BAR

    # The digit is read from the bar the app reads it from rather than written out, which
    # went stale the first time a view was inserted.
    storage = str([tag for tag, _label in VIEW_BAR].index("ds") + 1)

    async def focused_after(key: str, events: bool) -> str:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 30)) as pilot:
            if events:
                app.push_screen(EventScreen(app.session, vcenter_row(app.session)))
            else:
                await pilot.press(storage)  # the explorer is a tree, with no filter box
            await settle(pilot)
            await pilot.press(key)
            await settle(pilot)
            return type(app.focused).__name__

    for screen, events in (("list view", False), ("events pane", True)):
        assert asyncio.run(focused_after("ctrl+f", events)) == Input.__name__, (
            f"Ctrl+F did not reach the filter box on the {screen}")
        # `/` is kept as an alias for the layouts that produce it cleanly.
        assert asyncio.run(focused_after("slash", events)) == Input.__name__, (
            f"the / alias was dropped from the {screen}")


def test_the_events_filter_matches_the_user_too():
    """Who did it is as good a question as what happened."""
    assert "logged in" in _events_pane(["slash", *"administrator"])["text"]
    system_only = _events_pane(["slash", *"system"])["text"]
    assert "DRS migrated" in system_only and "logged in" not in system_only


def test_an_unbound_key_is_logged_and_a_typed_character_is_not():
    """A key nothing binds should leave a trace; a password should not.

    The whole reason `/` was reported as "doesn't seem working" rather than diagnosed is
    that an unmatched key produces nothing — no error, no beep, no log line. The trace is
    worth having and is only safe under one rule: never single-character keys. Every
    printable key is its own name, so a password typed into a field arrives as a stream of
    them, and a diagnostic that logged those would be worse than the bug it solves.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    seen: list[str] = []

    async def run():
        from loguru import logger

        app = ZcliApp(DemoSession())
        sink = logger.add(lambda m: seen.append(m.record["message"]), level="DEBUG")
        try:
            async with app.run_test(size=(110, 30)) as pilot:
                await settle(pilot)
                await pilot.press("f7")  # bound by nothing, anywhere
                await pilot.press(*"hunter2")
                await settle(pilot)
        finally:
            logger.remove(sink)

    asyncio.run(run())

    assert any("f7" in line for line in seen), "an unbound key left no trace at all"
    for char in "hunter2":
        assert not any(f"key {char} " in line for line in seen), (
            f"a typed character ({char!r}) reached the log")


def test_the_filter_marks_what_it_matched():
    """Asked for: highlight the string in the events pane.

    A filter that only removes rows leaves the operator to find the term again by eye in
    what is left — which on a wrapped three-line message is most of the work the filter
    was supposed to save.
    """
    from zcli_vsphere import theme
    from zcli_vsphere.pageview import event_lines

    items = [{"time": None, "user": "administrator@cloud.zpod.io", "type": "VmPoweredOnEvent",
              "message": "zbox-01 on esxi11.zcli-qa.zpod.io in mgmt-domain-dc01 is powered on"}]

    def marked(query: str) -> list[str]:
        text = event_lines(items, 100, query)
        return [text.plain[span.start:span.end]
                for span in text.spans if span.style == theme.MATCH]

    assert marked("zbox") == ["zbox"]
    # Every hit in the message, not the first. There is no account column to mark since
    # the pane gave that width back to the messages; vCenter writes the account into the
    # text it formats, which is where a search for one now lands.
    assert marked("zcli-qa") == ["zcli-qa"]
    assert marked("esxi11") == ["esxi11"]
    assert marked("ZBOX") == ["zbox"], "the filter is case-insensitive; the mark must be too"
    assert marked("") == [], "an empty filter marks nothing"
    # A query is a string typed by a person, not a pattern.
    assert marked("zbox-01 (") == []


def test_the_mark_does_not_repaint_the_message():
    """An error event is red, and that is the colour the operator is scanning for. The
    mark reverses onto the accent rather than recolouring the text, so a matched error is
    still visibly an error."""
    from zcli_vsphere import theme
    from zcli_vsphere.pageview import event_lines

    items = [{"time": None, "user": "system", "type": "VmFailedToPowerOnEvent",
              "message": "zbox-01 failed to power on: insufficient memory"}]
    text = event_lines(items, 100, "memory")

    assert any(theme.RED in str(span.style) for span in text.spans), (
        "the error event stopped being red")


def test_host_table_columns_keep_their_gap_whatever_the_names_are():
    """Reported from a real host: `nvmxnet3_ensuplink for mgmt-domain-cl01-vds01`.

    Every column on these tables was a hardcoded width — a guess about somebody else's
    naming, and wrong the moment a real estate is pointed at it. A driver of twelve
    characters in a twelve-cell column and a portgroup of thirty in an eighteen-cell one
    both ran straight into the next column, producing one word that exists nowhere.

    The check is mechanical and applies to every row: no rendered line may contain a
    value's last character immediately followed by the next column's first.
    """
    from types import SimpleNamespace as N

    from zcli_vsphere.hostview import (
        _pnic_line,
        _widths,
        vmknic_line,
        vmknic_widths,
    )

    pnics = [N(mac="00:50:56:91:af:a8", speed="10 Gb", speed_mb=10000,
               driver="nvmxnet3_ens", uplink_for="mgmt-domain-cl01-vds01",
               driver_version="4.23.6.5", firmware="16.34.1002"),
             N(mac="00:50:56:91:fa:7c", speed="10 Gb", speed_mb=10000,
               driver="nvmxnet3", uplink_for="", driver_version="", firmware="")]
    widths = _widths(pnics, lambda n: n.mac, lambda n: n.speed, lambda n: n.driver,
                     lambda n: n.driver_version or "—")
    for nic in pnics:
        line = _pnic_line(nic, widths).plain
        assert f"{nic.driver}uplink" not in line and f"{nic.driver}unused" not in line, line
        assert f"{nic.speed}{nic.driver}" not in line, line
        # The columns that arrived later have to keep their gap too. Guarded on the value
        # being present: an empty version makes the check `driver not in line`, which is
        # false for every row and would have failed the test for the wrong reason.
        if nic.driver_version:
            assert f"{nic.driver}{nic.driver_version}" not in line, line
            assert f"{nic.driver_version}fw" not in line, line

    vmks = [N(address="172.16.20.11", portgroup="mgmt-domain-cl01-vds01-pg-vsan",
              vlan="vlan 20", mtu=8000, services=["vsan"], dhcp=False),
            N(address="10.60.14.11", portgroup="mgmt-domain-cl01-vds01-pg-esx-mgmt",
              vlan="", mtu=1500, services=["management"], dhcp=False)]
    # The real measurer, not three of its four columns retyped here: the VLAN arrived in
    # this row after this test was written, and a hand-built width list simply unpacked
    # short.
    widths = vmknic_widths(vmks)
    for vmk in vmks:
        line = vmknic_line(vmk, widths).plain
        assert f"{vmk.portgroup}mtu" not in line, line
        assert f"{vmk.address}{vmk.portgroup[:4]}" not in line, line
        # And the gap is a gap, not a single cell that the next long name will eat.
        assert f"  mtu {vmk.mtu}" in line, line


def test_a_detail_page_paints_before_it_has_asked_the_vcenter_anything():
    """The page should be readable while the slow half arrives, not after.

    Two properties, and the second is the one that makes this safe: the fast pass must
    contain something, and its blocks must be a *prefix* of the full page in the same
    order — otherwise the second paint reflows what the reader has already started
    reading, which is worse than the spinner it replaced.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    async def passes(tag: str):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 40)) as pilot:
            row = rows_for(app.session, tag)[0]
            screen = DetailScreen(row)
            app.push_screen(screen)
            await settle(pilot)
            fast = screen._fast_sections()
            await settle(pilot)
            full = screen._sections()
            return fast.plain, full.plain

    def headings(text: str) -> list[str]:
        return [line.strip() for line in text.split("\n")
                if line.startswith(" ") and line.strip() and line.strip().isupper()]

    # The VM page does not hold the property, and now that the fixture carries real managed
    # objects this test can finally see it. `UTILISATION` needs a `QueryPerf` and `NETWORK`
    # needs the object's devices, so neither is in the fast pass — and both sit *above*
    # sections that are, so the second paint inserts rather than appends and everything the
    # reader had started reading moves down. It does this against a real vCenter too; the
    # fixture's managed objects used to be shallow enough that both passes produced the
    # same degraded page and this assertion passed by accident.
    #
    # Listed rather than fixed, because the fix is a design decision: either the fast pass
    # stops at the first section it cannot draw — true prefix, but a VM page that paints
    # one section instead of six — or each withheld section reserves its slot with a
    # placeholder, which is the spinner again, in the right place. The entry asserts the
    # reflow still happens, so it cannot outlive the bug: fix the page and this test fails
    # and says to delete the line.
    REFLOWS = {"vm": "UTILISATION and NETWORK are inserted above sections the fast pass drew"}

    for tag in ("h", "vm", "cl"):
        fast, full = asyncio.run(passes(tag))
        assert fast.strip(), f"the {tag} page has nothing to show before it asks"
        early, late = headings(fast), headings(full)
        assert early, f"no sections in the fast pass for {tag}"
        if tag in REFLOWS:
            assert late[:len(early)] != early, (
                f"the {tag} page no longer reorders — remove it from REFLOWS: {REFLOWS[tag]}")
            continue
        assert late[:len(early)] == early, (
            f"the {tag} page reorders when the rest arrives: {early} then {late}")


def test_the_first_paint_of_a_detail_page_touches_no_wire():
    """The fast pass runs on the UI thread. If it can reach the vCenter, it can hang there.

    This is the property the split depends on and the one most easily lost: a block that
    needs no *managed object* can still read the whole inventory — the maintenance
    pre-flight walks the cluster, its peers and every VM on the host — so withholding the
    object is necessary and not sufficient. Counted rather than reviewed, because the next
    block added to a page will not come with a reviewer who remembers this.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    calls: list[str] = []

    class _Counted(DemoSession):
        # Counted at `cached`, not at `collect`. The fixture answers most types from a
        # table without ever reaching its collector, so counting collector calls made this
        # test pass with the guards removed — twice. What costs a round trip on a real
        # session is *building* a cache that is not built, and that is a builder being
        # passed, whatever the session does with it afterwards.
        def cached(self, tag, builder=None):
            if builder is not None:
                calls.append(f"build:{tag}")
            return super().cached(tag, builder)

        def collect_for(self, *a, **kw):
            calls.append("collect_for")
            return super().collect_for(*a, **kw)

        def prefetch(self, *a, **kw):
            calls.append("prefetch")
            return super().prefetch(*a, **kw)

    async def fast_pass(tag: str) -> list[str]:
        app = ZcliApp(_Counted())
        async with app.run_test(size=(110, 40)) as pilot:
            row = rows_for(app.session, tag)[0]
            screen = DetailScreen(row)
            app.push_screen(screen)
            await settle(pilot)
            # Cold caches. Warm ones make this test pass for the wrong reason: a block
            # that reads the whole inventory costs nothing once the explorer has already
            # filled it, and the fault being guarded against is exactly the case where it
            # has not — the first page opened, or one opened straight after a refresh.
            app.session.invalidate()
            calls.clear()
            screen._fast_sections()
            return list(calls)

    for tag in ("h", "vm", "cl", "ds", "vc", "va"):
        made = asyncio.run(fast_pass(tag))
        assert not made, f"the {tag} page's first paint went to the vCenter: {made}"


def test_a_cached_object_never_reaches_the_vsphere_api():
    """Reported from a VM page: `expected type ManagedObject, but got Cached`.

    The read-once wrapper is safe to read *through* and must never be *sent*. pyVmomi
    type-checks the arguments of every call it serialises, so a wrapper that reaches a
    request fails at runtime, on whichever page happens to ask for a counter — which is
    how this arrived: one page, one block, one error line where a chart belongs.

    Every object a page holds is checked against every function that puts one into a
    request, rather than the one function that was reported.
    """
    from zcli_vsphere import metrics
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.vsphere import Cached, unwrap

    session = DemoSession()

    # A real managed object, not a stand-in: pyVmomi type-checks the spec as well as the
    # call, so a stand-in is rejected before the thing under test is reached — which is
    # the same check that produced the reported error, one layer up.
    from pyVmomi import vim

    real = vim.VirtualMachine("vm-1", None)
    wrapped = session.prefetch(real)
    assert isinstance(wrapped, Cached), "the fixture stopped wrapping; this proves nothing"

    # The unwrap itself: the identity has to survive, or a caller that unwraps gets a
    # different object than the one the page is about.
    assert unwrap(wrapped) is real
    assert unwrap(real) is real, "unwrapping something unwrapped must be harmless"

    # The collector, exercised through the real Session's own method rather than the
    # fixture's — that method is where the unwrap lives, and a test that stops at a
    # subclass's front door only ever sees what the caller passed.
    from zcli_vsphere.vsphere import Session

    sent: list[object] = []

    class _Collector:
        def RetrievePropertiesEx(self, specs, _options):  # noqa: N802 - pyVmomi's spelling
            sent.extend(o.obj for spec in specs for o in spec.objectSet)
            return

    class _Content:
        propertyCollector = _Collector()

    bare = Session.__new__(Session)
    bare.content = _Content()
    bare.retrying = lambda call: call()

    Session.collect_for(bare, [wrapped], ("name",))
    assert sent, "nothing reached the collector; this proves nothing"
    assert all(not isinstance(obj, Cached) for obj in sent), (
        f"a cached wrapper reached the collector: {sent}")

    # And the counter path, which is where it was reported. Built without a live vCenter
    # by checking the spec the query would carry.
    specs_seen: list = []

    class _Perf:
        def QueryPerf(self, querySpec):  # noqa: N802, N803 - pyVmomi's spelling
            specs_seen.extend(querySpec)
            return []

    class _Perf_content:
        perfManager = _Perf()

    session.content = _Content()
    import contextlib

    with contextlib.suppress(Exception):
        metrics.sample_entities(session, [wrapped])
    for spec in specs_seen:
        assert not isinstance(spec.entity, Cached), "a cached wrapper reached QueryPerf"


def test_the_explorer_shows_its_layout_before_the_inventory_arrives():
    """Reported: a dark terminal for about a second at launch.

    Reading the inventory is nine batched calls, and it ran in `on_mount` — so the header,
    the view bar, the key hints and the pane borders, none of which owe the vCenter
    anything, waited for all of it. The tree is filled from a worker now and the pane says
    it is loading.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ExplorerScreen, ZcliApp

    async def run():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 30)) as pilot:
            screen = app.screen
            assert isinstance(screen, ExplorerScreen)
            # The frame, before waiting for anything.
            chrome = [screen.query("#header"), screen.query("#viewbar"),
                      screen.query("#hints"), screen.query("#treepane")]
            await settle(pilot)
            tree = screen.query_one("#tree")
            return [bool(c) for c in chrome], bool(tree.root.children), \
                screen.query_one("#treepane").loading

    chrome, filled, still_loading = asyncio.run(run())

    assert all(chrome), "the layout is not composed before the inventory is read"
    assert filled, "the tree never filled"
    assert not still_loading, "the pane is still marked loading after the tree was built"


def test_the_explorer_collects_its_types_together():
    """Nine independent queries were made one after another, so the window waited for
    their sum. They are primed in one pass now — the calls overlap, the finishing does
    not, because finishing writes the session's shared path index."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    primed: list[list[str]] = []
    real = inventory.prime

    def watched(session, tags):
        primed.append(list(tags))
        return real(session, tags)

    async def run():
        inventory.prime = watched
        try:
            app = ZcliApp(DemoSession())
            async with app.run_test(size=(110, 30)) as pilot:
                await settle(pilot)
        finally:
            inventory.prime = real

    asyncio.run(run())

    assert primed, "the explorer no longer primes anything — every type is serial again"
    # Every type the lens draws, in one call rather than one per type as it is reached.
    for tag in ("h", "vm", "cl", "dc"):
        assert tag in primed[0], f"{tag} was left out of the prime and will be fetched alone"


def test_the_release_pane_lists_the_line_for_both_things_that_have_one():
    """Asked for: the release history in a pane of its own rather than a `space` toggle
    inside a page about something else — with the running build in it, every published
    release on the same line, and the feed's own fields for whichever is selected.

    Both objects, because it is one question. A vCenter and a host answer it from
    different feeds and the pane must not care which.
    """
    import asyncio
    import sys

    from tests.pilot import settle

    sys.path.insert(0, "tests")
    from test_lifecycle import _feed

    from zcli_vsphere import lifecycle
    from zcli_vsphere.inventory import rows_for, vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.releases import ReleaseScreen

    lifecycle.forget()
    for product in ("esxi", "vcenter"):
        lifecycle.save(product, _feed(product).releases)

    async def open_pane(row):
        app = ZcliApp(shaped(host_behind=True))
        async with app.run_test(size=(110, 40)) as pilot:
            screen = ReleaseScreen(row)
            app.push_screen(screen)
            await settle(pilot)
            body = screen._body().plain
            # And the detail follows the cursor rather than being the first release's
            # fields forever.
            first = screen.selected.build
            await pilot.press("down")
            await settle(pilot)
            return body, screen._body().plain, first, screen.selected.build, screen

    session = shaped(host_behind=True)
    for tag in ("h", "vc"):
        row = (next(r for r in rows_for(session, "h") if "esxi11" in r["name"])
               if tag == "h" else vcenter_row(session))
        body, after, first, second, screen = asyncio.run(open_pane(row))

        assert len(screen.releases) > 1, f"no releases listed for {tag}"
        assert screen.running_build, f"the pane does not know what {tag} is running"
        # Every release is on the running build's own line — a 9.0 release in a 8.0 list
        # is the mistake `line_of` exists to prevent.
        lines = {release.line for release in screen.releases}
        assert len(lines) == 1, f"{tag} mixed release lines: {lines}"
        # Newest first, and the running build named among them.
        builds = [r.build for r in screen.releases]
        assert builds == sorted(builds, reverse=True), f"{tag} is not newest first"
        assert screen.running_build in builds, f"{tag} does not show its own build"
        assert "●" in body, f"the running build is not marked on {tag}"
        assert first != second and after != body, "the fields did not follow the cursor"


def test_the_services_pane_reports_a_refusal_as_one_line():
    """The surface the fault was reported on, end to end.

    A limited account stopping TSM-SSH is denied, correctly — and what reached the pane
    was `stop TSM-SSH failed: (vim.fault.NoPermission) {` followed by ten lines of wire
    structure, in a one-line result bar.
    """
    import asyncio

    from pyVmomi import vim
    from textual.widgets import Static

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.services import ServiceScreen

    denied = vim.fault.NoPermission()
    denied.msg = "Permission to perform this operation was denied."
    denied.privilegeId = "Host.Config.Settings"

    def refuse(_host, _key):
        raise denied

    async def run() -> str:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 30)) as pilot:
            # The fixture's host rows carry no managed object, and `_execute` reaches for
            # one before it calls the operation — without this the test measures a
            # KeyError rather than the refusal it is about.
            row = {**rows_for(app.session, "h")[0], "obj": object()}
            screen = ServiceScreen(row)
            # The reload that follows every operation is stubbed out: the fixture's host
            # rows carry no managed object, so it fails and overwrites the message under
            # test. What is being checked is what the operation said, not what the reload
            # said afterwards.
            screen._fetch = lambda: None
            app.push_screen(screen)
            await settle(pilot)
            screen._execute("stop", "TSM-SSH", refuse)
            await settle(pilot)
            painted = app.screen.query_one("#result", Static).render()
            return painted.plain if hasattr(painted, "plain") else str(painted)

    shown = asyncio.run(run())

    assert "TSM-SSH" in shown, f"the pane did not report the failure at all: {shown!r}"
    assert "vim.fault" not in shown and "dynamicType" not in shown
    assert "\n" not in shown.strip(), "a one-line result bar got more than one line"
    assert "Host.Config.Settings" in shown, "the missing privilege is the actionable part"


def test_no_screen_or_widget_shadows_a_textual_internal():
    """The migration wizard defined `_render()` to draw its current phase.

    `Widget._render` is Textual's own — the internal that turns a widget into its visual.
    Overriding it returned None, and the whole screen failed to draw with
    `'NoneType' object has no attribute 'render_strips'`, which names nothing in this
    codebase and points at no line of it. It took a bisect down to the screen itself to
    find, and the name had looked like the obvious one to pick.

    The app already carries the same lesson about `action_back`. This is the general form:
    anything defined here that a Textual base class already defines, and that we are not
    deliberately extending, is a collision waiting for its own hour of debugging.
    """

    from textual.screen import Screen
    from textual.widget import Widget

    # Framework *internals* only: single-underscore names on Widget or Screen. The public
    # surface — `compose`, `render`, `on_*`, `action_*`, `__init__` — is meant to be
    # overridden and this app does so everywhere, correctly. What cannot be overridden is
    # the machinery those are called by, and that is exactly what a plausible-looking
    # private helper collides with.
    framework = {name for base in (Widget, Screen)
                 for name, value in vars(base).items()
                 if name.startswith("_") and not name.startswith("__")
                 and (callable(value) or isinstance(value, property))}
    assert "_render" in framework, "the method that started this is no longer internal"

    clashes = []
    for module in _tui_modules():
        for name, obj in vars(module).items():
            if not (isinstance(obj, type) and issubclass(obj, Widget)):
                continue
            if obj.__module__ != module.__name__:
                continue  # imported, not defined here
            for attribute in vars(obj):
                if attribute in framework:
                    clashes.append(f"{module.__name__}.{name}.{attribute}")

    assert not clashes, (
        "these shadow a Textual method or property, which fails at render time rather "
        f"than at import: {sorted(clashes)}")


def test_the_tasks_view_draws_the_columns_the_settings_choose():
    """Asked for: choose which fields the Tasks view shows, and remember it.

    The columns are descriptors rather than a header tuple beside a row builder, because
    two lists that have to agree by position is how a column ends up under the wrong
    heading.
    """
    import asyncio

    from textual.widgets import DataTable

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def headers(chosen):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(pilot)
            if chosen is not None:
                app.settings = app.settings.model_copy(update={"task_columns": chosen})
            await pilot.press("5")
            await settle(pilot)
            table = app.screen.query_one("#tasks", DataTable)
            return [str(column.label) for column in table.columns.values()]

    # The default carries the two that were asked for.
    default = asyncio.run(headers(None))
    assert "ENDED" in default and "DURATION" in default, default
    assert default.index("STARTED") < default.index("ENDED"), "ENDED before STARTED"

    # And the setting narrows it.
    narrow = asyncio.run(headers(["task", "state", "duration"]))
    assert narrow == ["", "TASK", "STATE", "DURATION"], narrow

    # Order comes from the view, never from the stored list: a config written by hand
    # must not be able to put ENDED before STARTED.
    reversed_config = asyncio.run(headers(["duration", "started", "task"]))
    assert reversed_config == ["", "TASK", "STARTED", "DURATION"], reversed_config

    # Never nothing. An empty table is indistinguishable from a broken one, and a config
    # with every column off is one somebody arrives at by accident.
    empty = asyncio.run(headers([]))
    assert len(empty) > 1, empty


def test_the_settings_pane_has_a_tab_per_section():
    """Asked for: tabs at the top, because this list grows with every view that gains a
    setting and a pane you scroll past three groups to reach the fourth hides itself."""
    import asyncio

    from textual.widgets import Static

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.settings import OPTIONS, tab_of, tabs

    # Derived from the settings themselves, so adding one cannot leave it in no tab.
    assert tabs() == ["APPEARANCE", "INPUT", "EXPLORER", "DATA", "TASKS"], tabs()
    assert all(tab_of(option) in tabs() for option in OPTIONS)
    # `TASKS · columns` is a heading inside the TASKS tab, not a tab of its own.
    assert tab_of(next(o for o in OPTIONS if o.attr == "task_columns")) == "TASKS"

    async def walk():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            await pilot.press("f10")
            await settle(pilot)
            screen = app.screen
            seen = [screen.tab]
            shown = [screen.query_one("#settings-text", Static).render().plain]
            for _ in range(len(tabs()) - 1):
                await pilot.press("tab")
                await settle(pilot)
                seen.append(screen.tab)
                shown.append(screen.query_one("#settings-text", Static).render().plain)
            return seen, shown

    seen, shown = asyncio.run(walk())

    assert seen == tabs(), f"Tab did not walk the sections: {seen}"

    # Tab walks the sections, as it walks the views on the bar behind this pane, and it
    # needs `priority` because a scroll container binds keys for its own scrolling. The
    # arrows are not here any more: a control drawn as `‹ 200 ›` asks for the keys that
    # point the same way, and they cannot both step a value and change the section.
    from zcli_vsphere.tui.settings import SettingsScreen

    walkers = {b.key: b for b in SettingsScreen.BINDINGS
               if b.action in ("next_section", "previous_section")}
    assert "tab" in walkers and "shift+tab" in walkers, walkers
    assert walkers["tab"].priority, "the body will eat it"
    assert not any(key.startswith(("left", "right")) for key in walkers), \
        "an arrow still changes the section"
    # And `left` no longer closes the pane either — it would adjust and close at once.
    closing = next(b for b in SettingsScreen.BINDINGS if b.action == "close")
    assert "left" not in closing.key, "left both adjusts and closes"
    # Each tab shows its own settings and nobody else's.
    assert "Nerd Font icons" in shown[0]
    assert "Nerd Font icons" not in shown[-1], "the TASKS tab is showing APPEARANCE"
    assert "Ended" in shown[-1] and "Duration" in shown[-1], shown[-1]


def test_a_pushed_inventory_change_rebuilds_the_tree():
    """Reported: a VM migrated to another vCenter stayed drawn under the source.

    The explorer read the inventory once and drew it. Everything after that was a lie of
    omission — and polling would have cost nine batched queries per environment per tick
    while still missing everything between two of them.

    Driven the way the watcher drives it: hand the screen a change and check it drops the
    right caches and redraws, once.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.watch import Change

    async def push():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            screen = app.screen

            dropped = []
            original = app.session.invalidate
            app.session.invalidate = lambda tag=None: dropped.append(tag)
            builds = []
            # `quiet` is how a rebuild says "the tree is already on screen"; the stub
            # takes it so this test fails on the rebuild not happening rather than on the
            # signature it happens with.
            screen.build = lambda **kw: builds.append(kw)

            # A burst, as a migration emits: several updates in quick succession. Driven
            # through the app, which is where the watcher lives now — it has to keep
            # running while the reader is on a list or in search, which is exactly when
            # this screen is not mounted.
            for _ in range(4):
                app._inventory_changed(app.session, Change({"vm", "tpl"}, True))
                await pilot.pause()
            # Nothing yet — the rebuild is coalesced.
            during = len(builds)
            # Polled rather than settled: what this waits for is a debounce *timer*, and
            # an app with a timer pending is an app with nothing in flight — which is
            # exactly what `settle` returns on.
            for _ in range(200):
                await pilot.pause()
                if builds:
                    break

            app.session.invalidate = original
            return dropped, during, len(builds)

    dropped, during, after = asyncio.run(push())

    assert set(dropped) == {"vm", "tpl"}, f"the wrong caches were dropped: {dropped}"
    assert during == 0, "it rebuilt on the first update instead of waiting for the burst"
    assert after == 1, (
        f"a burst of four updates caused {after} rebuilds — the tree would redraw four "
        "times and move the cursor under the reader's hands")


def test_watchers_are_stopped_when_the_app_puts_them_down():
    """A watcher left running holds a thread on a socket, and a lens change makes a new one
    every time — so the leak is not one thread, it is one per lens change for the life of
    the app.

    The inventory watchers are the app's now, because they have to keep running while the
    reader is on a list or in search — the explorer used to own them and stop them on the
    way out, which is why every view but the tree was a photograph. So the leak this
    guards against moved with them: the app starts one per session, at most one, and puts
    them all down together.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    stopped = []

    class _Watcher:
        _stopped = False

        def stop(self):
            stopped.append(1)

    async def leave():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            # The tree's own task watchers still stop with the screen.
            screen = app.screen
            screen._task_watchers = [_Watcher()]
            screen.on_unmount()

            app._watchers = [_Watcher(), _Watcher()]
            app._watching = {id(app.session)}
            app.stop_watching_inventory()
            return app._watchers, app._watching, screen._task_watchers

    remaining, watching, tasks = asyncio.run(leave())

    assert len(stopped) == 3, "the watchers were not stopped"
    assert remaining == [] and not watching, "the app still holds watchers it stopped"
    assert tasks == [], "the tree still holds task watchers it stopped"


def test_quitting_puts_the_watchers_down_without_being_asked():
    """Reported: "I seem to be struggling to quit the TUI" — the window closed, the process
    did not, and `^C` landed in `threading._shutdown` joining a pool thread.

    The test above proves the teardown works. Nothing called it. `@work(thread=True)` runs
    on asyncio's default executor, whose threads are not daemons, so Python joins them at
    exit — and the watcher thread was blocked in `WaitForUpdatesEx` with a loop that waits
    again when the wait times out. Not a hang of sixty seconds: a hang for as long as the
    vCenter kept answering.

    So this drives the lifecycle rather than the method: run the app, quit it the way the
    footer says to, and the watchers are down without anybody in the test stopping them.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    stopped = []

    class _Watcher:
        _stopped = False

        def stop(self):
            self._stopped = True
            stopped.append(1)

    async def quit_it():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            app._watchers = [_Watcher(), _Watcher()]
            app._watching = {id(app.session)}
            app.exit()
            await settle(pilot)
        return app._watchers

    remaining = asyncio.run(quit_it())

    assert len(stopped) == 2, (
        "quitting left the inventory watchers running — the process outlives the window")
    assert remaining == [], "the app still holds watchers it stopped"


def test_a_watching_thread_cannot_outlive_the_app():
    """And the loop itself checks, so a watcher nothing stopped still ends.

    Belt and braces on purpose: the bug was a teardown that existed and was never reached,
    so the loop no longer relies on being told. `is_running` goes false as the app shuts
    down, which bounds the thread at one wait even if the stop is missed again.
    """
    import inspect

    from zcli_vsphere.tui.app import ZcliApp

    source = inspect.getsource(ZcliApp._follow_inventory)
    assert "self.is_running" in source, (
        "the watching loop's only way out is a flag somebody else has to set")


def test_every_popup_uses_the_same_skeleton_and_none_fills_the_screen():
    """Reported: the panes need consistent padding, and a popup should not take the whole
    terminal — the migration wizard filled a 200-column screen.

    The skeleton existed and several panes fought it. The confirm drew a round amber
    border with the action in the border title; the prompt drew a darker title bar and a
    `border-top` on its footer that no other pane has; the settings pane re-declared the
    border, background and padding and was the one popup in the app with a different
    outline. Help, copy and the palette each set `padding: 0` over the skeleton's spacing.

    Measured on the composed screens rather than read out of the stylesheet, because what
    matters is what an operator sees.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def measure():
        from tests.panes import missing_factories, openable

        # Every pane in the package, built from the shared registry rather than from a
        # list kept here. The list is what let the NIC pane ship untested by this guard:
        # three separate files each had their own copy and one of them was forgotten.
        assert not missing_factories(), (
            "these panes have no test factory: " + ", ".join(missing_factories()))

        app = ZcliApp(DemoSession())
        # Deliberately wide: the fault being tested only shows on a terminal big enough
        # for a pane to be greedy on.
        async with app.run_test(size=(200, 44)) as pilot:
            await settle(pilot)
            panes = openable(app)
            out = {}
            for name, screen in panes.items():
                app.push_screen(screen)
                await settle(pilot)
                modal = next((w for w in screen.query("*") if "pane-modal" in w.classes), None)
                if modal is None:
                    out[name] = None
                else:
                    def padding(kind, pane=screen):
                        found = next((w for w in pane.query("*") if kind in w.classes), None)
                        return tuple(found.styles.padding) if found is not None else None

                    def background(kind, pane=screen):
                        found = next((w for w in pane.query("*") if kind in w.classes), None)
                        return str(found.styles.background) if found is not None else None

                    hints = next((w for w in screen.query("*")
                                  if "pane-hints" in w.classes), None)
                    bottom = modal.region.y + modal.region.height
                    out[name] = {
                        "width": modal.size.width,
                        "height": modal.region.height,
                        "footer_gap": (bottom - (hints.region.y + hints.region.height)
                                       if hints is not None else 1),
                        "title": padding("pane-title"),
                        "body": padding("pane-body"),
                        "hints": padding("pane-hints"),
                        # The pane's own padding, and the three backgrounds. Both are how
                        # two panes drifted while every measurement above still agreed:
                        # `#help` painted its title bar in `$zc-bar` where every other pane
                        # uses `$zc-raised`, and `#computepick` and `#picker` set
                        # `padding: 0 1` on the pane itself — which insets the title bar
                        # and the footer so they stop reaching the border, and those two
                        # widgets exist to span the pane.
                        "pane_padding": tuple(modal.styles.padding),
                        "title_bg": background("pane-title"),
                        "body_bg": background("pane-body"),
                        "hints_bg": background("pane-hints"),
                    }
                app.pop_screen()
                await settle(pilot)
            return out

    measured = asyncio.run(measure())

    off_skeleton = [name for name, got in measured.items() if got is None]
    assert not off_skeleton, f"these popups are not built from the skeleton: {off_skeleton}"

    # None of them takes the terminal. 200 columns is the test; the ceiling is well under.
    # Two exceptions, each asked for and each reasoned, named here rather than left as a
    # number that quietly drifted upwards:
    #
    # * the events pane is the only one holding prose rather than fields, and the whole
    #   reason to open it is the long message — a ceiling right for a form is wrong for a
    #   paragraph;
    # * the palette is not a popup *over* what you are reading, it is what you are
    #   reading. It lists inventory paths, as long as somebody's folder structure, and at
    #   96 columns it truncated the one column worth looking at while leaving half a wide
    #   terminal empty. Asked for explicitly: 85% of the screen.
    prose = {"detail.EventScreen", "app.PaletteScreen"}
    greedy = {name: got["width"] for name, got in measured.items()
              if got["width"] > 130 and name not in prose}
    assert not greedy, f"popups that filled a 200-column terminal: {greedy}"
    assert measured["detail.EventScreen"]["width"] > 130, (
        "the events pane is meant to be the wide one and is not")

    # The footer sits on the bottom border, in every pane. A pane that fixes its height
    # has to give its body the slack or the shortcut bar floats under the last line of
    # content with dead space beneath it — which is what the wizard did the moment it
    # stopped resizing itself per phase.
    floating = {name: got["footer_gap"] for name, got in measured.items()
                if got["footer_gap"] > 1}
    assert not floating, (
        f"these footers float above the bottom border: {floating}")

    # And a pane with no fixed height still shrinks to its content: a confirmation is four
    # lines, not a third of the screen. Putting `1fr` in the skeleton instead of on the
    # fixed-height panes made every one of these fill the terminal.
    for name in ("detail.ConfirmActionScreen", "detail.PromptScreen",
                 "detail.CopyScreen"):
        assert measured[name]["height"] < 20, (
            f"{name} grew to {measured[name]['height']} rows — it should fit its content")

    # And every part is spaced the same way in every pane. One reference, so this says
    # "they agree" rather than restating the stylesheet.
    reference = measured["help.HelpScreen"]
    for name, got in measured.items():
        for part in ("title", "body", "hints"):
            assert got[part] == reference[part], (
                f"{name}'s {part} padding {got[part]} differs from help's {reference[part]}")
        assert got["body"][0] >= 1 and got["body"][3] >= 2, (
            f"{name}'s body has no breathing room: {got['body']}")
        assert got["pane_padding"] == (0, 0, 0, 0), (
            f"{name} pads the pane itself ({got['pane_padding']}), which insets its title "
            "bar and footer away from the border — the air belongs to .pane-body")

    # And they are the same colour. A confirmation is the one deliberate exception: its
    # title bar is amber because the pane exists to make somebody stop, and that is a
    # decision rather than drift — so it is named here instead of being allowed by a
    # comparison loose enough to let the next one through.
    amber_titles = {"detail.ConfirmActionScreen", "envs.ConfirmScreen"}
    for name, got in measured.items():
        assert got["body_bg"] == reference["body_bg"], (
            f"{name}'s body is {got['body_bg']}, not {reference['body_bg']}")
        assert got["hints_bg"] == reference["hints_bg"], (
            f"{name}'s footer is {got['hints_bg']}, not {reference['hints_bg']}")
        if name in amber_titles:
            assert got["title_bg"] != reference["title_bg"], (
                f"{name} is meant to be marked out by its title bar and no longer is")
        else:
            assert got["title_bg"] == reference["title_bg"], (
                f"{name}'s title bar is {got['title_bg']}, not {reference['title_bg']}")


def test_a_pane_header_and_footer_fill_the_pane():
    """Reported: the title and footer backgrounds only appeared behind their text.

    A plain `Static` renders exactly the text it is given, so the coloured bar stopped
    where its words did — a stub of colour at the top left of an otherwise plain box, and
    the same at the bottom. Padded by the widget, because a caller does not know how wide
    the pane will be: it sizes itself to its content and the terminal it is drawn in.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.settings import SettingsScreen
    from zcli_vsphere.tui.widgets import PaneBar

    async def measure():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(140, 34)) as pilot:
            await settle(pilot)
            screen = SettingsScreen()
            app.push_screen(screen)
            await settle(pilot)
            out = []
            for bar in screen.query(PaneBar):
                drawn = sum(len(segment.text) for segment in bar.render_line(0))
                room = bar.size.width - bar.styles.padding.left - bar.styles.padding.right
                out.append((str(bar.id), drawn, room))
            return out

    bars = asyncio.run(measure())

    assert bars, "the pane has no PaneBar — its header is a plain Static again"
    for name, drawn, room in bars:
        assert drawn == room, (
            f"{name} paints {drawn} of {room} cells — the bar stops where its text does")


def test_the_wizard_breathes_between_its_header_and_its_footer():
    """Reported: the title and the phase row were stacked together, and the result line ran
    straight into the shortcut bar.

    Measured as gaps in the composed screen rather than as CSS: a margin on the wrong side
    moves the crowding rather than removing it, which is what the first attempt did.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.xvmotion import XvMotionWizard

    async def regions():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 34)) as pilot:
            await settle(pilot)
            row = {**rows_for(app.session, "vm")[0], "obj": None}
            screen = XvMotionWizard(app.session, row)
            app.push_screen(screen)
            await settle(pilot)
            screen._say("still needed: a destination environment")
            await settle(pilot)
            return {name: screen.query_one(f"#xvm-{name}").region
                    for name in ("title", "phases", "result", "hints")}

    at = asyncio.run(regions())

    title_gap = at["phases"].y - (at["title"].y + at["title"].height)
    assert title_gap >= 1, (
        "the title and the phase row are stacked together — they read as one block")

    footer_gap = at["hints"].y - (at["result"].y + at["result"].height)
    assert footer_gap >= 1, (
        "the result line runs into the shortcut bar")


def test_a_confirmation_asks_once():
    """Reported from the migration's final popup: a yes/no in the content and another in
    the footer.

    The in-content pair was written before this pane had a footer. Once it got one — when
    every popup was put on the shared skeleton — the same two keys were on screen twice,
    three lines apart, which reads as two questions rather than one asked clearly.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import ConfirmActionScreen

    async def read():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 30)) as pilot:
            await settle(pilot)
            screen = ConfirmActionScreen("destroy zbox-01", "this cannot be undone",
                                         [("disks", "3 · 120 GB")])
            app.push_screen(screen)
            await settle(pilot)
            body = screen.query_one("#confirm-body").query_one("Static").render().plain
            hints = next(w for w in screen.query("*")
                         if "pane-hints" in w.classes).render().plain
            return body, hints

    body, hints = asyncio.run(read())

    # The question and its consequences, and nothing about keys.
    assert "this cannot be undone" in body and "disks" in body
    for key in (" y ", " yes", " n ", " no"):
        assert key not in body, f"{key!r} is still in the content: {body!r}"

    # The keys are in the footer, where this app keeps them.
    assert "yes" in hints and "no" in hints


def test_ctrl_y_copies_the_object_as_json_in_the_shape_the_cli_prints():
    """Asked for after `--json` on the CLI: the same thing out of the TUI.

    Driven rather than called, and compared against `render.json_row` — the CLI's own
    contract — rather than against a shape written out here. A pane that built its own
    dictionary would look right today and drift the first time a column changed, and the
    only reason to copy JSON out of a TUI is to paste it where that shape is expected.
    """
    import asyncio
    import json

    from tests.pilot import settle
    from zcli_vsphere import render
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.objects import TYPES
    from zcli_vsphere.tui.app import ZcliApp

    async def copied():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            await pilot.press("ctrl+y")
            await settle(pilot)
            pane = type(app.screen).__name__
            # The object the pane is actually about, taken from the pane rather than
            # guessed at here: the explorer opens on its root, and a test that assumed a
            # VM would compare the right JSON against the wrong object.
            row = getattr(app.screen, "row", None)
            await pilot.press("J")
            await settle(pilot)
            return pane, app.clipboard, row

    pane, clipboard, row = asyncio.run(copied())

    assert pane == "CopyScreen", f"ctrl+y did not open the copy pane, got {pane}"
    assert row, "the pane was not told which object it is copying"
    got = json.loads(clipboard)
    assert got == render.json_row(TYPES[row["tag"]], row), (
        "the pane invented its own JSON instead of using the CLI's")
    assert got["name"] == row["name"], "it copied a different object than the one selected"
    for key in ("name", "type", "moref", "path"):
        assert key in got, f"{key} missing from the copied object: {sorted(got)}"


def test_the_json_key_leaves_the_per_value_keys_alone():
    """`J` is the whole object; the digits stay one value each. They sit in one pane, so
    the failure worth preventing is `J` swallowing a key that copies a single field —
    which is what binding lowercase `j` would have done, since `j` means "down" in every
    list in this app."""
    import asyncio
    import json

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import CopyScreen, DetailScreen

    async def copy(key):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            row = rows_for(app.session, "vm")[0]
            items = DetailScreen(row)._copyables()
            app.push_screen(CopyScreen(row["name"], items, row=row))
            await settle(pilot)
            await pilot.press(key)
            await settle(pilot)
            return app.clipboard, items

    first, items = asyncio.run(copy("1"))
    assert first == items[0][1], f"the first key stopped copying its own value: {first!r}"

    payload, _items = asyncio.run(copy("J"))
    assert json.loads(payload)["name"], "J copied nothing usable"


def test_the_copy_pane_offers_json_even_where_there_is_no_inventory_row():
    """The console links are values without an object behind them. `J` has to mean the
    same thing there — everything in this pane, as JSON — or it is a key that works on
    some screens and not others, which is the drift the keymap rules exist to stop."""
    import json

    from zcli_vsphere.tui.detail import CopyScreen

    pane = CopyScreen("console · zbox-01", [("vmrc url", "vmrc://y/b"),
                                            ("vsphere client url", "https://x/a")])

    assert json.loads(pane.as_json()) == {"vmrc url": "vmrc://y/b",
                                          "vsphere client url": "https://x/a"}


def test_every_skeleton_bar_fills_the_width_of_its_pane():
    """Reported three times, and the third one got past this test.

    A title or footer built from a plain `Static` paints its background only as far as its
    text, so the bar stops mid-pane and the popup looks unfinished — which is precisely
    what `PaneBar` exists to prevent by padding to the widget width. The first fix
    converted the panes that were complained about. Twenty-two of thirty-five bars were
    still plain `Static`, including the actions pane, which is why this is a test and not a
    second round of conversions: the skeleton has to be enforced, not remembered.

    There are two ways to stop short, though, and this only asked about one. A bar pads its
    text to *its own* width — so a bar narrower than the pane fills itself and passes. That
    is what `zcli_actions_modal` did: `#actions` is auto-width, sized to the actions in it,
    and its title and hints were given `width: auto` to match, on the theory that a
    percentage inside an auto parent has nothing to resolve against. Each bar then sized to
    its own text: a 34-cell title and a 32-cell footer in a 60-cell pane, stopping at
    different columns. So the bar is measured against the pane as well as against itself.
    """
    import asyncio

    from textual.widgets import Static

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for, vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.widgets import PaneBar

    async def audit():
        from zcli_vsphere.tui import actions as action_table
        from zcli_vsphere.tui.deploy import DeployForm
        from zcli_vsphere.tui.detail import (
            ActionScreen,
            ChildPicker,
            ConfirmActionScreen,
            CopyScreen,
            EventScreen,
            PromptScreen,
        )
        from zcli_vsphere.tui.help import HelpScreen
        from zcli_vsphere.tui.logs import LogScreen
        from zcli_vsphere.tui.settings import SettingsScreen
        from zcli_vsphere.tui.templates import TemplateScreen
        from zcli_vsphere.tui.xvmotion import XvMotionWizard

        app = ZcliApp(DemoSession())
        wrong = []
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(pilot)
            row = rows_for(app.session, "vm")[0]
            panes = {
                "help": HelpScreen(),
                "settings": SettingsScreen(),
                "logs": LogScreen(),
                "templates": TemplateScreen(),
                "confirm": ConfirmActionScreen("do the thing", "it cannot be undone"),
                "prompt": PromptScreen("how many?"),
                "copy": CopyScreen("x", [("a", "b")], row=row),
                "picker": ChildPicker("x", [("vm", [row])]),
                "events": EventScreen(app.session, vcenter_row(app.session)),
                "actions": ActionScreen(row, list(action_table.ACTIONS["vm"])),
                "xvmotion": XvMotionWizard(app.session, {**row, "obj": None}),
                # The one pane where the footer is the only way to submit, and the one it
                # went missing from: it declared its own box and let the body grow until
                # the shortcut bar was pushed off the bottom.
                "deploy": DeployForm(app.session, {**row, "tag": "tpl", "obj": None}),
            }
            for name, screen in panes.items():
                app.push_screen(screen)
                await settle(pilot)
                for widget in screen.query("*"):
                    classes = widget.classes
                    if not ({"pane-title", "pane-hints"} & set(classes)):
                        continue
                    if isinstance(widget, PaneBar):
                        # One: the text reaches the bar's own inner edge.
                        rendered = widget.render()
                        room = widget.size.width - sum(widget.styles.padding[1::2])
                        if rendered.cell_len < room:
                            wrong.append(f"{name}: {widget.id} stops {room} short")
                        # Two: the bar reaches the pane's. `size` is the content box and
                        # `outer_size` includes the bar's own padding, so it is the outer
                        # box that has to cover the pane's inner width. `>=` rather than
                        # `==`: `#computepick-title` carries `margin: 0 -1` deliberately,
                        # to paint under the border.
                        pane = widget.parent
                        if widget.outer_size.width < pane.size.width:
                            wrong.append(
                                f"{name}: {widget.id} is {widget.outer_size.width} wide "
                                f"in a {pane.size.width}-wide pane")
                    elif isinstance(widget, Static):
                        wrong.append(f"{name}: {widget.id or type(widget).__name__} "
                                     "is a plain Static")
                app.pop_screen()
                await settle(pilot)
        return wrong

    wrong = asyncio.run(audit())
    assert not wrong, f"skeleton bars that do not fill their pane: {wrong}"


def test_the_inspector_opens_from_the_actions_pane_on_every_type():
    """Asked for: an object inspector reachable from `x` on any moref. "Any" is the part
    worth testing — datastores, networks and clusters have no operations of their own, so
    their actions pane was empty and the inspector is the reason it opens at all."""
    from zcli_vsphere.tui import actions as action_table

    for tag in ("vm", "h", "ds", "pg", "cl", "f", "rp", "tpl", "va"):
        offered = action_table.for_row({"tag": tag})
        assert any(a.opens == "inspector" for a in offered), f"{tag} cannot be inspected"


def _inspectable():
    """A real managed object and a vCenter that answers for it, without a vCenter.

    Built from pyVmomi's own types rather than the demo fixture, whose rows carry no
    managed object at all — and the object is the entire subject of this pane. The stub
    answers exactly as a property collector does, refusals included, and counts its calls
    so a test can prove what did and did not go back to the network.
    """
    from types import SimpleNamespace as N

    from pyVmomi import vim

    obj = vim.VirtualMachine("vm-1")
    config = vim.vm.ConfigInfo(name="zbox-01", guestFullName="Linux", uuid="u-1",
                               hardware=vim.vm.VirtualHardware(numCPU=4, memoryMB=8192))
    answers = {"name": "zbox-01", "config": config,
               "parent": vim.Folder("group-v1"),
               "overallStatus": vim.ManagedEntity.Status.green}

    class Collector:
        calls = 0

        def RetrievePropertiesEx(self, _specs, _options):  # noqa: N802 - vSphere's name
            Collector.calls += 1
            return N(
                objects=[N(
                    obj=obj,
                    propSet=[N(name=k, val=v) for k, v in answers.items()],
                    missingSet=[N(path="capability",
                                  fault=N(fault=vim.fault.NoPermission()))],
                )],
                token=None,
            )

    return obj, N(content=N(propertyCollector=Collector())), Collector


def _snapshot(screen) -> dict:
    """What the pane looks like, as plain data.

    Read inside the running app and handed back out: a screen is unmounted the moment the
    pilot context closes, and querying it afterwards raises rather than telling you what
    was on it.
    """
    body = screen.query_one("#inspect-body")
    return {
        "paths": [r.path for r in screen.rows],
        "depth": {r.path: r.depth for r in screen.rows},
        "openable": {r.path: r.openable for r in screen.rows},
        "refused": {r.path: r.node.refused for r in screen.rows},
        "preview": {r.path: r.node.preview() for r in screen.rows},
        "cursor": screen.cursor,
        "cursor_path": screen.rows[screen.cursor].path if screen.rows else None,
        "title": screen._title(),
        "roots": len(screen._root_nodes()),
        "scroll_top": body.scroll_offset.y,
        "view_height": body.size.height,
    }


def _drive_inspector(session, row, *, select=None, keys=()):
    """Open the pane, put the cursor on `select`, press `keys`, snapshot what is left."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.inspector import InspectorScreen

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(140, 24)) as pilot:
            await settle(pilot)
            screen = InspectorScreen(session, row)
            app.push_screen(screen)
            await settle(pilot)
            before = _snapshot(screen)

            if select is not None:
                # Walked to with the arrow keys rather than assigned, so the cursor gets
                # there the way an operator's does.
                steps = before["paths"].index(select)
                for _ in range(steps):
                    await pilot.press("down")
                    await pilot.pause()
            for key in keys:
                await pilot.press(key)
                await settle(pilot)
            return before, _snapshot(screen)

    return asyncio.run(drive())


def test_the_inspector_is_a_tree_that_expands_in_place():
    """Reported: the first version pushed a list per level, so opening something lost
    sight of everything beside it. A property opens in place, indented, and the rows above
    it stay where they were."""
    obj, session, collector = _inspectable()
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
           "obj": obj}

    before, after = _drive_inspector(session, row, select="config", keys=("right",))
    reads = collector.calls

    assert before["paths"] == [p for p in after["paths"] if "." not in p], (
        "expanding a branch disturbed the rows beside it")
    assert "config.hardware" in after["paths"], after["paths"]
    assert after["depth"]["config.hardware"] == 1
    assert collector.calls == reads, "expanding a value in hand went back to the vCenter"


def test_enter_re_roots_the_tree_where_right_expands_it():
    """Asked for after living with it: a whole VM opened at once is more than a terminal
    holds, and a branch four levels down indents itself off the side. `→` expands in
    place, `Enter` re-roots on the selection so its subtree starts at the left margin —
    two different answers to "open", and the pane must not confuse them."""
    obj, session, _collector = _inspectable()
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/x", "tag": "vm", "obj": obj}

    _b, expanded = _drive_inspector(session, row, select="config", keys=("right",))
    _b, zoomed = _drive_inspector(session, row, select="config", keys=("enter",))

    # Expanding keeps the siblings; re-rooting shows the subtree alone, un-indented.
    assert "capability" in expanded["paths"], "→ dropped the rows beside the one it opened"
    assert "capability" not in zoomed["paths"], "⏎ left the rest of the object on screen"
    assert zoomed["paths"] and all(p.startswith("config.") for p in zoomed["paths"]), (
        zoomed["paths"])
    assert set(zoomed["depth"].values()) == {0}, "the focused subtree is still indented"


def test_left_walks_back_out_of_a_focused_subtree():
    """The way back. Re-rooting drops everything above out of view, so `←` has to return
    to it — and to the row it was entered from, which is where the eye already is."""
    obj, session, _collector = _inspectable()
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/x", "tag": "vm", "obj": obj}

    before, after = _drive_inspector(session, row, select="config",
                                     keys=("enter", "left"))

    assert after["paths"] == before["paths"], "← did not come back out"
    assert after["cursor_path"] == "config", (
        f"← came out somewhere else: {after['cursor_path']}")


def test_the_pane_scrolls_to_keep_the_cursor_visible():
    """Reported: walking down a long object left the cursor below the fold with the pane
    sitting still, so the mouse wheel was the only way to catch up."""
    obj, session, _collector = _inspectable()
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/x", "tag": "vm", "obj": obj}

    # Far enough down that a 24-row terminal cannot show the top and the cursor at once.
    _before, after = _drive_inspector(session, row, keys=("down",) * 28)

    assert after["cursor"] > after["view_height"], "the walk did not leave the first screen"
    top, height = after["scroll_top"], after["view_height"]
    assert top <= after["cursor"] < top + height, (
        f"cursor at {after['cursor']} is outside the visible rows {top}..{top + height}")


def test_opening_a_managed_object_reads_it_and_grafts_it_in():
    """Asked for: a `parent` or a child should open where it stands. It is the one thing
    that costs a round trip — a managed object's properties are one call each by attribute
    access — so it is read in a batch, exactly like the object the pane opened on."""
    obj, session, collector = _inspectable()
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/x", "tag": "vm", "obj": obj}

    reads_before = collector.calls
    before, after = _drive_inspector(session, row, select="parent", keys=("enter",))

    assert before["openable"]["parent"], "a managed object was not openable"
    assert any(p.startswith("parent.") for p in after["paths"]), after["paths"]
    assert collector.calls > reads_before + 1, "it grafted in children without reading them"


def test_the_title_carries_the_moref():
    """Asked for: the moref at the top. It is the identifier every API call and every
    script uses, and an inspector that made you go and find it elsewhere would be missing
    the point of itself."""
    obj, session, _collector = _inspectable()
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/x", "tag": "vm", "obj": obj}

    before, _after = _drive_inspector(session, row)

    assert "vm-1" in before["title"], before["title"]
    assert "zbox-01" in before["title"]


def test_the_inspector_marks_the_property_vcenter_would_not_give():
    """The distinction the pane exists for: `capability` comes back in the collector's
    missingSet rather than its propSet, which is what a restricted account produces on
    a restricted vCenter. A refused property is not an empty one."""
    obj, session, _collector = _inspectable()
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/x", "tag": "vm", "obj": obj}

    before, _after = _drive_inspector(session, row)

    assert before["refused"]["capability"] == "vim.fault.NoPermission"
    assert before["preview"]["capability"] != before["preview"]["snapshot"], (
        "a refused property and an unset one look the same on screen")
    assert not before["openable"]["capability"], (
        "it offered to open a property it cannot read")


def test_a_managed_object_is_a_leaf_in_the_value_tree():
    """A VM's `datastore` holds real managed objects. Opening one by attribute access is a
    round trip per property — the pane would pause for seconds and look broken. Inspecting
    one is a new inspection, batched like the first."""
    from zcli_vsphere import inspection

    obj, _session, _collector = _inspectable()

    assert inspection.children(obj) == [], "the inspector would walk into a managed object"
    assert ":" in inspection.preview(obj), "a managed object should show its moref"


def test_enter_on_a_managed_object_focuses_it_once_the_read_lands():
    """A managed object cannot be opened until it has been read, and the read is a thread.
    The intent has to survive it: pressing Enter and getting an expansion instead is the
    kind of near-miss nobody reports and everybody notices."""
    obj, session, _collector = _inspectable()
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/x", "tag": "vm", "obj": obj}

    _before, after = _drive_inspector(session, row, select="parent", keys=("enter",))

    assert after["paths"], "nothing came back from the read"
    assert all(p.startswith("parent.") for p in after["paths"]), (
        f"Enter expanded the managed object instead of focusing it: {after['paths'][:4]}")
    assert set(after["depth"].values()) == {0}


def test_the_inspector_opens_on_the_vcenter_at_the_top_of_the_tree():
    """Reported: it would not open on the top node. The vCenter's row carries no managed
    object because vSphere has none for it — the pane resolves to the `ServiceInstance`,
    whose `content` is the entry point to every manager in the system."""
    from types import SimpleNamespace as N

    from pyVmomi import vim

    si = vim.ServiceInstance("ServiceInstance")

    class Collector:
        def RetrievePropertiesEx(self, _specs, _options):  # noqa: N802 - vSphere's name
            return N(objects=[N(obj=si, propSet=[], missingSet=[])], token=None)

    session = N(si=si, content=N(propertyCollector=Collector()))
    row = {"name": "vcsa.zcli-qa.zpod.io", "moref": "vcenter", "path": "/", "tag": "vc",
           "obj": None}

    before, _after = _drive_inspector(session, row)

    assert "content" in before["paths"], f"the vCenter would not open: {before['paths']}"
    assert "vcenter" in before["title"]


def test_the_inspector_falls_back_to_explaining_when_the_host_cannot_be_read():
    """A standard vSwitch is inspected through its host (see the next test). Where the host
    cannot be read — the demo fixture has no property collector — the pane explains what a
    standard vSwitch is and where its raw form lives rather than showing a raw fault or the
    bare 'no object on this row' that read as a defect. The CLI's `inspect` says as much.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import inspection, inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.inspector import InspectorScreen

    session = DemoSession()
    vss = inventory.rows_for(session, "vss")[0]
    assert inspection.object_of(session, vss) is None, "the premise is a row with no MOB"

    async def message() -> str:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 30)) as pilot:
            await settle(pilot)
            screen = InspectorScreen(session, vss)
            app.push_screen(screen)
            await settle(pilot)
            text = screen.query_one("#inspect-list").render()
            return getattr(text, "plain", str(text))

    body = asyncio.run(message())
    assert "standard vSwitch" in body, body
    assert "config.network.vswitch" in body, "it has to say where to look instead"
    assert "no object on this row" not in body


def test_the_inspector_opens_a_standard_vswitch_through_its_host(monkeypatch):
    """Asked for: why not just open into `host.config.network.vswitch`? A standard vSwitch
    has no managed object, but its host does and keeps the switch there. Inspecting one now
    inspects the host and lands the cursor on `config.network.vswitch` — the switches — with
    the header naming the host and the path naming what you came to see.
    """
    import asyncio
    from types import SimpleNamespace as N

    from pyVmomi import vim

    from tests.pilot import settle
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.inspector import InspectorScreen

    host = vim.HostSystem("host-12")
    switch = vim.host.VirtualSwitch(name="vSwitch-lab", mtu=1500, numPorts=6400)
    config = vim.host.ConfigInfo(network=vim.host.NetworkInfo(vswitch=[switch]))
    answers = {"name": "esxi11", "config": config}

    class Collector:
        def RetrievePropertiesEx(self, _specs, _options):  # noqa: N802 - vSphere's name
            return N(objects=[N(obj=host, missingSet=[],
                                propSet=[N(name=k, val=v) for k, v in answers.items()])],
                     token=None)

    session = N(content=N(propertyCollector=Collector()))
    host_row = {"tag": "h", "moref": "host-12", "name": "esxi11", "obj": host}
    monkeypatch.setattr(inventory, "rows_for",
                        lambda _s, tag: [host_row] if tag == "h" else [])
    vss = {"tag": "vss", "moref": "vss-host-12-vSwitch-lab", "name": "vSwitch-lab",
           "obj": None, "_host_moref": "host-12"}

    async def opened() -> dict:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 30)) as pilot:
            await settle(pilot)
            screen = InspectorScreen(session, vss)
            app.push_screen(screen)
            await settle(pilot)
            return {"title": screen._title(),
                    "cursor": screen.rows[screen.cursor].path if screen.rows else None,
                    "paths": [r.path for r in screen.rows]}

    seen = asyncio.run(opened())
    assert seen["cursor"] == "config.network.vswitch", seen
    assert "host-12" in seen["title"], "the header names the host it opened through"
    assert "config.network.vswitch" in seen["title"]
    assert any(p.startswith("config.network.vswitch.") for p in seen["paths"]), (
        "the switches themselves are open under it")


def test_the_host_page_lists_every_non_default_setting_under_a_labelled_heading(monkeypatch):
    """Reported: a host's advanced settings capped at a dozen, and the heading did not say
    what the list was. Every setting that differs from the shipped default shows now — not a
    capped handful — under a heading that says as much, muted, beside it.
    """
    import asyncio
    from types import SimpleNamespace as N

    from tests.pilot import settle
    from zcli_vsphere import hostinfo, inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.settings import Setting
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    # Fifteen — more than the old cap of twelve — each moved off its default so `.changed`
    # is true. The rest of a host's configuration is empty here; the settings are the point.
    tunables = [Setting(key=f"UserVars.Tunable{i:02d}", value=str(i + 1), default="0")
                for i in range(15)]
    detail = N(pnics=[], vmknics=[], hbas=[], luns=[], switches=[], settings=tunables)
    monkeypatch.setattr(hostinfo, "gather", lambda _session, _host: detail)

    async def page() -> str:
        session = DemoSession()
        host = inventory.rows_for(session, "h")[0]
        app = ZcliApp(session)
        async with app.run_test(size=(140, 60)) as pilot:
            await settle(pilot)
            app.push_screen(DetailScreen(host))
            await settle(pilot)
            await settle(pilot)
            text = app.screen.query_one("#info").render()
            return getattr(text, "plain", str(text))

    body = asyncio.run(page())
    assert body.count("UserVars.Tunable") == 15, "every changed setting, not a capped dozen"
    assert "ADVANCED SETTINGS" in body
    assert "non default values" in body, "the heading names what the list is"


def test_the_type_rides_with_the_name_rather_than_taking_a_column():
    """Asked for: `rootFolder(Folder)` instead of a middle column of declared types. A
    column of its own is a column's worth of space taken from the values, which are the
    part being read — and on a deep branch it was pushing them off the screen."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.inspector import InspectorScreen

    obj, session, _collector = _inspectable()
    row = {"name": "zbox-01", "moref": "vm-1", "path": "/x", "tag": "vm", "obj": obj}

    async def painted():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 26)) as pilot:
            await settle(pilot)
            screen = InspectorScreen(session, row)
            app.push_screen(screen)
            await settle(pilot)
            return screen._body().plain.splitlines()

    lines = asyncio.run(painted())
    parent = next(line for line in lines if "parent(" in line)

    assert "parent(ManagedEntity)" in parent, parent
    assert "Folder:group-v1" in parent, "the value lost its place beside the name"
    # Nothing may run past the pane. A single long VMODL type name used to take every
    # value on screen with it.
    widest = max(len(line) for line in lines)
    assert widest <= 108, f"a row runs {widest} columns past a 108-wide pane"


def _vmotion_screen(*, errors_on=()):
    """The pane over two clusters, with vCenter refusing whichever hosts are named."""
    import asyncio
    from types import SimpleNamespace as N

    from tests.pilot import settle
    from zcli_vsphere import inventory, vmotion
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.vmotion import VMotionScreen

    def host(name, moref, cluster, *, cpu=0, mem=0, **kw):
        return {"name": name, "moref": moref, "tag": "h", "path": f"/dc/host/{name}",
                "parent": f"vim.ClusterComputeResource:{cluster}", "obj": N(name=name),
                "vm": [],
                # As the collector delivers them, so the pane computes its percentages the
                # same way the host list does rather than being handed the answer.
                "summary.hardware.cpuMhz": 1000,
                "summary.hardware.numCpuCores": 10,
                "summary.hardware.memorySize": 100 * 1024 * 1024,
                "summary.quickStats.overallCpuUsage": cpu * 100,
                "summary.quickStats.overallMemoryUsage": mem,
                **kw}

    hosts = [host("esx-a1", "host-1", "domain-c1", cpu=12, mem=34),
             host("esx-a2", "host-2", "domain-c1", cpu=80, mem=91),
             host("esx-b1", "host-3", "domain-c2")]
    clusters = [{"name": "Prod", "moref": "domain-c1", "tag": "cl", "path": "/p"},
                {"name": "Edge", "moref": "domain-c2", "tag": "cl", "path": "/e"}]
    # The VM runs in Prod, which sorts *after* Edge — so a pane that merely sorted by
    # name would pass a test written the other way round while showing the wrong cluster.
    row = {"name": "zbox-01", "moref": "vm-1", "tag": "vm", "path": "/x",
           "runtime.host": "vim.HostSystem:host-1", "obj": N(name="zbox-01")}
    moved = []

    async def drive(monkeypatch, keys):
        monkeypatch.setattr(inventory, "rows_for",
                            lambda s, tag: hosts if tag == "h" else clusters)

        def check(_s, _vm, candidates):
            for candidate in candidates:
                candidate.checked = True
                if candidate.name in errors_on:
                    candidate.errors = ["The host does not support the VM's hardware."]
            return candidates

        monkeypatch.setattr(vmotion, "check", check)

        def load(_s, hosts):
            # Active memory is a performance counter, not a property — stubbed here the
            # way the counter answers, so the pane still computes the percentage.
            for host in hosts:
                host.active_pct = host.mem_pct / 2
            return hosts

        monkeypatch.setattr(vmotion, "load", load)
        def migrate(vm, host, **_kw):
            moved.append(host.name)
            # A task handle, as `MigrateVM_Task` returns: the pane drives a real progress
            # loop off it, and a stub returning None would skip the bar entirely.
            from pyVmomi import vim

            return N(info=N(state=vim.TaskInfo.State.success, progress=100,
                            descriptionId="VirtualMachine.migrate", error=None))

        monkeypatch.setattr(vmotion, "migrate", migrate)

        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            screen = VMotionScreen(N(content=N()), row)
            app.push_screen(screen)
            await settle(pilot)
            for key in keys:
                await pilot.press(key)
                await settle(pilot)
            return {"body": screen._body().plain, "title": screen._title(),
                    # The app's own notification list, not `query("Toast")`: toasts
                    # render on a layer the app's query does not reach, so counting
                    # widgets is zero whether one was raised or not — which is how this
                    # assertion first passed without proving anything.
                    "toasts": len(app._notifications),
                    "cursor": screen.hosts[screen.cursor].name,
                    "order": [h.name for h in screen.hosts],
                    "pane_width": screen.query_one("#vmotion").size.width,
                    "result": screen.query_one("#vmotion-result").render().plain,
                    "finished": screen.finished, "hints": screen._hints().plain,
                    "here": next((h.name for h in screen.hosts if h.current), None)}

    def go(keys=()):
        import pytest

        monkeypatch = pytest.MonkeyPatch()
        try:
            return asyncio.run(drive(monkeypatch, keys)), moved
        finally:
            monkeypatch.undo()

    return go


def test_the_vmotion_pane_puts_the_vms_own_cluster_first():
    """Asked for: the current cluster's hosts, then everything else in the vCenter. The
    VM here runs in Prod, which sorts *after* Edge, so a pane that merely sorted by name
    fails this — the first version of this test used the other cluster and proved
    nothing."""
    view, _moved = _vmotion_screen()()

    assert view["order"] == ["esx-a1", "esx-a2", "esx-b1"], view["order"]
    body = view["body"]
    assert body.index("Prod") < body.index("Edge"), body
    assert "the VM's cluster" in body.splitlines()[0]
    home = next(line for line in body.splitlines() if "esx-a1" in line)
    assert "←" in home, f"the host the VM is on is not marked: {home!r}"
    assert view["cursor"] == "esx-a2", "the cursor started on a host it cannot move to"


def test_the_vmotion_pane_refuses_a_host_vcenter_has_already_rejected():
    """The check exists so a bad target is refused now rather than four minutes into a
    task. A pane that showed the verdict and migrated anyway would be worse than one that
    never checked."""
    view, moved = _vmotion_screen(errors_on={"esx-a2"})(keys=("enter",))

    rejected = next(line for line in view["body"].splitlines() if "esx-a2" in line)
    assert "rejected" in rejected, rejected
    assert moved == [], "it migrated onto a host vCenter had rejected"
    # The row says *that* it was rejected; the line under the list says why, in full.
    # A sentence cut to the seventeen columns a row has left reads "The host does no…".
    assert "The host does not support" in view["result"], view["result"]
    widest = max(len(line) for line in view["body"].splitlines())
    assert widest <= view["pane_width"], f"a row is {widest} wide in {view['pane_width']}"


def test_the_vmotion_pane_migrates_to_the_selected_host():
    """The other half: a pane nobody can migrate from is a pane that does not work."""
    view, moved = _vmotion_screen()(keys=("down", "enter"))

    assert moved == ["esx-b1"], f"cursor was on {view['cursor']}, moved {moved}"


def test_the_vmotion_pane_shows_a_bar_while_the_migration_runs():
    """Asked for after using it. A vMotion is seconds on an idle VM and minutes on a busy
    one, and vCenter reports real progress for it — so the thing on screen that answers
    "is this working" should be the thing that moves, and it should still be there at the
    end rather than vanishing with the only evidence it worked."""
    view, moved = _vmotion_screen()(keys=("down", "enter"))

    assert moved == ["esx-b1"]
    assert view["finished"], "the pane showed nothing when the move landed"
    assert "esx-b1" in view["result"], view["result"]
    assert "is now on" in view["result"], view["result"]


def test_the_vmotion_bar_is_drawn_from_the_task_not_from_a_guess():
    """The bar has to follow vCenter's own progress: one drawn from a timer looks the same
    whether the task is moving or wedged, which is the question it exists to answer."""
    import asyncio
    import time
    from types import SimpleNamespace as N

    import pytest
    from pyVmomi import vim

    from tests.pilot import settle
    from zcli_vsphere import inventory, vmotion
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.vmotion import VMotionScreen

    seen: list[str] = []
    steps = iter([0, 40, 40, 100])

    class Handle:
        @property
        def info(self):
            percent = next(steps, 100)
            state = (vim.TaskInfo.State.success if percent == 100
                     else vim.TaskInfo.State.running)
            return N(state=state, progress=percent, descriptionId="migrate", error=None)

    async def drive(monkeypatch):
        hosts = [{"name": "esx-a1", "moref": "host-1", "tag": "h", "path": "/a",
                  "parent": "vim.ClusterComputeResource:domain-c1", "obj": N(), "vm": []},
                 {"name": "esx-a2", "moref": "host-2", "tag": "h", "path": "/b",
                  "parent": "vim.ClusterComputeResource:domain-c1", "obj": N(), "vm": []}]
        monkeypatch.setattr(inventory, "rows_for", lambda s, tag: hosts if tag == "h"
                            else [{"name": "Prod", "moref": "domain-c1", "tag": "cl",
                                   "path": "/p"}])
        monkeypatch.setattr(vmotion, "check", lambda s, vm, c: c)
        monkeypatch.setattr(vmotion, "migrate", lambda vm, host, **kw: Handle())

        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            await settle(pilot)
            screen = VMotionScreen(N(content=N()), {
                "name": "zbox-01", "moref": "vm-1", "tag": "vm", "path": "/x",
                "runtime.host": "vim.HostSystem:host-1", "obj": N()})
            app.push_screen(screen)
            await settle(pilot)
            original = screen._progress

            def watch(host, percent, done=False):
                seen.append("done" if done else f"{percent}")
                original(host, percent, done)

            screen._progress = watch
            await pilot.press("enter")
            # A deadline in seconds, not a count of pauses. `ops.progress` sleeps 0.4 s
            # between reads of the task, and this fake reports success on the fourth — so
            # what this waits for is 1.2 s of a worker thread sleeping. Written as
            # `range(200)` it was a wall-clock budget in the wrong unit: 200 pauses is
            # four seconds only because a pause happens to cost 20 ms, and the number
            # silently shrinks to one second the moment that changes.
            deadline = time.monotonic() + 10
            while not screen.finished and time.monotonic() < deadline:
                await pilot.pause()
            return bool(screen.finished)

    monkeypatch = pytest.MonkeyPatch()
    try:
        done = asyncio.run(drive(monkeypatch))
    finally:
        monkeypatch.undo()

    assert done, "the migration never finished"
    assert "40" in seen, f"the bar never showed the task's own progress: {seen}"
    assert seen[-1] == "done", seen


def test_the_vmotion_pane_shows_how_loaded_each_candidate_is():
    """Asked for: CPU and memory bars beside each host. Choosing a destination is choosing
    where the load goes, and a name and a VM count do not say that — three VMs on a host
    at 91% memory is a worse destination than twenty on one at 34%.

    The percentages come from the raw counters through the same two functions the host
    list uses, so a host that reads 80% there reads 80% here.
    """
    view, _moved = _vmotion_screen()()

    busy = next(line for line in view["body"].splitlines() if "esx-a2" in line)
    quiet = next(line for line in view["body"].splitlines() if "esx-a1" in line)

    assert "cpu" in busy and "mem" in busy, busy
    assert " 80%" in busy and " 91%" in busy, busy
    assert " 12%" in quiet and " 34%" in quiet, quiet


def test_the_vmotion_bar_names_both_ends_of_the_move():
    """Asked for: "Migrating from xxx to xxx". Two hosts in an estate often differ by one
    character, and a bar that names only the destination leaves the more important half —
    what it is leaving — to memory."""
    view, moved = _vmotion_screen()(keys=("down", "enter"))

    assert moved == ["esx-b1"]
    # The VM was on esx-a1, so the finished line has to name it as where it came from.
    assert "esx-a1" in view["result"], view["result"]
    assert "esx-b1" in view["result"], view["result"]


def test_the_migration_bar_gets_the_line_to_itself():
    """Reported: the two hostnames sat beside the bar. Two fully-qualified names and an
    arrow is sixty characters before the bar has started, and sharing one line left
    neither enough room — so the names go above and the bar takes the width."""
    import asyncio
    from types import SimpleNamespace as N

    import pytest
    from pyVmomi import vim

    from tests.pilot import settle
    from zcli_vsphere import inventory, vmotion
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.vmotion import VMotionScreen

    class Handle:
        """Running long enough to be read mid-flight, then done.

        Not a task that never finishes: the worker polls it on a thread and the pilot
        waits for workers on the way out, so "never" means the test hangs rather than
        fails.
        """

        reads = 0

        @property
        def info(self):
            Handle.reads += 1
            running = Handle.reads < 12
            return N(state=(vim.TaskInfo.State.running if running
                            else vim.TaskInfo.State.success),
                     progress=46 if running else 100,
                     descriptionId="migrate", error=None)

    async def drive(monkeypatch):
        hosts = [{"name": "esxi13.zcli-qa.zpod.io", "moref": "host-1", "tag": "h",
                  "path": "/a", "parent": "vim.ClusterComputeResource:domain-c1",
                  "obj": N(), "vm": []},
                 {"name": "esxi12.zcli-qa.zpod.io", "moref": "host-2", "tag": "h",
                  "path": "/b", "parent": "vim.ClusterComputeResource:domain-c1",
                  "obj": N(), "vm": []}]
        monkeypatch.setattr(inventory, "rows_for", lambda s, tag: hosts if tag == "h"
                            else [{"name": "Cluster", "moref": "domain-c1", "tag": "cl",
                                   "path": "/c"}])
        monkeypatch.setattr(vmotion, "check", lambda s, vm, c: c)
        monkeypatch.setattr(vmotion, "load", lambda s, h: h)
        monkeypatch.setattr(vmotion, "migrate", lambda vm, host, **kw: Handle())

        app = ZcliApp(DemoSession())
        async with app.run_test(size=(140, 30)) as pilot:
            await settle(pilot)
            screen = VMotionScreen(N(content=N()), {
                "name": "zbox-01", "moref": "vm-1", "tag": "vm", "path": "/x",
                "runtime.host": "vim.HostSystem:host-1", "obj": N()})
            app.push_screen(screen)
            await settle(pilot)
            await pilot.press("enter")
            shown = ""
            for _ in range(200):
                await pilot.pause()
                text = screen.query_one("#vmotion-result").render().plain
                if "46%" in text:
                    shown = text
                if screen.finished:
                    break
            return shown, screen.query_one("#vmotion").size.width

    monkeypatch = pytest.MonkeyPatch()
    try:
        shown, pane = asyncio.run(drive(monkeypatch))
    finally:
        monkeypatch.undo()

    lines = shown.splitlines()
    assert len(lines) == 3, f"the bar and the names are still on one line: {shown!r}"
    assert lines[0].strip() == (
        "Migrating zbox-01 from esxi13.zcli-qa.zpod.io → esxi12.zcli-qa.zpod.io …"), lines[0]
    assert not lines[1].strip(), "no blank line between the sentence and the bar"
    assert "esxi" not in lines[2], f"a hostname is still beside the bar: {lines[2]!r}"
    assert "46%" in lines[2]
    # And the bar uses the width it was given rather than a corner of it.
    assert len(lines[2]) > pane * 0.7, f"the bar is {len(lines[2])} in a {pane} pane"


def test_enter_on_the_host_the_vm_is_already_on_does_nothing_at_all():
    """Reported: it raised a toast in the corner. There is nothing to do — the VM is
    there — and nothing to say: that row carries the arrow, so a notification would be
    the answer repeated at someone looking straight at it.

    The same holds for a host in maintenance and one vCenter has rejected: the row says
    so, and the sentence sits under the list.
    """
    view, moved = _vmotion_screen()(keys=("up", "enter"))

    assert view["cursor"] == "esx-a1", "the cursor is not on the host the VM is on"
    assert moved == [], "it tried to migrate the VM to where it already is"
    assert view["toasts"] == 0, "pressing enter on the current host raised a notification"


def test_enter_on_a_rejected_host_is_equally_quiet():
    """The reason is already on screen twice — `✗ rejected` on the row and vCenter's
    sentence under the list — so a third copy in the corner is noise."""
    view, moved = _vmotion_screen(errors_on={"esx-a2"})(keys=("enter",))

    assert moved == []
    assert view["toasts"] == 0, "a rejected host raised a notification as well"


def test_the_pane_can_migrate_again_after_a_move():
    """Reported: after a move the list showed the VM's new host and refused to move it
    anywhere else. A second migration is exactly as likely as the first with the list
    already open, and the host it just left is a candidate again — so the pane re-checks
    rather than locking."""
    view, moved = _vmotion_screen()(keys=("down", "enter", "up", "up", "enter"))

    # The cursor starts on esx-a2 (esx-a1 holds the VM), so: down to esx-b1 and move
    # there, then up twice to esx-a1 — a candidate again now — and move back.
    assert moved == ["esx-b1", "esx-a1"], moved
    assert view["here"] == "esx-a1", f"the list still thinks the VM is on {view['here']}"
    assert "migrate here" in view["hints"], view["hints"]


def test_the_task_spinner_actually_turns():
    """Reported: the mark beside a running task never moved. It was `theme.SPINNER`, a
    fixed braille glyph — a picture of a spinner rather than one.

    Rich's `Spinner` picks its frame from the clock, so the test advances the clock rather
    than waiting on it, and asserts the cell changed. A test that slept would be slow and
    would still pass against a glyph that changed for any other reason.

    The timer that turns it in the app is *paused* for the measurement, and that is the
    whole reason this test is not flaky any more. It stood in for the clock with a cycle of
    four frames and then let the app's own timer keep ticking through it: on a runner where
    a `pause()` takes a quarter of a second, the timer fired three more times, four frames
    went by, and the fifth was the first one again — so the spinner turned a full circle and
    the test called that "did not turn". It failed nine CI runs in a day, always with
    `'⠋' then '⠋'`, and never once on the machine it was written on.
    """
    import asyncio
    import itertools

    import pytest
    from rich.text import Text
    from textual.coordinate import Coordinate
    from textual.widgets import DataTable

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui import panes
    from zcli_vsphere.tui.app import ZcliApp

    frames = itertools.cycle("⠋⠙⠹⠸")

    async def drive(monkeypatch):
        # Standing in for the clock, so a frame is guaranteed to change between ticks.
        monkeypatch.setattr(panes, "spinner_frame",
                            lambda style=None: Text(next(frames), style=style or ""))
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 34)) as pilot:
            await settle(pilot)
            await pilot.press("5")
            await settle(pilot)
            screen = app.screen
            if not getattr(screen, "_spinning", None):
                return None
            table = screen.query_one("#tasks", DataTable)
            row = screen._spinning[0]

            def cell():
                return table.get_cell_at(Coordinate(row, 0)).plain

            # Something has to be *running* it, not just able to run: the first version
            # of this test called `_spin` itself and passed with the timer deleted.
            driven = [t for t in (getattr(screen, "_timers", None) or [])
                      if getattr(getattr(t, "_callback", None), "__name__", "") == "_spin"]

            # Held still for the measurement, so exactly one frame goes by: the timer is
            # what the test above is about, and it is also what made this one unreadable.
            for timer in driven:
                timer.pause()
            await pilot.pause()

            first = cell()
            screen._spin()
            await pilot.pause()
            second = cell()
            for timer in driven:
                timer.resume()
            return first, second, driven

    monkeypatch = pytest.MonkeyPatch()
    try:
        seen = asyncio.run(drive(monkeypatch))
    finally:
        monkeypatch.undo()

    if seen is None:
        pytest.skip("the fixture vCenter has no running task to spin")
    first, second, driven = seen
    assert first != second, f"the spinner did not turn: {first!r} then {second!r}"
    assert driven, "nothing is scheduled to turn it"
    assert driven[0]._interval <= 0.2, (
        f"a spinner at {driven[0]._interval}s a frame reads as a stutter")


def test_nothing_still_draws_the_frozen_spinner_glyph():
    """The glyph it replaced is gone rather than lingering beside the real one — two marks
    for "working" is how one of them stops meaning anything."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent / "zcli_vsphere"
    users = [path.name for path in root.rglob("*.py")
             if "theme.SPINNER" in path.read_text()]

    assert not users, f"still drawing the fixed glyph: {users}"


def test_the_release_pane_copies_the_url_and_says_what_it_opens():
    """Ctrl+Y puts the notes URL first, and Enter hands it to a browser — the two things
    asked for. Enter rather than a letter: opening the notes is the only thing this pane
    does, so it gets the key that means "do the thing" everywhere else in the app.

    Over SSH it copies instead, the same rule the console-links pane follows, because
    `webbrowser` there succeeds by launching a text browser on the far end."""
    import asyncio
    import sys

    from tests.pilot import settle

    sys.path.insert(0, "tests")
    from test_lifecycle import _feed

    from zcli_vsphere import lifecycle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.releases import ReleaseScreen

    lifecycle.forget()
    lifecycle.save("vcenter", _feed("vcenter").releases)
    opened: list[str] = []

    async def drive(monkeypatch):
        import webbrowser

        monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url))
        monkeypatch.delenv("SSH_CONNECTION", raising=False)

        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 40)) as pilot:
            screen = ReleaseScreen(vcenter_row(app.session))
            app.push_screen(screen)
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)
            await pilot.press("ctrl+y")
            await settle(pilot)
            copy = app.screen
            first = copy.items[0] if hasattr(copy, "items") else None
            return type(copy).__name__, first, screen.selected

    import pytest

    monkeypatch = pytest.MonkeyPatch()
    try:
        pane, first, release = asyncio.run(drive(monkeypatch))
    finally:
        monkeypatch.undo()

    assert opened == [release.notes_url], f"enter opened {opened}"
    assert pane == "CopyScreen", f"ctrl+y opened {pane}"
    # The URL first: it is what the pane is for, and a copy list is read top down.
    assert first[0] in ("release notes url", "build history url"), first
    assert first[1] == release.notes_url


def test_the_release_pane_draws_its_numbers_in_readable_ink():
    """Reported: the build number was too dark to read. It was `theme.LINE`, which is the
    colour of a rule rather than of text — and the field names beside it had the same
    problem for the same reason.

    The build number is the thing you match against what `vm info` and vCenter itself
    report, so it is read on every row rather than glanced past. It is blue: one kind of
    value gets one colour wherever it appears, and `updates` writes both ends of its
    comparison that way.
    """
    import asyncio
    import sys

    from tests.pilot import settle

    sys.path.insert(0, "tests")
    from test_lifecycle import _feed

    from zcli_vsphere import lifecycle, theme
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.releases import ReleaseScreen

    lifecycle.forget()
    lifecycle.save("vcenter", _feed("vcenter").releases)

    async def styles():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 40)) as pilot:
            screen = ReleaseScreen(vcenter_row(app.session))
            app.push_screen(screen)
            await settle(pilot)
            body = screen._body()
            build = str(screen.releases[0].build)
            # Only the list, not the field block under it — which has a field *called*
            # `build` whose value is the same number in a different colour. Matching on
            # the text alone found that one and passed with the row left unreadable.
            rows_end = len("\n".join(body.plain.splitlines()[:len(screen.releases)]))
            out = {}
            for span in body.spans:
                text = body.plain[span.start:span.end].strip()
                if text == build and span.start < rows_end:
                    out["build"] = str(span.style)
                if text in ("build", "fullName") and span.start > rows_end:
                    out.setdefault("label", str(span.style))
            return out, screen._hints().plain

    shown, hints = asyncio.run(styles())

    assert shown.get("build") == theme.BLUE, shown
    assert shown.get("label") == theme.MUTED, shown
    assert theme.LINE not in shown.values(), "still drawing text in the rule colour"
    # And the key says what it opens rather than abbreviating it to nothing.
    assert "open release notes" in hints, hints


def test_the_release_pane_shows_only_what_is_newer():
    """Asked for: the new releases, not the product's whole patch history. An 8.0 host has
    thirty-six releases on its line and nothing below the running build is a decision
    anybody is making.

    The running build stays as the bottom row, because it is the boundary the rest are
    measured from — and on something fully patched it is the *only* row, which the pane
    says out loud rather than leaving as an empty-looking list.
    """
    import asyncio
    import sys

    from tests.pilot import settle

    sys.path.insert(0, "tests")
    from test_lifecycle import _feed

    from zcli_vsphere import lifecycle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.releases import ReleaseScreen

    lifecycle.forget()
    feed = _feed("esxi")
    lifecycle.save("esxi", feed.releases)

    async def open_for(build):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 40)) as pilot:
            row = dict(next(r for r in rows_for(app.session, "h") if "esxi11" in r["name"]))
            row["config.product.build"] = str(build)
            row["config.product.version"] = "8.0.3"
            screen = ReleaseScreen(row)
            app.push_screen(screen)
            await settle(pilot)
            return [r.build for r in screen.releases], screen._body().plain

    from zcli_vsphere.lifecycle import update_of

    on_line = sorted((r for r in feed.releases.values() if r.line == "8.0"),
                     key=lambda r: (r.update, r.build), reverse=True)
    # A U3 build with an older-train patch above it by build number — the case reported.
    middle = next(r for r in on_line
                  if r.update == 3 and any(o.build > r.build and o.update < 3
                                           for o in on_line))

    builds, _body = asyncio.run(open_for(middle.build))
    assert builds and min(builds) == middle.build, "something older than the running build"
    assert len(builds) < len(on_line), "the whole line is still listed"
    here = (update_of("8.0.3"), middle.build)
    assert set(builds) == {r.build for r in on_line if (r.update, r.build) >= here}
    # The report itself: a patch to an older train carries a higher build and is not an
    # upgrade, so it must not be in the list however new its number looks.
    older = [r for r in on_line if r.update < 3 and r.build > middle.build]
    assert older, "the fixture no longer shows the trap"
    assert not [r for r in older if r.build in builds], (
        f"offered a downgrade: {[r.name for r in older if r.build in builds]}")

    # And on the newest build there is one row and a sentence.
    builds, body = asyncio.run(open_for(on_line[0].build))
    assert builds == [on_line[0].build]
    assert "nothing newer" in body, body


def test_a_long_release_notes_url_is_cut_to_the_pane():
    """Reported: the URL ran past the widget and took the alignment of every field above
    it with it. A Broadcom release-notes address is 140 characters.

    Cut from the middle, because the ends are the informative parts — which site, and
    which release — and nothing is lost: Enter opens it and Ctrl+Y copies it whole.
    """
    import asyncio
    import sys

    from tests.pilot import settle

    sys.path.insert(0, "tests")
    from test_lifecycle import _feed

    from zcli_vsphere import lifecycle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.releases import ReleaseScreen

    lifecycle.forget()
    lifecycle.save("vcenter", _feed("vcenter").releases)

    async def shown():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(140, 40)) as pilot:
            screen = ReleaseScreen(vcenter_row(app.session))
            app.push_screen(screen)
            await settle(pilot)
            return (screen._body().plain, screen.query_one("#releases").size.width,
                    screen.selected.notes_url)

    body, pane, url = asyncio.run(shown())

    assert len(url) > pane, "pick a fixture with a URL long enough to overflow"
    widest = max(len(line) for line in body.splitlines())
    assert widest <= pane, f"a line runs {widest} columns through a {pane}-wide pane"

    line = next(ln for ln in body.splitlines() if "http" in ln)
    assert "…" in line, line
    # The host whole, and the page name: which documentation site, and which release.
    # A plain middle cut left `https://techdoc…tes.html`, which says neither.
    host = url.split("/")[2]
    assert host in line, line
    assert url[-20:] in line, line


def test_the_release_pane_measures_itself_after_it_has_been_laid_out():
    """The reason the URL came out as `https://techdoc…tes.html`: the first paint happens
    before the pane has a width, so anything measured against it is measured against zero
    — and that frame is the one that stays on screen until something else moves.

    It paints again once laid out. Without that, the cut is done at the floor and the fix
    to the truncation itself changes nothing that anybody sees.
    """
    import asyncio
    import sys

    from tests.pilot import settle

    sys.path.insert(0, "tests")
    from test_lifecycle import _feed

    from zcli_vsphere import lifecycle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.releases import ReleaseScreen

    lifecycle.forget()
    lifecycle.save("vcenter", _feed("vcenter").releases)

    async def rendered():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(140, 40)) as pilot:
            screen = ReleaseScreen(vcenter_row(app.session))
            app.push_screen(screen)
            await settle(pilot)
            # What is actually on the widget, not what a fresh `_body()` would say — the
            # fault was that those two disagreed.
            return screen.query_one("#releases-list").render().plain, screen._pane_width()

    shown, width = asyncio.run(rendered())

    assert width > 40, f"the pane never measured itself: {width}"
    line = next(ln for ln in shown.splitlines() if "http" in ln)
    assert "techdocs.broadcom.com" in line, line
    # And measured against the *pane*, not the screen behind it: falling back to the
    # screen makes the line longer than the pane holding it, which wraps — the same
    # complaint from the other direction.
    widest = max(len(ln) for ln in shown.splitlines())
    assert widest <= width, f"a line runs {widest} through a {width}-wide pane"


def test_a_host_in_maintenance_carries_one_mark_and_says_what_it_is():
    """Reported: it drew the green power circle *and* the orange half circle — "on" beside
    "not really", which reads as two states when there is one, and the one that matters is
    the second. The name says which state it is in rather than leaving it to a glyph."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import theme
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp

    async def labels():
        app = ZcliApp(shaped(host_in_maintenance=True))
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            return {row["name"]: app.screen._label("h", row).plain
                    for row in rows_for(app.session, "h")}, {
                row["name"]: bool(row.get("runtime.inMaintenanceMode"))
                for row in rows_for(app.session, "h")}

    drawn, maintenance = asyncio.run(labels())
    quiet = [name for name, flag in maintenance.items() if not flag]
    down = [name for name, flag in maintenance.items() if flag]
    assert quiet and down, "the fixture needs one host of each"

    for name in down:
        label = drawn[name]
        assert "(Maintenance Mode)" in label, label
        assert theme.PARTIAL in label, label
        assert theme.ON not in label, f"still drawing the power circle too: {label!r}"

    for name in quiet:
        assert "(Maintenance Mode)" not in drawn[name]
        assert theme.ON in drawn[name], drawn[name]


def test_a_notresponding_host_reads_as_down_in_the_tree_even_in_maintenance():
    """Reported: the host page shows the connection as `notResponding`, but the explorer
    tree drew only "(Maintenance Mode)" in orange beside the half circle — hiding the
    state that matters. The connection is the fact and wins: the tree names it, in red."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import theme
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp

    async def labels():
        app = ZcliApp(shaped(host_not_responding=True))
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            return {row["name"]: app.screen._label("h", row)
                    for row in rows_for(app.session, "h")}, [
                row["name"] for row in rows_for(app.session, "h")
                if row.get("runtime.connectionState") == "notResponding"]

    drawn, down = asyncio.run(labels())
    assert down, "the fixture needs a notResponding host"

    for name in down:
        label = drawn[name]
        assert "Not Responding" in label.plain, label.plain
        assert "(Maintenance Mode)" not in label.plain, label.plain
        assert theme.PARTIAL in label.plain, label.plain
        # Red, the connection colour — not the maintenance orange that used to win here.
        styles = {str(span.style) for span in label.spans}
        assert theme.RED in styles, (styles, label.plain)


def test_an_action_the_current_state_forbids_is_greyed_out():
    """Asked for: a host already in maintenance should not offer to enter it again, and
    the rule should hold for VMs too.

    An action offered from a state it cannot run in is an action that fails when pressed,
    which teaches an operator to distrust the whole pane.
    """
    from zcli_vsphere.tui import actions as action_table

    def offered(row):
        return {a.label: action_table.available(a, row) for a in action_table.for_row(row)}

    inside = offered({"tag": "h", "runtime.inMaintenanceMode": True})
    assert inside["enter maintenance"] is False, "offered to enter maintenance twice"
    assert inside["exit maintenance"] is True

    outside = offered({"tag": "h", "runtime.inMaintenanceMode": False})
    assert outside["enter maintenance"] is True
    assert outside["exit maintenance"] is False, "offered to leave a mode it is not in"

    # A row collected without the property says nothing rather than greying both out —
    # an action hidden because the caller did not ask for a field is the worse failure.
    unknown = offered({"tag": "h"})
    assert unknown["enter maintenance"] and unknown["exit maintenance"]

    # And the VM half: suspended is powered on by the same call a powered-off VM is, so
    # greying it out would refuse the operation somebody opened the pane for.
    suspended = offered({"tag": "vm", "runtime.powerState": "suspended"})
    assert suspended["power on"] is True, "a suspended VM could not be resumed"
    assert suspended["power off"] is True, "a suspended VM could not be powered off"
    assert suspended["shutdown guest"] is False, "shutdown needs a running guest"

    running = offered({"tag": "vm", "runtime.powerState": "poweredOn"})
    assert running["power on"] is False and running["shutdown guest"] is True


def test_a_column_shown_on_its_own_line_uses_a_word_rather_than_a_heading():
    """Reported from the explorer's preview: `st  mnt` and `ver  8.0.3` — neither a word
    nor a value. A four-cell heading is fine above a four-cell column and unreadable as a
    label, so a column can carry a long name and a long value for the places that show one
    per line, falling back to the table forms where the short one is already a word.
    """
    import asyncio
    import sys

    from tests.pilot import settle

    sys.path.insert(0, "tests")
    from test_lifecycle import _feed

    from zcli_vsphere import lifecycle
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.objects import TYPES
    from zcli_vsphere.tui.app import ZcliApp

    # With the feed, the version reads as its release name; the branch without one is
    # asserted below, because a host on a build virten does not carry is a real case.
    lifecycle.forget()
    lifecycle.save("esxi", _feed("esxi").releases)

    async def previews():
        app = ZcliApp(shaped(host_behind=True, host_in_maintenance=True))
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            hosts = rows_for(app.session, "h")
            down = next(h for h in hosts if h.get("runtime.inMaintenanceMode"))
            # A host the feed can name, and one it cannot: the demo carries both on
            # purpose, and the version cell has a branch for each.
            known = lifecycle.cached("esxi").releases
            up = next(h for h in hosts
                      if not h.get("runtime.inMaintenanceMode")
                      and int(h.get("config.product.build", 0)) in known)
            return app.screen._detail(down).plain, app.screen._detail(up).plain

    down, up = asyncio.run(previews())

    for shown in (down, up):
        assert "\nst " not in shown and "\nver " not in shown, shown
        assert "status" in shown and "version" in shown, shown

    assert "Maintenance Mode" in down, down
    assert "mnt" not in down, down
    assert "connected" in up, up

    # The release name, not the version and the build: nobody discusses a host by its
    # build number, and `8.0.3 build 24022515 (ESXi 8.0 Update 3c)` is the same fact
    # three times.
    version = next(ln for ln in up.splitlines() if ln.startswith("version"))
    assert "ESXi 8.0" in version, version
    assert "build" not in version, version

    # And a build the feed cannot name still reads as something: the version and the
    # build, which is all anybody has for an OEM image or before virten is fetched.
    column = next(c for c in TYPES["h"].columns if c.header == "VER")
    bare = column.full({"config.product.version": "8.0.3",
                        "config.product.build": "1"})
    assert "8.0.3" in bare and "build 1" in bare, bare

    # The short forms are still what the table draws — this is about the other place. The
    # cell carries the same mark a VM's power cell does, and the word beside it: a glyph
    # alone would leave the two states this column is read to find — `notResponding` and
    # `disconnected` — telling themselves apart by hue.
    from zcli_vsphere import theme

    state = next(c for c in TYPES["h"].columns if c.header == "STATUS")
    assert state.get({"runtime.inMaintenanceMode": True}) == f"{theme.PARTIAL} mnt"
    assert state.get({"runtime.connectionState": "connected"}) == f"{theme.ON} ok"
    assert state.get({"runtime.connectionState": "disconnected"}) == (
        f"{theme.OFF} disconnected")
    assert state.title() == "status"
    # And `--json` gets the state vCenter reported, under the name the column now has.
    assert state.raw({"runtime.connectionState": "notResponding"}) == "notResponding"


def test_a_cluster_leads_to_its_datastores_and_its_networks():
    """Reported: `g` on a cluster listed VMs, hosts and pools and no storage or networks.

    `related` reads reference properties off the row it is handed, and the cluster row was
    collected without `datastore` and `network` — so there was nothing to read. They are
    the two questions a cluster page is usually opened to answer: what storage do these
    hosts share, and what can these VMs be attached to.
    """
    from zcli_vsphere import related
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.objects import TYPES

    session = DemoSession()
    cluster = rows_for(session, "cl")[0]

    groups = dict(related.related(session, cluster))

    assert groups.get("ds"), "a cluster reaches no datastore"
    assert groups.get("pg"), "a cluster reaches no portgroup"
    # Real objects, not empty shells — and the ones the cluster actually has.
    assert {r["moref"] for r in groups["ds"]} <= {r["moref"] for r in rows_for(session, "ds")}
    assert all(r.get("name") for r in groups["pg"])

    # And the property is collected, or none of this happens against a live vCenter no
    # matter what the fixture says.
    assert {"datastore", "network"} <= set(TYPES["cl"].props)


def test_a_greyed_action_cannot_be_run_at_all():
    """Reported: it was greyed out and still ran when Enter was pressed on it — which is
    worse than not greying it, because the pane says one thing and does another.

    Every way in obeys the same rule: the cursor, the accelerator letter, and a double
    click. The key is still swallowed, so a greyed `m` does not fall through to whatever
    else might be listening for it.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui import actions as action_table
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import ActionScreen

    async def press(keys, maintenance: bool):
        app = ZcliApp(shaped(guest_without_tools=True, host_in_maintenance=True))
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            row = next(h for h in rows_for(app.session, "h")
                       if bool(h.get("runtime.inMaintenanceMode")) is maintenance)
            chosen = []
            screen = ActionScreen(row, list(action_table.for_row(row)))
            app.push_screen(screen, lambda action: chosen.append(action))
            await settle(pilot)
            # Put the cursor on "enter maintenance" whichever way the list is ordered.
            index = next(i for i, a in enumerate(screen.actions)
                         if a.label == "enter maintenance")
            screen.cursor = index
            for key in keys:
                await pilot.press(key)
                await settle(pilot)
            return [a.label for a in chosen if a], type(app.screen).__name__

    # On a host already in maintenance: neither Enter nor the letter does anything.
    ran, still = asyncio.run(press(("enter",), maintenance=True))
    assert ran == [], f"Enter ran a greyed action: {ran}"
    assert still == "ActionScreen", "the pane closed on an action it refused to run"

    ran, _ = asyncio.run(press(("m",), maintenance=True))
    assert ran == [], f"the accelerator ran a greyed action: {ran}"

    # And on a host that is not in maintenance, the same key does its job.
    ran, _ = asyncio.run(press(("m",), maintenance=False))
    assert ran == ["enter maintenance"], ran


def test_upgrading_hardware_is_offered_only_on_a_powered_off_vm():
    """The TUI half of `vm hw upgrade`, greyed for the state that forbids it.

    `U`, not `u`: `u` is *Available Updates* on a host, which opens a pane and runs
    nothing, and an entry that acts has no business borrowing a letter another screen binds
    to something harmless. Uppercase puts it with the other operations that move or rebuild
    a machine — `V`, `S`, `X`, `D`.
    """
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui import actions as action_table

    upgrade = next(a for a in action_table.ACTIONS["vm"] if a.label == "upgrade hardware")
    assert upgrade.key == "U", upgrade.key
    assert upgrade.confirm, "a hardware upgrade cannot be undone from here"

    session = DemoSession()
    off = next(r for r in session.cached("vm")
               if r.get("runtime.powerState") == "poweredOff")
    on = next(r for r in session.cached("vm")
              if r.get("runtime.powerState") == "poweredOn")

    assert action_table.available(upgrade, off), "offered on a VM that is off"
    assert not action_table.available(upgrade, on), "offered on a running VM"
    # Blocked by the state, which the page behind the pane shows, so the row says nothing.
    assert action_table.blocked_by(upgrade, on) == ""


def test_a_guest_action_needs_tools_and_says_so_only_when_it_is_missing():
    """Asked for: stop printing `needs Tools` at people whose Tools is running.

    It was a standing note on `shutdown guest` and `restart guest` — shown on every VM,
    including the ones where the prerequisite was met, in the column that otherwise says
    what an action *does*. And it was only a note: the rows were offered as runnable, so
    pressing Enter reached `ops.shutdown`, which refuses without Tools. A prerequisite
    stated where it does not apply, and not enforced where it does.

    Now it is a requirement. Tools answering: no note, and the row runs. Tools not
    answering: greyed, `requires VMware Tools`, and Enter does nothing — the same silence
    `power on` gives on a VM that is already on.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.tui import actions as action_table
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import ActionScreen, _action_note

    def _vm_with(session, *, tools: bool):
        # An unprotected VM on purpose: this test is about the Tools requirement, and a
        # protected appliance is greyed by the guard whatever its Tools is doing — the
        # re-recorded estate's first tools-running VM was the VCF cloud proxy, which is.
        from zcli_vsphere import ops

        return next(r for r in session.cached("vm")
                    if (r.get("guest.toolsRunningStatus") == "guestToolsRunning") is tools
                    and r.get("runtime.powerState") == "poweredOn"
                    and ops.protection_of(r) is None)

    async def press(*, tools: bool):
        app = ZcliApp(shaped(guest_without_tools=True))
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            row = _vm_with(app.session, tools=tools)
            chosen = []
            screen = ActionScreen(row, list(action_table.for_row(row)))
            app.push_screen(screen, lambda action: chosen.append(action))
            await settle(pilot)
            await pilot.press("s")
            await settle(pilot)
            return [a.label for a in chosen if a]

    session = shaped(guest_without_tools=True)
    without = _vm_with(session, tools=False)
    with_tools = _vm_with(session, tools=True)
    shutdown = next(a for a in action_table.ACTIONS["vm"] if a.label == "shutdown guest")

    # The fixture has to carry both, or this test passes by having nothing to look at.
    assert without["name"] != with_tools["name"]

    assert action_table.available(shutdown, with_tools), "Tools is running — it can run"
    assert not action_table.available(shutdown, without), "Tools is not — it cannot"

    # The note, both ways round. Nothing to say when the prerequisite is met.
    assert action_table.blocked_by(shutdown, with_tools) == ""
    assert action_table.blocked_by(shutdown, without) == "requires VMware Tools"
    assert _action_note(shutdown, True, blocked="")[0] != "needs Tools"
    assert _action_note(shutdown, False,
                        blocked=action_table.blocked_by(shutdown, without))[0] == (
        "requires VMware Tools")

    # A row blocked by power state still says nothing: that reason is on the page behind
    # the pane, and this pane is not where it gets repeated.
    power_on = next(a for a in action_table.ACTIONS["vm"] if a.label == "power on")
    assert not action_table.available(power_on, with_tools)
    assert action_table.blocked_by(power_on, with_tools) == ""

    # And when the VM is off, `shutdown guest` is blocked by the state, not by Tools —
    # naming the second reason for a row blocked by the first is how a list of operations
    # turns into a list of problems.
    off = next(r for r in session.cached("vm")
               if r.get("runtime.powerState") == "poweredOff")
    assert action_table.blocked_by(shutdown, off) == ""

    # A row that cannot say is not greyed out: the property may simply not be collected.
    assert action_table.available(shutdown, {"runtime.powerState": "poweredOn"})

    assert asyncio.run(press(tools=True)) == ["shutdown guest"]
    assert asyncio.run(press(tools=False)) == [], "the accelerator ran it without Tools"


def test_every_scrollbar_in_the_app_is_one_cell():
    """Reported: some panes had a wider scrollbar than others.

    `scrollbar-size: 1 1` was declared nine times, once per widget that happened to
    scroll — so every pane written afterwards got Textual's two-cell default and the app
    had two kinds of scrollbar in it. One rule on `*` now, and this walks the panes rather
    than reading the stylesheet, because what matters is what each widget computes.
    """
    import asyncio
    import pathlib

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for, vcenter_row
    from zcli_vsphere.tui.app import ZcliApp

    async def measure():
        from zcli_vsphere.tui import actions as action_table
        from zcli_vsphere.tui.detail import ActionScreen, CopyScreen, DetailScreen
        from zcli_vsphere.tui.help import HelpScreen
        from zcli_vsphere.tui.inspector import InspectorScreen
        from zcli_vsphere.tui.logs import LogScreen
        from zcli_vsphere.tui.releases import ReleaseScreen
        from zcli_vsphere.tui.settings import SettingsScreen

        app = ZcliApp(DemoSession())
        wrong = []
        async with app.run_test(size=(120, 36)) as pilot:
            await settle(pilot)
            vm = rows_for(app.session, "vm")[0]
            host = rows_for(app.session, "h")[0]
            panes = {
                "explorer": None,  # the screen already on top
                "help": HelpScreen(),
                "logs": LogScreen(),
                "settings": SettingsScreen(),
                "detail": DetailScreen(vm),
                "actions": ActionScreen(vm, list(action_table.for_row(vm))),
                "copy": CopyScreen("x", [("a", "b")], row=vm),
                "inspector": InspectorScreen(app.session, vm),
                "releases": ReleaseScreen(host),
                "vcenter": DetailScreen(vcenter_row(app.session)),
            }
            for name, screen in panes.items():
                if screen is not None:
                    app.push_screen(screen)
                    await settle(pilot)
                target = screen or app.screen
                for widget in target.query("*"):
                    size = (widget.styles.scrollbar_size_vertical,
                            widget.styles.scrollbar_size_horizontal)
                    if size != (None, None) and size != (1, 1):
                        wrong.append(f"{name}/{widget.id or type(widget).__name__}: {size}")
                if screen is not None:
                    app.pop_screen()
                    await settle(pilot)
        return wrong

    wrong = asyncio.run(measure())
    assert not wrong, f"scrollbars that are not one cell: {wrong}"

    # And it is declared once, so the next pane inherits it rather than remembering it.
    sheet = (pathlib.Path(__file__).resolve().parent.parent
             / "zcli_vsphere" / "tui" / "style.tcss").read_text()
    assert sheet.count("scrollbar-size") == 1, "the size is declared per widget again"


def test_deploying_from_a_template_opens_the_wizard_rather_than_a_name_prompt():
    """Reported: `x` then `D` on a template asked only for a VM name and the clone failed
    with `VirtualMachine.clone parameter invalid`.

    A clone needs a folder, a resource pool, a datastore, its NIC map and its OVF answers.
    Asking for the name and leaving vCenter to refuse the rest produces a fault nobody can
    act on — so it opens the same form the Template Manager uses.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui import actions as action_table
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    deploy = next(a for a in action_table.for_row({"tag": "tpl"})
                  if a.label == "deploy from this")
    assert deploy.opens == "deploy", "still running an operation straight from the pane"
    assert deploy.prompt is None, "still asking for a name and nothing else"

    async def press_d():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 44)) as pilot:
            await settle(pilot)
            row = rows_for(app.session, "tpl")[0]
            assert row["tag"] == "tpl", "a template row that says `vm` gets a VM's actions"
            app.push_screen(DetailScreen(row, open_actions=True))
            await settle(pilot)
            await pilot.press("D")
            await settle(pilot)
            pane = app.screen
            shown = pane.query_one("#deploy-body").query("Static")
            return type(pane).__name__, "\n".join(
                str(getattr(w.render(), "plain", w.render())) for w in shown)

    pane, body = asyncio.run(press_d())

    assert pane == "DeployForm", f"D opened {pane}"
    # The four things the prompt never asked for.
    for section in ("NAME", "PLACEMENT", "datastore", "folder"):
        assert section in body, f"{section} missing from the form: {body[:200]}"


def test_the_deploy_forms_footer_survives_a_long_property_sheet():
    """Reported after the wizard was wired to `x D`: "it was missing the footer shortcut
    bar". `^S` is the only way to submit that form, so losing the footer loses the deploy.

    The pane was auto-height with an auto-height body, so a template with a dozen OVF
    properties grew the body until the shortcut bar was pushed past the bottom of the
    pane. A fixed height with `1fr` on the body, as every other tall pane here does.

    Driven with a template that declares enough properties to overflow — the demo's own
    has two, which is why the shared skeleton test passed while this was broken.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import config
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.deploy import DeployForm

    config.save(config.Config(templates={"zbox-13.6": config.Template(
        name="zbox-13.6", url="file:///x.ova",
        networks=[f"net-{n}" for n in range(4)],
        properties=[config.OvfProperty(key=f"guestinfo.field{n}", label=f"Field {n}")
                    for n in range(18)],
    )}))

    async def measure(size):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=size) as pilot:
            await settle(pilot)
            row = next(r for r in rows_for(app.session, "tpl") if r["name"] == "zbox-13.6")
            screen = DeployForm(app.session, {**row, "obj": None})
            app.push_screen(screen)
            await settle(pilot)
            pane = screen.query_one("#deploy").region
            hint = screen.query_one("#deploy-hint").region
            body = screen.query_one("#deploy-body").region
            return pane, hint, body

    for size in ((120, 40), (100, 30), (96, 26)):
        pane, hint, body = asyncio.run(measure(size))
        assert pane.y <= hint.y < pane.y + pane.height, (
            f"{size}: footer at {hint.y}, pane {pane.y}..{pane.y + pane.height - 1}")
        # On the bottom border rather than floating under the content.
        assert hint.y + hint.height >= pane.y + pane.height - 1, (
            f"{size}: footer at {hint.y} with the pane ending at {pane.y + pane.height}")
        # And the body scrolls instead of growing past it.
        assert body.y + body.height <= hint.y, f"{size}: the body overlaps the footer"


def _explorer_walk(node):
    out = []
    for child in node.children:
        out.append(child)
        out += _explorer_walk(child)
    return out


def test_a_rebuild_keeps_the_branches_the_operator_opened_and_closed():
    """Reported as "I cloned a VM and cannot see it in the tree". It was in the tree —
    inside a branch that had just snapped shut.

    The tree is rebuilt from scratch on every pushed change, and every rebuild reset the
    expansion to the defaults. On an estate where something changes every few seconds that
    is a tree nobody can read, and the object that prompted the rebuild is the one most
    likely to be hidden by it.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            screen = app.screen
            tree = screen.query_one("#tree")

            opened = next(n for n in _explorer_walk(tree.root)
                          if n.children and not n.is_expanded)
            opened.expand()
            # And close one that starts open, so both directions are covered.
            closed = next(n for n in _explorer_walk(tree.root)
                          if n.children and n.is_expanded and n.data
                          and n.data.get("tag") not in ("vc", "dc"))
            closed.collapse()
            await settle(pilot)

            screen.build()
            await settle(pilot)
            state = {(n.data or {}).get("moref"): n.is_expanded
                     for n in _explorer_walk(tree.root)}
            return state.get(opened.data["moref"]), state.get(closed.data["moref"])

    still_open, still_shut = asyncio.run(drive())

    assert still_open is True, "a rebuild closed a branch the operator had opened"
    assert still_shut is False, "a rebuild reopened a branch the operator had closed"


def test_a_rebuild_leaves_the_cursor_where_it_was():
    """The other half of the same complaint. A tree that jumps back to its first row every
    time anything changes on the vCenter is one you cannot read on a busy estate — and the
    object you were looking at is the one you lose."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            screen = app.screen
            tree = screen.query_one("#tree")
            for _ in range(6):
                await pilot.press("down")
                await pilot.pause()
            was = (tree.cursor_node.data or {}).get("moref")
            top = (tree._tree_lines[0].node.data or {}).get("moref")

            screen.build()
            await settle(pilot)
            return was, top, (tree.cursor_node.data or {}).get("moref")

    was, top, now = asyncio.run(drive())

    assert was and was != top, "the cursor never left the first row, so this proves nothing"
    assert now == was, f"the cursor moved from {was} to {now}"


def test_the_deploy_form_starts_from_the_templates_own_placement():
    """Asked for: the defaults should be the template's current settings.

    Every one of these is legitimate as a blank — "wherever the source is" is what a clone
    with no override does — but a form showing a dash for all of them makes the operator
    answer questions vCenter would have answered identically, and gives them nothing to
    compare a deliberate change against.
    """
    import asyncio
    from types import SimpleNamespace as N

    from tests.pilot import settle
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.deploy import DeployForm

    session = DemoSession()
    template = dict(next(r for r in inventory.rows_for(session, "tpl")))
    host = inventory.rows_for(session, "h")[0]
    store = inventory.rows_for(session, "ds")[0]
    template["runtime.host"] = N(_moId=host["moref"])
    # The template's own datastore, as the object reports it. Enough of a managed object
    # for the form to read: it asks for the devices and the vApp properties too, and a
    # stub missing either takes the whole pane down rather than one field.
    template["obj"] = N(datastore=[N(_moId=store["moref"])], runtime=N(host=None),
                        config=N(hardware=N(device=[]), vAppConfig=None))

    async def opened():
        app = ZcliApp(session)
        async with app.run_test(size=(120, 44)) as pilot:
            await settle(pilot)
            screen = DeployForm(session, template)
            app.push_screen(screen)
            await settle(pilot)
            return {
                "compute": screen.query_one("#deploy-compute").row,
                "datastore": screen.query_one("#deploy-datastore").value,
                "folder": screen.query_one("#deploy-folder").value,
                "networks": {src: field.value for src, field in screen.nets.items()},
            }

    shown = asyncio.run(opened())

    assert shown["compute"] and shown["compute"]["moref"] == host["moref"], shown["compute"]
    assert shown["datastore"] == store["name"], shown["datastore"]
    # The folder it already sits in, not the first one in the list.
    assert shown["folder"] == template["path"].rsplit("/", 1)[0], shown["folder"]
    # And each NIC starts on the network the template's own NIC is on.
    for source, chosen in shown["networks"].items():
        assert chosen == source, shown["networks"]


def test_the_choice_count_does_not_include_the_blank():
    """Reported: "2 to choose from" on a vCenter with one datastore — it was counting the
    "leave it alone" entry. A number an operator checks against the vCenter and does not
    find is worse than no number."""
    from zcli_vsphere.tui.widgets import Choice

    assert "to choose from" not in Choice("ds", ["", "NFS-01"]).render().plain
    assert "2 to choose from" in Choice("ds", ["", "one", "two"]).render().plain
    assert "3 to choose from" in Choice("ds", ["one", "two", "three"]).render().plain
    # One real option still says nothing: there is no choice to make.
    assert "to choose from" not in Choice("ds", ["only"]).render().plain


def test_a_vm_still_being_cloned_is_drawn_and_marked():
    """Reported twice: "I don't see a cloning VM in the explorer, it should show with a
    spinner". Three separate faults sat behind it, and the first two are why it was
    invisible rather than merely unmarked.

    Measured against a real clone: the destination is registered 2.4s in, at 40%, with no
    host yet — and the Hosts lens places a VM under its cluster *via its host*, so it fell
    through to its folder, which that lens does not draw. It is carried up to the
    datacenter now and the lens draws VMs there.

    vCenter offers no way to tie the destination to the task making it: the clone task
    belongs to the source, and the destination carries none. What it does lack is its
    instance uuid, assigned when the copy completes — that, with no host, is the mark.
    """
    from zcli_vsphere.objects import HIERARCHIES, being_created

    mid_clone = {"tag": "vm", "name": "clone-in-flight",
                 "path": "/dc/vm/templates/clone-in-flight"}
    assert being_created(mid_clone), "a registered-but-unfinished VM is not marked"

    # A finished VM has both, and is not marked whichever one is read.
    done = {"tag": "vm", "config.instanceUuid": "5018-...", "runtime.host": object()}
    assert not being_created(done)
    # Nor is anything that is not a VM: a host has neither field and would light up.
    assert not being_created({"tag": "h"})
    assert not being_created({"tag": "ds"})

    # And the lens has somewhere to draw it: without this the row is placed and dropped.
    assert "vm" in HIERARCHIES["hosts"]["dc"], "an unplaced VM has nowhere to be drawn"


def test_the_tree_marks_whatever_has_a_task_running_on_it():
    """The other half: an object with a task on it says so, with what and how far.

    A clone marks its *source*, because that is where vCenter puts the task — so this is
    what shows a template being copied, a VM being migrated, or a snapshot being taken.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.metrics import RunningTask
    from zcli_vsphere.tui.app import ZcliApp, env_of

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            screen = app.screen
            env = env_of(app.session)
            names = {r["moref"]: r["name"] for r in rows_for(app.session, "vm")}
            # Keyed by (environment, moref): a moref alone names one object per vCenter
            # and something else on the next one.
            drawn = next(key for key in screen._node_by_ref if key[1] in names)
            # (node, pad, leaf, extra) — the label is rebuilt from all four, so a
            # repaint keeps the indent the row was drawn with.
            before = screen._node_by_ref[drawn][0].label.plain

            screen._tasks_changed(env, [RunningTask(name="clone", target=names[drawn[1]],
                                                    state="running", progress=42,
                                                    user="me", entity=drawn[1])])
            await settle(pilot)
            during = screen._node_by_ref[drawn][0].label.plain

            screen._tasks_changed(env, [])
            await settle(pilot)
            return before, during, screen._node_by_ref[drawn][0].label.plain

    before, during, after = asyncio.run(drive())

    assert "clone" in during and "42%" in during, during
    assert "clone" not in after, "the marker outlived the task"
    assert after == before, f"the label did not come back: {before!r} -> {after!r}"


def test_two_vms_with_one_name_do_not_share_a_marker():
    """Reported from zcli-qa: two `zbox-duplicate` VMs, one storage vMotion, both spinning.

    Both were deployed from the same template into different folders, which vSphere allows
    — a VM's name is unique within its folder and nowhere else. Relocating one of them put
    `⠙ relocate 42%` on both rows for the whole four minutes, because the marker was
    matched on the name vCenter reports in `info.entityName` and nothing else.

    The moref is what tells them apart, and `metrics.entity_refs` is what fetches it
    without putting `info.entity` anywhere near the update filter.
    """
    import asyncio
    import dataclasses

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.metrics import RunningTask
    from zcli_vsphere.tui.app import ZcliApp, env_of

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            screen = app.screen
            env = env_of(app.session)

            rows = rows_for(app.session, "vm")
            original = next(r for r in rows if screen._key(r) in screen._node_by_ref)
            # The same VM name on the same vCenter, under a different parent — which is
            # what two deploys of one template into two folders produce.
            twin = dict(original)
            twin["moref"] = "vm-9999"
            twin["path"] = f"/twin{original['path']}"
            rows.append(twin)
            screen.build(quiet=True)
            await settle(pilot)

            def labels():
                return (screen._node_by_ref[screen._key(original)][0].label.plain,
                        screen._node_by_ref[screen._key(twin)][0].label.plain)

            relocate = RunningTask(name="relocate", target=original["name"],
                                   state="running", progress=42, user="me",
                                   entity=original["moref"])
            screen._tasks_changed(env, [relocate])
            await settle(pilot)
            named = labels()

            # And the half that has to keep working: a task whose entity could not be
            # read has only the name to go on, and marking both beats marking neither.
            screen._tasks_changed(env, [])
            await settle(pilot)
            screen._tasks_changed(env, [dataclasses.replace(relocate, entity="")])
            await settle(pilot)
            return named, labels()

    (marked, twin_label), (both_a, both_b) = asyncio.run(drive())

    assert "relocate" in marked, f"the VM being moved lost its marker: {marked!r}"
    assert "relocate" not in twin_label, (
        f"the other VM of the same name is spinning too: {twin_label!r}")
    assert "relocate" in both_a and "relocate" in both_b, (
        "a task with no entity moref should still mark by name")


def test_the_fixture_itself_reproduces_the_two_same_named_rows():
    """The demo estate carries the case, so it cannot quietly stop being covered.

    `zbox-duplicate` is two VMs on `zcli-qa` — one name in two folders, which the lab holds
    on purpose — and the reconfigure runs on one of them. The other tests here build a
    `RunningTask` by hand to reach the moref path; this one uses the estate's own tasks, so
    a change that stopped threading `entity` through would fail here rather than passing
    everything and silently going back to matching on names.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ExplorerScreen, ZcliApp, env_of

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            # Templates are drawn in the VMs lens and not in Hosts & Clusters, and both
            # objects have to be on screen for this to prove anything.
            app.switch_screen(ExplorerScreen(lens="vms"))
            await settle(pilot)
            screen = app.screen

            both = [r for r in rows_for(app.session, "vm") if r["name"] == "zbox-duplicate"]
            assert len(both) == 2, "the estate stopped carrying the two same-named rows"
            running = next(t for t in app.session.tasks() if t.name == "reconfigVM")
            source = next(r for r in both if r["moref"] == running.entity)
            copy = next(r for r in both if r["moref"] != running.entity)

            screen._tasks_changed(env_of(app.session), app.session.tasks())
            await settle(pilot)
            return (screen._node_by_ref[screen._key(source)][0].label.plain,
                    screen._node_by_ref[screen._key(copy)][0].label.plain)

    marked, other = asyncio.run(drive())

    assert "reconfigVM" in marked, f"the object the task runs on lost its marker: {marked!r}"
    assert "reconfigVM" not in other, (
        f"the other object of the same name is marked too: {other!r}")


def test_every_fixture_task_names_the_object_it_runs_on():
    """A task with no moref falls back to matching by name, which is the bug.

    The fixture used to name objects that did not exist — invented targets read fine in the
    Tasks pane, because that column is text — so nothing in demo mode ever exercised the
    identity this all turns on.
    """
    from zcli_vsphere.demo import TASKS

    missing = [task.name for task in TASKS if not task.entity]
    assert not missing, f"fixture tasks with no entity moref: {missing}"


def test_a_task_on_one_vcenter_does_not_mark_another():
    """Two connected environments, two watchers, one map — and the last one wrote it.

    Every watcher called `_tasks_changed` with its own vCenter's tasks and replaced the
    whole map, so a busy object on the first environment lost its marker the moment the
    second reported anything. And a moref means nothing outside the estate it came from:
    two real vCenters number their objects the same way, so one estate's `vm-51` would
    have marked the other's.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.metrics import RunningTask
    from zcli_vsphere.tui.app import ZcliApp, env_of

    async def drive():
        first, second = DemoSession(), DemoSession()
        second.env = second.env.model_copy(update={"name": "second"})
        app = ZcliApp(first)
        app.sessions[env_of(second)] = second
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            screen = app.screen
            row = next(r for r in rows_for(first, "vm")
                       if screen._key(r) in screen._node_by_ref)
            relocate = RunningTask(name="relocate", target=row["name"], state="running",
                                   progress=42, user="me", entity=row["moref"])

            def label():
                return screen._node_by_ref[screen._key(row)][0].label.plain

            screen._tasks_changed(env_of(first), [relocate])
            await settle(pilot)
            # The second vCenter reports afterwards, with nothing running on it.
            screen._tasks_changed(env_of(second), [])
            await settle(pilot)
            survived = label()

            # And the other direction: the *second* vCenter reporting a task that carries
            # the first's moref and the first's name must reach nothing here.
            screen._tasks_changed(env_of(first), [])
            screen._tasks_changed(env_of(second), [relocate])
            await settle(pilot)
            return survived, label()

    survived, elsewhere = asyncio.run(drive())

    assert "relocate" in survived, f"a quiet vCenter erased another's marker: {survived!r}"
    assert "relocate" not in elsewhere, (
        f"another vCenter's task marked this estate's row: {elsewhere!r}")


def test_collapsing_a_branch_on_one_vcenter_leaves_the_other_open():
    """The same identity rule, on what the operator opened and closed by hand.

    Two real estates number their folders alike — the demo fixture renumbers its second
    vCenter on purpose, so the collision is built here rather than found — and a tree
    holding `group-v22` in a set with no vCenter beside it closed both. The cursor,
    restored by moref alone, could land on the other estate's object after a rebuild for
    the same reason.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp, env_of

    async def drive():
        first, second = DemoSession(), DemoSession()
        second.env = second.env.model_copy(update={"name": "second"})
        app = ZcliApp(first)
        app.sessions[env_of(second)] = second
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            screen = app.screen
            node, key = next((node, key) for key, (node, _p, leaf, _e)
                             in screen._node_by_ref.items()
                             if not leaf and node.is_expanded and key[0] == env_of(first))

            node.collapse()
            await settle(pilot)
            screen.build(quiet=True)
            await settle(pilot)

            # The other vCenter's object wearing the same moref, which is what a second
            # real estate hands you.
            elsewhere = {**(node.data or {}), "_session": second}
            return (screen._node_by_ref[key][0].is_expanded,
                    screen._starts_open(elsewhere),
                    screen._key(elsewhere) == screen._key(node.data))

    closed_here, open_there, same_key = asyncio.run(drive())

    assert not closed_here, "the branch reopened on the vCenter it was closed on"
    assert open_there, "closing a branch closed the same moref on another vCenter"
    assert not same_key, "two vCenters' objects must never share a key"


def test_a_vm_with_no_host_is_drawn_in_its_cluster_not_beside_the_datacenter():
    """Reported: the cloning VM showed up in the wrong place in Hosts & Clusters.

    It had nowhere better to go — the lens places a VM through its host, and a clone has
    none for the length of the copy. But it knows its *pool* from the start, and the pool
    knows its cluster, which is where it will be running in a minute. Beside the
    datacenter and then jumping is worse than in the right place from the start.
    """
    import asyncio
    from types import SimpleNamespace as N

    from tests.pilot import settle
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def placed():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            screen = app.screen
            cluster = inventory.rows_for(app.session, "cl")[0]
            pool = next(r for r in inventory.rows_for(app.session, "rp")
                        if r["path"].startswith(cluster["path"] + "/"))
            inventory.rows_for(app.session, "vm").append({
                "moref": "vm-9999", "name": "clone-in-flight", "tag": "vm",
                "path": "/mgmt-domain-dc01/vm/zcli-templates/clone-in-flight",
                "runtime.host": None, "resourcePool": N(_moId=pool["moref"]),
            })
            index = screen._index(app.session)
            inside = {cluster["moref"], pool["moref"]}
            datacenters = {r["moref"] for r in inventory.rows_for(app.session, "dc")}
            return inside, datacenters, [
                parent for parent, kids in index.children.items()
                if any(k["moref"] == "vm-9999" for k in kids)]

    inside, datacenters, where = asyncio.run(placed())

    # In the cluster it is being made in — under the cluster itself where the pool is the
    # cluster's own root and hidden, or under that pool where it is a real one. Either is
    # the right subtree; beside the datacenter is what it used to be, and is not.
    assert where and set(where) <= inside, f"drawn under {where}"
    assert not set(where) & datacenters, "still drawn beside the datacenter"


def test_the_marker_on_a_vm_being_created_keeps_turning():
    """Reported: the spinner was frozen in the Hosts view and animated on the template.

    The template is the clone's *source*, so it has a task and was repainted on the timer.
    The copy has no task naming it — that is the whole difficulty — so keying the repaint
    on the busy map alone left its spinner on whichever frame it was first drawn with.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp

    async def frames():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 40)) as pilot:
            await settle(pilot)
            screen = app.screen
            # A row mid-creation, drawn: no uuid and no host.
            row = dict(rows_for(app.session, "vm")[0])
            row.update({"moref": "vm-9999", "name": "clone-in-flight",
                        "runtime.host": None, "config.instanceUuid": None})
            node, pad, leaf, extra = next(iter(screen._node_by_ref.values()))
            screen._node_by_ref = {screen._key(row): (node, pad, leaf, extra)}
            node.data = row
            screen._creating = True

            seen = set()
            for _ in range(40):
                screen._repaint_busy()
                await pilot.pause()
                seen.update(c for c in node.label.plain if c in "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏")
            return seen

    assert len(asyncio.run(frames())) > 1, "the spinner never moved"


def test_the_global_keys_work_from_every_screen():
    """Asked for: Ctrl+E and Ctrl+T should work everywhere.

    They did not. A binding on the app is only reached when nothing above it wanted the
    key, so every modal swallowed them — the actions pane, the help overlay, the deploy
    form — and the Search view's filter box took Ctrl+E for itself. Which is exactly the
    set of screens somebody reaches for the environment manager *from*.

    Ctrl+K is in here too: it had the same fault and the same fix, and three keys
    advertised as global should not be global in different amounts.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp

    async def reachable():
        from zcli_vsphere.tui.deploy import DeployForm
        from zcli_vsphere.tui.detail import DetailScreen, PromptScreen
        from zcli_vsphere.tui.help import HelpScreen

        wrong = []
        for key, expected in (("ctrl+e", "EnvScreen"), ("ctrl+t", "TemplateScreen"),
                              ("ctrl+k", "PaletteScreen")):
            app = ZcliApp(DemoSession())
            async with app.run_test(size=(120, 44)) as pilot:
                await settle(pilot)
                vm = rows_for(app.session, "vm")[0]
                tpl = rows_for(app.session, "tpl")[0]
                panes = {
                    "explorer": None,
                    "actions": DetailScreen(vm, open_actions=True),
                    "help": HelpScreen(),
                    # The two with a text field in them: an Input takes almost every key,
                    # which is what made Ctrl+E unreachable from the Search view.
                    "prompt": PromptScreen("how many?"),
                    "deploy": DeployForm(app.session, tpl),
                }
                for name, screen in panes.items():
                    if screen is not None:
                        app.push_screen(screen)
                        await settle(pilot)
                    await pilot.press(key)
                    await settle(pilot)
                    if type(app.screen).__name__ != expected:
                        wrong.append(f"{key} from {name}: {type(app.screen).__name__}")
                    while len(app.screen_stack) > 2:
                        app.pop_screen()
                        await settle(pilot)
        return wrong

    wrong = asyncio.run(reachable())
    assert not wrong, f"the global keys did not work: {wrong}"


def test_the_events_pane_shows_each_event_once():
    """Guards the class of bug the paged read introduced.

    Reading more events than one call allows means several calls, and a collector that
    does not advance answers the second with the first page again. The real one advances;
    the demo's did not, and the pane quietly listed everything twice — which a reader has
    no way to distinguish from a vCenter that logged it twice.
    """
    from zcli_vsphere import ops
    from zcli_vsphere.demo import EVENTS, DemoSession

    got = ops.recent_events(DemoSession(), entity=None, limit=len(EVENTS) * 3)

    assert len(got) == len(EVENTS), f"{len(got)} events from a fixture holding {len(EVENTS)}"
    messages = [item["message"] for item in got]
    assert len(set(messages)) == len(messages), "an event is listed more than once"


def _paged_events(keys=(), *, history=500, size=(120, 24)):
    """The events pane over a fixture with more history than one page."""
    import asyncio

    from textual.widgets import Static

    from tests.pilot import settle
    from zcli_vsphere import ops
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import EventScreen

    asked: list[int] = []

    def events(_session, _entity, limit):
        asked.append(limit)
        return [{"time": None, "user": "root", "type": "Info",
                 "message": f"event {n}"} for n in range(min(limit, history))]

    async def run():
        import pytest

        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(ops, "recent_events", events)
        try:
            app = ZcliApp(DemoSession())
            async with app.run_test(size=size) as pilot:
                screen = EventScreen(app.session, vcenter_row(app.session))
                app.push_screen(screen)
                await settle(pilot)
                for key in keys:
                    await pilot.press(key)
                    await settle(pilot)
                    # `end` scrolls with an animation, and the pane asks for another page
                    # only once it has arrived. Settling does not cover that — an animation
                    # is not a worker — and Textual has the wait for it, which is the whole
                    # of what is needed here. A hand-rolled `while scroll_y < max_scroll_y`
                    # stood here and could never succeed: arriving at the bottom loads
                    # another page, which moves `max_scroll_y` further away. It ran to its
                    # three-second deadline on seven of the eleven presses in this file.
                    await pilot.wait_for_scheduled_animations()
                    await settle(pilot)
                return {
                    "asked": asked,
                    "limit": screen.limit,
                    "items": len(screen._items),
                    "title": app.screen.query_one("#events-title", Static).render().plain,
                    "body": app.screen.query_one("#events-body"),
                    "screen": screen,
                }
        finally:
            monkeypatch.undo()

    return asyncio.run(run())


def test_the_events_pane_reads_another_page_on_demand():
    """Asked for: a way to raise the events pane's forty from inside the TUI.

    `+` and `-` step the amount of what you are looking at in the log viewer and in
    Settings; here that amount is events, so they are the same two keys. A ladder of round
    numbers rather than doubling, because the number is read off a footer and picked —
    `500` is a decision where `640` is arithmetic.
    """
    from zcli_vsphere.config import EVENT_PAGE_MIN
    from zcli_vsphere.tui.detail import EventScreen

    first = _paged_events(history=5000)
    assert first["limit"] == EVENT_PAGE_MIN and first["items"] == EVENT_PAGE_MIN
    assert first["asked"] == [EVENT_PAGE_MIN], first["asked"]
    # The pane says what it has and that there is more — a pane that pages silently is
    # indistinguishable from an object that stopped happening a hundred events ago.
    assert f"{EVENT_PAGE_MIN} read" in first["title"] and "+ for more" in first["title"]

    more = _paged_events(["plus", "plus"], history=5000)
    assert more["limit"] == EventScreen.STEPS[2], more["limit"]
    assert more["items"] == EventScreen.STEPS[2]
    assert more["asked"] == [100, 250, 500], more["asked"]

    # `-` narrows what is shown without going back to the vCenter: the events are already
    # in hand, and a round trip to show fewer of them would be a round trip for nothing.
    fewer = _paged_events(["plus", "minus"], history=5000)
    assert fewer["limit"] == EVENT_PAGE_MIN and fewer["items"] == EVENT_PAGE_MIN
    assert fewer["asked"] == [100, 250], f"showing fewer cost a read: {fewer['asked']}"
    # And it stops at the floor rather than stepping below it: a hundred is the smallest
    # page this pane offers, not merely the one it starts on.
    floor = _paged_events(["minus", "minus"], history=5000)
    assert floor["limit"] == EVENT_PAGE_MIN and floor["asked"] == [EVENT_PAGE_MIN]


def test_an_object_with_little_history_says_so_rather_than_offering_more():
    """A read that comes back short is the end of the history. Without noticing that, the
    footer offers more forever and every scroll to the bottom re-reads a bottom that
    cannot move."""
    from zcli_vsphere.config import EVENT_PAGE_MIN

    little = _paged_events(history=12)

    assert little["items"] == 12
    assert "all 12" in little["title"], little["title"]
    assert "+ for more" not in little["title"]

    # And the key is inert rather than merely fruitless: no second read at all.
    pressed = _paged_events(["plus", "plus"], history=12)
    assert pressed["asked"] == [EVENT_PAGE_MIN], (
        f"it kept asking a vCenter with nothing left: {pressed['asked']}")


def test_scrolling_to_the_bottom_loads_the_next_page():
    """The gesture somebody makes anyway, doing what the key does — which is the whole
    point of the request: pagination you do not have to know a keystroke for.

    Driven by scrolling the real container rather than by calling the handler, because the
    thing worth testing is that Textual tells us at all.
    """
    # `end` is the scroll container's own key for "take me to the bottom", so this is a
    # reader scrolling rather than a handler being called.
    from zcli_vsphere.config import EVENT_PAGE_MIN

    state = _paged_events(["end"], history=5000)
    assert state["body"].max_scroll_y > 0, "the fixture fits on one screen — proves nothing"
    assert len(state["asked"]) > 1, (
        f"scrolling to the end asked for nothing more: {state['asked']}")
    assert state["limit"] > EVENT_PAGE_MIN, state["limit"]

    # An object whose history is exhausted does not re-read on every arrival at a bottom
    # that cannot move.
    quiet = _paged_events(["end", "end"], history=12)
    assert quiet["asked"] == [EVENT_PAGE_MIN], quiet["asked"]


def test_the_page_size_is_a_setting():
    """For anybody who always wants more than forty: set it once rather than pressing a
    key every time the pane opens. F10, with the rest of the preferences."""
    from zcli_vsphere.config import EVENT_PAGE_MIN, Settings
    from zcli_vsphere.tui.settings import OPTIONS

    assert Settings().event_page == EVENT_PAGE_MIN == 100
    entry = next((o for o in OPTIONS if o.attr == "event_page"), None)
    assert entry is not None, "the page size is not in the settings pane"
    assert entry.lo == EVENT_PAGE_MIN, "the pane offers a page smaller than the floor"
    # It used to say `[v]` — the key that opens the events pane from a *detail page*,
    # which does nothing in the settings pane, so it read as a broken shortcut rather than
    # as one belonging elsewhere. The label names the pane instead.
    assert "Events pane" in entry.label, "the setting does not say which pane it governs"
    assert "[v]" not in entry.label, "the dead key hint is back"

    # Reported: forty is too small to be a choice. A config written before the floor
    # existed still says 40, and honouring it would leave the people who never touched
    # the setting on exactly the number that was reported.
    assert Settings(event_page=40).event_page == EVENT_PAGE_MIN
    assert Settings(event_page=250).event_page == 250, "a larger choice is still a choice"


def _nic_pane(keys=(), *, networks=("VM Network", "mgmt-domain-cl01-vds01-pg-vm-mgmt", "zpod-trunk"),
              on="VM Network"):
    """The NIC pane over a stub VM, and what it asked the vCenter to do."""
    import asyncio

    import pytest

    from tests.pilot import settle
    from zcli_vsphere import ops, pageview
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.nics import NicScreen

    applied: list[tuple[str, str]] = []

    def set_network(_session, _vm, nic, network_obj, connect=None):
        applied.append((nic, network_obj["name"]))
        return {"nic": nic, "network": network_obj["name"]}

    cards = [pageview.Nic(label="nic0", mac="00:50:56:98:0a:82", network=on,
                          kind="dvpg", connected=True),
             pageview.Nic(label="nic1", mac="00:50:56:98:0a:83", network="mgmt-domain-cl01-vds01-pg-vm-mgmt",
                          kind="std", connected=False)]
    targets = [{"name": name, "moref": f"pg-{i}", "obj": {"name": name},
                "_kind": "dvpg", "_vlan": "0", "_switch": "DSwitch"}
               for i, name in enumerate(networks)]

    async def run():
        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(pageview, "vm_nics", lambda session, vm: list(cards))
        monkeypatch.setattr(pageview, "reachable_networks", lambda session, row: list(targets))
        monkeypatch.setattr(ops, "set_network", set_network)
        try:
            app = ZcliApp(DemoSession())
            async with app.run_test(size=(120, 30)) as pilot:
                # A row with a live object on it: the pane refuses to reconfigure a VM
                # assembled from the cache alone, which is right and would make this test
                # pass for the wrong reason.
                row = {**rows_for(app.session, "vm")[0], "obj": object()}
                screen = NicScreen(app.session, row)
                app.push_screen(screen)
                await settle(pilot)
                for key in keys:
                    await pilot.press(key)
                    await settle(pilot)
                # Everything read from the live app is read *here*: outside this block
                # the screen is no longer composed and `query_one` finds nothing, which
                # reads as a missing widget rather than as a closed app.
                box = screen.query_one("#nics-filter")
                return {"applied": applied, "screen": screen,
                        "body": screen._body().plain,
                        "title": screen._title(),
                        "filter_shown": box.display,
                        "filter_focused": app.focused is box,
                        "notes": [str(n.message) for n in app._notifications]}
        finally:
            monkeypatch.undo()

    return asyncio.run(run())


def test_the_nic_pane_lists_every_adapter_with_its_mac_and_network():
    """Asked for: a pane on `x` showing every NIC with its MAC and the portgroup it is on.

    The MAC is on the row because it is what the other end of the problem is named by — a
    DHCP lease, a firewall rule and a switch port all know the NIC by its MAC and none of
    them know it as `nic0`.
    """
    state = _nic_pane()

    assert "nic0" in state["body"] and "nic1" in state["body"]
    assert "00:50:56:98:0a:82" in state["body"], "the MAC is not on the row"
    assert "VM Network" in state["body"] and "mgmt-domain-cl01-vds01-pg-vm-mgmt" in state["body"]
    # Connected or not is part of "what is this leg doing", and it differs per NIC here.
    assert "connected" in state["body"] and "disconnected" in state["body"]
    assert state["applied"] == [], "listing the NICs reconfigured something"


def test_the_nic_pane_offers_the_networks_the_host_can_see_and_applies_one():
    """The second half of the same sentence: this NIC goes on that portgroup.

    Enter chooses in both halves — on a NIC it opens the portgroups, on a portgroup it
    applies — because the same key doing the same thing at each step is what makes a
    two-stage pane read as one decision.
    """
    listing = _nic_pane(["enter"])
    assert "connect to" in listing["title"], listing["title"]
    for name in ("VM Network", "mgmt-domain-cl01-vds01-pg-vm-mgmt", "zpod-trunk"):
        assert name in listing["body"], f"{name} is not offered"
    # Which one it is on now is marked rather than described: a sentence at the end of a
    # row of facts is read as another fact.
    from zcli_vsphere import theme

    # The mark every chooser uses: the arrow at the end of the row, then the adapter.
    marked = [line for line in listing["body"].splitlines() if "←" in line]
    assert len(marked) == 1 and "VM Network" in marked[0], listing["body"]
    assert "on this one now" not in listing["body"]
    assert theme.ON not in listing["body"], "the green dot gave way to the arrow"

    # The cursor starts on the current network, so `down` is the first different one.
    moved = _nic_pane(["enter", "down", "enter"])
    assert moved["applied"] == [("nic0", "mgmt-domain-cl01-vds01-pg-vm-mgmt")], moved["applied"]


def test_moving_a_nic_to_the_network_it_is_already_on_does_nothing():
    """A reconfigure that changes nothing still takes a task, a lock and a line in the
    vCenter's event log — and tells the operator something happened when nothing did."""
    same = _nic_pane(["enter", "enter"])

    assert same["applied"] == [], "it reconfigured the VM onto the network it was on"
    assert any("already on" in note for note in same["notes"]), same["notes"]


def test_the_nic_pane_offers_no_portgroup_the_host_cannot_reach():
    """The list is the host's, not the vCenter's. A portgroup on a switch this host is not
    attached to is accepted by `ReconfigVM_Task` and then leaves the guest on a network
    with no uplink — and an uplink portgroup is worse, since it is on every host's list
    and is never somewhere a VM goes.
    """
    import inspect

    from zcli_vsphere import pageview

    source = inspect.getsource(pageview.reachable_networks)
    assert "_uplink" in source, "uplink portgroups are still offered"
    assert 'rows_for(session, "h")' in source, "the list is not scoped to the VM's host"

    empty = _nic_pane(["enter"], networks=())
    assert "no portgroup" in empty["body"], empty["body"]


def test_the_portgroup_list_is_something_you_type_at():
    """Asked for: the portgroup list should be a filterable list, open by default, so the
    name can just be typed.

    A host with forty portgroups is the normal case and the name is the thing already
    known, so arrowing through them is the wrong gesture. The box opens focused with the
    list; typing narrows it, the cursor lands on the first match, and Enter takes it.
    """
    opened = _nic_pane(["enter"], networks=("VM Network", "mgmt-domain-cl01-vds01-pg-vm-mgmt", "zpod-trunk"))
    assert opened["filter_shown"], "the filter box is not shown with the list"
    assert opened["filter_focused"], "typing would not reach the filter"

    # And it is not in the way when the pane is showing the NICs.
    shut = _nic_pane()
    assert not shut["filter_shown"]

    typed = _nic_pane(["enter", *"trunk"])
    assert "zpod-trunk" in typed["body"]
    assert "VM Network" not in typed["body"], "the filter kept something it should not"
    # What was hidden, not only what is left.
    assert "1 of 3" in typed["title"], typed["title"]

    # Enter takes the first match, which is where the cursor went when the list narrowed.
    chosen = _nic_pane(["enter", *"trunk", "enter"])
    assert chosen["applied"] == [("nic0", "zpod-trunk")], chosen["applied"]

    # The cursor has to *move* when the list narrows, not merely be in range by luck: the
    # pane opens on the network the NIC is already on — the third row here — and a filter
    # matching only the first would otherwise index past the end of what is on screen.
    narrowed = _nic_pane(["enter", *"network", "enter"], on="zpod-trunk")
    assert narrowed["applied"] == [("nic0", "VM Network")], narrowed["applied"]

    # A filter matching nothing says so rather than showing an empty pane.
    nothing = _nic_pane(["enter", *"zzz"])
    assert "nothing matches" in nothing["body"]

    # And escape steps back to the NICs rather than closing the pane: with the box
    # focused there is no bare letter to spare, and stepping back is what the key means
    # in every other two-stage thing here.
    back = _nic_pane(["enter", "escape"])
    assert back["screen"].picking is None
    assert "network adapters" in back["title"], back["title"]


def test_a_detail_page_stays_within_its_round_trip_budget():
    """The rule this tool is built on, as a number rather than as an argument.

    Every page is meant to be one batched read plus, at most, a small named set of extra
    calls for the things the collector cannot batch. That has held by review and by
    reading the log line each page prints — and it slipped anyway: the host page quietly
    grew a partition read when the device counts landed, which is 1.4 s on a 26-drive
    host and was noticed by hand.

    A budget makes the next one a decision. Raising a number here is fine; raising it
    without noticing is what this prevents.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for, vcenter_row
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    # Per type, the number of collector calls building the page is allowed to make.
    # Deliberately tight: the demo answers instantly, so anything here is a *shape*
    # difference rather than a slow vCenter.
    # Measured, then rounded up a little. A datastore page is the dearest because it
    # decomposes the space per VM and asks vSAN about the disk groups; the vCenter page
    # walks every type to summarise the estate. `vm`, `cl` and `tpl` cost nothing at all:
    # everything they draw is on the row the explorer already had.
    # `cl` was 2 while the fixture's cluster row carried `summary: None` and four `None`
    # hosts — the load block and the VM list both bailed out before reading anything, so
    # the page cost nothing because half of it was never drawn. A recorded cluster carries
    # both, and the three reads are one memoised `rows_for("h")` on a real session.
    # `ds` went 18 → 21 when the fixture's cluster gained its `configurationEx`. Nothing
    # about the page changed: the vSAN section reads `vsanConfigInfo` off the cluster, the
    # recording had none, so the whole block returned before its health and disk-balance
    # reads — on a real vCenter those three calls have always been made, and the budget
    # was measured against a fixture that could not reach them.
    # `cl` went 4 → 5 when the per-host table gained the HA mark and the uptime beside
    # each name: they are on the host rows, the metrics roll-up carries neither, so the
    # table reads the hosts once more. Cached on a real session — the same read the load
    # block already made — and counted here because this harness counts every way in.
    # `vm` went 2 → 3 for a VM with a *connected ISO*: a mounted ISO only pins the VM when
    # its datastore is local, so the page reads the datastore inventory once to tell shared
    # from local rather than print the old blanket, and wrong, "pins this VM to its host".
    # Lazy — a VM with no CD, or a client device, never makes the read — but the fixture's
    # first VM carries an ISO, so the measured worst case is 3.
    # `tpl` went 2 → 3 the same way `vm` did, and for the same reason: a template is drawn
    # by the VM detail page, and the first one in the fixture now carries a connected ISO,
    # so the page reads the datastore inventory once to tell a shared ISO from a local one.
    BUDGET = {"vm": 3, "h": 5, "cl": 5, "ds": 21, "pg": 9, "va": 4, "rp": 8, "vc": 14,
              "tpl": 3, "pod": 4}

    class _Counted(DemoSession):
        """A demo session that remembers how often it was asked for anything.

        Every way in is counted, not just `collect`: the fixture answers most reads out of
        its own cache, so counting the collector alone made this test pass at zero for
        every page — a budget nothing could exceed. `cached` is the call a page makes to
        get a type's rows, and it is the one that turns into a `RetrievePropertiesEx`
        against a real vCenter.
        """

        def __init__(self):
            super().__init__()
            self.calls = 0

        def cached(self, tag, builder=None):
            self.calls += 1
            return super().cached(tag, builder)

        def collect(self, *args, **kwargs):
            self.calls += 1
            return super().collect(*args, **kwargs)

        def collect_for(self, *args, **kwargs):
            self.calls += 1
            return super().collect_for(*args, **kwargs)

    async def cost(tag: str) -> int:
        session = _Counted()
        app = ZcliApp(session)
        async with app.run_test(size=(140, 40)) as pilot:
            await settle(pilot)
            row = (vcenter_row(session) if tag == "vc" else
                   (rows_for(session, tag) or [None])[0])
            if row is None:
                return -1
            session.calls = 0
            app.push_screen(DetailScreen(row))
            await settle(pilot)
            return session.calls

    over = {}
    for tag, budget in BUDGET.items():
        spent = asyncio.run(cost(tag))
        if spent < 0:
            continue
        if spent > budget:
            over[tag] = f"{spent} > {budget}"
    assert not over, (
        "these pages cost more collector calls than their budget: " + repr(over)
        + " — if the extra read is deliberate, raise the number here and say why")


def test_a_page_waiting_on_the_vcenter_spins_rather_than_saying_so_in_prose():
    """A host page paints what it knows immediately and fills the rest from a worker. The
    gap used to be announced with `reading the rest from the vCenter…` in grey — prose, in
    the one place where every other pane in this app shows the same spinner.

    So: the app's own `Spinner`, inline, where the next block will appear, and gone the
    moment the worker paints.
    """
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen
    from zcli_vsphere.tui.widgets import Spinner

    session = DemoSession()
    row = next(r for r in session.cached("h"))  # `h` is the host tag in this app

    async def drive():
        app = ZcliApp(session)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            screen = DetailScreen(row)
            # The fixture answers instantly, so the worker is held back to leave the page
            # in the state a real vCenter puts it in for a second or two.
            screen._build = lambda: None
            app.push_screen(screen)
            await pilot.pause()

            spinner = screen.query_one("#stillloading", Spinner)
            painted = screen.query_one("#info").render()
            waiting = (spinner.display,
                       painted.plain if hasattr(painted, "plain") else str(painted))

            # And what the worker does when it lands.
            screen._paint(screen._sections())
            await pilot.pause()
            return waiting, spinner.display

    (spinning, shown), after = asyncio.run(drive())

    assert spinning, "nothing said the page was still filling in"
    assert "reading the rest" not in shown, "the sentence is back"
    assert shown.strip(), "the fast half was not painted"
    assert not after, "the spinner outlived the answer"


def test_the_palette_takes_most_of_a_wide_terminal():
    """Asked for: 85% of the available space, whatever that is.

    It was 86 fixed columns, under `.pane-modal`'s shared 96-column ceiling — a rule that
    is right for a form over a page you are still reading, and wrong for the one pane that
    *is* the page: it lists inventory paths, and on a wide terminal it truncated them while
    leaving half the screen empty.
    """
    import asyncio

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def width_at(columns: int) -> int:
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(columns, 30)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+k")
            await pilot.pause()
            return app.screen.query_one("#palette").size.width

    for columns in (80, 100, 160, 220):
        got = asyncio.run(width_at(columns))
        share = got / columns
        assert 0.78 <= share <= 0.88, f"at {columns} columns the palette took {share:.0%}"
        # And the point of the change: it keeps growing past where it used to stop.
        if columns >= 160:
            assert got > 96, f"still capped at {got} columns on a {columns}-column terminal"


def test_a_list_view_draws_bars_at_the_width_you_set():
    """Reported against the Storage tab: F10's bar width did nothing there.

    It reached the detail pages and the CLI, and every list view — Storage, Networks,
    Hosts, VMs — sized its bars from the column's declared width instead, which is the one
    number a setting cannot move. Those four are exactly where a usage bar *is* the column.

    Auto means what it means on the command line: as much of the terminal as there is to
    spend, up to the point where a bar stops being readable. It used to mean the column's
    declared width — fifteen or sixteen cells, chosen against an 80-column terminal — so a
    230-column window drew the same eleven-cell bar as a laptop with the rest of the row
    empty beside it, which is what got this reported a second time.
    """
    import asyncio
    import re

    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def bar_at(columns: int, *, auto: bool, width: int) -> tuple[int, int]:
        app = ZcliApp(DemoSession())
        app.settings = app.settings.model_copy(
            update={"auto_bars": auto, "bar_width": width})
        async with app.run_test(size=(columns, 30)) as pilot:
            await pilot.pause()
            await pilot.press("3")          # Storage
            await pilot.pause()
            table = app.screen.query_one("#rows")
            cell = next(c.plain for c in table.get_row_at(0)
                        if hasattr(c, "plain") and "█" in c.plain)
            return (len(re.sub(r"[^█░]", "", cell)),
                    sum(col.width for col in table.columns.values()))

    from zcli_vsphere.theme import BAR_MAX

    narrow_auto, _ = asyncio.run(bar_at(80, auto=True, width=10))
    wide_auto, wide_used = asyncio.run(bar_at(230, auto=True, width=10))
    assert wide_auto > narrow_auto, (
        f"a 230-column terminal drew the same {wide_auto}-cell bar as an 80-column one")
    assert wide_auto == BAR_MAX, f"auto stopped at {wide_auto} of a possible {BAR_MAX}"
    assert wide_used <= 230, "the table was pushed off the terminal"

    for columns in (100, 160):
        for wanted in (8, 24):
            cells, used = asyncio.run(bar_at(columns, auto=False, width=wanted))
            assert cells == wanted, (
                f"asked for {wanted} cells at {columns} columns and got {cells}")
            assert used <= columns, "the table was pushed off the terminal to fit the bar"

    # A number you set is a ceiling as well as a floor: it does not creep upwards with the
    # terminal the way auto does.
    assert asyncio.run(bar_at(230, auto=False, width=12))[0] == 12

    # And a width the terminal cannot hold shrinks rather than overruns.
    squeezed, used = asyncio.run(bar_at(80, auto=False, width=40))
    assert squeezed < 40 and used <= 80, (squeezed, used)


def test_the_view_bar_switches_on_a_click():
    """Rows respond to a mouse everywhere in this app, so a bar of names that did not was a
    row of things that look like buttons and are not.

    Every tag, from more than one screen, plus the two cases that must do nothing: the tag
    you are already on, and the gap between them.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def click(target: str, *, start_on: str = "", gap: bool = False):
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()
            if start_on:
                await pilot.press(str([t for t, _l in _VIEWS].index(start_on) + 1))
                await pilot.pause()
            bar = app.screen.query_one("#viewbar")
            start, end, _t = next(hit for hit in bar._hit if hit[2] == target)
            await pilot.click("#viewbar", offset=(end if gap else start + 1, 0))
            await settle(pilot)
            return type(app.screen).__name__, getattr(app.screen, "tag", None)

    from zcli_vsphere.tui.widgets import VIEW_BAR as _VIEWS

    assert asyncio.run(click("ds")) == ("ListScreen", "ds")
    assert asyncio.run(click("pg")) == ("ListScreen", "pg")
    assert asyncio.run(click("tasks"))[0] == "TaskScreen"
    assert asyncio.run(click("alarms"))[0] == "AlarmScreen"
    assert asyncio.run(click("search"))[0] == "SearchScreen"
    # And back, from a view rather than from the explorer.
    assert asyncio.run(click("explorer", start_on="ds"))[0] == "ExplorerScreen"

    # The tag you are on: no reload, no flicker, nothing.
    assert asyncio.run(click("explorer")) == ("ExplorerScreen", None)
    # The gap after a tag belongs to nobody.
    assert asyncio.run(click("ds", gap=True))[0] == "ExplorerScreen"


def _settings_text(screen) -> str:
    from textual.widgets import Static

    return screen.query_one("#settings-text", Static).render().plain


def test_the_settings_pane_adjusts_with_the_arrows_and_lists_the_values_on_enter():
    """Four things asked for at once, all about the same pane.

    The arrows adjust the value under the cursor — a control drawn `‹ 200 ›` says which way
    it goes, and pointing that way did something else. Stepping walks the values worth
    having rather than counting by twos: a page size of 100 nudged two events at a time is
    arithmetic, not a control. Enter offers the same list. And the preview belongs to the
    settings it previews, instead of drawing type icons and a usage bar under the Tasks
    column list where they illustrate nothing.
    """
    import asyncio

    from textual.widgets import Static

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.settings import SettingsScreen, tabs

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 34)) as pilot:
            await pilot.pause()
            app.push_screen(SettingsScreen())
            await pilot.pause()

            previews = {}
            for _ in tabs():
                previews[app.screen.tab] = "preview" in _settings_text(app.screen)
                await pilot.press("tab")
                await settle(pilot)

            # DATA, on the events row.
            while app.screen.tab != "DATA":
                await pilot.press("tab")
                await settle(pilot)

            steps = [app.settings.event_page]
            for key in ("right", "right", "left"):
                await pilot.press(key)
                await pilot.pause()
                steps.append(app.settings.event_page)

            await pilot.press("enter")
            await settle(pilot)
            offered = _one_line(app.screen.query_one("#values-list", Static).render().plain)
            await pilot.press("down")
            await pilot.press("enter")
            await settle(pilot)
            return previews, steps, offered, app.settings.event_page, type(app.screen).__name__

    previews, steps, offered, chosen, back_on = asyncio.run(drive())

    # The preview is on the tab whose settings it previews, and on no other.
    assert previews["APPEARANCE"], "the appearance preview is gone"
    assert not any(shown for tab, shown in previews.items() if tab != "APPEARANCE"), previews

    # Round numbers, not +2: 100 → 200 → 500, and back to 200.
    assert steps == [100, 200, 500, 200], steps
    assert "100" in offered and "1000" in offered, offered
    assert chosen == 500 and back_on == "SettingsScreen", (chosen, back_on)


def _one_line(text: str) -> str:
    return " ".join(text.split())


def test_the_settings_pane_says_what_the_index_is_and_drops_a_key_that_does_nothing():
    """Two smaller things in the same pane.

    The events row advertised `[v]` — the key that opens the events pane from a detail
    page, which does nothing in the settings pane, so it read as a shortcut that is broken
    rather than as one belonging somewhere else. And "minutes before stale" said when the
    cross-environment index goes stale without ever saying what it is.
    """
    from zcli_vsphere.tui.settings import OPTIONS

    events = next(o for o in OPTIONS if o.attr == "event_page")
    assert "[v]" not in events.label, events.label

    index = next(o for o in OPTIONS if o.attr == "index_ttl_minutes")
    for words in ("Ctrl+K", "on disk", "zcli-vsphere index"):
        assert words in index.why, f"the index description never mentions {words!r}"
    assert len(index.why) > 200, "still a hint rather than an explanation"


def test_the_console_pane_has_the_two_keys_it_advertises():
    """Reported: `y` and `v` do nothing.

    `v` still is `v`; the copy is on `b`, because `y` is *yes* on every confirmation here
    and `w` opens the NIC pane from an actions list — one key, one meaning.

    They were on the footer and bound to nothing — the pane advertised two keys it did not
    have, which is worse than not offering them. They are the two links it exists to hand
    over: `b` copies the web console URL, `v` gives `vmrc://` to the desktop, which is a
    scheme the operating system routes to the VMware Remote Console app.

    Over ssh there is nothing local to route it to, so both fall back to the clipboard —
    Textual writes OSC 52, which reaches the machine the terminal is on rather than the one
    the app is running on, and that is the machine with the browser.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import ConsoleScreen

    urls = {"vmrc": "vmrc://clone:tkt@vcsa/?moid=vm-1",
            "ui": "https://vcsa/ui/app/vm;nav=h/urn:vmomi:VirtualMachine:vm-1:abc/summary"}

    async def press(key: str, *, over_ssh: bool, monkeypatch) -> tuple[list, list]:
        import subprocess
        import webbrowser

        handed: list = []
        monkeypatch.setattr(subprocess, "run",
                            lambda argv, **kw: handed.append(argv) or _ok())
        monkeypatch.setattr(webbrowser, "open",
                            lambda url: bool(handed.append(["browser", url])))
        if over_ssh:
            monkeypatch.setenv("SSH_CONNECTION", "10.0.0.1 22 10.0.0.2 22")
        else:
            monkeypatch.delenv("SSH_CONNECTION", raising=False)

        copied: list = []
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(100, 30)) as pilot:
            app.copy_to_clipboard = copied.append
            await pilot.pause()
            app.push_screen(ConsoleScreen("zbox-01", urls))
            await pilot.pause()
            await pilot.press(key)
            await settle(pilot)
        return copied, handed

    from types import SimpleNamespace as N

    def _ok():
        return N(returncode=0)

    from _pytest.monkeypatch import MonkeyPatch

    patch = MonkeyPatch()
    try:
        # `w` copies, ssh or not: it is the key whose whole job is the clipboard. Not
        # `y` — that is *yes* on every confirmation in this app.
        copied, _handed = asyncio.run(press("b", over_ssh=False, monkeypatch=patch))
        assert copied == [urls["ui"]], copied

        # `v` hands the vmrc scheme to the platform opener, which is what holds the
        # handler registration — `webbrowser` knows http and nothing else.
        copied, handed = asyncio.run(press("v", over_ssh=False, monkeypatch=patch))
        assert copied == [], "it copied instead of opening"
        assert handed and urls["vmrc"] in handed[0], handed

        # And over ssh, both copy rather than opening something on somebody else's desk.
        for key in ("v", "o"):
            copied, handed = asyncio.run(press(key, over_ssh=True, monkeypatch=patch))
            assert copied, f"{key} over ssh neither opened nor copied"
            assert not handed, f"{key} tried to open something on the far end: {handed}"
    finally:
        patch.undo()

    # And the footer names exactly the keys the pane binds.
    keys = {binding.key for binding in ConsoleScreen.BINDINGS}
    assert {"b", "v", "o", "ctrl+y"} <= keys, keys


def test_the_palette_searches_every_vcenter_open_in_the_tree():
    """Reported: open `cloud` and `timetest` in the tree, press Ctrl+K, and only one of
    them answers.

    The sessions are already connected and their inventories already cached — the tree drew
    them — so searching all of them is local filtering rather than four handshakes. `@`
    still reaches the vCenters you are *not* connected to, from their indexes on disk, and
    those rows stay marked `_remote` because opening one has to connect first.

    Each row carries the session it came from, which is what a detail page reads to make
    that vCenter active when the object opens: half a page reading one vCenter while the
    other half reads another is worse than switching.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def search():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 34)) as pilot:
            await pilot.pause()
            second = DemoSession()
            second.env.name = "timetest"
            app.sessions = {"zcli-qa": app.session, "timetest": second}
            await pilot.press("ctrl+k")
            await settle(pilot)
            # One host per vCenter, so both fit: a group shows three rows until it is
            # expanded, and `esxi1` matches three hosts on each side — the first three
            # were all the active one's, and the second vCenter was capped out of the
            # answer rather than missing from it.
            for key in "esxi13":
                await pilot.press(key)
            await settle(pilot)
            rows = list(app.screen._flat)
            return rows, second

    rows, second = asyncio.run(search())

    envs = {row.get("_env") for row in rows}
    assert envs == {"zcli-qa", "timetest"}, envs
    # And a row from the second one carries its session, not the active one.
    theirs = next(row for row in rows if row.get("_env") == "timetest")
    assert theirs["_session"] is second
    assert not theirs.get("_remote"), "a connected vCenter is not a remote one"


def test_one_vcenter_open_means_no_environment_column():
    """The other half: with a single vCenter in the tree the rows say nothing about which
    one, because there is nothing to tell apart and a column of one repeated name is
    noise."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def search():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(120, 34)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+k")
            await settle(pilot)
            for key in "esxi1":
                await pilot.press(key)
            await settle(pilot)
            return list(app.screen._flat)

    rows = asyncio.run(search())

    assert rows, "the palette found nothing at all"
    assert not any(row.get("_env") for row in rows), "a single vCenter labelled its rows"


def test_a_rebuild_does_not_take_the_tree_off_the_screen():
    """Reported: a clone or a vMotion lands, and the whole explorer pane drops into the
    spinner and comes back.

    The spinner is for having nothing to show — the first load, before any branch exists.
    A tree that is already drawn stays drawn while the new rows are fetched, and the new
    tree replaces it in one paint when they arrive. Anything else reads as the app losing
    its place, on an operation whose whole point was to watch it happen.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    async def watch():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            screen = app.screen
            pane = screen.query_one("#treepane")
            tree = screen.query_one("#tree")
            settled = (pane.loading, len(tree.root.children))

            # What the watcher does when the vCenter says something changed.
            screen._rebuild_from_watch()
            during = (pane.loading, len(tree.root.children))
            await settle(pilot)
            after = (pane.loading, len(tree.root.children))
            return settled, during, after

    settled, during, after = asyncio.run(watch())

    assert settled == (False, settled[1]) and settled[1] > 0, settled
    # Mid-rebuild: no spinner, and the branches that were there are still there.
    assert during[0] is False, "the pane went back to the spinner"
    assert during[1] == settled[1], "the tree was emptied while it fetched"
    assert after[0] is False and after[1] > 0, after


def test_the_first_load_still_shows_the_spinner():
    """The other half. Before the first branch exists there is nothing to keep on screen,
    and a pane that sits empty and silent reads as broken rather than as busy."""
    import inspect

    from zcli_vsphere.tui.app import ExplorerScreen

    source = inspect.getsource(ExplorerScreen.build)
    assert "if not quiet:" in source and "pane.loading = True" in source, source
    # Every rebuild after mount asks for quiet; only `on_mount` does not.
    whole = inspect.getsource(ExplorerScreen)
    assert whole.count("self.build()") == 1, "a rebuild still clears the tree"
    assert whole.count("self.build(quiet=True)") >= 4, whole.count("self.build(quiet=True)")


def test_no_framework_widget_is_left_in_the_framework_s_theme():
    """Every Textual widget this app puts on screen has a rule on its bare type.

    Holds: design/README.md §The look and feel

    This is the scrollbar lesson and the filter-box lesson for a third time. `Input` was
    styled per form and per filter — five copies — so the NFS wizard's fields and its two
    checkboxes came up in Textual's own theme: bordered, three lines tall, in a palette
    this app does not use. Nobody saw it because the three snapshots of that wizard were
    all of steps the app draws itself.

    A look somebody has to remember to apply is a look that is applied unevenly. The rule
    is: a widget type this app uses is dressed on the bare type in `style.tcss`, and a
    per-pane rule only says where it genuinely differs. See design/README.md.
    """
    import ast
    import re
    from pathlib import Path as _Path

    root = _Path(__file__).resolve().parent.parent
    css = (root / "zcli_vsphere/tui/style.tcss").read_text()

    used: dict[str, str] = {}
    for source in sorted((root / "zcli_vsphere/tui").glob("*.py")):
        tree = ast.parse(source.read_text())
        # Only the names this file imported *from textual.widgets* — the app's own widgets
        # are its own business, and they are styled or drawn as Text.
        framework = {alias.asname or alias.name
                     for node in ast.walk(tree)
                     if isinstance(node, ast.ImportFrom)
                     and (node.module or "").startswith("textual.widgets")
                     for alias in node.names}
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id in framework):
                used.setdefault(node.func.id, source.name)

    assert used, "no framework widgets found at all — has the walk stopped working?"

    naked = []
    for widget, where in sorted(used.items()):
        # A rule on the bare type: `Input {`, or `Input:focus {`, or as one of several
        # selectors in a group. Not `#deploy-body Input {`, which dresses one pane.
        if not re.search(rf"(?:^|,\s*){re.escape(widget)}\s*(?::[a-z-]+)?\s*(?:>[^{{,]*)?\{{",
                         css, re.M):
            naked.append(f"{widget} (used in {where})")

    assert not naked, (
        "these widgets wear Textual's theme rather than this app's — give each a rule on "
        "its bare type in style.tcss: " + ", ".join(naked))


def test_every_pane_s_result_line_is_styled_the_same():
    """`zcli_result` is one element, so it gets one rule.

    It was written for the vMotion pane, copied to the cross-vCenter one, and not copied to
    storage vMotion — which came up with no margin at all, its progress bar touching
    `zcli_panel_hints`. Reported by eye, months after it shipped, because the three panes
    are opened from three different keys and nobody sees two of them in one sitting.

    The check is by *discovery*: every `*-result` id the panes actually mount has to be
    named by a rule, so a fourth pane cannot be written and silently left out. See
    design/tui.md.
    """
    import re
    from pathlib import Path as _Path

    root = _Path(__file__).resolve().parent.parent
    css = (root / "zcli_vsphere/tui/style.tcss").read_text()

    mounted = set()
    for source in sorted((root / "zcli_vsphere/tui").glob("*.py")):
        mounted |= set(re.findall(r'id="([a-z]+-result)"', source.read_text()))

    assert mounted, "no pane mounts a result line — has the walk stopped working?"

    styled = set()
    for selector in re.findall(r"^([^{/\n][^{]*)\{", css, re.M):
        styled |= set(re.findall(r"#([a-z-]+)", selector))

    naked = sorted(mounted - styled)
    assert not naked, (
        "these result lines have no rule and take Textual's defaults — add them to the "
        f"shared `zcli_result` selector in style.tcss: {naked}")


def test_the_removal_pane_refuses_before_it_offers_anything():
    """A pane that would remove a datastore says why it will not, rather than failing on
    Enter.

    The mount pane lists the hosts that do not have it; this one lists the hosts that do,
    which is the same pane read backwards and deliberately the same shape. What it adds is
    a check on open: a share with a VM registered on it offers no hosts and no keys, and
    names what is in the way — a pane that lets you select four hosts and *then* refuses
    has wasted the operator's decision.

    Read straight off the estate, and by *shape* rather than by name: which share holds a
    VM is a fact about the lab, and the lab is where this feature gets used — the names
    were `NFS-02` and `zbox-41` until a storage vMotion moved one guest, and this test
    failed for a change that had nothing to do with it.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.mount import RemoveScreen

    async def open_on(name: str):
        session = DemoSession()
        app = ZcliApp(session)
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            row = next(r for r in session.cached("ds") if r["name"] == name)
            screen = RemoveScreen(session, row)
            app.push_screen(screen)
            await settle(pilot)
            return screen

    from zcli_vsphere import mounts

    session = DemoSession()
    shares = [r for r in session.cached("ds")
              if getattr(getattr(r.get("obj"), "info", None), "nas", None) is not None]
    occupied = next(r for r in shares if mounts.registered_on(r.get("obj")))
    empty = next(r for r in shares if not mounts.registered_on(r.get("obj")))
    on_it = mounts.registered_on(occupied.get("obj"))
    guest = (on_it.vms + on_it.templates)[0]

    held = asyncio.run(open_on(occupied["name"]))
    assert held._problem, "a datastore with a VM on it must refuse when the pane opens"
    assert guest in held._problem, (
        f"the pane refuses without naming what is in the way: {held._problem}")
    assert not held.hosts, "no host may be offered while the share is in use"
    held.action_toggle()
    assert not held.chosen, "space must do nothing while the pane is refusing"

    free = asyncio.run(open_on(empty["name"]))
    assert not free._problem, free._problem
    assert free.hosts, "the hosts that have it are what a removal picks"

    # And a datastore that is not NFS is refused for a different reason, in its own words.
    vsan = asyncio.run(open_on("mgmt-domain-cl01-ds-vsan01"))
    assert "not an NFS datastore" in vsan._problem, vsan._problem


def test_the_removal_pane_asks_before_it_removes():
    """One-way from here, so it confirms — and the confirmation names the hosts.

    `enter` on this pane does not remove anything: it opens the same confirmation screen
    every destructive action in this app uses, marked one-way so it cannot be waved
    through with the eye movement that clears a `restart guest`.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import ConfirmActionScreen
    from zcli_vsphere.tui.mount import RemoveScreen

    async def press_enter():
        session = DemoSession()
        app = ZcliApp(session)
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            row = next(r for r in session.cached("ds") if r["name"] == "NFS-02")
            screen = RemoveScreen(session, row)
            app.push_screen(screen)
            await settle(pilot)
            screen.action_all()
            screen.action_remove()
            await settle(pilot)
            return app.screen, screen

    top, pane = asyncio.run(press_enter())
    assert isinstance(top, ConfirmActionScreen), "enter must ask rather than remove"
    assert top.destructive, "a one-way operation confirms like one"
    assert "NFS-02" in top.what
    assert any("esxi" in value for _label, value in top.details), top.details
    assert not pane._removing, "nothing may start before the confirmation is answered"


def test_every_view_that_draws_inventory_is_live_not_only_the_tree():
    """Reported twice in one afternoon: a share removed from a host, and two portgroups
    created by hand in the client. Neither reached the screen.

    The watcher belonged to the explorer, started on its mount and stopped on its unmount
    — so on the Networks lens, the storage list or Advanced Search, *nothing was watching*.
    The one panel with live updates was the one panel not on screen.

    It is the app's now, and every view that draws inventory asks for it and answers the
    change: a lens reloads when the change is of its own type, and search runs its query
    again whatever the type, because it reads across all of them.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import InventoryChanged, ListScreen, ZcliApp

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            # The Networks lens, which is where the portgroups were missing.
            app.switch_screen(ListScreen("pg"))
            await settle(pilot)
            screen = app.screen
            assert app._watchers or not app.session.supports_updates, (
                "a list must ask for the watcher: the tree may never have been mounted")

            loads = []
            screen._load = lambda *a, **kw: loads.append(1)

            # Its own type moves it …
            screen.post_message(InventoryChanged({"pg"}, True))
            await settle(pilot)
            mine = len(loads)

            # … and somebody else's does not, or the cursor is thrown away for a change
            # the reader cannot see.
            screen.post_message(InventoryChanged({"ds"}, True))
            await settle(pilot)
            return mine, len(loads)

    mine, after_other = asyncio.run(drive())
    assert mine == 1, "the networks lens did not reload when a portgroup changed"
    assert after_other == 1, "the lens reloaded for a change of another type"


def test_advanced_search_reruns_on_any_change():
    """Search reads every type, so any change may move a row in it — which is why it does
    not filter on a tag the way a lens does."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import InventoryChanged, ZcliApp
    from zcli_vsphere.tui.search import SearchScreen

    async def drive():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            app.switch_screen(SearchScreen())
            await settle(pilot)
            screen = app.screen
            loads = []
            screen._load = lambda *a, **kw: loads.append(1)
            screen.post_message(InventoryChanged({"ds"}, False))
            await settle(pilot)
            return len(loads)

    assert asyncio.run(drive()) == 1, "search did not run again when the inventory moved"


def test_a_detail_page_follows_the_object_it_is_about():
    """Reported: `NFS-05` removed from every host, and the page behind the pane went on
    saying it was mounted on three — visible the moment the pane was closed.

    A page is about one object, so a change to that type has two answers and the wrong one
    is doing nothing. Still there: the page is stale and rebuilds from the new row. Gone:
    there is nothing to draw, and leaving the reader holding a picture of a deleted object
    is worse than closing it and saying so.
    """
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere import inventory
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import InventoryChanged, ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    async def drive(vanish: bool):
        session = DemoSession()
        app = ZcliApp(session)
        async with app.run_test(size=(110, 34)) as pilot:
            await settle(pilot)
            row = next(r for r in session.cached("ds") if r["name"] == "NFS-05")
            app.push_screen(DetailScreen(row))
            await settle(pilot)
            page = app.screen

            if vanish:
                # The share removed from its last host: vCenter stops reporting it.
                monkey = [r for r in session.cached("ds") if r["moref"] != row["moref"]]
            else:
                # Still there, with one host fewer — which is what removing it from one
                # host looks like from the inventory's side.
                monkey = [{**r, "host": (r.get("host") or [])[:-1]}
                          if r["moref"] == row["moref"] else r
                          for r in session.cached("ds")]

            original = inventory.rows_for
            inventory.rows_for = (lambda s, tag, _m=monkey, _o=original:
                                  _m if tag == "ds" else _o(s, tag))
            painted = []
            page.render_all = lambda: painted.append(1)
            try:
                page.post_message(InventoryChanged({"ds"}, True))
                await settle(pilot)
                return type(app.screen).__name__, len(painted), page.row
            finally:
                inventory.rows_for = original

    on_top, painted, _row = asyncio.run(drive(vanish=True))
    assert on_top != "DetailScreen", "the page stayed open on an object that is gone"
    assert not painted, "a page about a deleted object should not be repainted"

    on_top, painted, row = asyncio.run(drive(vanish=False))
    assert on_top == "DetailScreen", "the page closed on an object that still exists"
    assert painted == [1] or painted, "the page did not redraw after its object changed"
    # `NFS-05` is on two of the three hosts, deliberately; the change took one away.
    assert len(row.get("host") or []) == 1, (
        "the page kept the old row — every block reads from it, and painting new blocks "
        "from an old row is how a page comes to disagree with itself")


# ── inside the guest: the three panes and the login they share ───────────────


def _guest_pane(kind, keys=(), *, vm="zbox-35", auth=True, patches=(), start=None,
                history=None, before=None):
    """One of the guest panes over the recorded estate's own guest fake, driven by keys.

    `auth=True` hands the pane the fixture's login so it reads at once; `auth=False` leaves
    it to ask, which is how the login modal is driven. `patches` are `(module, name, value)`
    triples applied for the run — the config's passphrase state, a transfer stub.
    """
    import asyncio

    import pytest

    from tests.pilot import settle
    from zcli_vsphere import guest
    from zcli_vsphere.demo import GUEST_PASSWORD, GUEST_USER, DemoSession
    from zcli_vsphere.tui import guest as pane_module
    from zcli_vsphere.tui.app import ZcliApp

    async def run():
        monkeypatch = pytest.MonkeyPatch()
        for module, name, value in patches:
            monkeypatch.setattr(module, name, value)
        try:
            app = ZcliApp(DemoSession())
            async with app.run_test(size=(120, 30)) as pilot:
                row = next(r for r in app.session.cached("vm") if r["name"] == vm)
                creds = guest.Credentials(GUEST_USER, GUEST_PASSWORD) if auth else None
                if kind == "ps":
                    screen = pane_module.GuestProcessScreen(app.session, row, auth=creds)
                elif kind == "files":
                    screen = pane_module.GuestFilesScreen(app.session, row, auth=creds,
                                                          start=start)
                else:
                    screen = pane_module.GuestRunScreen(app.session, row, auth=creds,
                                                        history=history)
                if before:
                    before(screen)
                app.push_screen(screen)
                await settle(pilot)
                for key in keys:
                    await pilot.press(key)
                    await settle(pilot)
                top = app.screen
                state = {"screen": screen, "top": type(top).__name__, "top_screen": top,
                         "notes": [str(n.message) for n in app._notifications],
                         "focused": app.focused, "auth": dict(app.guest_auth)}
                if kind != "run":
                    state["body"] = screen._body().plain
                    state["title"] = screen._title()
                    state["hints"] = screen._hints().plain
                    state["cursor"] = screen.cursor
                    state["error"] = screen.error
                else:
                    state["body"] = screen._body().plain
                    state["hints"] = screen._hints().plain
                if kind == "files":
                    state["folder"] = screen.folder.display
                    state["result"] = screen._result().plain
                if type(top).__name__ == "GuestLoginScreen":
                    state["login_user"] = top.query_one("#glogin-user").value
                    state["login_password"] = top.query_one("#glogin-password").value
                    state["login_remember"] = bool(top.query("#glogin-remember"))
                    state["login_error"] = (top.query_one("#glogin-error").render().plain
                                            if top.query("#glogin-error") else "")
                    state["login_sealed"] = bool(top.query("#glogin-sealed"))
                    state["login_hints"] = top.query_one("#glogin-hint").render().plain
                if type(top).__name__ == "ConfirmActionScreen":
                    state["confirm_body"] = top._body().plain
                    state["confirm_destructive"] = top.destructive
                if type(top).__name__ == "PromptScreen":
                    state["prompt"] = top.question
                    state["prompt_value"] = top.query_one("#prompt-input").value
                if type(top).__name__ == "GuestProcessDetail":
                    # Read while the app runs: a node queried after the app has closed is
                    # an unmounted node, which is how the first version of this failed.
                    state["detail_body"] = top.query_one("#gpdetail-text").render().plain
                    state["detail_hints"] = top.query_one("#gpdetail-hint").render().plain
                return state
        finally:
            monkeypatch.undo()

    return asyncio.run(run())


def test_the_process_pane_reads_like_top_and_the_command_line_waits_behind_enter():
    """Asked for: `t` on a VM shows what the guest is running, through Tools — and then,
    *order by cpu, as most people expect; a shortcut for memory; the two shares coloured
    like the bars; no long command lines on the row — Enter opens the detail.*"""
    state = _guest_pane("ps")
    body = state["body"]
    header = [line for line in body.splitlines() if "PID" in line][0].split()
    assert header == ["PID", "USER", "CPU%", "MEM%", "STARTED", "NAME"], header
    assert "systemd" in body and "vmtoolsd" in body and "root" in body
    assert "/sbin/init" not in body, "the command line is for the detail pane, not the row"
    # Heaviest first: the fixture's own TUI is the one hot process.
    rows = [line for line in body.splitlines()
            if line.strip() and "PID" not in line and "protected" not in line]
    assert "zbox-tui" in rows[0] and "93.7" in rows[0], rows[0]
    assert state["title"].endswith("guest processes   8 · by cpu")
    # The filter has focus on open: hundreds of processes is a list you type at.
    assert state["focused"] is not None and state["focused"].id == "gps-filter"
    assert "type filter" in state["hints"]


def test_the_two_shares_wear_the_usage_gradient():
    from zcli_vsphere import theme
    from zcli_vsphere.tui.guest import _share

    assert str(_share(93.7, 5).style) == theme.gradient(93.7)
    assert str(_share(0.0, 5).style) == theme.gradient(0.0)
    assert theme.gradient(93.7) != theme.gradient(0.0)
    assert _share(None, 5).plain.strip() == theme.DASH


def test_p_and_m_order_the_list_and_the_title_says_which():
    # Enter opens the detail in one press now; `esc` comes back with nothing focused, so
    # the letters reach the list.
    by_cpu = _guest_pane("ps", keys=["enter", "escape"])
    by_mem = _guest_pane("ps", keys=["enter", "escape", "M"])
    back = _guest_pane("ps", keys=["enter", "escape", "M", "P"])
    assert by_cpu["title"].endswith("· by cpu") and by_mem["title"].endswith("· by memory")
    assert back["title"].endswith("· by cpu")

    def order(state):
        return [line.split()[-1] for line in state["body"].splitlines()
                if line.strip() and "PID" not in line and "protected" not in line]

    cpu, mem = order(by_cpu), order(by_mem)
    assert cpu[0] == mem[0] == "zbox-tui"
    assert cpu != mem, "memory order is cpu order — the key did nothing"
    assert mem[1] == "systemd-journal" and mem[2] == "vmtoolsd", mem[:3]
    assert cpu[1] == "vmtoolsd", cpu[:3]
    assert "P by cpu" in by_cpu["hints"] and "M by memory" in by_cpu["hints"]
    assert "⏎ details" in by_cpu["hints"]


def test_enter_on_a_process_opens_its_detail_with_the_whole_command_line():
    state = _guest_pane("ps", keys=["enter", "enter"])
    assert state["top"] == "GuestProcessDetail"
    text = state["detail_body"]
    assert "/usr/local/bin/zbox-tui --serve" in text, "the command line, whole"
    assert "93.7 %" in text and "41.2 %" in text and "running" in text
    assert "zbox" in text and "1204" in text
    assert "K kill" in state["detail_hints"]


def test_the_process_filter_narrows_and_one_enter_opens_the_match():
    state = _guest_pane("ps", keys=["s", "s", "h"])
    assert "sshd" in state["body"] and "systemd-udevd" not in state["body"]
    assert "1 of 8" in state["title"]
    # One Enter from the filter opens the row under the cursor: the first press used to
    # only hand focus to the list, which read as the key not working.
    state = _guest_pane("ps", keys=["s", "s", "h", "enter"])
    assert state["top"] == "GuestProcessDetail" and "sshd" in state["detail_body"]
    state = _guest_pane("ps", keys=["s", "s", "h", "enter", "escape"])
    assert state["focused"] is None, "back from the detail, the letters reach the pane"
    assert "K kill" in state["hints"] and "^F filter" in state["hints"]


def test_kill_asks_with_the_red_confirm_in_the_cli_s_words():
    """The same sentence the CLI prints, from one constant, so the two cannot disagree.

    Holds: design/tui.md §zcli_confirm
    """
    from zcli_vsphere import guest

    state = _guest_pane("ps", keys=["s", "s", "h", "enter", "K"])
    assert state["top"] == "ConfirmActionScreen"
    assert state["confirm_destructive"] is True
    assert guest.KILL_CONSEQUENCE in state["confirm_body"]
    assert "612" in state["confirm_body"] and "sshd" in state["confirm_body"]


def test_y_kills_the_process_under_the_cursor_and_the_list_is_read_again():
    state = _guest_pane("ps", keys=["s", "s", "h", "enter", "K", "y"])
    assert state["top"] == "GuestProcessScreen"
    assert "killed sshd (612)" in state["notes"]
    assert "sshd" not in state["body"]
    assert "0 of 7" in state["title"]


def test_kill_from_the_detail_pane_goes_through_the_same_confirm():
    state = _guest_pane("ps", keys=["s", "s", "h", "enter", "enter", "K"])
    assert state["top"] == "ConfirmActionScreen", "K on the detail did not ask"
    assert "sshd" in state["confirm_body"]
    state = _guest_pane("ps", keys=["s", "s", "h", "enter", "enter", "K", "y"])
    assert "killed sshd (612)" in state["notes"]


def test_declining_the_kill_kills_nothing():
    state = _guest_pane("ps", keys=["s", "s", "h", "enter", "K", "n"])
    assert state["notes"] == [] and "sshd" in state["body"]


def test_a_protected_vm_lists_its_processes_and_offers_no_kill():
    """A protected object stays readable; what it does not get is the key. The footer says
    what the pane will do, and `K` on it does nothing (AGENTS.md §8b)."""
    state = _guest_pane("ps", vm="sddcmgr", keys=["enter", "escape", "K"])
    assert state["screen"].protected
    assert "protected · read-only" in state["body"]
    assert "K kill" not in state["hints"]
    assert state["top"] == "GuestProcessScreen", "K opened a confirm on a protected VM"
    # Nor from the detail pane, which offers no `K` either.
    state = _guest_pane("ps", vm="sddcmgr", keys=["enter", "K"])
    assert state["top"] == "GuestProcessDetail" and "K kill" not in state["detail_hints"]


def test_the_file_pane_lists_directories_first_with_a_way_up():
    """Asked for: `f` on a VM browses its filesystem — directories first, `..` on top."""
    from zcli_vsphere import guest

    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"))
    body = state["body"]
    assert body.index("..") < body.index("apt") < body.index("journal") < body.index("auth.log")
    assert "dir" in body and "file" in body and "rw-r-----" in body
    assert state["title"] == "zbox-35 · /var/log"
    assert "⏎ enter" in state["hints"] and "← up" in state["hints"]
    assert state["focused"] is None, "nothing takes focus, so the arrows reach the pane"


def test_enter_descends_and_left_ascends_and_the_title_follows():
    from zcli_vsphere import guest

    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"), keys=["down", "enter"])
    assert state["folder"] == "/var/log/apt" and state["title"] == "zbox-35 · /var/log/apt"
    assert "empty" in state["body"]
    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"), keys=["left"])
    assert state["folder"] == "/var"
    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"), keys=["backspace"])
    assert state["folder"] == "/var", "⌫ is ← for a hand that is already on the letters"


def test_left_at_the_root_does_nothing_and_never_closes_the_pane():
    """Coming out of the top node is leaving, and leaving is `esc`.

    Holds: design/tui.md §zcli_files
    """
    state = _guest_pane("files", keys=["left", "left", "left"])
    assert state["top"] == "GuestFilesScreen" and state["folder"] == "/"
    assert ".." not in state["body"], "the root has nothing above it"
    assert "← up" not in state["hints"], "the footer says what the key will do now"


def test_the_filter_is_hidden_until_asked_for_and_escape_steps_back_out_of_it():
    from zcli_vsphere import guest

    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"),
                        keys=["ctrl+f", "s", "y", "s"])
    assert state["focused"] is not None and state["focused"].id == "gfiles-filter"
    assert "syslog" in state["body"] and "auth.log" not in state["body"]
    assert "2 of 5" in state["title"]
    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"),
                        keys=["ctrl+f", "s", "y", "s", "escape"])
    assert state["top"] == "GuestFilesScreen" and "auth.log" in state["body"]
    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"),
                        keys=["ctrl+f", "s", "y", "s", "escape", "escape"])
    assert state["top"] == "ExplorerScreen", "the second escape closes the pane"


def test_enter_on_a_file_asks_where_to_save_it_with_a_sensible_default():
    from zcli_vsphere import guest

    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"),
                        keys=["down", "down", "down", "enter"])
    assert state["top"] == "PromptScreen"
    assert state["prompt"] == "save auth.log to"
    assert state["prompt_value"].endswith("/auth.log")
    assert "⏎ download" in state["hints"], "over a file, enter means fetch it"


def test_delete_is_refused_before_it_is_asked_on_a_directory_with_anything_in_it():
    """Refuse by identity, before the confirm is drawn — the library's guard, the one the
    CLI makes.

    Holds: design/README.md §Guardrails
    """
    state = _guest_pane("files", keys=["D"])  # the cursor opens on /etc, which has files in it
    assert state["top"] == "GuestFilesScreen", "a confirm was drawn for a refused delete"
    assert state["error"] and "not empty" in state["error"]
    assert "etc" in state["body"], "nothing was removed"


def test_delete_confirms_in_red_and_removes_the_file():
    from zcli_vsphere import guest

    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"),
                        keys=["down", "down", "down", "D"])
    assert state["top"] == "ConfirmActionScreen" and state["confirm_destructive"]
    assert guest.REMOVE_FILE_CONSEQUENCE in state["confirm_body"]
    assert "/var/log/auth.log" in state["confirm_body"]
    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"),
                        keys=["down", "down", "down", "D", "y"])
    assert "deleted /var/log/auth.log" in state["notes"]
    assert "auth.log" not in state["body"]


def test_upload_and_mkdir_open_a_prompt_and_run_nothing_on_the_keystroke():
    """`u` and `m` are bare letters that *open* something, which the rules allow.

    Holds: design/tui.md §Nothing irreversible on a bare letter
    """
    from zcli_vsphere import guest

    state = _guest_pane("files", start=guest.GuestPath.parse("/tmp"), keys=["u"])
    assert state["top"] == "PromptScreen" and state["prompt"].startswith("local file to upload")
    state = _guest_pane("files", start=guest.GuestPath.parse("/tmp"), keys=["m"])
    assert state["top"] == "PromptScreen" and state["prompt"] == "new directory under /tmp"
    state = _guest_pane("files", start=guest.GuestPath.parse("/tmp"),
                        keys=["m", "s", "t", "a", "g", "i", "n", "g", "enter"])
    assert "created /tmp/staging" in state["notes"]
    assert "staging" in state["body"]


def test_a_protected_vm_s_files_are_listed_and_the_write_keys_are_withheld():
    state = _guest_pane("files", vm="sddcmgr", keys=["u"])
    assert state["screen"].protected
    assert "u upload" not in state["hints"] and "D delete" not in state["hints"]
    assert state["top"] == "GuestFilesScreen", "u opened a prompt on a protected VM"


def test_a_transfer_draws_a_bar_in_the_result_line():
    """`zcli_result` inside the pane, margin on both edges, the migration panes' shape.

    Holds: design/tui.md §zcli_files
    """
    from zcli_vsphere import theme

    def mid_transfer(screen):
        screen.busy = True
        screen.bar = True
        screen.percent = 27.0
        screen.doing = "downloading syslog"

    state = _guest_pane("files", before=mid_transfer)
    assert "downloading syslog" in state["result"]
    assert theme.BAR_FULL in state["result"] and theme.BAR_EMPTY in state["result"]
    hints = state["hints"]
    assert "downloading syslog…" in hints, "the footer says what is happening"
    assert "esc abort" in hints, "and that esc stops it"


def test_a_guest_pane_asks_for_a_login_once_and_keeps_it_on_the_app():
    """No saved login: the pane opens the login modal over itself; a right answer reads the
    guest and is kept for the session, so the next pane on this VM does not ask."""
    state = _guest_pane("ps", auth=False)
    assert state["top"] == "GuestLoginScreen"
    assert state["login_user"] == "" and state["login_remember"]
    keys = ["r", "o", "o", "t", "tab", *"VMware1", "exclamation_mark", "enter"]
    state = _guest_pane("ps", auth=False, keys=keys)
    assert state["top"] == "GuestProcessScreen"
    assert "systemd" in state["body"]
    assert list(state["auth"].values())[0].user == "root"


def test_cancelling_the_login_closes_the_pane():
    state = _guest_pane("ps", auth=False, keys=["escape"])
    assert state["top"] == "ExplorerScreen"


def test_a_refused_password_is_reported_in_the_modal_not_a_toast():
    """The modal is where the answer is typed; a toast dismisses itself.

    Holds: design/tui.md §zcli_login
    """
    keys = ["r", "o", "o", "t", "tab", *"nope", "enter"]
    state = _guest_pane("ps", auth=False, keys=keys)
    assert state["top"] == "GuestLoginScreen"
    assert "refused" in state["login_error"]
    assert state["login_user"] == "root" and state["login_password"] == ""
    assert state["notes"] == [] and state["auth"] == {}


def test_the_login_is_remembered_only_after_a_read_it_worked_for():
    from zcli_vsphere import guest

    remembered = []
    patches = [(guest, "remember", lambda cfg, session, row, user, password:
                remembered.append((row["name"], user, password)) or False)]
    # Ticking the box with a wrong password writes nothing.
    keys = ["r", "o", "o", "t", "tab", *"nope", "tab", "space", "enter"]
    state = _guest_pane("ps", auth=False, keys=keys, patches=patches)
    assert state["top"] == "GuestLoginScreen" and remembered == []
    keys = ["r", "o", "o", "t", "tab", *"VMware1", "exclamation_mark", "tab", "space", "enter"]
    state = _guest_pane("ps", auth=False, keys=keys, patches=patches)
    assert state["top"] == "GuestProcessScreen"
    assert remembered == [("zbox-35", "root", "VMware1!")]
    assert "remembered root for zbox-35" in state["notes"]


def test_a_sealed_store_offers_no_remember_box_and_says_why():
    from zcli_vsphere import config

    state = _guest_pane("ps", auth=False, patches=[(config, "passphrase_ready", lambda cfg: False)])
    assert state["top"] == "GuestLoginScreen"
    assert not state["login_remember"] and state["login_sealed"]
    assert "space remember" not in state["login_hints"], "the footer says what the keys do now"


def test_a_saved_login_skips_the_modal():
    from zcli_vsphere import guest
    from zcli_vsphere.demo import GUEST_PASSWORD, GUEST_USER

    saved = guest.Credentials(GUEST_USER, GUEST_PASSWORD, source="saved")
    patches = [(guest, "saved_credentials", lambda cfg, session, row, prompt=True: saved)]
    state = _guest_pane("files", auth=False, patches=patches)
    assert state["top"] == "GuestFilesScreen" and "etc" in state["body"]


def test_run_in_guest_shows_the_command_its_output_and_the_exit_code():
    """Asked for: `!` on a VM runs a command and shows what it printed; the exit code sits at
    the end of the echoed line in the health colours."""
    from zcli_vsphere import theme

    state = _guest_pane("run", keys=[*"uname -a", "enter"])
    assert "$ uname -a" in state["body"] and f"{theme.OK} exit 0" in state["body"]
    assert "Linux zbox-35" in state["body"]
    assert "⏎ run" in state["hints"]
    state = _guest_pane("run", keys=[*"exit 3", "enter"])
    assert f"{theme.FAIL} exit 3" in state["body"]


def test_the_run_pane_keeps_its_history_and_copies_the_last_output():
    state = _guest_pane("run", keys=[*"uname -a", "enter", *"hostname", "enter", "ctrl+y"])
    body = state["body"]
    assert body.index("$ uname -a") < body.index("$ hostname")
    assert any(note.startswith("copied 1 lines") for note in state["notes"]), state["notes"]


def test_parent_is_the_same_gesture_as_back():
    """`←` up one directory is `←` out of the tree node, the inspector's reading — declared
    the same gesture so it is no exception to one-meaning-everywhere.

    Holds: design/tui.md §The four kinds
    """
    from tools import keymap

    assert keymap.gesture("parent") == "back"
    assert ("left", "guest") not in keymap.EXCEPTIONS


def test_the_file_pane_says_transfers_are_slow_while_idle():
    """Asked for: a note that Tools transfers are fine for small files and scripts and not
    for large ones — in the result line, where the bar will go, so it is read before ⏎.

    Holds: design/tui.md §zcli_files
    """
    from zcli_vsphere import guest

    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"))
    assert guest.TRANSFER_NOTE in state["result"]


def test_a_large_download_is_asked_about_before_a_byte_moves():
    from zcli_vsphere import guest

    patches = [(guest, "SLOW_TRANSFER_BYTES", 1000)]
    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"),
                        keys=["down", "down", "down", "down", "down", "enter", "enter"],
                        patches=patches)
    assert state["top"] == "ConfirmActionScreen", "a 2 MB file over a 1 KB threshold asks first"
    assert guest.TRANSFER_NOTE in state["confirm_body"]
    assert "2 MB" in state["confirm_body"], "the size is on the question"
    assert state["confirm_destructive"] is False, "a note, not a destroy"


def test_escape_aborts_a_running_transfer_and_nothing_is_kept(tmp_path):
    """Asked for: a 900 MB download could not be stopped, and the app could not quit. `esc`
    now sets a flag the library reads between chunks; the partial file goes with it.

    Holds: design/tui.md §zcli_files
    """
    import threading

    from zcli_vsphere import guest
    from zcli_vsphere.errors import Aborted

    started = threading.Event()
    seen = {}

    def slow_download(session, vm, creds, path, local, *, force=False, on_progress=None,
                      cancel=None):
        started.set()
        on_progress(guest.Transfer(total=100, sent=27))
        # Block, as a real transfer does, until the pane tells us to stop.
        for _ in range(400):
            if cancel is not None and cancel.is_set():
                seen["cancelled"] = True
                raise Aborted("download cancelled")
            threading.Event().wait(0.01)
        seen["cancelled"] = False
        return guest.Transfer(total=100, sent=100)

    patches = [(guest, "download", slow_download)]
    # Enter on syslog, accept the default destination, then esc while the bar is drawn.
    state = _guest_pane("files", start=guest.GuestPath.parse("/var/log"), patches=patches,
                        keys=["down", "down", "down", "enter", "enter", "escape"])
    assert seen.get("cancelled") is True, "esc did not reach the transfer"
    assert state["top"] == "GuestFilesScreen", "aborting a transfer must not close the pane"
    assert "nothing kept" in state["result"]
    assert not state["screen"].busy


def _sealed_manager(keys, *, unlocked: bool, connect_from=("envs",)):
    """The connection manager over a config whose one environment is sealed under a
    passphrase, with `connect` stubbed to record the environment it was handed."""
    import asyncio

    import pytest

    from tests.pilot import settle
    from zcli_vsphere import config
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui import app as app_module
    from zcli_vsphere.tui import envs as envs_module
    from zcli_vsphere.tui.app import ZcliApp

    handed: list[str] = []

    def fake_connect(env):
        handed.append(env.password)
        session = DemoSession()
        session.env.name = env.name
        return session

    async def run():
        monkeypatch = pytest.MonkeyPatch()
        try:
            monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
            cfg = config.Config(default_env="lab", environments={"lab": config.Environment(
                name="lab", host="vcsa.lab.zpod.io", user="administrator@lab.zpod.io",
                password="secret-value")})
            config.set_passphrase(cfg, "hunter2")
            config.save(cfg)
            if not unlocked:
                monkeypatch.delenv("ZCLI_VSPHERE_PASSPHRASE")
                config._passphrase_cache = None
            for module in connect_from:
                target = envs_module if module == "envs" else app_module
                monkeypatch.setattr(target, "connect", fake_connect, raising=False)
            import zcli_vsphere.vsphere as vsphere_module

            monkeypatch.setattr(vsphere_module, "connect", fake_connect)

            app = ZcliApp(DemoSession())
            async with app.run_test(size=(120, 30)) as pilot:
                await settle(pilot)
                await pilot.press("ctrl+e")
                await settle(pilot)
                for key in keys:
                    await pilot.press(key)
                    await settle(pilot)
                screen = app.screen
                shown = ""
                if type(screen).__name__ == "EnvScreen":
                    shown = screen.query_one("#envbody").render().plain
                return {"handed": handed, "top": type(screen).__name__,
                        "sessions": set(app.sessions), "shown": shown,
                        "notes": [str(n.message) for n in app._notifications]}
        finally:
            config._passphrase_cache = None
            monkeypatch.undo()

    return asyncio.run(run())


def test_switching_environments_in_the_tui_unseals_the_password_first():
    """Asked for: with a passphrase set, the connection manager could not switch to another
    environment or add one to the tree — a huge regression. `resolve_env` was the one place
    the password was unsealed, and the manager never went through it, so `connect` was
    handed the `zcli-enc:` token as the password. Every TUI connection goes through
    `config.unsealed` now.

    Holds: design/tui.md §zcli_modal
    """
    state = _sealed_manager(["enter"], unlocked=True)
    assert state["handed"] == ["secret-value"], state
    assert state["top"] == "ExplorerScreen", "Enter switches to the environment"
    assert "lab" in state["sessions"]


def test_adding_an_environment_to_the_tree_unseals_the_password_first():
    state = _sealed_manager(["c"], unlocked=True, connect_from=())
    assert state["handed"] == ["secret-value"], state
    assert "lab" in state["sessions"]


def test_a_sealed_store_the_tui_cannot_unlock_is_refused_with_the_way_round_it():
    """No variable, nothing unlocked in this process, and a full-screen app has nowhere to
    ask: the manager says so in its own pane rather than trying the token as a password."""
    state = _sealed_manager(["enter"], unlocked=False)
    assert state["handed"] == [], "the sealed token was handed to connect"
    assert state["top"] == "EnvScreen"
    said = state["shown"] + " ".join(state["notes"])
    assert "passphrase-protected" in said, said


def test_testing_a_sealed_environment_in_the_manager_unseals_it_first():
    """`t` probes the stored row; with the password still a token, the login step failed as
    a wrong password. The probe is handed the opened copy now, and the store keeps the sealed one."""
    import asyncio

    import pytest

    from tests.pilot import settle
    from zcli_vsphere import config, probe
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp

    probed: list[str] = []

    def fake_probe(env):
        probed.append(env.password)
        yield probe.Step("tcp", True, "reached", "1 ms")

    async def run():
        monkeypatch = pytest.MonkeyPatch()
        try:
            monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
            cfg = config.Config(default_env="lab", environments={"lab": config.Environment(
                name="lab", host="vcsa.lab.zpod.io", user="administrator@lab.zpod.io",
                password="secret-value")})
            config.set_passphrase(cfg, "hunter2")
            config.save(cfg)
            monkeypatch.setattr(probe, "probe", fake_probe)
            app = ZcliApp(DemoSession())
            async with app.run_test(size=(120, 30)) as pilot:
                await settle(pilot)
                await pilot.press("ctrl+e")
                await settle(pilot)
                await pilot.press("t")
                await settle(pilot)
                return probed, config.load().environments["lab"].password
        finally:
            config._passphrase_cache = None
            monkeypatch.undo()

    handed, stored = asyncio.run(run())
    assert handed == ["secret-value"], handed
    assert stored.startswith("zcli-enc:"), "the store keeps the sealed one"


def test_the_keys_prompt_is_a_paragraph_that_wraps_and_still_confirms_on_enter():
    """Asked for: the `k send keys` prompt was a one-line field, and a long sequence scrolled
    sideways so that neither its start nor its end was on screen. It is a wrapping text box
    now — several lines, a paste lands whole — and Enter still confirms, with the text handed
    on exactly as typed. Prompts for a number stay one line.

    Holds: design/tui.md §zcli_field
    """
    import asyncio

    import pytest

    from tests.pilot import open_screen, running, settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui import actions as action_table
    from zcli_vsphere.tui.detail import DetailScreen, PromptScreen, SequenceBox

    sent: list[str] = []

    async def drive():
        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(action_table, "_send_keys",
                            lambda vm, sequence: sent.append(sequence) or "3 key events sent")
        try:
            session = DemoSession()
            row = next(r for r in session.cached("vm") if r["name"] == "zbox-35")
            async with running(session, size=(120, 36)) as (app, pilot):
                await open_screen(app, pilot, DetailScreen(row))
                await pilot.press("x")
                await settle(pilot)
                await pilot.press("k")
                await settle(pilot)
                prompt = app.screen
                assert isinstance(prompt, PromptScreen), type(prompt).__name__
                box = prompt.query_one("#prompt-text", SequenceBox)
                tall = box.soft_wrap and prompt.lines > 1 and not prompt.query("#prompt-input")
                for key in [*"root", "space", *"enter", "space", *"pw"]:
                    await pilot.press(key)
                typed = box.text
                await pilot.press("enter")
                await settle(pilot)
                closed = type(app.screen).__name__
                # And a one-line prompt is still one line: grow disk asks for a size.
                await pilot.press("x")
                await settle(pilot)
                await pilot.press("g")
                await settle(pilot)
                one_line = (isinstance(app.screen, PromptScreen)
                            and bool(app.screen.query("#prompt-input"))
                            and not app.screen.query("#prompt-text"))
                return tall, typed, closed, one_line
        finally:
            monkeypatch.undo()

    tall, typed, closed, one_line = asyncio.run(drive())
    assert tall, "the keys prompt is not the wrapping box"
    assert typed == "root enter pw"
    assert closed == "DetailScreen", "Enter did not confirm the sequence"
    assert sent == ["root enter pw"], "the sequence did not reach the sender as typed"
    assert one_line, "a prompt for a number grew into a paragraph"


def test_every_chooser_marks_where_the_object_is_with_an_arrow_not_a_sentence():
    """Asked for: the storage vMotion pane said `the VM is here` after the free-space column,
    the NIC pane drew a green dot before the portgroup, the host vMotion pane drew `←` — one
    fact, three marks. All three draw the arrow at the end of the row now.

    Holds: design/tui.md §zcli_modal
    """
    import asyncio
    import inspect

    from tests.pilot import running, settle
    from zcli_vsphere import svmotion
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui import nics as nics_module
    from zcli_vsphere.tui import svmotion as svmotion_pane
    from zcli_vsphere.tui.svmotion import SvMotionScreen

    # The sentence is gone from the source, not just from one path through it.
    assert "the VM is here" not in inspect.getsource(svmotion_pane)
    assert "theme.ON if here" not in inspect.getsource(nics_module)

    async def rows():
        session = DemoSession()
        row = next(r for r in session.cached("vm") if r["name"] == "zbox-35")
        async with running(session, size=(120, 36)) as (app, pilot):
            screen = SvMotionScreen(app.session, {**row, "obj": None})
            app.push_screen(screen)
            await settle(pilot)
            here = svmotion.Target(name="NFS-02", moref="ds-2", capacity=10 * 1024**4,
                                   free=4 * 1024**4, current=True)
            other = svmotion.Target(name="NFS-01", moref="ds-1", capacity=10 * 1024**4,
                                    free=8 * 1024**4)
            screen.plan = svmotion.Plan(vm="zbox-35", moving=20 * 1024**3, targets=[here, other])
            return screen._row_text(here, False).plain, screen._row_text(other, False).plain

    current, candidate = asyncio.run(rows())
    assert "←" in current and "is here" not in current, current
    assert current.rstrip().endswith(("←", "")) or "←" in current.split("free", 1)[1], (
        "the arrow goes at the end of the row, after the free space")
    assert "←" not in candidate

    # The NIC pane's portgroup stage: the one the adapter is on carries the arrow — and only
    # the arrow, so the mark is the same here as on a host or a datastore.
    state = _nic_pane(keys=["enter"], on="VM Network")
    marked = [line for line in state["body"].splitlines() if "VM Network" in line]
    assert marked and marked[0].rstrip().endswith("←"), state["body"]
    assert all("←" not in line for line in state["body"].splitlines()
               if "zpod-trunk" in line), "only the row the adapter is on is marked"


def test_the_search_view_colours_a_bar_field_as_the_list_views_do():
    """The CLI half is `find --fields`; this is the pane's. Both read `fields.style`, so a
    CPU bar is in the gradient here too rather than a plain cell."""
    import asyncio

    from tests.pilot import settle
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.search import SearchScreen

    async def check():
        app = ZcliApp(DemoSession())
        async with app.run_test(size=(110, 32)) as pilot:
            await pilot.press(_view_key("search"))
            await settle(pilot)
            search = app.screen
            assert isinstance(search, SearchScreen)
            search.set_type("h")
            await settle(pilot)
            host = app.session.cached("h")[0]
            cpu = search._cell(host, "col:CPU")
            name = search._cell(host, "name")
            return str(cpu.style), str(name.style)

    cpu_style, name_style = asyncio.run(check())
    assert cpu_style.startswith("#"), f"the bar lost its gradient: {cpu_style!r}"
    assert name_style in ("", "none"), "a name stays in ink"


def test_the_services_pane_refuses_stop_and_restart_on_a_protected_host():
    """The registry lists `service stop` and `service restart` for a host, and the CLI
    refuses both before anything is asked. The pane that offers the same five verbs is
    opened by an unguarded `s` — it also starts and enables, which the guard leaves open —
    so it refuses the two in place, from the row, with the reason in its result line, and
    the call is never made. `start` on the same host still runs.
    """
    import asyncio

    from tests.pilot import running, settle
    from zcli_vsphere import inventory, ops
    from zcli_vsphere.config import ProtectedEntry
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.tui.services import ServiceScreen

    session = DemoSession()
    # The fixture's host rows carry no managed object, so the list is painted by hand and
    # the reload after an operation is stubbed, as the privilege test above does.
    host = {**next(r for r in inventory.rows_for(session, "h")
                   if r["name"].startswith("esxi11")), "obj": object()}
    ops.set_declared({host["moref"]: ProtectedEntry(moref=host["moref"], type="host",
                                                     name="esxi11")})
    calls: list[tuple[str, str]] = []

    async def drive() -> tuple[str, str]:
        async with running(session, size=(110, 40)) as (app, pilot):
            screen = ServiceScreen(host)
            screen._fetch = lambda: None
            app.push_screen(screen)
            await settle(pilot)
            screen._paint([ops.Service(key="TSM-SSH", label="SSH", running=True,
                                       policy="on", required=False)])
            await settle(pilot)
            assert screen._selected() is not None, "no service row to act on"
            screen._do("stop", lambda h, key: calls.append(("stop", key)) or "stopped")
            refused = screen.query_one("#result").render().plain
            screen._do("restart", lambda h, key: calls.append(("restart", key)) or "restarted")
            screen._do("start", lambda h, key: calls.append(("start", key)) or "started")
            await settle(pilot)
            return refused, screen.query_one("#result").render().plain

    try:
        refused, after = asyncio.run(drive())
    finally:
        ops.set_declared({})

    assert "protected" in refused and "stop refused" in refused, refused
    assert [verb for verb, _key in calls] == ["start"], calls
    assert "started" in after, after


def test_no_screen_of_ours_sets_textuals_loading_reactive():
    """`self.loading = True` on a screen is not a flag of ours: it is Textual's reactive on
    every widget, and on a screen it draws the framework's LoadingIndicator over the whole
    terminal — reported as "the x-t loading fix is not scoped to the window but the whole
    screen". A pane that waits names its own state (`reading`) and draws its own spinner.
    A `DataTable` may still be told it is loading: that indicator is the table's own."""
    import re
    from pathlib import Path

    tui = Path(__file__).resolve().parents[1] / "zcli_vsphere" / "tui"
    offenders = []
    for path in sorted(tui.glob("*.py")):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            # Annotated assignments too: `self.loading: set[str] = set()` set the same
            # reactive, and was only harmless because an empty set is falsy.
            if re.search(r"\bself\.loading\s*(:|=)", line):
                offenders.append(f"{path.name}:{number}: {line.strip()}")
    assert not offenders, "\n".join(offenders)


def test_every_pane_that_reads_in_a_worker_says_so_in_its_own_body():
    """design/tui.md §zcli_wait: a pane that asks vCenter, a guest or a feed in a thread
    worker shows `widgets.waiting` inside itself while it waits, or hands a `DataTable` its
    own indicator. A module that runs such a worker and draws neither is a pane that sits
    silent for the seconds the answer takes."""
    import re
    from pathlib import Path

    tui = Path(__file__).resolve().parents[1] / "zcli_vsphere" / "tui"
    # Workers that are not reads: they act, and `zcli_result` carries their progress.
    # The list views, the alarm, task, service and search tables are not here: they hand
    # their `DataTable` its own indicator, which the check below accepts.
    EXEMPT = {
        "deploy.py",     # the deploy forms: a clone is a task with a bar
        "envs.py",       # connect/probe: the probe's own step lines are its feedback
        "mount.py",      # mount/remove/add: tasks with a `Results` block per host
        "templates.py",  # sync: a transfer bar per row
        "xvmotion.py",   # pre-flight reports in its result line; the copy has a bar
    }
    silent = []
    for path in sorted(tui.glob("*.py")):
        source = path.read_text()
        if "@work(thread=True" not in source or path.name in EXEMPT:
            continue
        if not re.search(r"\b(waiting|spinner_frame)\(", source) and ".loading = True" not in source:
            silent.append(path.name)
    assert not silent, f"panes that read in a worker and never say so: {silent}"
