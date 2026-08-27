#!/usr/bin/env python
"""The design guide as one page, with an identifier on every rule.

`design/` is three files and fourteen hundred lines, which is the right shape for reading
in an editor beside the code and the wrong one for *pointing at*. "The bit about widths in
the table section" costs a round trip every time; `C-14` does not.

So this generates a single page from the three markdown files, numbering every rule as it
goes — `G-nn` for the foundations, `C-nn` for the CLI catalogue, `T-nn` for the TUI's —
with a sidebar, a filter, and an identifier you can click to copy. Nothing is written twice:
the files remain the source, and this is a view of them. Change a rule there and rerun.

    uv run python tools/design_guide.py            # writes docs/design.html
    uv run python tools/design_guide.py --out X    # somewhere else

**A rule is a thing you could disagree with.** That is what gets a number: a bullet in a
list, or a paragraph that opens in bold — `**Constraints** —`, `**No framework widget wears
the framework's theme.**` — which is how every normative statement in these files is
written. Prose that explains why is left unnumbered on purpose: numbering everything is the
same as numbering nothing.
"""

from __future__ import annotations

import argparse
import html
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DESIGN = ROOT / "design"

# The three files, in reading order, with the prefix each one's rules are numbered under.
# The order is the order somebody meets them: what the app is, then the two catalogues.
SOURCES = (
    ("G", "Foundations", "README.md",
     "The palette, the glyphs, the keys, and the two rules that carry most of it."),
    ("C", "The command line", "cli.md",
     "Every named part of the CLI's output — what it is for, and what breaks when it is "
     "built differently."),
    ("T", "The interface", "tui.md",
     "The frame, the three bodies, and every pane and modal that goes inside them."),
)


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def inline(text: str) -> str:
    """Markdown's inline forms, in the order that keeps them from eating each other.

    Code first, and its content is escaped and then *parked*: a backticked span holding
    `**` is a literal, and running the bold pass over it turns a code sample into markup.
    """
    parked: list[str] = []

    def park(match: re.Match) -> str:
        parked.append(f"<code>{html.escape(match.group(1))}</code>")
        return f"\x00{len(parked) - 1}\x00"

    text = re.sub(r"`([^`]+)`", park, html.escape(text))
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"(?<![*\w])\*([^*]+)\*(?!\w)", r"<em>\1</em>", text)
    return re.sub(r"\x00(\d+)\x00", lambda m: parked[int(m.group(1))], text)


class Doc:
    """One markdown file, turned into numbered HTML."""

    def __init__(self, prefix: str):
        self.prefix = prefix
        self.count = 0
        self.out: list[str] = []
        self.toc: list[tuple[int, str, str]] = []
        self.rules: list[tuple[str, str]] = []

    def rule_id(self) -> str:
        self.count += 1
        return f"{self.prefix}-{self.count:02d}"

    def numbered(self, body: str, tag: str, extra: str = "") -> str:
        """Wrap one rule with the identifier somebody will quote back at you."""
        rid = self.rule_id()
        # Kept for the index at the foot of the page: the first words are enough to find a
        # rule by eye once you have its number from somebody else.
        plain = re.sub(r"<[^>]+>", "", body)
        self.rules.append((rid, plain[:110]))
        chip = (f'<a class="rid" href="#{rid}" data-id="{rid}" title="copy {rid}">{rid}</a>')
        return f'<{tag} class="rule{extra}" id="{rid}">{chip}<span class="body">{body}</span></{tag}>'


