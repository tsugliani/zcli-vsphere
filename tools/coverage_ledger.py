"""What the suite provably drives, derived — commands against a live vCenter, actions in
the TUI — so the coverage claim is a ledger with a guard instead of a sentence in a
release note.

The claim "106 of 142 commands are proven against a real vCenter" was computed during the
0.3.9 sweep and written into prose, which is where numbers go to drift. This module
derives both sides on demand:

* **commands**: every leaf from `tests/commands.py`, matched against the live CLI tests'
  source. The matcher looks for the command's words as an invocation — exact, or the
  group's words with the verb chosen by a loop — and errs toward *false negatives*: a
  command it cannot find might still run, so an entry leaving the excuse ledger because
  the matcher learned to see it is the good direction, and a command it wrongly claims
  as run would be the bad one it is built to avoid.
* **actions**: every distinct entry the actions pane offers, from `tools/keymap.py`,
  matched by label or handler method against the whole suite's source.

`tests/test_coverage_ledger.py` holds the excuse lists — every entry with a reason, every
entry required to still exist and to still be unmatched, so the lists can only shrink.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@cache
def _live_source() -> str:
    return "".join((ROOT / "tests" / name).read_text()
                   for name in ("test_live_cli.py", "test_live.py"))


@cache
def _suite_source() -> str:
    # The ledger itself quotes every excused label, and a ledger that counts its own
    # excuses as coverage absolves everything it names.
    return "".join(path.read_text() for path in sorted((ROOT / "tests").glob("*.py"))
                   if path.name != "test_coverage_ledger.py")


def command_is_run_live(path: list[str]) -> bool:
    """The command's words appear as an invocation in the live CLI tests."""
    text = _live_source()
    joined = " ".join(path)
    quoted = '", "'.join(path)
    if f'"{joined}"' in text or f'"{quoted}"' in text or f"'{joined}'" in text:
        return True
    # A verb chosen by a loop: the group's words adjacent, the verb quoted anywhere.
    if len(path) >= 2:
        head = '", "'.join(path[:-1])
        if f'"{head}"' in text and f'"{path[-1]}"' in text:
            return True
    return False


def commands_not_run_live() -> list[str]:
    """Every leaf command the matcher cannot find in the live tests, as `vm ssh` strings."""
    import sys

    sys.path.insert(0, str(ROOT))
    from tests.commands import leaf_commands

    return [" ".join(path) for path, _cmd in leaf_commands()
            if not command_is_run_live(path)]


def distinct_actions() -> list[dict]:
    """One row per distinct actions-pane entry: label, and the handler where one exists."""
    import importlib
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    import keymap

    rows, seen = [], set()
    for entry in keymap.operation_entries():
        if entry["label"] in seen:
            continue
        seen.add(entry["label"])
        rows.append(entry)
    # The catalog screens' operations carry their handler method, which is how their
    # tests name them; read it back off the classes.
    methods = {}
    for module_name, screen_name in (("services", "ServiceScreen"),
                                     ("templates", "TemplateScreen")):
        module = importlib.import_module(f"zcli_vsphere.tui.{module_name}")
        for op in getattr(getattr(module, screen_name), "OPERATIONS", ()):
            methods[op[1]] = op[2]
    for row in rows:
        row["method"] = methods.get(row["label"], "")
    return rows


def action_is_driven(row: dict) -> bool:
    """Some test names the action — by its on-screen label or its handler method."""
    text = _suite_source()
    label = row["label"]
    if f'"{label}"' in text or f"'{label}'" in text:
        return True
    return bool(row["method"]) and row["method"] in text


def actions_not_driven() -> list[str]:
    return [row["label"] for row in distinct_actions() if not action_is_driven(row)]


if __name__ == "__main__":
    not_live = commands_not_run_live()
    print(f"{len(not_live)} commands not matched in the live tests:")
    for name in not_live:
        print(f"  {name}")
    undriven = actions_not_driven()
    print(f"{len(undriven)} actions no test names:")
    for name in undriven:
        print(f"  {name}")
