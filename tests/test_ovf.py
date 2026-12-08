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


def test_an_exported_disk_carries_the_capacity_it_actually_has():
    """The bug this function exists for: every OVA this tool exported was unimportable.

    `CreateDescriptor` writes the file list it is handed straight into the descriptor, so
    `OvfFile(capacity=0)` — which is what the exporter passed — produced
    `<Disk ovf:capacity="0" …>`. vCenter then rejects its own output on the way back in:
    *Line 9: Invalid value '0' for attribute 'capacity' on element 'Disk'*. Exporting
    worked, the file was complete and the manifest checksummed; the one number that makes
    it a template was zero, and nothing said so until somebody synced one back.
    """
    from types import SimpleNamespace

    from pyVmomi import vim

    from zcli_vsphere.vapps import _disk_capacities

    def disk(bytes_=None, kb=None):
        made = vim.vm.device.VirtualDisk()
        if bytes_ is not None:
            made.capacityInBytes = bytes_
        if kb is not None:
            made.capacityInKB = kb
        return made

    vm = SimpleNamespace(
        _moId="vm-320",
        config=SimpleNamespace(hardware=SimpleNamespace(
            # A NIC in the middle, because a device list is not a list of disks and the
            # lease's order is the order of the *disks* in it.
            device=[disk(53687091200), vim.vm.device.VirtualEthernetCard(),
                    disk(kb=1024)])))
    urls = [SimpleNamespace(key="/vm-320/ParaVirtualSCSIController0:0", disk=True),
            SimpleNamespace(key="/vm-320/ParaVirtualSCSIController0:1", disk=True)]

    assert _disk_capacities(vm, urls) == [53687091200, 1024 * 1024], (
        "capacityInBytes where a build has it, capacityInKB where it does not"
    )


def test_a_vapp_export_gives_each_member_its_own_disk_capacities():
    """Matched by the moref in the lease's own key rather than by position across the whole
    list: a vApp leases the disks of several VMs at once, and position alone hands one
    member's capacity to another member's disk."""
    from types import SimpleNamespace

    from pyVmomi import vim

    from zcli_vsphere.vapps import _disk_capacities

    def member(moref, *sizes):
        devices = []
        for size in sizes:
            made = vim.vm.device.VirtualDisk()
            made.capacityInBytes = size
            devices.append(made)
        return SimpleNamespace(
            _moId=moref,
            config=SimpleNamespace(hardware=SimpleNamespace(device=devices)))

    vapp = SimpleNamespace(vm=[member("vm-1", 10, 20), member("vm-2", 30)])
    # The shape a real vApp lease uses, which is **not** the shape a VM's does: the
    # resource group comes first and the member's moref second.
    #
    #     /vm-320/ParaVirtualSCSIController0:0                  a VM
    #     /resgroup-v368/vm-370/VirtualLsiLogicController0:0    a member of a vApp
    #
    # Read as though it were the first shape, every member resolved to `resgroup-v368`,
    # matched nothing, and fell back to the first member's disks — so the second disk,
    # which that member does not have, was exported as `capacity="0"`. Found by the live
    # test on its first run, against a two-member vApp built with different disk sizes.
    urls = [SimpleNamespace(key="/resgroup-v9/vm-1/SCSIController0:0", disk=True),
            SimpleNamespace(key="/resgroup-v9/vm-1/SCSIController0:1", disk=True),
            SimpleNamespace(key="/resgroup-v9/vm-2/SCSIController0:0", disk=True)]

    assert _disk_capacities(vapp, urls) == [10, 20, 30]

    # And the single-VM shape still reads, because both are matched the same way: look for
    # a member's moref among the segments, last one first.
    plain = [SimpleNamespace(key="/vm-2/SCSIController0:0", disk=True)]
    assert _disk_capacities(vapp, plain) == [30]

    # And interleaved, which is what a lease may actually hand back.
    shuffled = [urls[0], urls[2], urls[1]]
    assert _disk_capacities(vapp, shuffled) == [10, 30, 20]


