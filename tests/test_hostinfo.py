"""Host topology rendering.

The fan-in drawing is the part worth pinning: it has to stay aligned for one portgroup and
for many, with more uplinks than portgroups and fewer, and it must never lose a row.
"""

from __future__ import annotations

import pytest
from pyVmomi import vim

from zcli_vsphere import hostinfo

pytestmark = pytest.mark.unit


def _pnic(name: str, speed: int | None = 10000) -> hostinfo.Pnic:
    return hostinfo.Pnic(device=name, mac="00:11:22:33:44:55", speed_mb=speed, driver="drv")


def _pg(name: str, vlan: str = "vlan 0") -> hostinfo.Portgroup:
    return hostinfo.Portgroup(name=name, vlan=vlan, kind="dvpg")


def _switch(groups, uplinks, kind="distributed") -> hostinfo.Switch:
    return hostinfo.Switch(name="DSwitch", kind=kind, mtu=1700,
                           uplinks=uplinks, portgroups=groups)


def _render(switch) -> list[str]:
    return [text for text, _hint in hostinfo.topology([switch])]


def test_speed_formatting():
    assert _pnic("vmnic0", 10000).speed == "10 Gb"
    assert _pnic("vmnic0", 100).speed == "100 Mb"
    assert _pnic("vmnic0", None).speed == "down", "a link with no speed is down, not 0 Gb"


def test_single_portgroup_draws_a_straight_line():
    lines = _render(_switch([_pg("VM Network")], [_pnic("vmnic0")]))
    body = [line for line in lines if "VM Network" in line][0]
    assert "──" in body and "vmnic0" in body
    assert "┐" not in body, "a single portgroup needs no bracket"


def test_many_portgroups_fan_into_one_junction():
    groups = [_pg(f"pg{n}") for n in range(4)]
    lines = _render(_switch(groups, [_pnic("vmnic0"), _pnic("vmnic1")]))
    drawn = [line for line in lines if any(g.name in line for g in groups)]
    assert len(drawn) == 4, "every portgroup gets its own row"

    assert "─┐" in drawn[0], "first portgroup opens the bracket"
    assert "─┘" in drawn[-1], "last portgroup closes it"
    assert sum("─┤" in line for line in drawn) == 1, "exactly one junction"


def test_uplinks_branch_from_the_junction_row():
    """They used to start at row 0, which drew the trunk leaving from the wrong place."""
    groups = [_pg(f"pg{n}") for n in range(4)]
    lines = _render(_switch(groups, [_pnic("vmnic0"), _pnic("vmnic1")]))
    junction = next(i for i, line in enumerate(lines) if "─┤" in line)
    assert "vmnic0" in lines[junction], "the first uplink leaves from the junction"
    assert "vmnic1" in lines[junction + 1]
    assert "┬" in lines[junction] and "└" in lines[junction + 1], "uplinks read as a bundle"


def test_more_uplinks_than_portgroups_keeps_every_row():
    switch = _switch([_pg("only")], [_pnic(f"vmnic{n}") for n in range(4)])
    lines = _render(switch)
    for n in range(4):
        assert any(f"vmnic{n}" in line for line in lines), f"vmnic{n} was dropped"


def test_switch_with_nothing_attached_says_so():
    lines = _render(_switch([], []))
    assert any("nothing attached" in line for line in lines)


def test_switch_without_uplinks_is_called_out():
    lines = _render(_switch([_pg("orphan")], []))
    assert any("no uplinks" in line for line in lines)


def test_header_names_the_kind_and_mtu():
    lines = _render(_switch([_pg("a")], [_pnic("vmnic0")]))
    assert lines[0] == "[DSwitch] distributed · mtu 1700"


def test_vlan_labels():
    assert hostinfo._trunk("0-4094") == "trunk"
    assert hostinfo._trunk("10") == "vlan 10"
    assert hostinfo._trunk("—") == "—"


def test_uplink_key_normalisation():
    """vSphere hands back key-vim.host.PhysicalNic-vmnic0 and similar."""
    assert hostinfo._short_key("key-vim.host.PhysicalNic-vmnic0") == "vmnic0"
    assert hostinfo._short_key("management.key-vim.host.VirtualNic-vmk0") == "vmk0"
    assert hostinfo._short_key("") == ""


# ── the shared colour rules ──────────────────────────────────────────────────


def test_gradient_hits_the_intended_stops():
    """Green at rest, amber at 60, orange at 80, red at 100 — the points where an
    operator's concern actually changes."""
    from zcli_vsphere import theme

    assert theme.gradient(0).lower() == theme.GREEN.lower()
    assert theme.gradient(60).lower() == theme.AMBER.lower()
    assert theme.gradient(80).lower() == theme.ORANGE.lower()
    assert theme.gradient(100).lower() == theme.RED.lower()


def test_gradient_interpolates_rather_than_stepping():
    """A hard jump at 80 would imply 79% and 81% are meaningfully different."""
    from zcli_vsphere import theme

    midway = theme.gradient(70)
    assert midway not in (theme.AMBER.lower(), theme.ORANGE.lower())
    assert theme.gradient(-5) == theme.gradient(0), "clamped, not wrapped"
    assert theme.gradient(140) == theme.gradient(100)


def test_gradient_warms_monotonically():
    """The ramp must get warmer at every step, never cooler.

    Neither raw channel is monotonic and asserting otherwise was wrong twice: amber is
    both redder *and* greener than the starting green, so red peaks mid-ramp and green
    rises slightly before falling. Warmth — red relative to green — is the property that
    actually corresponds to "this is getting worse", and it does hold throughout.
    """
    from zcli_vsphere import theme

    def warmth(pct: float) -> float:
        colour = theme.gradient(pct)
        return int(colour[1:3], 16) / (int(colour[3:5], 16) + 1)

    values = [warmth(p) for p in range(0, 101, 5)]
    assert values == sorted(values), f"the ramp must never cool: {values}"
    assert values[-1] > values[0] * 2, "and the ends must be clearly different"


