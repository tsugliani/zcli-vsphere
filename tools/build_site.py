#!/usr/bin/env python
"""Build the website: one page per section, plus a single-file bundle for publishing.

The old site was one `index.html` that scrolled through every feature. That was right at
four features and wrong at forty: a reader looking for "how do I find a VM by MAC" had to
know it was two thirds of the way down, and every screenshot on the page loaded whether it
was wanted or not.

So it is a set of pages now, written into `docs/website/`, each with its own nav entry —
and every use case carries *both* surfaces as two tabs over the same question. Pictures
come from where they always did: the TUI's from the snapshot suite, so a screen cannot
appear unless a test renders it, and the CLI's from `tools/cli_shots.py`.

Two builds from the same content:

* `docs/website/` — real files, one per section, for reading in a repository or serving.
* `docs/index.html` — the same thing in one file with hash routing, because a published
  artifact is a single document and relative links to sibling pages would not resolve.

Named `build_site` rather than `site` because `site` is a standard-library module, and
importing the wrong one gives an ImportError with nothing in it to explain itself.

    uv run python tools/build_site.py
"""

from __future__ import annotations

import base64
import html as html_mod
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from shots import CLI_SHOTS, SNAPS, cli_text  # noqa: E402
from shots import cli as cli_shot  # noqa: E402
from shots import tui as tui_shot  # noqa: E402
from site_data import PAGES, RELEASES, Case, Page  # noqa: E402
from testcount import counts  # noqa: E402

FONT = ROOT / "tools" / "assets" / "mono-nf.woff2"
OUT = ROOT / "docs" / "website"
BUNDLE = ROOT / "docs" / "index.html"


def _version() -> str:
    """The version this site describes, from the package rather than from a template.

    One source: `zcli_vsphere.__init__`. A number typed into a page is a number that is
    right until the next release and wrong afterwards.
    """
    import sys as _sys

    _sys.path.insert(0, str(ROOT))
    from zcli_vsphere import __version__

    return f"v{__version__}"


def missing() -> list[str]:
    """Every shot a use case names and the build cannot find."""
    gaps = []
    for page in PAGES:
        for case in page.cases:
            if case.tui and not (SNAPS / f"test_{case.tui}.svg").exists():
                gaps.append(f"{page.slug}/{case.slug}: no TUI snapshot {case.tui!r}")
            if case.cli and not (CLI_SHOTS / f"{case.cli}.svg").exists():
                gaps.append(f"{page.slug}/{case.slug}: no CLI capture {case.cli!r}")
    return gaps


# ── markup ───────────────────────────────────────────────────────────────────

def case_html(page: Page, case: Case) -> str:
    """One use case: the question, and both answers behind two tabs."""
    prefix = f"{page.slug}-{case.slug}"
    tui, cli = tui_shot(case.tui, f"{prefix}-t"), cli_shot(case.cli, f"{prefix}-c")
    # The CLI answer twice over, from one capture: as text and as the picture of it. The
    # text leads — it can be selected, copied, searched with the browser's own find and
    # re-wrapped on a phone, none of which a picture does — and the picture is a click
    # away for when exact layout is the point.
    text = cli_text(case.cli) if case.cli else ""
    tabs, panels = [], []

    if tui:
        tabs.append(
            '<button class="tab" data-surface="tui" aria-selected="true">TUI'
            + (f'<kbd>{html_mod.escape(case.keys)}</kbd>' if case.keys else "")
            + "</button>")
        panels.append(f'<div class="shot" data-surface="tui">{tui}</div>')
    if cli:
        selected = "false" if tui else "true"
        tabs.append(
            f'<button class="tab" data-surface="cli" aria-selected="{selected}">CLI</button>')
        # No command line above the picture: the capture carries `$ …` on its first line
        # now, and printing it twice reads as two different things.
        views = (f'<div class="cliview text on">{text}</div>'
                 f'<div class="cliview pic">{cli}</div>') if text else cli
        panels.append(f'<div class="shot" data-surface="cli">{views}</div>')

    controls = ""
    if tabs:
        swap = ('<button class="asimg" data-view="pic" aria-pressed="false" '
                'title="The same capture as a picture">picture</button>') if text else ""
        controls = (
            '<div class="surfaces" role="tablist">' + "".join(tabs)
            + '<span class="grow"></span>' + swap
            + '<button class="wide" title="Wider view">⤢</button>'
            + "</div>")

    command = ""
    if case.command and not cli:
        command = f'<div class="cmdline standalone">$ {html_mod.escape(case.command)}</div>'

    # The surface is on the article so the stylesheet can hide the text/picture swap while
    # the TUI tab is showing, where it would mean nothing.
    return f"""<article class="case" id="{case.slug}" data-surface="{'tui' if tui else 'cli'}">
      <h3>{html_mod.escape(case.title)}</h3>
      <div class="prose">{case.prose}</div>
      {command}
      {controls}
      <div class="shots">{''.join(panels)}</div>
      {f'<p class="note">{case.note}</p>' if case.note else ''}
    </article>"""