def convert(text: str, prefix: str) -> Doc:
    """The markdown these files actually use, and nothing else.

    Headings, fenced code, pipe tables, dash lists with continuation lines, blockquotes,
    rules and paragraphs. Written here rather than pulled in because the input is three
    files this repository owns, and a dependency for that is a dependency to keep current.
    """
    doc = Doc(prefix)
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]

        if line.startswith("```"):
            block, index = [], index + 1
            while index < len(lines) and not lines[index].startswith("```"):
                block.append(lines[index])
                index += 1
            index += 1
            doc.out.append(f'<pre class="wire">{html.escape(chr(10).join(block))}</pre>')
            continue

        if line.startswith("|"):
            rows, index = [], index
            while index < len(lines) and lines[index].startswith("|"):
                rows.append(lines[index])
                index += 1
            doc.out.append(table(rows, doc))
            continue

        if match := re.match(r"^(#{1,4})\s+(.*)$", line):
            depth, title = len(match.group(1)), match.group(2)
            anchor = f"{prefix.lower()}-{slugify(title)}"
            if depth > 1:
                doc.toc.append((depth, anchor, re.sub(r"[`*]", "", title)))
            doc.out.append(f'<h{depth + 1} id="{anchor}">{inline(title)}'
                           f'<a class="anchor" href="#{anchor}">#</a></h{depth + 1}>')
            index += 1
            continue

        if line.startswith("> "):
            block, index = [], index
            while index < len(lines) and lines[index].startswith(">"):
                block.append(lines[index].lstrip("> ").rstrip())
                index += 1
            doc.out.append(f"<blockquote>{inline(' '.join(block))}</blockquote>")
            continue

        if line.strip() == "---":
            doc.out.append("<hr>")
            index += 1
            continue

        if re.match(r"^[-*]\s+|^\d+\.\s+", line):
            items, ordered = [], bool(re.match(r"^\d+\.", line))
            while index < len(lines) and (re.match(r"^[-*]\s+|^\d+\.\s+", lines[index])
                                          or (lines[index].startswith("  ")
                                              and lines[index].strip())):
                if re.match(r"^[-*]\s+|^\d+\.\s+", lines[index]):
                    items.append(re.sub(r"^([-*]|\d+\.)\s+", "", lines[index]))
                else:
                    items[-1] += " " + lines[index].strip()
                index += 1
            body = "".join(doc.numbered(inline(item), "li") for item in items)
            doc.out.append(f'<{"ol" if ordered else "ul"} class="rules">{body}</{"ol" if ordered else "ul"}>')
            continue

        if not line.strip():
            index += 1
            continue

        block, index = [], index
        while index < len(lines) and lines[index].strip() and not re.match(
                r"^(#{1,4}\s|```|\||>\s|[-*]\s|\d+\.\s|---$)", lines[index]):
            block.append(lines[index].strip())
            index += 1
        paragraph = inline(" ".join(block))
        # A paragraph that opens in bold is a rule; one that does not is the reasoning
        # behind one, and numbering it would make the numbers worth less.
        if paragraph.startswith("<strong>"):
            doc.out.append(doc.numbered(paragraph, "p"))
        else:
            doc.out.append(f"<p>{paragraph}</p>")
    return doc