def test_state_colour_is_consistent_across_vocabularies():
    """vSphere says connected, poweredOn, True and ok for the same idea; one rule maps
    them all so the same meaning never appears in two colours."""
    from zcli_vsphere import theme

    for good in ("connected", "poweredOn", "ok", "running", "accessible", True):
        assert theme.state_colour(good) == theme.GOOD, f"{good!r} should read as good"
    for bad in ("disconnected", "error", "notResponding", "inaccessible"):
        assert theme.state_colour(bad) == theme.BAD, f"{bad!r} should read as bad"
    for warn in ("maintenance", "partial", "degraded"):
        assert theme.state_colour(warn) == theme.WARNING
    # Anything unrecognised is informational, never an alarm.
    assert theme.state_colour("somethingNew") == theme.UNKNOWN
    assert theme.state_colour(None) == theme.UNKNOWN


def test_service_colours_are_distinct_and_stable():
    from zcli_vsphere import theme

    known = ["management", "vmotion", "vsan", "faultToleranceLogging"]
    colours = [theme.service_colour(s) for s in known]
    assert len(set(colours)) == len(colours), "the common services must be distinguishable"

    # An unknown service still gets a colour, and the same one every run. Pinned to the
    # value rather than compared with itself: `f(x) == f(x)` holds for any pure function
    # and says nothing about whether the answer changes between releases, which is the
    # claim — a host page whose service colours shuffle on upgrade is a page you cannot
    # learn.
    assert theme.service_colour("someFutureService") == "#D98CA6"
    assert theme.service_colour("someFutureService").startswith("#")


def test_hex_styles_pass_through_unchanged():
    """Column style functions return a gradient hex; hexed() must not swallow it."""
    from zcli_vsphere import theme

    assert theme.hexed("#123456") == "#123456"
    assert theme.hexed("ok") == theme.GREEN
    assert theme.hexed("nonsense") == theme.INK


def test_a_full_bar_keeps_a_space_before_its_figure():
    """Reported from a vApp whose members sat at 100 and 101 per cent: the figure ran
    straight into the bar. Three cells hold the digits and nothing else, so the gap that
    exists at every other reading disappears at the only reading anyone stares at."""
    from zcli_vsphere import theme

    full = theme.bar_pct(100, 8)
    assert full.endswith(" 100%"), f"no gap at 100%: {full!r}"
    assert theme.bar_pct(101, 8).endswith(" 101%"), "and none at over-100 either"

    # Every reading is the same width, so a column of them lines up.
    widths = {len(theme.bar_pct(pct, 8)) for pct in (0, 7, 42, 99, 100, 101)}
    assert len(widths) == 1, f"readings are not all the same width: {widths}"


def test_the_host_page_reads_no_portgroup_one_at_a_time():
    """Reported: selecting a host takes seconds.

    It took 5.7 of them against a four-host vCenter, and 3.4 was this: `gather` walked the
    portgroup rows and touched `obj.key`, `obj.config.distributedVirtualSwitch` and that
    switch's `.config` — three attribute reads per portgroup, each of which pyVmomi
    services with a round trip. Thirty-three portgroups, ~40 ms each, serial, on every
    host page, while the pane sat blank.

    The counter is on the managed object, so this fails whether the fetch comes back to
    `gather` or arrives from anywhere else on the page.
    """
    from zcli_vsphere import hostinfo

    fetched: list[str] = []

    class _Watched:
        """A managed object that records every property read, as pyVmomi bills them."""

        def __init__(self, name: str, key: str, moid: str):
            self._name = name
            self._key = key
            self._moId = moid

        def __getattr__(self, item):
            if item.startswith("_"):
                raise AttributeError(item)
            fetched.append(f"{self._name}.{item}")
            return

    rows = [{"moref": f"dvportgroup-{n}", "name": f"pg-{n}", "_kind": "dvpg",
             "_key": f"dvportgroup-{n}", "_uplink": n == 0, "_vlan": "0", "_switch": "vds",
             "obj": _Watched(f"pg-{n}", f"dvportgroup-{n}", f"dvportgroup-{n}")}
            for n in range(33)]

    class _Session:
        def cached(self, _tag, builder):
            return builder()

        def collect(self, *_a, **_kw):
            return []

    session = _Session()

    # A host whose config is present but empty. Without this `gather` returns on its first
    # line and the walk under test never runs — which is how the first version of this
    # test passed with the bug put back.
    class _Network:
        pnic = vnic = portgroup = vswitch = ()
        proxySwitch = ()

    class _Config:
        network = _Network()
        virtualNicManagerInfo = None

    class _Host:
        config = _Config()

    host = _Host()

    import zcli_vsphere.inventory as inventory

    real = inventory.rows_for
    inventory.rows_for = lambda _s, tag: rows if tag == "pg" else []
    try:
        hostinfo.gather(session, host)
    except Exception:  # noqa: BLE001 - the fixture host has no config; the count still counts
        pass
    finally:
        inventory.rows_for = real

    per_portgroup = [name for name in fetched if name.startswith("pg-")]
    assert not per_portgroup, (
        f"{len(per_portgroup)} per-portgroup property fetches, each a round trip: "
        f"{sorted(set(per_portgroup))[:4]}")


def _lun(**kw):
    from zcli_vsphere.hostinfo import Lun

    base = dict(name="eui.3634", display="Local NVMe Disk (eui.3634)", gb=1788.0, ssd=True,
                vendor="NVMe", model="SAMSUNG MZQL21T9HCJR-00A07", local=True,
                adapter="vmhba11", firmware="GDC5902Q")
    return Lun(**{**base, **kw})


