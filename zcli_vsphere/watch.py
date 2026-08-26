"""Pushed inventory changes, so a tree on screen stops being a photograph.

The explorer read the inventory once and drew it. Everything after that was a lie of
omission: migrate a VM to another vCenter and it stayed under the source, powered one off
and it stayed green, renamed one and it kept the old name — until something else happened
to rebuild the screen.

Polling would fix that badly. A tree over four connected environments is nine batched
queries each; running them on a timer costs that whether or not anything moved, and still
misses everything between two ticks. ``WaitForUpdatesEx`` blocks server-side until
something actually changes, and returns the moment it does — the same mechanism the Tasks
view already uses, pointed at the inventory.

What this class deliberately does not do is decide what a change *means*. It reports that
objects of a type appeared, vanished or had one of a few properties change, and the screen
decides whether that is worth a rebuild. Working out that "parent changed" means "redraw
this branch" belongs where the branches are.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field

from pyVmomi import vim, vmodl

from .log import mod

log = mod("watch")


# What the tree is drawn from. A property not in this list can change all day without the
# screen being wrong — `summary.quickStats` moves constantly and the explorer shows none
# of it, and waking the app for that would be a poll with extra steps.
#
# Per type, because a container view of several types takes one property spec each and a
# path that does not exist on a type is rejected for the whole filter rather than ignored.
WATCHED: dict[type, tuple[str, ...]] = {
    vim.VirtualMachine: ("name", "parent", "runtime.host", "runtime.powerState",
                         "config.template",
                         # A VM being cloned is registered before it is finished, and
                         # gains its instance uuid at the end — which is the one signal a
                         # client gets that the copy is complete. Watched so the tree
                         # drops the marker the moment it is.
                         "config.instanceUuid"),
    vim.HostSystem: ("name", "parent", "runtime.connectionState",
                     "runtime.inMaintenanceMode"),
    vim.ClusterComputeResource: ("name", "parent"),
    # `host` is the mount list, and it is the property that moves when a share is mounted
    # on another host or removed from one. Without it the tree kept drawing a datastore
    # on four hosts after it had been removed from one of them — reported from the
    # removal pane, where the operation completed, said so, and the view behind it did
    # not move. The other three properties cover the datastore *existing*; this one
    # covers where it is, which is most of what a datastore row says.
    vim.Datastore: ("name", "parent", "summary.accessible", "host"),
    # A datastore cluster is a `vim.Folder` subclass, so it was already being watched as a
    # folder — under the folder's two properties and reported as a folder. The Storage view
    # lists them now, and what moves on that view is the membership and the space:
    # `childEntity` when a datastore is added to the cluster or taken out of it, and the
    # summary when either changes what the cluster has.
    vim.StoragePod: ("name", "parent", "childEntity", "summary.capacity",
                     "summary.freeSpace"),
    vim.Folder: ("name", "parent"),
    vim.ResourcePool: ("name", "parent"),
    # Networks were not watched at all, which is why the Networks lens was a photograph:
    # a portgroup added, renamed or removed in the client did not reach the screen, and
    # neither did a VM moving onto one — `vm` and `host` are the two columns that view is
    # read for. `vim.Network` is the base type, so this one filter covers standard
    # portgroups and distributed ones alike.
    vim.Network: ("name", "parent", "summary.accessible", "host", "vm"),
    vim.DistributedVirtualSwitch: ("name", "parent", "summary.hostMember"),
}


@dataclass
class Change:
    """What changed, in the terms the screen cares about."""

    # Tags whose rows are now wrong, so the caller knows which caches to drop.
    tags: set[str] = field(default_factory=set)
    # True when an object appeared or vanished, which moves branches rather than labels.
    structural: bool = False

    def __bool__(self) -> bool:
        return bool(self.tags)


# vim type -> the inventory tag whose cache holds it. `vm` covers templates too: they share
# `vim.VirtualMachine` and are split on `config.template`, so a VM becoming a template
# invalidates both and the split decides where it lands.
TAGS: dict[type, tuple[str, ...]] = {
    vim.VirtualMachine: ("vm", "tpl"),
    vim.HostSystem: ("h",),
    vim.ClusterComputeResource: ("cl",),
    vim.Datastore: ("ds",),
    # Before `vim.Folder`, which it subclasses: the first match wins, and a datastore
    # cluster reported as a folder invalidated the tree's folders and left the storage
    # list holding the cluster it had just been told about.
    #
    # `ds` as well as `pod`: which cluster a datastore is in is a column on the datastore
    # row, so moving a share between clusters changes both listings.
    vim.StoragePod: ("pod", "ds"),
    vim.Folder: ("f",),
    vim.ResourcePool: ("rp", "va"),
    # A portgroup is a `pg` whichever kind it is: the base type is what the filter asks
    # for, and `inventory` splits standard from distributed on the row rather than on the
    # class. The switch is its own tag because it has its own lens row.
    vim.Network: ("pg",),
    vim.DistributedVirtualSwitch: ("vds",),
}


class InventoryWatcher:
    """One session's inventory, watched rather than re-read.

    Its own property collector, for the same reason the task watcher has one: the
    mechanism is stateful per collector, and sharing the session's would corrupt the
    batched reads every other screen depends on.
    """

    def __init__(self, session, *, wait_seconds: int = 60):
        self.session = session
        self.wait_seconds = wait_seconds
        self._collector = None
        self._filter = None
        self._version = ""
        self._view = None
        self._stopped = False

    def start(self) -> None:
        content = self.session.content
        self._view = content.viewManager.CreateContainerView(
            content.rootFolder, list(WATCHED), True
        )
        self._collector = content.propertyCollector.CreatePropertyCollector()

        traversal = vmodl.query.PropertyCollector.TraversalSpec(
            name="view", path="view", skip=False, type=vim.view.ContainerView
        )
        spec = vmodl.query.PropertyCollector.FilterSpec(
            objectSet=[vmodl.query.PropertyCollector.ObjectSpec(
                obj=self._view, skip=True, selectSet=[traversal])],
            propSet=[vmodl.query.PropertyCollector.PropertySpec(
                type=kind, all=False, pathSet=list(paths))
                for kind, paths in WATCHED.items()],
        )
        # `partialUpdates` so a modify carries only what changed. The first WaitForUpdates
        # returns every object as `enter` regardless, which is the baseline and not news —
        # `wait` discards it.
        self._filter = self._collector.CreateFilter(spec, partialUpdates=True)
        log.info(f"inventory watcher armed on {getattr(self.session.env, 'name', '?')}")

    def stop(self) -> None:
        self._stopped = True
        for call in (
            lambda: self._collector.CancelWaitForUpdates(),
            lambda: self._filter.DestroyPropertyFilter(),
            lambda: self._collector.DestroyPropertyCollector(),
            lambda: self._view.Destroy(),
        ):
            # Teardown must never raise: the session may already be gone.
            with contextlib.suppress(Exception):
                call()
        self._collector = self._filter = self._view = None

    def wait(self) -> Change | None:
        """Block until the inventory changes, then say what kind of change it was.

        `None` means nothing to report — the wait timed out, or the watcher was stopped.
        The first call returns `None` too: its update is the whole inventory arriving as
        `enter`, which is the state the screen was drawn from and not a change to it.
        """
        if self._collector is None or self._stopped:
            return None

        first = not self._version
        options = vmodl.query.PropertyCollector.WaitOptions(maxWaitSeconds=self.wait_seconds)
        try:
            update = self._collector.WaitForUpdatesEx(version=self._version, options=options)
        except vmodl.fault.RequestCanceled:
            return None  # stop() was called; the expected way out
        except Exception as exc:  # noqa: BLE001
            if not self._stopped:
                log.warning(f"inventory watcher failed: {exc}")
            return None

        if update is None or self._stopped:
            return None
        self._version = update.version
        if first:
            return None

        return self.digest(update)

    @staticmethod
    def digest(update) -> Change:
        """An update set, as the set of tags it invalidates.

        Static and separate because this is the part worth testing without a vCenter: the
        collector's shape is easy to get subtly wrong, and getting it wrong shows up as a
        tree that redraws constantly or never.
        """
        change = Change()
        for filter_update in (getattr(update, "filterSet", None) or []):
            for object_update in (getattr(filter_update, "objectSet", None) or []):
                kind = str(getattr(object_update, "kind", ""))
                for vim_type, tags in TAGS.items():
                    if isinstance(object_update.obj, vim_type):
                        change.tags.update(tags)
                        break
                if kind in ("enter", "leave"):
                    change.structural = True
        return change
