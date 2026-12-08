"""What newer builds exist for a vCenter or an ESXi host, *within its own release line*.

Purely informational: this module reports, it never upgrades and never offers to. The
whole value is in what it refuses to say. A 7.0 U3 host does not want to be told that
ESXi 9.0 exists — that is a migration project, not an update — and a 9.0 vCenter does not
want to hear about 9.1. So a build is only ever compared with builds carrying the same
``minorRelease``, which is the release line the running version is already on.

The data comes from Virten's community release feeds, which are the only machine-readable
list of VMware build numbers there is. Two rules, taken from `index`, apply to it:

* **Nothing is fetched behind your back.** The feed is read from a file on disk. Fetching
  is something you ask for — ``lifecycle --refresh`` on the CLI, ``r`` in the release
  pane — and the age of what is on disk is always shown next to what it claims. The pane
  used to fetch as it opened when the cache was empty, which is a defensible reading of
  "you asked" and not what this paragraph says.
* **A missing feed is not an error.** With no cache, every surface says the data has not
  been fetched rather than quietly reporting that everything is up to date. Those two
  states look identical if you only ever draw the arrow, and they mean opposite things.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

from .log import mod

log = mod("lifecycle")

# The V2 feeds, which are keyed by build number. That shape is the one this module wants:
# the two questions asked here are "what is build 24022515?" and "what is the highest
# build on its line?", and the first is a dict lookup rather than a scan of 400 entries.
# Where ESXi builds are documented when nothing better can be worked out. The table every
# vSphere operator already keeps a tab on — and the URL is checked, because the first one
# written here was invented from memory and 404'd.
ESXI_BUILD_HISTORY = "https://www.virten.net/vmware/esxi-release-build-number-history/"

# Broadcom's own release notes for an ESXi build. The ESXi feed carries no link — 393
# releases and not one `releaseNotes` — but the pages exist and their addresses follow the
# vCenter feed's own published pattern, which is how these two were arrived at rather than
# guessed: every URL shape here was fetched and returned 200, and a bogus slug returns a
# real 404 rather than a soft one, so the pattern is verifiable rather than hopeful.
#
# 7.0 and 8.0 sit under the vSphere docs, keyed by update letter. 9.0 moved into the VCF
# documentation, keyed by the full version — the same move the vCenter feed's own 9.0
# links made, which is the evidence that this is Broadcom's structure and not a
# coincidence.
ESXI_NOTES_VSPHERE = ("https://techdocs.broadcom.com/us/en/vmware-cis/vsphere/vsphere/"
                      "{major}-{minor}/release-notes/esxi-update-and-patch-release-notes/"
                      "vsphere-esxi-{major}{minor}u{update}-release-notes.html")

# Under VCF there are three shapes, not one, and the single 9.0 pattern this used to have
# sent every 9.1 host to a 404 (VCF 9.1, December 2026). Each was fetched and returned 200:
# 9.0.1, 9.0.2, 9.1.1 and 9.1.2 for the updates; 9.0.0.0100, 9.1.0.0100, 9.1.0.0200 and
# 9.1.1.0100 for the patches.
#
# - A 9.0 update is a page in that update's notes, named for the three-part version with a
#   `-0000` tail — except that 9.0.1's folder alone carries a fourth `-0`. Broadcom's
#   naming, not a pattern: it is written down below rather than derived.
# - A 9.1 update names both the folder and the page for the four-part version.
# - A patch (9.1.1.0100) has a page of its own under its update's patch releases, the same
#   in 9.0 and 9.1. It used to map to its update's page, which is right for 8.0's security
#   builds and wrong here: 9.x documents each patch separately.
#
# A `.0` GA — 9.0.0, 9.1.0 — has no ESX page at all, so it falls back like anything else
# unknown. Broadcom's context-help resolver (`/bin/gethidpage`) would hide all of this,
# but it answers 200 for a version that does not exist, which makes it unverifiable.
_ESXI_NOTES_VCF = ("https://techdocs.broadcom.com/us/en/vmware-cis/vcf/vcf-9-0-and-later/"
                   "{major}-{minor}/release-notes/")
ESXI_NOTES_VCF_90 = (_ESXI_NOTES_VCF + "vmware-cloud-foundation-{folder}-release-notes/"
                     "esx-{version}-0000.html")
ESXI_NOTES_VCF = (_ESXI_NOTES_VCF + "vmware-cloud-foundation-{version}-0-release-notes/"
                  "esx-{version}-0-release-notes.html")
ESXI_NOTES_VCF_PATCH = (_ESXI_NOTES_VCF + "patch-releases-{version}-x/vsphere/esx/"
                        "esx-{version}-{patch}-release-notes.html")
ESXI_NOTES_VCF_90_FOLDER = {"9-0-1": "9-0-1-0"}

# The public depot `esxcli software profile update` pulls from.
ESXI_DEPOT = "https://hostupdate.vmware.com/software/VUM/PRODUCTION/main/vmw-depot-index.xml"

FEEDS = {
    "vcenter": "https://www.virten.net/repo/vcenterReleasesV2.json",
    "esxi": "https://www.virten.net/repo/esxiReleasesV2.json",
}

# Both feeds are `{"data": {"<product>Releases": ...}}`, but what sits under that key is
# *not* the same shape: ESXi is a flat build → release map, while vCenter is split by
# installer OS first. Handled explicitly, because guessing between the two silently
# produced an empty feed for vCenter and an arrow that never appeared.
ROOT = {"vcenter": "vcenterReleases", "esxi": "esxiReleases"}

# Windows vCenter ended at 6.7 — everything from 7.0 on is the appliance — so `linux` is
# the branch that matters, and the other is read only for an estate old enough to need it.
DEFAULT_OS = "linux"

# How old the file may be before a surface calls it stale. It is never discarded: a
# four-day-old answer about a release from last month is still the right answer, and the
# age is displayed beside it. This is only where "stale" starts.
TTL = 24 * 3600


@dataclass(frozen=True)
class Release:
    """One published build."""

    build: int
    line: str  # `minorRelease` in the feed: 8.0, 9.0, 7.0ARM …
    name: str
    version: str
    date: str
    notes: str = ""
    # ESXi only, and the reason the two products need different fields rather than a
    # common subset: the ESXi feed carries no release-notes link at all, and what it
    # carries instead is what an operator actually types — the image profile goes into
    # `esxcli software profile update`, the patch identifier into a baseline.
    profile: str = ""
    patch: str = ""
    # Every field the feed carried for this build, verbatim. The named fields above are
    # what this tool reasons about; this is what it can *show*, so a field virten adds
    # tomorrow appears in the release pane without a release of this tool. A tuple of
    # pairs rather than a dict because the rest of this class is frozen and hashable, and
    # one mutable field would quietly take that away.
    fields: tuple[tuple[str, str], ...] = ()

    def __str__(self) -> str:
        return f"{self.name} (build {self.build})"

    @property
    def update(self) -> int:
        """Which update train this release belongs to: `8.0 Update 3` → 3, `8.0f` → 0.

        Build numbers rise with time, not with version, and a patch to an *older* update
        train ships after a newer one all the time: ESXi 8.0 U2e (24789317) is a higher
        build than 8.0 U3c (24414501) and going from U3c to U2e is a downgrade. So the
        train has to be part of the ordering, and the feed states it — `releaseLevel` on
        ESXi, the name on vCenter, the third component of the version otherwise.
        """
        level = dict(self.fields).get("releaseLevel", "")
        for text, pattern in ((level, r"Update\s+(\d+)"),
                              (self.name, r"(?:Update\s+|U)(\d+)")):
            found = re.search(pattern, text or "")
            if found:
                return int(found.group(1))
        if level:
            # The feed named the level and did not say "Update": this is the base train.
            return 0
        return update_of(self.version)

    @property
    def notes_url(self) -> str:
        """Where to read about this build.

        vCenter's feed carries the link. ESXi's carries none, so the address is worked out
        from Broadcom's own structure — see `esxi_notes` — and when even that does not
        apply, the build-number history virten publishes, which is the page an operator
        has open anyway. Which of the three it is comes back from `notes_source`, because
        a link that turns out to be about the product rather than the build should have
        said so before it was clicked.
        """
        return self.notes or esxi_notes(self.name) or ESXI_BUILD_HISTORY

    @property
    def notes_source(self) -> str:
        """`feed`, `derived`, or `history` — where this link came from."""
        if self.notes:
            return "feed"
        return "derived" if esxi_notes(self.name) else "history"

    @property
    def notes_are_specific(self) -> bool:
        """True when the link is about this build rather than about the product."""
        return self.notes_source != "history"

    def esxcli(self) -> str:
        """The command this build is installed with, ready to paste.

        The image profile on its own still has to be wrapped in the invocation and pointed
        at the depot, and that is the part people look up every time.
        """
        if not self.profile:
            return ""
        return (f"esxcli software profile update -p {self.profile} "
                f"-d {ESXI_DEPOT}")


@dataclass(frozen=True)
class Update:
    """A newer build on the same line as the one that is running.

    ``behind`` is the number of releases published on this line since — one release behind
    after a patch Tuesday and eleven behind are different situations, and a single arrow
    cannot tell them apart.
    """

    running: int
    line: str
    latest: Release
    behind: int
    current: Release | None = None  # what the running build is, when the feed names it
    # Every release on this line published since the one running, newest first — the
    # latest included. "Four behind" is a number; this is what the four are, and whether
    # they are four weeks or four years is the difference between a patch window and a
    # conversation with somebody.
    between: tuple[Release, ...] = ()


@dataclass
class Feed:
    """One product's releases, as they were when the file was written."""

    product: str
    written: float = 0.0
    releases: dict[int, Release] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.releases is None:
            self.releases = {}

    def __bool__(self) -> bool:
        return bool(self.releases)

    @property
    def age(self) -> float:
        return max(0.0, time.time() - self.written)

    def fresh(self, ttl: float = TTL) -> bool:
        return bool(self.written) and self.age <= ttl

    def age_text(self) -> str:
        from .objects import ago

        return ago(self.age if self.written else None, never="never fetched")


