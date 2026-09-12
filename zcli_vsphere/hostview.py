"""The host page's per-device renderers, shared by both surfaces.

They live here rather than in the TUI because the CLI draws the same sections, and a
second copy of "how a physical NIC reads" is how the two surfaces come to disagree about
what a host has on it. Nothing here imports Textual: they take the objects `hostinfo`
returns and give back Rich text, which the TUI puts in a pane and the CLI prints.
"""

from __future__ import annotations

from rich.text import Text

from . import hostinfo, theme
from .objects import plural


def chip(label: str, colour: str = theme.CYAN) -> Text:
    """A short fact as a lit tag rather than as part of a sentence.

    The same device the view bar uses for the current view: a background rather than a
    colour on the text, because at a glance a chip is one shape and a phrase is not. For
    facts that are read as a set — a storage policy's rules, a network's properties —
    where a comma-separated line makes the reader parse before they can scan.
    """
    return Text(f" {label} ", style=f"{colour} on {theme.LINE}")


def solid_chip(label: str, colour: str = theme.CYAN) -> Text:
    """A chip whose *background* is the colour, with the label knocked out of it.

    The VMkernel service tags have always been drawn this way and they are the loudest,
    most legible thing on the host page, so this is the shape anything naming a subsystem
    takes. `chip()` above — colour on the panel line — is the quieter form, for facts read
    as a set rather than as a status.

    The two were written separately and diverged: the storage claims arrived as `chip()`
    and read as grey beside the amber VMkernel tag they were meant to match, which is the
    exact failure the shared colour table was added to prevent. One definition now, used
    by both.
    """
    return Text(f" {label} ", style=f"bold {theme.BAR} on {colour}")


def chips(items: list[tuple[str, str]], solid: bool = False) -> Text:
    """A row of chips, one space apart. `items` is (label, colour)."""
    out = Text()
    draw = solid_chip if solid else chip
    for index, (label, colour) in enumerate(items):
        if index:
            out.append(" ")
        out.append_text(draw(label, colour))
    return out

def _widths(items, *getters, gap: int = 2) -> list[int]:
    """Column widths measured across the rows, each with a guaranteed gap after it.

    A hardcoded width is a guess about somebody else's naming, and it is wrong the moment
    a real estate is pointed at it: a driver called `nvmxnet3_ens` in a twelve-cell column
    and a portgroup called `mgmt-domain-cl01-vds01-pg-vsan` in an eighteen-cell one both
    ran straight into the next column with no space at all — `nvmxnet3_ensuplink for …`,
    which reads as one word that exists nowhere.

    Measured, the column fits whatever is in it, and the gap is what guarantees the space
    rather than the estimate having slack in it.
    """
    return [max((len(str(get(item))) for item in items), default=0) + gap
            for get in getters]


def _pnic_line(nic, widths: list[int]) -> Text:
    """Address, link, driver and the two versions a firmware advisory is written against.

    `nmlx5_core 4.23.6.5 · fw 16.34.1002` is the line an operator otherwise opens an ssh
    session to get, and it is on the object the page has already fetched.
    """
    mac_w, speed_w, driver_w, version_w = widths
    out = Text()
    out.append(f"{nic.mac:<{mac_w}}", style=theme.MAC)
    out.append(f"{nic.speed:<{speed_w}}",
               style=theme.state_colour("up" if nic.speed_mb else "down"))
    # The driver's *name* stays quiet — it is the same string on every row of a matched
    # set — while the two versions are lit: they are what a vendor advisory is written
    # against, and what anybody comparing two hosts is actually comparing.
    out.append(f"{nic.driver:<{driver_w}}", style=theme.MUTED)
    out.append(f"{nic.driver_version or theme.DASH:<{version_w}}", style=theme.VERSION)
    if nic.firmware:
        out.append("fw ", style=theme.MUTED)
        out.append(f"{nic.firmware:<12}", style=theme.VERSION)
    if nic.uplink_for:
        out.append(f"uplink for {nic.uplink_for}", style=theme.INK)
    else:
        out.append("unused", style=theme.MUTED)
    return out


def mtu_text(mtu, *, width: int = 0) -> Text:
    """`mtu 9000` — the word muted, the number in amber, everywhere one is drawn.

    An MTU is a number you check against another number: a VMkernel port at 1500 on a
    switch at 9000 is the fault behind half of "vMotion is slow" and all of "the NFS mount
    hangs on large writes". It was the same grey as the words around it on every line that
    carried one, which is the colour this palette uses for what you are not reading.
    """
    out = Text("mtu ", style=theme.MUTED)
    out.append(f"{mtu:<{width}}" if width else str(mtu), style=theme.AMBER)
    return out