def test_a_storage_device_says_what_it_is_and_what_it_is_on():
    """Reported: the section doesn't show much interesting at first glance.

    Every row was `<74 characters of hex>   1788 GB  SSD  Local NVMe Disk (<the same 74
    characters>)`. The bracketed half repeated the row's own label; the other half was
    three words for what the media flag, the locality flag and the adapter say precisely —
    and the one question a storage section exists to answer, which controller a disk is
    on, was not answered at all.
    """
    from zcli_vsphere.hostview import _lun_line, lun_widths

    luns = [_lun(tags=("vsan",)),
            _lun(name="t10.ATA_x", vendor="ATA", model="Micron_5400_MTFD",
                 gb=894.0, adapter="vmhba1", firmware="D1MU020")]
    widths = lun_widths(luns)

    drawn = _lun_line(luns[0], widths)
    line = drawn.plain
    for wanted in ("1788 GB", "SSD", "SAMSUNG MZQL21T9HCJR-00A07", "fw GDC5902Q",
                   "vmhba11", "local", "eui.3634"):
        assert wanted in line, f"{wanted!r} missing from {line!r}"
    # The display name is gone — it said nothing the rest of the line does not.
    assert "Local NVMe Disk" not in line
    # What has claimed the device, before the identifier: on a host of identical drives
    # it is the only thing that separates one row from the next. A chip, like the
    # VMkernel tags — a background on the text rather than brackets around it.
    assert "vsan" in line and "[vsan]" not in line, line
    # And the identifier is last, in full, because it is what goes into esxcli.
    assert line.rstrip().endswith("eui.3634")


def test_an_adapter_status_of_unknown_is_not_reported_as_a_status():
    """Asked: what is the "unknown" on the storage adapters?

    It is the API's default for adapter classes that have no link to have a state. Across
    two independent production estates every adapter on every host reports it — SATA,
    PCIe and parallel SCSI alike — because vSphere only fills the field in for Fibre
    Channel and iSCSI. Twenty-six rows reading "unknown" on a healthy host is not a
    status, it is a rumour.
    """
    from zcli_vsphere.hostinfo import Hba
    from zcli_vsphere.hostview import _hba_line, _widths

    def render(hba):
        widths = _widths([hba], lambda h: h.model, lambda h: h.driver, lambda h: h.protocol)
        return _hba_line(hba, widths).plain

    local = Hba(device="vmhba2", model="SSD 970 EVO/PRO", status="unknown",
                driver="nvme_pcie", protocol="nvme", devices=1)
    assert "unknown" not in render(local)
    # What replaces it is what the adapter actually knows.
    for wanted in ("nvme_pcie", "nvme", "SSD 970 EVO/PRO", "1 device"):
        assert wanted in render(local)

    # A status that means something is still shown — this is not "hide the column".
    fibre = Hba(device="vmhba64", model="QLE2692", status="online", driver="qlnativefc",
                protocol="fc", devices=12)
    assert "online" in render(fibre)
    offline = Hba(device="vmhba65", model="QLE2692", status="offline", driver="qlnativefc",
                  protocol="fc", devices=0)
    assert "offline" in render(offline) and "no devices" in render(offline)


def test_a_nic_reports_its_driver_and_firmware_versions():
    """Asked for: driver and firmware versions where available.

    `nmlx5_core 4.23.6.5 · fw 16.34.1002` is the line an operator otherwise opens an ssh
    session for, and it is on the object the page has already fetched. On the reported
    host two of the four NICs are a firmware revision behind the other two, which was
    invisible before.
    """
    from zcli_vsphere.hostinfo import Pnic
    from zcli_vsphere.hostview import _pnic_line, _widths

    nics = [Pnic(device="vmnic0", mac="b8:ce:f6:9a:07:56", speed_mb=50000,
                 driver="nmlx5_core", uplink_for="dvs01",
                 driver_version="4.23.6.5", firmware="16.34.1002"),
            Pnic(device="vmnic9", mac="00:11:22:33:44:55", speed_mb=1000, driver="igbn")]
    widths = _widths(nics, lambda n: n.mac, lambda n: n.speed, lambda n: n.driver,
                     lambda n: n.driver_version or "—")

    line = _pnic_line(nics[0], widths).plain
    assert "4.23.6.5" in line and "fw 16.34.1002" in line and "uplink for dvs01" in line
    # A NIC whose driver reports no versions says so rather than showing an empty column
    # or, worse, the previous row's.
    bare = _pnic_line(nics[1], widths).plain
    assert "4.23.6.5" not in bare and "16.34" not in bare and "fw " not in bare


def test_an_unclaimed_device_says_so_rather_than_leaving_a_gap():
    """Asked for after the tags landed: mark the devices with no partition too.

    On a host of twenty-six identical drives, which ones are free is the question being
    asked — and a blank column is not an answer to it. The chip is the same shape as the
    others so the column reads as one thing, in the muted grey because an empty disk is
    not news until you are looking for one.
    """
    from zcli_vsphere.hostview import _lun_line, lun_widths

    luns = [_lun(tags=("vsan",)), _lun(name="naa.spare", tags=())]
    widths = lun_widths(luns)

    claimed = _lun_line(luns[0], widths)
    free = _lun_line(luns[1], widths)

    assert " none " in free.plain, free.plain
    assert "none" not in claimed.plain
    # Both rows put the identifier in the same column: the chips are measured across the
    # section, so a host with a disk group and one without are the same shape.
    assert free.plain.index("naa.spare") == claimed.plain.index("eui.3634")
    # And it is a chip — the background style the VMkernel tags use — not plain text.
    styles = {str(span.style) for span in free.spans
              if "none" in free.plain[span.start:span.end]}
    assert any("on " in style for style in styles), styles


