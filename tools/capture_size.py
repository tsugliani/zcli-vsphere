"""The terminal geometry every committed capture is taken at.

One place, because it was nine. The TUI snapshots carried a default plus eight per-test
overrides and the CLI captures seven different widths, each widened by whoever hit a
truncation that day — and the cost is only visible on the pages that carry them. The
website scales a capture to its column, so a 150-wide shot renders in smaller text than
the 100-wide one beside it, and a reader comparing two screens is comparing two zoom
levels. The build book and the README do the same.

    from capture_size import TUI, CLI_WIDTH

Both are overridable from the environment, which is what makes a second size a command
rather than a patch::

    ZCLI_CAPTURE_TUI=100x30 uv run pytest -m snapshot --snapshot-update
    ZCLI_CAPTURE_CLI_WIDTH=100 uv run python tools/cli_shots.py cloud

Note what that does and does not give you. It re-takes the *committed* pictures at the new
size — it does not keep two sets. Carrying more than one resolution at a time means a
second snapshot directory and a second capture directory, and a decision about which one
each page shows; the override is here so that experiment costs a command, and so the day
somebody wants it the size is already read from one place rather than typed in ninety.

**Changing either value rewrites every picture in the repository.** That is a reviewable
event — `tools/svg_drift.py` will show all of them as changed against the last release —
and not something to do in passing.
"""

from __future__ import annotations

import os


def _size(name: str, fallback: tuple[int, int]) -> tuple[int, int]:
    """`140x40` from the environment, or the value below."""
    raw = os.environ.get(name, "").lower().strip()
    if not raw:
        return fallback
    try:
        columns, rows = (int(part) for part in raw.split("x", 1))
    except ValueError:
        raise SystemExit(f"{name} must look like 140x40, not {raw!r}") from None
    return columns, rows


def _width(name: str, fallback: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return fallback
    if not raw.isdigit():
        raise SystemExit(f"{name} must be a number of columns, not {raw!r}")
    return int(raw)


# 120x36, chosen from what the captures themselves say rather than from a guess about
# terminals. Three numbers decided it:
#
# * `NARROW_TERMINAL` is 90, so anything from 100 up is captured in the app's full layout.
# * The CLI captures' content has a median width of **95 columns**, and only four of the
#   forty-eight exceed 120. At 140 half of them carried forty columns of dead space.
# * These are read as pictures, not replayed in a terminal. Scaled into a page column of
#   roughly 800px that is 6.7px per character at 120 and 5.7px at 140, and the smaller of
#   those is the one people squint at.
#
# 36 rows is the tallest pane this app draws with room left, so a modal at
# `max-height: 85%` is not cropped by the terminal it was captured in.
TUI: tuple[int, int] = _size("ZCLI_CAPTURE_TUI", (120, 36))

# The CLI has no terminal: `cli_shots.py` sets `COLUMNS` and the height is however many
# lines the command printed. So only the width is a decision, and it is the same number as
# the TUI's columns — the two surfaces sit side by side on every page of the website, and
# two widths there is the comparison arguing with itself.
#
# A floor rather than a fixed width, which is the one thing this file used to get wrong. A
# command draws to the terminal it is given and the *terminal* wraps what does not fit, so a
# capture taken at a width narrower than the rows photographs the wrapping: ten of the
# fifty-three shots carried a folded last column, and the reader had no way to tell that
# from how the command behaves. `cli_shots.fitting_width` measures what each one needs and
# widens only those, so the median shot is still this number and none of them wraps.
CLI_WIDTH: int = _width("ZCLI_CAPTURE_CLI_WIDTH", TUI[0])