def vmknic_widths(vmknics, *, full: bool = False) -> list[int]:
    """The columns `vmknic_line` writes into, measured across the ports given to it.

    Across *all* of them, which is the point of taking a list: `host vmknics` draws three
    hosts under one another, and columns measured per host would step in and out down the
    page for no reason a reader could name.
    """
    getters = [lambda v: v.address]
    if full:
        getters += [lambda v: v.prefix or theme.DASH,
                    lambda v: v.gateway or theme.DASH]
    # The VLAN is in both forms. It was in the long one only, on the argument that the
    # short one is read by somebody who already knows the port — but which VLAN a VMkernel
    # port is on is the thing you check *about* a port you know, and the host page was the
    # one place that could not answer it.
    getters += [lambda v: v.vlan or theme.DASH]
    return _widths(*[vmknics, *getters, lambda v: v.portgroup, lambda v: v.mtu])


def vmknic_line(vmk, widths: list[int], *, full: bool = False) -> Text:
    """One VMkernel port. `full` adds the three columns that answer *which subnet is this*.

    The host page shows the short form because a pane is narrow and the address is enough
    to recognise a port you already know about. `host vmknics` shows the long one because
    it is read by somebody who does *not* know yet — picking the adapter to bind an NFS
    mount to — and an address with no mask, gateway or VLAN beside it cannot settle that.
    """
    if full:
        address_w, prefix_w, gateway_w, vlan_w, portgroup_w, mtu_w = widths
    else:
        address_w, vlan_w, portgroup_w, mtu_w = widths
    out = Text()
    out.append(f"{vmk.address:<{address_w}}", style=theme.IP)
    if full:
        out.append(f"{vmk.prefix or theme.DASH:<{prefix_w}}", style=theme.MUTED)
        out.append(f"{vmk.gateway or theme.DASH:<{gateway_w}}", style=theme.IP)
    # Violet, and only where there is one. A VLAN id is the fact this line is read for —
    # somebody picking the adapter to bind a mount to scans that column, and somebody on
    # the host page is asking which segment this port is actually on — and it was drawn in
    # the same muted grey as the mask beside it, which is the colour this palette uses for
    # things you are not looking at. A dash is not a fact, so it keeps the muted style
    # every other absent value has.
    out.append(f"{vmk.vlan or theme.DASH:<{vlan_w}}",
               style=theme.VIOLET if vmk.vlan else theme.MUTED)
    out.append(f"{vmk.portgroup:<{portgroup_w}}", style=theme.INK)
    out.append_text(mtu_text(vmk.mtu, width=mtu_w))
    for index, service in enumerate(vmk.services):
        if index:
            out.append(" ", style=theme.MUTED)
        # Each service in its own colour: a glance at a host says which port carries what.
        out.append_text(solid_chip(service, theme.service_colour(service)))
    if vmk.dhcp:
        out.append("  dhcp", style=theme.MUTED)
    return out


def _topology_line(text: str, hint: str) -> Text:
    """One line of the switch topology, in the ink its hint asks for.

    The switch header carries an MTU, and that number is coloured like every other MTU in
    the tool rather than taking the heading's cyan — which is why this builds a `Text`
    rather than handing a string and a style to the printer.
    """
    style = (theme.CYAN if hint == "head"
             else theme.MUTED if hint == "muted" else theme.INK)
    head, sep, mtu = text.partition(hostinfo.MTU_TAIL)
    out = Text(head, style=style)
    if sep:
        out.append(sep.replace("mtu ", ""), style=theme.MUTED)
        out.append_text(mtu_text(mtu))
    return out


def _hba_line(hba, widths: list[int]) -> Text:
    """Driver, model, and how many devices are behind it.

    Not the status. Every adapter on every host of two independent production estates
    reports `unknown` — SATA, PCIe and parallel SCSI alike — because vSphere only fills
    that field in for adapter classes with a link to have a state: Fibre Channel and
    iSCSI. A column reading "unknown" twenty-six times on a healthy host is not a status,
    it is a rumour, and it is shown now only when the adapter actually reports one.
    """
    model_w, driver_w, protocol_w = widths
    out = Text()
    out.append(f"{hba.driver or theme.DASH:<{driver_w}}", style=theme.MUTED)
    out.append(f"{hba.protocol or theme.DASH:<{protocol_w}}", style=theme.PROTOCOL)
    out.append(f"{hba.model:<{model_w}}", style=theme.INK)
    if hba.devices:
        out.append(plural(hba.devices, "device"), style=theme.CYAN)
    else:
        out.append("no devices", style=theme.MUTED)
    if hba.status and hba.status not in ("unknown", "—"):
        out.append(f"   {hba.status}", style=theme.state_colour(hba.status))
    return out