def _changelog_file() -> list[tuple[str, str, str]]:
    """(version, date, body html) for every section of CHANGELOG.md, newest first.

    Read rather than restated. A changelog that exists twice is one that disagrees with
    itself by the second release, and the copy people actually edit is the file.
    """
    from markdown_it import MarkdownIt

    text = (ROOT / "CHANGELOG.md").read_text()
    md = MarkdownIt()
    out = []
    for block in re.split(r"^## ", text, flags=re.M)[1:]:
        head, _, body = block.partition("\n")
        version = re.sub(r"[\[\]]", "", head.split("—")[0]).strip()
        date = head.split("—", 1)[1].strip() if "—" in head else ""
        if not body.strip():
            continue          # an empty [Unreleased] is not news
        out.append((version, date, md.render(body)))
    return out


def changelog_html() -> str:
    """The releases page: highlights with pictures, then the release's own entries."""
    highlights = {release.version: release for release in RELEASES}
    blocks = []
    for version, date, body in _changelog_file():
        release = highlights.get(version)
        page = Page(slug="changelog", title=version)
        shown = "".join(case_html(page, case) for case in (release.highlights if release
                                                           else ()))
        blocks.append(f"""<section class="release" id="v{version.replace('.', '-')}">
      <div class="relhead">
        <h2>{html_mod.escape(version)}</h2>
        <span class="reldate">{html_mod.escape(date)}</span>
      </div>
      {f'<p class="relhead-line">{html_mod.escape(release.headline)}</p>' if release else ''}
      {shown}
      <details class="relrest"{' open' if not shown else ''}>
        <summary>Everything in {html_mod.escape(version)}</summary>
        <div class="relbody">{body}</div>
      </details>
    </section>""")
    return "\n".join(blocks)


def page_html(page: Page) -> str:
    if page.slug == "changelog":
        return f"""<header class="page-head">
      <p class="eyebrow">{html_mod.escape(page.blurb)}</p>
      <h1>{html_mod.escape(page.title)}</h1>
      {page.intro}
    </header>
    {changelog_html()}"""

    cases = "\n".join(case_html(page, case) for case in page.cases)
    return f"""<header class="page-head">
      <p class="eyebrow">{html_mod.escape(page.blurb)}</p>
      <h1>{html_mod.escape(page.title)}</h1>
      {page.intro}
    </header>
    {cases}
    {page.extra}"""


def _href(slug: str, *, bundle: bool) -> str:
    if bundle:
        return f"#{slug}"
    return "index.html" if slug == "index" else f"{slug}.html"


def nav_html(current: str, *, bundle: bool) -> str:
    """Two levels: the topic, and the pages under it.

    A flat list of seventy entries is the same problem as one page of seventy sections.
    The children of the topic being read are shown; the rest stay folded, so the rail is
    a map rather than a wall.
    """
    here = next((page for page in PAGES if page.slug == current), None)
    open_topic = (here.parent or here.slug) if here else "index"

    out = ['<div class="search"><input id="q" type="search" placeholder="Search  /"'
           ' autocomplete="off" spellcheck="false"><div id="results" hidden></div></div>']
    for page in PAGES:
        if page.parent:
            continue
        active = " active" if page.slug == current else ""
        out.append(
            f'<a class="topic{active}" data-page="{page.slug}" '
            f'href="{_href(page.slug, bundle=bundle)}">'
            f'<span>{html_mod.escape(page.title)}</span>'
            + (f'<em>{html_mod.escape(page.blurb)}</em>' if page.blurb else "")
            + "</a>")
        children = [child for child in PAGES if child.parent == page.slug]
        if not children:
            continue
        shown = "" if page.slug == open_topic else " hidden"
        kids = "".join(
            f'<a class="child{" active" if child.slug == current else ""}" '
            f'data-page="{child.slug}" href="{_href(child.slug, bundle=bundle)}">'
            f"{html_mod.escape(child.title)}</a>"
            for child in children)
        out.append(f'<div class="kids" data-of="{page.slug}"{shown}>{kids}</div>')
    return "\n".join(out)


