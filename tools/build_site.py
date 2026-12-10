#!/usr/bin/env python
"""Build the website: one page per section, plus a single-file bundle for publishing.

The old site was one `index.html` that scrolled through every feature. That was right at
four features and wrong at forty: a reader looking for "how do I find a VM by MAC" had to
know it was two thirds of the way down, and every screenshot on the page loaded whether it
was wanted or not.

So it is a set of pages now, written into `site/website/`, each with its own nav entry —
and every use case carries *both* surfaces as two tabs over the same question. Pictures
come from where they always did: the TUI's from the snapshot suite, so a screen cannot
appear unless a test renders it, and the CLI's from `tools/cli_shots.py`.

Two builds from the same content:

* `site/website/` — real files, one per section, for reading in a repository or serving.
* `site/index.html` — the same thing in one file with hash routing, because a published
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
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from shots import CLI_SHOTS, SNAPS, cli_text  # noqa: E402
from shots import cli as cli_shot  # noqa: E402
from shots import tui as tui_shot  # noqa: E402
from site_data import (  # noqa: E402
    MAIN_SLUG,
    PAGES,
    RELEASES,
    Case,
    Cast,
    Page,
    release_slug,
)
from testcount import counts  # noqa: E402

from zcli_vsphere.block_cells import paint_text, text_css  # noqa: E402

# In the package, not here: `--svg` embeds it too, and the tools do not ship.
FONT = ROOT / "zcli_vsphere" / "assets" / "mono-nf.woff2"
CONSOLE_SHOT = ROOT / "tools" / "assets" / "console-iso-mounted.png"
OUT = ROOT / "site" / "website"
BUNDLE = ROOT / "site" / "index.html"

# The screencasts are asciinema recordings, written by `tools/screencasts.py` beside the
# CLI captures, and replayed by asciinema-player — vendored, because the published bundle
# is one file behind a CSP that fetches nothing, and a page whose player comes from a CDN
# is a page that plays nothing there. The version is the file; upgrade by replacing it.
PLAYER = ROOT / "tools" / "assets" / "asciinema-player"
CASTS = OUT / "assets" / "casts"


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
        for cast in page.casts:
            if not (CASTS / f"{cast.file}.cast").exists():
                gaps.append(f"{page.slug}/{cast.slug}: no screencast {cast.file!r} — "
                            "record it with tools/screencasts.py")
    return gaps


# ── markup ───────────────────────────────────────────────────────────────────

def case_html(page: Page, case: Case) -> str:
    """One use case: the question, and both answers behind two tabs."""
    prefix = f"{page.slug}-{case.slug}"
    tui = tui_shot(case.tui, f"{prefix}-t")
    # The CLI answer is the text, and only the text. It can be selected, copied, searched
    # with the browser's own find, and — this is the part a picture cannot do — it is not
    # folded at the width somebody captured it at. A terminal wraps what does not fit; a
    # *capture* of a terminal has the wrapping baked in, and ten of these carried a last
    # column folded onto a line of its own. The pictures are still taken: the README embeds
    # seven of them and `svg_drift.py` compares all of them, both of which need an image.
    text = cli_text(case.cli) if case.cli else ""
    tabs, panels = [], []

    if tui:
        tabs.append(
            '<button class="tab" data-surface="tui" aria-selected="true">TUI'
            + (f'<kbd>{html_mod.escape(case.keys)}</kbd>' if case.keys else "")
            + "</button>")
        panels.append(f'<div class="shot" data-surface="tui">{tui}</div>')
    if text:
        selected = "false" if tui else "true"
        tabs.append(
            f'<button class="tab" data-surface="cli" aria-selected="{selected}">CLI</button>')
        # No command line above it: the capture carries `$ …` on its first line, and
        # printing it twice reads as two different things.
        panels.append(f'<div class="shot" data-surface="cli">{text}</div>')

    controls = ""
    if tabs:
        # The TUI capture is inlined, because that is what lets it follow the reader's
        # light or dark theme — an SVG inside an `<img>` is its own document and the page's
        # variables do not reach it — and because `site/index.html` is one file, where a
        # link to a sibling would not resolve. Inlining costs the one thing a reader
        # reasonably expects of a picture, which is to be able to open it on its own, so
        # the file is written beside the page and named here.
        open_link = (f'<a class="asimg" href="assets/tui/{case.tui}.svg" target="_blank" '
                     f'rel="noopener" title="Open this capture on its own">open</a>'
                     if tui and case.tui else "")
        controls = (
            '<div class="surfaces" role="tablist">' + "".join(tabs)
            + '<span class="grow"></span>' + open_link
            + '<button class="wide" aria-pressed="false" title="Wider view">⤢</button>'
            + "</div>")

    command = ""
    if case.command and not text:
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


def cast_html(page: Page, cast: Cast) -> str:
    """One screencast: the words, then the recording where a case would show its pictures.

    Not a `.case`: a case is two pictures behind two tabs and the page script drives those
    tabs by their surface. A cast is one surface in motion, so it wears the same frame — the
    panel, the tab strip, the widen button — under its own class, and carries the surface on
    the article the way a case does, because that is how the both-surfaces guard reads it.

    The player is created in the browser, when the article scrolls into view, from the
    `data-` attributes here: the multi-file site fetches the `.cast` file beside the page,
    and the bundle inlines it (see `_bundle_body`).
    """
    label = "TUI" if cast.surface == "tui" else "CLI"
    return f"""<article class="cast" id="{cast.slug}" data-surface="{cast.surface}">
      <h3>{html_mod.escape(cast.title)}</h3>
      <div class="prose">{cast.prose}</div>
      <div class="surfaces">
        <span class="surface">{label}<em>screencast</em></span>
        <span class="grow"></span>
        <a class="castfile" href="assets/casts/{cast.file}.cast" download
           title="Save the recording — asciinema play &lt;file&gt; replays it">cast file</a>
        <button class="wide" aria-pressed="false" title="Wider view">⤢</button>
      </div>
      <div class="shots player"><div class="cast-player" data-cast="assets/casts/{cast.file}.cast"
        data-poster="{html_mod.escape(cast.poster)}" data-autoplay="{'1' if cast.autoplay else '0'}"
        data-title="{html_mod.escape(cast.title)}"></div></div>
    </article>"""


def player_css() -> str:
    """The vendored player stylesheet, with its palettes taken out.

    The player ships nine terminal themes and a default, every one of them a table of hex
    colours. This site paints with variables and nothing else — that is what makes the light
    theme one CSS block — so the palettes come out and a `zcli` theme in `CSS` puts the
    site's own variables in their place. The build stops if a colour survives, which is how
    an upgrade of the player that adds one gets noticed.
    """
    css = (PLAYER / "asciinema-player.css").read_text()
    css = re.sub(r"\.asciinema-player-theme-[a-z0-9-]+[^{]*\{[^}]*\}", "", css)
    for literal, variable in (("#000000", "var(--term-bg)"), ("#ffffff", "var(--ink)"),
                              ("#000", "var(--term-bg)")):
        css = css.replace(literal, variable)
    # The loading spinner's ring: two greys the player draws before the first frame.
    css = re.sub(r"(border(?:-bottom-color)?\s*:[^;}]*?)#[0-9a-fA-F]{3,6}",
                 r"\1var(--line)", css)
    left = re.findall(r"#[0-9a-fA-F]{3,6}\b", css)
    if left:
        sys.exit(f"the player stylesheet still carries {len(left)} raw colours: {left[:4]}")
    return css


def player_js() -> str:
    return (PLAYER / "asciinema-player.min.js").read_text()


@cache
def _changelog_file() -> list[tuple[str, str, str]]:
    """(version, date, body html) for every section of CHANGELOG.md, newest first.

    Cached: it markdown-renders the whole changelog, and every release page asked for the
    lot to pick one section out of it.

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
        out.append((version, date, _repo_links(md.render(body))))
    return out


REPO_BLOB = "https://github.com/tsugliani/zcli-vsphere/blob/main/"
SITE_URL = "https://zcli-vsphere.tsugliani.fr/"
# The site's own address, now and from when Pages served `docs/` with the site under
# `website/`. A page links to another relatively, so neither ever appears on one.
OWN_SITE = re.compile(re.escape(SITE_URL)
                      + r"|https://tsugliani\.github\.io/zcli-vsphere/(?:website/)?")


