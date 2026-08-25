"""Shapes the lab does not hold, for the tests that are about drawing them.

These used to live in `demo._overlay`, where they were added to the recorded estate itself.
That was wrong for one reason, and it took a reader with a browser to see it: the website
answers a question on both surfaces at once, the TUI half drawn from this fixture and the
CLI half captured from the vCenter. An estate carrying objects the vCenter does not have
makes those two halves disagree — `storageLocal-esxi11` was on seven pages beside a CLI
capture that correctly showed the two datastores that exist.

So the estate is exactly what was recorded, and a shape a *test* needs is built by the
test. A unit test about how a pane draws a capped resource pool does not need the lab to
have one; it needs a row shaped like one. Nothing here reaches a capture.

When the lab grows the real thing, the entry here comes out and the test reads it from the
recording like everything else.
"""

from __future__ import annotations

from zcli_vsphere import demo
from zcli_vsphere.demo import DemoSession


def shaped(**shapes) -> DemoSession:
    """A demo session carrying the named shapes, and nothing else changed.

    Built by pre-filling the session's own row cache, so the estate every other test and
    every capture reads is untouched — `demo.ROWS` is one table shared by the process.
    """
    session = DemoSession()
    rows = {tag: session.cached(tag) for tag in demo.ROWS}
    dc = rows["dc"][0]["name"]

    if shapes.get("pod"):
        # A datastore cluster: `pod` is a type with its own pane, its own row in the
        # explorer and its own line in `find --type`.
        stores = rows["ds"]
        rows["pod"] = [demo._pod(
            "sddc-ds-cluster", "group-p900", f"/{dc}/datastore/sddc-ds-cluster",
            [s["moref"] for s in stores],
            sum(s.get("summary.capacity", 0) for s in stores) // 1024**3,
            sum(s.get("summary.freeSpace", 0) for s in stores) // 1024**3)]

    if shapes.get("standard_portgroup"):
        # The HOSTS column exists to show that a standard portgroup lives only on the hosts
        # it was defined on, which an estate of distributed portgroups cannot demonstrate.
        standard = demo._pg("vm-mgmt-standard", "network-901", "standard", "untagged",
                            "vSwitch0", 32, 0, hosts=2)
        standard["path"] = f"/{dc}/network/{standard['name']}"
        rows["pg"] = [*rows["pg"], standard]

    if shapes.get("local_datastore"):
        # A datastore on one host only. The check that flags a *shared* datastore missing
        # from a host has to stay quiet about a local disk, and cannot show that without
        # one to stay quiet about.
        first = rows["h"][0]["name"].split(".")[0]
        local = demo._ds(f"storageLocal-{first}", "datastore-900", "VMFS", 894, 611, 0)
        local["path"] = f"/{dc}/datastore/{local['name']}"
        rows["ds"] = [*rows["ds"], local]

    if shapes.get("guest_without_tools"):
        # A running guest with its Tools stopped, so a guest action has something to
        # refuse. Every guest in the lab runs open-vm-tools.
        stopped = max(rows["vm"], key=lambda g: g["name"])
        stopped["guest.toolsRunningStatus"] = "guestToolsNotRunning"
        stopped["runtime.powerState"] = "poweredOn"

    if shapes.get("child_pool"):
        # A child resource pool, configured rather than left at the defaults: a share
        # weight somebody set, a reservation, and a limit on the memory side only — `[ ]
        # expandable` beside `[✓] expandable` is how a reader learns the box means
        # something. Under memory pressure too, which is the line an operator most wants
        # to find and the lab never produces.
        from pyVmomi import vim

        root = rows["rp"][0]
        rows["rp"] = [root, {
            "moref": "resgroup-900", "name": "zpod-workloads", "tag": "rp",
            "path": f"{root['path']}/zpod-workloads",
            "config.cpuAllocation": vim.ResourceAllocationInfo(
                reservation=8000, expandableReservation=True, limit=48000,
                shares=vim.SharesInfo(level="custom", shares=8000)),
            "config.memoryAllocation": vim.ResourceAllocationInfo(
                reservation=16384, expandableReservation=False, limit=131072,
                shares=vim.SharesInfo(level="normal", shares=163840)),
            "runtime.cpu": root.get("runtime.cpu"),
            "runtime.memory": root.get("runtime.memory"),
            "summary.configuredMemoryMB": root.get("summary.configuredMemoryMB"),
            "summary.quickStats": demo._pressured(root.get("summary.quickStats")),
            "runtime.overallStatus": root.get("runtime.overallStatus"),
            # `children_of` reads the *child's* parent, which `_wire` fills in when the
            # estate is loaded — before this shape exists. Without it the pool draws its
            # own page and appears on nobody else's.
            "parent": demo._Ref(root["moref"]),
            "vm": [], "resourcePool": [],
        }]

    if shapes.get("host_behind"):
        # One host on an older line, and the only build here any release feed knows: the
        # lab runs 9.1.0 on every host, which is newer than the feeds and identical across
        # them, so the update check has neither of the two states it exists to tell apart.
        rows["h"][0]["config.product.version"] = "8.0.3"
        rows["h"][0]["config.product.build"] = "25067014"

    if shapes.get("host_in_maintenance"):
        rows["h"][-1]["runtime.inMaintenanceMode"] = True

    for tag, group in rows.items():
        session.built[f"rows:{tag}"] = group
    return session
