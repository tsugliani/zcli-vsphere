"""Counting the tests, so nothing has to be typed twice.

The README badge and the build book state how many tests there are beside an argument that
everything here is tested, and that number was hand-written: it went stale on almost every
change, and the suite failed on the number rather than on the code — which is how a red
test becomes something people learn to ignore.

**Asked of pytest, not read off the files.** This used to parse every test module and count
`def test_` functions, resolving what it could of `parametrize` from the source. That works
until a parameter list is not in the source: `parametrize("path,command", leaf_commands())`
is one function to a reader and a hundred and twenty-five tests to pytest, and no amount of
reading the file will say which. The badge drifted 195 short before anybody noticed, and a
guard that checks a generated number against the same wrong number catches nothing.

Collection answers exactly, in under a second, and is the only thing that can: `-m ""`
overrides the `-m unit` in `addopts` so one pass sees every tier, and `count_plugin` tallies
them by marker so this does not need one pass per tier.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"

# Every tier the badge and the book can name, so a tier with no tests reads as zero rather
# than as a missing key at the call site.
TIERS = ("unit", "live read-only", "live end-to-end")


@cache
def counts(here: Path | None = None) -> dict[str, int]:
    """`{"unit": 1246, "live read-only": 15, "live end-to-end": 20}`.

    Cached: collection is a subprocess, the answer cannot change inside one process, and
    the site's page shell asks for it once per page. `counts.cache_clear()` for anything
    that needs it again — a test that edits a test file and re-counts, for instance.
    """
    target = str(here or ROOT / "tests")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", target, "--collect-only", "-q",
         # Overrides the `-m unit` that `addopts` applies, so one collection sees every
         # tier. `-p no:cacheprovider` keeps this from writing a `.pytest_cache` into a
         # tree that a site build has no business touching, and `-n 0` undoes the
         # `-n auto` in `addopts`: workers are a way to run tests faster and there are no
         # tests to run here, so they were most of a second of pure startup. `-n 0` rather
         # than `-p no:xdist`, which unloads the plugin and leaves pytest unable to parse
         # the `-n` that `addopts` is still passing it.
         "-m", "", "-n", "0", "-p", "count_plugin", "-p", "no:cacheprovider"],
        cwd=ROOT, capture_output=True, text=True, check=False,
        env={**os.environ, "PYTHONPATH": str(TOOLS)},
    )

    for line in result.stdout.splitlines():
        if line.startswith(_MARKER):
            tallied = json.loads(line[len(_MARKER):])
            # In the order `TIERS` names them, and only the ones that exist: a tier with
            # no tests should not be published as "0 live end-to-end".
            return {tier: tallied[tier] for tier in TIERS if tier in tallied}

    # No answer is a failure worth stopping on. A count that quietly falls back to a guess
    # is the drift this module exists to prevent, and it would be published as fact on the
    # README badge, the build book and every page of the website.
    raise SystemExit(
        "could not count the tests: pytest collection printed no tally\n"
        f"  exit {result.returncode}\n"
        + "\n".join(f"  {line}" for line in result.stderr.splitlines()[-8:])
    )


_MARKER = "ZCLI_TEST_COUNTS "


if __name__ == "__main__":
    for tier, total in counts().items():
        print(f"{total:6d}  {tier}")