def _repo_links(html: str) -> str:
    """Point a changelog link at a file in the repository at that file on GitHub.

    `[design/tui.md](design/tui.md)` is right in `CHANGELOG.md`, where it is read beside
    the file, and wrong on a release page, which sits in `site/website/` with no
    `design/` beside it: the link 404'd. Only a target that exists in the repository is
    rewritten, so a link to a page of the site or to anything absolute is left alone.

    The one absolute link rewritten is the site's own address (`SITE_URL`), which
    `CHANGELOG.md` has to use — on GitHub and in a release note, a relative
    `uc-export.html` is nothing. On the site it becomes a relative link to the page,
    which holds on any host: the 0.3.8 and 0.3.9 pages were frozen with the address from
    when Pages served `docs/`, under a `website/` that no longer exists.
    """
    def point(match: re.Match) -> str:
        target = match.group(1)
        if own := OWN_SITE.match(target):
            page = target[own.end():] or "index.html"
            if (OUT / page.split("#", 1)[0]).is_file():
                return f'href="{page}"'
        path = target.split("#", 1)[0]
        if (not path or re.match(r"[a-z][a-z0-9+.-]*:|/", target)
                or not (ROOT / path).exists()):
            return match.group(0)
        return f'href="{REPO_BLOB}{target}"'

    return re.sub(r'href="([^"]+)"', point, html)


# ── what's new: an index, and a page per release ─────────────────────────────────────
#
# One long scroll of every version was the shape the whole site was rebuilt out of. A
# reader who has just upgraded wants the version they upgraded *to*, and a version's
# pictures are its own — so each gets a page, and the parent is the way in.


@cache
def _drift_for(version: str) -> object | None:
    """What moved on screen in one release: the captures at its tag against the one before.

    `main` is the same question asked of the working tree, which is what makes cutting a
    release a rename rather than a new page. None when there is nothing to compare against
    — the first release, or a clone with no tags — and the page then says so rather than
    showing an empty gallery.
    """
    import svg_drift

    if version == "main":
        base = svg_drift.baseline_ref(None)
        return svg_drift.compare(base) if base else None

    tag = f"v{version}"
    if tag not in svg_drift.release_tags():
        return None
    previous = svg_drift.previous_tag(tag)
    return svg_drift.compare(previous, tag) if previous else None


# Three per surface. The whole set is the drift report's job — 99 pictures moved between
# 0.2.5 and 0.3.0, and a page carrying all of them is a page nobody scrolls to the end of.
# What is *new* comes first, then whatever moved most, because a caption change and a
# redesigned pane are not equally worth a reader's attention.
GALLERY_PER_SURFACE = 3


def _gallery_picks(drift) -> list[tuple[object, list]]:
    if drift is None:
        return []
    import svg_drift

    out = []
    for surface in svg_drift.SURFACES:
        if surface.derived:
            # A copy of a picture this gallery already shows. The drift report compares it
            # — a stale copy is a real defect — but a reader given the same screen twice,
            # once as itself and once as the README's copy of itself, learns to scroll past
            # the row rather than to read it.
            continue
        changes = [change for change in drift.by_surface(surface)
                   if change.after and change.status in ("added", "changed")]
        added = [change for change in changes if change.status == "added"]
        moved = sorted((change for change in changes if change.status == "changed"),
                       key=lambda change: -change.lines_changed)
        picks = (added + moved)[:GALLERY_PER_SURFACE]
        if picks:
            out.append((surface, picks))
    return out


def gallery_captures(version: str) -> list[str]:
    """Every capture this version's gallery will inline, as raw SVG.

    Wanted before any page is written: the stylesheet carries a variable per colour, it is
    written first, and a picture from three releases ago can hold a colour no current
    capture does.
    """
    return [change.after for _surface, picks in _gallery_picks(_drift_for(version))
            for change in picks]


def _capture_name(surface_key: str, filename: str) -> str:
    stem = filename.removesuffix(".svg")
    return stem.removeprefix("test_").replace("_", " ") if surface_key == "tui" else stem


def gallery_html(version: str, prefix: str) -> str:
    """The captures this release added or changed, as pictures rather than as a diff.

    The *after* only. This is a what's-new page, not the drift report: what a reader wants
    is the screen as it is now, with a word saying whether it is new or moved.
    """
    from shots import clean, is_a_theme_picture

    drift = _drift_for(version)
    picks = _gallery_picks(drift)
    if not picks:
        if drift is None:
            return ""
        return ('<p class="prose">Nothing this release changed shows up in a capture — '
                "the pictures are the same as the release before it.</p>")

    blocks = []
    for surface, changes in picks:
        cards = []
        for at, change in enumerate(changes):
            name = _capture_name(surface.key, change.name)
            body = clean(change.after, f"{prefix}-{surface.key}{at}",
                         themable=not is_a_theme_picture(change.name))
            label = "new" if change.status == "added" else "changed"
            cards.append(f"""<figure class="galshot">
        <figcaption><span class="galtag {label}">{label}</span>
          <code>{html_mod.escape(name)}</code></figcaption>
        {body}
      </figure>""")
        totals = drift.totals[surface.key]
        moved = totals["changed"] + totals["added"]
        more = (f" — {moved - len(changes)} more moved" if moved > len(changes) else "")
        plural = "s" if moved != 1 else ""
        blocks.append(f"""<section class="gallery">
      <h3>{html_mod.escape(surface.label)}
        <span class="galcount">{moved} capture{plural}{more}</span></h3>
      <div class="galgrid">{''.join(cards)}</div>
    </section>""")
    return "\n".join(blocks)


def changelog_index(page: Page) -> str:
    """The way in: the newest release in full, then a card per version.

    `[Unreleased]` is skipped here rather than filtered at the source: it is a real section
    of the file and the *main* page is what shows it. Treating it as the newest release put
    a version called "Unreleased" in the list and left the page with no pictures, because no
    `Release` carries highlights under that name.
    """
    entries = [entry for entry in _changelog_file() if entry[0][:1].isdigit()]
    highlights = {release.version: release for release in RELEASES}
    newest = entries[0] if entries else None

    cards = [f'<a class="relcard" href="{_href(MAIN_SLUG, bundle=False)}" '
             f'data-page="{MAIN_SLUG}">'
             f'<span class="relver">Current main branch</span>'
             f'<span class="reldate">not released yet</span>'
             f'<em>{html_mod.escape(_summary_line("main"))}</em></a>']
    for version, date, _body in entries:
        release = highlights.get(version)
        cards.append(
            f'<a class="relcard" href="{_href(release_slug(version), bundle=False)}" '
            f'data-page="{release_slug(version)}">'
            f'<span class="relver">v{html_mod.escape(version)}</span>'
            f'<span class="reldate">{html_mod.escape(date)}</span>'
            f'<em>{html_mod.escape(release.headline if release else "")}</em></a>')

    latest = ""
    if newest:
        version, date, _body = newest
        release = highlights.get(version)
        shown = "".join(case_html(Page(slug="changelog", title=version), case)
                        for case in (release.highlights if release else ()))
        latest = f"""<section class="release">
      <div class="relhead">
        <h2>The latest release — v{html_mod.escape(version)}</h2>
        <span class="reldate">{html_mod.escape(date)}</span>
      </div>
      {f'<p class="relhead-line">{html_mod.escape(release.headline)}</p>' if release else ''}
      {shown}
      <p class="prose"><a class="relmore" href="{_href(release_slug(version), bundle=False)}"
         data-page="{release_slug(version)}">Everything in v{html_mod.escape(version)} →</a></p>
    </section>"""

    return f"""{latest}
    <section class="release">
      <h2>Every release</h2>
      <div class="relcards">{''.join(cards)}</div>
    </section>"""


def _summary_line(version: str) -> str:
    """One line saying what moved on screen, for a card that has no headline of its own."""
    drift = _drift_for(version)
    if drift is None:
        return "nothing to compare against"
    moved = sum(totals["changed"] + totals["added"] + totals["removed"]
                for totals in drift.totals.values())
    if not moved:
        return "no captures have changed since the last release"
    return f"{moved} capture{'s' if moved != 1 else ''} new or changed"


