"""Nothing in this repository may name an estate that is not a lab.

Two lab vCenters were once in 42 files, 223 commits and all eight release tags. They did
not arrive through carelessness: `env list`, `doctor` and `--all-envs find` print whatever
is registered in the operator's own configuration, three of the CLI captures run those
commands, and the website, the build book and the search index copy the captured text.
Nobody ever typed a hostname; a picture did.

So this is not a rule anybody can follow by being careful, and it is checked rather than
remembered. `tools/cli_shots.py` refuses to capture against a configuration holding an
estate outside the lab domains, which stops it at the source; this is the backstop that
covers everything else — prose, fixtures, hand-written examples, and any generated file
somebody rebuilds from a stale checkout.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# The nested, temporary labs this tool is validated against. Everything else is somebody's
# real infrastructure, whether or not it belongs to the person running the tests.
LAB_DOMAINS = (".zpod.io", ".zpod.lab", ".cloud.lab")

# Hosts that are references rather than infrastructure: documentation, package indexes,
# the sources this tool credits. Short and reviewed on purpose — adding to it is a
# deliberate act that shows up in a diff, which is the point.
REFERENCE_HOSTS = frozenset({
    # This project, and where it is published.
    "github.com", "raw.githubusercontent.com", "img.shields.io", "claude.ai",
    # The OVA catalog this tool's own templates are fetched from.
    "cloud.tsugliani.fr",
    # Packaging and language.
    "pypi.org", "files.pythonhosted.org", "python.org", "www.python.org",
    "docs.python.org", "astral.sh", "docs.astral.sh",
    # Documentation and the data sources the tool credits.
    "docs.vmware.com", "kb.vmware.com", "www.vmware.com", "vmware.com",
    "developer.broadcom.com", "techdocs.broadcom.com", "knowledge.broadcom.com",
    "hostupdate.vmware.com", "rich.readthedocs.io", "typer.tiangolo.com",
    "virten.net", "www.virten.net", "textual.textualize.io", "www.textualize.io",
    "nerdfonts.com", "www.nerdfonts.com", "cdnjs.cloudflare.com",
    # Standards, licences and specifications.
    "keepachangelog.com", "semver.org", "spdx.org", "opensource.org", "www.gnu.org",
    "schemas.dmtf.org", "www.dmtf.org", "www.w3.org", "creativecommons.org",
    # Fonts, which the artifact CSP admits and the site links.
    "fonts.googleapis.com", "fonts.gstatic.com",
    # Documentation placeholders that name no machine.
    "example.com", "example.org", "localhost",
})

# Suffixes that are invented for a doc or a fixture rather than resolvable anywhere:
# `vcsa.lab.local`, `esxi11.lab`, `filer.lab`. `.local` is mDNS and `.lab` is not a
# delegated TLD, so neither can be somebody's estate by accident.
# IANA keeps these for documentation and nothing else. `.local`, `.lab` and friends are
# absent deliberately: `HOST` only ever emits a name whose last label is in `TLD`, and none
# of them is, so entries for them would read as protection that never runs.
PLACEHOLDER_SUFFIX = (".example.com", ".example.net", ".example.org")

# Invented hosts that happen to use a real TLD. Named individually rather than given a
# suffix rule, because "a hostname under a real TLD that is fine" should always be an
# argument somebody had to write down.
PLACEHOLDER_HOSTS = frozenset({
    # A changelog example about two hosts answering to the same short name.
    "esxi11.a.io", "esxi11.b.io",
})

# Dotted identifiers that are not hosts at all: vAPI type names, guestinfo keys, the OVF
# namespace. They parse as FQDNs and resolve nowhere.
NAMESPACE_PREFIX = ("com.vmware.", "com.example.", "guestinfo.", "vim.", "vmodl.",
                    "org.dmtf.", "oasis.names.",
                    # pyVmomi property paths, which read as hosts: `vm.guest.net`.
                    "vm.guest.", "self.guest.", "row.guest.")

# Dotted quads that are versions rather than addresses. There is no rule that separates
# `4.23.6.5` from an address by looking at it — a driver version simply has the shape —
# so the two this repository legitimately prints are named here and everything else is
# refused.
VERSION_LIKE = frozenset({
    "2.0.0.31",    # an nvmxnet3 driver version, in the README's `host nics` example
    "4.23.6.5",    # an nmlx5_core driver version, in the host-info tests
})

# A host is a run of labels ending in a real TLD. Restricted to a list rather than "any
# letters", because `row.get`, `theme.muted` and `pilot.pause` are all valid hostnames to
# a naive regex and there are thousands of them in this repository.
# Deliberately short, and `info` and `at` are deliberately absent: `log.info` and
# `self.at` are valid hostnames to a regex and there are hundreds of them here.
TLD = (
    # `sh` is absent for the same reason: `zbox-init.sh` is a filename.
    "com|net|org|io|dev|ai|cloud|us|uk|eu|fr|de|nl|be|es|ch|pt|se|no|fi|dk|"
    "pl|ru|cn|jp|au|ca|nz|za|br|mx|kr"
)
HOST = re.compile(rf"\b(?:[a-z0-9](?:[a-z0-9-]{{0,61}}[a-z0-9])?\.){{1,6}}(?:{TLD})\b", re.I)

# A dotted quad that is not obviously a version. Only routable addresses are refused:
# RFC 1918 and loopback are what a nested lab is built out of, and a fixture is entitled
# to them.
IPV4 = re.compile(r"(?<![\w.])((?:\d{1,3}\.){3}\d{1,3})(?![\w.])")

# Files whose contents are not text this rule can read, or are not ours to police.
SKIP_SUFFIX = (".woff2", ".ttf", ".otf", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".lock")


def _tracked() -> list[Path]:
    listing = subprocess.run(
        ("git", "ls-files", "-z"), cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout
    return [ROOT / name for name in listing.split("\0")
            if name and not name.endswith(SKIP_SUFFIX) and name not in DETECTORS]


def _routable(address: str) -> bool:
    """Whether this quad is a public address rather than a private one or a version.

    `9.1.0.0` is a vCenter API version and `2.0.0.31` is a driver version; both parse as
    addresses and neither is one. Anything ending in `.0` whose middle octets are small is
    treated as a version — the cost of being wrong is a host nobody can route to going
    unreported, which is not the leak this exists for.
    """
    parts = [int(part) for part in address.split(".")]
    if any(part > 255 for part in parts):
        return False
    first, second = parts[0], parts[1]
    if first in (0, 10, 127) or first >= 224:
        return False
    if first == 172 and 16 <= second <= 31:
        return False
    if first == 192 and second == 168:
        return False
    if first == 169 and second == 254:
        return False
    return not (parts[3] == 0 and second <= 20 and parts[2] <= 20)


def _is_a_host(name: str) -> bool:
    """Whether this looks like a machine rather than an attribute access.

    Two rules, both learned from what a naive version reported. The first label must be
    more than one character, which drops the fragments a regex finds in generated HTML
    where a name is split across elements (`d.io`, `i.at`). And a real host here either
    has three labels or a hyphen in it — `vcsa.cloud.zpod.io`, or a provider naming a
    machine after its address — while `log.info`, `guest.net` and `handle.info` have
    neither. The cost of the rule is that a bare two-label estate like `acme.com` would
    pass; the benefit is a guard that reports something when it fires.
    """
    labels = name.split(".")
    if len(labels[0]) < 2:
        return False
    return len(labels) >= 3 or "-" in name


# What follows a match, so a name is judged whole. `cloud` is a real TLD, so `HOST` stops
# after `vcsa.b.cloud` in `vcsa.b.cloud.lab` — and reported one of the three allowed lab
# domains as an offender, because the part that makes it a lab is the part it cut off.
# `.match(text, pos)` anchors at `pos` on its own; an `\A` here would anchor at the
# start of the file and match nothing.
TRAILING = re.compile(r"(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+", re.I)


def _hosts(text: str) -> set[str]:
    found = set()
    for match in HOST.finditer(text):
        host = match.group(0).lower()
        more = TRAILING.match(text, match.end())
        if more:
            host += more.group(0).lower()
        host = host.rstrip(".")
        if host.endswith(LAB_DOMAINS) or host.endswith(PLACEHOLDER_SUFFIX):
            continue
        if host in REFERENCE_HOSTS or host in PLACEHOLDER_HOSTS:
            continue
        if host.startswith(NAMESPACE_PREFIX):
            continue
        if not _is_a_host(host):
            continue
        found.add(host)
    return found


@pytest.mark.unit
def test_no_estate_outside_the_lab_domains_is_named():
    """Every hostname in every tracked file is a lab, a placeholder, or a reference."""
    offenders: dict[str, set[str]] = {}
    for path in _tracked():
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except (OSError, UnicodeDecodeError):
            continue
        for host in _hosts(text):
            offenders.setdefault(host, set()).add(str(path.relative_to(ROOT)))

    assert not offenders, (
        "these hosts are not lab estates, documentation placeholders or reference links:\n"
        + "".join(f"  {host}  ({len(files)} files, e.g. {sorted(files)[0]})\n"
                  for host, files in sorted(offenders.items()))
        + "  Allowed: " + ", ".join("*" + domain for domain in LAB_DOMAINS)
        + "\n  A reference link belongs in REFERENCE_HOSTS above; an estate does not "
          "belong in this repository at all."
    )


@pytest.mark.unit
def test_no_routable_address_is_named():
    """A nested lab is built out of RFC 1918. A public address is somebody's machine."""
    offenders: dict[str, set[str]] = {}
    for path in _tracked():
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except (OSError, UnicodeDecodeError):
            continue
        for match in IPV4.finditer(text):
            if match.group(1) in VERSION_LIKE:
                continue
            if _routable(match.group(1)):
                offenders.setdefault(match.group(1), set()).add(
                    str(path.relative_to(ROOT)))

    assert not offenders, (
        "these look like routable addresses:\n"
        + "".join(f"  {address}  ({len(files)} files, e.g. {sorted(files)[0]})\n"
                  for address, files in sorted(offenders.items()))
        + "  Fixtures and examples use RFC 1918; a real address is somebody's machine."
    )