def esxi_notes(name: str) -> str:
    """Broadcom's release notes for an ESXi release, from its name. Empty when unknown.

    A security-only build maps to its update's page on purpose rather than by accident:
    the 8.0 U3j notes list both 25429389 and 25410958, because VMware documents the pair
    together. 9.x does not: a patch there has a page of its own (see `ESXI_NOTES_VCF`).
    Anything this does not recognise — the ARM flings, 6.5, a bare `ESXi 9.0`, a `.0` GA
    with no ESX page — returns empty and the caller falls back rather than inventing an
    address.
    """
    import re

    match = re.match(r"ESXi?\s+(\d+)\.(\d+)", name or "")
    if not match:
        return ""
    major, minor = match.group(1), match.group(2)
    if major == "9":
        full = re.search(r"(\d+)\.(\d+)\.(\d+)(?:\.(\d+))?", name)
        if not full:
            return ""
        version = "-".join(full.groups()[:3])
        patch = full.group(4) or "0"
        if int(patch):
            return ESXI_NOTES_VCF_PATCH.format(major=major, minor=minor, version=version,
                                               patch=patch)
        if not int(full.group(3)):
            return ""
        if minor == "0":
            return ESXI_NOTES_VCF_90.format(
                major=major, minor=minor, version=version,
                folder=ESXI_NOTES_VCF_90_FOLDER.get(version, version))
        return ESXI_NOTES_VCF.format(major=major, minor=minor, version=version)
    update = re.search(r"Update\s+(\w+)", name or "")
    if not update:
        return ""
    return ESXI_NOTES_VSPHERE.format(major=major, minor=minor,
                                     update=update.group(1).lower())


