"""Surface parity: no capability may exist on one surface only.

The whole design rests on the CLI and the TUI reading the same descriptors, so this is
enforced by CI rather than by good intentions.
"""

from __future__ import annotations

import pytest
import typer.main

from zcli_vsphere.cli import app as cli_app
from zcli_vsphere.objects import PALETTE_ORDER, TYPES
from zcli_vsphere.tui.app import VIEWS

pytestmark = pytest.mark.unit


def _command_names(app) -> set[str]:
    """Every ``group verb`` pair the CLI exposes."""
    click_app = typer.main.get_command(app)
    names: set[str] = set()
    for group_name, group in getattr(click_app, "commands", {}).items():
        subcommands = getattr(group, "commands", None)
        if subcommands:
            names.update(f"{group_name} {verb}" for verb in subcommands)
        else:
            names.add(group_name)
    return names


# Types reachable through a dedicated screen rather than a numbered list view. The template
# catalog is local configuration, not vSphere rows, so it gets its own manager on Ctrl+T
# beside the connection manager on Ctrl+E.
DEDICATED_SCREENS = {"tpl": "ctrl+t"}

# One numbered view can serve several types. Hosts and clusters share a two-level tree,
# because a host is only meaningful inside its cluster.
COMPOSITE_VIEWS = {"hc": ("h", "cl")}


def test_every_listable_type_is_reachable_in_the_tui():
    """A type with a `list` command must be reachable in the TUI — by a number key, or by
    a dedicated screen with its own binding."""
    from zcli_vsphere.tui.app import ZcliApp

    cli = _command_names(cli_app)
    # Hosts and clusters share the merged two-level tree on 3.
    listable = {"vm", "h", "cl", "pg", "ds", "va", "tpl"}
    group_for = {"vm": "vm", "h": "host", "cl": "cluster", "pg": "net", "ds": "ds",
                 "va": "vapp", "tpl": "template"}
    app_keys = {b.key for b in ZcliApp.BINDINGS}

    served_by_composite = {t for tags in COMPOSITE_VIEWS.values() for t in tags}

    for tag in listable:
        assert f"{group_for[tag]} list" in cli, f"{tag} has no CLI list command"
        if tag in DEDICATED_SCREENS:
            key = DEDICATED_SCREENS[tag]
            assert key in app_keys, f"{tag} claims a dedicated screen on {key}, which is unbound"
        elif tag in served_by_composite:
            view = next(v for v, tags in COMPOSITE_VIEWS.items() if tag in tags)
            assert view in VIEWS, f"{tag} is served by {view}, which is not a numbered view"
        else:
            assert tag in VIEWS, f"{tag} is listable in the CLI but has no TUI view"

    for view in VIEWS:
        assert view in TYPES or view in COMPOSITE_VIEWS, (
            f"TUI view {view} is neither an object type nor a declared composite"
        )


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


def test_the_build_book_states_the_real_test_counts():
    """The counts in the book are hand-written, so they drift the moment a test is added.

    They are also a claim the book makes about this project, printed beside an argument that
    every feature is tested — a stale number there is worse than no number. Counted the same
    way pytest selects: a module-level `pytestmark`, or a marker on the function.
    """
    import ast
    from pathlib import Path

    here = Path(__file__).parent
    # Parsed, not imported: importing it needs a sys.path hack, and a module edited twice
    # inside one second is served from a stale .pyc, which had this test reading a number
    # that was no longer in the file.
    book = ast.parse((here.parent / "tools" / "book_data.py").read_text())
    tests_table = next(
        node.value
        for node in book.body
        if isinstance(node, ast.Assign)
        and any(getattr(t, "id", "") == "TESTS" for t in node.targets)
    )
    claimed = {
        row.elts[0].value: row.elts[1].value
        for row in tests_table.elts
    }
    counted: dict[str, int] = {}
    for path in sorted(here.glob("test_*.py")):
        tree = ast.parse(path.read_text())
        known = ("unit", "live", "mutating", "vcsim")
        module_marks = {
            name
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(getattr(t, "id", "") == "pytestmark" for t in node.targets)
            for name in ast.dump(node.value).split("'")
            if name in known
        }
        # Markers are also applied through module-level aliases — `mutating =
        # pytest.mark.mutating`, then `@mutating` — which reach a decorator as a bare Name.
        aliases = {
            target.id: name
            for node in tree.body
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
            for name in ast.dump(node.value).split("'")
            if name in known and "mark" in ast.dump(node.value)
        }
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef) or not node.name.startswith("test_"):
                continue
            own = {
                attr.attr
                for deco in node.decorator_list
                for attr in ast.walk(deco)
                if isinstance(attr, ast.Attribute)
            } | {
                aliases[named.id]
                for deco in node.decorator_list
                for named in ast.walk(deco)
                if isinstance(named, ast.Name) and named.id in aliases
            }
            marks = module_marks | own
            tier = ("live mutating" if {"live", "mutating"} <= marks
                    else "live read-only" if "live" in marks else "unit")
            # One parametrised function is one test to read and N tests to pytest, and the
            # book quotes what a run prints.
            cases = 1
            for deco in node.decorator_list:
                if "parametrize" not in ast.dump(deco):
                    continue
                values = [a for a in getattr(deco, "args", []) if isinstance(a, ast.List)]
                if values:
                    cases = max(cases, len(values[-1].elts))
            counted[tier] = counted.get(tier, 0) + cases

    for tier, number in claimed.items():
        assert counted.get(tier) == number, (
            f"the book claims {number} {tier} tests, there are {counted.get(tier)}"
        )