def release_page_html(page: Page) -> str:
    """One version: what it is, the changes worth looking at, the gallery, then the file."""
    from site_data import MAIN_SLUG as _main

    is_main = page.slug == _main
    version = "main" if is_main else next(
        (release.version for release in RELEASES
         if release_slug(release.version) == page.slug), "")

    entries = {found: (date, body) for found, date, body in _changelog_file()}
    release = next((found for found in RELEASES if found.version == version), None)

    if is_main:
        date, body = entries.get("Unreleased", ("", ""))
        headline = ("What has landed on <code>main</code> since the last release. When one "
                    "is cut this becomes that version's page, unchanged.")
        title, label = "Current main branch", "Unreleased"
    else:
        date, body = entries.get(version, ("", ""))
        headline = html_mod.escape(release.headline) if release else ""
        title, label = f"v{version}", f"Released {date}" if date else ""

    shown = "".join(case_html(Page(slug=page.slug, title=title), case)
                    for case in (release.highlights if release else ()))

    return f"""<header class="page-head">
      <p class="eyebrow">{html_mod.escape(label)}</p>
      <h1>{html_mod.escape(title)}</h1>
      <div class="prose">{headline}</div>
    </header>
    {shown}
    {gallery_html(version, page.slug)}
    <details class="relrest"{' open' if not shown else ''}>
      <summary>Everything in {html_mod.escape(title)}</summary>
      <div class="relbody">{body or '<p>Nothing yet.</p>'}</div>
    </details>"""


@cache
def page_html(page: Page) -> str:
    """One page's body.

    Cached, like the three other reads in this file that cannot change inside one process:
    the search index renders every page to get its text, the bundle renders every page
    again for its section, and the per-page files render them a third time — the same HTML,
    built 352 times for 88 pages. `page_html.cache_clear()` for anything that needs it
    rebuilt, which matters in a test session rather than in a build.
    """
    if page.slug == "changelog":
        return f"""<header class="page-head">
      <p class="eyebrow">{html_mod.escape(page.blurb)}</p>
      <h1>{html_mod.escape(page.title)}</h1>
      {page.intro}
    </header>
    {changelog_index(page)}"""
    if page.parent == "changelog":
        return release_page_html(page)

    cases = "\n".join(case_html(page, case) for case in page.cases)
    if page.casts:
        cases = "\n".join([cases, *(cast_html(page, cast) for cast in page.casts)])
    if page.slug in SECTION_INDEXES:
        # A section's door lists what is behind it. Without this the page said what the
        # section was *for* and left the reader to find the rail — which is the one thing a
        # landing page has to do, and the reason the use cases page was reported as looking
        # empty.
        cases = children_html(page) + cases
    if page.slug in GALLERY_BUILDERS:
        # A gallery page's body is every capture of one surface, built here rather than
        # carried in `site_data` so reading 200 SVGs is a build-time cost, not one every
        # test pays on import. Cached with the rest of `page_html`.
        cases = GALLERY_BUILDERS[page.slug]() + cases
    if page.parent == "reference" and len(page.cases) > 3:
        # A chapter is long by design — that is what a chapter is — so it opens with what
        # is in it. Anchors, not links to other pages: the whole chapter is here, and the
        # rail's job is which chapter rather than which paragraph.
        contents = "".join(
            f'<a href="#{case.slug}">{html_mod.escape(case.title)}</a>'
            for case in page.cases)
        cases = f'<nav class="toc"><b>In this chapter</b>{contents}</nav>\n{cases}'
    if page.slug == "index":
        # The front page carries its own header — a hero rather than an eyebrow, a title
        # and a paragraph. A landing page that opens with the same furniture as page
        # thirty-one of a reference is a landing page nobody scrolls.
        return f"{page.intro}\n{cases}\n{page.extra}"
    return f"""<header class="page-head">
      <p class="eyebrow">{html_mod.escape(page.blurb)}</p>
      <h1>{html_mod.escape(page.title)}</h1>
      {page.intro}
    </header>
    {page.lead}
    {cases}
    {page.extra}"""


# The section pages that open with a list of what is under them. `changelog` is not here:
# it draws release cards of its own, with a date and a headline on each.
SECTION_INDEXES = ("use-cases", "reference", "about", "gallery")


def children_html(page: Page) -> str:
    """The pages under this one, as cards: the title, and the line that says what it is."""
    cards = "".join(
        f'<a class="pcard" data-page="{child.slug}" '
        f'href="{_href(child.slug, bundle=False)}">'
        f"<span>{html_mod.escape(child.title)}</span>"
        + (f"<em>{html_mod.escape(child.blurb)}</em>" if child.blurb else "")
        + "</a>"
        for child in PAGES if child.parent == page.slug)
    return f'<div class="pcards">{cards}</div>' if cards else ""


def _href(slug: str, *, bundle: bool) -> str:
    if bundle:
        return f"#{slug}"
    return "index.html" if slug == "index" else f"{slug}.html"


def _bigshot(caption: str, svg: str) -> str:
    """One capture at full content width, its caption above it."""
    return f'<figure class="bigshot"><figcaption>{caption}</figcaption>{svg}</figure>'


def _gallery_group(title: str, figures: list[str]) -> str:
    """A titled run of full-width captures — one command group, or one kind of screen."""
    unit = "capture" if len(figures) == 1 else "captures"
    return (f'<section class="gallery"><h3>{html_mod.escape(title)}'
            f' <span class="galcount">{len(figures)} {unit}</span></h3>'
            f'<div class="biggal">{"".join(figures)}</div></section>')


# Human names for the CLI command groups, in the order a reader meets the estate — the
# objects first, the environment plumbing last. A group not named here keeps its own word.
_CLI_GROUPS = {
    "vm": "Virtual machines", "host": "Hosts", "cluster": "Clusters",
    "datastore": "Datastores", "network": "Networks", "vsan": "vSAN",
    "template": "Templates", "vapp": "vApps", "snapshot": "Snapshots",
    "policy": "Storage policies", "find": "Search", "doctor": "Doctor",
    "env": "Environments",
}


def _cli_gallery() -> str:
    """Every CLI capture, grouped by the command it ran, each drawn full width."""
    import sys
    from pathlib import Path as _Path
    sys.path.insert(0, str(_Path(__file__).resolve().parent))
    from cli_shots import ADDRESS_OF_ZBOX_35, MAC_OF_ZBOX_35, SHOTS, _zbox35_identity

    # The find-by-address shots carry tokens the capture resolves from the estate; resolve
    # them here too so the caption reads the address the picture searched, not the token.
    address, mac = _zbox35_identity("zcli-qa")
    fill = {ADDRESS_OF_ZBOX_35: address, MAC_OF_ZBOX_35: mac}

    groups: dict[str, list[tuple[str, list]]] = {}
    for entry in SHOTS:
        groups.setdefault(entry[1][0], []).append((entry[0], entry[1]))
    order = ([g for g in _CLI_GROUPS if g in groups]
             + [g for g in sorted(groups) if g not in _CLI_GROUPS])

    out: list[str] = []
    n = 0
    for group in order:
        figures: list[str] = []
        for name, argv in groups[group]:
            n += 1
            svg = cli_shot(name, f"gc{n}")
            if not svg:
                continue
            command = "zcli-vsphere " + " ".join(fill.get(a, a) for a in argv)
            figures.append(_bigshot(f"<code>{html_mod.escape(command)}</code>", svg))
        if figures:
            out.append(_gallery_group(_CLI_GROUPS.get(group, group.title()), figures))
    return "".join(out)


# The kinds of screen, matched in order: the first bucket a name falls into wins, so the
# specific ones (a detail page, a vSAN screen) come before the general one (a pane).
_TUI_CATEGORIES = (
    ("Explorer & views", lambda s: s.startswith("explorer") or "_view" in s or "networks" in s),
    ("Detail pages", lambda s: s.startswith("detail")),
    ("vSAN", lambda s: "vsan" in s),
    ("Deploy & wizards", lambda s: "deploy" in s or "wizard" in s or s.startswith("add_") or "form" in s),
    ("Actions & overlays", lambda s: any(k in s for k in (
        "action", "overlay", "help", "palette", "modal", "confirm", "prompt",
        "screen]", "console", "picker"))),
    ("Panes", lambda s: "pane" in s),
    ("Environments", lambda s: s.startswith("env")),
)


