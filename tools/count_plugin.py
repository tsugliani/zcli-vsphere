"""Tally collected tests by tier, for `tools/testcount.py`.

A pytest plugin rather than three `--collect-only` runs with three `-m` expressions: one
collection answers for every tier at once, and collection is the expensive part.

Loaded with `-p count_plugin` and `PYTHONPATH=tools`; it prints one line and nothing else,
so the caller can find its answer without parsing pytest's own output.
"""

from __future__ import annotations

import json

MARKER = "ZCLI_TEST_COUNTS "


def tier_of(marks: set[str]) -> str:
    """Which tier a test belongs to, by the same rule `pyproject.toml` describes.

    `mutating` is checked before `live` because every mutating test is also live — it is
    the narrower of the two and the one worth counting separately, since it is the tier
    that creates and destroys objects on somebody's estate.
    """
    if "mutating" in marks:
        return "live mutating"
    if "live" in marks:
        return "live read-only"
    if "vcsim" in marks:
        return "vcsim"
    return "unit"


def pytest_collection_modifyitems(session, config, items) -> None:
    tally: dict[str, int] = {}
    for item in items:
        tier = tier_of({mark.name for mark in item.iter_markers()})
        tally[tier] = tally.get(tier, 0) + 1
    print(MARKER + json.dumps(tally, sort_keys=True))
