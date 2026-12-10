"""Block characters in a capture, drawn the way a terminal draws them.

A terminal does not ask the font for `█` or `░`. It paints the cell itself: a full block is
the cell filled edge to edge, and a light shade is the cell filled at a quarter of the
colour. The asciinema player does the same (`fillRect` at `globalAlpha = .25` for `░`),
which is why the screencast's bars are smooth.

Rich's SVG export leaves those characters to the font, and the font draws them as glyphs:
`░` as a grid of dots, and a row of `█` with a hairline wherever one glyph's anti-aliased
edge meets the next. Every usage bar on the website came out stippled, while the same bar
in the screencast beside it was solid. The colours were right all along; the shapes were not.

So each run of block characters becomes a rectangle in the run's own class, and the
characters become spaces. The class rather than a colour, because the class is what the
website's theme switch rewrites: a rectangle with a literal fill would stay dark-theme
green on a light page.

A capture a page shows as text, for copying, is painted too (`paint_text`), without
taking the characters out of it.

Here rather than in `tools/` because `--svg` paints with it, and the tools do not ship.
The website paints too, on the way into a page, for every capture recorded before
`--svg` did — the function leaves a picture with no block characters in it unchanged.
"""

from __future__ import annotations

import re

# Where each character fills its cell: (left, width, top, height) as fractions of the
# cell, and how much of the colour it lays down. The left eighths and lower eighths are
# here because a partial cell drawn by the font beside a rectangle does not line up.
_SHADES = {"░": 0.25, "▒": 0.5, "▓": 0.75}
SHAPES: dict[str, tuple[float, float, float, float, float]] = {
    "█": (0, 1, 0, 1, 1),
    "▀": (0, 1, 0, 0.5, 1),
    "▐": (0.5, 0.5, 0, 1, 1),
    **{glyph: (0, eighths / 8, 0, 1, 1) for eighths, glyph in enumerate("▏▎▍▌▋▊▉", 1)},
    **{glyph: (0, 1, 1 - eighths / 8, eighths / 8, 1)
       for eighths, glyph in enumerate("▁▂▃▄▅▆▇", 1)},
    **{glyph: (0, 1, 0, 1, alpha) for glyph, alpha in _SHADES.items()},
}

# Rich's export geometry, which Textual's shares: a line is 24.4 px, the baseline sits
# 18.5 px below the top of its cell, and a background rectangle runs 0.25 px into the next
# line so two opaque rows meet without a gap. A translucent one must not overlap — the
# quarter-alpha strip where two rows doubled up would be a line of its own.
_PITCH = 24.4
_ASCENT = 18.5
_OVERLAP = 0.25

_TEXT = re.compile(r"<text\b([^>]*)>([^<]*)</text>")
_TOKEN = re.compile(r"&[#\w]+;|.", re.S)
_BLANK = {" ", "&#160;", "\xa0"}


def _attr(attrs: str, name: str) -> str | None:
    found = re.search(rf'\b{name}="([^"]*)"', attrs)
    return found.group(1) if found else None


def _num(value: float) -> str:
    return f"{round(value, 3):g}"


def _rects(cls: str, x: float, y: float, cell: float, tokens: list[str]) -> list[str]:
    """One rectangle per run of the same character, never one per cell: two translucent
    rectangles side by side show the seam between them."""
    out = []
    top = y - _ASCENT
    at = 0
    while at < len(tokens):
        glyph = tokens[at]
        if glyph not in SHAPES:
            at += 1
            continue
        left, width, rise, height, alpha = SHAPES[glyph]
        run = 1
        # Only a shape that spans its cell joins its neighbour into one rectangle; five
        # left-eighths in a row are five slivers, not one bar.
        if width == 1:
            while at + run < len(tokens) and tokens[at + run] == glyph:
                run += 1
        tall = height * _PITCH + (_OVERLAP if alpha == 1 and rise + height == 1 else 0)
        opacity = "" if alpha == 1 else f' fill-opacity="{_num(alpha)}"'
        out.append(f'<rect class="{cls}" x="{_num(x + (at + left) * cell)}" '
                   f'y="{_num(top + rise * _PITCH)}" width="{_num(width * run * cell)}" '
                   f'height="{_num(tall)}"{opacity} shape-rendering="crispEdges"/>')
        at += run
    return out


