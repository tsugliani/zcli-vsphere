"""After every run: what the tool's output looks like compared with the last release.

Two artifacts, one report. The screenshots are what a *reader* sees; the `--json` payloads
are what a *script* sees, and a script notices a change at three in the morning one release
later. Both are committed, both are compared against the last tag here, and neither fails a
run — the suite already fails when a picture or a payload stops matching its recording,
which is the check that belongs in the edit loop.


Not a test, and deliberately not one. The snapshot suite already fails when a picture
stops matching the committed one — that is the check that belongs in the edit loop. This
answers the other question, the one that only has an answer *between* releases: taken
together, does what this tool shows a reader look different from what 0.2.5 showed them?

Every accepted snapshot update makes that question a little more expensive to answer by
hand, which is why it is asked automatically. It reports and never fails: a changed
picture is ordinary work, and being stopped by one would train everybody to turn the
check off. `ZCLI_NO_SVG_DRIFT=1` does that honestly, for the rare run that wants silence.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def pytest_terminal_summary(terminalreporter, exitstatus, config) -> None:
    if os.environ.get("ZCLI_NO_SVG_DRIFT"):
        return

    write = terminalreporter.write_line
    try:
        sys.path.insert(0, str(ROOT / "tools"))
        import svg_drift

        drift = svg_drift.compare()
    except Exception as failure:                     # noqa: BLE001 — never break a run
        write(f"screenshots: drift check skipped ({failure.__class__.__name__}: "
              f"{failure})", yellow=True)
        return

    lines = svg_drift.summary_lines(drift)
    if not drift.moved:
        write(lines[0], green=True)
        _payload_drift(write, terminalreporter)
        _calls_drift(write)
        return

    terminalreporter.section("screenshot drift", sep="─")
    write(lines[0], yellow=True, bold=True)
    for line in lines[1:]:
        write(line)
    where = svg_drift.write_report(drift)
    write(f"  side by side → {where.relative_to(ROOT)}", cyan=True)

    _payload_drift(write, terminalreporter)
    _calls_drift(write)


def _payload_drift(write, terminalreporter) -> None:
    """And the same question about `--json`, which is the other committed artifact.

    Quieter than the pictures on purpose: a payload whose *values* moved is the estate
    being re-recorded, and only a key that vanished or changed type is worth a line — the
    suite fails on those, so this is the sentence that says why before the failure does.
    """
    try:
        import json_drift

        drift = json_drift.compare()
    except Exception as failure:                     # noqa: BLE001 — never break a run
        write(f"json payloads: drift check skipped ({failure.__class__.__name__})",
              yellow=True)
        return
    lines = json_drift.summary_lines(drift)
    write(lines[0], red=bool(drift.breaking), yellow=not drift.breaking)
    for line in lines[1:]:
        write(line)


def _calls_drift(write) -> None:
    """And the third committed artifact: what every command *costs*.

    The counts are questions asked of the inventory layer, recorded by
    `tools/call_shots.py`. A command asking more than it did at the last release is the
    regression nobody sees on a small estate — the budget test fails on an undeclared
    rise, so this is the sentence that says why before the failure does.
    """
    try:
        import call_drift

        drift = call_drift.compare()
    except Exception as failure:                     # noqa: BLE001 — never break a run
        write(f"call budget: drift check skipped ({failure.__class__.__name__})",
              yellow=True)
        return
    lines = call_drift.summary_lines(drift)
    write(lines[0], red=bool(drift.rose), yellow=not drift.rose)
    for line in lines[1:]:
        write(line)
