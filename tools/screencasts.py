#!/usr/bin/env python
"""Record the website's screencasts — asciinema casts of the tool in motion.

A picture shows what a screen looks like; it cannot show the *rhythm* of using the thing:
a key pressed, the pane that answers, the next key. The website's captures are still
pictures, on purpose — a test renders each and the drift check compares them — and these
are the other kind: real sessions against the lab, recorded once, replayed in the browser
by asciinema-player. The recording is the text the terminal received, not a video, so a
sixty-second session is a few hundred kilobytes and every glyph in it is selectable.

Nobody types. Each cast is a script — a list of what to type and when for the CLI, a list
of keys and when for the TUI — because a recording that depends on somebody's hands is a
recording that cannot be taken again when the screen it shows has changed. The CLI half is
a pretend shell: it prints a prompt, types the command a character at a time, runs it and
pauses on the answer. The TUI half runs the app in a pseudo-terminal of the one declared
capture size, forwards everything it draws, and presses the keys on a schedule; asciinema
records what this process writes, which is exactly what the terminal would have shown.

Run against the capture-only configuration, the same one `tools/cli_shots.py` uses, for
the same reason: `env list` prints every registered vCenter, and a recording made against a
personal config publishes every one of them. `refuse_foreign_environments` stops before the
first frame if anything in that config sits outside the lab domains.

    uv run python tools/screencasts.py              # every cast, against the default lab
    uv run python tools/screencasts.py cli-overview # one of them
    uv run python tools/screencasts.py --list

The casts land in `site/website/assets/casts/` and `tools/build_site.py` embeds them; a
test fails if a page names one that was never recorded, or if one names an estate that is
not a lab.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import pty
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "website" / "assets" / "casts"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from capture_size import TUI as SIZE  # noqa: E402
from cli_shots import CAPTURE_CONFIG, refuse_foreign_environments  # noqa: E402

# Pauses longer than this are shortened at playback. A recording waits for a vCenter; a
# viewer should not.
IDLE_LIMIT = 2.5

# How the pretend shell types. Fast enough not to bore, slow enough to be read as typing.
KEYSTROKE = 0.045


@dataclass(frozen=True)
class Step:
    """One thing the driver does: type a command, or press keys, then wait.

    For the TUI, `keys` is either a string typed a character at a time — a search term — or
    a tuple of keys pressed one after another, each a whole escape sequence: an arrow is
    three bytes and one keystroke. `pace` is the gap between them, and it is what makes the
    recording read as a person: a search term arrives at typing speed, a cursor walks a
    list at the speed of somebody reading it.
    """

    keys: str | tuple[str, ...]   # a command line for the CLI; keys, or text to type, for the TUI
    wait: float                   # seconds to hold on the result before the next step
    comment: str = ""             # CLI only: printed above the prompt, the way a demo narrates
    pace: float = 0.14            # TUI only: seconds between one key and the next


# The keys the TUI script presses, named so the script reads as what it does.
DOWN, UP, RIGHT, LEFT = "\x1b[B", "\x1b[A", "\x1b[C", "\x1b[D"
ENTER, ESC, CTRL_K = "\r", "\x1b", "\x0b"


def browse(key: str, times: int) -> tuple[str, ...]:
    return (key,) * times


@dataclass(frozen=True)
class Cast:
    name: str
    title: str
    surface: str              # "tui" or "cli"
    steps: tuple[Step, ...] = field(default_factory=tuple)


# The lab a recording is made in. Read from the one list of test targets rather than
# written here, so the environment the casts show is the one the pictures are taken in.
def default_lab() -> str:
    with (ROOT / "tests" / "lab.toml").open("rb") as handle:
        return tomllib.load(handle)["default"]


# ── the casts ────────────────────────────────────────────────────────────────────────
#
# Two overviews, one per surface, each about a minute. A screencast is not a reference: it
# shows the shape of using the tool — connect, look, find one thing, read it — and stops.
# Every command here is read-only. `Q` at the end of the TUI script is the app's own quit.

CASTS: tuple[Cast, ...] = (
    Cast(
        name="cli-overview",
        title="zcli-vsphere — the CLI in a minute",
        surface="cli",
        steps=(
            Step("zcli-vsphere env list", 3.0,
                 "every vCenter you have registered — the default is marked"),
            Step("zcli-vsphere host list", 3.0,
                 "the hosts, with their state and what they carry"),
            Step("zcli-vsphere vm list", 4.0,
                 "every VM: power, guest, size, address, tools"),
            Step("zcli-vsphere find zbox-35", 3.0,
                 "one search over every object type"),
            Step("zcli-vsphere datastore list", 3.5,
                 "storage, with a usage bar per datastore"),
            Step("zcli-vsphere vsan capacity", 4.0,
                 "vSAN read from its own endpoint: usage by object type, and what dedup saves"),
            Step("zcli-vsphere vm list --json | jq -r '.[] | select(.power_state == \"poweredOn\") | .name'",
                 4.0,
                 "the same answer as data — every command takes --json"),
        ),
    ),
    Cast(
        name="tui-overview",
        title="zcli-vsphere — the TUI in a minute",
        surface="tui",
        steps=(
            # The explorer opens on Hosts & Clusters; give the inventory time to arrive
            # and the viewer time to read it.
            Step((), 4.5),
            # Walk the tree the way a person does: down through the hosts, the sidebar
            # answering for each one, then into the vApp.
            Step(browse(DOWN, 3), 1.2, pace=0.55),   # datacenter, cluster, esxi11
            Step(browse(DOWN, 3), 1.5, pace=0.55),   # esxi12, esxi13, the zbox-lab vApp
            Step((RIGHT,), 2.0),                     # expand it
            Step(browse(DOWN, 2), 2.5, pace=0.6),    # a VM inside it, summarised beside
            Step(("V",), 3.5),                       # the VMs & Folders lens
            Step((CTRL_K,), 1.4),                    # search everything
            Step("zbox-35", 2.5, pace=0.17),         # typed, so the results are seen narrowing
            Step((ENTER,), 5.5),                     # open the one match: its detail page
            Step(("x",), 1.8),                       # the actions pane — every verb, none on a bare key
            Step(browse(DOWN, 3), 2.0, pace=0.5),    # read down it
            Step((ESC,), 1.0),                       # close it
            Step((ESC,), 1.5),                       # back to the explorer
            Step(("3",), 3.0),                       # the Storage view
            Step(browse(DOWN, 2), 1.0, pace=0.5),    # down the datastores and back up
            Step(browse(UP, 2), 0.8, pace=0.5),
            Step((ENTER,), 5.0),                     # the vSAN datastore's page
            Step((ESC,), 1.5),
            Step(("4",), 2.5),                       # alarms — everything triggered, worst first
            Step(browse(DOWN, 3), 2.0, pace=0.5),
            Step(("?",), 4.5),                       # the help overlay
            Step((ESC,), 1.0),
            Step(("Q",), 1.0),                       # quit
        ),
    ),
)


def _cast(name: str) -> Cast:
    for cast in CASTS:
        if cast.name == name:
            return cast
    sys.exit(f"no cast named {name!r}; one of {', '.join(c.name for c in CASTS)}")


# ── the drivers: what asciinema records ──────────────────────────────────────────────


def _cli_binary() -> str:
    """The installed console script, beside the interpreter running this."""
    found = Path(sys.executable).with_name("zcli-vsphere")
    return str(found) if found.exists() else "zcli-vsphere"


def _type(text: str) -> None:
    for char in text:
        sys.stdout.write(char)
        sys.stdout.flush()
        time.sleep(KEYSTROKE)


def drive_cli(cast: Cast, env: str) -> None:
    """A pretend shell: comment, prompt, the command typed out, its answer, a pause."""
    binary = _cli_binary()
    for step in cast.steps:
        if step.comment:
            sys.stdout.write(f"\x1b[2m# {step.comment}\x1b[0m\n")
        sys.stdout.write("\x1b[32m$\x1b[0m ")
        sys.stdout.flush()
        time.sleep(0.6)
        _type(step.keys)
        time.sleep(0.35)
        sys.stdout.write("\n")
        sys.stdout.flush()
        # Through a shell, because one line pipes into jq. `-e` is added to the tool's
        # own invocation rather than typed, so what the viewer reads is the command they
        # would type with that lab as their default.
        line = step.keys.replace("zcli-vsphere", f"{binary} -e {env}", 1)
        subprocess.run(line, shell=True, check=False)
        sys.stdout.write("\n")
        sys.stdout.flush()
        time.sleep(step.wait)


def drive_tui(cast: Cast, env: str) -> None:
    """Run the app in a pseudo-terminal, forward what it draws, press keys on schedule.

    The app is a child on a pty of the capture size; this process is the terminal it
    believes it is talking to. Its output is copied to our stdout — which is what asciinema
    is recording — and the keys are written to the pty on a schedule laid out up front:
    every key at its own moment, the step's pace apart, the step's wait after the last.

    One loop does both, and that is the point. The first version pressed a step's keys in
    a row with a `sleep` between them and forwarded output only between steps — so the app
    drew every intermediate frame while nobody was copying it, the frames all landed in
    one burst, and `zbox-35` appeared in the palette fully typed. Output is forwarded
    between every key here, so what asciinema records is what the terminal showed when.

    `--theme dark` because a pty has nobody to answer the background-colour query, and the
    site's default is dark; `--no-mouse` because no mouse will arrive.
    """
    cols, rows = SIZE
    pid, fd = pty.fork()
    if pid == 0:                                                     # the app
        os.environ.update(TERM="xterm-256color", COLORTERM="truecolor",
                          COLUMNS=str(cols), LINES=str(rows))
        os.execv(_cli_binary(), ["zcli-vsphere", "-e", env, "--theme", "dark",
                                 "tui", "--no-mouse"])
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    out = sys.stdout.buffer

    # (moment, key) for the whole session, from the start of the app.
    schedule: list[tuple[float, str]] = []
    at = 0.0
    for step in cast.steps:
        keys = tuple(step.keys) if isinstance(step.keys, str) else step.keys
        for index, key in enumerate(keys):
            schedule.append((at + index * step.pace, key))
        at += max(len(keys) - 1, 0) * step.pace + step.wait
    started = time.monotonic()
    deadline = started + at + 60

    while True:
        ready, _, _ = select.select([fd], [], [], 0.02)
        if fd in ready:
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            out.write(data)
            out.flush()
        now = time.monotonic() - started
        while schedule and now >= schedule[0][0]:
            os.write(fd, schedule.pop(0)[1].encode())
        if now > deadline:
            os.kill(pid, signal.SIGTERM)
            break
    os.waitpid(pid, 0)


# ── recording ────────────────────────────────────────────────────────────────────────


def record(cast: Cast, env: str) -> Path:
    """One cast, via asciinema, headless, at the capture size."""
    if shutil.which("asciinema") is None:
        sys.exit("asciinema is not installed — https://asciinema.org/")
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / f"{cast.name}.cast"
    driver = f"{sys.executable} {Path(__file__).resolve()} --drive {cast.name} --env {env}"
    command = ["asciinema", "rec", "--overwrite", "--headless",
               "--window-size", f"{SIZE[0]}x{SIZE[1]}",
               "--idle-time-limit", str(IDLE_LIMIT),
               "--title", cast.title, "-c", driver, str(target)]
    environment = {**os.environ, "ZCLI_VSPHERE_CONFIG_DIR": str(CAPTURE_CONFIG),
                   "COLORTERM": "truecolor", "TERM": "xterm-256color"}
    subprocess.run(command, check=True, env=environment)
    _tidy(target, cast)
    return target


def _tidy(path: Path, cast: Cast) -> None:
    """Rewrite the header to what the page needs and nothing that would differ per machine.

    asciinema records the command it ran — which here is an absolute path into whoever's
    checkout — and the recording machine's shell. Neither is the recording, and both would
    make a re-take differ in a line no reviewer should have to read past.
    """
    lines = path.read_text().splitlines()
    head = json.loads(lines[0])
    kept = {"version": head["version"], "term": {"cols": SIZE[0], "rows": SIZE[1]},
            "timestamp": head.get("timestamp"), "title": cast.title,
            "idle_time_limit": IDLE_LIMIT}
    path.write_text("\n".join([json.dumps(kept, separators=(",", ":")), *lines[1:]]) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("names", nargs="*", help="which casts; all of them by default")
    parser.add_argument("--env", default=None, help="the lab to record in (tests/lab.toml)")
    parser.add_argument("--list", action="store_true", help="name the casts and stop")
    parser.add_argument("--drive", metavar="NAME", help=argparse.SUPPRESS)  # the child side
    args = parser.parse_args()
    env = args.env or default_lab()

    if args.list:
        for cast in CASTS:
            print(f"{cast.name:<14} {cast.surface:<4} {cast.title}")
        return
    if args.drive:
        cast = _cast(args.drive)
        (drive_tui if cast.surface == "tui" else drive_cli)(cast, env)
        return

    refuse_foreign_environments(CAPTURE_CONFIG)
    wanted = [_cast(name) for name in args.names] or list(CASTS)
    for cast in wanted:
        target = record(cast, env)
        print(f"recorded {target} ({target.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
