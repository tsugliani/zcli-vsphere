"""Inventory folders: what is in one, making one, and removing one that is empty.

Folders are the one kind of object this tool *created* and could not remove. `vm deploy`
and `template sync` both make one when the path they are given does not exist, and a
cancelled deploy or a failed import leaves it behind — which is how a lab ends up with
twenty `zcli-vsphere-test-…-folder` entries and nothing able to clear them but the client.

The rules here are the ones that make a delete safe to offer at all:

* **An empty folder only.** Not "empty of VMs" — empty of everything: a template, a vApp
  or a sub-folder inside it are all reasons to refuse, and the refusal names what it found
  rather than saying no. vCenter's own `Destroy_Task` on a folder destroys *everything
  underneath it*, VMs and disks included, and it does not ask. That is the operation this
  module declines to expose.
* **Never a folder vCenter owns.** Every datacenter has four — `vm`, `host`, `datastore`,
  `network` — and they are ordinary `vim.Folder` objects with ordinary morefs. Removing one
  is not something an operator can mean, and vCenter's refusal for it arrives as a fault
  about a managed object rather than as a sentence.
* **Named in the confirmation.** The path, and every folder when several match a glob,
  because `folder rm '/dc/vm/zcli-*'` is exactly the shape that wants reading twice.

What is *not* here is a recursive delete, behind a flag or otherwise. Moving the contents
somewhere is a decision per object — `vm move`, `vm rm`, `vapp rm` — and a flag that does
all of them at once is the command this module exists not to be.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .errors import UsageError
from .log import mod

log = mod("folders")

# The four a datacenter is born with. Matched on the path rather than on the name, because
# a folder somebody created called `vm` is an ordinary folder and this is not about names.
ROOTS = ("vm", "host", "datastore", "network")


@dataclass
class Contents:
    """What is inside a folder, by type, for a refusal that says what it found."""

    counts: dict[str, int] = field(default_factory=dict)
    names: list[str] = field(default_factory=list)

    @property
    def total(self) -> int:
        return sum(self.counts.values())

    def describe(self) -> str:
        """`2 VMs, 1 template` — in the tool's own words for each type."""
        from .objects import TYPES, plural

        parts = []
        for tag, count in sorted(self.counts.items(), key=lambda item: -item[1]):
            spec = TYPES.get(tag)
            label = (spec.label if spec else tag).lower()
            parts.append(plural(count, label))
        return ", ".join(parts)


def is_a_root(row: dict) -> bool:
    """Whether this is one of a datacenter's own four folders, or the vCenter's root."""
    path = (row.get("path") or "").rstrip("/")
    if not path or path.count("/") <= 1:
        return True                       # `/` and `/Datacenter` — not folders to remove
    return path.count("/") == 2 and path.rsplit("/", 1)[-1] in ROOTS


def contents(session, row: dict) -> Contents:
    """What the folder holds, resolved from the inventory rather than from the object.

    `childEntity` is a list of references and nothing else — no names, no types — so a
    caller reading it off the object has a list of morefs and a round trip per entry. The
    rows are already collected here, and the same lookup works against the recorded estate.
    """
    from . import inventory

    wanted = {getattr(ref, "_moId", None) or getattr(ref, "moref", None)
              for ref in row.get("childEntity") or []}
    wanted.discard(None)

    found = Contents()
    if not wanted:
        return found
    # One batched read for everything the loop asks for; free when a listing already
    # primed, and one call instead of one per type when a folder is asked about cold.
    inventory.prime(session, tuple(inventory.TYPES))
    for tag in inventory.TYPES:
        if tag == "vc":
            continue
        for child in inventory.rows_for(session, tag):
            if child.get("moref") in wanted:
                found.counts[tag] = found.counts.get(tag, 0) + 1
                found.names.append(child.get("name", "?"))
    # A child of a type this tool does not collect still counts: the folder is not empty,
    # and refusing on a count that missed it would be a delete of something unlisted.
    missing = len(wanted) - found.total
    if missing > 0:
        found.counts["?"] = missing
    return found


def refuse_unless_removable(session, row: dict) -> Contents:
    """The two guards, in the order an operator meets them. Returns what it found."""
    if is_a_root(row):
        raise UsageError(
            f"{row.get('path')} is one of vCenter's own folders",
            detail="every datacenter has vm, host, datastore and network; they are not "
                   "objects an operator removes",
        )
    found = contents(session, row)
    if found.total:
        raise UsageError(
            f"{row.get('name')} is not empty: {found.describe()}",
            detail="a folder is removed empty or not at all — vCenter's own destroy takes "
                   "everything underneath it, disks included, and does not ask",
            hint="move or remove what is inside first: vm move · vm rm · vapp rm",
        )
    return found


def destroy(session, row: dict) -> str:
    """Remove one empty folder. Guarded first, always."""
    from . import ops

    refuse_unless_removable(session, row)
    ops.task(row["obj"].Destroy_Task())
    log.info(f"removed folder {row.get('path')}")
    return "removed"


def create(session, path: str) -> dict:
    """Create a folder at an inventory path, parents included, and return its row.

    Parents are created for the same reason `datastore files mkdir` creates them: the thing
    an operator means by `/dc/vm/lab/2026` is that path, and the version that refuses half
    way is two commands for one intention. Doing it twice is not an error either — the
    folder that is already there is the outcome that was asked for.
    """
    from . import inventory

    wanted = (path or "").rstrip("/")
    if not wanted.startswith("/"):
        raise UsageError("give an inventory path", hint="/mgmt-domain-dc01/vm/lab")
    parts = wanted.strip("/").split("/")
    if len(parts) < 3:
        raise UsageError(
            f"{wanted} is above the folders a datacenter holds",
            hint="/DATACENTER/vm/NAME — the datacenter and its `vm` folder already exist")

    here = "/" + "/".join(parts[:2])       # `/dc/vm`, which vCenter made
    parent = inventory.resolve_one(session, here, "f")
    for name in parts[2:]:
        here = f"{here}/{name}"
        existing = _folder_at(session, here)
        if existing is not None:
            parent = existing
            continue
        log.info(f"creating folder {here}")
        parent["obj"].CreateFolder(name=name)
        session.invalidate("f")
        parent = inventory.resolve_one(session, here, "f")
    return parent


def _folder_at(session, path: str) -> dict | None:
    from . import inventory
    from .errors import NotFound

    try:
        return inventory.resolve_one(session, path, "f")
    except (NotFound, UsageError):
        return None


def kind_of(row: dict) -> str:
    """`vm`, `host`, `datastore` or `network` — which tree this folder lives in.

    A folder's *type* is not on the object; it is which of the datacenter's four it sits
    under, and it is what tells `folder list` apart from a listing of everything.
    """
    parts = (row.get("path") or "").strip("/").split("/")
    return parts[1] if len(parts) > 1 and parts[1] in ROOTS else "?"


def under(session, path: str | None = None, *, kind: str = "vm") -> list[dict]:
    """Folders under an inventory path, or every folder of one kind.

    Sorted by path so a listing reads as the tree it is, rather than in whatever order the
    collector answered in.
    """
    from . import inventory

    rows = [row for row in inventory.rows_for(session, "f") if not is_a_root(row)]
    if path:
        wanted = path.rstrip("/")
        rows = [row for row in rows if (row.get("path") or "").startswith(f"{wanted}/")]
    elif kind:
        rows = [row for row in rows if kind_of(row) == kind]
    return sorted(rows, key=lambda row: row.get("path") or "")


__all__ = ["Contents", "ROOTS", "contents", "create", "destroy", "is_a_root", "kind_of",
           "refuse_unless_removable", "under"]
