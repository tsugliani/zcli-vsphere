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

    cli = _command_names(cli_app)
    listable = {"vm", "h", "cl", "pg", "ds", "va", "tpl"}
    group_for = {"vm": "vm", "h": "host", "cl": "cluster", "pg": "net", "ds": "ds",
                 "va": "vapp", "tpl": "template"}
    app_keys = {b.key for b in ZcliApp.BINDINGS}

    in_explorer = {tag for table in HIERARCHIES.values()
                   for children in table.values() for tag in children}

    for tag in listable:
        assert f"{group_for[tag]} list" in cli, f"{tag} has no CLI list command"
        if tag in DEDICATED_SCREENS:
            key = DEDICATED_SCREENS[tag]
            assert key in app_keys, f"{tag} claims a dedicated screen on {key}, which is unbound"
        else:
            assert tag in VIEWS or tag in in_explorer, (
                f"{tag} is listable in the CLI and has neither a view nor a place in the tree"
            )

    for view in VIEWS:
        assert view in TYPES, f"TUI view {view} is not an object type"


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

        # Module-level tuples, so `params=ALL` can be resolved to its length.
        constants = {
            target.id: len(node.value.elts)
            for node in tree.body
            if isinstance(node, ast.Assign) and isinstance(node.value, (ast.Tuple, ast.List))
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        # A parametrised fixture multiplies every test that asks for it: four captured
        # environments turn six functions into twenty-four collected tests.
        fixture_params: dict[str, int] = {}
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            for deco in node.decorator_list:
                if "fixture" not in ast.dump(deco):
                    continue
                for kw in getattr(deco, "keywords", []):
                    if kw.arg != "params":
                        continue
                    if isinstance(kw.value, (ast.Tuple, ast.List)):
                        fixture_params[node.name] = len(kw.value.elts)
                    elif isinstance(kw.value, ast.Name):
                        fixture_params[node.name] = constants.get(kw.value.id, 1)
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
            for argument in node.args.args:
                cases *= fixture_params.get(argument.arg, 1)
            counted[tier] = counted.get(tier, 0) + cases

    for tier, number in claimed.items():
        assert counted.get(tier) == number, (
            f"the book claims {number} {tier} tests, there are {counted.get(tier)}"
        )


# Every TUI action, and the CLI command that does the same thing. Written out rather than
# guessed at, because the two surfaces name things for different readers: a button says
# "power on" and a command says `vm on`, and no amount of string matching turns "destroy"
# into `vm rm`. Maintenance mode was TUI-only for weeks because nothing checked this.
ACTION_TO_COMMAND = {
    # Offered on every object type, so it appears once per tag here.
    **{(tag, "Object Inspector"): "inspect"
       for tag in ("vm", "tpl", "h", "va", "vc")},
    ("vm", "power on"): "vm on",
    ("vm", "shutdown guest"): "vm shutdown",
    ("vm", "restart guest"): "vm restart",
    ("vm", "power off"): "vm off",
    ("vm", "reset"): "vm reset",
    ("vm", "send keys"): "vm keys",
    ("vm", "screenshot"): "vm screenshot",
    ("vm", "console links"): "vm console",
    ("vm", "grow disk"): "vm disk",          # `vm disk grow`, a nested group
    ("vm", "destroy"): "vm rm",
    ("h", "Available Updates"): "updates",
    ("vc", "Available Updates"): "updates",
    # The pane chooses; `vm net set --nic --to` is the same reconfigure, and
    # `vm net targets` prints the list the pane offers.
    ("vm", "modify NIC connection"): "vm net",
    ("vm", "vMotion"): "vm move",            # `vm move --host`, the same migration
    ("vm", "xvMotion"): "vm xvmotion",
    ("tpl", "deploy from this"): "vm deploy",
    ("tpl", "delete template"): "template unsync",
    ("h", "enter maintenance"): "host maint",
    ("h", "exit maintenance"): "host maint",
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
    from zcli_vsphere.cli import inv_cmds
    from zcli_vsphere.tui import actions

    assert "EnterMaintenanceMode_Task" in inspect.getsource(ops.maintenance)
    for module in (actions, inv_cmds):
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
    from zcli_vsphere.cli.inv_cmds import _section_names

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
    from zcli_vsphere.cli import inv_cmds
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for

    builders = {
        "vm": inv_cmds._vm_blocks,
        "h": inv_cmds._host_blocks,
        "ds": inv_cmds._ds_blocks,
        "pg": inv_cmds._net_blocks,
        "cl": inv_cmds._cluster_blocks,
        "va": inv_cmds._vapp_blocks,
        "rp": inv_cmds._pool_blocks,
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


def _documented_commands() -> list[tuple[str, str]]:
    """(source, command line) for every `zcli-vsphere …` example in the docs.

    The README and both generated pages, because all three are read as instructions and
    all three were written by hand. Scanned token by token rather than to the end of the
    line: these files also *mention* the tool in prose, and "zcli-vsphere reads these
    files" is a sentence, not a command.
    """
    import html as html_mod
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    token = re.compile(r"^(?:[A-Za-z0-9$_.,@:/*+-]|\[|\])+$")
    found: list[tuple[str, str]] = []
    for name in ("README.md", "tools/spec.py", "tools/spec_content.py"):
        text = html_mod.unescape((root / name).read_text())
        for line in text.splitlines():
            if "zcli-vsphere " not in line:
                continue
            words = line[line.index("zcli-vsphere "):].split()
            command = ["zcli-vsphere"]
            for word in words[1:]:
                # A pipe, a redirect or a comment ends this command; what follows is
                # somebody else's — jq, sed, xargs — and is checked separately.
                if word in ("|", ">", ">>", "#", "&&", ";", "\\") or word.startswith("#"):
                    break
                if not token.match(word):
                    break
                command.append(word)
            if len(command) > 1:
                found.append((name, " ".join(command)))
    return found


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

        known = {opt for param in command.params for opt in getattr(param, "opts", [])}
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
    from zcli_vsphere.cli import inv_cmds
    from zcli_vsphere.cli.inv_cmds import _section_names
    from zcli_vsphere.demo import DemoSession
    from zcli_vsphere.inventory import rows_for
    from zcli_vsphere.objects import TYPES

    session = DemoSession()
    builders = {"vm": inv_cmds._vm_blocks, "h": inv_cmds._host_blocks,
                "cl": inv_cmds._cluster_blocks, "ds": inv_cmds._ds_blocks,
                "pg": inv_cmds._net_blocks, "va": inv_cmds._vapp_blocks,
                "rp": inv_cmds._pool_blocks}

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
    by_command = {"vm": "vm", "host": "h", "cluster": "cl", "ds": "ds", "net": "pg",
                  "vapp": "va", "pool": "rp", "template": "tpl"}

    # The whole documented line this time, pipe and all — `_documented_commands` stops at
    # the pipe, which is where the filter starts, and a first version of this test passed
    # because it was reading nothing at all.
    import html as html_mod
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    lines = [(name, text)
             for name in ("README.md", "tools/spec.py", "tools/spec_content.py")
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