def update_of(version: str) -> int:
    """The update train a version string names: `8.0.3` → 3, `8.0.3.00900` → 3, `8.0` → 0.

    Both products spell it in the third component, which is the one piece of luck in this
    file: an ESXi host reports `8.0.3` and a vCenter reports `8.0.3.00900`, and the same
    rule reads both.
    """
    parts = str(version or "").split(".")
    try:
        return int(parts[2])
    except (IndexError, ValueError):
        return 0


def line_of(version: str) -> str:
    """The release line a version belongs to: ``8.0.3`` → ``8.0``, ``9.0.2.0`` → ``9.0``.

    This is the whole lifecycle rule in one function. The feed calls the same thing
    ``minorRelease``, and matching it exactly is what keeps 9.1 out of a 9.0 answer — and,
    because the ARM builds carry lines of their own (``8.0ARM``), keeps an ARM fling out
    of an x86 answer without needing to know that ARM exists.
    """
    parts = str(version or "").split(".")
    return ".".join(parts[:2]) if len(parts) >= 2 else (parts[0] if parts else "")


def parse(product: str, payload: dict, *, os_type: str = DEFAULT_OS) -> dict[int, Release]:
    """Feed JSON → builds. Tolerant of one release being malformed, not of the file being."""
    data = payload.get("data", payload).get(ROOT[product], {})
    if product == "vcenter":
        # Split by installer OS. Both branches are read when the running one is unknown,
        # because a 6.5 estate on Windows is a real thing and half a feed is worse than a
        # slightly wider one — build numbers are unique across both.
        branches = [data.get(os_type, {})] if os_type in data else list(data.values())
        entries = {k: v for branch in branches for k, v in branch.items()}
    else:
        entries = data

    releases: dict[int, Release] = {}
    for record in entries.values():
        try:
            build = int(record["build"])
            releases[build] = Release(
                build=build,
                line=record["minorRelease"],
                # The two feeds name the same field differently, and neither name is wrong.
                name=record.get("fullName") or record.get("friendlyName") or f"build {build}",
                version=record.get("version") or record.get("imageProfile", ""),
                date=record.get("releaseDate", ""),
                notes=record.get("releaseNotes", ""),
                profile=record.get("imageProfile", ""),
                patch=record.get("patchRelease", ""),
                fields=tuple((key, str(value)) for key, value in record.items()),
            )
        except (KeyError, TypeError, ValueError) as exc:
            log.debug(f"{product}: skipping unreadable release: {exc}")
    return releases


