"""Turning a captured terminal into one picture that works in either theme.

The website shows 162 captures, each an SVG or an HTML `<pre>` with the colours written
into it — because that is what a terminal capture *is*. A light theme for the site could
have meant capturing all of them twice, against a lab, forever after.

It does not, because both palettes are the same roles. Every capture is inlined into the
page rather than loaded as an image, so a `fill:` inside one can read a CSS variable from
the document: rewrite `#61bc8d` as `var(--c-61bc8d)`, define that variable twice, and the
same picture is drawn in whichever theme the page is set to. One capture, one CSS switch.

Two kinds of colour turn up in a capture:

* **Palette roles** — 78% of every colour on the site. These map exactly: the dark green
  becomes the light green, and "ok" stays the same idea in both.
* **Composites** — what a terminal actually paints when a translucent overlay lands on a
  background: `#1A1E26` is Textual's selected-row wash over the panel, `#584D2F` is amber
  at a third over it. There are a hundred of them and none is a role. They are converted
  by *where they sit* between the background and the text: a colour a quarter of the way
  from the dark panel toward the dark ink becomes a colour a quarter of the way from the
  light panel toward the light ink, in OKLab, keeping its hue and its chroma. A wash stays
  a wash and a tint stays a tint.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from zcli_vsphere import theme  # noqa: E402

HEX = re.compile(r"#([0-9a-fA-F]{6})\b")


def _srgb_to_linear(value: float) -> float:
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _linear_to_srgb(value: float) -> float:
    return (value * 12.92 if value <= 0.0031308
            else 1.055 * (max(value, 0.0) ** (1 / 2.4)) - 0.055)


def to_oklab(colour: str) -> tuple[float, float, float]:
    """sRGB hex to OKLab. Perceptual, so "half as light" means what it looks like."""
    red, green, blue = (_srgb_to_linear(int(colour[at:at + 2], 16) / 255)
                        for at in (1, 3, 5))
    long_ = (0.4122214708 * red + 0.5363325363 * green + 0.0514459929 * blue) ** (1 / 3)
    medium = (0.2119034982 * red + 0.6806995451 * green + 0.1073969566 * blue) ** (1 / 3)
    short = (0.0883024619 * red + 0.2817188376 * green + 0.6299787005 * blue) ** (1 / 3)
    return (
        0.2104542553 * long_ + 0.7936177850 * medium - 0.0040720468 * short,
        1.9779984951 * long_ - 2.4285922050 * medium + 0.4505937099 * short,
        0.0259040371 * long_ + 0.7827717662 * medium - 0.8086757660 * short,
    )


def from_oklab(lightness: float, green_red: float, blue_yellow: float) -> str:
    """OKLab back to an sRGB hex, clipped to what a screen can show."""
    long_ = (lightness + 0.3963377774 * green_red + 0.2158037573 * blue_yellow) ** 3
    medium = (lightness - 0.1055613458 * green_red - 0.0638541728 * blue_yellow) ** 3
    short = (lightness - 0.0894841775 * green_red - 1.2914855480 * blue_yellow) ** 3
    red = 4.0767416621 * long_ - 3.3077115913 * medium + 0.2309699292 * short
    green = -1.2684380046 * long_ + 2.6097574011 * medium - 0.3413193965 * short
    blue = -0.0041960863 * long_ - 0.7034186147 * medium + 1.7076147010 * short
    return "#" + "".join(
        f"{max(0, min(255, round(_linear_to_srgb(channel) * 255))):02x}"
        for channel in (red, green, blue))


def _anchors() -> tuple[float, float, float, float]:
    """The two lightnesses each theme runs between: its ground and its text."""
    dark, light = theme.PALETTES["dark"], theme.PALETTES["light"]
    return (to_oklab(dark["PANEL"])[0], to_oklab(dark["INK"])[0],
            to_oklab(light["PANEL"])[0], to_oklab(light["INK"])[0])


def light_of(colour: str) -> str:
    """The light-theme equivalent of a colour taken from a dark-theme capture.

    A palette role maps to its counterpart exactly, because "amber" is a decision rather
    than a number. Anything else is a composite, and keeps its position between ground and
    text — which is what makes a hovered row still read as a hovered row rather than as a
    dark stripe on a white page.
    """
    upper = colour.upper()
    for role, value in theme.PALETTES["dark"].items():
        if value.upper() == upper:
            return theme.PALETTES["light"][role].lower()

    dark_ground, dark_ink, light_ground, light_ink = _anchors()
    lightness, green_red, blue_yellow = to_oklab(colour)
    span = dark_ink - dark_ground
    where = (lightness - dark_ground) / span if span else 0.0
    return from_oklab(
        max(0.0, min(1.0, light_ground + where * (light_ink - light_ground))),
        green_red, blue_yellow)


def variable(colour: str) -> str:
    """The CSS variable name a colour is published under. Its own hex, so the numbering
    cannot drift between builds and a reader can see what it was."""
    return f"--c-{colour.lstrip('#').lower()}"


# `fill="#171c24"` on an element is a *presentation attribute*, and those cannot read a
# CSS variable — `fill="var(--x)"` is not invalid-but-ignored, it is invalid and the
# element falls back to black. A style attribute is a CSS declaration and can, and it wins
# over the presentation attribute, so the hex is left in place as the fallback for a page
# whose variables never arrived.
PRESENTATION = re.compile(r'\b(fill|stroke)="var\(--c-([0-9a-f]{6})\)"')


def tokenise(markup: str) -> str:
    """Every colour in a capture, rewritten to read the variable that carries it.

    Two mechanisms, because SVG has two ways of carrying a colour and only one of them can
    read a variable. Everything in a `<style>` block or a `style="…"` attribute is a CSS
    declaration and is rewritten in place; a presentation attribute grows a style attribute
    beside it that overrides it.
    """
    markup = HEX.sub(lambda found: f"var({variable(found.group(0))})", markup)
    # And then back out again for the presentation attributes, which the pass above has
    # just made invalid. No element in these exports carries both a colour attribute and a
    # style attribute, so this can add one rather than merge into it.
    return PRESENTATION.sub(
        lambda found: (f'{found.group(1)}="#{found.group(2)}" '
                       f'style="{found.group(1)}:var(--c-{found.group(2)})"'),
        markup)


def variables_css(sources: list[Path], extra: tuple[str, ...] = ()) -> str:
    """The two tables: every colour the site uses, dark and light.

    Built by scanning the captures rather than by collecting as pages render, so the
    output does not depend on the order pages happen to be built in — and so the stylesheet
    can be written before them, as it always has been.

    `extra` is for captures that are not files any more: the per-release galleries inline
    the picture *as that release shipped it*, read out of git, and a retired colour with no
    variable declared for it renders as nothing at all.
    """
    found: set[str] = set()
    for path in sources:
        found.update(match.group(0).lower() for match in HEX.finditer(path.read_text()))
    for text in extra:
        found.update(match.group(0).lower() for match in HEX.finditer(text))

    ordered = sorted(found)
    dark = "".join(f"{variable(colour)}:{colour};" for colour in ordered)
    light = "".join(f"{variable(colour)}:{light_of(colour)};" for colour in ordered)
    return (f"/* {len(ordered)} colours out of the captures, twice. */\n"
            f":root{{{dark}}}\n"
            f":root[data-theme='light']{{{light}}}\n")


__all__ = ["HEX", "light_of", "tokenise", "variable", "variables_css"]