def search_index() -> str:
    """Every page's title, topic and text, as one array the page can search.

    Built here rather than fetched, because the published artifact is one file and cannot
    ask for anything. Tags and entities are stripped: what a reader types is words.
    """
    import json

    entries = []
    for page in PAGES:
        body = page_html(page)
        text = re.sub(r"<[^>]+>", " ", body)
        text = html_mod.unescape(text)
        text = re.sub(r"\s+", " ", text).strip()
        topic = next((p.title for p in PAGES if p.slug == page.parent), "")
        entries.append({
            "slug": page.slug,
            "title": page.title,
            "topic": topic,
            "blurb": page.blurb,
            # Enough to match on and to show a line of context, not the whole page: the
            # index is inlined and a megabyte of prose in a script tag helps nobody.
            "text": text[:1400],
        })
    return json.dumps(entries, separators=(",", ":"))


CSS = """
:root {
  --bg:#0e1218; --panel:#141a22; --line:#232c38; --ink:#d7dee8; --muted:#8794a5;
  --accent:#f0c24b; --cyan:#5fb6b6; --green:#61bc8d; --red:#e4695e; --blue:#6ea9dc;
  --violet:#a98cd8; --term-bg:#0f141b; --code-bg:#1a212b; --code-ink:#cbd5e1;
  --kbd-bg:#222c3a; --rail-bg:#10151c; --rail-hover:#161d26; --rail-active:#171f29;
  --width:1180px;
}
/* The light theme: one table. Every colour on this page reads a variable — including the
   ones inside the captures, which are rewritten to do so at build time by
   tools/theme_map.py — so a light site is this block and nothing else. No stylesheet
   twice, and no capture taken twice.

   The grounds are Catppuccin Latte's own, the same ones the app's light palette uses, so
   a picture of the tool sits on the page it is published on rather than on a page that
   merely also happens to be light. */
:root[data-theme='light'] {
  --bg:#e6e9ef; --panel:#eff1f5; --line:#bcc0cc; --ink:#4c4f69; --muted:#6c6f85;
  --accent:#986114; --cyan:#13787d; --green:#327d22; --red:#d20f39; --blue:#1e66f5;
  --violet:#8839ef; --term-bg:#eff1f5; --code-bg:#e6e9ef; --code-ink:#4c4f69;
  --kbd-bg:#dce0e8; --rail-bg:#e6e9ef; --rail-hover:#dce0e8; --rail-active:#dce0e8;
}
*{box-sizing:border-box;}
html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);
  font:15px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;}
a{color:var(--cyan);text-decoration:none;} a:hover{text-decoration:underline;}
code,kbd{font-family:'zmono',ui-monospace,monospace;font-size:.9em;}
code{background:var(--code-bg);padding:.1em .35em;border-radius:4px;color:var(--code-ink);}
kbd{background:var(--kbd-bg);border:1px solid var(--line);border-bottom-width:2px;border-radius:5px;
  padding:.05em .4em;margin-left:.4em;color:var(--accent);font-size:.8em;}

/* The frame: a fixed rail, and a column that can be widened for the pictures. */
.layout{display:grid;grid-template-columns:280px minmax(0,1fr);min-height:100vh;}
.rail{border-right:1px solid var(--line);background:var(--rail-bg);padding:22px 0 40px;
  position:sticky;top:0;height:100vh;overflow-y:auto;}
.brand{padding:0 22px 18px;border-bottom:1px solid var(--line);margin-bottom:14px;}
.brand b{display:block;font-size:1.05rem;letter-spacing:.02em;}
.brand span{color:var(--muted);font-size:.82rem;}
.rail a{display:block;padding:9px 22px;color:var(--ink);border-left:2px solid transparent;}
.rail a em{display:block;color:var(--muted);font-style:normal;font-size:.78rem;line-height:1.35;}
.rail a:hover{background:var(--rail-hover);text-decoration:none;}
.rail a.active{border-left-color:var(--accent);background:var(--rail-active);}
.rail a.active span{color:var(--accent);}

main{padding:34px 40px 90px;min-width:0;}
.wrap{max-width:var(--width);margin:0 auto;}
body.wide{--width:100%;}
body.full .rail{display:none;}
.eyebrow{color:var(--muted);text-transform:uppercase;letter-spacing:.09em;font-size:.72rem;margin:0;}
h1{font-size:1.9rem;margin:.2em 0 .4em;}
h3{font-size:1.15rem;margin:0 0 .3em;}
.page-head{margin-bottom:34px;padding-bottom:22px;border-bottom:1px solid var(--line);}
.page-head p{color:var(--muted);max-width:70ch;}
.prose{color:var(--muted);max-width:80ch;margin-bottom:14px;}
.prose em{color:var(--ink);font-style:normal;}
.note{color:var(--muted);font-size:.9rem;border-left:2px solid var(--line);
  padding-left:12px;margin-top:14px;max-width:80ch;}

.case{background:var(--panel);border:1px solid var(--line);border-radius:12px;
  padding:22px 24px 24px;margin:0 0 28px;}
.surfaces{display:flex;align-items:center;gap:8px;margin:16px 0 0;}
.grow{flex:1;}
.tab{background:var(--code-bg);color:var(--muted);border:1px solid var(--line);
  border-bottom:none;border-radius:8px 8px 0 0;padding:7px 14px;cursor:pointer;
  font:inherit;font-size:.86rem;}
.tab[aria-selected="true"]{background:var(--term-bg);color:var(--accent);border-color:var(--accent);}
.tab:hover{color:var(--ink);}
.wide{background:none;border:1px solid var(--line);border-radius:8px;color:var(--muted);
  cursor:pointer;padding:5px 10px;font-size:.9rem;}
.wide:hover{color:var(--accent);border-color:var(--accent);}
.shots{border:1px solid var(--line);border-radius:0 10px 10px 10px;background:var(--term-bg);
  padding:14px;overflow-x:auto;}
.shot{display:none;} .shot.on{display:block;}
.cliview{display:none;} .cliview.on{display:block;}
/* Inside the shot box the text needs no frame of its own: the box already is one. */
.shot pre.term{border:none;background:none;border-radius:0;padding:0;margin:0;}
.asimg{background:none;border:1px solid var(--line);border-radius:8px;color:var(--muted);
  cursor:pointer;padding:5px 10px;font:inherit;font-size:.8rem;}
.asimg:hover{color:var(--accent);border-color:var(--accent);}
.asimg[aria-pressed="true"]{color:var(--accent);border-color:var(--accent);}
.case:not([data-surface="cli"]) .asimg{display:none;}
.shot svg{width:100%;height:auto;display:block;}
.cmdline{font-family:'zmono',monospace;font-size:.86rem;color:var(--green);
  padding:0 0 10px;white-space:pre-wrap;word-break:break-word;}
.cmdline.standalone{padding:10px 14px;background:var(--term-bg);border:1px solid var(--line);
  border-radius:10px;}

/* The releases page. A release is a heading, the few things worth a picture, and then the
   whole entry from CHANGELOG.md folded away — the pictures are the news, the list is the
   record. */
.release{margin:0 0 46px;}
.relhead{display:flex;align-items:baseline;gap:12px;border-bottom:1px solid var(--line);
  padding-bottom:8px;margin-bottom:6px;}
.relhead h2{margin:0;font-size:1.5rem;color:var(--accent);}
.reldate{color:var(--muted);font-size:.84rem;}
.relhead-line{color:var(--ink);font-size:1.02rem;margin:0 0 22px;max-width:80ch;}
.relrest{border:1px solid var(--line);border-radius:12px;background:var(--panel);
  padding:0 22px;margin:8px 0 0;}
.relrest summary{cursor:pointer;padding:14px 0;color:var(--muted);font-size:.9rem;}
.relrest summary:hover{color:var(--accent);}
.relrest[open] summary{border-bottom:1px solid var(--line);margin-bottom:8px;}
.relbody{padding:0 0 18px;max-width:88ch;}
.relbody h3{font-size:.72rem;letter-spacing:.12em;text-transform:uppercase;
  color:var(--accent);margin:20px 0 6px;}
.relbody ul{margin:0;padding-left:20px;}
.relbody li{margin:0 0 12px;line-height:1.62;}
.relbody code{font-family:'zmono',monospace;font-size:.86em;color:var(--accent);}
.brand em{font-style:normal;color:var(--muted);font-weight:400;font-size:.86rem;}

/* The reference cards come from the old page, where the tables were laid out for one
   fixed column. Here they have to survive a phone: the wrapper scrolls, the table does
   not force the page to. */
.ref{background:var(--panel);border:1px solid var(--line);border-radius:12px;
  padding:20px 24px;margin:0 0 24px;}
.ref h3{margin-bottom:.1em;}
.cmds,.keys,pre.term{overflow-x:auto;max-width:100%;}
pre.term{background:var(--term-bg);border:1px solid var(--line);border-radius:10px;
  padding:14px 16px;font-family:'zmono',monospace;font-size:.84rem;line-height:1.5;}
pre.term .g{color:var(--green);} pre.term .r{color:var(--red);}
pre.term .m{color:var(--muted);} pre.term .y{color:var(--accent);}
/* Build numbers, in the blue the tool writes every build number in. */
pre.term .b{color:var(--blue);} pre.term .v{color:var(--violet);}
.theme-toggle{margin-top:10px;background:var(--rail-hover);color:var(--muted);
  border:1px solid var(--line);border-radius:6px;padding:.25em .6em;font:inherit;
  font-size:.78rem;cursor:pointer;}
.theme-toggle:hover{color:var(--ink);border-color:var(--muted);}
.aside{color:var(--muted);border-left:2px solid var(--line);padding-left:14px;max-width:80ch;}
table{border-collapse:collapse;width:100%;margin:14px 0;font-size:.9rem;}
td,th{border-top:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top;}
td:first-child{color:var(--accent);font-family:'zmono',monospace;font-size:.85rem;}
.keys{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:2px 24px;}
.keys div{display:flex;gap:10px;padding:4px 0;border-top:1px solid var(--line);}
.keys span{color:var(--muted);}
.keys-head{grid-column:1/-1;color:var(--accent);font-size:.78rem;text-transform:uppercase;
  letter-spacing:.08em;margin-top:14px;}
.keys-note{color:var(--muted);font-size:.86rem;}
.df{color:var(--muted);}

/* Two-level rail. The children of the topic being read are shown and the rest folded —
   seventy entries at once is the wall this rebuild exists to knock down. */
.rail a.topic{padding:9px 22px;}
.rail a.child{display:block;padding:5px 22px 5px 36px;color:var(--muted);
  font-size:.86rem;border-left:2px solid transparent;}
.rail a.child:hover{background:var(--rail-hover);color:var(--ink);text-decoration:none;}
.rail a.child.active{color:var(--accent);border-left-color:var(--accent);background:var(--rail-active);}
.kids{padding-bottom:6px;}

/* Search. `/` focuses it, the arrows walk the results, Enter opens one. */
.search{padding:0 16px 14px;position:relative;}
.search input{width:100%;background:var(--term-bg);border:1px solid var(--line);border-radius:8px;
  color:var(--ink);padding:7px 10px;font:inherit;font-size:.86rem;}
.search input:focus{outline:none;border-color:var(--accent);}
#results{position:absolute;left:16px;right:16px;top:40px;z-index:20;background:var(--term-bg);
  border:1px solid var(--accent);border-radius:8px;max-height:60vh;overflow-y:auto;
  box-shadow:0 12px 30px rgba(0,0,0,.5);}
#results a{display:block;padding:7px 12px;border-bottom:1px solid var(--line);}
#results a:last-child{border-bottom:none;}
#results a b{display:block;color:var(--ink);font-weight:600;font-size:.88rem;}
#results a em{display:block;color:var(--muted);font-style:normal;font-size:.78rem;}
#results a.on{background:var(--code-bg);}
#results a.on b{color:var(--accent);}
.hit{color:var(--accent);}
.empty{padding:10px 12px;color:var(--muted);font-size:.85rem;}

.topbar{display:none;}
@media (max-width:900px){
  .layout{grid-template-columns:1fr;}
  .rail{position:static;height:auto;border-right:none;border-bottom:1px solid var(--line);}
  main{padding:22px 16px 60px;}
}
"""

