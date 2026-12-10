"""Surface parity: no capability may exist on one surface only.

The whole design rests on the CLI and the TUI reading the same descriptors, so this is
enforced by CI rather than by good intentions.
"""

from __future__ import annotations

import pytest
import typer.main

from zcli_vsphere.cli import app as cli_app
from zcli_vsphere.objects import PALETTE_ORDER, TYPES

pytestmark = pytest.mark.unit


def _command_names(app) -> set[str]:
    """Every ``group verb`` pair the CLI exposes, however deep the groups go.

    Two levels, until a group grew one of its own: `datastore cluster list` was in the tree
    and not in this set, so a test asking whether a type has a `list` command was told no
    about a command that runs.
    """
    def walk(node, prefix: str = "") -> set[str]:
        names: set[str] = set()
        for name, child in (getattr(node, "commands", None) or {}).items():
            if getattr(child, "commands", None):
                names.add(f"{prefix}{name}")
                names |= walk(child, f"{prefix}{name} ")
            else:
                names.add(f"{prefix}{name}")
        return names

    return walk(typer.main.get_command(app))


# Types reachable through a dedicated screen rather than a numbered list view. The template
# catalog is local configuration, not vSphere rows, so it gets its own manager on Ctrl+T
# beside the connection manager on Ctrl+E.
DEDICATED_SCREENS = {"tpl": "ctrl+t"}

# The explorer is a view too, and for most types it is the view: VMs, hosts, clusters and
# vApps are reached through whichever of its four hierarchies matches the question, which
# is why none of them has a flat list any more.


def test_every_listable_type_is_reachable_in_the_tui():
    """A type with a `list` command must be reachable in the TUI — by a numbered view, by
    a dedicated screen with its own binding, or by an explorer hierarchy.

    The third route is what removing the VM, Hosts and vApps lists rests on: those types
    did not become unreachable, they stopped having a second, worse way to reach them.
    """
    from zcli_vsphere.objects import HIERARCHIES
    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.widgets import VIEW_BAR

    cli = _command_names(cli_app)
    listable = {"vm", "h", "cl", "pg", "ds", "va", "tpl", "pod"}
    group_for = {"vm": "vm", "h": "host", "cl": "cluster", "pg": "net", "ds": "ds",
                 "va": "vapp", "tpl": "template", "pod": "datastore cluster"}
    app_keys = {b.key for b in ZcliApp.BINDINGS}

    in_explorer = {tag for table in HIERARCHIES.values()
                   for children in table.values() for tag in children}

    # The flat list views: the entries on the view bar that are object types, which is the
    # two whose lists say something a tree cannot — datastore usage, and a portgroup's VLAN
    # and uplinks. Read off the bar the app draws rather than from a tuple beside it; the
    # tuple existed, had no production reader, and was held up by this test alone.
    views = {tag for tag, _label in VIEW_BAR if tag in TYPES}

    for tag in listable:
        assert f"{group_for[tag]} list" in cli, f"{tag} has no CLI list command"
        if tag in DEDICATED_SCREENS:
            key = DEDICATED_SCREENS[tag]
            assert key in app_keys, f"{tag} claims a dedicated screen on {key}, which is unbound"
        else:
            assert tag in views or tag in in_explorer, (
                f"{tag} is listable in the CLI and has neither a view nor a place in the tree"
            )

    assert views == {"pg", "ds"}, (
        f"the view bar's object-type entries changed: {sorted(views)} — if that is "
        "deliberate, this listing's expectations move with it")


def test_searchable_types_are_all_real():
    for tag in PALETTE_ORDER:
        assert tag in TYPES


def test_core_commands_exist():
    """The documented surface, asserted so a refactor cannot quietly drop a verb."""
    cli = _command_names(cli_app)
    expected = {
        "env add", "env list", "env test", "env use", "env rm", "env info",
        "template add", "template list", "template info", "template inspect",
        "template set", "template edit", "template refresh", "template rm",
        "vm list", "vm info", "host list", "host info", "cluster list", "cluster info",
        "net list", "net info", "ds list", "ds info", "vapp list", "vapp info",
        "config path", "config show", "ls", "find", "tui",
    }
    missing = expected - cli
    assert not missing, f"missing commands: {sorted(missing)}"


def test_removed_actions_are_gone_from_both_surfaces():
    """A capability removed from one surface must not survive on the other.

    `vm suspend` was removed from the TUI as never used in practice, and stayed on the CLI
    for weeks — the parity tests compare *types*, not verbs, so nothing noticed. This is the
    narrow version of the missing check: whatever we decided not to offer, we do not offer.

    `vapp suspend` is deliberately still here. Suspending a vApp is an ordered operation over
    its members, it exists on both surfaces, and nobody asked for its removal.
    """
    from zcli_vsphere.tui.actions import ACTIONS

    cli = _command_names(cli_app)
    labels = {tag: {action.label for action in actions} for tag, actions in ACTIONS.items()}

    assert "suspend" not in labels.get("vm", set()), "suspend was removed from VM actions"
    assert "vm suspend" not in cli, "so it must not survive on the CLI either"

    assert "suspend" in labels.get("va", set()), "the vApp-level operation is intentional"
    assert "vapp suspend" in cli, "and present on both surfaces"


def test_no_cli_group_advertises_a_feature_that_was_removed():
    """`snap` was removed wholesale. A group left registered with no commands, or a docstring
    still promising snapshots, is how a removed feature keeps looking present."""
    import typer.main

    click_app = typer.main.get_command(cli_app)
    assert "snap" not in click_app.commands, "the snapshot group was removed"

    for name, group in click_app.commands.items():
        subcommands = getattr(group, "commands", None)
        if subcommands is not None:
            assert subcommands, f"{name} is registered with no commands"


def test_the_website_carries_no_colour_of_its_own():
    """The light theme for the site is one CSS table, and this is what makes that possible.

    Holds: design/README.md §The look and feel

    Every capture is inlined rather than loaded as an image, so a `fill:` inside one can
    read a variable from the document — which means one capture can be drawn in either
    theme, and a light site does not mean taking 162 screenshots a second time, forever,
    against a lab.

    Two rules hold it up. A page may not contain a raw colour: if one does, that pixel is
    dark on a light page. And a *presentation attribute* — `fill="#171c24"` on an element —
    cannot read a variable at all; `fill="var(--x)"` is invalid rather than ignored, and
    the element falls back to black. Those keep their hex and gain a style attribute, which
    is a CSS declaration, can read a variable, and wins.
    """
    import pathlib
    import re
    import sys

    root = pathlib.Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from shots import is_a_theme_picture

    pages = sorted((root / "site" / "website").glob("*.html"))
    # Thirty-odd, not ninety: the site is six sections deep rather than eleven topics with
    # a page per subsection. The floor is here to catch a build that did not run at all.
    assert len(pages) > 25, f"only {len(pages)} pages — was the site built?"

    for page in pages:
        text = page.read_text()
        # A picture *of* a palette keeps its own colours and says so with a class — the
        # light-theme screenshots would otherwise be recoloured to match whichever theme
        # the reader chose, leaving the page claiming to show a light theme while showing
        # something else.
        text = re.sub(r'<svg[^>]*class="[^"]*theme-shot[^"]*".*?</svg>', "", text,
                      flags=re.S)
        # A *declaration* is what paints, and none of them may name a colour: this catches
        # `fill: #171c24` inside a capture's own style block, which is where 78% of the
        # site's colour lives. A hex in prose — the changelog quotes two of them — is
        # words about a colour rather than a colour, and is left alone.
        painted = re.findall(
            r"(?:fill|stroke|color|background(?:-color)?)\s*:\s*(#[0-9a-fA-F]{6})", text)
        assert not painted, f"{page.name} paints with {len(painted)} raw colours: {painted[:4]}"
        for attribute in re.findall(r'\b(?:fill|stroke)="([^"]*)"', text):
            assert not attribute.startswith("var("), (
                f"{page.name}: a presentation attribute reads a variable, which renders "
                "black — it needs a style attribute beside it")

    # And the stylesheet defines both halves of every variable the pages read.
    css = (root / "site" / "website" / "assets" / "site.css").read_text()
    used = set(re.findall(r"var\((--c-[0-9a-f]{6})\)", "".join(
        page.read_text() for page in pages[:8])))
    # Both tables, read from their own blocks: the stylesheet carries two `:root` rules
    # and two light ones — the site's own colours, and the captures'.
    def declared(selector: str) -> set[str]:
        found: set[str] = set()
        for block in re.findall(re.escape(selector) + r"\s*\{([^}]*)\}", css):
            found |= set(re.findall(r"(--c-[0-9a-f]{6}):", block))
        return found

    dark = declared(":root")
    light = declared(":root[data-theme='light']") | declared(':root[data-theme="light"]')
    assert used <= dark, f"no dark value for {sorted(used - dark)[:4]}"
    assert used <= light, f"no light value for {sorted(used - light)[:4]}"
    assert dark == light, "the two tables do not carry the same colours"
    assert is_a_theme_picture("explorer_in_the_light_theme"), "the exemption is by name"


def test_the_published_pages_state_the_real_test_counts():
    """The book prints how many tests there are, beside an argument that everything here
    is tested — so a stale number there is worse than no number.

    It used to be typed into `book_data.py` and this test compared it to the suite, which
    meant the suite failed on a *number* on almost every change. The number is counted at
    build time now, and what is checked here is that the built page was rebuilt after the
    last test was added: a published page quoting last week's figure is the actual defect,
    and the one nobody would otherwise notice.
    """
    import re
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from testcount import counts

    now = counts()
    page = (root / "site" / "screens.html").read_text()
    # The row the book renders for each tier, matched as a row rather than as a number
    # loose in a megabyte of HTML — `772` appears in a build number, a moref and a
    # timestamp, and matching those is how this test passed with the page falsified.
    for tier, number in now.items():
        # `772 unit`, `12 live read-only` — the shape the book's header renders, matched
        # as "a number immediately before this tier's name". A bare number search passes
        # on a build number or a moref, which is how the first version of this test
        # passed against a page somebody had falsified.
        stated_here = re.search(rf"([0-9]+)\s+{re.escape(tier)}\b", page)
        assert stated_here, f"the built book does not state a {tier} count"
        assert int(stated_here.group(1)) == number, (
            f"the built book states {stated_here.group(1)} {tier} tests and there are "
            f"{number} — rebuild it with `uv run python tools/gallery.py`")

    # The website states it in its nav rail, on every page.
    site = (root / "site" / "index.html").read_text()
    stated = re.search(r"([0-9]+) unit tests", site)
    assert stated, "the built website does not state a unit-test count"
    assert int(stated.group(1)) == now["unit"], (
        f"the built website states {stated.group(1)} unit tests and there are "
        f"{now['unit']} — rebuild it with `uv run python tools/build_site.py`")


# Every TUI action, and the CLI command that does the same thing. Written out rather than
# guessed at, because the two surfaces name things for different readers: a button says
# "power on" and a command says `vm on`, and no amount of string matching turns "destroy"
# into `vm rm`. Maintenance mode was TUI-only for weeks because nothing checked this.
ACTION_TO_COMMAND = {
    # Offered on every object type, so it appears once per tag here.
    **{(tag, "Object Inspector"): "inspect"
       for tag in ("vm", "tpl", "h", "va", "vc", "ds")},
    ("vm", "power on"): "vm on",
    ("vm", "shutdown guest"): "vm shutdown",
    ("vm", "restart guest"): "vm restart",
    ("vm", "power off"): "vm off",
    ("vm", "reset"): "vm reset",
    ("vm", "send keys"): "vm keys",
    ("vm", "screenshot"): "vm screenshot",
    ("vm", "console links"): "vm console",
    ("vm", "grow disk"): "vm disk",          # `vm disk grow`, a nested group
    ("vm", "upgrade hardware"): "vm hw",     # `vm hw upgrade`, the same nested shape
    ("vm", "destroy"): "vm rm",
    # The three guest-operations doors. `guest files` is a nested group, like `vm disk`.
    ("vm", "guest processes"): "vm guest ps",
    ("vm", "run in guest"): "vm guest run",
    ("vm", "guest files"): "vm guest files",
    ("ds", "mount on other hosts"): "ds mount",
    ("ds", "add an NFS datastore"): "ds add",
    ("ds", "remove from hosts"): "ds rm",
    ("h", "Available Updates"): "env version",
    ("vc", "Available Updates"): "env version",
    # The pane chooses; `vm net set --nic --to` is the same reconfigure, and
    # `vm net targets` prints the list the pane offers.
    ("vm", "modify NIC connection"): "vm net",
    ("vm", "vMotion"): "vm move",            # `vm move --host`, the same migration
    # The storage half of the same command: `vm move --datastore` relocates the disks,
    # which is what the pane does once a datastore is chosen.
    ("vm", "svMotion"): "vm move",
    ("vm", "xvMotion"): "vm xvmotion",
    ("tpl", "deploy from this"): "vm deploy",
    ("tpl", "delete template"): "template unsync",
    ("h", "enter maintenance"): "host maintenance",
    ("h", "exit maintenance"): "host maintenance",
    ("h", "services"): "host service",
    ("va", "power on"): "vapp on",
    ("va", "shutdown"): "vapp shutdown",
    ("va", "power off"): "vapp off",
    ("va", "suspend"): "vapp suspend",
    # The alarm pane's own two, which act on a triggered alarm rather than on an object.
    ("alarm", "acknowledge"): "alarm ack",
    ("alarm", "clear of this kind"): "alarm clear",
}


