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

    if shapes.get("windows_guest"):
        # A Windows guest with Tools running, so the guest file browser has a drive root to
        # start from and a backslash to draw. Every guest in the lab is a Debian zbox.
        windows = min(rows["vm"], key=lambda g: g["name"])
        windows["_guest_family"] = "windowsGuest"
        windows["config.guestFullName"] = "Microsoft Windows Server 2022 (64-bit)"
        windows["guest.toolsRunningStatus"] = "guestToolsRunning"
        windows["runtime.powerState"] = "poweredOn"

    if shapes.get("host_behind"):
        # One host on an older line, and the only build here any release feed knows: the
        # lab runs 9.1.0 on every host, which is newer than the feeds and identical across
        # them, so the update check has neither of the two states it exists to tell apart.
        rows["h"][0]["config.product.version"] = "8.0.3"
        rows["h"][0]["config.product.build"] = "25067014"

    if shapes.get("host_in_maintenance"):
        rows["h"][-1]["runtime.inMaintenanceMode"] = True

    if shapes.get("host_not_responding"):
        # The exact reported state: a host vCenter has lost contact with that is *also*
        # still carrying the maintenance flag. The explorer drew only "(Maintenance Mode)"
        # in orange and hid the `notResponding` — the connection is the fact that matters,
        # and it must win, in red.
        last = rows["h"][-1]
        last["runtime.connectionState"] = "notResponding"
        last["runtime.inMaintenanceMode"] = True

    for tag, group in rows.items():
        session.built[f"rows:{tag}"] = group
    return session
