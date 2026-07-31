#!/usr/bin/env python
"""Capture a real vCenter's inventory shape as a test fixture, anonymised.

The demo fixture is hand-written and therefore only ever contains what someone thought to
put in it. Real environments are stranger: a cluster whose hosts see nine of twelve
datastores, thirty-six portgroups across two switches, folders nested three deep, a vApp
whose members live in a different folder from the vApp. Those are the shapes that break
code, and they cannot be invented convincingly.

So this reads an environment and writes what the collector saw — structure only. Property
values that are managed objects become morefs; anything richer (a cluster's `summary`, a
VM's hardware) is dropped, because the fixture exists to test *topology*: parenting,
reachability, placement, search.

Anonymisation is on unless a host is under a domain named with --keep. Names become
``<Type><NN>`` and sites become real city names, so a fixture reads like an inventory
rather than like a redaction.

    uv run python tools/capture.py <env> tests/fixtures/provider.json
    uv run python tools/capture.py <env> tests/fixtures/lab.json --keep zpod.io
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from zcli_vsphere import config, inventory, log  # noqa: E402
from zcli_vsphere.objects import TYPES  # noqa: E402
from zcli_vsphere.vsphere import connect  # noqa: E402

# Reference properties worth keeping: they are what every hierarchy, every reachability
# question and every "what is related to this" answer is built from.
REFS = ("parent", "host", "vm", "datastore", "network", "resourcePool", "childEntity",
        "runtime.host", "summary.hostMember", "_switch_ref")

# Scalars worth keeping: enough for a row to render and to be told apart.
SCALARS = ("name", "path", "tag", "moref", "runtime.powerState", "runtime.connectionState",
           "runtime.inMaintenanceMode", "config.template", "config.guestFullName",
           "summary.type", "summary.capacity", "summary.freeSpace", "summary.accessible",
           "config.hardware.numCPU", "config.hardware.memoryMB", "guest.ipAddress",
           "guest.hostName", "config.managedBy", "summary.numPorts", "_kind", "_vlan",
           "_uplink")

# One readable name per type, in place of whatever the environment calls things.
TYPE_NAME = {
    "vm": "VirtualMachine", "tpl": "Template", "h": "HostSystem",
    "cl": "ClusterComputeResource", "rp": "ResourcePool", "va": "VirtualApp",
    "f": "Folder", "ds": "Datastore", "pod": "StoragePod", "pg": "Network",
    "dvs": "DistributedVirtualSwitch", "dc": "Datacenter",
}

# Sites, for the handful of names that read like places. Enough of them that a big
# inventory does not repeat, and none of them anybody's actual datacentre.
SITES = ("london", "paris", "tokyo", "madrid", "oslo", "lisbon", "vienna", "dublin",
         "porto", "prague", "athens", "helsinki")


def morefs(value) -> list[str]:
    items = value if isinstance(value, (list, tuple)) else [value]
    out = []
    for item in items:
        if item is None:
            continue
        ref = getattr(item, "_moId", None) or getattr(getattr(item, "key", None), "_moId", None)
        if ref:
            out.append(ref)
        elif isinstance(item, str) and re.match(r"^[a-z-]+-[a-zA-Z0-9-]+$", item):
            out.append(item)
    return out


class Anonymiser:
    """Stable renaming: the same object gets the same new name every run."""

    def __init__(self, keep: str = ""):
        self.keep = keep
        self.names: dict[str, str] = {}
        self.counts: dict[str, int] = {}
        self.addresses: dict[str, str] = {}

    def keeps(self, name: str) -> bool:
        return bool(self.keep) and name.endswith(self.keep)

    def name_for(self, tag: str, moref: str, original: str) -> str:
        if self.keeps(original):
            return original
        # vSphere's four inventory root folders are structure, not anyone's data, and
        # renaming them breaks every lens: folder_root() reads the second path component.
        if tag == "f" and original in ("vm", "host", "network", "datastore"):
            return original
        if moref in self.names:
            return self.names[moref]
        kind = TYPE_NAME.get(tag, "Object")
        self.counts[kind] = self.counts.get(kind, 0) + 1
        index = self.counts[kind]
        # A VM gets a site as well as a number, because a name like `paris-VirtualMachine03`
        # is the kind of thing an inventory actually contains and is easier to talk about.
        if tag in ("vm", "tpl"):
            new = f"{SITES[(index - 1) % len(SITES)]}-{kind}{index:02d}"
        else:
            new = f"{kind}{index:02d}"
        self.names[moref] = new
        return new

    def address(self, value: str) -> str:
        """A stable private address, so IPs stay distinct without being real ones."""
        if value not in self.addresses:
            n = len(self.addresses) + 1
            self.addresses[value] = f"10.{20 + n // 250}.{n % 250}.{10 + n % 200}"
        return self.addresses[value]


def capture(env_name: str, keep: str) -> dict:
    log.setup(quiet=True)
    session = connect(config.resolve_env(config.load(), env_name))
    anon = Anonymiser(keep)

    raw: dict[str, list[dict]] = {}
    for tag in TYPES:
        try:
            raw[tag] = inventory.rows_for(session, tag)
        except Exception as exc:  # noqa: BLE001 - a type this account cannot see is not fatal
            print(f"  {tag}: unavailable ({str(exc)[:40]})")
            raw[tag] = []

    # Name everything first: paths are rebuilt from the new names, so every component has
    # to be known before any path is written.
    for tag, rows in raw.items():
        for row in rows:
            anon.name_for(tag, row["moref"], row.get("name", ""))

    # Paths are rebuilt from the parent chain rather than by matching path components
    # against names: two objects can share a name, and the string version renamed whichever
    # it found first. The chain is exact.
    by_moref = {r["moref"]: (tag, r) for tag, rows in raw.items() for r in rows}

    def new_path(row: dict, tag: str) -> str:
        parts, seen = [], set()
        node, node_tag = row, tag
        while node is not None and node["moref"] not in seen:
            seen.add(node["moref"])
            parts.append(anon.name_for(node_tag, node["moref"], node.get("name", "")))
            parent = next(iter(morefs(node.get("parent"))), None)
            found = by_moref.get(parent) if parent else None
            node_tag, node = found if found else (None, None)
        return "/" + "/".join(reversed(parts))

    out: dict[str, list[dict]] = {}
    for tag, rows in raw.items():
        captured = []
        for row in rows:
            new = {"tag": tag, "moref": row["moref"]}
            for key in SCALARS:
                if key in ("tag", "moref"):
                    continue
                if key not in row:
                    continue
                value = row[key]
                if key == "name":
                    value = anon.name_for(tag, row["moref"], value)
                elif key == "path":
                    value = new_path(row, tag)
                elif key in ("guest.ipAddress",) and isinstance(value, str):
                    value = anon.address(value)
                elif key == "guest.hostName" and isinstance(value, str):
                    value = value if anon.keeps(value) else anon.names.get(row["moref"], value)
                elif not isinstance(value, (str, int, float, bool, type(None))):
                    continue
                new[key] = value
            for key in REFS:
                if key in row and row[key] is not None:
                    refs = morefs(row[key])
                    if refs:
                        new[key] = refs
            captured.append(new)
        out[tag] = captured

    return {
        "env": {
            "name": env_name if keep else "provider",
            "api_version": session.env.api_version,
            "anonymised": not keep,
        },
        "rows": out,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("env")
    parser.add_argument("out")
    parser.add_argument("--keep", default="", help="Domain whose names may stay, e.g. zpod.io")
    args = parser.parse_args()

    data = capture(args.env, args.keep)
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n")
    counts = "  ".join(f"{tag}:{len(rows)}" for tag, rows in data["rows"].items() if rows)
    print(f"wrote {path} ({path.stat().st_size // 1024} KB)\n  {counts}")


if __name__ == "__main__":
    main()