def test_every_tui_action_has_a_cli_command():
    """The parity rule, for verbs rather than types.

    The type-level test says a VM is reachable on both surfaces. It says nothing about
    whether what you can *do* to one is — which is how the TUI could enter maintenance mode
    and the CLI could not.
    """
    from zcli_vsphere.tui.actions import ACTIONS, for_row

    cli = _command_names(cli_app)
    missing_map, missing_cli = [], []
    # `for_row`, not `ACTIONS`: entries offered on every type are appended there rather
    # than repeated in each table, and reading the table alone made the inspector — which
    # has a CLI twin — invisible to this check.
    for tag in ACTIONS:
        for action in for_row({"tag": tag}):
            key = (tag, action.label)
            if key not in ACTION_TO_COMMAND:
                missing_map.append(key)
                continue
            command = ACTION_TO_COMMAND[key]
            if command not in cli:
                missing_cli.append(f"{tag}:{action.label} -> {command}")

    assert not missing_map, f"new TUI actions with no entry in ACTION_TO_COMMAND: {missing_map}"
    assert not missing_cli, f"TUI actions whose CLI command does not exist: {missing_cli}"


def test_the_action_map_does_not_name_commands_that_are_gone():
    """The other direction: an entry here pointing at a removed command would hide the fact
    that the action is now TUI-only."""
    cli = _command_names(cli_app)
    stale = sorted({c for c in ACTION_TO_COMMAND.values() if c not in cli})
    assert not stale, f"the map points at commands that no longer exist: {stale}"


def test_maintenance_mode_is_one_implementation():
    """Both surfaces call ops.maintenance. The TUI used to drive the task itself, which is
    how the two could have drifted even once the command existed."""
    import inspect

    from zcli_vsphere import ops
    from zcli_vsphere.cli import host_cmds
    from zcli_vsphere.tui import actions

    assert "EnterMaintenanceMode_Task" in inspect.getsource(ops.maintenance)
    for module in (actions, host_cmds):
        source = inspect.getsource(module)
        assert "ops.maintenance(" in source, module.__name__
        assert "EnterMaintenanceMode_Task" not in source, f"{module.__name__} drives it itself"


def test_resource_pools_are_reachable_from_the_cli_too():
    """The TUI has shown pools in the explorer since it existed; the CLI had no way to see
    one at all. The parity rule covers types, and this one had slipped through because
    nothing listed it on either side."""
    import typer.main

    from zcli_vsphere.objects import TYPES

    commands = typer.main.get_command(cli_app).commands
    assert "pool" in commands, "resource pools need a CLI group"
    assert {"list", "info"} <= set(commands["pool"].commands)
    assert "rp" in TYPES


def _tui_sections(session, row: dict) -> list[str]:
    """The section headings the detail page draws for this object."""
    import asyncio

    from zcli_vsphere.tui.app import ZcliApp
    from zcli_vsphere.tui.detail import DetailScreen

    async def run():
        app = ZcliApp(session)
        async with app.run_test(size=(160, 48)) as pilot:
            for _ in range(8):
                await pilot.pause()
            screen = DetailScreen(row)
            app.push_screen(screen)
            for _ in range(30):
                await pilot.pause()
            titles = []
            for title, _rows in screen._blocks():
                text = title.plain if hasattr(title, "plain") else str(title)
                # A heading may carry a hint for the key that expands it; the hint is not
                # part of what the section *is*.
                titles.append(text.split("[")[0].split("(")[0].strip().lower())
            return [t for t in titles if t]

    return asyncio.run(run())


def _cli_sections(session, row: dict, builder) -> list[str]:
    """The same, from the CLI's block builder for that type."""
    from zcli_vsphere.cli.pages import _section_names

    return [name.replace("-", " ") for name in _section_names(builder(row, session))]


def test_the_cli_shows_every_section_the_tui_does():
    """Reported: `host info` shows four short blocks where the host page shows nine — the
    topology, the NICs, the VMkernel ports and both storage sections were on the screen
    only.

    The rule this enforces is the one that was asked for afterwards: the TUI is the source
    of truth for how much is known about an object, and the CLI — the surface you would
    use to compare two hosts or feed a script — must carry all of it. So this compares the
    two rather than checking that a particular section exists: a section added to a page
    tomorrow fails here until it reaches the command line.

    Runs against the demo fixture, which is why it covers the types the fixture has real
    objects for; the host's configuration sections need a real host and are checked live.
    """
    from zcli_vsphere.cli import pages
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for

    builders = {
        "vm": pages._vm_blocks,
        "h": pages._host_blocks,
        "ds": pages._ds_blocks,
        "pg": pages._net_blocks,
        "cl": pages._cluster_blocks,
        "va": pages._vapp_blocks,
        "rp": pages._pool_blocks,
        # The last type to have a page on one surface and nothing on the other: a
        # datastore cluster was drawn in full by the TUI and `info` did not know the type
        # existed. Both build from `pageview.pod_blocks` now, so this compares them.
        "pod": pages._pod_blocks,
        # Both switches, which are two pages on purpose: a distributed switch has a version
        # and an upgrade, a standard one has a per-host security and teaming policy, and
        # neither page is the other with rows removed.
        "vds": pages._vds_blocks,
        "vss": pages._vss_blocks,
    }

    session = DemoSession()
    missing: dict[str, list[str]] = {}
    for tag, builder in builders.items():
        rows = rows_for(session, tag)
        if not rows:
            continue
        row = rows[0]
        on_screen = _tui_sections(session, row)
        on_cli = _cli_sections(session, row, builder)
        gap = [name for name in on_screen if name not in on_cli]
        if gap:
            missing[tag] = gap
    assert not missing, (
        "these sections are on the detail page and not in `info`: " + repr(missing))


# Page sections that come from one builder in `pageview`, rather than from two that agree
# today. Each entry is the object type, the shared function, and the sections it owns; the
# merge is section by section, so one type appears as many times as it has been merged.
SHARED_PAGES = (
    ("pg", "net_blocks", ("NETWORK",)),
    ("va", "vapp_blocks", ("STATE",)),
    ("ds", "ds_blocks", ("CAPACITY", "ATTACHED")),
    ("ds", "ds_breakdown", ("WHERE THE SPACE WENT",)),
    ("ds", "vsan_blocks", ("VSAN",)),
    ("h", "host_blocks", ("STATE", "HARDWARE", "LOAD")),
    ("cl", "cluster_capacity", ("CAPACITY",)),
    ("cl", "cluster_load", ("UTILISATION", "PER HOST")),
    ("vm", "vm_utilisation", ("UTILISATION",)),
    ("vm", "vm_blocks", ("IDENTITY", "UTILISATION", "VMWARE TOOLS", "PLACEMENT",
                         "RESOURCES", "NETWORK", "STORAGE", "GUEST FILESYSTEMS",
                         "OVF PROPERTIES")),
)

def _layout_for(name: str, row: dict, session) -> dict:
    """The layout arguments a shared builder takes, as the command line passes them.

    Layout is a parameter and data is not, so only the builders that draw something have
    any — but a builder given *different* layout than the surface it is being compared
    against is a comparison of two different pages. The vSAN table drops columns as the
    width falls, so it has to be asked at the width the command line asks at.
    """
    from zcli_vsphere import config, pageview, render
    from zcli_vsphere import storage as storage_info
    from zcli_vsphere.cli import pages

    if name == "vm_blocks":
        vm = row.get("obj")
        return {
            "vm": vm,
            "read": lambda: storage_info.vm_storage(session, vm),
            "layout": pageview.VmLayout(
                utilisation=lambda long, _short: (long, pages._cli_bar_cells(30)),
                storage_bar=lambda figures: pages._cli_bar_cells(len(figures) + 8),
                mounts=lambda _width, long, _short: (long, pages._cli_bar_cells(34)),
            ),
        }
    if name == "vm_utilisation":
        # The two decisions the page makes together and the command line does not make at
        # all: it always has room for the long form, and its bar is what the line leaves.
        return {"vm": row.get("obj"),
                "layout": lambda long, _short: (long, pages._cli_bar_cells(30))}
    if name in ("vsan_blocks", "cluster_load"):
        return {"bar_cells": 12, "width": render.console().width - 4,
                "settings": config.settings()}
    if name in ("ds_blocks", "ds_breakdown", "host_blocks"):
        return {"bar_cells": 12}
    return {}


def _no_bar(value) -> str:
    """A row's text with the bar collapsed to one mark.

    How many cells a bar gets is the one thing the two surfaces are *supposed* to disagree
    about — the page measures its pane, the command line measures the terminal — so a
    comparison that counted them would fail on the thing this design allows. What has to
    match is that there is a bar there, and everything either side of it.
    """
    import re

    return re.sub(r"[█░▏▎▍▌▋▊▉]+", "█", str(getattr(value, "plain", value)))


def _plain(label) -> str:
    """A row's label as text, whether it was written as one or coloured."""
    return getattr(label, "plain", label if isinstance(label, str) else str(label or ""))


def test_the_shared_page_sections_are_the_same_rows_on_both_surfaces():
    """The point of one builder is that there is nothing left to drift.

    Both surfaces are asked for the page and the shared sections are compared row by row —
    labels and values, not just the section names. Comparing names alone is what the other
    test here does, and it is how `"the same four the pane shows"` sat above a comment in
    the CLI for months while the page had grown two more.

    Values as *text*: the page may draw a bar where the command line prints a figure, and
    that is layout. What has to match is which rows there are and what they say.
    """
    from zcli_vsphere import pageview
    from zcli_vsphere.cli import pages
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for

    builders = {"pg": pages._net_blocks, "va": pages._vapp_blocks,
                "ds": pages._ds_blocks, "h": pages._host_blocks,
                "cl": pages._cluster_blocks, "vm": pages._vm_blocks}
    session = DemoSession()
    checked = 0

    for tag, shared_name, owned in SHARED_PAGES:
        rows = rows_for(session, tag)
        if not rows:
            continue
        row = rows[0]
        extra = _layout_for(shared_name, row, session)
        # `cluster_capacity` reads the row and nothing else — no session, no bar.
        build = getattr(pageview, shared_name)
        shared = dict(build(row) if shared_name == "cluster_capacity"
                      else build(session, row, **extra))
        assert set(owned) <= set(shared), (
            f"{shared_name} no longer builds {owned}: {list(shared)}")

        on_cli = dict(builders[tag](row, session))
        for section in owned:
            # Labels stripped: a continuation row is `" "` in the shared vocabulary and
            # `""` to the command line's printer — the same row, spelled for two printers.
            # And read through `_plain`, because a label may carry a colour of its own: a
            # host's HA mark is drawn inside its name, and the two surfaces have to agree
            # about that row like any other.
            want = [(_plain(label).strip(), _no_bar(value))
                    for label, value, _style in shared[section]]
            got = [(_plain(label).strip(), _no_bar(value))
                   for label, value in on_cli[section]]
            assert got == want, f"{tag}.{section} differs on the command line: {got} != {want}"
            checked += 1

    assert checked >= 22, f"only {checked} shared sections were compared"


def test_every_vm_listing_starts_from_the_same_three_columns():
    """The one shared section the row-by-row guard above cannot name.

    Every VM list on either surface puts a heading with a *count* over itself —
    `VIRTUAL MACHINES (13)` — so there is no fixed section name to look it up by. This
    names the builders instead. Five listings across two surfaces: a datastore's, a
    portgroup's, a vApp's, a cluster's and the command line's plain one. What follows the
    first three columns is what each is for and differs; the three themselves do not, and
    no surface draws them itself any more.
    """
    import inspect

    from zcli_vsphere import pageview
    from zcli_vsphere.cli import pages
    from zcli_vsphere.tui import blocks

    for surface in (pages._attached_vm_block, pages._cluster_live_blocks,
                    pages._pool_children_blocks, pages._vapp_blocks,
                    blocks.PageBlocks._datastore_vms, blocks.PageBlocks._network_vms,
                    blocks.PageBlocks._cluster_blocks, blocks.PageBlocks._vapp_blocks):
        source = inspect.getsource(surface)
        assert "power_glyph" not in source, (
            f"{surface.__qualname__} draws a VM row itself")
        assert "pageview." in source, surface.__qualname__

    # And the three columns are drawn once.
    head = inspect.getsource(pageview.vm_head)
    assert "power_glyph" in head and "guest.ipAddress" in head
    for builder in (pageview.vm_list_rows, pageview.vapp_member_rows):
        assert "vm_head(" in inspect.getsource(builder)


def _documented_commands() -> list[tuple[str, str]]:
    """Every documented `zcli-vsphere …` line. Harvested in `tests/docs.py`, because the
    sweep that *runs* them reads the same list — and two scanners would disagree about
    which lines are commands by the next release.

    Plus the examples written inside a command's own docstring, which that sweep cannot
    run — one of them writes a screenshot to a path, and a sweep that leaves a file behind
    on somebody's machine is worse than one that checks a shape. Checked against the
    command tree here, which is what catches a renamed flag either way.
    """
    from tests.docs import docstring_examples, documented_commands

    return documented_commands() + docstring_examples()


