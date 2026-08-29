"""Every object a page mentions, as something you can open.

A detail page is full of references — the host a VM runs on, the datastores its disks sit
on, the portgroups its NICs are in — and following one used to mean going back to the
explorer and finding it by hand. This module answers one question for any object: what else
is worth going to from here.

Nothing here costs a round trip. Every reference is already on the row, because the
collector fetched it, and every target comes from the per-session inventory cache. The
whole thing is dictionary lookups over data the tool has already read.
"""

from __future__ import annotations

import contextlib

from . import inventory
from .objects import HIERARCHIES, PALETTE_ORDER, TYPES, is_root_folder

# Reference properties the collector already fetches, and the types each can point at. A
# property is listed against several tags where vSphere allows several: ``resourcePool``
# holds both plain pools and vApps, because a vApp *is* a resource pool.
FORWARD: dict[str, tuple[str, ...]] = {
    "vm": ("vm", "tpl"),
    "host": ("h",),
    "datastore": ("ds",),
    "network": ("pg",),
    "resourcePool": ("rp", "va"),
    "childEntity": ("ds", "pod", "f", "vm", "tpl", "pg", "vds", "cl", "h"),
    # A switch records its members on the summary rather than in a `host` property, so the
    # forward direction needs the real name too — otherwise a switch page reaches its
    # portgroups but not the hosts it spans.
    "summary.hostMember": ("h",),
}

# Single references rather than lists, and the types they resolve against. ``_switch_ref``
# is put on portgroup rows by inventory.enrich_networks; a DVPG's own parent is the folder
# its switch lives in, so the switch would otherwise be unreachable from it.
SINGLE: dict[str, tuple[str, ...]] = {
    "runtime.host": ("h",),
    # Either kind of switch: a standard portgroup's parent is one host's vSwitch, and that
    # row is synthesised — without this a standard portgroup could reach its host and its
    # VMs and not the switch it is defined on.
    "_switch_ref": ("vds", "vss"),
    "_host_moref": ("h",),
    "parent": ("dc", "f", "cl", "pod", "vds", "rp", "va", "h"),
}

# The direction an object does not record, as (container type, the property it records its
# members in). A VM knows neither its datastores nor its networks — but every datastore lists
# its VMs, and so does every portgroup, so the answer is found by asking them instead.
#
# The property has to travel with the pair rather than with the type: a datastore records
# both ``vm`` and ``host``, and which one to read depends entirely on what is being looked
# for. Keying it on the container alone is why a host page reached no datastores at all.
MEMBER_OF: dict[str, tuple[tuple[str, str], ...]] = {
    "vm": (("ds", "vm"), ("pg", "vm"), ("va", "vm"), ("rp", "vm")),
    "tpl": (("ds", "vm"), ("pg", "vm"), ("rp", "vm")),
    "h": (("cl", "host"), ("ds", "host"), ("pg", "host"), ("vds", "summary.hostMember")),
}


def contains(tag: str) -> tuple[str, ...]:
    """Types that can sit inside this one, from the explorer's own hierarchy table.

    Derived rather than restated: the four lenses already describe every containment edge
    in the product, and a second copy of that knowledge would drift from the first.
    """
    out: list[str] = []
    for lens in HIERARCHIES.values():
        for child in lens.get(tag, ()):
            if child not in out:
                out.append(child)
    return tuple(out)


def _morefs(value) -> set[str]:
    """The moref ids in a reference property, in any of the three shapes vSphere uses.

    A plain managed object; a string, which is how enriched rows carry a reference they
    resolved earlier; or a data object wrapping one — ``vim.Datastore.HostMount`` is the
    case that matters, where the host is on ``.key`` and there is no ``_moId`` at all. The
    first version handled only the first shape, which is why a datastore listed no hosts
    and a switch no portgroups.
    """
    if value is None:
        return set()
    items = value if isinstance(value, (list, tuple)) else [value]
    out: set[str] = set()
    for item in items:
        if item is None:
            continue
        if isinstance(item, str):
            out.add(item)
            continue
        ref = getattr(item, "_moId", None) or getattr(getattr(item, "key", None), "_moId", None)
        if ref:
            out.add(ref)
    return out


def _index(session, tags) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for tag in tags:
        try:
            rows = inventory.rows_for(session, tag)
        except Exception:  # noqa: BLE001 - a type this account cannot see is not an error
            continue
        for row in rows:
            out.setdefault(row["moref"], row)
    return out