# ── on disk ──────────────────────────────────────────────────────────────────


def directory() -> Path:
    from .config import config_dir

    return config_dir() / "releases"


def path_for(product: str) -> Path:
    return directory() / f"{product}.json"


def load(product: str) -> Feed:
    """Whatever is cached. Never fetches — see the module docstring."""
    try:
        data = json.loads(path_for(product).read_text())
    except FileNotFoundError:
        return Feed(product=product)
    except Exception as exc:  # noqa: BLE001 - a corrupt cache is a miss, not an error
        log.debug(f"release cache for {product} unreadable: {exc}")
        return Feed(product=product)
    return Feed(
        product=product,
        written=data.get("written", 0.0),
        releases={int(b): _rehydrate(r) for b, r in data.get("releases", {}).items()},
    )


def _rehydrate(record: dict) -> Release:
    """One release back from JSON.

    `fields` went out as a tuple of pairs and comes back as a list of lists, which is the
    same information and a different type — and this class is frozen precisely so that
    nothing downstream has to wonder whether it can be changed under them.
    """
    record = dict(record)
    record["fields"] = tuple((str(k), str(v)) for k, v in record.get("fields") or ())
    return Release(**record)


_MEMO: dict[str, tuple[tuple, Feed]] = {}


def cached(product: str) -> Feed:
    """The feed, parsed once per file rather than once per lookup.

    The host list asks this per row per repaint, and parsing four hundred releases at that
    rate is not free — but a memo keyed only by product is wrong twice over: a refresh in
    another process would never be seen, and in the test suite one temporary config
    directory would answer for the next. So the file's mtime is the key. A `stat` per row
    is not something anyone will measure.
    """
    try:
        stat = path_for(product).stat()
        # Size as well as time: the two are the usual pair, and a filesystem with
        # one-second mtime granularity would otherwise serve a stale feed for a second.
        stamp = (stat.st_mtime, stat.st_size)
    except OSError:
        stamp = (0.0, 0)
    hit = _MEMO.get(product)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    feed = load(product)
    _MEMO[product] = (stamp, feed)
    return feed