JS = """
(function () {
  // ── search ────────────────────────────────────────────────────────────────
  // Over titles first and text second, because somebody typing "mac" wants the page
  // about finding by MAC before every page that mentions one.
  var INDEX = window.__zcliIndex || [];
  var box = document.getElementById('q');
  var results = document.getElementById('results');
  var cursor = 0, shown = [];

  function score(entry, needle) {
    var title = entry.title.toLowerCase(), text = entry.text.toLowerCase();
    if (title === needle) return 100;
    if (title.indexOf(needle) === 0) return 80;
    if (title.indexOf(needle) !== -1) return 60;
    if ((entry.blurb || '').toLowerCase().indexOf(needle) !== -1) return 40;
    if (text.indexOf(needle) !== -1) return 20;
    return 0;
  }
  function context(entry, needle) {
    var at = entry.text.toLowerCase().indexOf(needle);
    if (at === -1) return entry.topic || entry.blurb || '';
    var from = Math.max(0, at - 40);
    return (from ? '…' : '') + entry.text.slice(from, at + needle.length + 60) + '…';
  }
  function draw() {
    if (!shown.length) {
      results.innerHTML = '<div class="empty">nothing matches</div>';
      results.hidden = false;
      return;
    }
    results.innerHTML = shown.map(function (item, index) {
      return '<a href="' + item.href + '" data-page="' + item.slug + '"' +
        (index === cursor ? ' class="on"' : '') + '><b>' + item.title + '</b>' +
        '<em>' + (item.topic ? item.topic + ' · ' : '') + item.context + '</em></a>';
    }).join('');
    results.hidden = false;
  }
  function search(text) {
    var needle = text.trim().toLowerCase();
    if (needle.length < 2) { results.hidden = true; shown = []; return; }
    shown = INDEX.map(function (entry) {
      return {
        slug: entry.slug, title: entry.title, topic: entry.topic,
        href: window.__zcliBundle ? '#' + entry.slug :
          (entry.slug === 'index' ? 'index.html' : entry.slug + '.html'),
        rank: score(entry, needle), context: context(entry, needle)
      };
    }).filter(function (item) { return item.rank > 0; })
      .sort(function (a, b) { return b.rank - a.rank; }).slice(0, 12);
    cursor = 0;
    draw();
  }
  if (box) {
    box.addEventListener('input', function () { search(box.value); });
    box.addEventListener('keydown', function (event) {
      if (event.key === 'Escape') { results.hidden = true; box.blur(); }
      if (!shown.length) return;
      if (event.key === 'ArrowDown') { cursor = (cursor + 1) % shown.length; draw(); event.preventDefault(); }
      if (event.key === 'ArrowUp') { cursor = (cursor - 1 + shown.length) % shown.length; draw(); event.preventDefault(); }
      if (event.key === 'Enter') {
        var pick = results.querySelectorAll('a')[cursor];
        if (pick) pick.click();
        event.preventDefault();
      }
    });
    document.addEventListener('keydown', function (event) {
      var typing = /^(INPUT|TEXTAREA)$/.test((event.target.tagName || ''));
      if (!typing && (event.key === '/' || (event.key === 'k' && (event.metaKey || event.ctrlKey)))) {
        box.focus(); box.select(); event.preventDefault();
      }
    });
    document.addEventListener('click', function (event) {
      if (!event.target.closest('.search')) results.hidden = true;
    });
  }
})();

(function () {
  // Two tabs over one question. The TUI is selected first because it is what somebody
  // opens; the choice is remembered, because a reader comparing four use cases wants the
  // same surface on each rather than clicking twice per case.
  var KEY = 'zcli-surface';
  var VIEW = 'zcli-cliview';
  function views(root, pic) {
    root.querySelectorAll('.case').forEach(function (item) {
      var button = item.querySelector('.asimg');
      if (!button) return;
      button.setAttribute('aria-pressed', String(pic));
      button.textContent = pic ? 'text' : 'picture';
      item.querySelectorAll('.cliview').forEach(function (view) {
        view.classList.toggle('on', view.classList.contains(pic ? 'pic' : 'text'));
      });
    });
  }
  function apply(root, surface) {
    root.querySelectorAll('.case').forEach(function (item) {
      var tabs = item.querySelectorAll('.tab');
      if (!tabs.length) return;
      var have = Array.prototype.map.call(tabs, function (t) { return t.dataset.surface; });
      var want = have.indexOf(surface) === -1 ? have[0] : surface;
      tabs.forEach(function (tab) {
        tab.setAttribute('aria-selected', String(tab.dataset.surface === want));
      });
      item.querySelectorAll('.shot').forEach(function (shot) {
        shot.classList.toggle('on', shot.dataset.surface === want);
      });
      item.dataset.surface = want;
    });
  }
  function wire(root) {
    root.addEventListener('click', function (event) {
      var tab = event.target.closest('.tab');
      if (tab) {
        var surface = tab.dataset.surface;
        try { localStorage.setItem(KEY, surface); } catch (e) {}
        apply(document, surface);
        return;
      }
      // The CLI answer as text or as a picture of the same capture. Remembered like the
      // surface, and applied to every case at once: a reader who wants selectable text
      // wants it on the next use case too.
      var swap = event.target.closest('.asimg');
      if (swap) {
        var pic = swap.getAttribute('aria-pressed') !== 'true';
        try { localStorage.setItem(VIEW, pic ? 'pic' : 'text'); } catch (e) {}
        views(document, pic);
        return;
      }
      var wide = event.target.closest('.wide');
      if (wide) {
        // Three widths rather than two: comfortable for reading, wide for a 200-column
        // capture, and full for when the picture is the whole point.
        var body = document.body;
        if (!body.classList.contains('wide')) body.classList.add('wide');
        else if (!body.classList.contains('full')) body.classList.add('full');
        else body.classList.remove('wide', 'full');
      }
    });
  }
  // `?surface=cli` picks the tab from the URL — which makes a link to "the CLI answer to
  // this question" possible, and gives the browser check something to drive without a
  // synthetic click.
  var asked = new URLSearchParams(location.search).get('surface');
  var saved = asked || 'tui';
  if (!asked) { try { saved = localStorage.getItem(KEY) || 'tui'; } catch (e) {} }
  apply(document, saved);
  // `?view=pic` for the same reason: a link that says "show me the picture" is a link
  // somebody will want to send.
  var view = new URLSearchParams(location.search).get('view');
  if (!view) { try { view = localStorage.getItem(VIEW) || 'text'; } catch (e) {} }
  views(document, view === 'pic');
  wire(document);
  window.__zcliApply = apply;
  window.__zcliSurface = saved;

  // ── light and dark ────────────────────────────────────────────────────────
  // One attribute on <html>; every colour on the page is a variable keyed off it,
  // including the ones inside the captures. Nothing is fetched and nothing is redrawn.
  var THEME = 'zcli-theme';
  function paint(name) {
    document.documentElement.dataset.theme = name;
    document.querySelectorAll('.theme-toggle').forEach(function (button) {
      button.textContent = name === 'light' ? '\u25D1 dark' : '\u25D0 light';
      button.setAttribute('aria-label', 'switch to the ' +
        (name === 'light' ? 'dark' : 'light') + ' theme');
    });
    try { localStorage.setItem(THEME, name); } catch (e) {}
  }
  // What the reader asked for, then what they chose last time, then what their system
  // says — the same order the tool itself resolves `--theme` in.
  var wanted = new URLSearchParams(location.search).get('theme');
  if (!wanted) { try { wanted = localStorage.getItem(THEME); } catch (e) {} }
  if (!wanted) {
    wanted = window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches
      ? 'light' : 'dark';
  }
  paint(wanted === 'light' ? 'light' : 'dark');
  document.addEventListener('click', function (event) {
    var button = event.target.closest && event.target.closest('.theme-toggle');
    if (!button) return;
    paint(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light');
  });
})();
"""

