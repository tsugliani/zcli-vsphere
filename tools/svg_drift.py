#!/usr/bin/env python
"""Every screenshot this repository ships, against the ones the last release shipped.

The pictures are generated and committed — the TUI snapshots the snapshot suite exports,
the CLI captures `tools/cli_shots.py` takes against a real vCenter, and the copies of both
that `tools/readme_shots.py` writes into `site/img/` for the README — and the website, the
README and the build book read them. That makes them easy to change by accident. A column
widens, a label moves, a table gains a row, and the run that regenerates them rewrites
forty files nobody looked at.

The snapshot suite already catches a change against the *last committed* picture, which is
the right question while editing and the wrong one across a release. By the time a release
is cut every changed picture has been accepted and the suite is green: the accumulated
difference between what 0.2.5 showed and what 0.3.0 shows is exactly the thing no check was
asking about, and exactly the thing a reader notices first.

So this asks the other question — what looks different from the last released version — and
answers it with the two pictures side by side.

    uv run python tools/svg_drift.py               # summary, and a report if anything moved
    uv run python tools/svg_drift.py --since v0.2.4
    uv run python tools/svg_drift.py --open        # and open the report in a browser
    uv run python tools/svg_drift.py --json        # for something else to read

It also runs at the end of every `pytest` session, from `tests/svg_drift_plugin.py`. That
is the rule in AGENTS.md; this is the thing the rule calls. It never fails a run — a
changed picture is ordinary work, and the point is that you see it rather than that you are
stopped by it.
"""

from __future__ import annotations

import argparse
import base64
import difflib
import html as html_mod
import json
import re
import subprocess
import sys
import webbrowser
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "svg_drift_report.html"
# The same subset Nerd Font the website and the build book embed, for the same reason:
# Textual writes `font-family: Fira Code` into every export and Fira Code has no icons, so
# a type marker renders as a box for anybody without a patched font — which is most people,
# and was everybody reading this report. `tools/subset_font.py` builds it.
FONT = ROOT / "zcli_vsphere" / "assets" / "mono-nf.woff2"


@dataclass(frozen=True)
class Surface:
    """One set of committed pictures, and the command that regenerates it.

    `derived` marks a surface that is a copy of another one. It is compared like any
    other — a copy left behind by a regeneration is the drift nobody sees — but it is not
    shown to a reader a second time, so the website's release galleries skip it.
    """

    key: str
    label: str
    directory: str
    refresh: str
    note: str
    derived: bool = False


# One per set of committed pictures, and one section of the report each. `site/img/` was
# left out of the first version of this, on the argument that it only echoes the other two:
# it is a copy of a subset of both, made by `tools/readme_shots.py`. The argument holds only
# while the copy is recopied. Three of the fifteen had missed a regeneration and were
# showing a reader last month's colours, and nothing said so — because the echo was the one
# thing nobody was listening to. A picture that ships is a picture this tool reads.
SURFACES = (
    Surface(
        key="tui",
        label="TUI",
        directory="tests/__snapshots__/test_tui_snapshot",
        refresh="uv run pytest -m snapshot --snapshot-update",
        note="exported by the snapshot suite — a screen cannot appear anywhere "
             "unless a test renders it",
    ),
    Surface(
        key="cli",
        label="CLI",
        directory="site/website/assets/cli",
        refresh="uv run python tools/cli_shots.py <env>",
        note="captured by running the real command with --svg against a real vCenter",
    ),
    Surface(
        key="readme",
        label="README",
        directory="site/img",
        refresh="uv run python tools/readme_shots.py",
        note="copies of the two above, for the README — GitHub renders markdown, so a "
             "screenshot has to be a file an <img> can point at, and a copy can be left "
             "behind by the regeneration that moved its source",
        derived=True,
    ),
)


# Where a surface used to live. The website moved from `docs/` to `site/` after 0.3.23,
# and every release up to that one is compared against through the old path.
FORMERLY = (("site/", "docs/"),)


# ── git ──────────────────────────────────────────────────────────────────────────────


