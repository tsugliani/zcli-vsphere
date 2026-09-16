"""The screencasts: recorded, of a lab, at the one capture size, and only where a page names them.

The website's pictures have a rule — a screen cannot appear unless something produced it —
and the recordings under `docs/website/assets/casts/` are held to the same one, in the same
shape. `tools/screencasts.py` records them against the capture-only configuration; the
tests here fail when a page names a recording nobody made, when a recording sits there that
no page shows, when one was taken at a size the rest of the captures were not, or when one
carries an estate that is not a lab — which is the failure that matters, because a
recording of somebody's production vCenter is not something a commit can take back.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

CASTS = ROOT / "docs" / "website" / "assets" / "casts"


def _named() -> dict[str, tuple[str, str]]:
    """recording name → (page slug, surface), for every cast a page shows."""
    from site_data import PAGES

    return {cast.file: (page.slug, cast.surface) for page in PAGES for cast in page.casts}


def _header(path: Path) -> dict:
    return json.loads(path.read_text().splitlines()[0])


def test_every_screencast_a_page_names_was_recorded_and_none_is_an_orphan():
    """Both directions. A page naming a recording that does not exist is an empty box with
    a play button on it; a recording no page names is a megabyte in the repository that
    nothing shows and nobody will think to re-take when the screen it shows has changed.

    Holds: design/README.md §Screencasts
    """
    named = _named()
    assert named, "no page shows a screencast — the Live Screencasts section is empty"

    missing = sorted(name for name in named if not (CASTS / f"{name}.cast").exists())
    assert not missing, (
        "pages name recordings that were never made: " + ", ".join(missing)
        + "\n  uv run python tools/screencasts.py " + " ".join(missing))

    on_disk = {path.stem for path in CASTS.glob("*.cast")}
    orphans = sorted(on_disk - set(named))
    assert not orphans, f"recordings no page shows: {orphans}"

    from screencasts import CASTS as SCRIPTED

    scripted = {cast.name for cast in SCRIPTED}
    unscripted = sorted(set(named) - scripted)
    assert not unscripted, (
        f"pages name recordings tools/screencasts.py cannot re-take: {unscripted}")


def test_every_screencast_is_taken_at_the_one_declared_size():
    """The same rule the pictures follow: one geometry, from `tools/capture_size.py`. The
    player fits a recording to its column, so a wider one plays in smaller type than the
    picture beside it — the exact drift the one declared size exists to stop.

    Holds: design/README.md §Screencasts
    """
    from capture_size import TUI

    for name in _named():
        head = _header(CASTS / f"{name}.cast")
        assert head.get("version") in (2, 3), f"{name}.cast is not an asciicast v2 or v3"
        size = head["term"] if head["version"] == 3 else {"cols": head["width"],
                                                          "rows": head["height"]}
        assert (size["cols"], size["rows"]) == TUI, (
            f"{name}.cast was recorded at {size['cols']}x{size['rows']}; the captures are "
            f"{TUI[0]}x{TUI[1]} — re-take it with tools/screencasts.py")


# A word with two or more dots and an alphabetic last part is a hostname or an account
# domain. Versions (`9.1.0.0`) and addresses end in digits and are not.
_HOSTLIKE = re.compile(r"\b(?:[a-z0-9-]+\.){2,}[a-z]{2,}\b", re.I)


def test_no_screencast_shows_an_estate_outside_the_lab():
    """`env list` prints every registered vCenter, and a session recorded against a
    personal configuration publishes each of them, in a file nobody reads by eye. The
    recorder refuses such a configuration before its first frame; this reads what was
    actually committed, because the refusal is in a tool and the file is what ships.

    Holds: design/README.md §Screencasts
    """
    from cli_shots import LAB_DOMAINS

    for name in _named():
        text = (CASTS / f"{name}.cast").read_text()
        # Terminal escapes carry no dots; the words between them are what a viewer sees.
        hosts = {found.lower() for found in _HOSTLIKE.findall(text)}
        foreign = sorted(host for host in hosts
                         if not host.endswith(tuple(domain.lower() for domain in LAB_DOMAINS)))
        assert not foreign, (
            f"{name}.cast shows something outside the lab domains: {foreign}\n"
            f"  Allowed: {', '.join('*' + domain for domain in LAB_DOMAINS)}")


def test_the_screencasts_show_both_surfaces_in_motion():
    """One inventory, two surfaces — the argument the whole site makes, and a section of
    recordings that showed only one of them would be making the other one's case for it.

    Holds: design/README.md §Screencasts
    """
    surfaces = {surface for _page, surface in _named().values()}
    assert surfaces == {"tui", "cli"}, f"the screencasts show {sorted(surfaces)} only"

    from site_data import PAGES

    for page in PAGES:
        auto = [cast.slug for cast in page.casts if cast.autoplay]
        assert len(auto) <= 1, (
            f"{page.slug} starts {len(auto)} recordings on its own: {auto} — two playing "
            "at once is two things nobody is watching")


def test_every_command_a_screencast_types_is_read_only():
    """The recordings are re-taken against a live lab whenever the screens they show have
    changed, and a verb that changes the estate would change it on every re-take. The
    refused verbs are `tools/cli_shots.py`'s — the same list the captures are held to.

    Holds: design/README.md §Screencasts
    """
    from cli_shots import REFUSED_VERBS
    from screencasts import CASTS as SCRIPTED

    for cast in SCRIPTED:
        if cast.surface != "cli":
            continue
        for step in cast.steps:
            command = step.keys.split("|", 1)[0]
            words = set(command.split())
            assert not (words & REFUSED_VERBS), (
                f"{cast.name} types `{command.strip()}`, which would change the estate")
            assert "-y" not in words and "--yes" not in words, (
                f"{cast.name} types `{command.strip()}` with confirmation skipped")