# Named objects from the two estates that were once in here — a portgroup, a folder, a
# content library. None of them is a hostname, so the sweep above cannot see them, and all
# of them name an estate. The sweep catches a *new* leak; this catches this one coming
# back, which is the failure a rename is most likely to produce.
FORBIDDEN = (
    "lab-a", "lab-b", "example", "example", "SDDC",
    "145-239-249-205", "178-32-195-181",
    "zpodfactory.io", "fromsync.net", "fluvpc", "fluvrack",
    "Segment-Lab", "zpods-lab", "Provider",
)

# This file holds the strings it looks for, and is the only one that has to. Every sweep
# below skips it: a detector that fails on its own denylist is a detector nobody can write.
# `tests/test_fixtures.py` was exempt here too and did not need to be — its own needles
# (`zbox`, `zpod`, `esxi1`) are ones these sweeps allow everywhere.
DETECTORS = ("tests/test_estates.py",)


@pytest.mark.unit
def test_the_estates_that_leaked_have_not_come_back():
    """The precise half: exact strings, no heuristic, no false positives."""
    offenders: dict[str, set[str]] = {}
    for path in _tracked():
        relative = str(path.relative_to(ROOT))
        try:
            text = path.read_text(encoding="utf-8", errors="ignore").lower()
        except (OSError, UnicodeDecodeError):
            continue
        for needle in FORBIDDEN:
            if needle in text:
                offenders.setdefault(needle, set()).add(relative)

    assert not offenders, (
        "these name an estate that is not a lab:\n"
        + "".join(f"  {needle}  ({len(files)} files, e.g. {sorted(files)[0]})\n"
                  for needle, files in sorted(offenders.items()))
    )