def table(rows: list[str], doc: Doc) -> str:
    """A pipe table, with one identifier for the whole thing — a table is one decision."""
    cells = [[c.strip() for c in row.strip().strip("|").split("|")] for row in rows]
    head, body = cells[0], [r for r in cells[2:]] if len(cells) > 2 else []
    rid = doc.rule_id()
    doc.rules.append((rid, "table: " + " · ".join(head)))
    head_html = "".join(f"<th>{inline(c)}</th>" for c in head)
    body_html = "".join(
        "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row) + "</tr>" for row in body)
    chip = f'<a class="rid" href="#{rid}" data-id="{rid}" title="copy {rid}">{rid}</a>'
    return (f'<div class="tablewrap rule" id="{rid}">{chip}'
            f"<table><thead><tr>{head_html}</tr></thead><tbody>{body_html}</tbody></table></div>")


def build() -> str:
    parts, navs, counts = [], [], []
    for prefix, title, filename, blurb in SOURCES:
        doc = convert((DESIGN / filename).read_text(), prefix)
        counts.append((prefix, title, doc.count, filename))
        section = f"sec-{prefix.lower()}"
        parts.append(
            f'<section class="file" id="{section}">'
            f'<header class="filehead"><p class="kicker">{prefix}-nn · design/{filename}</p>'
            f"<h2>{html.escape(title)}</h2><p class=\"blurb\">{html.escape(blurb)}</p></header>"
            + "".join(doc.out) + "</section>")
        links = "".join(
            f'<a class="d{depth}" href="#{anchor}">{html.escape(name)}</a>'
            for depth, anchor, name in doc.toc)
        navs.append(f'<div class="navgroup"><a class="navhead" href="#{section}">'
                    f'<span class="pre">{prefix}</span>{html.escape(title)}</a>{links}</div>')

    tally = " · ".join(f"<b>{c}</b> {p}" for p, _t, c, _f in counts)
    return PAGE.format(nav="".join(navs), body="".join(parts), tally=tally,
                       total=sum(c for _p, _t, c, _f in counts))


PAGE = """<title>zcli-vsphere Design Guide</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&family=IBM+Plex+Sans:wght@400;500;600;700&display=swap">
<style>
:root {{
  --bar:#EBF1FA; --panel:#E3E6EC; --line:#C3CCDA; --raised:#D5DDE9;
  --ink:#333B45; --muted:#606C7C; --amber:#7D6000; --green:#006E46; --red:#B72926;
  --violet:#6F4D9F; --blue:#176298; --cyan:#006C6C;
  --sans:"IBM Plex Sans",ui-sans-serif,system-ui,sans-serif;
  --mono:"IBM Plex Mono",ui-monospace,SFMono-Regular,Menlo,monospace;
}}
@media (prefers-color-scheme: dark) {{
  :root:not([data-theme="light"]) {{
    --bar:#10141B; --panel:#171C24; --line:#2B333F; --raised:#1E242E;
    --ink:#CED6E0; --muted:#737E8C; --amber:#F0C24B; --green:#61BC8D; --red:#E4695E;
    --violet:#A98CD8; --blue:#6EA9DC; --cyan:#5FB6B6;
  }}
}}
:root[data-theme="dark"] {{
  --bar:#10141B; --panel:#171C24; --line:#2B333F; --raised:#1E242E;
  --ink:#CED6E0; --muted:#737E8C; --amber:#F0C24B; --green:#61BC8D; --red:#E4695E;
  --violet:#A98CD8; --blue:#6EA9DC; --cyan:#5FB6B6;
}}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bar); color:var(--ink); font-family:var(--sans);
  font-size:16px; line-height:1.6; -webkit-font-smoothing:antialiased; }}
a {{ color:var(--blue); }}
.shell {{ display:grid; grid-template-columns:262px minmax(0,1fr); gap:34px;
  max-width:1240px; margin:0 auto; padding:0 22px; }}
@media (max-width:900px) {{ .shell {{ grid-template-columns:minmax(0,1fr); gap:0; }}
  nav.side {{ position:static !important; height:auto !important; padding-top:8px !important; }} }}

nav.side {{ position:sticky; top:0; height:100vh; overflow-y:auto; padding:30px 0 40px;
  border-right:1px solid var(--line); }}
nav.side .brand {{ font-family:var(--mono); font-size:12px; letter-spacing:.13em;
  text-transform:uppercase; color:var(--muted); margin:0 0 14px; }}
#find {{ width:100%; font:inherit; font-size:13.5px; font-family:var(--mono);
  background:var(--panel); color:var(--ink); border:1px solid var(--line);
  border-radius:8px; padding:7px 10px; margin:0 0 18px; }}
#find:focus {{ outline:2px solid var(--amber); outline-offset:1px; }}
.navgroup {{ margin:0 0 18px; }}
.navhead {{ display:flex; gap:8px; align-items:baseline; font-weight:600; font-size:14.5px;
  color:var(--ink); text-decoration:none; margin:0 0 6px; }}
.navhead .pre {{ font-family:var(--mono); font-size:11px; color:var(--amber); }}
nav.side a.d2, nav.side a.d3 {{ display:block; font-size:13px; color:var(--muted);
  text-decoration:none; padding:2px 0 2px 12px; border-left:1px solid var(--line); }}
nav.side a.d3 {{ padding-left:24px; font-size:12.5px; }}
nav.side a.d2:hover, nav.side a.d3:hover {{ color:var(--ink); border-left-color:var(--amber); }}

main {{ padding:34px 0 120px; min-width:0; }}
header.top {{ border-bottom:1px solid var(--line); padding-bottom:22px; margin-bottom:8px; }}
.eyebrow {{ font-family:var(--mono); font-size:12px; letter-spacing:.14em; text-transform:uppercase;
  color:var(--muted); margin:0 0 10px; }}
h1 {{ font-size:clamp(28px,4vw,42px); line-height:1.08; margin:0 0 12px; font-weight:600;
  letter-spacing:-.02em; text-wrap:balance; }}
h1 em {{ font-style:normal; color:var(--amber); }}
.lede {{ max-width:68ch; color:var(--muted); margin:0 0 14px; font-size:16.5px; }}
.lede code {{ font-family:var(--mono); font-size:.88em; color:var(--ink); }}
.tally {{ font-family:var(--mono); font-size:13px; color:var(--muted); margin:0; }}
.tally b {{ color:var(--amber); }}

section.file {{ padding-top:26px; }}
.filehead {{ margin:34px 0 18px; padding:18px 20px; background:var(--panel);
  border:1px solid var(--line); border-radius:12px; }}
.kicker {{ font-family:var(--mono); font-size:11.5px; letter-spacing:.1em; text-transform:uppercase;
  color:var(--amber); margin:0 0 6px; }}
.filehead h2 {{ margin:0 0 6px; font-size:25px; font-weight:600; letter-spacing:-.02em; }}
.blurb {{ margin:0; color:var(--muted); font-size:14.5px; }}

h2, h3, h4, h5 {{ scroll-margin-top:20px; }}
main h2 {{ font-size:23px; margin:40px 0 10px; font-weight:600; letter-spacing:-.015em; }}
main h3 {{ font-size:19px; margin:34px 0 8px; font-weight:600; }}
main h4 {{ font-size:16px; margin:26px 0 6px; font-weight:600; color:var(--cyan); }}
main h5 {{ font-size:14.5px; margin:20px 0 6px; font-weight:600; color:var(--muted); }}
h3 code, h4 code, h5 code {{ font-family:var(--mono); font-size:.94em; color:var(--cyan); }}
.anchor {{ font-family:var(--mono); font-size:.6em; color:var(--line); text-decoration:none;
  margin-left:8px; vertical-align:middle; }}
h2:hover .anchor, h3:hover .anchor, h4:hover .anchor {{ color:var(--muted); }}

p {{ max-width:74ch; }}
code {{ font-family:var(--mono); font-size:.9em; }}
p code, li code, td code, blockquote code {{ background:var(--panel); border:1px solid var(--line);
  border-radius:4px; padding:0 4px; }}
pre.wire {{ font-family:var(--mono); font-size:12.5px; line-height:1.5; background:var(--panel);
  border:1px solid var(--line); border-radius:10px; padding:14px 16px; overflow-x:auto;
  color:var(--ink); }}
blockquote {{ margin:16px 0; padding:12px 18px; border-left:3px solid var(--amber);
  background:var(--panel); border-radius:0 10px 10px 0; color:var(--muted); max-width:74ch; }}
hr {{ border:0; border-top:1px solid var(--line); margin:34px 0; }}

ul.rules, ol.rules {{ list-style:none; margin:14px 0; padding:0; }}
.rule {{ position:relative; padding:9px 12px 9px 74px; border-radius:8px; margin:3px 0;
  max-width:none; }}
p.rule {{ max-width:none; padding-right:16px; }}
.rule .body {{ display:block; max-width:70ch; }}
.rule:target {{ background:var(--raised); box-shadow:inset 0 0 0 1px var(--amber); }}
.rule:hover {{ background:var(--panel); }}
a.rid {{ position:absolute; left:10px; top:10px; font-family:var(--mono); font-size:11.5px;
  font-weight:600; color:var(--muted); text-decoration:none; border:1px solid var(--line);
  border-radius:20px; padding:1px 8px; background:var(--bar); white-space:nowrap; }}
a.rid:hover {{ color:var(--amber); border-color:var(--amber); }}
a.rid.copied {{ color:var(--green); border-color:var(--green); }}

.tablewrap {{ overflow-x:auto; padding-left:74px; }}
table {{ border-collapse:collapse; font-size:14.5px; min-width:520px; }}
th, td {{ text-align:left; padding:8px 14px 8px 0; border-bottom:1px solid var(--line);
  vertical-align:top; }}
th {{ font-size:12px; text-transform:uppercase; letter-spacing:.08em; color:var(--muted);
  font-weight:600; }}
.hidden {{ display:none !important; }}
footer {{ margin-top:56px; padding-top:20px; border-top:1px solid var(--line);
  color:var(--muted); font-size:13.5px; max-width:78ch; }}
footer code {{ font-family:var(--mono); font-size:12.5px; }}
</style>

<div class="shell">
<nav class="side">
  <p class="brand">zcli-vsphere</p>
  <input id="find" type="search" placeholder="filter rules…" autocomplete="off">
  {nav}
</nav>

<main>
<header class="top">
  <p class="eyebrow">design · {total} numbered rules</p>
  <h1>Every rule, with a <em>number on it</em></h1>
  <p class="lede">The three files in <code>design/</code>, as one page. Each rule carries an
  identifier — click it to copy — so a change can be proposed as “<code>C-14</code>, make
  that a floor rather than a cap” instead of “the bit about widths in the table
  section”.</p>
  <p class="tally">{tally}</p>
</header>
{body}
<footer>
<p><strong>This page is generated.</strong> <code>design/README.md</code>,
<code>design/cli.md</code> and <code>design/tui.md</code> are the source; this is a view of
them, built by <code>tools/design_guide.py</code>. Change a rule there and rerun — a design
guide that has to be edited twice is one that disagrees with itself by the next release.</p>
<p><strong>What gets a number.</strong> A rule is a thing you could disagree with: a bullet,
or a paragraph that opens in bold. The prose between them explains <em>why</em> a rule is
what it is, and numbering that as well would make the numbers worth less. Numbers are
positional within a file, so inserting a rule renumbers what follows it — quote a number
with a few words and both of us stay found.</p>
</footer>
</main>
</div>

<script>
document.querySelectorAll("a.rid").forEach(chip => {{
  chip.addEventListener("click", event => {{
    event.preventDefault();
    const id = chip.dataset.id;
    history.replaceState(null, "", "#" + id);
    document.getElementById(id).scrollIntoView({{block:"center", behavior:"smooth"}});
    if (navigator.clipboard) navigator.clipboard.writeText(id).catch(() => {{}});
    chip.classList.add("copied");
    setTimeout(() => chip.classList.remove("copied"), 1100);
  }});
}});

const find = document.getElementById("find");
find.addEventListener("input", () => {{
  const q = find.value.trim().toLowerCase();
  document.querySelectorAll(".rule").forEach(rule => {{
    const hit = !q || rule.textContent.toLowerCase().includes(q);
    rule.classList.toggle("hidden", !hit);
  }});
  document.querySelectorAll("main h3, main h4, main h5, pre.wire, blockquote").forEach(el => {{
    el.classList.toggle("hidden", Boolean(q));
  }});
  document.querySelectorAll("main p:not(.rule):not(.lede):not(.tally):not(.blurb)")
    .forEach(el => el.classList.toggle("hidden", Boolean(q)));
}});
</script>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "design.html")
    args = parser.parse_args(argv)

    page = build()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(page)
    where = args.out.relative_to(ROOT) if args.out.is_relative_to(ROOT) else args.out
    print(f"wrote {where} · {len(page) // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