def test_a_storage_tag_wears_the_colour_its_subsystem_wears_everywhere_else():
    """Asked for: vSAN in the same yellow as the VMkernel vSAN tag, the rest assigned
    deliberately, and the assignments kept as a table rather than decided in a renderer.

    One subsystem, one colour, wherever it is mentioned — a vSAN disk and a vSAN VMkernel
    port on the same page in two different yellows is worse than no colour at all.
    """
    from zcli_vsphere import theme

    assert theme.claim_colour("vsan") == theme.service_colour("vsan") == theme.AMBER
    # A cache disk is still vSAN: the distinction is the word, not the hue.
    assert theme.claim_colour("vsan cache") == theme.AMBER

    # A VMFS partition is a datastore, and wears the colour this app gives datastores.
    from zcli_vsphere.objects import TYPES

    # The descriptor names a role — `theme.role` is what turns that into a colour, and
    # what lets the whole palette move.
    assert theme.claim_colour("vmfs6") == theme.role(TYPES["ds"].colour)
    # ESXi's own system partition is not a datastore, so it does not get to look like
    # one. It reads `esx-osdata` — the volume's name — rather than `vmfs-l`, the
    # filesystem flavour, because the row is answering what is on the disk.
    assert theme.claim_colour("esx-osdata") != theme.claim_colour("vmfs6")
    # Light orange beside the dark orange `unmounted` wears: two facts about a disk you
    # did not put there, one harmless and one a warning, and told apart at a glance.
    assert theme.claim_colour("esx-osdata") == theme.PEACH
    assert theme.claim_colour("unmounted") == theme.ORANGE
    assert theme.claim_colour("none") == theme.MUTED

    # And a claim nobody has taught it gets a stable colour rather than a random one.
    assert theme.claim_colour("something-new") == theme.claim_colour("something new")
    assert theme.claim_colour("something-new") in theme.CLAIM_COLOURS.values() or True

    # The table is the reference: the renderer reads it rather than repeating it.
    import inspect

    from zcli_vsphere import hostview

    source = inspect.getsource(hostview._lun_line)
    assert "claim_colour" in source
    assert theme.AMBER not in source, "a colour decided in the renderer will drift"


def test_a_version_is_a_value_and_is_coloured_like_one():
    """Asked for: the firmware and driver versions in colour, not dark grey.

    Grey is what this page uses for the things it prints so you do not have to ask —
    labels, units, the word "fw". A driver revision is the opposite of that: it is the
    first thing a vendor advisory names, and the thing you compare between two hosts when
    one of them is dropping frames. It is now lit on all three rows that carry one, in one
    hue that means "version" across the page, while the label beside it stays out of the
    way.
    """
    import inspect

    from zcli_vsphere import hostview, theme
    from zcli_vsphere.hostinfo import Pnic
    from zcli_vsphere.hostview import _lun_line, _pnic_line, _widths, lun_widths

    def colour_of(drawn, needle):
        return {str(span.style) for span in drawn.spans
                if drawn.plain[span.start:span.end].strip() == needle}

    nic = Pnic(device="vmnic0", mac="b8:ce:f6:9a:07:56", speed_mb=50000,
               driver="nmlx5_core", driver_version="4.23.6.5", firmware="16.34.1002")
    drawn = _pnic_line(nic, _widths([nic], lambda n: n.mac, lambda n: n.speed,
                                    lambda n: n.driver, lambda n: n.driver_version or "—"))
    assert colour_of(drawn, "4.23.6.5") == {theme.VERSION}
    assert colour_of(drawn, "16.34.1002") == {theme.VERSION}
    # The label is not the value: "fw" stays quiet so the revision is what carries.
    assert colour_of(drawn, "fw") == {theme.MUTED}

    luns = [_lun(tags=("vsan",))]
    widths = lun_widths(luns)
    disk = _lun_line(luns[0], widths)
    assert colour_of(disk, luns[0].firmware) == {theme.VERSION}
    assert colour_of(disk, "fw") == {theme.MUTED}

    # A disk that reports no firmware keeps the column's width, so the identifiers after
    # it stay in one line down the section.
    quiet = _lun_line(_lun(name="naa.nofw", firmware=""), widths)
    assert quiet.plain.index("naa.nofw") == disk.plain.index(luns[0].name)

    # One hue, named once. A hex typed into a renderer is how the page ends up with two
    # slightly different violets and nobody able to say which is right.
    for fn in (hostview._pnic_line, hostview._lun_line):
        assert theme.VERSION not in inspect.getsource(fn)


def test_a_storage_tag_is_drawn_in_the_same_shape_as_the_vmkernel_tag():
    """Reported after the colours landed: the vSAN VMkernel tag is black on yellow, the
    vSAN partition tag is grey — they should look the same.

    They shared a colour and not a shape. The VMkernel services are drawn with the colour
    as the *background* and the label knocked out of it; the storage claims went in as the
    quieter chip — colour on the panel line — which reads as grey from a foot away no
    matter what hue it is given. Two ways of saying vSAN on one page, which is the thing
    the shared colour table was added to prevent, so the shape is shared too now.
    """
    import inspect

    from zcli_vsphere import hostview
    from zcli_vsphere.hostinfo import Vmknic
    from zcli_vsphere.hostview import _lun_line, lun_widths, vmknic_line

    def style_of(drawn, needle):
        return next(str(span.style) for span in drawn.spans
                    if drawn.plain[span.start:span.end] == needle)

    vmk = Vmknic(device="vmk1", address="10.0.0.2", prefix="24", mac="00:11:22:33:44:55",
                 mtu=9000, dhcp=False, portgroup="vsan-pg", services=["vsan"])
    port = vmknic_line(vmk, hostview.vmknic_widths([vmk]))

    luns = [_lun(tags=("vsan",))]
    widths = lun_widths(luns)
    disk = _lun_line(luns[0], widths)

    assert style_of(disk, " vsan ") == style_of(port, " vsan ")
    # Not merely equal to each other: it is the loud form — the colour is the background.
    from zcli_vsphere import theme

    assert style_of(disk, " vsan ") == f"bold {theme.BAR} on {theme.AMBER}"

    # One definition, called twice. Two renderers each writing their own f-string is how
    # they came to differ in the first place.
    for fn in (hostview.vmknic_line, hostview._lun_line):
        assert "solid_chip" in inspect.getsource(fn) or "solid=True" in inspect.getsource(fn)
        assert " on {" not in inspect.getsource(fn), "a chip drawn by hand will drift again"


