"""What a chosen compute target can actually reach.

Placement is not three independent questions. A datastore is only a candidate if the hosts
that would run the VM can see it, and the same goes for a portgroup — on a service-provider
vCenter, where a cluster reaches nine of the twenty datastores and a different one reaches
another six, offering all twenty is offering failure. So compute is chosen first, and the
rest of the form is what follows from it.

Everything here reads the properties the collector already fetched: a host carries its
``datastore`` and ``network`` lists, a cluster carries its ``host`` list. No round trips.
"""

from __future__ import annotations

from . import inventory

# What may be picked as a compute target, and what build_plan should be told about each.
# A vApp and a resource pool are both pools as far as a clone is concerned; a host is a
# placement constraint on top of one.
COMPUTE_TAGS = ("cl", "h", "rp", "va")

PLAN_KWARG = {"cl": "cluster", "rp": "pool", "va": "pool", "h": "host"}


def _morefs(value) -> set[str]:
    if value is None:
        return set()
    items = value if isinstance(value, (list, tuple)) else [value]
    out = set()
    for item in items:
        ref = getattr(item, "_moId", None) or getattr(getattr(item, "key", None), "_moId", None)
        if ref:
            out.add(ref)
        elif isinstance(item, str):
            out.add(item)
    return out


def _index(session, tags) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for tag in tags:
        try:
            for row in inventory.rows_for(session, tag):
                out.setdefault(row["moref"], row)
        except Exception:  # noqa: BLE001 - a type this account cannot see is not an error
            continue
    return out


def hosts_for(session, compute: dict) -> list[dict]:
    """The hosts that could actually run the VM, whatever kind of target was chosen.

    A pool or a vApp does not carry hosts, so the owning cluster is walked to — one hop up
    the parent chain per level, over rows already in the cache.
    """
    tag = compute.get("tag")
    if tag == "h":
        return [compute]

    if tag in ("rp", "va"):
        owners = _index(session, ("cl", "rp", "va"))
        seen: set[str] = set()
        node = compute
        while node is not None and node["moref"] not in seen:
            seen.add(node["moref"])
            parents = _morefs(node.get("parent"))
            node = next((owners[ref] for ref in parents if ref in owners), None)
            if node is not None and node.get("tag") == "cl":
                compute = node
                tag = "cl"
                break
        else:
            return []
        if tag != "cl":
            return []

    if tag == "cl":
        wanted = _morefs(compute.get("host"))
        return [r for r in inventory.rows_for(session, "h") if r["moref"] in wanted]
    return []


def placeable(rows: list[dict]) -> list[dict]:
    """Drop the networks nothing can be placed on.

    A switch's uplink portgroup carries the physical NICs; vCenter lists it beside the real
    ones and putting a VM on it fails. It is flagged rather than named, because an operator
    can rename it to anything.
    """
    return [r for r in rows if not r.get("_uplink")]


def reachable(session, compute: dict | None, tag: str) -> list[dict]:
    """Datastores or networks visible from a compute target, by name.

    With nothing chosen yet the answer is everything: a form that starts empty looks
    broken, and the first question is compute anyway.
    """
    rows = sorted(inventory.rows_for(session, tag), key=lambda r: r.get("name", "").lower())
    if tag == "pg":
        rows = placeable(rows)
    if compute is None:
        return rows

    prop = {"ds": "datastore", "pg": "network"}[tag]
    hosts = hosts_for(session, compute)
    if not hosts:
        return rows

    # The union, not the intersection: a cluster's hosts should all see the same storage,
    # and where one does not, that datastore is still a legal — if unwise — target. Saying
    # "not available here" about something vCenter would accept is worse than listing it.
    visible: set[str] = set()
    for host in hosts:
        visible |= _morefs(host.get(prop))
    if not visible:
        return rows
    return [r for r in rows if r["moref"] in visible]


def plan_kwargs(compute: dict | None) -> dict:
    """build_plan's placement arguments for a chosen target."""
    if compute is None:
        return {}
    key = PLAN_KWARG.get(compute.get("tag", ""))
    return {key: compute.get("name")} if key else {}
