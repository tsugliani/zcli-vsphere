"""Reading an OVA's descriptor without downloading the OVA.

This is the ``govc import.spec`` equivalent, and it needs no SDK: govc parses the OVF XML
itself, and so do we. An OVA is a tar whose **first** member must be the ``.ovf``
descriptor, so a ranged GET of the first couple of megabytes is enough to learn every
property, network and disk — validated against a real 0.94 GB appliance where the
descriptor was 12.6 KB.

The fallback matters as much as the fast path: a server without range support, or an OVA
that puts the descriptor later, must still work rather than fail.
"""

from __future__ import annotations

import io
import re
import tarfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx

from .config import OvfProperty
from .errors import UsageError
from .log import mod

log = mod("ovf")

OVF_NS = "http://schemas.dmtf.org/ovf/envelope/1"

# 2 MB covers every descriptor seen in practice; a bigger window just wastes transfer.
PROBE_BYTES = 2 * 1024 * 1024
TIMEOUT = httpx.Timeout(30.0, read=60.0)

# capacityAllocationUnits is an arithmetic expression, e.g. "byte * 2^30".
_UNITS = {"byte": 1, "byte * 2^10": 1024, "byte * 2^20": 1024**2, "byte * 2^30": 1024**3}


def _q(tag: str) -> str:
    return f"{{{OVF_NS}}}{tag}"


def _attr(element, name: str, default=None):
    """OVF attributes are namespaced; a few OVAs also emit them bare."""
    return element.get(_q(name), element.get(name, default))


@dataclass
class Descriptor:
    """What an OVA declares about itself."""

    name: str = ""
    product: str | None = None
    vendor: str | None = None
    version: str | None = None
    info: str | None = None
    os_description: str | None = None
    cpus: int | None = None
    memory_mb: int | None = None
    disks: list[tuple[str, float]] = field(default_factory=list)  # (id, GB)
    networks: list[str] = field(default_factory=list)
    properties: list[OvfProperty] = field(default_factory=list)
    deployment_options: list[str] = field(default_factory=list)
    single_vm: bool = True
    size: int | None = None
    ranged: bool = False

    @property
    def disk_gb(self) -> float:
        return round(sum(gb for _, gb in self.disks), 1)

    @property
    def configurable(self) -> list[OvfProperty]:
        return [p for p in self.properties if p.user_configurable]

    @property
    def with_defaults(self) -> list[OvfProperty]:
        return [p for p in self.configurable if p.ova_default]