def related(session, row: dict) -> list[tuple[str, list[dict]]]:
    """Objects reachable from this one, grouped by type in palette order.

    Groups rather than one flat list, because "which datastore" and "which network" are
    different questions and a mixed list of twenty rows answers neither quickly.
    """
    from . import inventory

    # The walk below reads whole types in every direction; one batched read up front is
    # the difference between one collector call and one per direction per type.
    inventory.prime(session, tuple(inventory.TYPES))

    me = row["moref"]
    tag = row.get("tag", "")
    found: dict[str, dict] = {}

    def keep(candidate: dict | None) -> None:
        if candidate is None or candidate["moref"] == me:
            return
        found.setdefault(candidate["moref"], candidate)

    for prop, tags in FORWARD.items():
        refs = _morefs(row.get(prop))
        if not refs:
            continue
        index = _index(session, tags)
        for ref in refs:
            keep(index.get(ref))

    for prop, tags in SINGLE.items():
        refs = _morefs(row.get(prop))
        if not refs:
            continue
        index = _index(session, tags)
        for ref in refs:
            keep(index.get(ref))

    # Containers: whatever names this object as its parent. One rule covers a datacenter's
    # clusters, a folder's contents, a cluster's hosts and a switch's portgroups.
    for child_tag in contains(tag):
        try:
            children = inventory.rows_for(session, child_tag)
        except Exception:  # noqa: BLE001
            continue
        for child in children:
            if me in _morefs(child.get("parent")) or me in _morefs(child.get("_switch_ref")):
                keep(child)

    for holder_tag, prop in MEMBER_OF.get(tag, ()):
        try:
            holders = inventory.rows_for(session, holder_tag)
        except Exception:  # noqa: BLE001
            continue
        for holder in holders:
            if me in _morefs(holder.get(prop)):
                keep(holder)

    # The vCenter contains the datacenters. It has to be spelled out because its row is
    # synthetic — a datacenter's `parent` is a vSphere root folder, not this — and because
    # a page you can open and cannot leave is where navigation stops.
    if tag == "vc":
        with contextlib.suppress(Exception):
            for datacenter in inventory.rows_for(session, "dc"):
                keep(datacenter)

    # A cluster does not list VMs; its hosts run them. The cluster page shows them, so they
    # have to be openable from it.
    if tag == "cl":
        hosts = _morefs(row.get("host"))
        for vm_tag in ("vm", "tpl"):
            try:
                candidates = inventory.rows_for(session, vm_tag)
            except Exception:  # noqa: BLE001
                continue
            for candidate in candidates:
                if _morefs(candidate.get("runtime.host")) & hosts:
                    keep(candidate)

    # A datacenter's four root folders — /vm, /host, /datastore, /network — are plumbing,
    # not places, and the explorer hides them for that reason. Navigation skips them the
    # same way: from a datacenter you want the clusters and datastores, not a folder called
    # "host". A folder page still lists its own subfolders, because there they are the
    # answer rather than a detour.
    if tag == "dc":
        for candidate in list(found.values()):
            if candidate.get("tag") != "f" or not is_root_folder(candidate):
                continue
            del found[candidate["moref"]]
            # Every type, not the folder hierarchy: a cluster's parent is the *host* root
            # folder, and no lens lists clusters as children of a folder, so deriving this
            # from HIERARCHIES left a datacenter unable to reach its own clusters.
            for child_tag in TYPES:
                try:
                    children = inventory.rows_for(session, child_tag)
                except Exception:  # noqa: BLE001
                    continue
                for child in children:
                    if candidate["moref"] in _morefs(child.get("parent")):
                        keep(child)

    # A VM sits under its cluster, not under whichever host DRS put it on this minute — so
    # the cluster is worth one more hop than the rest.
    if tag in ("vm", "tpl"):
        host_ref = _morefs(row.get("runtime.host"))
        if host_ref:
            hosts = _index(session, ("h",))
            host = hosts.get(next(iter(host_ref)))
            if host is not None:
                keep(_index(session, ("cl",)).get(next(iter(_morefs(host.get("parent"))), "")))

    order = [t for t in PALETTE_ORDER if t in TYPES] + [
        t for t in TYPES if t not in PALETTE_ORDER
    ]
    groups = []
    for group_tag in order:
        rows = sorted((r for r in found.values() if r.get("tag") == group_tag),
                      key=lambda r: r.get("name", "").lower())
        if rows:
            groups.append((group_tag, rows))
    return groups