def paint(svg: str) -> str:
    """Every block character in a Rich or Textual SVG export, as the rectangle it stands for.

    Idempotent: a capture with no block characters left in it comes back unchanged.
    """

    def one(match: re.Match[str]) -> str:
        attrs, body = match.group(1), match.group(2)
        tokens = _TOKEN.findall(body)
        if not any(token in SHAPES for token in tokens):
            return match.group(0)
        cls, x, y, length = (_attr(attrs, name) for name in ("class", "x", "y", "textLength"))
        if not (cls and x and y and length):
            return match.group(0)
        cell = float(length) / len(tokens)
        rects = _rects(cls, float(x), float(y), cell, tokens)
        rest = ["&#160;" if token in SHAPES else token for token in tokens]
        # The characters go, the run stays: its `x` and `textLength` still put every other
        # character in its column, which re-splitting the run would have to recompute.
        text = ("" if all(token in _BLANK for token in rest)
                else f"<text{attrs}>{''.join(rest)}</text>")
        return "".join(rects) + text

    return _TEXT.sub(one, svg)


# A capture shown as text rather than as a picture: the `<pre class="term">` a page offers
# for copying, written by the same run as the SVG. The font draws its block characters too,
# so they are painted there as well — but the characters have to stay, because copying the
# text is the point of it. Each run is wrapped in a span whose background is the cell's
# shape in the run's own colour, and whose glyphs are not drawn (`-webkit-text-fill-color`,
# which every current browser reads, leaves `color` and so `currentColor` alone).
_PRE = re.compile(r'(<pre class="term"[^>]*>)(.*?)(</pre>)', re.S)
_PIECE = re.compile(r"(<[^>]*>)|([^<]+)")
_RUN = re.compile("(" + "|".join(f"{re.escape(glyph)}+" for glyph in SHAPES) + ")")
_WRAPPED = '<span class="bk '


def _wrap(text: str) -> str:
    return _RUN.sub(lambda run: f'{_WRAPPED}b{ord(run.group(0)[0]):x}">{run.group(0)}</span>',
                    text)


def paint_text(html: str) -> str:
    """Every run of block characters in a text capture, wrapped so the page paints its cell.

    Only inside `<pre class="term">`: prose that names `░` is about the character, not a
    bar. Idempotent: a run already wrapped is left as it is.
    """

    def block(match: re.Match[str]) -> str:
        out, wrapped = [], False
        for tag, text in _PIECE.findall(match.group(2)):
            if tag:
                wrapped = tag.startswith(_WRAPPED)
                out.append(tag)
            else:
                out.append(text if wrapped else _wrap(text))
        return match.group(1) + "".join(out) + match.group(3)

    return _PRE.sub(block, html)


def text_css(scope: str = "pre.term") -> str:
    """The rules `paint_text` relies on: one per character, from the same table as `paint`.

    `inline-block` so the background fills the whole line, which is what makes two rows of
    bars meet; `1ch` is one cell, since the face is monospace.
    """
    rules = [f"{scope} .bk{{display:inline-block;vertical-align:top;"
             "-webkit-text-fill-color:transparent}"]
    for glyph, (left, width, top, height, alpha) in SHAPES.items():
        ink = ("currentColor" if alpha == 1
               else f"color-mix(in srgb,currentColor {alpha:.0%},transparent)")
        if (left, width, top, height) == (0, 1, 0, 1):
            fill = ink
        elif height == 1:
            fill = (f"linear-gradient(to right,transparent {left:.2%},{ink} {left:.2%} "
                    f"{left + width:.2%},transparent {left + width:.2%}) 0 0/1ch 100% repeat-x")
        else:
            fill = (f"linear-gradient(to bottom,transparent {top:.2%},{ink} {top:.2%} "
                    f"{top + height:.2%},transparent {top + height:.2%})")
        rules.append(f"{scope} .b{ord(glyph):x}{{background:{fill}}}")
    return "".join(rules)


__all__ = ["SHAPES", "paint", "paint_text", "text_css"]
