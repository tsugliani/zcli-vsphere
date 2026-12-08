#!/usr/bin/env python
"""The OSA twin of the `vsan-health` / `vsan-disks` CLI shots, rendered from the anonymised
capture rather than a lab.

The only OSA vSAN cluster in reach is a production one that cannot be captured against and
whose identifiers must never ship — so its shots are drawn from `tests/fixtures/vsan-osa.json`
(hosts already `esx-NN`, disks already synthetic) through the *same* renderer and the same
`--svg` export the live ESA shots use. Only the data is replayed; the picture is the tool's.

    uv run python tools/vsan_osa_shots.py

Writes `vsan-health-osa.svg` and `vsan-disks-osa.svg` beside the live shots. The disk list
is trimmed to one host's disk groups: a real OSA cluster has dozens, and the point of the
picture is the cache/capacity split, not its length.
"""
from __future__ import annotations

import json
import os
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
OUT = ROOT / "site" / "website" / "assets" / "cli"
FIXTURE = ROOT / "tests" / "fixtures" / "vsan-osa.json"


def _disks(fixture):
    """One host's disk groups — cache SSD then its capacity disks — so the split shows
    without the length of a whole cluster."""
    from zcli_vsphere import vsan
    host = fixture["hosts"][0]
    groups = []
    for group in host["diskGroups"][:2]:
        disk_group = vsan.DiskGroup(host["name"], "disk group")
        if group["cache"]:
            disk_group.disks.append(vsan.Disk(host["name"], group["cache"]["name"], "cache",
                                              group["cache"]["capacity_bytes"], "mounted"))
        for cap in group["capacity"]:
            disk_group.disks.append(vsan.Disk(host["name"], cap["name"], "capacity",
                                              cap["capacity_bytes"], "mounted"))
        groups.append(disk_group)
    return vsan.DisksReport(fixture["cluster"], fixture["architecture"], groups)


def _shoot(name: str, argv: list[str], width: int, stub_attr: str, value) -> None:
    import typer
    from typer.testing import CliRunner

    from zcli_vsphere import vsan
    from zcli_vsphere.cli import Ctx, main
    from zcli_vsphere.demo import DemoSession

    svg = OUT / f"{name}.svg"
    os.environ["COLUMNS"] = str(width)
    session = DemoSession()

    wrapper = typer.Typer(add_completion=False)

    @wrapper.command()
    def _entry() -> None:
        main()

    with patch.object(vsan, stub_attr, lambda *_a, **_k: value), \
            patch.object(Ctx, "session", lambda self, name=None: session), \
            patch.object(sys, "argv", ["zcli-vsphere", "--svg", str(svg), *argv]), \
            redirect_stdout(StringIO()):
        result = CliRunner().invoke(wrapper, [])
    if result.exit_code != 0:
        raise SystemExit(f"{name}: exit {result.exit_code}\n{result.output}")
    print(f"  ✓ {name}  ({svg.stat().st_size // 1024} KB)")


def main() -> None:  # noqa: F811 - a script entry point, not the CLI's main
    fixture = json.loads(FIXTURE.read_text())
    print(f"rendering the OSA vSAN disk shot from {FIXTURE.name} "
          f"({fixture['architecture']}, health {fixture['health']['overall']})")
    _shoot("vsan-disks-osa", ["vsan", "disks"], 132, "disks", _disks(fixture))


if __name__ == "__main__":
    main()