ROUTER = """
(function () {
  // The bundle is one file pretending to be several pages, because a published artifact
  // is a single document and a link to `find.html` beside it would not resolve.
  function show(slug) {
    var found = false;
    document.querySelectorAll('section[data-page]').forEach(function (page) {
      var on = page.dataset.page === slug;
      page.hidden = !on;
      found = found || on;
    });
    if (!found) { show('index'); return; }
    document.querySelectorAll('.rail a').forEach(function (link) {
      link.classList.toggle('active', link.dataset.page === slug);
    });
    window.scrollTo(0, 0);
    // The surface the page already settled on — which respects `?surface=` — rather than
    // re-reading the stored one, which overrode the URL and made a link to the CLI answer
    // land on the TUI tab.
    if (window.__zcliApply) window.__zcliApply(document, window.__zcliSurface || 'tui');
  }
  // Clicks are handled directly rather than through the hash. In the artifact viewer the
  // page runs inside a sandboxed frame where a `hashchange` may never arrive, and the
  // whole rail then looks dead — which is exactly how this was reported. The hash is
  // still updated, best effort, so a link to a page keeps working.
  document.addEventListener('click', function (event) {
    var link = event.target.closest('.rail a[data-page]');
    if (!link) return;
    event.preventDefault();
    show(link.dataset.page);
    try { history.replaceState(null, '', '#' + link.dataset.page); } catch (e) {}
  });
  window.addEventListener('hashchange', function () {
    show((location.hash || '#index').slice(1));
  });
  show((location.hash || '#index').slice(1));
})();
"""