def test_every_documented_command_line_is_one_the_cli_accepts():
    """Reported: `zcli-vsphere -e cloud vm list --json | jq …` — copied from the website —
    failed with `No such option: --json`.

    Two faults in one line, and both are the kind a page of hand-written examples grows:
    the flag was written after the subcommand, where Click could not bind it, and the jq
    filter named a field the JSON does not have. Nothing checked either, because an
    example is prose until something runs it.

    This walks the real command tree for every documented line: the subcommand must
    exist and every option on it must be one that command or the global callback takes.
    """
    import shlex

    import typer.main

    from zcli_vsphere.cli import GLOBAL_FLAGS, hoist_globals
    from zcli_vsphere.cli import app as cli_app

    root = typer.main.get_command(cli_app)
    broken: list[str] = []

    for source, line in _documented_commands():
        try:
            argv = hoist_globals(shlex.split(line)[1:])
        except ValueError:
            continue  # an example with unbalanced quotes is prose, not a command

        # Skip each global flag and, where it takes one, its value: `-e cloud` puts a
        # word in front of the subcommand that is not a subcommand.
        rest, skip = [], False
        for token in argv:
            if skip:
                skip = False
                continue
            name = token.split("=", 1)[0]
            if name in GLOBAL_FLAGS:
                skip = GLOBAL_FLAGS[name] and "=" not in token
                continue
            rest.append(token)

        command, path, unknown_command = root, [], False
        for token in rest:
            if token.startswith("-"):
                continue
            subs = getattr(command, "commands", None)
            if not subs:
                break  # the rest are arguments to a leaf command
            if token not in subs:
                # At the top level an unknown word means this was prose that happened to
                # name the tool — "zcli-vsphere reads these files" — and the scanner
                # cannot tell that apart from a typo. Below the top level it is a real
                # command line with a real mistake in it.
                if path:
                    broken.append(f"{source}: `{line}` — no `{token}` under "
                                  f"`{' '.join(path)}`")
                unknown_command = True
                break
            command = subs[token]
            path.append(token)
        if unknown_command:
            continue

        # `secondary_opts` too: a boolean flag declared `--acknowledged /
        # --unacknowledged` keeps the negative spelling there, and a checker that reads
        # only `opts` calls a real option a typo — which is what it did to
        # `alarm list --unacknowledged`.
        known = {opt for param in command.params
                 for opt in (list(getattr(param, "opts", []))
                             + list(getattr(param, "secondary_opts", [])))}
        known |= set(GLOBAL_FLAGS) | {"--help", "-h"}
        for token in argv:
            name = token.split("=", 1)[0]
            # A negative sort key — `--sort -summary.hardware.memorySize` — is a value
            # that starts with a dash, not a flag.
            if not name.startswith("-") or name in known or name in ("--", "-"):
                continue
            if len(name) > 2 and not name.startswith("--"):
                continue
            broken.append(f"{source}: `{line}` — `{name}` is not an option of "
                          f"`{' '.join(path) or 'zcli-vsphere'}`")

    assert not broken, "documented commands the CLI would refuse:\n  " + "\n  ".join(broken)


def test_every_documented_json_field_exists():
    """The other half of the same report: the jq filter named `.power`, and the field is
    `pwr`. A command that runs and a filter that matches nothing look identical in a
    pipeline — the exit status is 0 and the output is empty.

    The keys come from the same descriptor the payload is built from, so this cannot drift
    from what `--json` actually emits.
    """
    import re

    from zcli_vsphere import hostinfo, hostview
    from zcli_vsphere.cli import pages
    from zcli_vsphere.cli.pages import _section_names
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.objects import TYPES

    session = DemoSession()
    builders = {"vm": pages._vm_blocks, "h": pages._host_blocks,
                "cl": pages._cluster_blocks, "ds": pages._ds_blocks,
                "pg": pages._net_blocks, "va": pages._vapp_blocks,
                "rp": pages._pool_blocks}

    def keys_for(tag: str) -> set[str]:
        spec = TYPES[tag]
        out = {"name", "type", "moref", "path", "tags", "env", "sections",
               "uuid", "instanceUuid", "annotation"}
        out |= {column.header.lower().replace(" ", "_") for column in spec.columns}
        return out

    def sections_for(tag: str) -> set[str]:
        """Every section name `--json` can carry for this type.

        From the builders themselves, plus the host's configuration sections — those need
        a live host to have any *rows*, but their names are fixed, so an empty detail
        object is enough to know what they are called.
        """
        rows = rows_for(session, tag)
        names = set(_section_names(builders[tag](rows[0], session))) if rows else set()
        if tag == "h":
            names |= set(_section_names(hostview.config_blocks(hostinfo.HostDetail())))
        return names

    # The types a documented `--json` pipeline reads, by the command that produces them.
    by_command = {"vm": "vm", "host": "h", "cluster": "cl", "datastore": "ds", "network": "pg",
                  "vapp": "va", "pool": "rp", "template": "tpl"}

    # The whole documented line this time, pipe and all — `_documented_commands` stops at
    # the pipe, which is where the filter starts, and a first version of this test passed
    # because it was reading nothing at all.
    import html as html_mod
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    lines = [(name, text)
             for name in ("README.md", "tools/spec.py", "tools/spec_content.py",
                          "tools/site_data.py")
             for text in html_mod.unescape((root / name).read_text()).splitlines()]

    broken = []
    checked = 0
    for source, line in lines:
        if "zcli-vsphere" not in line or "--json" not in line or "jq" not in line:
            continue
        group = line[line.index("zcli-vsphere"):].split()[1:]
        tag = next((by_command[word] for word in group if word in by_command), None)
        if tag is None:
            continue
        known = keys_for(tag) | {f"sections.{name}" for name in sections_for(tag)}
        # `.foo`, `.foo.bar`, `select(.foo=="x")` — every field the filter names, dotted
        # pairs included so a section name is checked and not only the word `sections`.
        filters = line.split("jq", 1)[1]
        fields = re.findall(r"\.([a-z_][a-z0-9_-]*(?:\.[a-z_][a-z0-9_-]*)?)", filters)
        for field in fields:
            checked += 1
            if field not in known:
                broken.append(f"{source}: `{line.strip()}` — `.{field}` is not in the "
                              f"{tag} payload: {', '.join(sorted(known))}")

    assert not broken, "documented jq filters that match nothing:\n  " + "\n  ".join(broken)
    assert checked >= 3, f"only {checked} documented fields were checked — is the scan working?"


def test_the_readme_command_table_is_the_command_tree():
    """It was typed by hand, and sixteen of its commands did not exist.

    `snap create`, `snap revert`, `snap rm-all` — snapshot *mutations*, in a tool whose
    test suite forbids them — plus `vm suspend`, `host vms`, `ds ls`, `cluster pools`,
    `env edit` and an `updates` that had become `env version`. Somebody copying a line out
    of the reference got `No such command`, which is the worst first five minutes a tool
    can give anybody.

    Nothing caught it: the other guard here reads `zcli-vsphere …` lines, and a table cell
    holding `` `add` · `list` `` is not one. So the table is generated now, and this fails
    when the file on disk is not what the generator would write.
    """
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    try:
        import readme_commands
    finally:
        sys.path.pop(0)

    text = (root / "README.md").read_text()
    assert readme_commands.START in text and readme_commands.END in text, (
        "the README lost its generated command block")
    on_disk = readme_commands.START + text.split(readme_commands.START, 1)[1].split(
        readme_commands.END, 1)[0] + readme_commands.END

    assert on_disk == readme_commands.table(), (
        "the README command table no longer matches the CLI — run: "
        "uv run python tools/readme_commands.py")