def _pretty_tui(name: str) -> str:
    """A screen's name for its caption. A parametrised pane capture —
    ``every_pane_has_a_picture[detail.ActionScreen]`` — is named by its screen class,
    spaced at the capitals; anything else is its snapshot name, underscores to spaces."""
    bracket = re.search(r"\[[a-z]+\.([A-Za-z]+)\]", name)
    if bracket:
        return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", bracket.group(1))
    words = name.replace("_", " ")
    return words[:1].upper() + words[1:]


def _drawn_text(path: Path) -> str:
    """What a snapshot shows, as words: the characters inside its text runs, with the style
    block's class names and fills left out, so two exports of the same screen compare
    equal whatever Textual numbered their spans."""
    svg = path.read_text()
    body = svg[svg.find("</style>"):]
    return " ".join(re.sub(r"<[^>]+>", " ", body).replace("&#160;", " ").split())


def _tui_gallery() -> str:
    """Every rendered TUI snapshot, grouped by the kind of screen, each full width.

    The per-pane sweep — ``every_pane_has_a_picture[help.HelpScreen]`` — exists so no pane
    can ship without a picture, not so the gallery shows a pane twice: where a named
    snapshot draws exactly the same screen (the help overlay, the log viewer, the release
    pane, the settings pane), the sweep's copy is left out. Reported as "Help Screen and
    Help overlay look the same — is it normal to have both?" — it was not.
    """
    names = sorted(path.stem[len("test_"):] for path in SNAPS.glob("test_*.svg"))
    named_text = {_drawn_text(SNAPS / f"test_{nm}.svg")
                  for nm in names if not nm.startswith("every_pane_has_a_picture")}
    names = [nm for nm in names
             if not (nm.startswith("every_pane_has_a_picture")
                     and _drawn_text(SNAPS / f"test_{nm}.svg") in named_text)]
    seen: set[str] = set()
    out: list[str] = []
    n = 0
    for title, predicate in (*_TUI_CATEGORIES, ("More", lambda s: True)):
        members = [nm for nm in names if nm not in seen and predicate(nm)]
        seen.update(members)
        figures: list[str] = []
        for nm in members:
            n += 1
            svg = tui_shot(nm, f"gt{n}")
            if not svg:
                continue
            figures.append(_bigshot(html_mod.escape(_pretty_tui(nm)), svg))
        if figures:
            out.append(_gallery_group(title, figures))
    return "".join(out)


GALLERY_BUILDERS = {"gallery-cli": _cli_gallery, "gallery-tui": _tui_gallery}


def _bundle_body(page: Page) -> str:
    """A page's body for the single-file bundle.

    The gallery pages are trimmed here: the bundle already inlines every capture through the
    pages that own them, so the gallery's two hundred more would be ten megabytes of exact
    duplicates. In the one-file build they point at their standalone selves instead — the
    same thing the section doors already do with a `.html` link.
    """
    if page.slug in GALLERY_BUILDERS:
        return f"""<header class="page-head">
      <p class="eyebrow">{html_mod.escape(page.blurb)}</p>
      <h1>{html_mod.escape(page.title)}</h1>
      {page.intro}
    </header>
    <p class="galopen"><a href="{page.slug}.html">Open the full gallery &rarr;</a></p>"""
    body = page_html(page)
    if page.casts:
        # The recordings travel inside the file, gzipped and base64 in a script tag each
        # player points at — a minute of TUI redraws is 1.8 MB as text and 50 KB packed,
        # and a one-file page cannot fetch. `type="text/plain"` so the browser neither
        # runs nor renders it; the site script inflates it when the article scrolls in.
        import gzip

        for cast in page.casts:
            packed = base64.b64encode(
                gzip.compress((CASTS / f"{cast.file}.cast").read_bytes(), 9)).decode()
            body = body.replace(
                f'data-cast="assets/casts/{cast.file}.cast"',
                f'data-cast="assets/casts/{cast.file}.cast" data-inline="cast-{cast.file}"', 1)
            body += f'\n<script type="text/plain" id="cast-{cast.file}">{packed}</script>'
    return body


