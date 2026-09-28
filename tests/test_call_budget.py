"""The questions a command asks are a recorded number, and the number is guarded.

`tests/__calls__/calls.json` is what `tools/call_shots.py` counts for every read-only
command against the deterministic estate: requests for a type's rows, collector calls,
batched property reads, page prefetches. The pictures catch a change a reader sees and
the payloads a change a script sees; this catches the change nobody sees — a command
that quietly starts asking more on its way to the same answer, which an operator meets
later as a page that got slow on a vCenter big enough to make the questions cost.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


def test_the_recorded_call_budget_is_current():
    """A changed count must arrive as a reviewed diff, not as a surprise.

    Holds: AGENTS.md §The five release-time rules
    """
    from tools.call_shots import OUT, budgets, written

    assert OUT.exists(), (
        "tests/__calls__/calls.json is missing — run `uv run python tools/call_shots.py`")
    assert OUT.read_text() == written(budgets()), (
        "a command's question counts changed — run `uv run python tools/call_shots.py` "
        "and commit the diff, which is the review")


def test_no_command_asks_more_questions_than_it_did_at_the_last_release():
    """A rise is a regression unless it is declared here with its reason.

    A page that grew a section may honestly need another question; what it may not do is
    start asking more with nobody having said so. The declaration is the saying-so, and
    it is cleared at the release that absorbs it — the same shape as the JSON contract's
    declared breaks.

    Holds: AGENTS.md §The five release-time rules
    """
    from tools.call_drift import compare

    # name: the reason the rise is deliberate. Emptied at each release.
    DECLARED: dict[str, str] = {
        "ls-tree": "the lab regained the standing fixtures a reset had lost — a datastore "
                   "cluster, a child resource pool, the duplicate-name folders, the VLAN "
                   "distributed portgroups and an empty folder — and `ls --tree` walks all "
                   "of them, so the full-tree read asks more than at 0.3.19 when they were gone",
    }

    drift = compare()
    undeclared = {name: f"{was} → {is_}"
                  for name, (was, is_) in drift.rose.items() if name not in DECLARED}
    assert not undeclared, (
        f"commands asking more questions than at {drift.baseline}: {undeclared} — "
        f"if the rise is deliberate, declare it in this test with its reason; "
        f"if it is not, the change that caused it is the thing to fix")
