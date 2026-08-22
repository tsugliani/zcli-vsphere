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
CLI_SHOTS = ROOT / "docs/website/assets/cli"
OUT = ROOT / "docs/img"

# (snapshot name, file name) — the panes that say the most about what this is, in the order
# the README tells the story. Five of them are half of a pair: the CLI capture answering the
# same question sits beside each one, from the list below.
SHOTS = [
    ("test_explorer_hosts_and_clusters", "explorer.svg"),
    ("test_explorer_vms_and_folders", "explorer-vms.svg"),
    ("test_detail_screen_vm", "vm-detail.svg"),
    ("test_palette_groups_every_type", "palette.svg"),
    ("test_vcenter_detail", "vcenter.svg"),
    ("test_mount_pane_shows_what_each_host_said", "mount.svg"),
    ("test_template_catalog_pair", "templates.svg"),
    ("test_log_viewer", "logs.svg"),
]

# The other surface, from ``tools/cli_shots.py`` — the same runs the website shows, copied
# here so the README can put the two side by side. The pairing is the argument the whole
# project makes: the picture on the left is the pane, the picture on the right is the
# command that answers the same question, and neither is a mock-up of the other.
CLI = [
    ("ls", "cli-ls.svg"),
    ("vm-info", "cli-vm-info.svg"),
    ("find", "cli-find.svg"),
    ("updates", "cli-env-version.svg"),
    ("ds-mount-plan", "cli-ds-mount-plan.svg"),
    ("vm-list", "cli-vm-list.svg"),
    ("ds-list", "cli-ds-list.svg"),
]


def _readable(text: str) -> str:
    """Textual and Rich both write Fira Code into every export, and Fira Code is not on
    GitHub's servers or on most readers' machines. The fallback chain is what actually
    renders, so name fonts a reader is likely to have before it."""
    return re.sub(
        r'font-family: ?"?Fira Code"?,? ?(monospace)?;',
        'font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, '
        '"DejaVu Sans Mono", monospace;',
        text,
    )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    written = 0
    for name, filename in SHOTS:
        source = SNAPS / f"{name}.svg"
        if not source.exists():
            print(f"  skip {name} — no snapshot")
            continue
        (OUT / filename).write_text(_readable(source.read_text()))
        written += 1

    for name, filename in CLI:
        source = CLI_SHOTS / f"{name}.svg"
        if not source.exists():
            print(f"  skip {name} — no CLI capture")
            continue
        (OUT / filename).write_text(_readable(source.read_text()))
        written += 1

    print(f"wrote {written} screenshots to {OUT.relative_to(ROOT)}")
    if written < len(SHOTS) + len(CLI):
        print("  (run the snapshot suite first: uv run pytest -m snapshot,")
        print("   and the CLI captures against a lab: uv run python tools/cli_shots.py cloud)")


if __name__ == "__main__":
    main()
