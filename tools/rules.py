#!/usr/bin/env python
"""Every rule, where it is written, and the test that holds it — one generated page.

The project's §3 pattern is that a rule is a tool wired into something that always runs.
The inventory of those rules lived in four places — two "What holds this up" tables in
`design/`, the release rules in AGENTS.md, and a set of guard tests nothing lists — so
"every guardrail this application has" was a grep, and a grep is how a rule gets two
disagreeing homes. This walks both sides and writes the ledger:

* the **written** side: every guard named in a `What holds this up` table;
* the **held** side: every test whose docstring carries a `Holds: <file> §<section>`
  line, pointing at the document that states its rule.

`tests/test_rules.py` fails when a written rule names a test that does not exist, when a
`Holds:` line points at a section that does not, or when the committed page is stale. A
guard test with no `Holds:` line is listed as *held but unwritten* — a report rather than
a failure, because a guard may legitimately precede its prose.

    uv run python tools/rules.py            # writes docs/rules.html
    uv run python tools/rules.py --check    # says whether it is current
"""

from __future__ import annotations

import ast
import html
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "rules.html"

# The documents a rule may be written in. `Holds:` targets are validated against these.
DOCUMENTS = ("AGENTS.md", "CLAUDE.md", "design/README.md", "design/cli.md",
             "design/tui.md", "design/keys.md")


@dataclass(frozen=True)
class Guard:
    file: str          # tests/test_x.py
    name: str          # test function name
    summary: str       # first docstring line
    holds: tuple[str, ...]   # "design/keys.md §Context keys", possibly several


def guard_tests() -> list[Guard]:
    """Every test in the suite, with any `Holds:` lines its docstring carries."""
    out = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            if not node.name.startswith("test_"):
                continue
            doc = ast.get_docstring(node) or ""
            holds = tuple(m.strip() for m in re.findall(r"Holds:\s*(.+)", doc))
            summary = doc.splitlines()[0].strip() if doc else ""
            out.append(Guard(file=f"tests/{path.name}", name=node.name,
                             summary=summary, holds=holds))
    return out


def written_guards() -> list[tuple[str, str, str]]:
    """`(test_name, fails_when, document)` for every row of a What-holds-this-up table."""
    rows = []
    for name in ("design/README.md", "design/keys.md"):
        text = (ROOT / name).read_text()
        if "## What holds this up" not in text:
            continue
        table = text.split("## What holds this up")[1]
        for match in re.finditer(r"\|\s*`(test_\w+)`[^|]*\|\s*([^|]+)\|", table):
            rows.append((match.group(1), match.group(2).strip(), name))
    return rows


def section_exists(target: str) -> bool:
    """`design/keys.md §Context keys` names a real heading in a real file."""
    if "§" not in target:
        return False
    file_part, section = (piece.strip() for piece in target.split("§", 1))
    if file_part not in DOCUMENTS:
        return False
    text = (ROOT / file_part).read_text()
    return any(section in line for line in text.splitlines()
               if line.startswith("#"))


def page(guards: list[Guard], written: list[tuple[str, str, str]]) -> str:
    by_name = {guard.name: guard for guard in guards}
    held = [guard for guard in guards if guard.holds]

    def esc(text: str) -> str:
        return html.escape(text, quote=False)

    rows_written = []
    for name, fails_when, document in sorted(written):
        guard = by_name.get(name)
        state = guard.file if guard else "MISSING — no such test"
        rows_written.append(
            f"<tr><td><code>{esc(name)}</code></td><td>{esc(fails_when)}</td>"
            f"<td>{esc(document)}</td><td>{esc(state)}</td></tr>")

    rows_held = []
    for guard in sorted(held, key=lambda g: (g.holds[0], g.name)):
        targets = "<br>".join(esc(t) for t in guard.holds)
        rows_held.append(
            f"<tr><td>{targets}</td><td><code>{esc(guard.name)}</code></td>"
            f"<td>{esc(guard.summary)}</td></tr>")

    written_names = {name for name, _w, _d in written}
    # The report-only remainder: meta-guards by name shape, not yet written anywhere.
    unwritten = [guard for guard in guards
                 if not guard.holds and guard.name not in written_names
                 and guard.name.startswith(("test_no_", "test_every_", "test_nothing_"))]
    rows_unwritten = [
        f"<tr><td><code>{esc(g.name)}</code></td><td>{esc(g.summary)}</td></tr>"
        for g in sorted(unwritten, key=lambda g: g.name)]

    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>zcli-vsphere · the rule ledger</title>
<style>
body {{ background:#10141B; color:#CED6E0; font: 15px/1.6 -apple-system, "Segoe UI",
       sans-serif; max-width: 72rem; margin: 0 auto; padding: 2rem 1rem 4rem; }}
h1, h2 {{ font-weight: 600; }} h1 {{ font-size: 1.4rem; }} h2 {{ font-size: 1.05rem;
       margin-top: 2.5rem; color: #6EA9DC; }}
p {{ max-width: 46rem; color: #9AA6B4; }}
table {{ border-collapse: collapse; width: 100%; font-size: 0.9rem; }}
td, th {{ border-top: 1px solid #2B333F; padding: 0.45rem 0.75rem; text-align: left;
       vertical-align: top; }}
th {{ color: #737E8C; font-weight: 600; text-transform: uppercase; font-size: 0.7rem;
       letter-spacing: 0.08em; }}
code {{ font-family: ui-monospace, Menlo, monospace; font-size: 0.85em; color: #F0BE9A; }}
.generated {{ color: #737E8C; font-size: 0.8rem; }}
</style></head><body>
<h1>The rule ledger</h1>
<p class="generated">generated by tools/rules.py — the sources are the design files, the
guides and the suite; change those and rerun.</p>
<p>A rule in this project is a tool wired into something that always runs, with a test
that fails if the wiring is removed. This page is both directions of that promise: what
the documents say is held, and what the suite says it holds.</p>

<h2>Written, and held</h2>
<p>Every guard a <em>What holds this up</em> table names, with the test that answers
for it.</p>
<table><tr><th>guard</th><th>fails when</th><th>written in</th><th>held by</th></tr>
{"".join(rows_written)}</table>

<h2>Held, with the rule it points at</h2>
<p>Every test whose docstring carries a <code>Holds:</code> line — the guard names its
document, and <code>tests/test_rules.py</code> fails if the section it names is gone.</p>
<table><tr><th>rule written in</th><th>held by</th><th>the claim</th></tr>
{"".join(rows_held)}</table>

<h2>Held, but unwritten</h2>
<p>Guard-shaped tests with no <code>Holds:</code> line and no table row — enforced, with
nowhere saying so. A report rather than a failure: a guard may precede its prose. Each
one is an invitation to write the rule down or to add the line.</p>
<table><tr><th>test</th><th>the claim</th></tr>
{"".join(rows_unwritten)}</table>
</body></html>
"""


def record(check: bool = False) -> int:
    text = page(guard_tests(), written_guards())
    current = OUT.exists() and OUT.read_text() == text
    if check:
        print("the rule ledger is current" if current
              else "the rule ledger is stale — run tools/rules.py")
        return 0 if current else 1
    OUT.write_text(text)
    print(f"wrote {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(record("--check" in sys.argv))
