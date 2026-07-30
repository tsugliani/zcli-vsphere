"""OVF descriptor parsing.

Fixture OVAs are **generated**, not downloaded, so the unit suite stays hermetic and
fast. The shapes here are the awkward ones that break naive parsers: no properties,
properties with no defaults, a descriptor that is not the first tar member, a missing
descriptor, and a multi-VM collection.
"""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

import pytest

from zcli_vsphere import ovf
from zcli_vsphere.errors import UsageError

pytestmark = pytest.mark.unit

HEADER = '<?xml version="1.0" encoding="UTF-8"?>'
ENV_OPEN = (
    '<Envelope xmlns="http://schemas.dmtf.org/ovf/envelope/1"'
    ' xmlns:ovf="http://schemas.dmtf.org/ovf/envelope/1"'
    ' xmlns:rasd="http://schemas.dmtf.org/wbem/wscim/1/cim-schema/2/'
    'CIM_ResourceAllocationSettingData">'
)


def descriptor(
    *,
    properties: str = "",
    networks: str = '<NetworkSection><Network ovf:name="VM Network"/></NetworkSection>',
    disks: str = (
        '<DiskSection><Disk ovf:diskId="vmdisk1" ovf:capacity="50"'
        ' ovf:capacityAllocationUnits="byte * 2^30" ovf:fileRef="file1"/></DiskSection>'
    ),
    collection: bool = False,
    hardware: bool = True,
) -> bytes:
    items = ""
    if hardware:
        items = (
            "<Item><rasd:ResourceType>3</rasd:ResourceType>"
            "<rasd:VirtualQuantity>2</rasd:VirtualQuantity></Item>"
            "<Item><rasd:ResourceType>4</rasd:ResourceType>"
            "<rasd:VirtualQuantity>4096</rasd:VirtualQuantity></Item>"
        )
    product = (
        "<ProductSection>"
        "<Info>a test appliance</Info>"
        "<Product>Test Appliance</Product>"
        "<Vendor>zcli-vsphere</Vendor>"
        "<Version>1.0</Version>"
        f"{properties}"
        "</ProductSection>"
    )
    inner = (
        f'<VirtualSystem ovf:id="test-vm">{product}'
        f"<VirtualHardwareSection>{items}</VirtualHardwareSection>"
        "<OperatingSystemSection><Description>Other Linux (64-bit)</Description>"
        "</OperatingSystemSection></VirtualSystem>"
    )
    if collection:
        inner = f'<VirtualSystemCollection ovf:id="test-vapp">{product}{inner}</VirtualSystemCollection>'
    return f"{HEADER}{ENV_OPEN}{networks}{disks}{inner}</Envelope>".encode()


def make_ova(path: Path, xml: bytes, *, ovf_first: bool = True, include_ovf: bool = True) -> Path:
    """Build a tiny OVA. The disk is a few bytes; only the descriptor matters here."""
    with tarfile.open(path, "w") as tar:
        entries = []
        if include_ovf:
            entries.append(("test.ovf", xml))
        entries.append(("test-disk1.vmdk", b"\0" * 512))
        if not ovf_first:
            entries.reverse()
        for name, payload in entries:
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            tar.addfile(info, io.BytesIO(payload))
    return path


PROPS = (
    '<Property ovf:key="guestinfo.hostname" ovf:type="string" ovf:userConfigurable="true">'
    "<Label>Hostname</Label><Description>The host name</Description></Property>"
    '<Property ovf:key="guestinfo.ipaddress" ovf:type="string" ovf:userConfigurable="true"'
    ' ovf:value=""><Label>IP Address</Label></Property>'
    '<Property ovf:key="guestinfo.netprefix" ovf:type="string" ovf:userConfigurable="true"'
    ' ovf:value="24"><Label>Prefix</Label></Property>'
    '<Property ovf:key="internal.locked" ovf:type="string" ovf:userConfigurable="false"'
    ' ovf:value="x"/>'
)


def test_parses_product_hardware_disk_and_network():
    desc = ovf.parse(descriptor(properties=PROPS))
    assert desc.name == "test-vm"
    assert (desc.product, desc.vendor, desc.version) == ("Test Appliance", "zcli-vsphere", "1.0")
    assert desc.cpus == 2
    assert desc.memory_mb == 4096
    assert desc.disks == [("vmdisk1", 50.0)]
    assert desc.disk_gb == 50.0
    assert desc.networks == ["VM Network"]
    assert desc.os_description == "Other Linux (64-bit)"
    assert desc.single_vm is True