def test_every_picture_the_readme_points_at_exists():
    """A README is read on a web page, where a missing image is a broken icon rather than
    an error anybody sees locally. Both sets are generated — the TUI shots by the snapshot
    suite, the CLI ones by `tools/cli_shots.py` — so a renamed capture breaks the page
    silently."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    referenced = re.findall(r'src="(site/img/[^"]+)"', (root / "README.md").read_text())

    assert referenced, "the README no longer embeds any screenshots"
    missing = [name for name in referenced if not (root / name).exists()]
    assert not missing, (f"the README points at pictures that are not there: {missing} — "
                         "run: uv run python tools/readme_shots.py")


def test_every_readme_picture_is_the_picture_its_source_shows_today():
    """The README's copies are only as true as their last regeneration.

    Holds: AGENTS.md §The five release-time rules

    `tools/readme_shots.py` copies eight snapshots and seven CLI captures into `site/img/`,
    and the check above asks whether the files are *there* — which they are, forever, once
    written. Nothing asked whether they still match what the tests render. Three of the
    fifteen did not: `palette`, `mount` and `logs` had missed a regeneration and were
    showing GitHub the old panel colour while every other picture of the same app had
    moved on. The drift report could not say so either, because `site/img/` was excluded
    from it as a mere copy of the rest.

    Existing is the weaker half of the question. This asks the other half.
    """
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    import readme_shots

    stale = []
    for source_dir, pairs in ((readme_shots.SNAPS, readme_shots.SHOTS),
                              (readme_shots.CLI_SHOTS, readme_shots.CLI)):
        for name, filename in pairs:
            source = source_dir / f"{name}.svg"
            copy = readme_shots.OUT / filename
            if not source.exists() or not copy.exists():
                stale.append(f"{filename} (no {'source' if not source.exists() else 'copy'})")
            elif copy.read_text() != readme_shots._readable(source.read_text()):
                stale.append(f"{filename} ← {name}")

    assert not stale, ("the README shows pictures its sources no longer render: "
                       f"{stale} — run: uv run python tools/readme_shots.py")


def test_the_documented_exit_codes_are_the_ones_the_code_uses():
    """The README, the website and `errors.py` each had a table, and they disagreed.

    The site said 3 was *not found* and 6 was *cannot connect*; the code says 3 is the
    connection family and 6 is aborted. A script branching on the published table would
    have retried the wrong failures. So the tables are checked against the classes rather
    than against each other — and the check is here, where the other "the page says what
    the code does" tests live.
    """
    import re
    from pathlib import Path

    from zcli_vsphere import errors

    codes: dict[int, set[str]] = {}
    for name in dir(errors):
        obj = getattr(errors, name)
        if isinstance(obj, type) and issubclass(obj, errors.ZcliError):
            codes.setdefault(obj.exit_code, set()).add(name)
    # Aborting is not an exception class the CLI raises — it is what the handler does with
    # an interrupt — so it is asserted directly against the handler's source.
    handler = Path("zcli_vsphere/cli/__init__.py").read_text()
    assert "SystemExit(6)" in handler and "KeyboardInterrupt" in handler, (
        "the interrupt no longer exits with the code errors.Aborted carries")
    assert errors.Aborted.exit_code == 6

    root = Path(__file__).resolve().parent.parent
    documented = {}
    for line in (root / "README.md").read_text().splitlines():
        match = re.match(r"\|\s*(\d)\s*\|\s*(.+?)\s*\|$", line.strip())
        if match:
            documented[int(match.group(1))] = match.group(2)
    assert documented, "no exit-code table found in the README"

    for code in sorted(codes):
        assert code in documented, (
            f"exit {code} ({', '.join(sorted(codes[code]))}) is not in the README's table")
    for code in documented:
        assert code in codes or code == 0, (
            f"the README documents exit {code}, which no error class carries")

    # And the generated page carries the same list, in the same order.
    page = (root / "tools/spec.py").read_text()
    table = page[page.index('"errors", "When it goes wrong"'):][:2000]
    for code in sorted(documented):
        assert f"<td>{code}</td>" in table, f"the website's table has no exit {code}"


def test_the_website_only_shows_pictures_that_exist():
    """The rule the old page had and the new one has to keep: a screen cannot appear on
    the website unless something produced it.

    The TUI's pictures come from the snapshot suite, so a screen shown here is a screen a
    test renders. The CLI's come from `tools/cli_shots.py`, captured against a real
    vCenter and committed — so a use case naming a capture nobody took is a broken page,
    and this fails rather than the build quietly writing an empty box.
    """
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from build_site import missing
    from site_data import PAGES

    gaps = missing()
    assert not gaps, "the site names shots that do not exist:\n  " + "\n  ".join(gaps)

    # Every page reachable, every slug unique, and every case on a page has something to
    # show — a case with neither surface is a heading with nothing under it.
    slugs = [page.slug for page in PAGES]
    assert len(slugs) == len(set(slugs)), f"duplicate page slugs: {slugs}"
    for page in PAGES:
        for case in page.cases:
            assert case.tui or case.cli, f"{page.slug}/{case.slug} shows nothing"
            # A case on a guide page carries the pictures for prose that is already above
            # it; requiring it to repeat that prose would be requiring a caption nobody
            # needs. What it must not be is a page with neither words nor pictures, which
            # is what the page-level check above covers.
            assert case.prose.strip() or page.intro.strip(), (
                f"{page.slug}/{case.slug} says nothing and neither does its page")


def test_a_use_case_that_names_a_command_names_one_that_exists():
    """The command under a CLI tab is the one a reader will copy. It goes through the same
    check every other documented command line does — the page had `.power` where the field
    is `pwr` for weeks, on the strength of nobody running it."""
    import shlex
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    import typer.main
    from site_data import PAGES

    from zcli_vsphere.cli import GLOBAL_FLAGS, hoist_globals
    from zcli_vsphere.cli import app as cli_app

    tree = typer.main.get_command(cli_app)
    broken = []
    for page in PAGES:
        for case in page.cases:
            line = case.command
            if not line.startswith("zcli-vsphere") or "·" in line:
                continue  # a list of commands rather than one to run
            argv = hoist_globals(shlex.split(line)[1:])
            command, path, skip = tree, [], False
            for token in argv:
                if skip:
                    skip = False
                    continue
                name = token.split("=", 1)[0]
                if name in GLOBAL_FLAGS:
                    skip = GLOBAL_FLAGS[name] and "=" not in token
                    continue
                if token.startswith("-"):
                    continue
                subs = getattr(command, "commands", None)
                if not subs:
                    break
                if token not in subs:
                    if path:
                        broken.append(f"{page.slug}/{case.slug}: no `{token}` under "
                                      f"`{' '.join(path)}`")
                    break
                command, _ = subs[token], path.append(token)
            known = {opt for param in command.params for opt in getattr(param, "opts", [])}
            known |= set(GLOBAL_FLAGS)
            for token in argv:
                name = token.split("=", 1)[0]
                # `--` ends the options: everything after it is the command's own
                # arguments — an esxcli line handed through by `host esxcli`, not flags to
                # this tool — so option-checking stops here rather than reading `--` and the
                # passed-through command as unknown options.
                if name == "--":
                    break
                if name.startswith("--") and name not in known:
                    broken.append(f"{page.slug}/{case.slug}: `{name}` is not an option of "
                                  f"`{' '.join(path) or 'zcli-vsphere'}`")
    assert not broken, "the website shows commands the CLI would refuse:\n  " + "\n  ".join(broken)


# Pages that legitimately show one surface. Each says why, because "this one is special"
# is how a rule becomes a suggestion — and four of these are about what *cannot* be
# captured rather than about what nobody got round to.
# What kind of object each page's two captures must both be about. The command's verb and
# its object type are read from the command string; the TUI capture has to be a page of the
# same type, or a screen where that type is the subject.
#
# This exists because the website spent two releases pairing a `vm info` with a picture of a
# *host* page, `datastore info` with a *datacenter*, and `related` with an explorer where
# the key was never pressed. Every one of those passed every test: the snapshots were
# stable, the pages built, and nothing anywhere asked whether the two halves of a page were
# about the same thing — which is the only claim the pairing makes.
PAGE_SUBJECT_EXCEPTIONS = {
    # Pages whose two halves are deliberately different shapes: a listing beside the pane
    # that lists, or a form beside the command that would do the same thing headless.
    "connect-add", "connect-first", "connect-manage", "connect-probe", "connect-session",
    "connect-sync", "deploy-add", "deploy-catalog", "deploy-sync", "deploy-wizard",
    "deploy-placement", "deploy-properties", "deploy-deploy",
    "auto-across", "auto-activity", "auto-envs", "auto-exit", "auto-fields", "auto-inspect",
    "auto-json", "auto-logs", "auto-playbooks", "auto-shape",
    "find-across", "find-address", "find-advanced", "find-cli", "find-explorer",
    "find-index", "find-lenses", "find-lists", "find-nothing", "find-palette",
    "look-bars", "look-help", "look-icons", "look-settings", "look-tree",
    "lifecycle-arrow", "lifecycle-data", "lifecycle-none", "lifecycle-releases",
    "lifecycle-rule", "lifecycle-updates",
    "net-list", "net-standard", "net-vm", "op-actions", "op-alarms", "op-console",
    "op-datasets", "op-datasets-bulk", "op-datasets-guest", "op-maint", "op-nics",
    "op-power", "op-svmotion", "op-tasks", "op-xvmotion", "read-alarms", "read-copy",
    "read-detail", "read-events", "read-live", "storage-mount", "storage-policy",
    "storage-snapshots", "storage-vm", "read-vm",
}

# `command verb` -> the pane title this page's TUI capture must carry.
SUBJECT_OF = {
    "vm info": "Virtual machine",
    "host info": "Host",
    "cluster info": "Cluster",
    "datastore info": "Datastore",
    "network info": "Network",
    "vapp info": "vApp",
    "pool info": "Resource pool",
    "template info": "Template",
    "related": "related objects",
}


def test_a_page_shows_the_same_kind_of_thing_on_both_surfaces():
    """A page's TUI picture and its CLI picture have to be about the same object.

    That pairing is the argument this whole project makes — the pane on the left and the
    command on the right are one codebase answering one question — so a page whose halves
    disagree does not merely look untidy, it disproves the claim the page exists to make.

    Read from the pictures, not from intent: the pane title in the SVG against the object
    type the command names. Pages whose two halves are deliberately different shapes — a
    form beside the headless command, a listing beside the pane that lists — are named in
    `PAGE_SUBJECT_EXCEPTIONS`, and that set is a closed list rather than a licence.
    """
    import re
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    import svg_drift
    from site_data import PAGE_SHOTS

    snaps = root / "tests/__snapshots__/test_tui_snapshot"

    def pane_titles(name: str) -> list[str]:
        """Every `name · Type` title in the picture, outermost first.

        All of them, not the first: a pane opened *over* a page — `related objects` over
        the VM it was opened from — puts two titles on screen, and the one the page is
        about is the inner one.
        """
        path = snaps / f"test_{name}.svg"
        if not path.exists():
            return []
        found = []
        for line in svg_drift.svg_to_lines(path.read_text()):
            # Not anchored on the border: a pane opened over a page draws its own title
            # inside the body of the one beneath it, so `related objects` never sits on a
            # `─` run and a border-anchored match could not see it.
            for match in re.finditer(
                    r"([\w.\-]+)\s+·\s+([A-Za-z][A-Za-z ]*?)(?:\s{2,}|\s*[─│]|$)", line):
                found.append(match.group(2).strip())
        return found

    wrong = []
    for slug, (tui, _cli, command) in sorted(PAGE_SHOTS.items()):
        if slug in PAGE_SUBJECT_EXCEPTIONS or not tui or not command:
            continue
        verb = next((v for v in SUBJECT_OF if f" {v} " in f" {command} "), None)
        if verb is None:
            continue
        wanted, shown = SUBJECT_OF[verb], pane_titles(tui)
        if not any(wanted.lower() in title.lower() for title in shown):
            wrong.append(f"{slug}: `{verb}` beside "
                         + (f"a {shown[0]} page" if shown else "a screen with no page"))

    assert not wrong, (
        "pages whose two captures are about different things:\n  " + "\n  ".join(wrong))


# One surface, where one surface is the honest answer. Read per *page* rather than per
# case: a reference chapter carries a dozen subsections and shows both across them, which
# is the promise — a chapter that could only ever show one of the two is the exception, and
# there is one.
ONE_SURFACE_ONLY = {
    # Data sets get no TUI pane *by decision*: the feature exists to be driven by something
    # that is not a person — a pipeline, a boot script, a Terraform output — and a form to
    # fill in is the wrong shape for that.
    "uc-datasets": "a CLI-driven automation feature by decision — no pane is owed",
    # Datastore files have no pane yet, and the page says so rather than borrowing one. The
    # shape now exists — `zcli_files` in `design/tui.md`, drawn for the guest's files — and
    # wiring it to a datastore's browser is a follow-up to take deliberately rather than a
    # side effect of this release. Until then these pages are CLI only and honest about it.
    "uc-iso": "the datastore file commands have no TUI pane yet — zcli_files is the shape",
    "uc-policy": "datastore file listings have no TUI pane yet — zcli_files is the shape",
    # Storage-policy management is a CLI feature by decision: like esxcli and data sets, it
    # is driven by a pipeline rebuilding a lab, and a create/update/rm pane is a fourth kind
    # of thing `design/tui.md` does not describe.
    "uc-ftt0": "storage-policy CRUD is CLI-driven by decision — no pane is owed",
    # Declaring an object off-limits is CLI-driven — `protected add`/`rm` have no pane by
    # decision (a toggle in the actions pane is a deliberate follow-up). The refusal and the
    # PROTECTED chip show in both surfaces; the management is one-surface.
    "uc-protected": "protected add/rm is CLI-driven by decision — the refusal shows in both",
    # `cluster vsphere-ha` is CLI-only for now by decision: the live redrawing reset table is
    # the CLI's, and a TUI HA-reset pane is a deliberate follow-up, not a side effect here.
    "uc-vsphere-ha": "vSphere HA read/reset is CLI-only for now — the live table is the CLI's",
    # Snapshots are read on the VM's detail page and taken from the command line. A pane
    # that takes and removes them is a fourth kind of thing to design — what it lists, what
    # it asks before removing a subtree, how it shows two nodes of the same name — and
    # `design/tui.md` describes three. It is a decision to take deliberately rather than a
    # side effect of shipping the commands.
    "uc-snapshot": "taking and removing snapshots has no TUI pane yet — see design/tui.md",
    # The protected-appliance guard is a refusal at the point of action, not a pane; its
    # list is a CLI audit. Marking protected objects in the TUI (a shield on the row) is a
    # deliberate follow-up to take rather than a side effect of shipping the guard.
    "protected": "the guard's list is a CLI audit; a TUI marker is a deliberate follow-up",
    # The keyboard is the TUI's subject. The CLI's keys are its flags, and every capture
    # on every other page already shows them; a second surface here would be a picture
    # borrowed from a page that owns it.
    "keys": "the keyboard is the TUI's subject — the CLI shows its flags everywhere else",
    # `host esxcli` is an open-ended command executor, not a fixed view, so it has no TUI
    # pane by decision — closer to `host ssh` than to a detail section. Adding one would be
    # a fourth kind of pane `design/tui.md` does not describe. The page is CLI only and its
    # captures are real esxcli output.
    "uc-esxcli": "esxcli is a CLI-driven command executor with no TUI pane by decision",
    # 0.3.12 is the esxcli release, and esxcli has no TUI pane by decision — so its
    # highlights are CLI captures of real esxcli output, with no TUI surface to pair them.
    "changelog-0-3-12": "the esxcli release — a CLI-only feature, so CLI-only highlights",
    "changelog-0-3-13": "storage policies on the file listing and the VM page — CLI-only, "
                        "so CLI-only highlights",
    # 0.3.16 is the parallel-export / import / bulk-settings release: exporting a VM,
    # importing one back, and setting advanced settings across a cluster are CLI-driven
    # operations with no TUI pane, so its highlights are CLI captures with none to pair.
    "changelog-0-3-16": "parallel export, import and bulk host settings — CLI-only "
                        "features, so CLI-only highlights",
    "changelog-0-3-19": "cluster vsphere-ha is a CLI-only feature (the live reset table is "
                        "the CLI's), so CLI-only highlights",
    "changelog-0-3-17": "storage-policy CRUD is a CLI-only feature (no policy pane), so"
                        "its highlights are CLI captures with none to pair",
    "changelog-0-3-23": "vm hw set has no TUI pane — nested HV and its dry run are CLI-only, "
                        "so CLI-only highlights",
    # The changelog door mirrors the latest release's highlights, so it carries whatever
    # surfaces that release has — both when the release has both, one when the release is a
    # CLI-only feature like 0.3.12. A door that loses *both* surfaces still fails the bare
    # check below; this only excuses it from owing both.
    "changelog": "the door mirrors the latest release, which may be a CLI-only feature",
}


# A page may show nothing at all only when having nothing to show is the honest answer.
# Three qualify. `main` is what has landed since the last tag, and the morning after a
# release that is nothing. The other two are the doors to a section rather than pages in
# it: `use-cases` and `about` say what is behind them and link to it, and a picture on
# either would be a picture borrowed from a page that owns it.
MAY_BE_PICTURELESS = {
    "changelog-main": "the working tree right after a release has changed no captures yet",
    "use-cases": "a section's door — every page under it carries both surfaces",
    "about": "prose about the tool rather than a picture of it",
    # The Gallery and its two pages are the exception the both-surfaces rule exists around:
    # each gallery page is a wall of one surface's captures on purpose — the pairing is
    # every other page's job — and the door itself is a section index of cards.
    "gallery": "a section's door — its two pages are the walls of captures",
    "gallery-cli": "a wall of CLI captures — one surface is the whole point of the page",
    "gallery-tui": "a wall of TUI captures — one surface is the whole point of the page",
}


def test_the_keys_page_lists_exactly_what_the_app_binds():
    """The shortcuts page is a view of `tools/keymap.py`, never a text somebody wrote.

    The hand-written document this page replaces opened with "checked against the code"
    and was not — a claim of currency with nothing underneath it. Here the claim has a
    test: the committed page must contain the tables as the deriver builds them *today*,
    so a binding change that skips the site build fails by name.

    Holds: design/tui.md §What holds this up
    """
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from site_data import keys_tables

    from tools.keymap import EXCEPTIONS

    committed = (root / "site" / "website" / "keys.html").read_text()
    tables = keys_tables()
    assert tables in committed, (
        "site/website/keys.html no longer shows what the app binds — "
        "run: uv run python tools/build_site.py")

    # And the derivation is not an empty promise: the door to the operations pane and
    # every documented context pair are visibly on the page.
    assert 'id="keys-operations"' in tables
    for key, surface in sorted(EXCEPTIONS):
        assert f"{surface} pane" in tables, f"context pair {key}/{surface} fell off"


def test_every_page_of_the_website_shows_both_surfaces():
    """Asked for: every page should show the CLI and the TUI in context.

    Holds: design/README.md §One inventory, two surfaces

    Thirty-five of seventy pages had no picture at all — the writing had been carried over
    from the old page and the screenshots had not. This holds the rule: a page shows both,
    or it is named above with the reason it cannot.
    """
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from build_site import page_html
    from site_data import PAGES

    bare, single = [], []
    for page in PAGES:
        body = page_html(page)
        has_tui = 'data-surface="tui"' in body or 'class="shots one"' in body
        has_cli = 'data-surface="cli"' in body
        if not (has_tui or has_cli):
            if page.slug not in MAY_BE_PICTURELESS:
                bare.append(page.slug)
        elif not (has_tui and has_cli) and page.slug not in ONE_SURFACE_ONLY:
            single.append(page.slug)

    assert not bare, "these pages show nothing at all: " + ", ".join(bare)
    assert not single, (
        "these pages show one surface and are not in ONE_SURFACE_ONLY: "
        + ", ".join(single))

    # And the exceptions are real pages, so the list cannot rot into a set of names that
    # stopped existing and silently stopped excusing anything.
    slugs = {page.slug for page in PAGES}
    stale = sorted(set(ONE_SURFACE_ONLY) - slugs)
    assert not stale, f"ONE_SURFACE_ONLY names pages that are gone: {stale}"
    stale = sorted(set(MAY_BE_PICTURELESS) - slugs)
    assert not stale, f"MAY_BE_PICTURELESS names pages that are gone: {stale}"


def test_no_captured_command_contradicts_itself():
    """Reported off a screenshot: `zcli-vsphere -e cloud --all-envs find vcsa` — one
    environment named, and then all of them asked for.

    It came from the capture tool, which prefixed the environment it was pointed at onto
    every shot including the ones that say for themselves which vCenters they want. The
    command is inside the picture now, so it has to be a line somebody would type.
    """
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    shots = sorted((root / "site/website/assets/cli").glob("*.svg"))
    assert shots, "no CLI captures to check"

    contradictions = []
    for path in shots:
        svg = path.read_text()
        first = "".join(re.findall(r">([^<>]{1,120})</text>", svg)[:4])
        line = first.replace("&#160;", " ").replace("&#x27;", "'").strip()
        if not line.startswith("$"):
            continue
        if "--all-envs" in line and re.search(r"(^|\s)(-e|--env)(\s|=)", line):
            contradictions.append(f"{path.name}: {line[:80]}")
        # A capture that names an environment twice is the same fault wearing a hat.
        if len(re.findall(r"(^|\s)-e\s", line)) > 1:
            contradictions.append(f"{path.name}: names -e twice — {line[:80]}")

    assert not contradictions, "captured commands that contradict themselves:\n  " + \
        "\n  ".join(contradictions)


def test_the_two_activity_questions_are_asked_the_same_way():
    """`events` was a top-level command and `tasks` was not — it lived under `vm`.

    They are the same question about the same object: what happened to this lately, and
    what is vCenter doing about it. Asking one at the top level and the other inside a
    type's group meant the answer you wanted decided where you typed it.

    Same place, same arguments, same options.
    """
    from tests.commands import leaf_commands

    # Singular now, for consistency with every other command name; the plurals are kept
    # as hidden aliases so a script written yesterday still runs.
    by_path = {" ".join(path): command for path, command in leaf_commands(aliases=True)}
    assert "event" in by_path and "task" in by_path, (
        "one of the pair is missing from the top level: "
        + ", ".join(sorted(name for name in by_path if name in ("event", "task"))))
    # `updates` moved rather than being renamed: it is `env version` now, because what it
    # reports on is this vCenter and its hosts, which is what the `env` group answers for.
    assert "env version" in by_path, "the release listing lost its home"
    # And the old spellings are gone rather than kept as quiet aliases. They lived for a
    # day; nothing outside this repository had run one, and a name that works and is not
    # documented is a name somebody finds and depends on.
    for retired in ("updates", "update", "tasks", "events", "vm tasks", "vm events"):
        assert retired not in by_path, f"{retired} is still reachable"

    def shape(command):
        options = {opt for param in command.params for opt in getattr(param, "opts", [])}
        arguments = [param.name for param in command.params
                     if getattr(param, "param_type_name", "") == "argument"]
        return options, arguments

    # `task` carries filters `event` does not — the history it reads is a hundred rows of
    # the same six verbs, which is what makes filtering worth having — so the shared shape
    # is what `event` asks for, not what `task` adds.
    event_options, event_arguments = shape(by_path["event"])
    task_options, task_arguments = shape(by_path["task"])
    assert event_arguments == task_arguments, "the twins take different arguments"
    assert event_options <= task_options, sorted(event_options - task_options)

    # And the per-type spelling still exists, running the same code rather than a second
    # implementation that agrees with it today.
    assert "vm task" in by_path


def test_a_page_shows_the_command_it_says_it_shows():
    """The picture carries the command on its first line, and the page states one beside
    it. Nothing checked they were the same command.

    They drifted immediately: pointing a page at the new top-level `tasks` while its
    capture still said `vm tasks` was invisible, because the two live in different files.
    """
    import re
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from site_data import PAGES

    shots = root / "site/website/assets/cli"
    wrong = []
    for page in PAGES:
        for case in page.cases:
            if not (case.cli and case.command):
                continue
            svg = (shots / f"{case.cli}.svg").read_text()
            # The export clips each line to its own path, so the first line is the text
            # elements pointing at `line-0` — reading the first N elements instead drags
            # the output in with it.
            first = "".join(re.findall(
                r'clip-path="url\(#[^"]*-line-0\)">([^<>]*)</text>', svg))
            line = first.replace("&#160;", " ").replace("&#x27;", "'").strip()
            if not line.startswith("$"):
                continue

            def shape(text: str) -> list[str]:
                """The command, minus what differs legitimately between a page and a run.

                A capture is a real invocation — it names the environment it ran against
                and the object by its full name — where the page states the shape. What
                has to agree is *which command*: `tasks` and `vm tasks` are two different
                answers to the same question, and pointing a page at one while showing the
                other is the drift this catches.
                """
                tokens = text.replace('"', "'").split()
                out = []
                skip = False
                for token in tokens:
                    if skip:
                        skip = False
                        continue
                    if token in ("$", "zcli-vsphere"):
                        continue
                    if token in ("-e", "--env"):
                        skip = True
                        continue
                    if out == [] and token.endswith(",") or token.endswith("',"):
                        # The second half of a quoted environment list — `-e 'cloud,
                        # timetest'` arrives as two tokens once the line is read back out
                        # of the picture.
                        continue
                    if token.startswith("-"):
                        break
                    out.append(token.split(".")[0].strip("'"))
                return out

            captured, stated = shape(line), shape(case.command)
            if captured[:2] != stated[:2]:
                wrong.append(
                    f"{page.slug}: page says `{' '.join(stated[:3])}` · "
                    f"picture says `{' '.join(captured[:3])}`")
    assert not wrong, "the command a page states is not the one in its picture:\n  " + \
        "\n  ".join(wrong)


def test_no_documented_command_contradicts_itself():
    """The same check as the captures get, on the examples that were typed by hand.

    A picture is taken by running the command; a `<pre>` block on a page is somebody
    writing down what they remember running. Both are read the same way by whoever copies
    the line, so both have to survive the same reading — and it was the hand-written half
    that still carried `zcli-vsphere -e cloud find esxi11 --all-envs`, one environment
    named and then all of them asked for, months after the captured half was fixed.
    """
    import re

    contradictions = []
    for source, line in _documented_commands():
        if "--all-envs" in line and re.search(r"(^|\s)(-e|--env)(\s|=)", line):
            contradictions.append(f"{source}: {line}")
        if len(re.findall(r"(^|\s)-e\s", line)) > 1:
            contradictions.append(f"{source}: names -e twice — {line}")

    assert not contradictions, "documented commands that contradict themselves:\n  " + \
        "\n  ".join(contradictions)


def _capture_lines(svg: str) -> int:
    """How many rows of text a Rich export drew — one clip path per line."""
    import re

    return len(re.findall(r'<clipPath id="[^"]*-line-\d+"', svg))


def test_the_text_capture_and_the_picture_are_of_the_same_command():
    """Each CLI capture exists twice, and the two are for different readers.

    The **picture** is what the README embeds and what `svg_drift.py` compares, so it is
    taken at one fixed width for all of them. The **text** is what the website shows, and
    it is taken at whatever width the command needs — because a CLI has no width of its
    own, and a capture folded at 120 columns shows the reader a property of the capture
    rather than of the tool.

    So they are two runs now, and they may legitimately differ in *height*: the picture
    folds a wide row onto a second line where the text does not. What they may never
    differ in is which command was run, and the text may never be the taller of the two —
    that would mean the text wrapped where the picture did not, which is the fault this
    whole arrangement exists to prevent.
    """
    import re
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    from capture_size import CLI_WIDTH

    root = Path(__file__).resolve().parent.parent
    shots = root / "site/website/assets/cli"
    pairs = [(path, shots / f"{path.stem}.svg") for path in sorted(shots.glob("*.html"))]
    assert pairs, "no text captures to check"

    wrong = []
    for text_path, svg_path in pairs:
        assert svg_path.exists(), f"{text_path.name} has no picture beside it"
        svg = svg_path.read_text()
        import html as html_mod

        # The whole picture, not its first few runs. The two halves are taken at different
        # widths now — the picture at a fixed one for the README, the text at whatever its
        # output needs — so a long invocation is one line in one and two in the other, and
        # the fixed-width one cuts what will not fit. What is compared is that the command
        # is *in* the picture, not where it sits in the markup.
        picture = " ".join(
            html_mod.unescape("".join(re.findall(r">([^<>]+)</text>", svg)))
            .replace("\xa0", " ").split())

        text = text_path.read_text()
        assert text.startswith('<pre class="term">'), \
            f"{text_path.name} is not a fragment the page can drop in"
        # Entities on both sides before comparing: the text half escapes the quotes in
        # `-s 'drs, high-availability'` and the picture does not, which is a difference in
        # how each is written down rather than in what was run.
        import html as html_mod

        first = html_mod.unescape(
            re.sub(r"<[^>]+>", "", text.splitlines()[0])).replace("\xa0", " ").strip()

        # Fifty characters: long enough to name the command and its first argument, short
        # enough to survive the fixed-width picture cutting the end off a long line.
        if " ".join(first.split())[:50] not in picture:
            wrong.append(f"{text_path.stem}: text says `{first[:60]}`, "
                         f"picture says `{picture[:60]}`")
        lines = re.sub(r"<[^>]+>", "", text).rstrip().splitlines()
        rows, drawn = len(lines), _capture_lines(svg)
        if rows > drawn + 1:
            wrong.append(f"{text_path.stem}: {rows} lines of text against {drawn} in the "
                         "picture — the text wrapped where the picture did not")
        if rows < drawn - 1:
            # The picture folded rows the text kept whole, which is expected — but only
            # for a capture whose content is genuinely wider than the fixed width. A
            # narrow command has nothing to fold, and a height difference there means the
            # two halves are of different output.
            widest = max((len(html_mod.unescape(re.sub(r"<[^>]+>", "", line)))
                          for line in lines), default=0)
            if widest <= CLI_WIDTH:
                wrong.append(f"{text_path.stem}: {rows} lines of text against {drawn} in "
                             f"the picture, but nothing in it is wider than {CLI_WIDTH}")

    assert not wrong, "a capture's two halves disagree:\n  " + "\n  ".join(wrong)


def _site_releases():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    from site_data import RELEASES

    return RELEASES


def test_every_released_version_has_a_section_on_the_website():
    """The changelog page is built from `CHANGELOG.md`, so a release cannot be missing —
    but a release with no *highlights* is one nobody wrote the interesting part of.

    That is the failure mode worth a test: the file gets its entry because writing it is
    part of cutting the release, and the page quietly shows a version with nothing to look
    at. Every released version needs at least one thing worth a picture.
    """
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    versions = [match.group(1) for match in
                re.finditer(r"^## \[([0-9][^\]]*)\]", (root / "CHANGELOG.md").read_text(), re.M)]
    assert versions, "the changelog lists no releases"

    shown = {release.version for release in _site_releases()}
    missing = [version for version in versions if version not in shown]
    assert not missing, (
        "released, but nothing on the Changelog page shows what changed: "
        + ", ".join(missing) + " — add a Release to tools/site_data.py")


def test_every_release_highlight_has_its_pictures():
    """A highlight names a TUI snapshot and a CLI capture, and both have to exist.

    Same rule the guide pages live under, applied to the page a reader lands on *first*
    after an upgrade: a release note illustrated with nothing is a paragraph.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    snaps = root / "tests/__snapshots__/test_tui_snapshot"
    shots = root / "site/website/assets/cli"

    gaps = []
    for release in _site_releases():
        assert release.highlights, f"{release.version} has no highlights"
        for case in release.highlights:
            if not case.tui and not case.cli:
                gaps.append(f"{release.version}/{case.slug}: no picture at all")
            if case.tui and not (snaps / f"test_{case.tui}.svg").exists():
                gaps.append(f"{release.version}/{case.slug}: no snapshot {case.tui!r}")
            if case.cli and not (shots / f"{case.cli}.svg").exists():
                gaps.append(f"{release.version}/{case.slug}: no capture {case.cli!r}")

    assert not gaps, "release highlights pointing at pictures that do not exist:\n  " + \
        "\n  ".join(gaps)