def forget() -> None:
    """Drop the memo. Only tests should need this; `cached` notices a rewritten file."""
    _MEMO.clear()


def save(product: str, releases: dict[int, Release]) -> Feed:
    directory().mkdir(parents=True, exist_ok=True)
    feed = Feed(product=product, written=time.time(), releases=releases)
    file = path_for(product)
    # Whole file, then a rename: a half-written feed read by the TUI is a feed that
    # reports the wrong latest build, which is worse than no feed at all.
    temporary = file.with_suffix(".tmp")
    temporary.write_text(json.dumps({
        "written": feed.written,
        "releases": {str(b): vars(r) for b, r in releases.items()},
    }))
    temporary.replace(file)
    return feed


def refresh(product: str, *, timeout: float = 10.0) -> Feed:
    """Fetch one feed and cache it. Raises on a network or parse failure — a refresh you
    asked for and did not get is something you need told, unlike a missing cache."""
    import httpx

    from .errors import ConnectionFailed, ZcliError

    url = FEEDS[product]
    try:
        response = httpx.get(url, timeout=timeout, follow_redirects=True)
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:  # noqa: BLE001 - one message, whatever httpx called it
        raise ConnectionFailed(f"could not fetch the {product} release feed",
                               detail=f"{url}: {exc}") from exc

    releases = parse(product, payload)
    if not releases:
        raise ZcliError(f"the {product} release feed had no releases in it",
                        detail=f"{url} parsed, but no build carried a minorRelease")
    log.info(f"{product}: {len(releases)} releases from {url}")
    return save(product, releases)


def refresh_all(*, timeout: float = 10.0) -> dict[str, Feed]:
    return {product: refresh(product, timeout=timeout) for product in FEEDS}


# ── the question this module exists to answer ────────────────────────────────


def newer(feed: Feed, version: str, build: int | str | None) -> Update | None:
    """The newest release on this version's own line, or None if it is already there.

    Both arguments are needed and neither is redundant: the build says what is running and
    the version says which line it is on. Build alone cannot say — build numbers rise
    monotonically per product, so vCenter 8.0 U3j (25413364) is a *higher* build than 9.0.2
    (25148086), and anything ordering by build alone would offer a 9.0 vCenter a downgrade
    to 8.0 and call it an update.
    """
    try:
        running = int(build)
    except (TypeError, ValueError):
        return None
    # `getattr` here too: a feed that failed to load, or a stand-in from a test, answers
    # "nothing newer" rather than raising into the middle of a listing.
    releases = getattr(feed, "releases", None) or {}
    if not releases:
        return None

    line = line_of(version)
    same_line = [r for r in releases.values() if r.line == line]
    if not same_line:
        return None

    # Ordered by update train first and build second. A patch to an older train ships
    # after a newer one — ESXi 8.0 U2e is a higher build than 8.0 U3c and going from U3c
    # to U2e is a downgrade — so build alone offers upgrades that move backwards.
    known = releases.get(running)
    here = (known.update if known else update_of(version), running)
    ahead = [r for r in same_line if (r.update, r.build) > here]
    if not ahead:
        return None

    # Newest first: the one being offered is the one to read first, and the list below it
    # is how far back the gap goes.
    ahead.sort(key=lambda r: (r.update, r.build), reverse=True)
    return Update(
        running=running,
        line=line,
        latest=ahead[0],
        behind=len(ahead),
        current=feed.releases.get(running),
        between=tuple(ahead),
    )


def for_host(feed: Feed, row: dict) -> Update | None:
    """The update for one collected host row, from the properties already fetched."""
    return newer(feed, row.get("config.product.version", ""), row.get("config.product.build"))


def for_session(feed: Feed, session) -> Update | None:
    """The update for the vCenter a session is connected to."""
    about = about_of(session)
    return newer(feed, getattr(about, "version", ""), getattr(about, "build", None)) if about else None


