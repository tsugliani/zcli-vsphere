#!/usr/bin/env python
"""Record one live vCenter's inventory into the file the demo fixture renders from.

The screenshots used to come from a Python literal in ``demo.py`` that somebody kept in
step with the lab by hand. It drifted, the way a second copy always does: the fixture
called its estate ``cloud`` while pointing at ``vcsa.zcli-qa.zpod.io``, so every picture
on the website named one vCenter and showed another. This is the half of the fix that
does not depend on remembering — the estate is read from the vCenter and written to a
file, and refreshing it is one command rather than an afternoon of editing dicts.

    uv run python tools/record_estate.py zcli-qa
    uv run python tools/record_estate.py cloud --out zcli_vsphere/estates/cloud.json

What is recorded is the *inventory*: the rows a property collector hands back, which is
exactly the shape ``demo.py`` already serves. What is not recorded is virtual hardware —
disks, NICs, CD drives, OVF properties. Those stay synthesised by ``demo._wire`` for two
reasons: the synthesis is what makes a screenshot deterministic, and recording real
hardware would drag real MAC addresses and datastore paths into a repository that
publishes its fixtures to a website.

Read-only by construction: this calls the same collectors ``find`` and ``ls`` do, and
nothing else. It refuses any environment outside the lab domains, because the operator's
own configuration on this machine holds production estates and a recorder pointed at one
would write it into the repository.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pyVmomi import vim, vmodl  # noqa: E402

from zcli_vsphere import config, inventory, vsphere  # noqa: E402
from zcli_vsphere import files as ds_files  # noqa: E402
from zcli_vsphere.objects import TYPES  # noqa: E402

# The estates a picture may be taken of. Same list `cli_shots.py` guards its captures
# with, and for the same reason: these are nested, disposable labs built to validate this
# tool, and anything else is somebody's actual infrastructure.
LAB_DOMAINS = (".zpod.io", ".zpod.lab", ".cloud.lab")

# Entries kept per datastore. Enough for the root of a busy one and the whole of a
# quiet one; anything past it is printed as dropped rather than left to be inferred.
FILE_CAP = 60

# Types with no managed object behind them: the vCenter itself, and a standard vSwitch,
# which is a stanza in a host's network config rather than an object vCenter holds. Both
# are rebuilt by the fixture from what *is* recorded.
SYNTHETIC = ("vc", "vss")

OUT_DIR = ROOT / "zcli_vsphere" / "estates"

# Keys whose value is a secret wherever it appears. The recorder writes into a repository
# that publishes its fixtures, so this is an allowlist inverted: a key that looks like a
# credential is dropped rather than reviewed later by somebody reading a 4000-line diff.
SECRET_KEY = re.compile(r"password|passwd|secret|token|credential|licen[sc]e|serial|"
                        r"thumbprint|privatekey|sessionid", re.I)


def _is_lab(host: str) -> bool:
    return any(str(host or "").lower().endswith(domain) for domain in LAB_DOMAINS)


def _moid(value) -> str | None:
    """The managed object id of anything pyVmomi hands back, or None if it is not one."""
    moid = getattr(value, "_moId", None)
    return str(moid) if moid else None


# The advanced-setting families a recording keeps whole, whatever their value. `Mem.` is
# the one the command was written for — the TPS and page-sharing tunables an operator
# audits across a cluster — and `Syslog.global.` is the other question people ask of a
# fleet. Everything else is kept only when it differs from its default.
SETTING_FAMILIES = ("Mem.", "Syslog.global.")


def _plain(value):
    """One property value, as something JSON can hold and the loader can rebuild.

    Four shapes, because a vCenter answers in four. Managed objects become
    ``{"$ref": moid}`` and lists of them become ``{"$count": n}`` — the count rather than
    the members deliberately, since ``demo._wire`` derives every edge in the fixture from
    inventory paths, and a recorded member list would be a second copy of something
    already stated. Data objects — a resource pool's usage, an allocation's shares — keep
    their type and their fields, because the pages read them as objects and a pyVmomi
    repr in a string is not one: recording those as ``str(value)`` is what made the first
    recording draw an empty resource-pool pane. Times become ``{"$date": ...}`` so a
    loader hands back a datetime rather than a string that only looks like one.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return {"$date": value.isoformat(timespec="seconds")}
    moid = _moid(value)
    if moid:
        return {"$ref": moid}
    if isinstance(value, (list, tuple)):
        if all(item is None or _moid(item) for item in value):
            return {"$count": len(value)}
        return [_plain(item) for item in value]
    if isinstance(value, vmodl.DynamicData):
        return {
            "$type": type(value).__name__,
            "fields": {
                prop.name: _plain(getattr(value, prop.name, None))
                for prop in type(value)._GetPropertyList()
                if getattr(value, prop.name, None) is not None
                and prop.name != "dynamicProperty"
            },
        }
    return str(value)