def capture_colours() -> str:
    """The colour table the captures read, for the single-file bundle."""
    from shots import CLI_SHOTS, SNAPS, is_a_theme_picture
    from theme_map import variables_css

    return variables_css([path for path in [*sorted(CLI_SHOTS.glob("*.svg")),
                                            *sorted(CLI_SHOTS.glob("*.html")),
                                            *sorted(SNAPS.glob("*.svg"))]
                          if not is_a_theme_picture(path.stem)])


def font_face() -> str:
    encoded = base64.b64encode(FONT.read_bytes()).decode()
    return ("@font-face{font-family:'zmono';"
            f"src:url(data:font/woff2;base64,{encoded}) format('woff2');font-display:block;}}")


def shell(title: str, nav: str, body: str, *, standalone: bool, extra_js: str = "") -> str:
    """One page. `standalone` writes the CSS and JS inline, for the bundle."""
    head = (f"<style>{font_face()}{CSS}{capture_colours()}</style>" if standalone else
            '<link rel="stylesheet" href="assets/site.css">')
    # The index is written into the page rather than fetched: a published artifact is one
    # file and cannot ask for a second.
    boot = (f'<script>window.__zcliIndex={search_index()};'
            f"window.__zcliBundle={'true' if standalone else 'false'};</script>")
    tail = boot + (f"<script>{JS}{extra_js}</script>" if standalone else
                   '<script src="assets/site.js"></script>')
    tests = counts()
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html_mod.escape(title)} · zcli-vsphere</title>
{head}
</head><body>
<div class="layout">
  <nav class="rail">
    <div class="brand"><b>zcli-vsphere <em>{_version()}</em></b>
      <span>{tests['unit']} unit tests · {tests['live read-only'] + tests['live mutating']} live</span>
      <button class="theme-toggle" type="button">◐ light</button></div>
    {nav}
  </nav>
  <main><div class="wrap">{body}</div></main>
