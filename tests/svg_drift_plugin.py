"""After every run: what the screenshots look like compared with the last release.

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
        return

    terminalreporter.section("screenshot drift", sep="─")
    write(lines[0], yellow=True, bold=True)
    for line in lines[1:]:
        write(line)
    where = svg_drift.write_report(drift)
    write(f"  side by side → {where.relative_to(ROOT)}", cyan=True)