def _scrubbed(row: dict) -> dict:
    out = {}
    for key, value in row.items():
        if SECRET_KEY.search(key):
            continue
        if isinstance(value, str) and SECRET_KEY.search(value) and "=" in value:
            continue
        out[key] = _plain(value)
    return out


def record(env_name: str) -> dict:
    cfg = config.load()
    env = config.resolve_env(cfg, env_name)
    if env.name != env_name:
        raise SystemExit(
            f"asked for {env_name!r} and resolved {env.name!r} — name the environment "
            f"explicitly rather than letting the default answer")
    if not _is_lab(env.host):
        raise SystemExit(
            f"{env.name} is {env.host}, which is not one of {', '.join(LAB_DOMAINS)} — "
            f"a recorder writes what it reads into this repository, so it records labs "
            f"only")

    print(f"connecting to {env.name} · {env.host}", file=sys.stderr)
    session = vsphere.connect(env)

    rows: dict[str, list[dict]] = {}
    _by_moref: dict[str, object] = {}
    for tag in TYPES:
        # The synthetic types are *derived*, here and in the fixture, and recording one
        # writes a row that cannot be rebuilt: `vsw` rows carry the parsed switch itself,
        # which `_scrubbed` can only turn into its own repr — and the fixture then served
        # that string instead of deriving the switch from the host network configs it
        # already has. The vCenter row is built from the session for the same reason.
        if tag in SYNTHETIC:
            continue
        found = inventory.rows_for(session, tag)
        rows[tag] = [_scrubbed(row) for row in found]
        # The live objects, kept by moref: `_scrubbed` turns each row into JSON, and the
        # passes below read things that only the object itself carries.
        _by_moref.update({row["moref"]: row.get("obj") for row in found
                          if row.get("moref") and row.get("obj") is not None})
        print(f"  {tag:<4} {len(found):>4} rows", file=sys.stderr)

    # The MAC of each guest's first adapter, and nothing else about its hardware. Disks,
    # CD drives and OVF properties stay synthesised — that is what keeps a screenshot
    # deterministic — but a MAC is the one piece of hardware a *reader* searches for, and
    # a synthesised one means the website's two halves show the same VM under two different
    # addresses. Recorded so both say what the lab says.
    macs: dict[str, str] = {}
    for row in session.collect(vim.VirtualMachine, ["config.hardware.device"]):
        found = next((device.macAddress
                      for device in row.get("config.hardware.device") or []
                      if getattr(device, "macAddress", "")), "")
        if found:
            macs[row["moref"]] = found
    print(f"  macs {len(macs):>4} adapters", file=sys.stderr)

    # Where each VM's files live, which is the one thing that makes a datastore delete
    # refusable: `datastore files rm` will not touch a registered VM's home directory, and
    # `config.files.vmPathName` is what says which directory that is. One line per VM, and
    # on vSAN it is the object UUID — which is exactly the half nobody could guess.
    homes: dict[str, str] = {}
    for row in session.collect(vim.VirtualMachine, ["name", "config.files"]):
        where = getattr(row.get("config.files"), "vmPathName", "") or ""
        if where:
            homes[row["moref"]] = where
    print(f"  homes {len(homes):>3} virtual machines", file=sys.stderr)

    # What a datastore carries on the object rather than on the row: the NAS details, the
    # hosts it is mounted on, and what is registered. `mounts` reads all three off the
    # managed object — `share_of`, `mounted_on`, `registered_on` — so a fixture holding
    # only a moref makes both storage panes untestable without a hand-built stand-in, which
    # is what they had.
    stores: dict[str, dict] = {}
    for row in rows.get("ds", []):
        obj = _by_moref.get(row["moref"])
        if obj is None:
            continue
        nas = getattr(getattr(obj, "info", None), "nas", None)
        stores[row["moref"]] = {
            "nas": None if nas is None else {
                "server": getattr(nas, "remoteHost", "") or "",
                "folder": getattr(nas, "remotePath", "") or "",
                "type": getattr(nas, "type", "NFS") or "NFS",
                "access": getattr(nas, "accessMode", "readWrite") or "readWrite",
            },
            "hosts": [_moid(mount.key) for mount in getattr(obj, "host", None) or []
                      if _moid(getattr(mount, "key", None))],
            "vms": [{"name": vm.name, "template": bool(vm.config.template)}
                    for vm in getattr(obj, "vm", None) or []],
        }
    print(f"  ds    {len(stores):>4} with their NAS details", file=sys.stderr)

    # What is *on* each datastore. `datastore files list` reads the host datastore browser,
    # which no property collector answers for, so without this the fixture can draw a
    # datastore's capacity and nothing about its contents — and the one command a reader
    # follows an upload with would have no picture at all.
    #
    # Capped, and the cap is printed rather than silent: a vSAN datastore holding seventeen
    # VMs is several hundred files, and a fixture that carries all of them is a 200 KB diff
    # every time somebody powers a VM on in the lab.
    trees: dict[str, list[dict]] = {}
    for row in rows.get("ds", []):
        obj = _by_moref.get(row["moref"])
        if obj is None:
            continue
        try:
            walked = ds_files.tree(session, obj, ds_files.DsPath(row["name"]),
                                   depth=2).rows
        except Exception as exc:  # noqa: BLE001 - a datastore nobody can browse is a row
            print(f"  files  {row['name']}: {exc}", file=sys.stderr)
            continue
        # Breadth before depth when the cap bites: the *root* of a datastore is what a
        # listing shows first, and a depth-first cut kept four of a vSAN datastore's
        # twenty-one VM folders and then went deep into the first of them.
        top = [item for item in walked if item[0] == 0]
        deeper = [item for item in walked if item[0] > 0]
        kept = top + deeper[:max(0, FILE_CAP - len(top))]
        if len(walked) > len(kept):
            print(f"  files  {row['name']}: kept {len(kept)} of {len(walked)} entries "
                  f"({len(top)} at the root)", file=sys.stderr)
        trees[row["moref"]] = [
            {"path": entry.path.path, "kind": entry.kind, "size": entry.size,
             "modified": entry.modified.isoformat() if entry.modified else None,
             # vSAN's own name for the folder — the symlink beside the object UUID. Without
             # it the fixture's vSAN datastore is twenty-one rows of hex, which is what the
             # command looked like before it read this.
             "friendly": entry.friendly or None,
             "depth": depth}
            for depth, entry in kept
        ]
    print(f"  files {sum(len(v) for v in trees.values()):>4} entries across "
          f"{len(trees)} datastores", file=sys.stderr)

    # The VMkernel adapters on each host, by name. `mounts.vmknics` reads them off the
    # host object to offer "bind this mount to an adapter", and a reference carries no
    # `config` — so the wizard's adapter step was only ever testable against a stand-in.
    vmknics: dict[str, list[str]] = {}
    for row in rows.get("h", []):
        obj = _by_moref.get(row["moref"])
        found = [nic.device for nic in
                 getattr(getattr(getattr(obj, "config", None), "network", None),
                         "vnic", None) or []]
        if found:
            vmknics[row["moref"]] = found
    print(f"  h     {len(vmknics):>4} with their vmknics", file=sys.stderr)

    # Each host's network config, whole. A standard vSwitch is a stanza in here and nowhere
    # else — vCenter has no managed object for one — so without this the fixture cannot
    # answer what `switches.standard_switches` asks every host, and the network view's
    # switch rows exist only against a live vCenter.
    networks: dict[str, object] = {}
    switches = 0
    for row in rows.get("h", []):
        obj = _by_moref.get(row["moref"])
        # Not `config`: that name is the imported module in this function, and shadowing it
        # here is a bug this file has had once already.
        settings = getattr(getattr(obj, "config", None), "network", None)
        if settings is None:
            continue
        networks[row["moref"]] = _plain(settings)
        switches += len(settings.vswitch or [])
    print(f"  h     {len(networks):>4} network configs · {switches} standard switches",
          file=sys.stderr)

    # A cluster's DRS and HA configuration, which lives on the object rather than in any
    # property this tool collects: `configurationEx` is one fetch, and both blocks read it.
    # Without it the fixture's cluster page says `not available` twice — in the two
    # sections that now sit directly under UTILISATION, which is to say in every picture
    # of a cluster this repository publishes.
    clusters: dict[str, dict] = {}
    for row in rows.get("cl", []):
        obj = _by_moref.get(row["moref"])
        # Not `config`: that name is the imported module in this function, and shadowing it
        # here made every later `config.load()` a reference to a local.
        settings = getattr(obj, "configurationEx", None)
        if settings is not None:
            clusters[row["moref"]] = {"configurationEx": _plain(settings)}
    print(f"  cl    {len(clusters):>4} with their DRS and HA configuration", file=sys.stderr)

    # Each host's advanced settings — the values and the definitions that give them a type,
    # a default and a range. Not all thirteen hundred: a recording is a fixture, and thirteen
    # hundred rows per host is four megabytes of JSON to answer questions about fifty. What
    # is kept is what a page or a test reads — everything that differs from its default,
    # because that is what the host page shows, and the whole `Mem.` family, because that is
    # the audit the command was written for. The rest is named in the count below rather
    # than dropped quietly.
    settings: dict[str, dict] = {}
    kept = dropped = 0
    for row in rows.get("h", []):
        obj = _by_moref.get(row["moref"])
        host_config = getattr(obj, "config", None)
        if host_config is None:
            continue
        from zcli_vsphere import settings as settings_mod

        joined = settings_mod.of(host_config)
        wanted = {item.key for item in joined
                  if item.changed or item.key.startswith(SETTING_FAMILIES)}
        dropped += len(joined) - len(wanted)
        kept += len(wanted)
        definitions = {item.key: item
                       for item in (getattr(host_config, "optionDef", None) or [])}
        settings[row["moref"]] = {
            "option": [_plain(item) for item in (host_config.option or [])
                       if item.key in wanted],
            "optionDef": [_plain(definitions[key]) for key in sorted(wanted)
                          if key in definitions],
        }
    print(f"  h     {len(settings):>4} with {kept} advanced settings "
          f"({dropped} not recorded — changed and Mem.* only)", file=sys.stderr)

    about = session.content.about
    return {
        "meta": {
            "env": env.name,
            "host": env.host,
            "user": env.user,
            "api_version": getattr(about, "apiVersion", None),
            "product": getattr(about, "fullName", None),
            # Every relative time in the fixture is measured from this, so a recording made
            # today and one made in a month render the same ages rather than differing by
            # a month in every timestamp on screen.
            "captured_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "recorded_by": "tools/record_estate.py",
        },
        "rows": rows,
        "macs": macs,
        "homes": homes,
        "datastores": stores,
        "files": trees,
        "vmknics": vmknics,
        "networks": networks,
        "clusters": clusters,
        "settings": settings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("env", help="the environment to record, by name")
    parser.add_argument("--out", type=Path, help="where to write it")
    args = parser.parse_args(argv)

    estate = record(args.env)
    where = args.out or OUT_DIR / f"{args.env}.json"
    where.parent.mkdir(parents=True, exist_ok=True)
    where.write_text(json.dumps(estate, indent=1, sort_keys=True) + "\n")

    total = sum(len(rows) for rows in estate["rows"].values())
    shown = where.relative_to(ROOT) if where.is_relative_to(ROOT) else where
    print(f"wrote {shown} · {total} rows", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