def lun_widths(luns) -> list[int]:
    """The device section's column widths, measured across every row.

    Five columns measured in one place because every row in a column has to agree about
    its width or they do not line up at all — and because four tests were each rebuilding
    this list by hand, which is three more chances to measure it differently from the
    screen.
    """
    return _widths(luns, lambda lun: f"{lun.gb:.0f}", gap=0) + _widths(
        luns,
        lambda lun: " ".join(p for p in (lun.vendor, lun.model) if p) or lun.display,
        lambda lun: ("fw " + lun.firmware) if lun.firmware else "",
        # The tag column, measured across the section so the identifiers after it stay in
        # one column — a host with a vSAN disk group and one without must not read as two
        # differently-shaped tables. Measured as the chips render: two spaces of padding
        # each, one between.
        lambda lun: "".join(f" {tag}  " for tag in (lun.tags or ("none",))),
        _partition_count)


def _partition_count(lun) -> str:
    """`(5 partitions)`, or nothing when there are none or the table could not be read."""
    count = getattr(lun, "partitions", None)
    if not count:
        return ""
    return f"({plural(count, 'partition')})"


def _lun_line(lun, widths: list[int]) -> Text:
    """Size, media, what the drive is, and which adapter it hangs off.

    The display name used to be the whole line: `Local NVMe Disk (eui.3634…004)`, whose
    bracketed half repeats the identifier the row is already labelled with and whose other
    half is three words for what the media, the locality and the adapter say precisely. It
    made a section where twenty-six rows differed only in a hex string nobody reads left
    to right — and where the one question a storage section exists to answer, which
    controller a disk is on, was not answered at all.
    """
    size_w, model_w, firmware_w, tag_w, parts_w = widths
    out = Text()
    out.append(f"{lun.gb:>{size_w}.0f} GB  ", style=theme.INK)
    kind = "SSD" if lun.ssd else "HDD" if lun.ssd is False else theme.DASH
    out.append(f"{kind:<5}", style=theme.CYAN if lun.ssd else theme.MUTED)

    what = " ".join(part for part in (lun.vendor, lun.model) if part) or lun.display
    out.append(f"{what:<{model_w}}", style=theme.INK)
    if lun.firmware:
        out.append("fw ", style=theme.MUTED)
        out.append(f"{lun.firmware:<{firmware_w - 3}}", style=theme.VERSION)
    else:
        out.append(" " * firmware_w)
    out.append(f"{lun.adapter or theme.DASH:<9}", style=theme.DEVICE)
    out.append(f"{'local' if lun.local else 'shared' if lun.local is False else '':<8}",
               style=theme.MUTED)
    # What has claimed the device, as chips — the same lit tag the VMkernel ports and the
    # storage policies use, because they are read the same way: at a glance, as a set.
    # An unclaimed device is chipped too: on a host of identical drives, which ones are
    # free is the question, and a blank space is not an answer. `none` rather than a
    # sentence — it sits in a column of `vsan` and `vmfs6`, where it can only mean one
    # thing, and a column sized to a sentence pushes every identifier to the right.
    marks = chips([(tag, theme.claim_colour(tag)) for tag in (lun.tags or ("none",))],
                  solid=True)
    out.append_text(marks)
    out.append(" " * max(0, tag_w - marks.cell_len))
    # How many partitions are on it, after what claimed it — the claim is the answer, this
    # is the detail behind it. A disk with none carries no count: the `none` chip is
    # already that answer, and "(0 partitions)" beside it is the same sentence twice. An
    # unreadable partition table is blank too, and says so by having no claim either.
    out.append(f"{_partition_count(lun):<{parts_w}}", style=theme.MUTED)
    # The identifier last and in full. It is the longest thing on the line by three times
    # and the least read — a section that leads with seventy-four characters of hex is a
    # section nobody reads to the end of — but it is also the string that goes into
    # `esxcli storage core device list -d`, so it is never shortened.
    out.append(lun.name, style=theme.MUTED)
    return out


