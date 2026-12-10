"""The icon font a picture carries, so it can draw its icons wherever it is opened.

Every object this tool names has an icon — a VM is U+F108, a host U+F233 — and those are
Nerd Font codepoints: private-use characters that no ordinary font has. Rich's SVG export
asks for Fira Code, which has none of them, so a picture opened anywhere but this
project's website showed a box for every icon: the README on GitHub and PyPI, a CLI
capture opened from its URL, and anybody's own `--svg` attached to a ticket. The website
looked right because its pages carry the font; nothing else did.

So the font travels with the picture: the same 9 KB subset the website embeds
(`assets/mono-nf.woff2`, licence beside it), as a data URI, after Fira Code in the family
list. Text keeps the typeface it had — Fira Code wherever the viewer can load it — and a
character Fira Code does not have, which is every icon, comes from the subset. Where no
font can be fetched at all, which is any SVG shown as an image, the subset draws the text
as well.

One limit worth knowing: GitHub serves a raw file with `font-src 'none'`. The README shows
its pictures as images, where that does not apply; "Raw" opens the file as a document,
where it does, and there the icons are boxes again.
"""

from __future__ import annotations

import base64
import re
from functools import cache
from pathlib import Path

FONT = Path(__file__).with_name("assets") / "mono-nf.woff2"
FAMILY = "zmono"

_RICH_FAMILY = "font-family: Fira Code, monospace;"
_WITH_ICONS = f"font-family: Fira Code, '{FAMILY}', monospace;"
_FACE = re.compile(r"@font-face\{font-family:'" + FAMILY
                   + r"';src:url\(data:font/woff2;base64,[A-Za-z0-9+/=]*\)[^}]*\}")


@cache
def face() -> str:
    """The subset as one `@font-face` rule, ready to go at the top of a `<style>`."""
    data = base64.b64encode(FONT.read_bytes()).decode()
    return (f"@font-face{{font-family:'{FAMILY}';"
            f"src:url(data:font/woff2;base64,{data}) format('woff2');"
            "font-style:normal;font-weight:400;}")


def embed(svg: str) -> str:
    """A Rich or Textual SVG export, carrying the icon font. Unchanged if it already does."""
    if _FACE.search(svg):
        return svg
    svg = svg.replace(_RICH_FAMILY, _WITH_ICONS)
    return svg.replace("<style>", "<style>" + face(), 1)


def strip(svg: str) -> str:
    """The same export without the embedded font — for a page that already has it, where
    a hundred copies of it would be a megabyte of the same nine kilobytes."""
    return _FACE.sub("", svg)


__all__ = ["FAMILY", "FONT", "embed", "face", "strip"]