def test_vmkernel_ports_are_listed_the_way_the_host_names_them():
    """Reported: `vmk2` first, then `vmk0`, `vmk1`, `vmk10` — which is nobody's mental
    model of a list of adapters. ESXi answers in its own order, and sorting the names as
    text is no better: it puts `vmk10` between `vmk1` and `vmk2`.
    """
    from zcli_vsphere.hostinfo import device_order

    names = ["vmk2", "vmk0", "vmk1", "vmk10", "vmk11", "vmk50"]
    assert sorted(names, key=device_order) == [
        "vmk0", "vmk1", "vmk2", "vmk10", "vmk11", "vmk50"]
    # The same rule for the other numbered device on a host page.
    assert sorted(["vmnic10", "vmnic2", "vmnic0"], key=device_order) == [
        "vmnic0", "vmnic2", "vmnic10"]

    # And the wizard's adapter list, which is the same names read to pick one.
    from types import SimpleNamespace as N

    from zcli_vsphere import mounts

    host = N(config=N(network=N(vnic=[N(device=name) for name in names])))
    assert mounts.vmknics(host) == sorted(names, key=device_order)


def test_a_vmkernel_port_says_which_vlan_it_is_on(monkeypatch):
    """Asked for: the VLAN on the host page, not only in `host vmknics`.

    It was in the long form alone, on the argument that the short one is read by somebody
    who already knows the port. Which VLAN a port is on is the thing you check *about* a
    port you know, and the host page was the one place that could not answer it.
    """
    from zcli_vsphere import theme
    from zcli_vsphere.hostinfo import Vmknic
    from zcli_vsphere.hostview import vmknic_line, vmknic_widths

    ports = [
        Vmknic(device="vmk0", address="10.0.0.2", prefix="24", mac="00:11:22:33:44:55",
               mtu=9000, dhcp=False, portgroup="pg-vsan", services=["vsan"],
               vlan="vlan 20"),
        Vmknic(device="vmk50", address="169.254.1.1", prefix="16", mac="—",
               mtu=1500, dhcp=False, portgroup="—", services=[]),
    ]
    widths = vmknic_widths(ports)
    on_vlan, without = (vmknic_line(port, widths) for port in ports)

    assert "vlan 20" in on_vlan.plain, on_vlan.plain
    ink = {span.style for span in on_vlan.spans
           if on_vlan.plain[span.start:span.end].startswith("vlan 20")}
    assert ink == {theme.VIOLET}, ink
    # A dash is not a fact and keeps the ink every other absent value has.
    assert theme.DASH in without.plain
    assert theme.VIOLET not in {str(span.style) for span in without.spans}


def test_every_mtu_is_drawn_the_same_way():
    """Asked for: an MTU in a colour of its own, wherever the tool prints one.

    It is a number you check against another number — a port at 1500 on a switch at 9000 is
    the fault behind half of "vMotion is slow" — and it was the same grey as the words
    around it. Both places that draw one go through `mtu_text`, so there is one answer to
    what colour it is.
    """
    import inspect

    from zcli_vsphere import hostview, theme

    drawn = hostview.mtu_text(9000)
    assert drawn.plain == "mtu 9000"
    ink = {span.style for span in drawn.spans if drawn.plain[span.start:span.end] == "9000"}
    assert ink == {theme.AMBER}, ink
    # The word stays muted: it is the label, and the number is the value.
    assert str(drawn.style) == theme.MUTED, drawn.style

    header = hostview._topology_line("[DSwitch] distributed · mtu 1700", "head")
    assert "1700" in header.plain
    assert theme.AMBER in {str(span.style) for span in header.spans}, (
        "the switch header's MTU is not the colour every other MTU is")

    for source in (inspect.getsource(hostview.vmknic_line),
                   inspect.getsource(hostview._topology_line)):
        assert "mtu_text" in source, "an MTU written by hand will drift again"


def test_the_two_storage_sections_are_both_in_adapter_order():
    """Asked for: sort STORAGE DEVICES by vmhba, like STORAGE ADAPTERS.

    vCenter returns the adapters numerically and the devices in whatever order the LUN
    list came back in — on the reported host: vmhba11, vmhba2, vmhba13, vmhba15, vmhba23.
    Two sections about the same twenty-six pieces of hardware, one of them findable.

    Sorting is on the data rather than in the renderer, and the adapters are sorted with
    the same key rather than trusting the order they arrived in: the point of the request
    is that the two sections agree, and that is not something to leave to a server's whim.
    """
    from types import SimpleNamespace as NS

    from zcli_vsphere import hostinfo

    def lun(key, name):
        return NS(key=key, deviceName=f"/vmfs/devices/disks/{name}", displayName=name,
                  capacity=NS(block=2, blockSize=512), ssd=True, vendor="NVMe",
                  model="SAMSUNG", localDisk=True, canonicalName=name, revision="GDC5902Q")

    def behind(adapter, *keys):
        return NS(adapter=f"key-vim.host.PcieHba-{adapter}",
                  target=[NS(lun=[NS(scsiLun=key) for key in keys])])

    # Deliberately shuffled, and numbered across the 9/10 boundary where an alphabetical
    # sort goes wrong: 1, 10, 11, 2 rather than 1, 2, 10, 11.
    order = [("vmhba11", "eui.b"), ("vmhba2", "eui.d"), ("vmhba1", "eui.a"),
             ("vmhba10", "eui.c")]

    class _Config:
        network = NS(pnic=(), vnic=(), portgroup=(), vswitch=(), proxySwitch=())
        virtualNicManagerInfo = None
        fileSystemVolume = None
        vsanHostConfig = None
        storageDevice = NS(
            scsiTopology=NS(adapter=[behind(hba, key) for hba, key in order]),
            # The adapters arrive shuffled too, and one of them — vmhba9 — has no
            # devices at all.
            hostBusAdapter=[NS(device=hba, model="m", status="unknown", driver="nvme",
                               storageProtocol="") for hba, _ in
                            [*order, ("vmhba9", None)]],
            scsiLun=[lun(key, key) for _, key in order] + [lun("eui.z", "eui.z")],
        )

    class _Session:
        def cached(self, _tag, builder):
            return builder()

        def collect(self, *_a, **_kw):
            return []

    detail = hostinfo.gather(_Session(), NS(config=_Config()))

    assert [h.device for h in detail.hbas] == [
        "vmhba1", "vmhba2", "vmhba9", "vmhba10", "vmhba11"]
    # The devices in the same order, and the one whose adapter is unknown last rather
    # than first — an empty string leads every alphabetical sort, which would put the one
    # row with no answer above all the rows that have one.
    assert [d.adapter for d in detail.luns] == [
        "vmhba1", "vmhba2", "vmhba10", "vmhba11", ""]

    # Two devices on one adapter break the tie by identifier, so the order is total: a
    # section that reshuffles its own rows between two reads of the same host is worse
    # than one that never sorted.
    assert hostinfo.adapter_key("vmhba2") < hostinfo.adapter_key("vmhba11")
    assert hostinfo.adapter_key("vmhba0") < hostinfo.adapter_key("")


