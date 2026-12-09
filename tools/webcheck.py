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

**It launches the Chrome or Chromium already installed on this machine** — headless, no
window, one process per page load, about a hundred of them in forty seconds. It renders
copies of the built pages from a temporary directory and dumps the DOM; nothing here needs
the network.

It is a tool you run deliberately, never part of the test suite: the suite has to pass on a
machine with no browser at all, and no test should start a browser on somebody's laptop
without them asking for it.

One caveat worth stating plainly. It does not pass `--user-data-dir`, so Chrome opens with
its usual profile directory rather than a throwaway one. A throwaway profile was tried
first and this build of Chrome hangs on first start with one — every load ran past two
minutes. Nothing is written back: the profile was checked for modifications after a full
run and had none. If that trade is not acceptable, install a separate Chromium and point
`CHROME` at it.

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
SITE = ROOT / "site" / "website"
BUNDLE = ROOT / "site" / "index.html"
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
  // Navigation and search are driven here rather than looked at, because "the rail is
  // not clickable" was reported against a page whose links were perfectly well formed:
  // the bundle depended on a `hashchange` that its frame never delivered.
  var rail = document.querySelectorAll('.rail a[data-page]');
  var nav = { links: rail.length, worked: null };
  if (rail.length > 1 && document.querySelector('section[data-page]')) {
    var target = rail[rail.length - 1];
    target.click();
    nav.worked = !document.querySelector('section[data-page="' + target.dataset.page +
                                         '"]').hidden;
  }
  // Two tabs over one question — the TUI capture and the CLI one. A case that carries both
  // shows exactly one, and clicking the other tab shows the other. Driven rather than
  // looked at, because "the tab does nothing" is the failure this is here to catch.
  var swap = { cases: 0, oneShown: null, target: null, switchedTo: null };
  var tabbed = Array.prototype.filter.call(
    document.querySelectorAll('.case'),
    function (item) { return item.querySelectorAll('.tab').length > 1; });
  if (tabbed.length) {
    var caseBox = tabbed[0];
    swap.cases = tabbed.length;
    swap.oneShown = caseBox.querySelectorAll('.shot.on').length;
    var current = caseBox.dataset.surface;
    var other = current === 'cli' ? 'tui' : 'cli';
    var tab = caseBox.querySelector('.tab[data-surface="' + other + '"]');
    if (tab) {
      swap.target = other;
      tab.click();
      var shown = caseBox.querySelector('.shot.on');
      swap.switchedTo = shown ? shown.dataset.surface : null;
    }
  }
  var search = { box: !!document.getElementById('q'), hits: null };
  var box = document.getElementById('q');
  if (box) {
    box.value = 'storage';
    box.dispatchEvent(new Event('input'));
    search.hits = document.querySelectorAll('#results a').length;
  }
  // The theme switch, driven rather than looked at: every colour on the page is a
  // variable — including the ones inside the captures, which are SVG `fill:`s reading the
  // document's variables — and "the variable is defined" is not the same claim as "the
  // picture changed colour".
  function paintedNow() {
    // A `<text>` deep enough in a capture to be carrying the terminal's own colours
    // rather than its chrome: the first few are the window title bar.
    // `.theme-shot` is a picture *of* a palette and keeps its own colours on purpose —
    // sampling one would report the theme switch as broken on the only page that shows
    // one.
    var glyphs = document.querySelectorAll('.shot svg:not(.theme-shot) text');
    var glyph = glyphs.length > 4 ? glyphs[4] : glyphs[0];
    return {
      body: getComputedStyle(document.body).backgroundColor,
      glyph: glyph ? getComputedStyle(glyph).fill : null,
      // A rect that actually carries a colour: the first one in these exports is the
      // clip region and has no fill of its own, in either theme and before any of this.
      frame: (function () {
        var rect = document.querySelector('.shot svg:not(.theme-shot) rect[fill]');
        return rect ? getComputedStyle(rect).fill : null;
      })()
    };
  }
  var toggle = document.querySelector('.theme-toggle');
  var theme = { button: !!toggle, before: null, after: null,
                started: document.documentElement.dataset.theme || null };
  if (toggle) {
    theme.before = paintedNow();
    toggle.click();
    theme.switched = document.documentElement.dataset.theme || null;
    theme.after = paintedNow();
    toggle.click();   // and back, so nothing else this probe measures is affected
  }
  // The wider-view button, driven twice. It used to cycle three widths and the third one
  // hid the navigation rail — which is the first column of a grid whose width the grid
  // declares, so the page kept a 280px hole where the rail had been. It was reported as
  // "clicking twice breaks the layout", and nothing here was clicking twice.
  var widen = document.querySelector('.case .wide');
  var wider = { button: !!widen, sidewaysAfterOne: null, sidewaysAfterTwo: null,
                backToStart: null };
  if (widen) {
    var startedWide = document.body.classList.contains('wide');
    var page = document.scrollingElement || document.documentElement;
    widen.click();
    wider.sidewaysAfterOne = page.scrollWidth > page.clientWidth + 2;
    widen.click();
    wider.sidewaysAfterTwo = page.scrollWidth > page.clientWidth + 2;
    wider.backToStart = document.body.classList.contains('wide') === startedWide;
  }

  var root = document.scrollingElement || document.documentElement;
  var out = {
    wider: wider,
    theme: theme,
    nav: nav,
    swap: swap,
    search: search,
    errors: window.__errors || [],
    sideways: root.scrollWidth > root.clientWidth + 2,
    pages: document.querySelectorAll('section[data-page]:not([hidden])').length,
    surface: window.__zcliSurface || null,
    cases: cases
  };
  var report = document.createElement('div');
  report.id = 'probe-result';
  report.textContent = JSON.stringify(out);
  document.body.appendChild(report);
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
             # Deliberately *not* `--user-data-dir`: a fresh profile makes this build of
             # Chrome hang on first start — every load took past two minutes and the check
             # became unusable. It reads a local file and dumps the DOM; it writes nothing
             # to the profile it opens. If that trade is not acceptable, point CHROME at a
             # separate Chromium install.
             "--disable-extensions", "--no-first-run", "--no-default-browser-check",
             f"--window-size={width},900", "--virtual-time-budget=4000", url],
            capture_output=True, text=True, timeout=120,
        )
    found = re.search(r'<div id="probe-result">(.*?)</div>', result.stdout, re.S)
    if not found:
        return {"errors": [f"the probe did not run (exit {result.returncode})"],
                "cases": [], "sideways": False, "pages": 0}
    import html as html_mod

    return json.loads(html_mod.unescape(found.group(1)))