def test_the_website_states_the_version_it_was_built_from():
    """One version number, from the package. A site that says 0.2.0 while the tool says
    0.2.1 is worse than one that says nothing: it dates the whole page.
    """
    from pathlib import Path

    from zcli_vsphere import __version__

    root = Path(__file__).resolve().parent.parent
    stylesheet = (root / "site/website/assets/site.css").read_text()
    assert f"content:'v{__version__}'" in stylesheet, (
        f"the site does not carry v{__version__} — rebuild it with tools/build_site.py")

    # In the stylesheet and **nowhere else**, for the reason the search index is one asset:
    # the version used to be written into every page's masthead, so cutting a release
    # rewrote ninety files with a two-line change each and hid the change actually made.
    # Reported three times. The nav's link to that release's changelog page is a different
    # thing — it is a page that did not exist before, and a link to it is content.
    pages = sorted((root / "site/website").glob("*.html"))
    carrying = [page.name for page in pages
                if f"<em>v{__version__}</em>" in page.read_text()]
    assert not carrying, (
        "these pages write the version into their markup instead of reading it from the "
        f"stylesheet: {carrying}")

    # The bundle is one file and carries everything inline, which is the point of it.
    bundle = (root / "site/index.html").read_text()
    assert f"content:'v{__version__}'" in bundle