def _pnic_rows(detail, widths, *, expanded: bool) -> list[tuple[str, Text, None]]:
    """The NIC rows, with the card's own name under each one when it is asked for.

    `Ethernet Controller X710 for 10GbE SFP+` is what a vendor asks for first and what the
    row has no room for — it is longer than the address, the link, the driver and both
    versions together. So it sits behind a triangle: the row says there is more, and the
    key says how to see it.
    """
    rows: list[tuple[str, Text, None]] = []
    for nic in detail.pnics:
        line = _pnic_line(nic, widths)
        if nic.hardware:
            mark = Text(f"{'▾' if expanded else '▸'} ", style=theme.MUTED)
            line = mark + line
        else:
            line = Text("  ") + line
        rows.append((nic.device, line, None))
        if expanded and nic.hardware:
            rows.append(("", Text(f"    {nic.hardware}", style=theme.VERSION), None))
    return rows


def config_blocks(detail, *, nics_expanded: bool = False, width: int = 0
                  ) -> list[tuple[str, list[tuple[str, Text, None]]]]:
    """The five sections a host's configuration produces, for whoever is drawing them.

    Built here rather than on the screen because the CLI prints the same five, and a
    second copy of "what a host page shows" is how one surface comes to know things the
    other does not — which is exactly what was reported: `host info` listing four short
    blocks against a page with nine.

    Rows are `(label, text, style)` — the shape the detail screen's blocks already take —
    with an empty label for the lines that carry their own identifier.
    """
    pnic_w = _widths(detail.pnics, lambda n: n.mac, lambda n: n.speed,
                     lambda n: n.driver, lambda n: n.driver_version or theme.DASH)
    vmk_w = vmknic_widths(detail.vmknics)
    hba_w = _widths(detail.hbas, lambda h: h.model, lambda h: h.driver or theme.DASH,
                    lambda h: h.protocol or theme.DASH)
    lun_w = lun_widths(detail.luns)
    return [
        ("NETWORK TOPOLOGY",
         [("", _topology_line(text, hint), None)
          for text, hint in hostinfo.topology(detail.switches)]),
        ("PHYSICAL NICS", _pnic_rows(detail, pnic_w, expanded=nics_expanded)),
        ("VMKERNEL PORTS",
         [(vmk.device, vmknic_line(vmk, vmk_w), None) for vmk in detail.vmknics]),
        ("STORAGE ADAPTERS",
         [(hba.device, _hba_line(hba, hba_w), None) for hba in detail.hbas]),
        # No label on a device: the identifier is on the line itself, at the end. As a
        # label it set the section's whole column width to its own length and pushed every
        # readable column off the right of the pane.
        ("STORAGE DEVICES", [("", _lun_line(lun, lun_w), None) for lun in detail.luns]),
        ("ADVANCED SETTINGS", _settings_rows(detail, width)),
    ]


def _one_line(value, cap: int = 0) -> str:
    """A value collapsed to one line. `cap` truncates where the line is tight; `0` shows it
    whole and lets the pane wrap. `Config.Etc.motd` is a login banner — long, and worth
    reading, not cut to forty cells on a wide screen."""
    text = " ".join(str(value).split())
    if cap and len(text) > cap:
        return text[:cap - 1] + "…"
    return text or theme.DASH


def _settings_rows(detail, width: int = 0) -> list[tuple[str, Text, None]]:
    """The advanced settings that are not what ESXi ships with — all of them.

    A host carries thirteen hundred, and a page cannot be a list of thirteen hundred values
    nobody has read. What it *can* be is the part that is news: every one somebody moved,
    each beside the default it moved from. That is a handful on most hosts and never the
    whole catalogue; the catalogue, with the ranges and the summaries, is
    `zcli-vsphere host settings list`.
    """
    changed = [item for item in getattr(detail, "settings", []) if item.changed]
    if not changed:
        return []
    key_w = max((len(item.key) for item in changed), default=0) + 2
    # The value takes what the line has left after the key column, so a path or a list is
    # read in full where the pane has room instead of cut to a fixed forty — the reported
    # bug. The default it moved from is short by nature and keeps a modest tail; where the
    # two together overrun, the pane wraps. With no width to measure the value is shown
    # whole.
    value_cap = max(40, width - key_w - 6) if width else 0
    rows = []
    for item in changed:
        line = Text(f"{item.key:<{key_w}}", style=theme.MUTED)
        line.append(_one_line(item.value, value_cap), style=theme.AMBER)
        line.append(f"  was {_one_line(item.default, 16)}", style=theme.MUTED)
        rows.append(("", line, None))
    return rows
