#!/usr/bin/env python3
"""Copy the screenshots the README embeds into ``docs/img/``.

The README cannot inline an SVG the way the website does — GitHub renders markdown, so a
screenshot has to be a file an ``<img>`` can point at. These are the same SVG exports the
snapshot suite produces, so the README cannot show a screen the tests do not render, which
is the rule the other two pages already follow.

Copied rather than inlined for a second reason: two Textual exports on one page fight over
the same ``terminal-r1`` class names. As separate files they cannot.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAPS = ROOT / "tests/__snapshots__/test_tui_snapshot"
OUT = ROOT / "docs/img"

# (snapshot name, file name) — the four that say the most about what this is, in the order
# the README tells the story.
SHOTS = [
    ("test_explorer_hosts_and_clusters", "explorer.svg"),
    ("test_detail_screen_vm", "host-detail.svg"),
    ("test_palette_groups_every_type", "palette.svg"),
    ("test_template_catalog_pair", "templates.svg"),
    ("test_vcenter_detail", "vcenter.svg"),
    ("test_log_viewer", "logs.svg"),
]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    written = 0
    for name, filename in SHOTS:
        source = SNAPS / f"{name}.svg"
        if not source.exists():
            print(f"  skip {name} — no snapshot")
            continue
        text = source.read_text()
        # Textual writes its own font stack into every export, and Fira Code is not on
        # GitHub's servers or most readers' machines. The fallback chain is what actually
        # renders, so name fonts a reader is likely to have before it.
        text = re.sub(
            r'font-family: ?"?Fira Code"?,? ?(monospace)?;',
            'font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, '
            '"DejaVu Sans Mono", monospace;',
            text,
        )
        (OUT / filename).write_text(text)
        written += 1
    print(f"wrote {written} screenshots to {OUT.relative_to(ROOT)}")
    if written < len(SHOTS):
        print("  (run the snapshot suite first: uv run pytest -m snapshot)")


if __name__ == "__main__":
    main()