def test_the_rail_is_one_asset_rather_than_ninety_copies():
    """Same fault as the search index, reported the same number of times.

    The rail is identical on every page — only which entry is *active* differs — so
    writing it into each file meant that adding one changelog page on a release changed
    all ninety of them by a line. It is `assets/nav.js` now, and the browser marks the
    active entry from `<body data-page>`.

    The bundle still carries it inline, and must: a published artifact is one file.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    site = root / "site/website"
    asset = site / "assets/nav.js"

    assert asset.exists(), "no shared rail — rebuild with tools/build_site.py"
    assert asset.read_text().startswith("window.__zcliNav="), asset.read_text()[:60]

    pages = [page for page in sorted(site.glob("*.html"))]
    carrying = [page.name for page in pages if 'class="topic' in page.read_text()]
    assert not carrying, (
        f"these pages still write the rail into their markup: {carrying[:5]}")
    assert all('<body data-page="' in page.read_text() for page in pages), (
        "a page with no slug on its body cannot mark its own rail entry")
    assert 'class="topic' in (root / "site/index.html").read_text(), (
        "the one-file bundle carries its own rail, because it cannot ask for a second file")


def test_the_site_holds_one_copy_of_its_search_index():
    """Reported while reviewing a diff: regenerating the site rewrote all 88 pages.

    The search index is every page's full text, and it was written into every page — so a
    one-sentence edit anywhere changed every file, and the change actually made was
    invisible among them. It is one asset now, linked by each page and loaded before
    `site.js`, which reads it as that file runs.

    The single-file bundle still carries it inline, and must: a published artifact is one
    file and cannot ask for a second.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    site = root / "site/website"
    asset = site / "assets/search-index.js"

    assert asset.exists(), "no shared search index — rebuild with tools/build_site.py"
    assert asset.read_text().startswith("window.__zcliIndex="), asset.read_text()[:60]

    pages = sorted(site.glob("*.html"))
    assert len(pages) > 20, "the site did not build"
    for page in pages:
        text = page.read_text()
        assert "window.__zcliIndex=[" not in text, (
            f"{page.name} carries its own copy of the search index")
        assert 'src="assets/search-index.js"' in text, (
            f"{page.name} would search nothing")
        # Order is the whole contract: `site.js` reads the index as it runs.
        assert (text.index('src="assets/search-index.js"')
                < text.index('src="assets/site.js"')), (
            f"{page.name} loads the index after the code that reads it")

    bundle = (root / "site/index.html").read_text()
    assert "window.__zcliIndex=[" in bundle, "the one-file bundle cannot fetch an asset"
    # The tag, not the name: the changelog page is part of the site and says the name.
    assert 'src="assets/search-index.js"' not in bundle