@pytest.mark.unit
def test_the_capture_tool_refuses_a_configuration_it_should_not_photograph():
    """The half of this that works before a picture exists.

    The guards above catch a leak that has already been committed. `cli_shots.py` is what
    stops one being taken: `env list` and `doctor` print every registered environment, so
    capturing against a personal configuration publishes all of it. Checked here because
    a refusal nobody has seen work is a refusal nobody knows is there.
    """
    import sys
    from types import SimpleNamespace as N

    sys.path.insert(0, str(ROOT / "tools"))
    import cli_shots

    assert cli_shots.LAB_DOMAINS == LAB_DOMAINS, (
        "the capture tool and this guard disagree about which estates are labs")

    lab = N(name="zcli-qa", host="vcsa.zcli-qa.zpod.io", user="administrator@zcli-qa.zpod.io")
    assert cli_shots.foreign_identities([lab]) == []

    # A host that is not a lab, which is how the leak that prompted all this arrived.
    provider = N(name="p", host="vcsa.provider.example.net", user="admin")
    assert cli_shots.foreign_identities([provider]) == ["vcsa.provider.example.net"]

    # And the other half of the row: `env list` prints the account beside the host, so an
    # estate can be named by the login while every host is a lab.
    borrowed = N(name="b", host="vcsa.cloud.zpod.io", user="administrator@provider.example.net")
    assert cli_shots.foreign_identities([borrowed]) == [
        "administrator@provider.example.net"]

    # A bare local account names no domain and must not be mistaken for one.
    assert cli_shots.foreign_identities([N(name="l", host="vcsa.a.zpod.lab", user="root")]) == []
