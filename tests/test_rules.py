"""Both directions of "a rule is a tool wired into something that always runs".

`tools/rules.py` walks the two sides — guards named in the documents, `Holds:` lines in
the suite — and writes the ledger to `site/rules.html`. These tests are what keep either
side from lying: a document naming a test that does not exist is a rule that stopped
being held and kept claiming it was; a `Holds:` line naming a section that does not
exist is a guard pointing at prose somebody deleted.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


def test_every_written_guard_is_a_real_test():
    """A What-holds-this-up row is a promise, and the promised test must exist.

    Holds: design/README.md §What holds this up
    """
    from tools.rules import guard_tests, written_guards

    names = {guard.name for guard in guard_tests()}
    missing = [(name, doc) for name, _fails, doc in written_guards()
               if name not in names]
    assert not missing, (
        f"documents naming guards that do not exist: {missing} — either the test was "
        f"renamed (update the table) or the rule stopped being held (that is the bug)")


def test_every_holds_line_points_at_a_real_section():
    """A guard that names its rule must name one that is still written.

    Holds: design/README.md §What holds this up
    """
    from tools.rules import guard_tests, section_exists

    dangling = [(guard.name, target) for guard in guard_tests()
                for target in guard.holds if not section_exists(target)]
    assert not dangling, (
        f"Holds: lines pointing at sections that do not exist: {dangling} — the format "
        f"is `Holds: <file> §<heading text>` against AGENTS.md, CLAUDE.md or design/")


def test_the_rule_ledger_is_current():
    """The generated page must say what the sources say today.

    Holds: design/README.md §What holds this up
    """
    from tools.rules import OUT, guard_tests, page, written_guards

    assert OUT.exists(), "site/rules.html is missing — run `uv run python tools/rules.py`"
    assert OUT.read_text() == page(guard_tests(), written_guards()), (
        "the rule ledger is stale — run `uv run python tools/rules.py`")
