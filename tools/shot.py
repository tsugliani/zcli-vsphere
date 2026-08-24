#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = ["textual", "rich", "pyvmomi", "pydantic", "loguru", "cryptography", "httpx", "platformdirs", "pyyaml", "typer"]
# ///
"""Capture TUI screens and print the rendered text, for comparing with the mockups.

The SVG that Textual exports carries the rendered characters, so the text can be pulled
back out and eyeballed as plain lines. That makes alignment checkable without looking at
pixels — the same trick used to verify the box drawing in the docs.

Usage:  uv run tools/shot.py explorer        # print text
        uv run tools/shot.py vm --svg out.svg
"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("ZCLI_VSPHERE_DEMO", "1")

from zcli_vsphere.demo import DemoSession  # noqa: E402
from zcli_vsphere.tui.app import ListScreen, ZcliApp  # noqa: E402

SIZE = (100, 30)


def svg_to_lines(svg: str) -> list[str]:
    """Rebuild text lines from the exported SVG.

    Textual emits one <text> per run with an x offset in cells, so grouping by y and
    placing each run at its column reproduces the grid exactly.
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
        text = match.group(4)
        text = (
            text.replace("&#160;", " ")
            .replace("&nbsp;", " ")
            .replace("&lt;", "<")
            .replace("&gt;", ">")
            .replace("&amp;", "&")
        )
        text = re.sub(r"<[^>]+>", "", text)
        if not text or "-title" in match.group(0):
            continue  # the SVG's own terminal-chrome title, not app content
        # Textual writes an exact advance width per run, so the cell size is known
        # rather than guessed — a guess from x gaps is wrong wherever runs are adjacent.
        if length and text:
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
            col = int(round(x / unit))
            line = line.ljust(col) + text
        lines.append(line.rstrip())
    return lines


async def capture(which: str, svg_path: str | None, press: list[str]) -> None:
    app = ZcliApp(DemoSession())
    async with app.run_test(size=SIZE) as pilot:
        if which == "explorer":
            await pilot.pause()
        elif which == "palette":
            await pilot.press("ctrl+k")
            await pilot.pause()
            for key in "zpod":
                await pilot.press(key)
            await pilot.pause()
        else:
            app.switch_screen(ListScreen(which))
            await pilot.pause()
        for key in press:
            await pilot.press(key)
        await pilot.pause()

        svg = app.export_screenshot()
        if svg_path:
            Path(svg_path).write_text(svg)
            print(f"wrote {svg_path}")
        lines = svg_to_lines(svg)
        print("┏" + "━" * SIZE[0] + "┓")
        for line in lines:
            print("┃" + line.ljust(SIZE[0])[: SIZE[0]] + "┃")
        print("┗" + "━" * SIZE[0] + "┛")


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "explorer"
    out = None
    keys: list[str] = []
    args = sys.argv[2:]
    while args:
        if args[0] == "--svg":
            out = args[1]
            args = args[2:]
        else:
            keys.append(args.pop(0))
    asyncio.run(capture(target, out, keys))