def _git(*args: str) -> str:
    return subprocess.run(
        ("git", *args), cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout


def _git_ok(*args: str) -> bool:
    return subprocess.run(("git", *args), cwd=ROOT, capture_output=True).returncode == 0


def baseline_ref(explicit: str | None = None) -> str | None:
    """The release to compare against: the one named, or the last tag before HEAD.

    `describe` is asked first, because reachability is the right answer when the history
    is intact: it names the release this working tree actually descends from, which is
    what "changed since the last release" means.

    It answers nothing when no tag is an ancestor of HEAD. A history that was re-rooted
    leaves exactly that state — the tags still point into the commits from before, with no
    common ancestor to find — and so does a clone that fetched the tags without the
    history they sit on. Comparing against the newest tag by version is then the honest
    reading of the same question: those pictures are still what the last release showed a
    reader, whatever the shape of the graph between here and there. Its objects have to be
    present, because a tag whose commit was never fetched cannot be read for pictures.

    None when there is nothing to compare with at all — no git, or no tags. That is a
    reason to say so and stop, not a reason to fail: the check runs on every test run,
    including in places where the history is not all there.
    """
    if not _git_ok("rev-parse", "--git-dir"):
        return None
    if explicit:
        ref = explicit if explicit.startswith("v") or not re.fullmatch(
            r"[0-9][0-9.]*", explicit) else f"v{explicit}"
        if not _git_ok("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"):
            raise SystemExit(f"no such ref: {explicit}")
        return ref
    try:
        described = _git("describe", "--tags", "--abbrev=0", "--match", "v[0-9]*").strip()
    except subprocess.CalledProcessError:
        described = ""
    if described:
        return described
    for tag in reversed(release_tags()):
        if _git_ok("rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}"):
            return tag
    return None


@cache
def _pictures_at(ref: str, directory: str) -> dict[str, str]:
    """Every `.svg` under `directory` as of `ref`, name → text.

    One `ls-tree` and one `cat-file --batch` rather than a `git show` per file: this runs
    after every test session and 135 subprocesses would be felt.

    Cached because the website's release galleries ask for nine releases in one process,
    and consecutive releases share a ref — every gallery's baseline is the previous
    gallery's head. Callers must treat the result as read-only; nothing here writes to it.
    A ref's content cannot change, so there is nothing to invalidate.
    """
    try:
        listing = _git("ls-tree", "-r", "-z", ref, "--", directory)
    except subprocess.CalledProcessError:
        return {}
    if not listing:
        # A release tagged before a surface moved has its pictures under the old name, and
        # finding none there would report every picture as new.
        for now, then in FORMERLY:
            if directory.startswith(now):
                return _pictures_at(ref, then + directory.removeprefix(now))

    # sha → *names*, plural: two captures with identical content are one blob, and keying
    # a single name off the sha loses the other one — which then reads as a picture that
    # did not exist in the last release. `test_alarm_pane.svg` and
    # `test_alarm_pane_hides_acknowledged.svg` are byte-identical today.
    wanted: dict[str, list[str]] = {}
    for entry in listing.split("\0"):
        if not entry:
            continue
        meta, _, path = entry.partition("\t")
        if not path.endswith(".svg"):
            continue
        _mode, kind, sha = meta.split()
        if kind == "blob":
            wanted.setdefault(sha, []).append(Path(path).name)

    if not wanted:
        return {}

    blob = subprocess.run(
        ("git", "cat-file", "--batch"),
        cwd=ROOT,
        input=("\n".join(wanted) + "\n").encode(),
        capture_output=True,
        check=True,
    ).stdout

    out: dict[str, str] = {}
    at = 0
    while at < len(blob):
        end = blob.index(b"\n", at)
        sha, _kind, size = blob[at:end].decode().split()
        at = end + 1
        text = blob[at:at + int(size)].decode("utf-8", "replace")
        for name in wanted[sha]:
            out[name] = text
        at += int(size) + 1
    return out


def _pictures_now(directory: str) -> dict[str, str]:
    where = ROOT / directory
    if not where.is_dir():
        return {}
    return {path.name: path.read_text() for path in sorted(where.glob("*.svg"))}


# ── reading a capture back as text ───────────────────────────────────────────────────


def svg_to_lines(svg: str) -> list[str]:
    """Rebuild the terminal's text from the exported SVG.

    Rich writes one `<text>` per run with an x offset and an exact advance width, so the
    grid can be reproduced rather than guessed at. Copied from `tools/shot.py` rather than
    imported: that module builds a TUI app at import time, and this one has to run in a
    checkout where nothing is installed.

    What it buys is the difference between "these two files differ" and "this line moved" —
    a picture whose bytes changed but whose text did not is a restyle, and one whose text
    changed is a screen that now says something else. Those want different attention.
    """
    rows: dict[float, list[tuple[float, str]]] = {}
    units: list[float] = []
    for match in re.finditer(
        r'<text[^>]*x="([\d.]+)"[^>]*y="([\d.]+)"[^>]*?(?:textLength="([\d.]+)")?[^>]*>(.*?)</text>',
        svg,
        re.S,
    ):
        x, y = float(match.group(1)), float(match.group(2))
        length = float(match.group(3)) if match.group(3) else None
        text = re.sub(r"<[^>]+>", "", html_mod.unescape(match.group(4)).replace("\xa0", " "))
        if not text or "-title" in match.group(0):
            continue                     # the SVG's own chrome, not app content
        if length:
            units.append(length / len(text))
        rows.setdefault(y, []).append((x, text))

    if not rows:
        return []
    units.sort()
    unit = units[len(units) // 2] if units else 12.2

    lines = []
    for y in sorted(rows):
        line = ""
        for x, text in sorted(rows[y]):
            line = line.ljust(int(round(x / unit))) + text
        lines.append(line.rstrip())
    return lines


# ── the comparison ───────────────────────────────────────────────────────────────────


@dataclass
class Change:
    surface: Surface
    name: str
    status: str                          # added · removed · changed
    before: str = ""
    after: str = ""
    diff: list[str] = field(default_factory=list)
    lines_changed: int = 0

    @property
    def restyled(self) -> bool:
        """Different bytes, identical text — a colour or a layout, not a new answer."""
        return self.status == "changed" and self.lines_changed == 0


@dataclass
class Drift:
    baseline: str | None
    head: str
    changes: list[Change]
    totals: dict[str, dict[str, int]]

    @property
    def moved(self) -> bool:
        return bool(self.changes)

    def by_surface(self, surface: Surface) -> list[Change]:
        return [change for change in self.changes if change.surface is surface]


def release_tags() -> list[str]:
    """Every `v*` tag, oldest first. Empty without git, or in a clone that fetched none."""
    if not _git_ok("rev-parse", "--git-dir"):
        return []
    try:
        return [line for line in
                _git("tag", "-l", "v[0-9]*", "--sort=v:refname").splitlines() if line]
    except subprocess.CalledProcessError:
        return []


def previous_tag(tag: str) -> str:
    """The release before this one, by version order rather than by date.

    Tags are cut in version order here, but a hotfix on an older line would not be, and a
    "what changed in this release" gallery comparing against whatever was tagged most
    recently would then show the wrong difference.
    """
    def key(name: str) -> tuple:
        return tuple(int(part) for part in re.findall(r"\d+", name))

    older = [name for name in release_tags() if key(name) < key(tag)]
    return max(older, key=key) if older else ""


def compare(ref: str | None = None, head: str | None = None) -> Drift:
    """What the pictures at `head` look like next to the ones `ref` shipped.

    `head` defaults to the working tree, which is the question a test run asks. Naming a
    ref instead asks it of a release that already happened — what did 0.2.5 change about
    what this tool looks like — which is what the website's per-release galleries are.
    """
    base = baseline_ref(ref)
    if head:
        at = head
    elif _git_ok("rev-parse", "--git-dir"):
        at = _git("rev-parse", "--short", "HEAD").strip()
    else:
        at = "working tree"

    changes: list[Change] = []
    totals: dict[str, dict[str, int]] = {}
    for surface in SURFACES:
        before = _pictures_at(base, surface.directory) if base else {}
        after = (_pictures_at(head, surface.directory) if head
                 else _pictures_now(surface.directory))
        counts = {"pictures": len(after), "changed": 0, "added": 0, "removed": 0}

        for name in sorted(set(before) | set(after)):
            was, now = before.get(name), after.get(name)
            if was == now:
                continue
            if was is None:
                status = "added"
            elif now is None:
                status = "removed"
            else:
                status = "changed"
            counts[status] += 1

            diff: list[str] = []
            moved_lines = 0
            if status == "changed":
                old_lines, new_lines = svg_to_lines(was), svg_to_lines(now)
                diff = list(difflib.unified_diff(
                    old_lines, new_lines, lineterm="", n=1,
                    fromfile=base or "before", tofile="working tree"))
                moved_lines = sum(
                    1 for line in diff[2:]
                    if line[:1] in "+-" and not line.startswith(("+++", "---")))

            changes.append(Change(surface, name, status, was or "", now or "",
                                  diff, moved_lines))
        totals[surface.key] = counts

    # Changed first, then added, then removed; and within "changed", the pictures whose
    # text actually moved before the ones that were only restyled.
    order = {"changed": 0, "added": 1, "removed": 2}
    changes.sort(key=lambda change: (order[change.status], change.restyled, change.name))
    return Drift(base, at, changes, totals)


# ── the report ───────────────────────────────────────────────────────────────────────


def _inline(svg: str, prefix: str) -> str:
    """One capture, ready to sit on a page beside another one.

    Rich's class names are global — two exports on one page fight over `terminal-r1` — so
    every one of them is namespaced. The `@font-face` rules go too: they point at a CDN,
    and a report about what changed locally should not reach the network to render.

    What replaces them is the point. Dropping the rule and leaving `font-family: Fira Code`
    behind left every capture drawn in whatever monospace the reader happens to have, and
    Fira Code has no icons — so every type marker in this report was a box, in both the
    before and the after, which is a report about how things look that could not show how
    they look. The face is the one `tools/shots.py` gives the website: `zmono`, embedded in
    the page below as base64. Colours are deliberately *not* touched here — the website
    rewrites them to CSS variables so a capture can be drawn in either theme, and a report
    whose whole subject is what changed has to show what the file actually says.
    """
    if "<svg" not in svg:
        return "<p class='broken'>not an SVG</p>"
    body = svg[svg.index("<svg"):svg.rindex("</svg>") + 6]
    body = re.sub(r"@font-face\s*\{[^}]*\}", "", body)
    # Both spellings Textual and Rich emit, matching `shots.clean`.
    body = body.replace('font-family: "Fira Code";', "font-family: 'zmono', monospace;")
    body = body.replace("font-family: Fira Code, monospace;",
                        "font-family: 'zmono', monospace;")
    body = re.sub(r"\bterminal-", f"{prefix}-terminal-", body)
    body = re.sub(r'<svg([^>]*?)\swidth="[\d.]+"', r"<svg\1", body, count=1)
    return re.sub(r'<svg([^>]*?)\sheight="[\d.]+"', r"<svg\1", body, count=1)


CSS = """
:root { color-scheme: dark; --bg:#0f1319; --panel:#171C24; --line:#2b3441;
        --ink:#d7dee9; --dim:#8a97a8; --ok:#61bc8d; --warn:#e0af68;
        --gone:#e06c75; --new:#7aa2f7; }
* { box-sizing: border-box; }
body { margin:0; padding:2rem 1.5rem 6rem; background:var(--bg); color:var(--ink);
       font:15px/1.55 ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; }
main { max-width: 1600px; margin: 0 auto; }
h1 { font-size:1.5rem; margin:0 0 .35rem; }
h2 { font-size:1.15rem; margin:3rem 0 .25rem; padding-top:1rem;
     border-top:1px solid var(--line); }
h3 { font-size:.95rem; margin:0; font-family:ui-monospace, monospace; font-weight:600; }
p.lede, p.note { color:var(--dim); margin:.2rem 0 0; }
p.note { font-size:.85rem; }
code { font-family:ui-monospace, SFMono-Regular, Menlo, monospace; font-size:.85em;
       background:var(--panel); border:1px solid var(--line); border-radius:4px;
       padding:.1em .35em; }
.counts { display:flex; flex-wrap:wrap; gap:.5rem; margin:1rem 0 0; padding:0; list-style:none; }
.counts li { background:var(--panel); border:1px solid var(--line); border-radius:6px;
             padding:.4rem .7rem; font-size:.85rem; }
.counts b { font-weight:600; }
.card { background:var(--panel); border:1px solid var(--line); border-radius:8px;
        margin:1.25rem 0; overflow:hidden;
        /* A release that restyles one footer changes 85 pictures, and the report then
           carries 170 inlined SVGs. Containment lets the browser skip laying out the
           ones nobody has scrolled to yet, which is the difference between a page that
           opens and a page that hangs. */
        content-visibility:auto; contain-intrinsic-size:auto 520px; }
.head { display:flex; align-items:center; gap:.75rem; flex-wrap:wrap;
        padding:.7rem .9rem; border-bottom:1px solid var(--line); }
.tag { font-size:.72rem; letter-spacing:.04em; text-transform:uppercase;
       border-radius:99px; padding:.15rem .55rem; border:1px solid currentColor; }
.tag.changed { color:var(--warn); } .tag.added { color:var(--new); }
.tag.removed { color:var(--gone); } .tag.restyled { color:var(--dim); }
.pair { display:grid; grid-template-columns:1fr 1fr; gap:1px; background:var(--line); }
.pair.solo { grid-template-columns:1fr; }
.side { background:var(--panel); padding:.8rem; min-width:0; }
.side > figcaption { font-size:.78rem; color:var(--dim); margin-bottom:.45rem;
                     font-family:ui-monospace, monospace; }
.side svg { width:100%; height:auto; display:block; border-radius:4px; }
.side.empty { display:flex; align-items:center; justify-content:center; color:var(--dim);
              font-size:.85rem; min-height:120px; }
details { border-top:1px solid var(--line); }
summary { cursor:pointer; padding:.55rem .9rem; font-size:.82rem; color:var(--dim); }
pre { margin:0; padding:.8rem .9rem; overflow-x:auto; background:var(--bg);
      font-family:ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size:.78rem; line-height:1.5; }
pre i { font-style:normal; display:block; white-space:pre; }
pre i.plus { color:var(--ok); } pre i.minus { color:var(--gone); }
pre i.at { color:var(--dim); }
@media (max-width: 900px) { .pair { grid-template-columns:1fr; } }
"""


def _diff_html(diff: list[str]) -> str:
    rows = []
    for line in diff[2:]:
        kind = ("plus" if line.startswith("+") else "minus" if line.startswith("-")
                else "at" if line.startswith("@@") else "")
        rows.append(f"<i class='{kind}'>{html_mod.escape(line) or '&nbsp;'}</i>")
    return "<pre>" + "".join(rows) + "</pre>"


def _card_html(change: Change, index: int) -> str:
    label = "restyled" if change.restyled else change.status
    detail = {
        "changed": f"{change.lines_changed} line{'s' if change.lines_changed != 1 else ''} moved",
        "restyled": "same text, different rendering",
        "added": "new since the last release",
        "removed": "gone since the last release",
    }[label]

    sides = []
    if change.before:
        sides.append(f"<figure class='side'><figcaption>before</figcaption>"
                     f"{_inline(change.before, f'b{index}')}</figure>")
    elif change.status == "added":
        sides.append("<div class='side empty'>did not exist</div>")
    if change.after:
        sides.append(f"<figure class='side'><figcaption>after</figcaption>"
                     f"{_inline(change.after, f'a{index}')}</figure>")
    elif change.status == "removed":
        sides.append("<div class='side empty'>no longer captured</div>")

    body = _diff_html(change.diff) if change.diff else ""
    return f"""<article class="card" id="{html_mod.escape(change.surface.key)}-{html_mod.escape(change.name)}">
  <div class="head">
    <h3>{html_mod.escape(change.name)}</h3>
    <span class="tag {label}">{label}</span>
    <span class="note" style="color:var(--dim);font-size:.82rem">{detail}</span>
  </div>
  <div class="pair{' solo' if len(sides) == 1 else ''}">{''.join(sides)}</div>
  {f'<details><summary>what the text says now</summary>{body}</details>' if body else ''}
</article>"""


def font_face() -> str:
    """The subset Nerd Font, base64 into the page.

    Embedded rather than linked for the reason every other page here embeds it: this report
    is written to a file and opened from disk, often on a machine that has no such font
    installed, and a screenshot report that renders its icons only for the person who
    already has the right font is a report that lies to everybody else.

    Missing font: no rule, and the captures fall back exactly as they did before. A report
    is worth writing without it.
    """
    if not FONT.exists():
        return ""
    encoded = base64.b64encode(FONT.read_bytes()).decode()
    return ("@font-face{font-family:'zmono';"
            f"src:url(data:font/woff2;base64,{encoded}) format('woff2');font-display:block;}}")


def report_html(drift: Drift) -> str:
    counts = []
    for surface in SURFACES:
        totals = drift.totals[surface.key]
        moved = totals["changed"] + totals["added"] + totals["removed"]
        counts.append(f"<li><b>{surface.label}</b> · {totals['pictures']} pictures · "
                      f"{moved} moved</li>")

    sections = []
    for index, surface in enumerate(SURFACES):
        changes = drift.by_surface(surface)
        cards = "".join(_card_html(change, index * 1000 + at)
                        for at, change in enumerate(changes))
        sections.append(f"""<section>
  <h2>{surface.label} — {len(changes)} changed</h2>
  <p class="note">{html_mod.escape(surface.note)}. Regenerate with
     <code>{html_mod.escape(surface.refresh)}</code>.</p>
  {cards or "<p class='lede'>Nothing moved.</p>"}
</section>""")

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Screenshot drift since {html_mod.escape(drift.baseline or 'the last release')}</title>
<style>{font_face()}{CSS}</style></head>
<body><main>
  <h1>What the screenshots look like now</h1>
  <p class="lede">Every committed capture at <code>{html_mod.escape(drift.head)}</code>,
     beside the one <code>{html_mod.escape(drift.baseline or '—')}</code> shipped.
     Before on the left, after on the right.</p>
  <ul class="counts">{''.join(counts)}</ul>
  {''.join(sections)}
</main></body></html>"""


def write_report(drift: Drift, where: Path = REPORT) -> Path:
    where.write_text(report_html(drift))
    return where


# ── what it says when it has run ─────────────────────────────────────────────────────


def summary_lines(drift: Drift) -> list[str]:
    """The two-to-four lines worth printing after a test run."""
    if drift.baseline is None:
        return ["screenshots: no release tag to compare against — skipped"]
    if not drift.moved:
        return [f"screenshots: unchanged since {drift.baseline}"]

    lines = [f"screenshots: changed since {drift.baseline}"]
    width = max(len(surface.label) for surface in SURFACES)
    for surface in SURFACES:
        totals = drift.totals[surface.key]
        parts = [f"{totals[kind]} {kind}" for kind in ("changed", "added", "removed")
                 if totals[kind]]
        if parts:
            restyled = sum(1 for change in drift.by_surface(surface) if change.restyled)
            tail = f" ({restyled} restyled only)" if restyled else ""
            lines.append(f"  {surface.label:<{width}} {totals['pictures']:>3} pictures · "
                         + " · ".join(parts) + tail)
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--since", metavar="REF",
                        help="compare against this tag instead of the last one")
    parser.add_argument("--open", action="store_true", dest="open_it",
                        help="open the report in a browser")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="print the comparison as JSON and write no report")
    parser.add_argument("--fail-on-drift", action="store_true",
                        help="exit 1 when anything moved (for a gate that wants one)")
    args = parser.parse_args(argv)

    drift = compare(args.since)

    if args.as_json:
        print(json.dumps({
            "baseline": drift.baseline,
            "head": drift.head,
            "totals": drift.totals,
            "changes": [{"surface": change.surface.key, "name": change.name,
                         "status": change.status, "restyled": change.restyled,
                         "lines_changed": change.lines_changed}
                        for change in drift.changes],
        }, indent=2))
        return 1 if (args.fail_on_drift and drift.moved) else 0

    for line in summary_lines(drift):
        print(line)

    if drift.moved:
        where = write_report(drift)
        print(f"  side by side → {where.relative_to(ROOT)}")
        if args.open_it:
            webbrowser.open(where.as_uri())

    return 1 if (args.fail_on_drift and drift.moved) else 0


if __name__ == "__main__":
    sys.exit(main())