def _jobs() -> list[tuple[Path, int, str]]:
    """What to load, at what width. Every page once, and the narrow widths on a sample.

    Seventy pages at three widths each is 280 browser launches and ten minutes, which is
    a check nobody runs. The layout is one stylesheet — a page that survives 390 px does
    not do so by accident of its own content — so the narrow passes go to the topic pages
    and the bundle, and every page still gets the full-width pass that catches a broken
    script or a missing screenshot.
    """
    import sys as _sys

    _sys.path.insert(0, str(ROOT / "tools"))
    from site_data import TOPICS

    topics = {f"{page.slug}.html" for page in TOPICS} | {"index.html"}
    jobs: list[tuple[Path, int, str]] = []
    for path in sorted(SITE.glob("*.html")) + [BUNDLE]:
        jobs.append((path, WIDTHS[0], ""))
        if path.name in topics or path == BUNDLE:
            jobs += [(path, width, "") for width in WIDTHS[1:]]
            jobs.append((path, WIDTHS[0], "?surface=cli"))
    return jobs


def _lightness(colour: str | None) -> float:
    """A CSS `rgb(...)` as a number between 0 and 1, for "is this one lighter"."""
    if not colour:
        return 0.0
    channels = [int(part) for part in re.findall(r"\d+", colour)[:3]]
    if len(channels) < 3:
        return 0.0
    red, green, blue = channels
    return (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255


def check() -> list[str]:
    if not CHROME:
        return ["no Chrome or Chromium found — install one to run this check"]

    from concurrent.futures import ThreadPoolExecutor

    jobs = _jobs()
    with ThreadPoolExecutor(max_workers=6) as pool:
        states = list(pool.map(lambda job: drive(job[0], job[1], job[2]), jobs))

    problems: list[str] = []
    for (path, width, query), state in zip(jobs, states, strict=True):
        if query:
            showing = {case["surface"] for case in state["cases"] if case["shots"] > 1}
            if showing and showing != {"cli"}:
                problems.append(f"{path.name}: ?surface=cli showed {showing or 'nothing'}")
            continue
        if True:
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
            nav = state.get("nav") or {}
            if nav.get("links", 0) < 2:
                problems.append(f"{where}: the rail has {nav.get('links')} links")
            if nav.get("worked") is False:
                problems.append(f"{where}: clicking a rail link changed nothing")
            swap = state.get("swap") or {}
            if swap.get("cases"):
                if swap.get("oneShown") != 1:
                    problems.append(
                        f"{where}: a two-surface case shows {swap['oneShown']} shots, not one")
                if swap.get("target") and swap.get("switchedTo") != swap.get("target"):
                    problems.append(
                        f"{where}: clicking the {swap.get('target')} tab showed "
                        f"{swap.get('switchedTo')!r}")
            wider = state.get("wider") or {}
            if wider.get("button"):
                if wider.get("sidewaysAfterOne"):
                    problems.append(f"{where}: one click on `wider view` pushed the "
                                    "page sideways")
                if wider.get("sidewaysAfterTwo"):
                    problems.append(f"{where}: two clicks on `wider view` pushed the "
                                    "page sideways")
                if not wider.get("backToStart"):
                    problems.append(f"{where}: `wider view` is not a toggle — two clicks "
                                    "did not come back to where they started")
            paint = state.get("theme") or {}
            if not paint.get("button"):
                problems.append(f"{where}: there is no theme switch")
            else:
                before, after = paint.get("before") or {}, paint.get("after") or {}
                if paint.get("switched") == paint.get("started"):
                    problems.append(f"{where}: the theme switch did not switch anything")
                if before.get("body") == after.get("body"):
                    problems.append(f"{where}: the page kept its background "
                                    f"({before.get('body')}) across the switch")
                # The point of the whole exercise: the *captures* follow the page, from
                # one asset, because their colours are variables rather than literals.
                for part in ("glyph", "frame"):
                    if before.get(part) and before.get(part) == after.get(part):
                        problems.append(f"{where}: a capture's {part} kept its colour "
                                        f"({before.get(part)}) across the switch")
                    if "0, 0, 0" in str(after.get(part)):
                        problems.append(f"{where}: a capture's {part} went black — a "
                                        "presentation attribute cannot read a variable")
                # The page opens in whichever theme the browser prefers — a headless
                # Chromium reports `light` — so which side of the click is the light one
                # comes from the theme the switch landed on, not from an assumption.
                dark, light = ((after, before) if paint.get("switched") == "dark"
                               else (before, after))
                if _lightness(light.get("body")) < _lightness(dark.get("body")):
                    problems.append(f"{where}: the light theme is darker than the dark one")

            hits = (state.get("search") or {})
            if not hits.get("box"):
                problems.append(f"{where}: there is no search box")
            elif not hits.get("hits"):
                problems.append(f"{where}: searching for a known word found nothing")

    return problems


def main() -> None:
    import time

    started = time.time()
    problems = check()
    if problems:
        print(f"{len(problems)} problem(s):")
        for line in problems:
            print(f"  ✗ {line}")
        sys.exit(1)
    print(f"the site loads cleanly at {', '.join(str(w) for w in WIDTHS)} px "
          f"({len(_jobs())} loads in {time.time() - started:.0f}s)")


if __name__ == "__main__":
    main()
