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
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from shots import CLI_SHOTS, SNAPS  # noqa: E402
from shots import cli as cli_shot  # noqa: E402
from shots import tui as tui_shot  # noqa: E402
from site_data import PAGES, Case, Page  # noqa: E402
from testcount import counts  # noqa: E402

FONT = ROOT / "tools" / "assets" / "mono-nf.woff2"
OUT = ROOT / "docs" / "website"
BUNDLE = ROOT / "docs" / "index.html"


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
        panels.append(
            f'<div class="shot" data-surface="cli"{"" if tui else ""}>'
            + (f'<div class="cmdline">$ {html_mod.escape(case.command)}</div>'
               if case.command else "")
            + f"{cli}</div>")

    controls = ""
    if tabs:
        controls = (
            '<div class="surfaces" role="tablist">' + "".join(tabs)
            + '<span class="grow"></span>'
            + '<button class="wide" title="Wider view">⤢</button>'
            + "</div>")

    command = ""
    if case.command and not cli:
        command = f'<div class="cmdline standalone">$ {html_mod.escape(case.command)}</div>'

    return f"""<article class="case" id="{case.slug}">
      <h3>{html_mod.escape(case.title)}</h3>
      <div class="prose">{case.prose}</div>
      {command}
      {controls}
      <div class="shots">{''.join(panels)}</div>
      {f'<p class="note">{case.note}</p>' if case.note else ''}
    </article>"""


def page_html(page: Page) -> str:
    cases = "\n".join(case_html(page, case) for case in page.cases)
    return f"""<header class="page-head">
      <p class="eyebrow">{html_mod.escape(page.blurb)}</p>
      <h1>{html_mod.escape(page.title)}</h1>
      {page.intro}
    </header>
    {cases}
    {page.extra}"""


def nav_html(current: str, *, bundle: bool) -> str:
    out = []
    for page in PAGES:
        href = f"#{page.slug}" if bundle else (
            "index.html" if page.slug == "index" else f"{page.slug}.html")
        active = ' class="active"' if page.slug == current else ""
        out.append(
            f'<a data-page="{page.slug}" href="{href}"{active}>'
            f'<span>{html_mod.escape(page.title)}</span>'
            f'<em>{html_mod.escape(page.blurb)}</em></a>')
    return "\n".join(out)


CSS = """
:root {
  --bg:#0E1218; --panel:#141A22; --line:#232C38; --ink:#D7DEE8; --muted:#8794A5;
  --accent:#F0C24B; --cyan:#5FB6B6; --green:#61BC8D; --width:1180px;
}
*{box-sizing:border-box;}
html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);
  font:15px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;}
a{color:var(--cyan);text-decoration:none;} a:hover{text-decoration:underline;}
code,kbd{font-family:'zmono',ui-monospace,monospace;font-size:.9em;}
code{background:#1A212B;padding:.1em .35em;border-radius:4px;color:#CBD5E1;}
kbd{background:#222C3A;border:1px solid var(--line);border-bottom-width:2px;border-radius:5px;
  padding:.05em .4em;margin-left:.4em;color:var(--accent);font-size:.8em;}

/* The frame: a fixed rail, and a column that can be widened for the pictures. */
.layout{display:grid;grid-template-columns:280px minmax(0,1fr);min-height:100vh;}
.rail{border-right:1px solid var(--line);background:#10151C;padding:22px 0 40px;
  position:sticky;top:0;height:100vh;overflow-y:auto;}
.brand{padding:0 22px 18px;border-bottom:1px solid var(--line);margin-bottom:14px;}
.brand b{display:block;font-size:1.05rem;letter-spacing:.02em;}
.brand span{color:var(--muted);font-size:.82rem;}
.rail a{display:block;padding:9px 22px;color:var(--ink);border-left:2px solid transparent;}
.rail a em{display:block;color:var(--muted);font-style:normal;font-size:.78rem;line-height:1.35;}
.rail a:hover{background:#161D26;text-decoration:none;}
.rail a.active{border-left-color:var(--accent);background:#171F29;}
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
.tab{background:#1A212B;color:var(--muted);border:1px solid var(--line);
  border-bottom:none;border-radius:8px 8px 0 0;padding:7px 14px;cursor:pointer;
  font:inherit;font-size:.86rem;}
.tab[aria-selected="true"]{background:#0F141B;color:var(--accent);border-color:var(--accent);}
.tab:hover{color:var(--ink);}
.wide{background:none;border:1px solid var(--line);border-radius:8px;color:var(--muted);
  cursor:pointer;padding:5px 10px;font-size:.9rem;}
.wide:hover{color:var(--accent);border-color:var(--accent);}
.shots{border:1px solid var(--line);border-radius:0 10px 10px 10px;background:#0F141B;
  padding:14px;overflow-x:auto;}
.shot{display:none;} .shot.on{display:block;}
.shot svg{width:100%;height:auto;display:block;}
.cmdline{font-family:'zmono',monospace;font-size:.86rem;color:var(--green);
  padding:0 0 10px;white-space:pre-wrap;word-break:break-word;}
.cmdline.standalone{padding:10px 14px;background:#0F141B;border:1px solid var(--line);
  border-radius:10px;}

/* The reference cards come from the old page, where the tables were laid out for one
   fixed column. Here they have to survive a phone: the wrapper scrolls, the table does
   not force the page to. */
.ref{background:var(--panel);border:1px solid var(--line);border-radius:12px;
  padding:20px 24px;margin:0 0 24px;}
.ref h3{margin-bottom:.1em;}
.cmds,.keys,pre.term{overflow-x:auto;max-width:100%;}
pre.term{background:#0F141B;border:1px solid var(--line);border-radius:10px;
  padding:14px 16px;font-family:'zmono',monospace;font-size:.84rem;line-height:1.5;}
pre.term .g{color:var(--green);} pre.term .r{color:#E4695E;}
pre.term .m{color:var(--muted);} pre.term .y{color:var(--accent);}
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

.topbar{display:none;}
@media (max-width:900px){
  .layout{grid-template-columns:1fr;}
  .rail{position:static;height:auto;border-right:none;border-bottom:1px solid var(--line);}
  main{padding:22px 16px 60px;}
}
"""

JS = """
(function () {
  // Two tabs over one question. The TUI is selected first because it is what somebody
  // opens; the choice is remembered, because a reader comparing four use cases wants the
  // same surface on each rather than clicking twice per case.
  var KEY = 'zcli-surface';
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
  wire(document);
  window.__zcliApply = apply;
  window.__zcliSurface = saved;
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
  window.addEventListener('hashchange', function () {
    show((location.hash || '#index').slice(1));
  });
  show((location.hash || '#index').slice(1));
})();
"""


def font_face() -> str:
    encoded = base64.b64encode(FONT.read_bytes()).decode()
    return ("@font-face{font-family:'zmono';"
            f"src:url(data:font/woff2;base64,{encoded}) format('woff2');font-display:block;}}")


def shell(title: str, nav: str, body: str, *, standalone: bool, extra_js: str = "") -> str:
    """One page. `standalone` writes the CSS and JS inline, for the bundle."""
    head = (f"<style>{font_face()}{CSS}</style>" if standalone else
            '<link rel="stylesheet" href="assets/site.css">')
    tail = (f"<script>{JS}{extra_js}</script>" if standalone else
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
    <div class="brand"><b>zcli-vsphere</b>
      <span>{tests['unit']} unit tests · {tests['live read-only'] + tests['live mutating']} live</span></div>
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
    (assets / "site.css").write_text(font_face() + CSS)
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