def test_an_export_carries_the_cd_rom_image_it_was_holding(tmp_path, monkeypatch):
    """A CD-ROM with an ISO attached is a file the lease offers, and skipping it does not
    leave the drive empty.

    `CreateDescriptor` writes `<rasd:ResourceSubType>vmware.cdrom.iso</rasd:ResourceSubType>`
    with no `HostResource` beside it, and vCenter resolves that on import to the *source's*
    backing path: *the import lease failed · File
    ds:///vmfs/volumes/b2032d35-d9b81c65/_deviceImage-0.iso was not found*. Fetched and
    declared, the same drive comes back as `ovf:/file/file1` against a file inside the
    archive.

    A capacity belongs to a disk and to nothing else — an ISO's `OvfFile` carries its size
    and its device, and passing a capacity for one is what the OVF schema calls a Disk.
    """
    from types import SimpleNamespace

    from pyVmomi import vim

    from zcli_vsphere import vapps

    lease = SimpleNamespace(
        info=SimpleNamespace(
            totalDiskCapacityInKB=50 * 1024 * 1024,
            deviceUrl=[
                SimpleNamespace(disk=True, key="/vm-326/ParaVirtualSCSIController0:0",
                                targetId="disk-0.vmdk", fileSize=None,
                                url="https://esxi12/nfc/52ff/disk-0.vmdk"),
                # As vCenter offers it: no targetId, a size, and a name of its own choosing.
                SimpleNamespace(disk=False, key="/vm-326/VirtualIDEController0:0",
                                targetId=None, fileSize=921600,
                                url="https://esxi12/nfc/52ff/disk-1.iso"),
            ]),
        HttpNfcLeaseComplete=lambda: None,
        HttpNfcLeaseProgress=lambda _pct: None,
    )
    disk_device = vim.vm.device.VirtualDisk()
    disk_device.capacityInBytes = 53687091200
    entity = SimpleNamespace(
        _moId="vm-326",
        name="zbox-export-test",
        runtime=SimpleNamespace(powerState="poweredOff"),
        config=SimpleNamespace(hardware=SimpleNamespace(device=[disk_device])),
        ExportVm=lambda: lease,
    )

    handed: dict = {}

    def create_descriptor(obj, cdp):
        handed["files"] = list(cdp.ovfFiles)
        return SimpleNamespace(error=None, ovfDescriptor="<Envelope/>")

    session = SimpleNamespace(content=SimpleNamespace(
        ovfManager=SimpleNamespace(CreateDescriptor=create_descriptor)))

    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)
    monkeypatch.setattr(vapps, "_fetch",
                        lambda *_a, **_kw: (1051417600 if "vmdk" in _a[2] else 921600, "x"))

    result = vapps.export(session, entity, tmp_path / "zbox-export-test.ova")

    names = [f.path for f in handed["files"]]
    assert names == ["zbox-export-test-disk-0.vmdk", "zbox-export-test-file1.iso"], (
        "both files are declared, in the order the lease offered them")
    disk_file, iso_file = handed["files"]
    assert disk_file.capacity == 53687091200 and disk_file.populatedSize == 1051417600
    assert iso_file.capacity is None and iso_file.populatedSize is None, (
        "an ISO is not a disk, and a capacity on it is what makes vCenter call it one")
    assert iso_file.size == 921600

    # And it is in the archive and in the manifest, or the descriptor points at nothing.
    written = [entry["name"] for entry in result["files"]]
    assert "zbox-export-test-file1.iso" in written
    assert written[0].endswith(".ovf") and written[-1].endswith(".mf")


def test_an_export_can_leave_a_mounted_image_behind(tmp_path, monkeypatch):
    """`--no-images`, which is ovftool's `--noImageFiles` and govc's `-i=false`.

    The reason it is more than "do not download that one": a drive whose image is missing
    from the archive is exactly what the descriptor calls `vmware.cdrom.iso` with nothing
    to point at, and vCenter resolves *that* on import to the source's own datastore path
    — the `_deviceImage-0.iso was not found` this whole story started with. So the drive is
    emptied in the descriptor as well, and the OVA comes out the shape an appliance one is.

    An NVRAM file is not an image and stays: it is what an EFI VM boots with, and naming it
    without carrying it is the same broken archive in the other direction.
    """
    from types import SimpleNamespace

    from pyVmomi import vim

    from zcli_vsphere import vapps

    lease = SimpleNamespace(
        info=SimpleNamespace(
            totalDiskCapacityInKB=50 * 1024 * 1024,
            deviceUrl=[
                SimpleNamespace(disk=True, key="/vm-1/SCSIController0:0",
                                targetId="disk-0.vmdk", fileSize=None,
                                url="https://esxi/nfc/x/disk-0.vmdk"),
                SimpleNamespace(disk=False, key="/vm-1/VirtualIDEController0:0",
                                targetId=None, fileSize=921600,
                                url="https://esxi/nfc/x/disk-1.iso"),
                SimpleNamespace(disk=False, key="/vm-1/nvram", targetId=None,
                                fileSize=8684, url="https://esxi/nfc/x/disk-2.nvram"),
                # A kind this code has never seen. Carried, because the skip is a list of
                # two image suffixes and everything else is part of the machine — the
                # failure to avoid is dropping a file because it was not recognised.
                SimpleNamespace(disk=False, key="/vm-1/whatever", targetId=None,
                                fileSize=17, url="https://esxi/nfc/x/disk-3.tpmdata"),
            ]),
        HttpNfcLeaseComplete=lambda: None,
        HttpNfcLeaseProgress=lambda _pct: None,
    )
    disk_device = vim.vm.device.VirtualDisk()
    disk_device.capacityInBytes = 53687091200
    entity = SimpleNamespace(
        _moId="vm-1", name="appliance",
        runtime=SimpleNamespace(powerState="poweredOff"),
        config=SimpleNamespace(hardware=SimpleNamespace(device=[disk_device])),
        ExportVm=lambda: lease,
    )

    # A descriptor of the shape `CreateDescriptor` returns for a VM with an ISO in the
    # drive — the two words this option rewrites are in it.
    descriptor = ("<Envelope><Item><rasd:ResourceSubType>vmware.cdrom.iso"
                  "</rasd:ResourceSubType></Item></Envelope>")
    handed: dict = {}

    def create_descriptor(obj, cdp):
        handed["files"] = list(cdp.ovfFiles)
        return SimpleNamespace(error=None, ovfDescriptor=descriptor)

    session = SimpleNamespace(content=SimpleNamespace(
        ovfManager=SimpleNamespace(CreateDescriptor=create_descriptor)))
    monkeypatch.setattr(vapps, "_await_lease", lambda *_a, **_kw: None)
    monkeypatch.setattr(vapps, "_fetch", lambda *_a, **_kw: (1024, "x"))

    result = vapps.export(session, entity, tmp_path / "appliance.ova", images=False)

    assert [f.path for f in handed["files"]] == ["appliance-disk-0.vmdk",
                                                 "appliance-file2.nvram",
                                                 "appliance-file3.tpmdata"], (
        "the ISO is left out; the NVRAM — which is what a UEFI machine boots with, its "
        "boot entries and its secure-boot keys — and anything else are not")
    assert result["images_left_out"] == 1

    import tarfile

    with tarfile.open(tmp_path / "appliance.ova") as tar:
        members = tar.getnames()
        written = tar.extractfile("appliance.ovf").read().decode()
    assert not any(name.endswith(".iso") for name in members), members
    assert "vmware.cdrom.remotepassthrough" in written and "cdrom.iso" not in written, (
        "a drive still declared as holding an ISO sends the import looking for the "
        "source's own copy of it")