def running(feed: Feed, build) -> Release | None:
    """What the running build *is*, as the feed names it.

    `Update.current` answers this too, but only when there is an update — and a vCenter
    that is fully patched is exactly the one whose release name is worth stating, because
    "8.0.3 build 24674346" is not a thing anybody says out loud. Everyone says U3f.
    """
    try:
        # `getattr`, because a feed that could not be loaded is still a feed to every
        # caller here: the row says what is running either way, and the *name* is the part
        # that goes missing.
        return (getattr(feed, "releases", None) or {}).get(int(build))
    except (TypeError, ValueError):
        return None


def version_text(version: str, build, feed: Feed) -> str:
    """`8.0.3   build 24674346   (vCenter Server 8.0 U3f)`, when the feed knows the name.

    The plain form, for anywhere without colour to spend. The TUI renders the same thing
    through `detail.version_line`, which puts the parenthesised name in the muted grey
    every other secondary value on those pages uses — the parentheses are what carry it
    here, and they are in both so the two never say different things.
    """
    text = f"{version}   build {build}".strip()
    named = running(feed, build)
    return f"{text}   ({named.name})" if named else text


def copyables(update: Update | None) -> list[tuple[str, str]]:
    """What is worth putting on the clipboard about an available update.

    The two products offer different things and neither is a subset of the other. vCenter
    publishes a release-notes URL; ESXi publishes none, and publishes instead the image
    profile and the patch identifier — which are better, because they are strings you type
    into `esxcli software profile update` and a baseline rather than a page you read.
    """
    if update is None:
        return []
    latest = update.latest
    return release_copyables(latest)


def release_copyables(release: Release) -> list[tuple[str, str]]:
    """What is worth putting on the clipboard about one release.

    The two products offer different things and neither is a subset of the other. vCenter
    publishes a release-notes URL; ESXi publishes none, and publishes instead the image
    profile and the patch identifier — which are better, because they are strings you type
    into `esxcli software profile update` and a baseline rather than a page you read. The
    whole command comes too: the profile still has to be wrapped in the invocation and
    pointed at the depot, and that is the part people look up every time.
    """
    # The URL first: a copy list is read top down, and where to read about a build is the
    # reason anybody opened this one.
    out = [({"feed": "release notes url", "derived": "release notes url",
             "history": "build history url"}[release.notes_source], release.notes_url),
           ("build", str(release.build)), ("release", release.name)]
    if release.profile:
        out.append(("image profile", release.profile))
        out.append(("esxcli command", release.esxcli()))
    if release.patch:
        out.append(("patch release", release.patch))
    return out


def lines(update: Update | None, feed: Feed) -> list[tuple[str, str]]:
    """The update block as label/value rows, for a detail page to render.

    Shared by the two pages that show it — the vCenter's and a host's — because the same
    three states have to read the same way in both. The third state is the one worth the
    function: *no newer build* and *we have never fetched the feed* are not the same claim,
    and a page that showed nothing for both would report an unpatched estate as current.
    """
    age = feed.age_text() + ("  (stale)" if feed.written and not feed.fresh() else "")
    if update is None and not feed:
        # Both keys, because neither does the job alone: `u` opens the pane and `r` in it
        # does the fetching. It read `U fetches it from virten.net`, which named a key that
        # is lowercase and an action it does not perform — the pane used to fetch as it
        # opened, and the sentence outlived that.
        return [("update", "no release data — u opens updates, r fetches")]
    if update is None:
        return [("update", "newest build on its release line"), ("release data", age)]

    behind = f"   ({update.behind} behind)" if update.behind > 1 else ""
    rows = [("update", f"{update.latest.name}   build {update.latest.build}{behind}")]
    if update.latest.date:
        rows.append(("released", update.latest.date))
    rows.append(("release data", age))
    return rows


def about_of(session):
    """The connected vCenter's ``AboutInfo``, or None if there is not one.

    Through ``content`` rather than off the session, because that is where pyVmomi puts it
    and the fixture session mirrors the same path.
    """
    try:
        return session.content.about
    except Exception:  # noqa: BLE001 - no session, or one that cannot answer
        return None
