"""Counting the tests, so nothing has to be typed twice.

The build book states how many tests there are beside an argument that everything here is
tested, and that number was hand-written: it went stale on almost every change, and the
suite failed on the number rather than on the code — which is how a red test becomes
something people learn to ignore.

Counted the way pytest selects: a module-level `pytestmark`, or a marker on the function,
with parametrised cases and parametrised fixtures multiplied out. Parsed rather than
imported, because importing a module edited twice inside one second can be served from a
stale `.pyc`.
"""

from __future__ import annotations

import ast
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@cache
def counts(here: Path | None = None) -> dict[str, int]:
    """`{"unit": 772, "live read-only": 12, "live mutating": 17}`.

    Cached, because it parses every test file to get there and the answer cannot change
    inside one process. The site's page shell asks for it, so an uncached version was
    re-parsing 26 test modules once per page — 89 times, 20 of the 27 seconds a full site
    build took. Anything that needs a fresh count in the same process should call
    `counts.cache_clear()`.
    """
    here = here or ROOT / "tests"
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

    return counted


__all__ = ["counts"]