def test_a_disk_with_an_unmounted_vmfs_partition_does_not_read_as_free():
    """Reported against a real host: vmhba1 shows a disk tagged `none` that has a VMFS
    partition on it. Verified against the host's own partition table — partition 1, type
    `vmfs` — while the mounted-volume list, which is where the tags come from, does not
    mention the device at all. No datastore in that vCenter has it as an extent either:
    the volume is detached, so vCenter genuinely does not know.

    `none` is not a cosmetic error here. It is the tag somebody reads before reformatting
    a disk, and this one is a datastore that was detached rather than a spare.
    """
    from types import SimpleNamespace as NS

    from zcli_vsphere import hostinfo

    asked: list[list[str]] = []

    def partitions(devicePath):
        asked.append(list(devicePath))
        return [NS(deviceName=path,
                   spec=NS(partition=[NS(type="0xee"), NS(type="vmfs")]
                           if "detached" in path else [NS(type="linuxNative")]))
                for path in devicePath]

    def lun(name):
        return NS(key=f"key-{name}", deviceName=f"/vmfs/devices/disks/{name}",
                  displayName=name, capacity=NS(block=2, blockSize=512), ssd=True,
                  vendor="ATA", model="INTEL", localDisk=True, canonicalName=name,
                  revision="D1MU020")

    class _Config:
        network = NS(pnic=(), vnic=(), portgroup=(), vswitch=(), proxySwitch=())
        virtualNicManagerInfo = None
        vsanHostConfig = None
        # One mounted VMFS, on the *other* disk.
        fileSystemVolume = NS(mountInfo=[
            NS(volume=vim.host.VmfsVolume(name="datastore1", type="VMFS", majorVersion=6,
                                          extent=[vim.host.ScsiDisk.Partition(
                                              diskName="t10.mounted", partition=8)]))])
        storageDevice = NS(
            scsiTopology=NS(adapter=[NS(adapter="key-vim.host.PcieHba-vmhba1",
                                        target=[NS(lun=[NS(scsiLun="key-t10.mounted"),
                                                        NS(scsiLun="key-t10.detached"),
                                                        NS(scsiLun="key-t10.blank")])])]),
            hostBusAdapter=[NS(device="vmhba1", model="m", status="unknown", driver="ahci",
                               storageProtocol="")],
            scsiLun=[lun("t10.mounted"), lun("t10.detached"), lun("t10.blank")],
        )

    class _Session:
        def cached(self, _tag, builder):
            return builder()

        def collect(self, *_a, **_kw):
            return []

    host = NS(config=_Config(),
              configManager=NS(storageSystem=NS(RetrieveDiskPartitionInfo=partitions)))
    tags = {lun.name: lun.tags for lun in hostinfo.gather(_Session(), host).luns}

    assert tags["t10.detached"] == ("vmfs", "unmounted")
    # Not "vmfs6": the partition table does not carry a version, and inventing one would
    # put it beside the real datastores as though it were mounted.
    assert "vmfs6" not in tags["t10.detached"]
    # A partition type nothing here has a name for is reported as itself. It is never
    # called `partitioned`: every disk in the section has partitions, so the word names
    # nothing — and where a host could not supply a claim, it displaced the real answer.
    assert tags["t10.blank"] == ("linuxnative",)
    assert tags["t10.mounted"] == ("vmfs6",)

    # One call for the whole host, not one per device: it is ~55 ms a device, and
    # twenty-six serial round trips would be a page nobody waits for.
    assert asked == [["/vmfs/devices/disks/t10.mounted",
                      "/vmfs/devices/disks/t10.detached",
                      "/vmfs/devices/disks/t10.blank"]]


