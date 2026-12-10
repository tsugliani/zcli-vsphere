#!/usr/bin/env python3
"""Rebuild ``zcli_vsphere/assets/mono-nf.woff2`` — the font the pages and `--svg` embed.

The website and the build book carry their own font, because Textual writes
``font-family: Fira Code`` into every SVG export and Fira Code has no icons, so the type
glyphs render as boxes for anyone without a patched font — which is most people. A CDN is
not an option either: the artifact CSP blocks external font requests. Subsetting a full
Nerd Font down to the glyphs actually used turns 2.2 MB into 8 KB that travels with the
page and needs nothing installed.

The subset was originally cut by hand, and that had a cost nobody could see: adding a
thirteenth object type meant its icon rendered as a box for every reader of the website,
while looking correct in the terminal of whoever added it. The vCenter type shipped with
*no* icon for exactly this reason.

So the glyph list is no longer a list. It is derived — from the object registry and from
``theme`` — plus whatever the existing subset already carries, which keeps the curated
box-drawing and spinner frames without anyone having to remember what they were.

    uv run --with fonttools --with brotli python tools/subset_font.py
    uv run --with fonttools --with brotli python tools/subset_font.py --font /path/to.ttf

Only needed when a type gains an icon or the app starts drawing a new glyph. A test fails
the build if anything the app draws is missing from the subset.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# In the package: `--svg` embeds it in every picture, so it ships with the wheel.
OUT = ROOT / "zcli_vsphere" / "assets" / "mono-nf.woff2"

# Where a Nerd Font usually is. Any monospace Nerd Font works — the glyphs live at the
# same codepoints in all of them, which is the whole point of the Nerd Font standard.
CANDIDATES = (
    "~/Library/Fonts/MapleMono-NF-Regular.ttf",
    "~/Library/Fonts/MapleMonoNF-Regular.ttf",
    "~/.local/share/fonts/MapleMono-NF-Regular.ttf",
    "/Library/Fonts/MapleMono-NF-Regular.ttf",
    "/usr/share/fonts/truetype/maplemono/MapleMono-NF-Regular.ttf",
)


# Two glyphs the app draws that MapleMono NF — and every Nerd Font tried here — does not
# actually have: `⏎` in every pane footer and `◐` on a host in maintenance. They are
# ordinary Unicode, so every system monospace has them and the browser falls back per
# glyph, which is also what happens in the terminal of whoever runs this app. Named rather
# than silently dropped: "missing from the subset" and "missing from the font the subset is
# cut from" are different problems, and only the first one is fixable here.
NOT_IN_ANY_NERD_FONT = {0x23CE, 0x25D0}


# The copyright and licence the subset carries inside it, in the name-table fields meant
# for them (0, 13 and 14). The OFL asks that every copy of the font contain both, and names
# "machine-readable metadata fields within text or binary files" as one way to do it; this
# font travels inside every picture `--svg` writes, far from the FONT-LICENSE.txt beside
# it in the package. The words are that file's. A subset cut from another font would make
# both wrong, which is why `main` refuses a source that is not Maple Mono.
SOURCE_FAMILY = "Maple Mono"
NOTICE = {
    0: "Copyright 2022 The Maple Mono Project Authors "
       "(https://github.com/subframe7536/maple-font). Icons: Font Awesome by Fonticons, "
       "Inc. (https://fontawesome.com), by way of Nerd Fonts.",
    13: "This Font Software is licensed under the SIL Open Font License, Version 1.1. "
        "The icons are Font Awesome Free icons, licensed under CC BY 4.0 "
        "(https://fontawesome.com/license/free).",
    14: "https://openfontlicense.org",
}


def sign(font) -> bool:
    """Write `NOTICE` into the font's name table. True if that changed anything."""
    table = font["name"]
    changed = False
    for name_id, text in NOTICE.items():
        if table.getDebugName(name_id) != text:
            table.setName(text, name_id, 3, 1, 0x409)
            changed = True
    return changed


def wanted() -> set[int]:
    """Every codepoint the app can draw, read from the app rather than remembered."""
    sys.path.insert(0, str(ROOT))
    from zcli_vsphere import theme
    from zcli_vsphere.objects import TYPES

    points: set[int] = set()

    # One per object type. This is the line that makes a new type Just Work.
    for spec in TYPES.values():
        points.update(ord(ch) for ch in spec.icon)

    # Every glyph constant in `theme`: the state dots, the marks, the bar blocks, the
    # spinner frames. Taken by inspection so a new constant is included without an edit
    # here — the same argument as the type icons, one module along.
    for name in dir(theme):
        if name.startswith("_") or not name.isupper():
            continue
        value = getattr(theme, name)
        if isinstance(value, str):
            points.update(ord(ch) for ch in value if ord(ch) > 0x7F)

    # ASCII, which every screenshot is mostly made of.
    points.update(range(0x20, 0x7F))

    # And every glyph in every committed capture, which is the only source that cannot
    # be behind the app: a picture is what the app drew. The two above are registries, and
    # a registry only knows the glyphs somebody put in a registry — `⏎` in every pane
    # footer, `‹ ›` between wizard steps and `◐` on a host in maintenance are all literals
    # where they are drawn, so all three were absent for as long as this tool has existed
    # and fell back to whatever monospace the reader had. (`▐X▌` was a fourth until the
    # framework's checkbox was removed, which is the shape of the problem: the list of
    # examples goes stale and the captures do not.)
    # A footer's return symbol in a different face from the words beside it is exactly the
    # invisible cost this tool was written to stop.
    points.update(_glyphs_in_captures())
    return points


