#!/usr/bin/env python
"""Render the `vm export` progress display as a website capture.

The other captures are the output of a real command, recorded by `tools/cli_shots.py`. The
export bars cannot be caught that way: they are drawn by a live, animated Rich `Progress`,
which never goes through the recorded print path, and a `--svg` of a real export would show
only the `wrote` lines after the bars are gone. So this draws one representative mid-transfer
frame — the global bar, a disk finished and green, disks streaming (one whose size the host
declared, one it did not, pulsing), disks still queued — in the tool's own SVG theme, the
same palette every other capture uses, and writes the `.svg`/`.html` pair the website reads.

    uv run python tools/export_shot.py

It is deterministic, so a rebuild produces the same picture; the frame is hand-set here
rather than timed off a live run, which is the only way a capture of an animation can be.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from rich.console import Console, Group
from rich.padding import Padding
from rich.progress import Progress, TextColumn
from rich.text import Text

from zcli_vsphere import theme
from zcli_vsphere.block_cells import paint
from zcli_vsphere.cli.vapp_cmds import _NestBar
from zcli_vsphere.objects import human_bytes
from zcli_vsphere.svg_font import embed

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "website" / "assets" / "cli"
NAME = "vm-export"
# The capture floor: a picture is a terminal of at least 120 columns (design/README.md).
WIDTH = 120

COMMAND = "zcli-vsphere -e zcli-qa vm export vcsa-export-test -o vcsa.ova --max-concurrent 8"

# One representative frame of a 16-file export: (label, state, sent, total, rate).
# state: done | fill (size known) | pulse (size unknown, streaming) | queue (not started)
DISKS = [
    ("disk-0.vmdk", "done", 9.0e9, None, 14e6),
    ("disk-1.vmdk", "pulse", 6.8e9, None, 15e6),
    ("disk-2.vmdk", "done", 213e6, None, 4e6),
    ("disk-3.vmdk", "fill", 3.1e9, 5.4e9, 12e6),
    ("disk-4.vmdk", "done", 1.6e9, None, 3e6),
    ("disk-5.vmdk", "pulse", 2.1e9, None, 8e6),
    ("disk-6.vmdk", "queue", 0, None, 0),
    ("disk-7.vmdk", "queue", 0, None, 0),
    ("file8.nvram", "queue", 0, None, 0),
]


def _blue() -> str:
    return theme.hexed(theme.BLUE)


def _fields(sent: float, rate: float) -> dict:
    return {"size": human_bytes(int(sent)), "speed": f"~{human_bytes(int(rate))}/s"}


def _progress() -> Progress:
    columns = [
        TextColumn("   [dim]{task.fields[label]:<16}[/dim]"),
        _NestBar(24),
        TextColumn("[bold]{task.fields[pct]:>4}[/bold]"),
        TextColumn("[dim]{task.fields[size]:>9}[/dim]"),
        TextColumn("[dim]{task.fields[speed]:>11}[/dim]"),
        TextColumn("{task.fields[clock]}"),
    ]
    bar = Progress(*columns)
    sent_total = sum(sent for _n, _s, sent, _t, _r in DISKS)
    bar.add_task("export", total=100, completed=62, label="export", indent=0, active=True,
                 pct="62%", clock=f"[{_blue()}]00:04:12[/{_blue()}]",
                 **_fields(sent_total, 61e6))
    for label, state, sent, total, rate in DISKS:
        if state == "queue":
            bar.add_task(label, total=None, completed=0, label=f"  {label}", indent=2,
                         active=False, pct="", size="in queue", speed="", clock="")
        elif state == "done":
            bar.add_task(label, total=100, completed=100, label=f"  {label}", indent=2,
                         active=True, pct="100%", clock="", **_fields(sent, rate))
        elif state == "fill":
            pct = int(sent / total * 100)
            bar.add_task(label, total=100, completed=pct, label=f"  {label}", indent=2,
                         active=True, pct=f"{pct}%", clock="", **_fields(sent, rate))
        else:  # pulse
            bar.add_task(label, total=None, completed=0, label=f"  {label}", indent=2,
                         active=True, pct="·", clock="", **_fields(sent, rate))
    return bar


def _frame() -> Group:
    """Everything above and including the bars, as one renderable."""
    prompt = Text("$ ", style=f"bold {theme.GREEN}") + Text(COMMAND, style="ink")
    header = Text("  ")
    header.append("vcsa-export-test ", style="bold")
    header.append("→ vcsa.ova", style="muted")
    config = Text("    ")
    config.append("ova", style="accent")
    config.append("  ·  8 parallel  ·  images packed  ·  options: none", style="muted")
    return Group(prompt, Text(""), header, Padding(config, (0, 0, 1, 0)),
                 _progress().get_renderable())


def main() -> None:
    out = Console(theme=theme.RICH_THEME, highlight=False, soft_wrap=False,
                  width=WIDTH, record=True, file=io.StringIO())
    out.print(_frame())

    # `clear=False`: the picture and the text are two exports of the same recorded frame,
    # and `export_svg` clears the record buffer by default, which left the HTML empty.
    # Written the way `--svg` writes: bars as rectangles, the icon font inside.
    (OUT / f"{NAME}.svg").write_text(
        embed(paint(out.export_svg(title="", theme=theme.svg_theme(), clear=False))))

    body = out.export_html(inline_styles=True, code_format='<pre class="term">{code}</pre>')
    body = body.replace("<code>", "").replace("</code>", "").strip()
    body = re.sub(r"text-decoration-color: #[0-9a-fA-F]{6}; ?", "", body)
    (OUT / f"{NAME}.html").write_text(body + "\n")
    print(f"wrote {NAME}.svg and {NAME}.html")


if __name__ == "__main__":
    main()