def test_an_export_names_its_networks_by_name_not_by_moref():
    """Found on vCenter 8.0.3, which writes a distributed portgroup into the descriptor as
    `dvportgroup-21`: the OVA `vm export` made there could not be synced or deployed without
    `--network "dvportgroup-21=…"`, because nothing on any vCenter is called that. 9.1 writes
    the name. The export now does, from either.
    """
    from types import SimpleNamespace

    from zcli_vsphere import vapps

    # The four places the moref appears in a real 8.0.3 descriptor, verbatim.
    descriptor = (
        '<NetworkSection><Network ovf:name="dvportgroup-21">'
        "<Description>The dvportgroup-21 network</Description></Network>"
        '<Network ovf:name="dvportgroup-2"/></NetworkSection>'
        "<rasd:Connection>dvportgroup-21</rasd:Connection>"
        "<rasd:Description>VmxNet3 ethernet adapter on &quot;dvportgroup-21&quot;"
        "</rasd:Description>"
    )
    entity = SimpleNamespace(network=[
        SimpleNamespace(_moId="dvportgroup-21", name='Lab & "Mgmt"'),
        # Same name on two switches: left as the moref rather than declared twice.
        SimpleNamespace(_moId="dvportgroup-2", name="VM Network"),
        SimpleNamespace(_moId="dvportgroup-9", name="VM Network"),
    ])
    named = vapps._network_names(descriptor, entity)

    assert "dvportgroup-21" not in named, named
    assert '<Network ovf:name="Lab &amp; &quot;Mgmt&quot;">' in named, (
        "escaped for the attribute it lands in")
    assert "<rasd:Connection>Lab &amp; &quot;Mgmt&quot;</rasd:Connection>" in named
    assert '<Network ovf:name="dvportgroup-2"/>' in named, (
        "a name two portgroups share would make one network out of two")
    # A standard portgroup is already written by name, and an entity with no networks at
    # all — the unit fakes elsewhere — passes through untouched.
    assert vapps._network_names(descriptor, SimpleNamespace()) == descriptor


def test_import_spec_prints_the_placement_skeleton_govc_style(tmp_path, monkeypatch):
    """`vm import-spec <ova>` reads the OVA and prints a JSON skeleton — the entity name,
    the disk provisioning, a slot per declared network, and every configurable property
    with its default — the shape govc's `import.spec` prints and `vm import --spec` reads
    back. It touches no vCenter, so it runs against a path with nothing registered."""
    import json

    from tests.clirun import OK, invoke

    ova = make_ova(tmp_path / "appliance.ova", descriptor(properties=PROPS))

    result, output = invoke(monkeypatch, ["vm", "import-spec", str(ova)])
    assert result.exit_code == OK, output

    spec = json.loads(output[output.index("{"):output.rindex("}") + 1])
    assert spec["Name"] == "test-vm"
    assert spec["DiskProvisioning"] == "thin"
    assert spec["NetworkMapping"] == [{"Name": "VM Network", "Network": ""}]
    keys = {p["Key"] for p in spec["PropertyMapping"]}
    # The configurable ones, with the internal non-configurable property left out.
    assert "guestinfo.hostname" in keys and "internal.locked" not in keys
    by_key = {p["Key"]: p["Value"] for p in spec["PropertyMapping"]}
    assert by_key["guestinfo.netprefix"] == "24", "a default is carried into the spec"
    assert by_key["guestinfo.ipaddress"] == "", "an empty default stays empty to be filled"

