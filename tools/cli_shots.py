#!/usr/bin/env python
"""Capture the CLI's own output as SVG, so the website can show both surfaces.

The TUI's pictures come out of the snapshot suite, which means a screen cannot appear on
the website unless a test renders it. The CLI had no equivalent: its examples were typed
by hand into the page, and one of them named a field that did not exist.

So these are captured the same way an operator would — by running the command with
`--svg`, against a real vCenter — and committed beside the TUI shots. A live environment
is needed to refresh them, like `tools/capture.py`; the site builds from what is committed.

    uv run python tools/cli_shots.py cloud
    uv run python tools/cli_shots.py cloud --only host-info

The pairing with a TUI shot is in `tools/site_data.py`: a use case names one of each, and
the website offers them as two tabs over the same question.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "website" / "assets" / "cli"

# (name, [command], width) — the width is what the terminal would have been, because the
# CLI draws to the space it is given and a 200-column capture is unreadable on a phone.
SHOTS: list[tuple[str, list[str], int]] = [
    ("vm-list", ["vm", "list", "--limit", "8"], 120),
    ("vm-info", ["vm", "info", "vcsa", "-s", "identity, utilisation, vmware-tools"], 120),
    ("host-info", ["host", "info", "esxi11.cloud.zpod.io",
                   "-s", "state, hardware, load"], 120),
    ("host-storage", ["host", "info", "esxi11.cloud.zpod.io", "-s", "storage-devices"], 130),
    ("host-network", ["host", "info", "esxi11.cloud.zpod.io",
                      "-s", "network-topology, vmkernel-ports"], 120),
    ("ds-info", ["ds", "info", "NFS-01"], 120),
    ("find", ["find", "vcsa"], 110),
    ("updates", ["updates"], 120),
    ("events", ["events", "esxi11.cloud.zpod.io", "-n", "8"], 120),
    ("tasks", ["vm", "tasks"], 120),
    ("nic-targets", ["vm", "net", "targets", "vcsa"], 110),
    ("inspect", ["inspect", "esxi11.cloud.zpod.io"], 120),
]


def capture(env: str, name: str, argv: list[str], width: int) -> bool:
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / f"{name}.svg"
    result = subprocess.run(
        ["uv", "run", "zcli-vsphere", "-e", env, *argv, "--svg", str(target)],
        cwd=ROOT, capture_output=True, text=True,
        # The CLI draws to the terminal width it is told about; a capture has no terminal.
        env={**dict(**__import__("os").environ), "COLUMNS": str(width)},
    )
    if result.returncode != 0 or not target.exists():
        print(f"  ! {name}: exit {result.returncode} {result.stderr.strip()[:120]}")
        return False
    print(f"  ✓ {name}  ({target.stat().st_size // 1024} KB)")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("env", help="which registered environment to capture against")
    parser.add_argument("--only", help="one shot by name")
    args = parser.parse_args()

    wanted = [s for s in SHOTS if not args.only or s[0] == args.only]
    if not wanted:
        sys.exit(f"no shot named {args.only!r} — have: " + ", ".join(n for n, _, _ in SHOTS))

    print(f"capturing {len(wanted)} CLI shots against {args.env}")
    failed = [name for name, argv, width in wanted if not capture(args.env, name, argv, width)]
    if failed:
        sys.exit(f"{len(failed)} failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