def nav_html(current: str, *, bundle: bool) -> str:
    """Two levels: the topic, and the pages under it.

    A flat list of seventy entries is the same problem as one page of seventy sections.
    The children of the topic being read are shown; the rest stay folded, so the rail is
    a map rather than a wall.

    `current` is empty for the shared asset: the rail is byte-for-byte the same on every
    page, and which entry is active — and which fold is open — is decided in the browser
    from `<body data-page>`. It used to be written into all ninety files, so adding one
    changelog page on a release changed every one of them. See `nav_js`.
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


@cache
def nav_js() -> str:
    """The rail, as one string every page loads instead of carrying.

    Same reasoning as the search index beside it: a release adds a changelog page, the
    rail gains a link to it, and with the rail written into each file that was a one-line
    change to ninety files — which buries the change actually made. The rail is chrome and
    identical everywhere; only *which* entry is active differs, and a browser can work
    that out from the page it is on.
    """
    import json

    return f"window.__zcliNav={json.dumps(nav_html('', bundle=False))};"


@cache
def search_index() -> str:
    """Every page's title, topic and text, as one array the page can search.

    Cached for the same reason as `page_html`: the asset and the one-file bundle each ask
    for it, and it renders all 88 pages to answer.

    Built here rather than fetched, because the published artifact is one file and cannot
    ask for anything. Tags and entities are stripped: what a reader types is words.
    """
    import json

    entries = []
    for page in PAGES:
        body = page_html(page)
        # A capture comes out first, whole. Stripping tags alone leaves the *contents* of
        # its `<style>` block behind — a screenful of `.terminal-r4 { fill: #333b45 }` —
        # which is not a word anybody types, crowds the 1400 characters that are, and put
        # a light-theme picture's raw colours into every page of the site through the
        # index rather than through the page that draws it.
        text = re.sub(r"<svg\b.*?</svg>", " ", body, flags=re.S)
        text = re.sub(r"<style\b.*?</style>", " ", text, flags=re.S)
        text = re.sub(r"<[^>]+>", " ", text)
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
  --bg:#e3e6ec; --panel:#ebf1fa; --line:#c3ccda; --ink:#333b45; --muted:#606c7c;
  --accent:#7d6000; --cyan:#006c6c; --green:#006e46; --red:#b72926; --blue:#176298; --violet:#6f4d9f;
  --term-bg:#e3e6ec; --code-bg:#d5dde9; --code-ink:#333b45; --kbd-bg:#ccd5e2;
  --rail-bg:#ebf1fa; --rail-hover:#d5dde9; --rail-active:#ccd5e2;
}
*{box-sizing:border-box;}
html,body{margin:0;padding:0;background:var(--bg);color:var(--ink);
  font:15px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;}
/* Never underlined. A link in a sentence is told apart by its colour and brightens on
   hover; a link that *is* a box — a card, a tile, a contents entry — behaves like the
   button it looks like, which is what the border and the lift below are for. */
a{color:var(--cyan);text-decoration:none;}
a:hover{color:var(--accent);}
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
.eyebrow{color:var(--muted);text-transform:uppercase;letter-spacing:.09em;font-size:.72rem;margin:0;}
h1{font-size:1.9rem;margin:.2em 0 .4em;}
h3{font-size:1.15rem;margin:0 0 .3em;}
.page-head{margin-bottom:34px;padding-bottom:22px;border-bottom:1px solid var(--line);}
.page-head p{color:var(--muted);}
/* No measure cap. Every one of these had one — 70ch, 80ch, 88ch, 66ch, 62ch — and
   the page's own column is 1180px, so a paragraph stopped two hundred pixels short of the
   card it was inside and the site read as though the text had been cut. The column is the
   measure; there is one of it, in `--width`, and it is the only place to change it. */
.prose{color:var(--muted);margin-bottom:14px;}
.prose em{color:var(--ink);font-style:normal;}
.note{color:var(--muted);font-size:.9rem;border-left:2px solid var(--line);
  padding-left:12px;margin-top:14px;}
/* The About disclaimer: prominent by design — a vibe-coded tool pointed at live
   infrastructure, offered with no warranty and no liability, said once and up front. */
.disclaimer{border:1px solid var(--accent);border-radius:12px;background:var(--panel);
  padding:16px 20px;margin:0 0 30px;}
.disclaimer p{margin:0;color:var(--ink);font-size:.95rem;line-height:1.55;}
.disclaimer strong{color:var(--ink);}

/* ── the front page ─────────────────────────────────────────────────────────
   A hero, a gallery of real captures, three columns and one call to action. Everything
   here is the front page's own: a reader who has not installed the tool needs a picture
   and a command, and the rest of the site is written for somebody who has. */
.hero{padding:46px 0 34px;border-bottom:1px solid var(--line);margin-bottom:34px;}
.hero h1{font-size:2.1rem;line-height:1.22;margin:10px 0 16px;max-width:22ch;}
.hero .lede{color:var(--muted);max-width:78ch;font-size:1.03rem;margin:0 0 24px;}
.hero .lede em{color:var(--ink);font-style:normal;}
.hero-cmd{display:inline-flex;align-items:center;gap:10px;background:var(--term-bg);
  border:1px solid var(--line);border-radius:10px;padding:11px 16px;font-family:'zmono',ui-monospace,monospace;
  font-size:.94rem;margin-bottom:22px;}
.hero-cmd span{color:var(--green);}
.hero-cmd code{color:var(--ink);background:none;padding:0;}
.hero-cmd em{color:var(--muted);font-style:normal;font-size:.82rem;font-family:inherit;}
.hero-note{color:var(--muted);font-size:.88rem;margin:-12px 0 20px;}
.hero-note a{color:var(--accent);}
.btns{display:flex;flex-wrap:wrap;gap:10px;}
.btn{display:inline-block;padding:10px 18px;border-radius:9px;border:1px solid var(--line);
  background:var(--panel);color:var(--ink);text-decoration:none;font-size:.94rem;}
.btn{transition:border-color .12s ease,background .12s ease,transform .12s ease;}
.btn:hover{border-color:var(--accent);background:var(--rail-active);color:var(--ink);
  transform:translateY(-1px);}
.btn.primary{background:var(--accent);border-color:var(--accent);color:#161b22;
  font-weight:600;}
.btn.primary:hover{filter:brightness(1.08);}

.toc{display:flex;flex-wrap:wrap;gap:8px 14px;align-items:baseline;background:var(--panel);
  border:1px solid var(--line);border-radius:12px;padding:16px 20px;margin:0 0 28px;}
.toc b{width:100%;font-size:.78rem;text-transform:uppercase;letter-spacing:.09em;
  color:var(--muted);font-weight:600;}
.toc a{color:var(--ink);font-size:.92rem;background:var(--code-bg);
  border:1px solid var(--line);border-radius:7px;padding:4px 10px;
  transition:border-color .12s ease,background .12s ease,color .12s ease;}
.toc a:hover{border-color:var(--accent);background:var(--rail-active);color:var(--ink);}

.pcards{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:14px;
  margin:0 0 32px;}
.pcard{display:block;background:var(--panel);border:1px solid var(--line);border-radius:12px;
  padding:16px 18px;text-decoration:none;color:var(--ink);}
.pcard{transition:border-color .12s ease,background .12s ease,transform .12s ease;}
.pcard:hover{border-color:var(--accent);background:var(--rail-active);
  transform:translateY(-1px);}
.pcard:hover span{color:var(--accent);}
.pcard span{display:block;font-weight:600;font-size:.98rem;margin-bottom:4px;}
.pcard em{display:block;color:var(--muted);font-style:normal;font-size:.86rem;
  line-height:1.45;}

.gallery{margin:0 0 38px;}
.gallery h2{font-size:1.15rem;margin:0 0 16px;}
.gtiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px;}
.gcard{display:block;background:var(--panel);border:1px solid var(--line);border-radius:12px;
  padding:12px 12px 16px;text-decoration:none;color:var(--ink);}
.gcard{transition:border-color .12s ease,background .12s ease,transform .12s ease;}
.gcard:hover{border-color:var(--accent);background:var(--rail-active);
  transform:translateY(-1px);}
.gcard:hover span{color:var(--accent);}
.gcard span{display:block;margin:12px 4px 2px;font-weight:600;font-size:.96rem;}
.gcard em{display:block;margin:0 4px;color:var(--muted);font-style:normal;font-size:.84rem;}
/* The capture is a thumbnail here: legible enough to recognise the shape of the screen,
   and the chapter it links to is where it is read. */
.gshot{overflow:hidden;border-radius:8px;background:var(--term-bg);}
.gshot svg{display:block;width:100%;height:auto;}

.cols{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:22px;
  margin:0 0 38px;}
.cols h3{margin:0 0 8px;font-size:1rem;}
.cols p{color:var(--muted);margin:0;font-size:.94rem;}
.cta{background:var(--panel);border:1px solid var(--line);border-radius:12px;
  padding:26px 26px 28px;margin-bottom:24px;}
.cta h2{margin:0 0 10px;font-size:1.25rem;}
.cta .prose{margin-bottom:18px;}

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
/* Pressed states are drawn, because a toggle that looks identical in both is a button
   people press twice to find out which one they are in. */
.wide[aria-pressed="true"]{color:var(--accent);border-color:var(--accent);}
.shots{border:1px solid var(--line);border-radius:0 10px 10px 10px;background:var(--term-bg);
  padding:14px;overflow-x:auto;}
.shot{display:none;} .shot.on{display:block;}
/* Inside the shot box the text needs no frame of its own: the box already is one. */
.shot pre.term{border:none;background:none;border-radius:0;padding:0;margin:0;}
/* A link, not a button: it opens the capture as a file, and middle-click and
   open-in-new-tab have to behave the way they do everywhere else. */
.asimg{background:none;border:1px solid var(--line);border-radius:8px;color:var(--muted);
  cursor:pointer;padding:5px 10px;font:inherit;font-size:.8rem;text-decoration:none;}
.asimg:hover{color:var(--accent);border-color:var(--accent);}
/* Only beside the picture it opens. The CLI tab has no picture to open. */
.case:not([data-surface="tui"]) .asimg{display:none;}
.shot svg{width:100%;height:auto;display:block;}
.cmdline{font-family:'zmono',monospace;font-size:.86rem;color:var(--green);
  padding:0 0 10px;white-space:pre-wrap;word-break:break-word;}

/* ── a screencast ────────────────────────────────────────────────────────────
   The same frame as a case — panel, tab strip, widen button — with the recording where
   the pictures would be. One tab, because one surface is what a recording shows; it is
   drawn selected so the strip reads the same as the one above a case. */
.cast{background:var(--panel);border:1px solid var(--line);border-radius:12px;
  padding:22px 24px 24px;margin:0 0 28px;}
.cast .surface{display:inline-flex;align-items:baseline;gap:8px;background:var(--term-bg);
  color:var(--accent);border:1px solid var(--accent);border-bottom:none;
  border-radius:8px 8px 0 0;padding:7px 14px;font-size:.86rem;}
.cast .surface em{color:var(--muted);font-style:normal;font-size:.78rem;}
.castfile{background:none;border:1px solid var(--line);border-radius:8px;color:var(--muted);
  cursor:pointer;padding:5px 10px;font:inherit;font-size:.8rem;text-decoration:none;}
.castfile:hover{color:var(--accent);border-color:var(--accent);}
.cast .shots.player{padding:0;overflow:hidden;}
.cast-player{min-height:240px;}
.cast-player .note{padding:14px;margin:0;border:none;}
/* The player reads its terminal palette from these. The recording carries the app's own
   colours — truecolor, baked in at capture time, like the pixels of a video — so what the
   theme decides is the frame around them: the ground, the sixteen ANSI slots the shell
   prompt uses, and the control bar. All of it from the site's variables, none of it a hex. */
.asciinema-player-theme-zcli{
  --term-color-foreground:var(--ink);--term-color-background:var(--term-bg);
  --term-color-0:var(--term-bg);--term-color-1:var(--red);--term-color-2:var(--green);
  --term-color-3:var(--accent);--term-color-4:var(--blue);--term-color-5:var(--violet);
  --term-color-6:var(--cyan);--term-color-7:var(--ink);--term-color-8:var(--muted);
  --term-color-9:var(--red);--term-color-10:var(--green);--term-color-11:var(--accent);
  --term-color-12:var(--blue);--term-color-13:var(--violet);--term-color-14:var(--cyan);
  --term-color-15:var(--ink);}
.ap-wrapper .ap-player{border-radius:0 10px 10px 10px;}
div.ap-wrapper:fullscreen{background-color:var(--term-bg);}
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
.relhead-line{color:var(--ink);font-size:1.02rem;margin:0 0 22px;}
.relrest{border:1px solid var(--line);border-radius:12px;background:var(--panel);
  padding:0 22px;margin:8px 0 0;}
.relrest summary{cursor:pointer;padding:14px 0;color:var(--muted);font-size:.9rem;}
.relrest summary:hover{color:var(--accent);}
.relrest[open] summary{border-bottom:1px solid var(--line);margin-bottom:8px;}
.relbody{padding:0 0 18px;}
.relbody h3{font-size:.72rem;letter-spacing:.12em;text-transform:uppercase;
  color:var(--accent);margin:20px 0 6px;}
.relbody ul{margin:0;padding-left:20px;}

/* The index is a list of versions, and each release has its own page. One long scroll of
   every version was the shape this whole site was rebuilt out of. */
.relcards{display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));}
.relcard{display:grid;grid-template-columns:auto 1fr;gap:2px 12px;text-decoration:none;
  border:1px solid var(--line);border-radius:12px;background:var(--panel);padding:14px 16px;}
.relcard{transition:border-color .12s ease,background .12s ease,transform .12s ease;}
.relcard:hover{border-color:var(--accent);background:var(--rail-active);
  transform:translateY(-1px);}
.relver{font-weight:600;color:var(--accent);font-size:1.02rem;}
.relcard .reldate{justify-self:end;align-self:center;}
.relcard em{grid-column:1/-1;font-style:normal;color:var(--muted);font-size:.86rem;
  line-height:1.45;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;
  overflow:hidden;}
.relmore{color:var(--accent);font-size:.94rem;}
.relmore:hover{filter:brightness(1.15);}

/* The gallery: what a release changed on screen, as the pictures rather than as a diff.
   Three per surface — the whole set is what `tools/svg_drift.py` writes, and 99 pictures
   moved between 0.2.5 and 0.3.0. */
.gallery{margin:0 0 34px;}
.gallery h3{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap;font-size:1.05rem;
  margin:0 0 12px;color:var(--ink);}
.galcount{color:var(--muted);font-size:.82rem;font-weight:400;}
.galgrid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));}
.galshot{margin:0;border:1px solid var(--line);border-radius:12px;background:var(--panel);
  padding:12px;min-width:0;
  /* A release page can carry six captures and the reader sees two. */
  content-visibility:auto;contain-intrinsic-size:auto 320px;}
.galshot figcaption{display:flex;align-items:center;gap:8px;margin:0 0 10px;
  font-size:.8rem;color:var(--muted);}
.galshot figcaption code{font-size:.8rem;}
.galshot svg{width:100%;height:auto;display:block;border-radius:8px;}
/* The Gallery pages: one capture per row, filling the content column, because the point
   of the page is to see the screen at size rather than recognise its shape. */
.biggal{display:flex;flex-direction:column;gap:26px;}
.bigshot{margin:0;border:1px solid var(--line);border-radius:12px;background:var(--panel);
  padding:16px;min-width:0;
  /* A gallery page carries a hundred captures and the reader sees two at a time. */
  content-visibility:auto;contain-intrinsic-size:auto 460px;}
.bigshot figcaption{margin:0 0 12px;font-size:.9rem;color:var(--muted);}
.bigshot figcaption code{font-size:.9rem;color:var(--ink);
  background:var(--code-bg);padding:2px 7px;border-radius:6px;}
.bigshot svg{width:100%;height:auto;display:block;border-radius:8px;}
.galtag{font-size:.68rem;letter-spacing:.06em;text-transform:uppercase;border-radius:99px;
  padding:2px 8px;border:1px solid currentColor;}
.galtag.new{color:var(--accent);}
.galtag.changed{color:var(--muted);}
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
/* A heading inside a reference card, for the one card that has three ways to do the same
   thing and has to say which is which. */
.ref h4{margin:22px 0 6px;font-size:.95rem;color:var(--ink);}
.ref h4 a{color:var(--accent);}
.ref h4:first-of-type{margin-top:8px;}
/* `color` explicitly, because a terminal block is written inside prose and prose is muted:
   without this the block inherited the grey this palette uses for a *comment*, so a
   hand-written example came out entirely the colour of its own comments — the commands
   included, and the `# …` spans then said nothing because everything already looked like
   them. Captures are unaffected: those carry their colours inline. */
pre.term{background:var(--term-bg);border:1px solid var(--line);border-radius:10px;
  color:var(--code-ink);
  padding:14px 16px;font-family:'zmono',monospace;font-size:.84rem;line-height:1.5;}
pre.term .g{color:var(--green);} pre.term .r{color:var(--red);}
pre.term .m{color:var(--muted);} pre.term .y{color:var(--accent);}
/* Build numbers, in the blue the tool writes every build number in. */
pre.term .b{color:var(--blue);} pre.term .v{color:var(--violet);}
/* Identifiers — a moref, a snapshot id — in the cyan the tool draws them in. */
pre.term .c{color:var(--cyan);}
.theme-toggle{margin-top:10px;background:var(--rail-hover);color:var(--muted);
  border:1px solid var(--line);border-radius:6px;padding:.25em .6em;font:inherit;
  font-size:.78rem;cursor:pointer;}
.theme-toggle:hover{color:var(--ink);border-color:var(--muted);}
.aside{color:var(--muted);border-left:2px solid var(--line);padding-left:14px;}
/* The generated command reference: one block per command, one section per namespace.
   Quiet on purpose — this is the half of a page somebody scans for a flag, so the type is
   small, the rules are hairlines, and the only colour is on what you type. */
.commands{margin-top:34px;}
.cmdhead{margin:0 0 6px;}
.commands .ns{margin:26px 0 0;}
.commands .ns h3{display:flex;align-items:baseline;gap:12px;margin:0 0 10px;
  padding-bottom:6px;border-bottom:1px solid var(--line);font-size:1rem;}
.commands .ns h3 code{color:var(--accent);font-size:1rem;}
.commands .ns .tally{color:var(--muted);font-size:.78rem;font-family:'zmono',monospace;}
.commands .cmd{margin:0 0 14px;padding:0 0 0 14px;border-left:2px solid var(--line);}
.commands .cmd h4{margin:0 0 2px;font-weight:500;font-size:.92rem;}
.commands .cmd h4 code{color:var(--ink);font-size:.92rem;}
.commands .cmd p{margin:0 0 6px;color:var(--muted);font-size:.88rem;}
table.params{width:100%;border-collapse:collapse;margin:0 0 4px;font-size:.82rem;}
table.params td{border:0;padding:2px 10px 2px 0;vertical-align:top;}
table.params td:first-child{color:var(--accent);white-space:nowrap;width:1%;}
table.params td.meta{color:var(--muted);font-family:'zmono',monospace;font-size:.76rem;
  white-space:nowrap;width:1%;}
/* A photograph of a terminal, rather than a capture of one: the guest console comes back
   from `vm screenshot` as a PNG, and there is no text in it to inline. Dark on both
   themes, because a VM's console is. */
img.console{display:block;width:100%;max-width:100%;margin:18px 0;border:1px solid var(--line);
  border-radius:8px;background:#000;}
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
  // ── the rail ──────────────────────────────────────────────────────────────
  // Injected rather than written into every page: the rail is identical everywhere and a
  // release adds a link to it, which used to be a one-line change to ninety files. Which
  // entry is active, and which fold is open, is decided here from `<body data-page>`.
  //
  // First thing in this file on purpose — the search below asks for `#q`, which lives
  // inside the rail.
  var railBox = document.querySelector('.rail');
  if (railBox && window.__zcliNav && !railBox.querySelector('.topic')) {
    railBox.insertAdjacentHTML('beforeend', window.__zcliNav);
    var slug = document.body.dataset.page || 'index';
    railBox.querySelectorAll('a[data-page]').forEach(function (link) {
      link.classList.toggle('active', link.dataset.page === slug);
    });
    var open = railBox.querySelector('.kids[data-of="' + slug + '"]');
    if (!open) {
      railBox.querySelectorAll('.kids').forEach(function (block) {
        if (block.querySelector('a[data-page="' + slug + '"]')) open = block;
      });
    }
    railBox.querySelectorAll('.kids').forEach(function (block) {
      block.hidden = block !== open;
    });
  }
})();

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
      var wide = event.target.closest('.wide');
      if (wide) {
        // A toggle, because that is what a button that looks like this is read as. It
        // used to cycle three widths — comfortable, wide, and a third that hid the
        // navigation rail — and the third one broke the page: the rail is the first
        // column of a grid whose width is declared in the grid, so hiding it left the
        // content beside a 280px hole. Nobody reported the third state as missing; it was
        // reported as a second click that breaks the layout, which is the same thing said
        // from the outside.
        var on = document.body.classList.toggle('wide');
        wide.setAttribute('aria-pressed', on ? 'true' : 'false');
        wide.title = on ? 'Normal width' : 'Wider view';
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

(function () {
  // ── the rail folds ────────────────────────────────────────────────────────
  // A section opens when you go to it and closes when you click it again. The rail is
  // rendered with one section open — the one you are reading — and that was the whole of
  // it: clicking the section you were already in reloaded the page you were already on
  // and left it open, so there was no way to close a section at all.
  var rail = document.querySelector('.rail');
  if (!rail) return;

  function blocks() { return rail.querySelectorAll('.kids'); }

  // Which fold belongs to a page: its own, or the one holding it as a child.
  function foldFor(slug) {
    var own = rail.querySelector('.kids[data-of="' + slug + '"]');
    if (own) return own;
    var holding = null;
    blocks().forEach(function (block) {
      if (block.querySelector('a[data-page="' + slug + '"]')) holding = block;
    });
    return holding;
  }

  // Called by the bundle's router as well, where nothing reloads and this is the only
  // thing that opens a section.
  window.__zcliRail = function (slug) {
    var open = foldFor(slug);
    blocks().forEach(function (block) { block.hidden = block !== open; });
  };

  rail.addEventListener('click', function (event) {
    var topic = event.target.closest('a.topic');
    if (!topic) return;
    var fold = rail.querySelector('.kids[data-of="' + topic.dataset.page + '"]');
    if (!fold) return;
    if (topic.classList.contains('active')) {
      // The page you are on: this click is about the rail, not about going anywhere.
      // Stopped here so the bundle's router — which listens on the document — does not
      // also treat it as navigation.
      event.preventDefault();
      event.stopPropagation();
      fold.hidden = !fold.hidden;
      return;
    }
    window.__zcliRail(topic.dataset.page);
  });
})();

(function () {
  // ── the screencasts ───────────────────────────────────────────────────────
  // A player is made when its article comes into view, not when the page loads: the
  // player measures the box it is given to fit the terminal to it, and in the bundle
  // every page but the first is display:none until the router shows it — a player made
  // there measures nothing and draws at the wrong size for good. The observer also
  // means a page with three recordings does not fetch three before the reader has
  // scrolled to one.
  var players = document.querySelectorAll('.cast-player');
  if (!players.length) return;

  // The bundle carries each recording inline, gzipped and base64, in a script tag the
  // article points at — 1.8 MB of terminal redraws is 50 KB compressed, and a
  // one-file page must carry everything it shows. The browser inflates it itself.
  function inflate(id) {
    if (typeof DecompressionStream === 'undefined') {
      return Promise.reject(new Error('no DecompressionStream'));
    }
    var raw = atob(document.getElementById(id).textContent.trim());
    var bytes = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
    var stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
    return new Response(stream).text();
  }
  function start(box) {
    if (box.dataset.ready || typeof AsciinemaPlayer === 'undefined') return;
    box.dataset.ready = '1';
    var auto = box.dataset.autoplay === '1';
    var options = {
      theme: 'zcli', fit: 'width', preload: true,
      terminalFontFamily: "'zmono', ui-monospace, monospace",
      poster: box.dataset.poster || 'npt:0:05',
      autoPlay: auto, loop: auto
    };
    if (box.dataset.inline) {
      inflate(box.dataset.inline).then(function (text) {
        AsciinemaPlayer.create({ data: text }, box, options);
      }, function () {
        box.innerHTML = '<p class="note">This browser cannot unpack the recording ' +
          'carried in this file; the multi-page site plays it.</p>';
      });
      return;
    }
    AsciinemaPlayer.create({ url: box.dataset.cast }, box, options);
  }
  if (!('IntersectionObserver' in window)) { players.forEach(start); return; }
  var seen = new IntersectionObserver(function (entries) {
    entries.forEach(function (entry) {
      if (!entry.isIntersecting) return;
      start(entry.target);
      seen.unobserve(entry.target);
    });
  }, { rootMargin: '200px' });
  players.forEach(function (box) { seen.observe(box); });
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
    if (window.__zcliRail) window.__zcliRail(slug);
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
    // Any link that names a page, not only the rail's: the release cards on the
    // what's-new index are page links sitting in the content.
    var link = event.target.closest('a[data-page]');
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


def counts_css() -> str:
    """The test count, as one rule in the stylesheet rather than a line in 88 pages.

    It is the same sentence on every page of a static site, so writing it into each of
    them meant that adding a single test rewrote all 88 files — one number, and a diff
    nobody can read past. The stylesheet is already one shared asset, and this is masthead
    chrome rather than page content, so it belongs where the rest of the chrome lives.
    The build book states the same figures as *text*, in one file, for anyone who needs to
    select or search them.
    """
    tests = counts()
    live = tests["live read-only"] + tests["live end-to-end"]
    return (".brand span.tests::after{content:'"
            f"{tests['unit']} unit tests · {live} live" "';}")


def version_css() -> str:
    """The version in the masthead, from the stylesheet rather than from the markup.

    Reported three times, and the third time with the diff attached: the version was
    written into every page's `<div class="brand">`, so cutting a release rewrote all
    ninety of them with a two-line change each — and a diff that touches everything hides
    the change actually made. It is the same fault the search index had, and it takes the
    same fix: masthead chrome belongs in the one asset every page already links, so a
    release now changes `assets/site.css` and nothing else.

    The build book states the version as *text*, in its own file, for anyone who needs to
    select or search it.
    """
    return f".brand em.version::after{{content:'{_version()}';}}"


def font_face() -> str:
    encoded = base64.b64encode(FONT.read_bytes()).decode()
    return ("@font-face{font-family:'zmono';"
            f"src:url(data:font/woff2;base64,{encoded}) format('woff2');font-display:block;}}")


def shell(title: str, nav: str, body: str, *, standalone: bool, extra_js: str = "",
          slug: str = "") -> str:
    """One page. `standalone` writes the CSS and JS inline, for the bundle."""
    # A bar in text — a capture's copyable twin, or output written into the prose — is
    # painted by the stylesheet, as a picture's is by its rectangles (`text_css`).
    body = paint_text(body)
    # The bundle is one file, so the link that opens a capture on its own has nothing to
    # resolve against — a published artifact has no `assets/` beside it. Hidden there
    # rather than built differently: one markup path, and the reader of the bundle still
    # has the picture, inline and themed, which is what they came for.
    # `.castfile` is hidden in the bundle for the same reason `.asimg` is: nothing beside
    # the one file for it to point at. The player's stylesheet travels with the page there
    # and is linked beside `site.css` otherwise.
    head = (f"<style>{font_face()}{CSS}{text_css()}{capture_colours()}{counts_css()}"
            f"{version_css()}"
            f".asimg,.castfile{{display:none;}}</style><style>{player_css()}</style>"
            if standalone else '<link rel="stylesheet" href="assets/site.css">'
            '<link rel="stylesheet" href="assets/asciinema-player.css">')
    # The bundle carries the search index inline, because a published artifact is one
    # file and cannot ask for a second. The multi-file site links it instead. It is by far
    # the largest thing on a page and byte-for-byte identical on all of them, so inlining
    # it meant every page held a copy of every other page's text: editing one sentence
    # rewrote all 88 files, and a diff that touches everything hides the change that was
    # actually made. It loads before `site.js`, which reads it as that file runs.
    boot = f"<script>window.__zcliBundle={'true' if standalone else 'false'};</script>"
    if standalone:
        # The bundle is one file and cannot ask for a second, so it carries both inline.
        boot = (f"<script>window.__zcliIndex={search_index()};</script>"
                + f"<script>{nav_js()}</script>" + boot)
    # The player before the site script, which looks for it when a recording scrolls in.
    tail = boot + (f"<script>{player_js()}</script><script>{JS}{extra_js}</script>"
                   if standalone else
                   '<script src="assets/nav.js"></script>'
                   '<script src="assets/search-index.js"></script>'
                   '<script src="assets/asciinema-player.min.js"></script>'
                   '<script src="assets/site.js"></script>')
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html_mod.escape(title)} · zcli-vsphere</title>
{head}
</head><body data-page="{html_mod.escape(slug)}">
<div class="layout">
  <nav class="rail">
    <div class="brand"><b>zcli-vsphere <em class="version"></em></b>
      <span class="tests"></span>
      <button class="theme-toggle" type="button">◐ light</button></div>
    {nav}
  </nav>
  <main><div class="wrap">{body}</div></main>
</div>
{tail}
</body></html>"""