def parse(xml: bytes) -> Descriptor:
    """Parse a descriptor. Pure function, so the awkward shapes are unit-testable."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise UsageError("the OVF descriptor is not valid XML", detail=str(exc)) from exc

    out = Descriptor()

    # A VirtualSystemCollection imports as a vApp and cannot be marked as a template.
    # Detected here, before any transfer, so sync can say so instead of failing late.
    collection = root.find(f".//{_q('VirtualSystemCollection')}")
    system = root.find(f".//{_q('VirtualSystem')}")
    out.single_vm = collection is None
    if system is not None:
        out.name = _attr(system, "id", "") or ""
    elif collection is not None:
        out.name = _attr(collection, "id", "") or ""

    for section in root.iter(_q("ProductSection")):
        out.product = out.product or _text(section, "Product")
        out.vendor = out.vendor or _text(section, "Vendor")
        out.version = out.version or _text(section, "FullVersion") or _text(section, "Version")
        out.info = out.info or _text(section, "Info")
        for element in section.findall(_q("Property")):
            out.properties.append(_property(element))

    for section in root.iter(_q("OperatingSystemSection")):
        out.os_description = out.os_description or _text(section, "Description")

    for element in root.iter(_q("Network")):
        name = _attr(element, "name")
        if name and name not in out.networks:
            out.networks.append(name)

    for element in root.iter(_q("Disk")):
        disk_id = _attr(element, "diskId", "disk")
        capacity = _attr(element, "capacity")
        units = _attr(element, "capacityAllocationUnits", "byte")
        if capacity:
            multiplier = _UNITS.get(str(units).strip(), 1)
            out.disks.append((disk_id, round(int(capacity) * multiplier / 1024**3, 1)))

    for element in root.iter(_q("Configuration")):
        label = _attr(element, "id")
        if label:
            out.deployment_options.append(label)

    # CPU and memory live in generic RASD items keyed by ResourceType (3 = CPU, 4 = RAM).
    # Matched on the local tag name because the CIM namespace URI varies between OVAs.
    for item in root.iter():
        if item.tag.rsplit("}", 1)[-1] != "Item":
            continue
        kind = _child_text(item, "ResourceType")
        quantity = _child_text(item, "VirtualQuantity")
        if not (kind and quantity):
            continue
        if kind == "3":
            out.cpus = int(quantity)
        elif kind == "4":
            out.memory_mb = int(quantity)

    return out


def _text(parent, tag: str) -> str | None:
    element = parent.find(_q(tag))
    return element.text.strip() if element is not None and element.text else None


def _child_text(parent, local: str) -> str | None:
    for child in parent:
        if child.tag.rsplit("}", 1)[-1] == local and child.text:
            return child.text.strip()
    return None


# `ValueMap{"thin","thick","eagerZeroedThick"}` — the OVF spec's way of saying "one of
# these". Everything else a qualifier can carry (MinLen, MaxValue) constrains a value the
# operator types; this one replaces typing with choosing, which is the difference between
# a text box and a list.
VALUE_MAP = re.compile(r'ValueMap\s*\{(.+?)\}', re.S)


def _choices(element) -> list[str]:
    """The values an enumerated property allows, or nothing if it is not one."""
    match = VALUE_MAP.search(_attr(element, "qualifiers", "") or "")
    if not match:
        return []
    return [part.strip().strip('"\'') for part in match.group(1).split(",") if part.strip()]


def _property(element) -> OvfProperty:
    key = _attr(element, "key", "") or ""
    default = _attr(element, "value")
    configurable = str(_attr(element, "userConfigurable", "false")).lower() == "true"
    label = _text(element, "Label") or ""
    description = _text(element, "Description") or ""
    return OvfProperty(
        key=key,
        type=_attr(element, "type", "string") or "string",
        choices=_choices(element),
        label=label,
        description=description,
        user_configurable=configurable,
        # An empty string is not a default; it is the absence of one. This distinction is
        # what makes the catalog the only source of values for appliances like zbox.
        ova_default=default or None,
    )


def fetch(url: str, *, client: httpx.Client | None = None) -> Descriptor:
    """Read a descriptor from an http(s) URL or a local file."""
    parsed = urlparse(url)
    if parsed.scheme in ("", "file"):
        return _from_file(Path(unquote(parsed.path or url)))
    if parsed.scheme not in ("http", "https"):
        raise UsageError(f"unsupported URL scheme: {parsed.scheme}", hint="use http, https or file")

    own_client = client is None
    client = client or httpx.Client(follow_redirects=True, timeout=TIMEOUT, verify=False)
    try:
        return _from_http(url, client)
    finally:
        if own_client:
            client.close()


def _from_file(path: Path) -> Descriptor:
    if not path.exists():
        raise UsageError(f"no such file: {path}")
    with tarfile.open(path, "r") as tar:
        member = _first_ovf(tar)
        handle = tar.extractfile(member)
        descriptor = parse(handle.read())
    descriptor.size = path.stat().st_size
    log.info(f"parsed {path.name} · {len(descriptor.properties)} properties (local)")
    return descriptor


def _first_ovf(tar: tarfile.TarFile) -> tarfile.TarInfo:
    for member in tar.getmembers():
        if member.name.lower().endswith(".ovf"):
            return member
    raise UsageError("this archive contains no .ovf descriptor", detail="not an OVA?")


def _from_http(url: str, client: httpx.Client) -> Descriptor:
    head = client.head(url)
    if head.status_code >= 400:
        raise UsageError(
            f"cannot read {url}", detail=f"HTTP {head.status_code} {head.reason_phrase}"
        )
    size = int(head.headers.get("content-length") or 0) or None
    ranged = head.headers.get("accept-ranges", "").lower() == "bytes"

    if ranged:
        response = client.get(url, headers={"Range": f"bytes=0-{PROBE_BYTES - 1}"})
        if response.status_code in (200, 206) and response.content:
            descriptor = _from_stream(io.BytesIO(response.content), tolerate_truncation=True)
            if descriptor is not None:
                descriptor.size, descriptor.ranged = size, True
                log.info(f"parsed descriptor from a {len(response.content)} byte range")
                return descriptor
        log.warning("ranged read did not yield a descriptor — falling back to streaming")

    # No range support, or the descriptor is not in the first window: stream until the
    # descriptor is found and stop early rather than pulling the whole OVA.
    with client.stream("GET", url) as response:
        response.raise_for_status()
        descriptor = _from_stream(response.iter_bytes(), tolerate_truncation=False)
    if descriptor is None:
        raise UsageError("no .ovf descriptor found in the archive", detail=url)
    descriptor.size = size
    return descriptor


def _from_stream(source, *, tolerate_truncation: bool) -> Descriptor | None:
    """Pull the first ``.ovf`` member out of a tar stream.

    ``r|`` is the streaming mode: members are read in order and seeking backwards is not
    required, which is what lets a partial download work at all.
    """
    stream = source if hasattr(source, "read") else _reader(source)
    try:
        with tarfile.open(fileobj=stream, mode="r|") as tar:
            for member in tar:
                if not member.name.lower().endswith(".ovf"):
                    continue
                handle = tar.extractfile(member)
                if handle is None:
                    continue
                return parse(handle.read())
    except tarfile.TarError:
        # Hitting the end of a 2 MB window mid-archive is expected, not an error.
        if not tolerate_truncation:
            raise
    return None


def _reader(chunks):
    """Adapt an iterator of bytes to a minimal read()-able file object."""

    class _Stream(io.RawIOBase):
        def __init__(self):
            self._buffer = b""
            self._chunks = iter(chunks)

        def readable(self) -> bool:
            return True

        def readinto(self, target) -> int:
            while len(self._buffer) < len(target):
                try:
                    self._buffer += next(self._chunks)
                except StopIteration:
                    break
            take = min(len(target), len(self._buffer))
            target[:take] = self._buffer[:take]
            self._buffer = self._buffer[take:]
            return take

    return io.BufferedReader(_Stream())


def resolve_key(properties: list[OvfProperty], given: str) -> str:
    """Accept a unique suffix in place of a full property key.

    Appliance OVAs prefix everything (``guestinfo.ipaddress``), and typing the prefix on
    every ``--props`` is friction for no information. An ambiguous suffix is an error
    listing the candidates — never a guess.
    """
    keys = [p.key for p in properties]
    if given in keys:
        return given

    matches = [k for k in keys if k == given or k.rsplit(".", 1)[-1] == given]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise UsageError(
            f"no property named {given}",
            detail="available: " + ", ".join(keys) if keys else None,
        )
    raise UsageError(
        f"{given} is ambiguous",
        detail="matches: " + ", ".join(matches),
        hint="use the full property key",
    )


def merge_into(template, descriptor) -> tuple[list[str], list[str]]:
    """Merge a freshly-read descriptor into a catalog entry, keeping chosen values.

    Returns ``(appeared, vanished)`` so a refresh can report what changed upstream instead
    of silently absorbing it — a property that quietly disappeared is a deploy that quietly
    stops setting something.

    Lives here rather than in either front end because both the CLI and the TUI re-read
    descriptors, and the rule about preserving answers is the part worth having once.
    """
    chosen = {p.key: p.value for p in template.properties if p.value is not None}
    old_keys = {p.key for p in template.properties}
    new_keys = {p.key for p in descriptor.properties}

    template.size = descriptor.size
    template.product = descriptor.product
    template.vendor = descriptor.vendor
    template.version = descriptor.version
    template.disk_gb = descriptor.disk_gb
    template.networks = list(descriptor.networks)
    template.single_vm = descriptor.single_vm
    template.properties = [
        p.model_copy(update={"value": chosen.get(p.key)}) for p in descriptor.properties
    ]

    return sorted(new_keys - old_keys), sorted(old_keys - new_keys)