</div>
{tail}
</body></html>"""


def build() -> None:
    gaps = missing()
    if gaps:
        sys.exit("the site names shots that do not exist:\n  " + "\n  ".join(gaps))

    OUT.mkdir(parents=True, exist_ok=True)
    assets = OUT / "assets"
    assets.mkdir(exist_ok=True)
    # The captures' own colours, dark and light, scanned from the assets rather than
    # collected as pages render — so the table does not depend on the order the pages
    # happen to be built in, and the stylesheet can still be written first.
    from shots import CLI_SHOTS, SNAPS, is_a_theme_picture
    from theme_map import variables_css

    captured = [path for path in [*sorted(CLI_SHOTS.glob("*.svg")),
                                  *sorted(CLI_SHOTS.glob("*.html")),
                                  *sorted(SNAPS.glob("*.svg"))]
                if not is_a_theme_picture(path.stem)]
    colours = variables_css(captured)
    (assets / "site.css").write_text(font_face() + CSS + colours)
    (assets / "site.js").write_text(JS)

    # One file per page, for reading in the repository or serving as a static site.
    for page in PAGES:
        name = "index.html" if page.slug == "index" else f"{page.slug}.html"
        (OUT / name).write_text(
            shell(page.title, nav_html(page.slug, bundle=False), page_html(page),
                  standalone=False))
        print(f"wrote {OUT / name}")

    # And the same content in one file, for publishing.
    sections = "\n".join(
        f'<section data-page="{page.slug}"{"" if page.slug == "index" else " hidden"}>'
        f"{page_html(page)}</section>"
        for page in PAGES)
    BUNDLE.write_text(
        shell("zcli-vsphere", nav_html("index", bundle=True), sections,
              standalone=True, extra_js=ROUTER))
    print(f"wrote {BUNDLE} ({BUNDLE.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    if shutil.which("uv") is None:
        pass
    build()