def standalone(svg: str) -> str:
    """One capture as a file that can be opened on its own, icons and all.

    Inline in a page, a capture borrows two things from the page: the font, and the colour
    variables. Opened straight from disk it has neither, and Textual's export asks for Fira
    Code from a CDN — which needs the network to arrive at all and, when it does, is not the
    patched font. Every icon in the picture is a private-use codepoint that only a Nerd Font
    carries, so a VM read as an empty box.

    So the font travels with the file. It is the same 9 KB subset the site embeds, under the
    name the markup already uses, and the CDN faces come out — a file that cannot draw
    itself without a network is not one you can hand to somebody. Colours are left exactly
    as captured: there is no stylesheet here to define a variable, so the picture keeps the
    palette it was taken in.
    """
    from zcli_vsphere.svg_font import face

    embedded = face()
    from zcli_vsphere.block_cells import paint

    svg = paint(re.sub(r"@font-face\s*\{[^}]*\}", "", svg))
    svg = svg.replace('font-family: "Fira Code";', "font-family: 'zmono', monospace;")
    svg = svg.replace("font-family: Fira Code, monospace;", "font-family: 'zmono', monospace;")
    return svg.replace("<style>", f"<style>{embedded}", 1)


def _is_frozen_changelog(page) -> bool:
    """A released version's changelog page — historical, written once and never rewritten.

    Every page under the `changelog` topic except the live `changelog-main` (what has landed
    since the last release, which changes) and the `changelog` index (the rail of releases).
    """
    return page.parent == "changelog" and page.slug != "changelog-main"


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
    # A gallery inlines a capture *as that release shipped it*, read out of git — and a
    # colour that no current capture uses would otherwise have no variable declared for it,
    # which renders as nothing at all rather than as the wrong colour.
    from site_data import RELEASES as _releases

    historical = tuple(text for version in ("main", *(r.version for r in _releases))
                       for text in gallery_captures(version))
    # A frozen changelog page (see `_is_frozen_changelog`) is never rewritten, so a colour it
    # baked as a variable must stay declared even after the live capture that first produced
    # it has moved on — a composite amber that shifted when an estate metric moved, say —
    # or the page renders that element as nothing. Keep every variable the frozen pages
    # already on disk read, the same guarantee `historical` gives the release galleries.
    frozen_refs = tuple(
        f"#{hexval}"
        for page in sorted(OUT.glob("changelog-*.html"))
        if page.name != "changelog-main.html"
        for hexval in set(re.findall(r"var\(--c-([0-9a-f]{6})\)", page.read_text())))
    colours = variables_css(captured, historical + frozen_refs)
    (assets / "site.css").write_text(
        font_face() + CSS + text_css() + colours + counts_css() + version_css())
    (assets / "nav.js").write_text(nav_js())
    (assets / "site.js").write_text(JS)
    # The player, beside the recordings it replays. Its palettes are stripped on the way
    # (see `player_css`); the `zcli` theme in `site.css` is what it draws with.
    (assets / "asciinema-player.min.js").write_text(player_js())
    (assets / "asciinema-player.css").write_text(player_css())
    # One copy for the whole site, rather than one per page. See `shell`.
    (assets / "search-index.js").write_text(f"window.__zcliIndex={search_index()};")
    # The one photograph: `vm screenshot` of a lab console, on the ISO page. Taken by hand,
    # so it is a source and lives beside the font; the page used to reach `../img/` for
    # it, which is outside what Pages serves.
    (assets / CONSOLE_SHOT.name).write_bytes(CONSOLE_SHOT.read_bytes())

    # The TUI captures as files as well as inline, so `open` has something to open. Copied
    # rather than linked into the snapshot directory: `site/website/` is what gets served,
    # and a page that reaches up into `tests/` is a page that works here and nowhere else.
    tui_assets = assets / "tui"
    tui_assets.mkdir(exist_ok=True)
    # The release pages' highlights too: they render with the same `open` link, and with
    # only the pages' cases copied, sixteen of them opened a 404.
    wanted = {case.tui for page in PAGES for case in page.cases if case.tui}
    wanted |= {case.tui for release in RELEASES for case in release.highlights if case.tui}
    for stem in sorted(wanted):
        # `shots.tui` looks up `test_<name>.svg`; a case names the pane, not the test.
        source = SNAPS / f"test_{stem}.svg"
        if source.exists():
            (tui_assets / f"{stem}.svg").write_text(standalone(source.read_text()))
    print(f"wrote {len(wanted)} TUI captures to {tui_assets}")
    # And a capture no page opens any more goes, for the reason stale pages go below: one
    # was left from a retired chapter, still served, still carrying a font two versions old.
    for leftover in sorted(tui_assets.glob("*.svg")):
        if leftover.stem not in wanted:
            leftover.unlink()
            print(f"removed {leftover}")

    # Pages that used to exist and no longer do are removed rather than left behind. The
    # site is generated output, and a stale `find-lenses.html` sitting beside the current
    # pages is a page the search index does not know about, the rail does not link to, and
    # a reader can still land on from a bookmark or a search engine — with a nav rail on it
    # that leads back to a site with no such page in it.
    current = {"index.html"} | {f"{page.slug}.html" for page in PAGES}
    for stale in sorted(OUT.glob("*.html")):
        if stale.name not in current:
            stale.unlink()
            print(f"removed {stale}")

    # One file per page, for reading in the repository or serving as a static site.
    for page in PAGES:
        name = "index.html" if page.slug == "index" else f"{page.slug}.html"
        # A released version's changelog page is historical: its "what changed" gallery is a
        # fixed comparison of two old tags, so it is written once — at the release that
        # created it — and then frozen. Without this, adding a capture or evolving the page
        # template regenerates twenty-odd old release pages that nobody changed, which is
        # noise in every unrelated diff. `changelog-main` and the changelog index stay live.
        if _is_frozen_changelog(page) and (OUT / name).exists():
            # Frozen, except for links into the repository (`design/tui.md`): they resolve
            # beside `CHANGELOG.md` and nowhere on the site, so they were never right. And
            # except for bars, which every release page before 0.3.25 shipped stippled —
            # Rich left `░` to the font, which draws it as dots. Both rewrites touch those
            # and nothing else; the page stays the one it shipped as, the same pictures
            # with the same figures, drawn the way the terminal drew them. The same goes
            # for the text beside a picture, whose bars the font drew as well.
            from zcli_vsphere.block_cells import paint, paint_text

            frozen = (OUT / name).read_text()
            if (relinked := paint_text(paint(_repo_links(frozen)))) != frozen:
                (OUT / name).write_text(relinked)
                print(f"relinked {OUT / name}")
            continue
        (OUT / name).write_text(
            shell(page.title, "", page_html(page), standalone=False, slug=page.slug))
        print(f"wrote {OUT / name}")

    # And the same content in one file, for publishing.
    sections = "\n".join(
        f'<section data-page="{page.slug}"{"" if page.slug == "index" else " hidden"}>'
        f"{_bundle_body(page)}</section>"
        for page in PAGES)
    BUNDLE.write_text(
        shell("zcli-vsphere", nav_html("index", bundle=True), sections,
              standalone=True, extra_js=ROUTER, slug="index"))
    print(f"wrote {BUNDLE} ({BUNDLE.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    if shutil.which("uv") is None:
        pass
    build()