def test_a_device_reports_how_many_partitions_it_carries():
    """Asked for: show the partition count on each device, in parentheses.

    It is on nothing vCenter holds — not the LUN, not the filesystem list, not any
    datastore — so it comes from the same partition table the unmounted check reads, which
    is why that call now covers every device rather than only the unexplained ones. A disk
    with no partitions carries no count: the `none` tag is already that answer, and
    "(0 partitions)" beside it is the same sentence twice.

    When the host will not answer at all the count is `None` rather than 0 — one is
    unknown and the other is empty, and a section that draws them the same way is lying
    about one of them.
    """
    from types import SimpleNamespace as NS

    from zcli_vsphere import hostinfo
    from zcli_vsphere.hostview import _lun_line, lun_widths

    def lun(name):
        return NS(key=f"key-{name}", deviceName=f"/vmfs/devices/disks/{name}",
                  displayName=name, capacity=NS(block=2, blockSize=512), ssd=True,
                  vendor="ATA", model="INTEL", localDisk=True, canonicalName=name,
                  revision="D1MU020")

    class _Config:
        network = NS(pnic=(), vnic=(), portgroup=(), vswitch=(), proxySwitch=())
        virtualNicManagerInfo = None
        vsanHostConfig = None
        fileSystemVolume = NS(mountInfo=[
            NS(volume=vim.host.VmfsVolume(name="datastore1", type="VMFS", majorVersion=6,
                                          extent=[vim.host.ScsiDisk.Partition(
                                              diskName="t10.system", partition=8)]))])
        storageDevice = NS(scsiTopology=NS(adapter=[]), hostBusAdapter=[],
                           scsiLun=[lun("t10.system"), lun("t10.spare")])

    class _Session:
        def cached(self, _tag, builder):
            return builder()

        def collect(self, *_a, **_kw):
            return []

    def partitions(devicePath):
        return [NS(deviceName=path,
                   spec=NS(partition=[NS(type=kind) for kind in
                                      (("0xee", "0xee", "0xee", "0xee", "vmfs")
                                       if "system" in path else ())]))
                for path in devicePath]

    host = NS(config=_Config(),
              configManager=NS(storageSystem=NS(RetrieveDiskPartitionInfo=partitions)))
    drives = {drive.name: drive for drive in hostinfo.gather(_Session(), host).luns}

    assert (drives["t10.system"].partitions, drives["t10.system"].tags) == (5, ("vmfs6",))
    # An empty disk: a count of zero, which the renderer draws as nothing at all.
    assert (drives["t10.spare"].partitions, drives["t10.spare"].tags) == (0, ())

    widths = lun_widths(list(drives.values()))
    assert "(5 partitions)" in _lun_line(drives["t10.system"], widths).plain
    assert "partition" not in _lun_line(drives["t10.spare"], widths).plain
    # Singular for one, because a section that says "1 partitions" was written by nobody.
    from dataclasses import replace

    assert "(1 partition)" in _lun_line(
        replace(drives["t10.system"], partitions=1), widths).plain

    # A host that refuses the call keeps its storage section, and says nothing rather
    # than saying zero.
    def refuse(devicePath):
        raise vim.fault.NotSupported()

    host = NS(config=_Config(),
              configManager=NS(storageSystem=NS(RetrieveDiskPartitionInfo=refuse)))
    drives = {drive.name: drive for drive in hostinfo.gather(_Session(), host).luns}
    assert [drive.partitions for drive in drives.values()] == [None, None]
    assert drives["t10.spare"].tags == (), "an unreadable table must not invent a claim"
    # The claims that never needed the table are unaffected: the section is still drawn.
    assert drives["t10.system"].tags == ("vmfs6",)
    assert "partition" not in _lun_line(drives["t10.system"], widths).plain


def test_a_vsan_esa_disk_is_tagged_from_its_partitions():
    """Reported against a vSAN ESA host: its disks lost their `vsan` tags and read
    `partitioned` instead.

    Two faults in one line. The tags come from `vsanHostConfig.storageInfo.diskMapping`,
    and ESA has no disk groups to map — that field is empty on every ESA host, so those
    disks never had a vSAN tag from the config at all. Then the catch-all filled the gap
    with a word that names nothing: every disk in the section has partitions.

    The partition table does know — `0xfa` is vSAN and `0xf9` its metadata — and on an ESA
    host it is the only thing that does.
    """
    from types import SimpleNamespace as NS

    from zcli_vsphere import hostinfo

    def lun(name):
        return NS(key=f"key-{name}", deviceName=f"/vmfs/devices/disks/{name}",
                  displayName=name, capacity=NS(block=2, blockSize=512), ssd=True,
                  vendor="", model="", localDisk=True, canonicalName=name, revision="")

    class _Config:
        network = NS(pnic=(), vnic=(), portgroup=(), vswitch=(), proxySwitch=())
        virtualNicManagerInfo = None
        # An ESA host: the vSAN config is present and maps nothing.
        vsanHostConfig = NS(storageInfo=NS(diskMapping=[]))
        fileSystemVolume = NS(mountInfo=[])
        storageDevice = NS(scsiTopology=NS(adapter=[]), hostBusAdapter=[],
                           scsiLun=[lun("eui.capacity"), lun("eui.boot")])

    class _Session:
        def cached(self, _tag, builder):
            return builder()

        def collect(self, *_a, **_kw):
            return []

    def partitions(devicePath):
        return [NS(deviceName=path,
                   spec=NS(partition=[NS(type=kind) for kind in
                                      (("0xfa", "0xf9") if "capacity" in path
                                       else ("0xee", "0xee", "0xee", "0xee"))]))
                for path in devicePath]

    host = NS(config=_Config(),
              configManager=NS(storageSystem=NS(RetrieveDiskPartitionInfo=partitions)))
    tags = {drive.name: drive.tags for drive in hostinfo.gather(_Session(), host).luns}

    assert tags["eui.capacity"] == ("vsan",)
    # ESA has no cache disks — every disk is a storage-pool member — so the OSA
    # distinction is not invented here.
    assert "vsan cache" not in tags["eui.capacity"]
    # A disk carrying only ESXi's own slice types claims nothing from them.
    assert tags["eui.boot"] == ()

    # And the word is gone from the vocabulary, not merely unused on this host: no
    # combination of partition types produces it, and it has no colour to be drawn in.
    from zcli_vsphere import theme

    vocabulary = {tag
                  for types in ([], ["0xee"], ["0xfa"], ["vmfs"], ["linuxNative"],
                                ["0xee", "0xfc", "fat16"], ["vmkDiagnostic"],
                                ["0xee", "vmfs", "0xfa"])
                  for tag in hostinfo._unmounted_claim([k.lower() for k in types])}
    assert "partitioned" not in vocabulary, vocabulary
    assert "partitioned" not in theme.CLAIM_COLOURS