def test_no_website_capture_can_change_an_estate():
    """The capture tool ran `vm shutdown vcsa -y` against a live vCenter for a screenshot.

    It was in the list because somebody — me — read its expected exit code as proof that it
    refuses. It does not refuse: `vcsa` was the appliance serving that environment, Tools
    was running, and exit 5 was the session dying mid-call. A vCenter stayed off for three
    days and the picture of it was published captioned as a feature.

    So the rule is on the verb and checked here, where it runs on every commit, rather than
    in the tool nobody runs on a schedule.
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    from cli_shots import REFUSALS, SHOTS, STAGED, STAGED_VM, is_read_only

    offenders = [(shot[0], word) for shot in SHOTS
                 for ok, word in [is_read_only(shot[1])] if not ok
                 if shot[0] not in STAGED and shot[0] not in REFUSALS]
    assert not offenders, "captures that can change an estate: " + str(offenders)

    # And the check itself has teeth.
    assert is_read_only(["vm", "shutdown", "vcsa", "-y"]) == (False, "shutdown")
    assert is_read_only(["host", "maintenance", "enter", "esxi11"])[0] is False
    assert is_read_only(["vm", "net", "targets", "vcsa"]) == (True, "")
    # `upgrade` travelled through this list for eight releases because nobody had added
    # the word, so the one capture that changes an estate was passing as an ordinary read.
    assert is_read_only(["vm", "hw", "upgrade", "zbox-04", "-y"]) == (False, "upgrade")

    # A shot may change an estate only where `STAGED` says this tool builds the machine and
    # removes it again — both halves, or a refresh leaves something behind in somebody's
    # lab, and the leftover is what makes the *next* refresh fail.
    # A refusal capture is safe because the tool refuses it, and the exit code is what
    # says so: one that expects success is one that changed something.
    for shot in SHOTS:
        if shot[0] in REFUSALS:
            assert len(shot) > 2 and shot[2] != 0, (
                f"{shot[0]} is listed as a refusal and expects success")

    for name, plan in STAGED.items():
        assert name in {shot[0] for shot in SHOTS}, f"{name} stages a shot that is gone"
        assert plan["make"] and plan["drop"], f"{name} is staged and never cleaned up"
        assert any(STAGED_VM in argv for argv in plan["drop"]), (
            f"{name} does not remove {STAGED_VM}")
        # Whatever it touches has to be the machine it made, never one the lab keeps.
        for argv in plan["make"] + plan["drop"]:
            named = [word for word in argv if not word.startswith("-")]
            assert STAGED_VM in named, f"{name} stages something other than {STAGED_VM}: {argv}"


def test_no_json_row_carries_a_drawing():
    """`--json` is read by a program, and a program cannot use `"evc": "—"`.

    Reported across five commands: an em dash where a value is unset, `"hosts": "3"` for a
    number, `"cpu": "56 GHz"` for a quantity, and block characters where the table draws a
    bar. Every column now declares a machine value beside its display one, and this walks
    the descriptors to keep it that way — a column added without one is caught here rather
    than in somebody's pipeline.
    """
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.objects import TYPES
    from zcli_vsphere.render import json_row

    session = DemoSession()
    drawings = set("█░▁▂▃▄▅▆▇●○✓✗↑—│┤┬─╭╮╰╯")

    naked = [f"{tag}.{column.header}" for tag, spec in TYPES.items()
             for column in spec.columns if not column.raw and column.header != "NAME"]
    assert not naked, f"columns with no machine value: {naked}"

    offenders = []
    for tag, spec in TYPES.items():
        try:
            rows = [json_row(spec, row) for row in session.cached(tag)]
        except Exception:  # noqa: BLE001 - a type the fixture does not carry
            continue
        for row in rows:
            for key, value in row.items():
                if key in ("name", "path", "type", "moref"):
                    continue
                if isinstance(value, str):
                    if set(value) & drawings:
                        offenders.append(f"{tag}.{key} = {value!r}")
                    elif value.isdigit():
                        offenders.append(f"{tag}.{key} = {value!r} (a number as a string)")

    assert not offenders, "display values in --json:\n  " + "\n  ".join(sorted(offenders))


def test_no_info_section_carries_a_drawing():
    """The other half of the same report: `info --json` served the *printed* sections, so
    a program reading `sections.utilisation.cpu` got `"█████░░░  18%  9.8 / 56 GHz"`.

    Every type with sections now builds its payload from the sources the display rows come
    from — the collected properties, the batched reads, the shared helpers — so bytes stay
    bytes, a percentage is a number, an enum is vCenter's own value, and a list of things
    is a list of objects rather than a column drawn with box characters.

    Walks the fixture rather than a live vCenter, which is why the types it covers are the
    ones the fixture has objects for.
    """
    from zcli_vsphere.cli.pages import SECTION_DATA
    from zcli_vsphere.demo import DemoSession

    session = DemoSession()
    drawings = set("█░▁▂▃▄▅▆▇●○✓✗↑—│┤┬─╭╮╰╯▸")

    # Digits that are an identifier rather than a quantity. A VMware Tools version is a
    # build number — vCenter answers `13312`, not `13.3.12` — and the fixture said
    # `12.4.5` until the estate was recorded from a real vCenter, which is how a rule
    # meant to catch display text in JSON came to be aimed at the API's own answer.
    NUMERIC_IDENTIFIERS = {"vm.vmware-tools.version"}

    def offences(where: str, value) -> list[str]:
        if isinstance(value, dict):
            return [problem for key, item in value.items()
                    for problem in offences(f"{where}.{key}", item)]
        if isinstance(value, list):
            return [problem for index, item in enumerate(value)
                    for problem in offences(f"{where}[{index}]", item)]
        if isinstance(value, str):
            if set(value) & drawings:
                return [f"{where} = {value[:60]!r}"]
            if value.isdigit() and where not in NUMERIC_IDENTIFIERS:
                return [f"{where} = {value!r} (a number as a string)"]
        return []

    found: list[str] = []
    checked = 0
    for tag, builder in SECTION_DATA.items():
        for row in session.cached(tag)[:4]:
            try:
                data = builder(session, row)
            except Exception as exc:  # noqa: BLE001 - a fixture gap is not a finding
                found.append(f"{tag}: builder raised {exc!r}")
                continue
            checked += 1
            found += offences(tag, data)

    assert checked, "no type was actually checked"
    assert not found, "display values in `info --json`:\n  " + "\n  ".join(sorted(found)[:20])


def test_a_wide_terminal_does_not_truncate_a_listing():
    """Reported: `Debian GNU/Linux 10…` on a 200-column terminal with half the row empty.

    A column declares a width chosen for a narrow terminal and everything longer than it
    was cut — on a *listing*, where the cut falls on exactly the values that tell one row
    from another. A column that needs more than it declared now takes it out of whatever
    the terminal has spare.

    And the other direction, which the first version of this caused: a fitted column sized
    to a 40-character VM name left `PWR` rendering as `● …` on a narrow terminal. The
    elastic column gives the space back rather than every fixed column losing a cell.
    """
    from zcli_vsphere import render
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.objects import TYPES

    session = DemoSession()
    spec = TYPES["vm"]
    rows = session.cached("vm")
    guest = next(column for column in spec.columns if column.header == "GUEST")
    longest = max(len(str(guest.get(row))) for row in rows)
    assert longest > guest.width, "the fixture no longer has a guest name worth widening"

    def widths(columns: int) -> dict:
        render._console = None
        import os

        os.environ["COLUMNS"] = str(columns)
        try:
            render.console()
            return render._text_widths(spec, rows, moref=False, tags=False, long=False,
                                       envs=False)
        finally:
            os.environ.pop("COLUMNS", None)
            render._console = None

    wide = widths(200)
    assert wide["GUEST"] >= longest, (
        f"a 200-column terminal still cuts the guest name to {wide['GUEST']}")

    narrow = widths(90)
    assert narrow["GUEST"] <= wide["GUEST"], "a narrow terminal grew a column"
    fitted = next(column for column in spec.columns if column.fit)
    assert narrow[fitted.header] >= fitted.width, "the elastic column shrank past its floor"
    total = sum(narrow.values()) + 2 * len(spec.columns)
    assert total <= 90 + 4, f"the row is {total} cells on a 90-column terminal"


def test_the_single_type_listings_name_their_type_once():
    """Asked for after the index tree: the same icons wherever the command line names a
    type — and `vm list` was the one place a type is named without one.

    Once per listing rather than once per row: every row of a `vm list` is a VM, so a
    column of markers would be fifteen copies of one glyph. The mixed listings — `ls`,
    `find`, `related` — mark each row instead, because there each row is a different
    thing, and that is checked where those commands are driven.
    """
    import inspect

    from zcli_vsphere import render

    assert "marker(spec.tag)" in inspect.getsource(render.print_list), \
        "a list view stopped naming its own type"


def test_no_marker_ever_reaches_a_machine_payload():
    """The other half, and the rule the drawings were removed for: a glyph is for a person
    looking at a terminal, and `--json` is not that."""
    import inspect

    from zcli_vsphere import objects, render

    payload = inspect.getsource(render.json_row) + inspect.getsource(render.print_json)
    assert "marker" not in payload and "icon" not in payload, payload[:200]

    # And the markers themselves are display objects, not values: every one is a `Text`.
    from rich.text import Text

    for tag in objects.TYPES:
        assert isinstance(objects.type_marker(tag, True), Text)
        assert isinstance(objects.type_marker(tag, False), Text)


def test_the_resources_section_says_what_a_vm_has_not_what_it_is_using():
    """Reported: `vm info -s 'utilisation, resources'` drew usage bars twice — once in
    UTILISATION from live counters, and again in RESOURCES two sections below.

    Worse, the second telling was the rougher one: it measured CPU against a nominal
    2 GHz per vCPU rather than the host's real clock, so the same VM was 5% in one section
    and 7% in the other. Two numbers for one thing, and neither wrong enough to be
    obviously wrong.

    RESOURCES is the shape of the machine — vCPU, cores per socket, memory, hot-add — and
    both surfaces now say exactly that. One builder says it, so this reads the source of
    the section rather than of each surface's copy — and then checks the drawn page, which
    is the assertion the source one cannot make.
    """
    import inspect
    import sys

    from tests.pilot import page_text
    from zcli_vsphere import pageview

    source = inspect.getsource(pageview.vm_blocks)
    section = source[source.index('("RESOURCES"'):source.index('("NETWORK"')]
    assert "theme.bar" not in section and "bar_pct" not in section, section
    for field in ("core/socket", "hot-add"):
        assert field in section, field

    sys.path.insert(0, "tests")
    drawn = page_text("vm")
    resources = drawn[drawn.index("RESOURCES"):drawn.index("STORAGE")]
    assert "█" not in resources and "░" not in resources, resources
    for field in ("core/socket", "hot-add"):
        assert field in resources, field


def test_a_capture_opened_on_its_own_can_draw_itself():
    """The `open` link hands somebody a file. It has to work as a file.

    Inline in a page a capture borrows the font and the colour variables from the page.
    Opened from disk it has neither, and Textual's export asks for Fira Code from a CDN —
    which needs the network, and is not the patched font even when it arrives. Every icon
    the TUI draws is a private-use codepoint that only a Nerd Font carries, so a VM in the
    explorer rendered as an empty box. Reported from a browser, on the link this repository
    added.
    """
    import base64
    import re
    from pathlib import Path

    captures = sorted((Path(__file__).resolve().parent.parent
                       / "site/website/assets/tui").glob("*.svg"))
    assert captures, "no standalone captures to check"

    for svg_path in captures:
        svg = svg_path.read_text()
        assert "cdnjs" not in svg, (
            f"{svg_path.name} fetches its font from a CDN, so it cannot draw itself offline")

        icons = {c for text in re.findall(r"<text[^>]*>([^<]*)</text>", svg)
                 for c in text if ord(c) >= 0xE000}
        if not icons:
            continue
        found = re.search(r"base64,([A-Za-z0-9+/=]+)\)", svg)
        assert found, f"{svg_path.name} draws icons and embeds no font to draw them with"
        assert len(base64.b64decode(found.group(1))) > 1000, (
            f"{svg_path.name} embeds something too small to be a font")


def test_every_command_appears_on_its_chapter_page():
    """A feature nobody can find is a feature nobody has — per command, not per group.

    The group test below says every *group* has a home; this says every leaf inside one
    is actually written on that home page. It was already true when the guard arrived —
    the documented-commands sweep forced it — and the guard is what keeps the next
    command from being the first exception.

    Holds: design/README.md §Adding something
    """
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from site_data import CHAPTERS

    from tests.commands import leaf_commands

    chapter_for = {group: slug for slug, _ucs, groups in CHAPTERS for group in groups}
    pages = {slug: (root / "site" / "website" / f"{slug}.html").read_text()
             for slug, _ucs, _groups in CHAPTERS}

    missing = []
    for path, _cmd in leaf_commands():
        slug = chapter_for.get(path[0])
        if slug is None:
            missing.append(f"{' '.join(path)} (group `{path[0]}` has no chapter)")
        elif " ".join(path) not in pages[slug]:
            missing.append(f"{' '.join(path)} (not on {slug}.html)")

    assert not missing, (
        "commands with no written home:\n  " + "\n  ".join(missing)
        + "\n— a feature is not finished until its page says so "
          "(design/README.md §Adding something)")


def test_every_command_group_is_documented_on_exactly_one_reference_page():
    """The reference is one page per part of the command tree, and the table saying which
    is written by hand.

    So the two ways it goes wrong are both worth failing on: a new top-level group — `folder`
    was one this week — documented nowhere, and a group claimed by two pages, which makes
    the same commands appear twice under different headings and the search index ambiguous
    about which page owns them.
    """
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from command_ref import top_level_names
    from site_data import CHAPTERS

    claimed: dict[str, list[str]] = {}
    for page, _anchors, namespaces in CHAPTERS:
        for name in namespaces:
            claimed.setdefault(name, []).append(page)

    available = set(top_level_names())
    missing = sorted(available - set(claimed))
    assert not missing, (
        "these command groups are on no reference page — add them to CHAPTERS in "
        f"tools/site_data.py: {missing}")

    twice = {name: pages for name, pages in claimed.items() if len(pages) > 1}
    assert not twice, f"these are claimed by more than one page: {twice}"

    unknown = sorted(set(claimed) - available)
    assert not unknown, f"these are documented and no longer exist: {unknown}"


def test_every_command_says_what_it_does():
    """A command with no help is a blank line in `--help` and a blank line on the website.

    Nine of them arrived at once — every `list`, all built by one factory that had nothing
    type-specific to say and therefore said nothing. The reference page is generated from
    these strings, so a missing one is now visible rather than merely unhelpful.
    """
    from tests.commands import leaf_commands

    silent = [" ".join(path) for path, command in leaf_commands()
              if not (getattr(command, "help", "") or "").strip()]
    assert not silent, f"these commands have no help text: {silent}"


def test_no_page_links_to_a_page_the_site_does_not_have():
    """Renaming the reference pages left three gallery tiles pointing at `find.html`,
    `history.html` and `lifecycle.html` — pages the build had just pruned.

    The rail and the section indexes are generated from `PAGES`, so they cannot go stale;
    the links written by hand in prose and in the gallery can, and did.
    """
    import re
    from pathlib import Path

    site = Path(__file__).resolve().parent.parent / "site" / "website"
    if not site.exists():                       # a checkout that has not built the site
        return
    have = {path.name for path in site.glob("*.html")}
    link = re.compile(r'href="([a-z0-9-]+\.html)(?:#[^"]*)?"')

    broken = []
    for page in sorted(site.glob("*.html")):
        for target in set(link.findall(page.read_text())):
            if target not in have:
                broken.append(f"{page.name} → {target}")
    assert not broken, "these links point at pages that do not exist: " + repr(sorted(broken))


def test_every_relative_link_on_the_website_resolves():
    """The page check above looks at `*.html` only, and two kinds of link got past it:
    the release pages' `open` on a highlight's TUI capture, which was never copied beside
    them (sixteen of them), and `design/tui.md` / `design/cli.md` from `CHANGELOG.md`,
    which resolve in the repository and not in `site/website/`. Served from Pages, every
    one of them was a 404. Anything relative has to be a file the site carries. A link to
    the site by its own address is the third kind: two pointed under `website/`, where
    the site lived while Pages served `docs/`, and the address changes with the host.

    `src` counts as much as `href`, and *inside* the site is the test, not *exists*: the
    ISO page's console picture was `../img/…`, which exists in the repository, beside
    `site/website/`, and is not in what Pages serves.
    """
    import re
    from pathlib import Path

    site = Path(__file__).resolve().parent.parent / "site" / "website"
    if not site.exists():                       # a checkout that has not built the site
        return
    absolute = re.compile(r"[a-z][a-z0-9+.-]*:|#|/")

    own = re.compile(r"https?://(?:zcli-vsphere\.tsugliani\.fr|"       # the site itself
                     r"tsugliani\.github\.io/zcli-vsphere)/")

    broken = set()
    for page in sorted(site.glob("*.html")):
        for target in set(re.findall(r'(?:href|src)="([^"]+)"', page.read_text())):
            path = target.split("#", 1)[0].split("?", 1)[0]
            if own.match(target):               # its own address, which moves with the host
                broken.add(f"{page.name} → {target}")
                continue
            if absolute.match(target) or not path:
                continue
            resolved = (site / path).resolve()
            if not resolved.is_relative_to(site) or not resolved.exists():
                broken.add(f"{page.name} → {target}")
    assert not broken, "these links resolve to nothing: " + repr(sorted(broken))


def test_the_design_guide_page_numbers_every_rule_once():
    """`design/` is four files and near two thousand lines — the right shape to read beside
    the code, the wrong one to *point at*. The generated page gives every rule an identifier
    so a change can be proposed as `C-14` rather than "the bit about widths".

    Generated rather than written, for the reason everything else here is: a design guide
    that has to be edited twice is one that disagrees with itself by the next release.
    """
    import re
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from design_guide import SOURCES, build, convert

    page = build()
    # Not `\bid=`: `data-id="C-14"` on the copy chip ends in the same three characters,
    # and counting both made every rule look like a duplicate of itself.
    ids = re.findall(r'(?<![-\w])id="([GCTK]-\d+)"', page)

    assert len(ids) == len(set(ids)), "two rules share an identifier"
    assert len(ids) > 200, f"only {len(ids)} rules numbered — is the parser working?"

    # Every file contributes, and each is numbered from one under its own prefix. The
    # floor is a parser check, not a quota.
    floors: dict[str, int] = {}
    for prefix, _title, filename, _blurb in SOURCES:
        doc = convert((root / "design" / filename).read_text(), prefix)
        assert doc.count > floors.get(filename, 20), f"{filename} produced {doc.count} rules"
        assert f'id="{prefix}-01"' in page

    # A rule is a bullet or a paragraph that opens in bold. The prose between them explains
    # *why*, and numbering that as well would make the numbers worth less.
    assert '<p class="rule"' in page and '<li class="rule"' in page
    assert re.search(r'<p>(?!<strong>)', page), "explanatory prose is not numbered"

    # And nothing of the markdown survived into the page.
    body = re.sub(r"<[^>]+>", "", page)
    assert "**" not in body and "```" not in body
    for name in ("zcli_table", "zcli_prompt", "zcli_modal", "theme.ENV"):
        assert name in body, f"{name} is missing from the guide"


def test_the_design_guide_shows_the_palette_and_the_captures():
    """The half a markdown file cannot carry: a role called `PEACH` means nothing until it
    is beside `ORANGE`, on the ground each is drawn on, in both themes at once."""
    import re
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from design_guide import PALETTE_ORDER, SAMPLES, build

    page = build()
    from zcli_vsphere.theme import _DARK, _LIGHT

    # Every role of both palettes, in the colour it actually is.
    for role in PALETTE_ORDER:
        assert f'>{role}<' in page, f"{role} has no swatch"
        assert _DARK[role] in page and _LIGHT[role] in page

    # The semantic roles, with what they resolve to on each ground.
    for role in ("ENV", "MOREF", "FREE_SPACE", "PROTOCOL"):
        assert f"theme.{role}" in page

    # And the captures, inlined — the same files the website shows, not mock-ups.
    assert page.count('<svg class="rich-terminal"') == len(SAMPLES)
    # Textual's exports name their ids the same in every file, so two on one page would
    # fight over them and the second would be drawn in the first's colours.
    assert '"terminal-line-0"' not in page, "an export was embedded without namespacing"
    # Rich's own exports already carry a per-file hash, Textual's do not; both end up
    # under a per-embed prefix, and what matters is that no two of them are the same.
    clips = set(re.findall(r'id="([a-z0-9-]+)-clip-terminal"', page))
    assert len(clips) == len(SAMPLES), clips
    # A CDN font is a request this page cannot make and does not need.
    assert "@font-face" not in page


def test_no_current_source_claims_snapshots_cannot_be_written():
    """`create`, `rm` and `revert` ship — but the doc copy that predated them said they did
    not exist, scattered across generated sources in varied phrasing, and a keyword sweep
    missed subsets of it twice. This locks the exact false claims that actually recurred
    from returning to the *current-state* sources. It is not every possible phrasing — it
    is the regression guard the two misses earned. CHANGELOG.md and the generated
    changelog-* pages are excluded on purpose: "there is no create, no revert, no delete"
    was true at the release that first shipped the read-only view, and history stays honest.
    """
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sources = [
        root / "AGENTS.md", root / "README.md", root / "SKILL.md",
        root / "zcli_vsphere" / "pageview.py",
        root / "tools" / "site_data.py", root / "tools" / "spec_content.py",
        root / "tools" / "book_data.py", root / "tools" / "agent_skill.py",
    ]
    banned = (
        "there is no revert",
        "no create, no revert",
        "no create, revert or delete",
        "snapshots are read-only",
        "snapshot commands are read-only",
    )
    offences = []
    for path in sources:
        if not path.exists():
            continue
        low = path.read_text().lower()
        offences += [f"{path.name}: {phrase!r}" for phrase in banned if phrase in low]
    assert not offences, (
        "a current-state source claims snapshots cannot be created/reverted/deleted, but "
        f"those commands ship: {offences}. Update the copy, not this list.")


# ── confirmations: one sentence per operation, on both surfaces ──────────────
#
# design/tui.md §zcli_confirm and design/cli.md §zcli_prompt both say the same words on both
# surfaces. The sentence lives in the library — `ops.CONSEQUENCE`, `vapps.CONSEQUENCE`,
# `mounts.REMOVE_CONSEQUENCE`, the three in `importer`, `config.FORGET_ENV_CONSEQUENCE`,
# `xvmotion.consequence` — and this maps each TUI action or pane that confirms to the
# constant it must carry and the CLI command that must read the same one.

# (tag, action label) -> (module, attribute or key) the action's `confirm` must equal.
CONFIRMS_WITH = {
    ("vm", "power on"): ("ops", "CONSEQUENCE", "power on"),
    ("vm", "shutdown guest"): ("ops", "CONSEQUENCE", "shutdown"),
    ("vm", "restart guest"): ("ops", "CONSEQUENCE", "restart"),
    ("vm", "power off"): ("ops", "CONSEQUENCE", "power off"),
    ("vm", "reset"): ("ops", "CONSEQUENCE", "reset"),
    ("vm", "upgrade hardware"): ("ops", "CONSEQUENCE", "hardware upgrade"),
    ("h", "enter maintenance"): ("ops", "CONSEQUENCE", "maintenance"),
    ("va", "power on"): ("vapps", "CONSEQUENCE", "power on"),
    ("va", "shutdown"): ("vapps", "CONSEQUENCE", "shutdown"),
    ("va", "power off"): ("vapps", "CONSEQUENCE", "power off"),
    ("va", "suspend"): ("vapps", "CONSEQUENCE", "suspend"),
    ("tpl", "delete template"): ("importer", "DESTROY_TEMPLATE_CONSEQUENCE", None),
}

# CLI command -> the text its body must contain to be reading the shared sentence.
CLI_READS = {
    "vm on": "ops.CONSEQUENCE[verb]",
    "vm shutdown": "ops.CONSEQUENCE[verb]",
    "vm restart": "ops.CONSEQUENCE[verb]",
    "vm off": "ops.CONSEQUENCE[verb]",
    "vm reset": "ops.CONSEQUENCE[verb]",
    "vm hw upgrade": "ops.CONSEQUENCE['hardware upgrade']",
    "host maintenance enter": "ops.CONSEQUENCE['maintenance']",
    "vapp on": "vapps.CONSEQUENCE[verb]",
    "vapp shutdown": "vapps.CONSEQUENCE[verb]",
    "vapp off": "vapps.CONSEQUENCE[verb]",
    "vapp suspend": "vapps.CONSEQUENCE[verb]",
    "vapp restart": "vapps.CONSEQUENCE[verb]",
    "datastore rm": "mounts.REMOVE_CONSEQUENCE",
    "template unsync": "importer.DESTROY_TEMPLATE_CONSEQUENCE",
    "template rm": "importer.FORGET_CONSEQUENCE",
    "env rm": "config.FORGET_ENV_CONSEQUENCE",
    "vm xvmotion": "xvmotion.consequence(",
}

# Panes that confirm outside the action table, and the shared sentence each must read —
# and the one CLI module whose prompt sits in a helper rather than the command body.
PANE_READS = {
    "zcli_vsphere/cli/sync_cmds.py": "importer.REPLACE_CONSEQUENCE",
    "zcli_vsphere/tui/mount.py": "mounts.REMOVE_CONSEQUENCE",
    "zcli_vsphere/tui/templates.py": "importer.DESTROY_TEMPLATE_CONSEQUENCE",
    "zcli_vsphere/tui/envs.py": "config.FORGET_ENV_CONSEQUENCE",
    "zcli_vsphere/tui/xvmotion.py": "xvmotion.consequence(",
}


def _cli_sources() -> dict[str, str]:
    import inspect

    out = {}

    def walk(cmd, path=()):
        subs = getattr(cmd, "commands", None)
        if subs:
            for name, sub in subs.items():
                if getattr(sub, "hidden", False) and getattr(sub, "commands", None):
                    continue
                walk(sub, (*path, name))
            return
        if getattr(cmd, "hidden", False):
            return
        callback = getattr(cmd, "callback", None)
        function = getattr(callback, "__wrapped__", callback)
        if function is not None:
            out[" ".join(path)] = inspect.getsource(function)

    walk(typer.main.get_command(cli_app))
    return out


def test_every_confirmation_says_the_same_thing_on_both_surfaces():
    """The TUI's actions and the CLI's prompts each had their own sentence for a release —
    `pulls the cord — …` against `pulls the cord, …`, three wordings for one template
    destroy, a maintenance consequence the CLI never said at all. The sentence lives in the
    library now, and both surfaces are read for it here."""
    from pathlib import Path

    from zcli_vsphere import importer, ops, vapps
    from zcli_vsphere.tui import actions as table

    modules = {"ops": ops, "vapps": vapps, "importer": importer}
    labels = {(tag, a.label): a for tag, actions in table.ACTIONS.items() for a in actions}
    problems = []
    for (tag, label), (module, attribute, key) in CONFIRMS_WITH.items():
        action = labels.get((tag, label))
        if action is None:
            problems.append(f"no TUI action {tag}:{label}")
            continue
        wanted = getattr(modules[module], attribute)
        wanted = wanted[key] if key is not None else wanted
        if action.confirm != wanted:
            problems.append(f"{tag}:{label} confirms with {action.confirm!r}, "
                            f"not {module}.{attribute}{'[' + key + ']' if key else ''}")
    # Every action that confirms is in the map, so a new one cannot grow its own words.
    unmapped = sorted(f"{tag}:{a.label}" for (tag, _l), a in labels.items()
                      if a.confirm and (tag, a.label) not in CONFIRMS_WITH
                      and a.label != "destroy")   # `destroy` is the one both design docs spell out
    if unmapped:
        problems.append(f"actions confirming with words of their own: {unmapped}")

    sources = _cli_sources()
    for command, needle in CLI_READS.items():
        body = sources.get(command)
        if body is None:
            problems.append(f"no CLI command `{command}`")
        elif needle not in body:
            problems.append(f"`{command}` does not read {needle}")
    root = Path(__file__).resolve().parents[1]
    for pane, needle in PANE_READS.items():
        if needle not in (root / pane).read_text():
            problems.append(f"{pane} does not read {needle}")
    assert not problems, "\n".join(problems)


def test_no_command_offers_a_second_way_past_its_confirmation():
    """`-y` is the only thing that skips a confirmation (design/cli.md §zcli_prompt): two
    ways to authorise a destroy is one too many. `--confirm NAME` was the second, on five
    commands, and it is gone."""
    offending = []

    def walk(cmd, path=()):
        subs = getattr(cmd, "commands", None)
        if subs:
            for name, sub in subs.items():
                walk(sub, (*path, name))
            return
        for param in getattr(cmd, "params", ()):
            opts = set(getattr(param, "opts", ()) or ())
            if opts & {"--confirm", "--force-yes", "--no-confirm", "--assume-yes"}:
                offending.append(f"{' '.join(path)}: {sorted(opts)}")

    walk(typer.main.get_command(cli_app))
    assert not offending, offending


def test_every_build_book_entry_has_its_own_number():
    """The gallery writes `id="issue-<n>"` and the prose says *see issue 243*: a number used
    twice is an anchor that lands on the wrong entry. Twelve did, five of them from the
    design audit, which numbered its entries from where the file's last block stopped
    rather than from the highest number in the book."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    from book_data import ISSUES

    numbers = [issue["n"] for issue in ISSUES]
    repeated = sorted({n for n in numbers if numbers.count(n) > 1})
    assert not repeated, f"build book numbers used twice: {repeated}"


