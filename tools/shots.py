"""Reading an exported screenshot into a page.

Its own module because both the site builder and the content that feeds it need it, and
having the content import the builder made a cycle — the builder imports the content
first, so the content saw a half-built module.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAPS = ROOT / "tests" / "__snapshots__" / "test_tui_snapshot"
CLI_SHOTS = ROOT / "docs" / "website" / "assets" / "cli"


def clean(text: str, prefix: str) -> str:
    """One exported SVG, namespaced and unpinned so it can share a page and scale.

    The class names in a Rich or Textual export are global — two on one page fight over
    `terminal-r1` — and the width and height attributes pin it to the terminal it was
    captured on, which is the opposite of what a responsive page wants.
    """
    body = text[text.index("<svg"):text.index("</svg>") + 6]
    body = re.sub(r"\bterminal-", f"{prefix}-terminal-", body)
    body = body.replace('font-family: "Fira Code";', "font-family: 'zmono', monospace;")
    body = body.replace("font-family: Fira Code, monospace;",
                        "font-family: 'zmono', monospace;")
    # Both exporters frame their picture in Rich's grey, which is nobody's terminal and
    # certainly not this one's. The frame becomes the same colour the app paints its body,
    # so a TUI capture and a CLI capture on one page are two pictures of one program.
    body = body.replace('fill="#292929"', 'fill="#171C24"')
    body = re.sub(r'<svg([^>]*?)\swidth="[\d.]+"', r"<svg\1", body, count=1)
    return re.sub(r'<svg([^>]*?)\sheight="[\d.]+"', r"<svg\1", body, count=1)


def tui(name: str, prefix: str) -> str:
    path = SNAPS / f"test_{name}.svg"
    return clean(path.read_text(), prefix) if path.exists() else ""


def cli(name: str, prefix: str) -> str:
    path = CLI_SHOTS / f"{name}.svg"
    return clean(path.read_text(), prefix) if path.exists() else ""


def cli_text(name: str) -> str:
    """The same capture as text: one `<pre class="term">` block, colours inline.

    Written by the same run that took the picture, so the two cannot drift. Empty when a
    capture predates this — the page then shows the picture alone rather than nothing.
    """
    path = CLI_SHOTS / f"{name}.html"
    return path.read_text().strip() if path.exists() else ""


__all__ = ["CLI_SHOTS", "SNAPS", "clean", "cli", "cli_text", "tui"]