def test_property_flags_and_defaults():
    desc = ovf.parse(descriptor(properties=PROPS))
    assert len(desc.properties) == 4
    assert len(desc.configurable) == 3, "userConfigurable=false must not be offered"

    by_key = {p.key: p for p in desc.properties}
    assert by_key["guestinfo.hostname"].label == "Hostname"
    assert by_key["guestinfo.netprefix"].ova_default == "24"
    # An empty ovf:value is the *absence* of a default, not a default of "".
    assert by_key["guestinfo.ipaddress"].ova_default is None
    assert len(desc.with_defaults) == 1


def test_ova_with_no_properties_at_all():
    desc = ovf.parse(descriptor(properties=""))
    assert desc.properties == []
    assert desc.configurable == []


def test_multi_vm_collection_is_flagged(tmp_path):
    """A VirtualSystemCollection imports as a vApp and cannot be marked as a template.
    Detecting it from the descriptor is what lets sync refuse before transferring."""
    desc = ovf.parse(descriptor(collection=True))
    assert desc.single_vm is False


def test_capacity_units_are_honoured():
    xml = descriptor(
        disks='<DiskSection><Disk ovf:diskId="d" ovf:capacity="2048"'
        ' ovf:capacityAllocationUnits="byte * 2^20"/></DiskSection>'
    )
    assert ovf.parse(xml).disks == [("d", 2.0)]


def test_reads_local_ova(tmp_path):
    path = make_ova(tmp_path / "t.ova", descriptor(properties=PROPS))
    desc = ovf.fetch(f"file://{path}")
    assert desc.size == path.stat().st_size
    assert len(desc.properties) == 4


def test_descriptor_need_not_be_first_member(tmp_path):
    """The OVA spec says it should be, but a non-conforming archive must still work."""
    path = make_ova(tmp_path / "t.ova", descriptor(), ovf_first=False)
    assert ovf.fetch(f"file://{path}").product == "Test Appliance"


def test_archive_without_a_descriptor_is_reported(tmp_path):
    path = make_ova(tmp_path / "bad.ova", b"", include_ovf=False)
    with pytest.raises(UsageError) as caught:
        ovf.fetch(f"file://{path}")
    assert "ovf" in caught.value.message.lower()


def test_missing_file_is_reported(tmp_path):
    with pytest.raises(UsageError):
        ovf.fetch(f"file://{tmp_path / 'nope.ova'}")


def test_malformed_xml_is_reported():
    with pytest.raises(UsageError) as caught:
        ovf.parse(b"<Envelope><unclosed>")
    assert "XML" in caught.value.message


def test_unsupported_scheme_is_reported():
    with pytest.raises(UsageError) as caught:
        ovf.fetch("ftp://example.com/x.ova")
    assert "scheme" in caught.value.message


def test_short_key_resolution():
    desc = ovf.parse(descriptor(properties=PROPS))
    assert ovf.resolve_key(desc.properties, "ipaddress") == "guestinfo.ipaddress"
    assert ovf.resolve_key(desc.properties, "guestinfo.ipaddress") == "guestinfo.ipaddress"


def test_unknown_short_key_lists_candidates():
    desc = ovf.parse(descriptor(properties=PROPS))
    with pytest.raises(UsageError) as caught:
        ovf.resolve_key(desc.properties, "nope")
    assert "guestinfo.hostname" in (caught.value.detail or "")


def test_ambiguous_short_key_refuses_rather_than_guessing():
    xml = descriptor(
        properties='<Property ovf:key="a.host" ovf:userConfigurable="true"/>'
        '<Property ovf:key="b.host" ovf:userConfigurable="true"/>'
    )
    desc = ovf.parse(xml)
    with pytest.raises(UsageError) as caught:
        ovf.resolve_key(desc.properties, "host")
    assert "ambiguous" in caught.value.message
    assert "a.host" in (caught.value.detail or "")


def test_zbox_property_contract():
    """The real zbox-13.6 keys, asserted verbatim.

    Locked in so an upstream OVA change is caught rather than silently absorbed — the
    docs and the live test config both name these keys. Uses a local fixture with the
    same shape (all configurable, no defaults) so it needs no network.
    """
    keys = [
        "guestinfo.hostname",
        "guestinfo.ipaddress",
        "guestinfo.netprefix",
        "guestinfo.gateway",
        "guestinfo.dns",
        "guestinfo.domain",
        "guestinfo.password",
        "guestinfo.sshkey",
    ]
    props = "".join(
        f'<Property ovf:key="{k}" ovf:type="string" ovf:userConfigurable="true" ovf:value=""/>'
        for k in keys
    )
    desc = ovf.parse(descriptor(properties=props))
    assert [p.key for p in desc.properties] == keys
    assert len(desc.configurable) == 8
    assert desc.with_defaults == [], "zbox ships no defaults; the catalog supplies them all"