def test_every_picture_is_a_terminal_between_120_and_160_columns():
    """Asked for: "the SVG terminal window should always be 120–160 width irrelevant to the
    content — a 60-character output sits in a 120 window and keeps that zoom even if it
    feels a bit empty; a large command like host vmknics should hold into 160." The export
    draws the whole terminal rather than the content's width, the capture tool keeps the
    terminal between its floor and its bound, and the page never rescales a picture — it
    did for a day, and a shrunken window was the wrong trade.

    Holds: design/README.md §Screencasts
    """
    import re
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from capture_size import TUI
    from cli_shots import MAX_WIDTH
    from shots import CLI_SHOTS, NARROWEST, SNAPS, WIDEST, columns_of

    assert (NARROWEST, WIDEST) == (TUI[0], MAX_WIDTH) == (120, 160)

    # The geometry is read off a real 120-column snapshot, not trusted.
    reference = next(SNAPS.glob("test_every_pane_has_a_picture[*.svg")).read_text()
    assert columns_of(reference) == TUI[0]

    outside = [f"{path.name}: {columns_of(path.read_text())} columns"
               for path in sorted(CLI_SHOTS.glob("*.svg"))
               if not NARROWEST <= columns_of(path.read_text()) <= WIDEST]
    assert not outside, "captures outside the 120–160 window:\n  " + "\n  ".join(outside)

    # And the page draws every picture as it is: no inline width on any inlined terminal.
    rescaled = [page.name for page in sorted((root / "site/website").glob("*.html"))
                if re.search(r'<svg\b[^>]*style="width:', page.read_text())]
    assert not rescaled, f"pages that rescale a picture: {rescaled}"


def test_a_bar_in_a_capture_is_painted_the_way_a_terminal_paints_it():
    """`░` and `█` become rectangles in their run's own class, not glyphs from the font.

    The font draws `░` as a grid of dots and leaves a hairline between two `█`, so every
    usage bar on the website came out stippled while the screencast beside it — whose
    player paints those cells itself, `░` as a quarter-alpha fill — was solid.
    """
    import io
    import re

    from rich.console import Console

    from zcli_vsphere.block_cells import paint

    out = Console(record=True, width=40, file=io.StringIO(), color_system="truecolor")
    out.print("[#9abe73]███░░░░[/]  24%")
    svg = out.export_svg(title="")
    painted = paint(svg)

    drawn = "".join(re.findall(r"<text\b[^>]*>([^<]*)</text>", painted))
    assert not re.search("[█░]", drawn), "a block character is still left to the font"
    assert "24%" in drawn, "the text beside the bar went with it"
    rects = re.findall(r'<rect class="([^"]+)" x="([\d.]+)" y="[\d.]+" width="([\d.]+)"'
                       r' height="[\d.]+"(?: fill-opacity="([\d.]+)")?', painted)
    # One per run, never one per cell: translucent cells side by side show their seams.
    assert [(width, opacity) for _cls, _x, width, opacity in rects] == [
        ("36.6", ""), ("48.8", "0.25")]
    # The run's class, so the site's theme switch recolours the bar with its text.
    text_class = re.search(r'<text class="([^"]+)"[^>]*>[^<]*█', svg).group(1)
    assert {cls for cls, *_ in rects} == {text_class}
    assert float(rects[1][1]) == float(rects[0][1]) + 36.6
    assert paint(painted) == painted, "painting twice changed the picture"


def test_no_picture_on_the_website_leaves_a_bar_to_the_font():
    """Every picture a reader can reach is painted: inlined in a page — the frozen release
    pages included — opened as a TUI file, the CLI captures themselves, the README's copies
    and the design guide. Only the snapshot suite keeps its glyphs, because it is compared
    with what Textual renders and nobody reads it directly."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    site = root / "site" / "website"
    files = [*site.glob("*.html"), *(site / "assets" / "tui").glob("*.svg"),
             *(site / "assets" / "cli").glob("*.svg"), *(root / "site" / "img").glob("*.svg"),
             root / "site" / "design.html"]
    glyph = re.compile(r"<text\b[^>]*>[^<]*[█░▏▎▍▌▋▊▉▁▂▃▄▅▆▇▀▐▒▓]")
    stippled = sorted(str(path.relative_to(root)) for path in files
                      if glyph.search(path.read_text()))
    assert not stippled, (
        f"{len(stippled)} file(s) draw a bar with the font's glyphs — rebuild: "
        f"uv run python tools/build_site.py && uv run python tools/readme_shots.py && "
        f"uv run python tools/design_guide.py; a CLI capture is painted by `--svg` itself\n"
        + "\n".join(stippled[:10]))


def test_no_capture_shown_as_text_leaves_a_bar_to_the_font():
    """The text beside a picture — the `<pre class="term">` a page offers for copying — is
    painted as the picture is. It was not, at first: the gallery pages showed SVGs and were
    clean, while every chapter page that shows the text, `datastore list` on "Finding
    things" among them, still drew its bars as the font's dotted `░` and seamed `█`.

    The characters stay, so copying still gives `███░░░`; each run is wrapped in a span the
    stylesheet paints, and every page — the frozen release pages and the one-file bundle
    included — must have the rules for it."""
    import re
    from pathlib import Path

    from zcli_vsphere.block_cells import SHAPES, paint_text, text_css

    sample = ('<pre class="term"><span style="color: #61bc8d">█░░ 1%</span>▌</pre>'
              '<p>prose about ░ stays</p>')
    painted = paint_text(sample)
    assert re.sub(r"<[^>]+>", "", painted) == re.sub(r"<[^>]+>", "", sample), \
        "painting changed the text a reader copies"
    assert '<span class="bk b2588">█</span><span class="bk b2591">░░</span>' in painted
    assert '<span class="bk b258c">▌</span>' in painted
    assert "<p>prose about ░ stays</p>" in painted
    assert paint_text(painted) == painted, "painting twice wrapped a run twice"
    rules = text_css()
    assert all(f".b{ord(glyph):x}{{" in rules for glyph in SHAPES), "a shape has no rule"

    root = Path(__file__).resolve().parent.parent
    site = root / "site" / "website"
    wrapped = re.compile(r'<span class="bk b[0-9a-f]+">[^<]*</span>')
    glyph = re.compile("[" + "".join(SHAPES) + "]")
    stippled = []
    for path in [*site.glob("*.html"), root / "site" / "index.html"]:
        for block in re.findall(r'<pre class="term".*?</pre>', path.read_text(), re.S):
            if glyph.search(re.sub(r"<[^>]+>", "", wrapped.sub("", block))):
                stippled.append(str(path.relative_to(root)))
                break
    assert not stippled, (
        f"{len(stippled)} page(s) leave a bar in a text capture to the font — rebuild: "
        "uv run python tools/build_site.py\n" + "\n".join(sorted(stippled)[:10]))
    css = (site / "assets" / "site.css").read_text()
    assert rules in css, "site.css lacks the rules that paint a text capture's bars"
    assert rules in (root / "site" / "index.html").read_text(), \
        "the one-file bundle lacks the rules that paint a text capture's bars"


def test_every_picture_opened_on_its_own_can_draw_its_icons():
    """An SVG that draws an icon carries a font that has it.

    The icons are Nerd Font codepoints — private use, so no ordinary font has a fallback for
    them and a missing one is a box. The website's pages carry the font, so the pictures in
    them looked right; the same pictures opened on their own — a CLI capture from its URL,
    a README picture on GitHub or PyPI — drew boxes for every one.
    """
    import base64
    import html
    import io
    import re
    from pathlib import Path

    from fontTools.ttLib import TTFont

    root = Path(__file__).resolve().parent.parent
    site = root / "site" / "website"
    files = [*(site / "assets" / "cli").glob("*.svg"), *(site / "assets" / "tui").glob("*.svg"),
             *(root / "site" / "img").glob("*.svg")]
    face = re.compile(r"src:url\(data:font/woff2;base64,([A-Za-z0-9+/=]+)\)")
    covers: dict[str, set[int]] = {}
    boxes = []
    for path in files:
        svg = path.read_text()
        drawn = {ord(ch) for run in re.findall(r"<text\b[^>]*>([^<]*)</text>", svg)
                 for ch in html.unescape(run)}
        icons = {cp for cp in drawn if 0xE000 <= cp <= 0xF8FF or cp >= 0xF0000}
        if not icons:
            continue
        found = face.search(svg)
        if found and found.group(1) not in covers:
            font = TTFont(io.BytesIO(base64.b64decode(found.group(1))))
            covers[found.group(1)] = set(font.getBestCmap())
        missing = icons - (covers[found.group(1)] if found else set())
        if missing:
            boxes.append(f"{path.relative_to(root)}: "
                         + " ".join(f"U+{cp:04X}" for cp in sorted(missing)))
    assert not boxes, "pictures that draw an icon with no font for it:\n" + "\n".join(boxes)


def test_no_page_carries_a_copy_of_the_font_per_picture():
    """A CLI capture carries the icon font for when it is opened alone. A page already has
    it from its stylesheet, so a capture inlined into a page leaves its copy behind — the
    CLI gallery inlines about a hundred, and that is a megabyte of the same nine kilobytes."""
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    heavy = sorted(path.name for path in (root / "site" / "website").glob("*.html")
                   if "data:font/woff2" in path.read_text())
    assert not heavy, f"pages that inline the font with a picture: {heavy}"
