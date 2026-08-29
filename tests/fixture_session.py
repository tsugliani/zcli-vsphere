"""Replay a captured inventory as a session, for tests that need a real topology.

The hand-written demo fixture is a good vCenter: one cluster, one datastore, tidy folders.
Real ones are not, and the differences are where the code breaks — a cluster whose hosts
reach nine of twelve datastores, thirty-six portgroups across two switches, folders three
deep, and forty VMs whose parent folder the account is not permitted to see, so their
inventory path is a single component.

Captured with ``tools/capture.py``, anonymised on the way out. What is kept is structure:
morefs, names, paths, and the reference properties every hierarchy is built from. What is
dropped is everything richer — a cluster's ``summary``, a VM's hardware — so a page needing
those degrades here exactly as it does against an account without the privilege.
"""

from __future__ import annotations

import json
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


class Ref:
    """A managed object reference. Only ``_moId`` is ever read from one."""

    def __init__(self, moid: str):
        self._moId = moid

    def __repr__(self) -> str:  # pragma: no cover - debugging only
        return f"Ref({self._moId})"


REF_KEYS = ("parent", "host", "vm", "datastore", "network", "resourcePool", "childEntity",
            "runtime.host", "summary.hostMember")


class FixtureSession:
    """Enough of a Session to answer inventory questions from a captured file."""

    def __init__(self, name: str = "provider"):
        data = json.loads((FIXTURES / f"{name}.json").read_text())
        self.fixture_name = name
        self.anonymised = data["env"].get("anonymised", True)
        self.supports_updates = False
        self.reconnects = 0
        self._rows: dict[str, list[dict]] = {}
        self._built: dict[str, list[dict]] = {}

        from zcli_vsphere.config import Environment

        self.env = Environment(
            name=data["env"]["name"], host=f"{data['env']['name']}.invalid",
            user="tester", password="", insecure=True,
            api_version=data["env"].get("api_version"),
        )

        for tag, rows in data["rows"].items():
            built = []
            for row in rows:
                new = dict(row)
                for key in REF_KEYS:
                    if key in new:
                        refs = [Ref(m) for m in new[key]]
                        # A single-valued property must not become a list, or every caller
                        # that reads `.parent._moId` sees a list and quietly finds nothing.
                        new[key] = refs[0] if key in ("parent", "runtime.host") else refs
                # `_switch_ref` is a plain moref string on real rows, not a reference.
                if isinstance(row.get("_switch_ref"), list):
                    new["_switch_ref"] = row["_switch_ref"][0] if row["_switch_ref"] else ""
                built.append(new)
            self._rows[tag] = built

    # ── the Session surface the inventory uses ───────────────────────────────
    def cached(self, tag: str, builder=None) -> list[dict]:
        if tag in self._rows:
            return self._rows[tag]
        if builder is None:
            return []
        return self._built.setdefault(tag, builder())

    def prefetch(self, obj, _props=()):
        """The read-once wrapper, as the real session returns. No wire here to save."""
        from zcli_vsphere.vsphere import Cached

        return Cached(obj) if obj is not None else None

    def collect(self, _vim_type=None, props=(), *_args, **_kw) -> list[dict]:
        raise NotImplementedError(f"the fixture has no collector for {props}")

    def collect_many(self, wants) -> dict:
        # The batched spelling of `collect`, and the same honest answer: a caller that
        # reaches the collector against this fixture is a caller `cached` should serve.
        return {want: self.collect(want[0], want[1]) for want in wants}

    def collect_for(self, objs, _props) -> dict[str, dict]:
        return {getattr(obj, "_moId", ""): {} for obj in objs}

    def invalidate(self, tag: str | None = None) -> None:
        self._built.clear()

    def keep_alive(self, every: float = 600.0) -> None:
        """Nothing to keep alive: there is no session behind this one."""

    def recover(self, _exc) -> bool:
        return False

    def relogin(self) -> None:
        """There is no session to take back."""

    def retrying(self, call):
        return call()

    def path(self, ref: str) -> str:
        for rows in self._rows.values():
            for row in rows:
                if row["moref"] == ref:
                    return row.get("path", "")
        return ""

    def paths(self) -> dict[str, str]:
        return {r["moref"]: r.get("path", "")
                for rows in self._rows.values() for r in rows}

    def by_path(self, wanted: str) -> list[str]:
        import fnmatch

        wanted = wanted.rstrip("/")
        paths = self.paths()
        if any(ch in wanted for ch in "*?["):
            return [ref for ref, path in paths.items() if fnmatch.fnmatchcase(path, wanted)]
        return [ref for ref, path in paths.items() if path == wanted]

    def children(self, ref: str) -> list[str]:
        return [r["moref"] for rows in self._rows.values() for r in rows
                if getattr(r.get("parent"), "_moId", None) == ref]

    def datacenter_name(self) -> str:
        rows = self._rows.get("dc") or []
        return rows[0].get("name", "") if rows else ""

    def alarms(self) -> list:
        return []

    def tasks(self) -> list:
        return []