def _glyphs_in_captures() -> set[int]:
    """Every character drawn inside a `<text>` run of every committed SVG."""
    import re

    points: set[int] = set()
    for directory in ("tests/__snapshots__/test_tui_snapshot",
                      "site/website/assets/cli"):
        for path in sorted((ROOT / directory).glob("*.svg")):
            for run in re.findall(r"<text[^>]*>(.*?)</text>", path.read_text(), re.S):
                # Rich writes `&#160;` for the spaces it positions; the entities it emits
                # are all ASCII once resolved, so the raw text is enough for this.
                points.update(ord(ch) for ch in run
                              if ord(ch) >= 0x20 and ch not in "<>&;#")
    return points


def existing() -> set[int]:
    """What the current subset carries.

    Kept wholesale. It was curated once — the box-drawing Rich uses for its panels, the
    rounded corners, the eighth-blocks — and re-deriving that by reading every rendering
    path is a much longer way to arrive at a list that is already correct.
    """
    from fontTools.ttLib import TTFont

    if not OUT.exists():
        return set()
    return set(TTFont(OUT).getBestCmap())


def find_font(given: str | None) -> Path:
    if given:
        path = Path(given).expanduser()
        if not path.exists():
            raise SystemExit(f"no font at {path}")
        return path
    for candidate in CANDIDATES:
        path = Path(candidate).expanduser()
        if path.exists():
            return path
    raise SystemExit(
        "no Nerd Font found. Install one (any monospace Nerd Font will do — the glyphs "
        "are at the same codepoints in all of them) or pass --font /path/to/font.ttf"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", help="Source Nerd Font (.ttf/.otf)")
    parser.add_argument("--check", action="store_true",
                        help="Report what is missing and change nothing")
    args = parser.parse_args()

    from fontTools.subset import Options, Subsetter
    from fontTools.ttLib import TTFont

    have = existing()
    need = wanted()
    missing = sorted(need - have)

    missing = [p for p in missing if p not in NOT_IN_ANY_NERD_FONT]

    if args.check:
        if missing:
            print(f"{len(missing)} glyph(s) the app draws are not in the subset:")
            for point in missing:
                print(f"  U+{point:04X}  {chr(point)!r}")
            raise SystemExit(1)
        print(f"subset carries all {len(need)} glyphs the app draws")
        return

    if not missing:
        font = TTFont(OUT)
        if sign(font):
            font.save(OUT)
            print(f"signed   {OUT.relative_to(ROOT)} — its copyright and licence are in it")
            print("         rebuild the pages: tools/gallery.py, tools/spec.py, "
                  "tools/readme_shots.py")
            return
        print(f"nothing to add — the subset already carries all {len(need)} glyphs")
        return

    source = find_font(args.font)
    print(f"source   {source}")
    print(f"adding   {', '.join(f'U+{p:04X}' for p in missing)}")

    font = TTFont(source)
    family = font["name"].getDebugName(16) or font["name"].getDebugName(1) or ""
    if SOURCE_FAMILY not in family:
        raise SystemExit(f"{source} is {family or 'an unnamed font'}, not {SOURCE_FAMILY}: "
                         "the licence inside the subset and in FONT-LICENSE.txt name "
                         f"{SOURCE_FAMILY}, so change both before cutting from another font")
    available = set(font.getBestCmap())
    unavailable = sorted(p for p in (have | need) if p not in available)
    if unavailable:
        print(f"warning  {len(unavailable)} glyph(s) are not in this font and will be "
              f"dropped: {', '.join(f'U+{p:04X}' for p in unavailable)}")

    keep = (have | need) & available
    # The page renders one glyph at a time at a fixed size: it needs outlines and a cmap
    # and nothing else. Keeping the layout and hinting tables tripled the file for
    # features an SVG export cannot use — no ligatures, no kerning, no grid fitting.
    options = Options()
    options.layout_features = []
    options.hinting = False
    options.desubroutinize = True
    options.name_IDs = []
    options.notdef_outline = False
    subsetter = Subsetter(options=options)
    subsetter.populate(unicodes=keep)
    subsetter.subset(font)
    sign(font)  # `name_IDs = []` dropped every name; the licence goes back in.
    font.flavor = "woff2"

    before = OUT.stat().st_size if OUT.exists() else 0
    font.save(OUT)
    print(f"wrote    {OUT.relative_to(ROOT)} — {len(keep)} glyphs, "
          f"{before // 1024} KB → {OUT.stat().st_size // 1024} KB")
    print("         rebuild the pages: tools/gallery.py, tools/spec.py, tools/readme_shots.py")


if __name__ == "__main__":
    main()
