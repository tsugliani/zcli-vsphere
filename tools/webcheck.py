#!/usr/bin/env python
"""Drive the built website in a real browser and report what it finds.

A generated page can be well-formed and still be wrong in the only place it matters: a
browser at a real width. This loads every page headless at three widths and checks the
things that actually break — a script that throws, a case showing two screenshots or none,
a surface tab that does not switch, and the whole page scrolling sideways because one SVG
refused to shrink.

The measurements are taken *in the page*: a probe script is appended to a copy of each
file, writes its findings into a known element, and the DOM is dumped and read back. That
is the whole trick — no CDP client, no test framework, no dependency.

    uv run python tools/webcheck.py
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "docs" / "website"
BUNDLE = ROOT / "docs" / "index.html"
WIDTHS = (1440, 1024, 390)

CHROME = next(
    (path for path in (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("chromium") or "",
        shutil.which("google-chrome") or "",
    ) if path and Path(path).exists()),
    "",
)

PROBE = """
<script>
window.addEventListener('error', function (e) {
  (window.__errors = window.__errors || []).push(String(e.message));
});
setTimeout(function () {
  var cases = Array.prototype.map.call(document.querySelectorAll('.case'), function (item) {
    return {
      id: item.id,
      shots: item.querySelectorAll('.shot').length,
      showing: item.querySelectorAll('.shot.on').length,
      surface: (item.querySelector('.shot.on') || {}).dataset
        ? item.querySelector('.shot.on').dataset.surface : null,
      // A picture wider than the box it sits in is the one that pushes the page sideways.
      overflow: Array.prototype.some.call(item.querySelectorAll('.shots'), function (box) {
        return box.scrollWidth > box.clientWidth + 2;
      })
    };
  });
  var root = document.scrollingElement || document.documentElement;
  var out = {
    errors: window.__errors || [],
    sideways: root.scrollWidth > root.clientWidth + 2,
    pages: document.querySelectorAll('section[data-page]:not([hidden])').length,
    surface: window.__zcliSurface || null,
    cases: cases
  };
  var box = document.createElement('div');
  box.id = 'probe-result';
  box.textContent = JSON.stringify(out);
  document.body.appendChild(box);
}, 250);
</script>
"""


def drive(path: Path, width: int, query: str = "") -> dict:
    """Load one file at one width and read the probe's answer back out of the DOM."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / path.name
        copy.write_text(path.read_text() + PROBE)
        # The stylesheet and scripts of the multi-page build are relative, so the copy
        # needs the assets beside it.
        if (path.parent / "assets").exists():
            shutil.copytree(path.parent / "assets", Path(tmp) / "assets")
        url = f"file://{copy}{query}"
        result = subprocess.run(
            [CHROME, "--headless", "--disable-gpu", "--no-sandbox", "--dump-dom",
             f"--window-size={width},900", "--virtual-time-budget=4000", url],
            capture_output=True, text=True, timeout=120,
        )
    found = re.search(r'<div id="probe-result">(.*?)</div>', result.stdout, re.S)
    if not found:
        return {"errors": [f"the probe did not run (exit {result.returncode})"],
                "cases": [], "sideways": False, "pages": 0}
    import html as html_mod

    return json.loads(html_mod.unescape(found.group(1)))


def check() -> list[str]:
    if not CHROME:
        return ["no Chrome or Chromium found — install one to run this check"]

    problems: list[str] = []
    pages = sorted(SITE.glob("*.html")) + [BUNDLE]
    for path in pages:
        for width in WIDTHS:
            state = drive(path, width)
            where = f"{path.name} @{width}"
            problems += [f"{where}: script error — {message}" for message in state["errors"]]
            if state["sideways"]:
                problems.append(f"{where}: the page scrolls sideways")
            for case in state["cases"]:
                if case["shots"] and case["showing"] != 1:
                    problems.append(
                        f"{where}: {case['id']} shows {case['showing']} of "
                        f"{case['shots']} screenshots")
                if case["overflow"] and width == WIDTHS[0]:
                    problems.append(f"{where}: {case['id']} overflows its box")
            if path == BUNDLE and state["pages"] != 1:
                problems.append(f"{where}: {state['pages']} sections are visible at once")

        # The tab is a link as well as a button: `?surface=cli` has to switch it.
        state = drive(path, WIDTHS[0], "?surface=cli")
        showing = {case["surface"] for case in state["cases"] if case["shots"] > 1}
        if showing and showing != {"cli"}:
            problems.append(f"{path.name}: ?surface=cli showed {showing or 'nothing'}")
    return problems


def main() -> None:
    problems = check()
    if problems:
        print(f"{len(problems)} problem(s):")
        for line in problems:
            print(f"  ✗ {line}")
        sys.exit(1)
    print(f"the site loads cleanly at {', '.join(str(w) for w in WIDTHS)} px")


if __name__ == "__main__":
    main()
