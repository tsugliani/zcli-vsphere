"""Reading an exported screenshot into a page.

Its own module because both the site builder and the content that feeds it need it, and
having the content import the builder made a cycle — the builder imports the content
first, so the content saw a half-built module.
"""

from __future__ import annotations

import re
from pathlib import Path

from capture_size import CLI_WIDTH
from theme_map import tokenise

ROOT = Path(__file__).resolve().parent.parent
SNAPS = ROOT / "tests" / "__snapshots__" / "test_tui_snapshot"
CLI_SHOTS = ROOT / "docs" / "website" / "assets" / "cli"

# Rich's export geometry: a column is 12.2 px and the picture carries a 9 px margin either
# side, so a 120-column terminal exports 1482 px wide. The exporter keeps both numbers as
# locals, so they are written here and checked against a 120-column snapshot by a test.
_CHAR_PX = 12.2
_MARGIN_PX = 18


def columns_of(svg: str) -> int:
    """How many terminal columns an exported picture is, read off its `viewBox`."""
    found = re.search(r'viewBox="0 0 ([\d.]+)', svg)
    return round((float(found.group(1)) - _MARGIN_PX) / _CHAR_PX) if found else 0


def scaled(svg: str, floor: int = CLI_WIDTH) -> str:
    """A capture narrower than the floor takes a proportional share of its container.

    A CLI picture is exported exactly as wide as its content, and the page stretched every
    picture to the full width of its column — so a 68-column `vm guest ps … --filter`
    had characters nearly twice the size of the 120-column pane beside it, and the gallery
    read as a row of different zoom levels. Asked for, and rightly: the trimming was a
    choice, the zoom was not. With the width set from the column count, every character
    on the site is the size it is in a 120-column picture; a capture that needed more than
    the floor keeps the full column and shrinks a little, as it did before.
    """
    columns = columns_of(svg)
    if not columns or columns >= floor:
        return svg
    return re.sub(r"<svg\b", f'<svg style="width:{columns / floor * 100:.1f}%"', svg, count=1)


def clean(text: str, prefix: str, *, themable: bool = True) -> str:
    """One exported SVG, namespaced and unpinned so it can share a page and scale.

    The class names in a Rich or Textual export are global — two on one page fight over
    `terminal-r1` — and the width and height attributes pin it to the terminal it was
    captured on, which is the opposite of what a responsive page wants.

    `themable` rewrites every colour in it to read a CSS variable, which is what lets one
    capture be drawn in either of the site's themes. Off for a capture that is *of* a
    theme — the two light-theme screenshots are pictures of the light palette, and a
    picture of a palette has to keep its own colours whatever the page around it is doing.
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
    body = re.sub(r'<svg([^>]*?)\sheight="[\d.]+"', r"<svg\1", body, count=1)
    if themable:
        return tokenise(body)
    # Marked in the markup rather than left as a rule somebody has to know: this picture
    # keeps its own colours because it is a picture *of* a palette, and the guard that
    # fails a page for painting with a literal colour reads the class to know why.
    return body.replace('class="rich-terminal"', 'class="rich-terminal theme-shot"', 1)


def is_a_theme_picture(name: str) -> bool:
    """Whether this capture is a picture *of* a palette rather than a picture drawn in one.

    Those keep their own colours: recolouring the light-theme screenshot to match the page
    would leave the page claiming to show a light theme while showing whatever theme the
    reader has selected.
    """
    return "light_theme" in name or "theme_light" in name


def tui(name: str, prefix: str) -> str:
    path = SNAPS / f"test_{name}.svg"
    if not path.exists():
        return ""
    # Scaled like a CLI capture: today's snapshots are all 120 columns and take the whole
    # column, but the release pages carry pictures taken at 79 to 110 when the app was
    # smaller, and a character has to be one size on those pages too.
    return scaled(clean(path.read_text(), prefix, themable=not is_a_theme_picture(name)))


def cli(name: str, prefix: str) -> str:
    path = CLI_SHOTS / f"{name}.svg"
    if not path.exists():
        return ""
    return scaled(clean(path.read_text(), prefix, themable=not is_a_theme_picture(name)))


def cli_text(name: str) -> str:
    """The same capture as text: one `<pre class="term">` block, colours inline.

    Written by the same run that took the picture, so the two cannot drift. Empty when a
    capture predates this — the page then shows the picture alone rather than nothing.
    """
    path = CLI_SHOTS / f"{name}.html"
    if not path.exists():
        return ""
    text = path.read_text().strip()
    return text if is_a_theme_picture(name) else tokenise(text)


__all__ = ["CLI_SHOTS", "SNAPS", "clean", "cli", "cli_text", "columns_of",
           "is_a_theme_picture", "scaled", "tui"]