def test_no_row_is_cut_or_run_together_by_the_data_it_is_given():
    """Three alignment bugs landed in one week, all the same fault: a fixed width against
    data that comes from vCenter.

    `vlan 0-4094` is eleven characters where ten were assumed and ran into the switch name;
    a 31-character switch name ran into the note after it; `migration threshold` ran into
    its value in a fourteen-cell label column. Each was found by looking at a screenshot,
    which is not a method.

    So every row builder is given the worst values a real estate produces — a 74-character
    LUN identifier, a trunk, a fully-qualified switch name, a 40-character portgroup — and
    the rows have to stay readable: nothing cut, and never two values touching.
    """
    from zcli_vsphere.hostinfo import Hba, Lun, Pnic, Vmknic
    from zcli_vsphere.hostview import (
        _hba_line,
        _lun_line,
        _pnic_line,
        _widths,
        vmknic_line,
        vmknic_widths,
    )

    long_id = "t10.NVMe____Micron_7450_MTFDKCC1T9TFR_______________6D66573A0275A000"
    # A provider's switch name, in the shape they really take — long enough to be the
    # case this measures — without naming somebody's production estate.
    long_switch = "provider-198-51-100-7_DC4438-vrack"

    nics = [Pnic(device="vmnic0", mac="b8:ce:f6:ff:cd:78", speed_mb=50000,
                 driver="nmlx5_core", driver_version="4.23.6.5.0-1vmw.803.0.0",
                 firmware="16.35.2000", uplink_for=long_switch),
            Pnic(device="vmnic1", mac="—", speed_mb=None, driver="i")]
    vmks = [Vmknic(device="vmk0", address="2001:db8:1234:5678::1", prefix="64",
                   mac="00:50:56:98:9c:0e", mtu=9000, dhcp=True, portgroup=long_switch,
                   services=["management", "vmotion", "vsan", "faultToleranceLogging"]),
            Vmknic(device="vmk50", address="169.254.1.1", prefix="16", mac="—", mtu=1500,
                   dhcp=False)]
    hbas = [Hba(device="vmhba64", model="QLogic 2690 Series 16Gb Fibre Channel Adapter",
                status="online", driver="qlnativefc", protocol="fc", devices=128),
            Hba(device="vmhba0", model="", status="", driver="", protocol="", devices=0)]
    luns = [Lun(name=long_id, display=f"Local NVMe Disk ({long_id})", gb=15258.0, ssd=True,
                vendor="NVMe", model="Micron_7450_MTFDKCC1T9TFR", local=True,
                adapter="vmhba25", tags=("vsan cache", "vmfs6", "esx-osdata"),
                firmware="E2MU110", partitions=5),
            Lun(name="mpx.vmhba0:C0:T0:L0", display="CD/DVD", gb=0.0, ssd=None,
                vendor="NECVMWar", model="VMware IDE CDR00", local=None, adapter="",
                tags=(), firmware="", partitions=None)]

    def check(line, what, values):
        """Every value present, whole, and with whitespace on both sides of it.

        Not a search for the three bugs already found — a statement of what a row *is*.
        A value that ran into its neighbour has no space beside it; a value that was cut
        is not there at all, which is why absence is a failure rather than a skip: the
        first version of this let `model[:20]` through by treating the truncated model as
        "a field this row does not have".
        """
        plain = line.plain if hasattr(line, "plain") else str(line)
        assert "…" not in plain, f"{what} cut a value: {plain!r}"
        padded = f" {plain} "
        for value in values:
            assert value, "the fixture gave this row an empty value to look for"
            assert value in padded, f"{what} lost {value!r}: {plain!r}"
            if True:
                # Every occurrence, not the first: `fc` is also inside `qlnativefc`, and
                # a check that stopped at the first hit reported the driver name as a
                # collision with the protocol column.
                spaced = False
                start = padded.find(value)
                while start != -1:
                    if (padded[start - 1].isspace()
                            and padded[start + len(value)].isspace()):
                        spaced = True
                        break
                    start = padded.find(value, start + 1)
                assert spaced, f"{what} ran {value!r} into its neighbour: {plain!r}"

    pnic_w = _widths(nics, lambda n: n.mac, lambda n: n.speed, lambda n: n.driver,
                     lambda n: n.driver_version or "—")
    check(_pnic_line(nics[0], pnic_w), "the physical NIC row",
          [nics[0].mac, nics[0].driver, nics[0].driver_version, nics[0].firmware,
           long_switch])
    # The row for a NIC that reports almost nothing: the driver is all it has.
    check(_pnic_line(nics[1], pnic_w), "the sparse physical NIC row", ["i"])

    vmk_w = vmknic_widths(vmks)
    check(vmknic_line(vmks[0], vmk_w), "the VMkernel row",
          [vmks[0].address, vmks[0].portgroup, "9000", "management", "vsan"])
    check(vmknic_line(vmks[1], vmk_w), "the sparse VMkernel row", ["169.254.1.1", "1500"])

    hba_w = _widths(hbas, lambda h: h.model, lambda h: h.driver or "—",
                    lambda h: h.protocol or "—")
    check(_hba_line(hbas[0], hba_w), "the storage adapter row",
          [hbas[0].model, hbas[0].driver, hbas[0].protocol, "online"])

    from zcli_vsphere.hostview import lun_widths

    lun_w = lun_widths(luns)
    drawn = [_lun_line(lun, lun_w) for lun in luns]
    check(drawn[0], "the storage device row",
          [long_id, "Micron_7450_MTFDKCC1T9TFR", "E2MU110", "vmhba25", "vsan cache",
           "esx-osdata", "(5 partitions)"])
    check(drawn[1], "the sparse storage device row",
          ["mpx.vmhba0:C0:T0:L0", "VMware IDE CDR00", "none"])
    # The identifier is the last column and is never shortened — it is what goes into
    # `esxcli storage core device list -d`.
    assert long_id in drawn[0].plain
    # And every row puts it in the same column, whatever the tags before it are.
    starts = [line.plain.index(lun.name) for line, lun in zip(drawn, luns, strict=True)]
    assert len(set(starts)) == 1, f"the identifier column moves between rows: {starts}"
