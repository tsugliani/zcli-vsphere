"""The update helper, and the things it must refuse to say.

Run against trimmed copies of the real Virten V2 feeds rather than hand-written records,
because the shape is the part that breaks: the two feeds nest differently and name the
same field differently, and a fixture invented here would agree with whatever this module
happened to expect.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from zcli_vsphere import lifecycle

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).parent / "fixtures"


def _feed(product: str) -> lifecycle.Feed:
    name = {"vcenter": "vcenterReleasesV2.json", "esxi": "esxiReleasesV2.json"}[product]
    payload = json.loads((FIXTURES / name).read_text())
    return lifecycle.Feed(product=product, written=1.0,
                          releases=lifecycle.parse(product, payload))


@pytest.fixture
def vcenter():
    return _feed("vcenter")


@pytest.fixture
def esxi():
    return _feed("esxi")


# ── the rule ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("version,line", [
    ("8.0.3", "8.0"),
    ("8.0.3.00900", "8.0"),
    ("9.0.2.0", "9.0"),
    ("9.1", "9.1"),
    ("7", "7"),
    ("", ""),
    (None, ""),
])
def test_line_of(version, line):
    assert lifecycle.line_of(version) == line


def test_a_vcenter_8_is_never_offered_9(vcenter):
    """The headline rule. 9.0 is in this feed and must not come out of an 8.0 question."""
    update = lifecycle.newer(vcenter, "8.0.3", 24022515)
    assert update is not None
    assert update.line == "8.0"
    assert update.latest.line == "8.0"
    assert "9." not in update.latest.name


def test_a_vcenter_9_0_is_never_offered_a_higher_line(vcenter):
    """Nothing above 9.0 may be suggested to a 9.0 — and 8.0 carries the *higher build*
    number of the two, which is exactly the trap ordering by build alone falls into."""
    update = lifecycle.newer(vcenter, "9.0.0.0", 24755230)
    assert update is not None
    assert update.line == "9.0"
    assert update.latest.line == "9.0"
    # The proof that build alone would have been wrong: 8.0's newest outranks 9.0's.
    newest_8 = max(r.build for r in vcenter.releases.values() if r.line == "8.0")
    assert newest_8 > update.latest.build


def test_esxi_arm_is_a_line_of_its_own(esxi):
    """`8.0ARM` is not `8.0`, so an x86 host is never offered an ARM fling and vice versa."""
    update = lifecycle.newer(esxi, "8.0.3", 24022510)
    assert update is not None
    assert update.latest.line == "8.0"
    assert "Arm" not in update.latest.name and "ARM" not in update.latest.name


def test_up_to_date_is_none_not_an_arrow(esxi):
    """The newest build on a line has no update — reported as nothing, not as itself."""
    newest = max((r for r in esxi.releases.values() if r.line == "8.0"), key=lambda r: r.build)
    assert lifecycle.newer(esxi, "8.0.3", newest.build) is None


def test_a_build_ahead_of_the_feed_is_up_to_date(esxi):
    """A feed older than the estate must not report a downgrade."""
    assert lifecycle.newer(esxi, "8.0.3", 99999999) is None


def test_an_unknown_line_says_nothing(vcenter):
    """A line the feed has never heard of gets no answer rather than the nearest one."""
    assert lifecycle.newer(vcenter, "10.0.0", 26000000) is None


def test_a_missing_build_is_not_a_crash(vcenter):
    """Hosts disconnected long enough report no build at all."""
    assert lifecycle.newer(vcenter, "8.0.3", None) is None
    assert lifecycle.newer(vcenter, "8.0.3", "") is None


def test_an_empty_feed_says_nothing(vcenter):
    """No cache and up-to-date must not look the same to the caller."""
    assert lifecycle.newer(lifecycle.Feed(product="vcenter"), "8.0.3", 24022515) is None


def test_behind_counts_the_releases_since(esxi):
    """One release behind and eleven behind are different situations.

    Counted the way the offer is made — by update train, then build — so a patch to an
    older train is not counted as something this host is behind on. It is not behind on
    it; it is ahead of it.
    """
    update = lifecycle.newer(esxi, "8.0.3", 24022510)
    here = (lifecycle.update_of("8.0.3"), 24022510)
    ahead = [r for r in esxi.releases.values()
             if r.line == "8.0" and (r.update, r.build) > here]
    assert update.behind == len(ahead) > 1
    assert any(r.build > 24022510 and (r.update, r.build) < here
               for r in esxi.releases.values() if r.line == "8.0"), (
        "the fixture no longer contains an older-train patch, so this proves nothing")


def test_the_running_build_is_named_when_the_feed_knows_it(esxi):
    """`you are on 8.0 U3b` is worth more than `you are on build 23305546`."""
    known = min((r for r in esxi.releases.values() if r.line == "8.0"), key=lambda r: r.build)
    update = lifecycle.newer(esxi, "8.0.3", known.build)
    assert update is not None and update.current == known


# ── the two feed shapes ──────────────────────────────────────────────────────


def test_vcenter_feed_is_read_through_its_os_split(vcenter):
    """vCenter nests by installer OS and ESXi does not; both must come out as builds."""
    assert len(vcenter.releases) > 50
    assert all(isinstance(build, int) for build in vcenter.releases)


def test_both_feeds_name_their_release(vcenter, esxi):
    """`fullName` on one, `friendlyName` on the other — neither may come out blank."""
    for feed in (vcenter, esxi):
        assert all(r.name and not r.name.startswith("build ") for r in feed.releases.values())


def test_a_malformed_release_is_skipped_not_fatal():
    """One bad record in four hundred must not cost the other three hundred and ninety-nine."""
    payload = {"data": {"esxiReleases": {
        "1": {"build": 1, "minorRelease": "8.0", "friendlyName": "ok"},
        "2": {"minorRelease": "8.0", "friendlyName": "no build"},
        "3": "not a record at all",
    }}}
    releases = lifecycle.parse("esxi", payload)
    assert list(releases) == [1]


# ── the cache ────────────────────────────────────────────────────────────────


def test_load_with_no_cache_is_empty_not_an_error():
    feed = lifecycle.load("esxi")
    assert not feed and feed.age_text() == "never fetched"


def test_a_corrupt_cache_is_a_miss():
    lifecycle.directory().mkdir(parents=True, exist_ok=True)
    lifecycle.path_for("esxi").write_text("{ not json")
    assert not lifecycle.load("esxi")


def test_save_then_load_round_trips(esxi):
    lifecycle.save("esxi", esxi.releases)
    back = lifecycle.load("esxi")
    assert back.releases == esxi.releases
    assert back.fresh()


def test_freshness_is_reported_not_enforced(esxi):
    """A stale feed is still read: a four-day-old answer about last month's release is
    still the right answer, and the age is shown next to it."""
    old = lifecycle.Feed(product="esxi", written=1.0, releases=esxi.releases)
    assert not old.fresh()
    assert lifecycle.newer(old, "8.0.3", 24022510) is not None


def test_the_memo_notices_a_rewritten_feed(esxi):
    """A refresh in another process — or the next test's config directory — must be seen.

    A memo keyed only by product answered with the previous run's feed, which showed up as
    a host detail page that had an update row in one test and none in the next.
    """
    lifecycle.forget()
    assert not lifecycle.cached("esxi")

    lifecycle.save("esxi", esxi.releases)
    assert lifecycle.cached("esxi").releases == esxi.releases

    lifecycle.save("esxi", {b: r for b, r in esxi.releases.items() if r.line == "7.0"})
    assert all(r.line == "7.0" for r in lifecycle.cached("esxi").releases.values())


def test_a_patched_load_cannot_outlive_its_test_through_the_memo():
    """The hole the stamp did not close, and the reason the memo is cleared between tests.

    Keying on the file's mtime and size stops one test's *file* answering for the next. It
    does not stop one test's `load` doing it: patch `load`, call `cached` with no feed on
    disk, and the memo learns `(0.0, 0)` — the stamp that means *no file* — pointing at
    whatever the patch returned. The patch is undone when the test ends; the entry is not.

    That cost a day. It read as a snapshot failing about once in eight parallel runs, in a
    different test each time, never alone and never single-threaded — a host page with a
    `release data 4s ago` line that pushed every section below it down by one.
    """
    from zcli_vsphere import lifecycle as lc

    lc.forget()
    assert not lc.cached("esxi"), "the fixture directory should hold no feed"

    stand_in = lc.Feed(product="esxi", written=1.0,
                       releases={1: lc.Release(build=1, line="8.0", name="stand-in",
                                               version="8.0.3", date="2026-01-01")})
    patch = pytest.MonkeyPatch()
    patch.setattr(lc, "load", lambda product: stand_in)
    lc.cached("esxi")
    patch.undo()

    assert lc._MEMO.get("esxi", ((), None))[0] == (0.0, 0), (
        "the memo did not learn a no-file stamp, so this no longer reproduces the hazard")
    # And the autouse fixture in `conftest.py` is what stops the next test seeing it.
    lc.forget()
    assert not lc.cached("esxi"), "a cleared memo still answered with the patched feed"


def test_the_memo_does_not_reparse_an_unchanged_file(esxi, monkeypatch):
    """The point of it: the host list asks per row per repaint."""
    lifecycle.forget()
    lifecycle.save("esxi", esxi.releases)
    lifecycle.cached("esxi")

    reads = []
    monkeypatch.setattr(lifecycle, "load", lambda p: reads.append(p) or lifecycle.Feed(p))
    for _ in range(20):
        lifecycle.cached("esxi")
    assert not reads


def test_refresh_never_runs_in_the_unit_suite(monkeypatch):
    """The rule from `index`, held by a test: nothing is fetched unless asked for."""
    called = []
    monkeypatch.setattr(lifecycle, "refresh", lambda *a, **k: called.append(a))
    lifecycle.load("esxi")
    lifecycle.newer(_feed("esxi"), "8.0.3", 24022510)
    assert not called


# ── the two callers ──────────────────────────────────────────────────────────


def test_for_host_reads_the_properties_already_collected(esxi, demo_session):
    """No extra round trip: version and build are on the row the host list already has."""
    from zcli_vsphere import inventory

    row = next(r for r in inventory.rows_for(demo_session, "h")
               if r.get("config.product.build"))
    # The lab runs 9.1, and this trimmed feed stops at 8.0 — so the row is put on a line
    # the feed carries and nothing else about it is touched. What is under test is that
    # `for_host` reads the row it was handed rather than going back to the vCenter, and
    # that is the same question on any line.
    row = {**row, "config.product.version": "8.0.3", "config.product.build": "24022515"}
    update = lifecycle.for_host(esxi, row)
    assert update is not None
    assert update.line == lifecycle.line_of(row["config.product.version"])


def test_for_session_reads_the_vcenter_about(esxi, demo_session):
    vcenter = _feed("vcenter")
    update = lifecycle.for_session(vcenter, demo_session)
    assert update is not None
    assert update.line == "8.0"


def test_for_session_with_no_connection_says_nothing(esxi):
    assert lifecycle.for_session(esxi, None) is None


# ── what the surfaces say ────────────────────────────────────────────────────


def test_the_host_detail_says_it_has_no_data_rather_than_nothing(esxi, demo_session):
    """It used to show no row at all, on the grounds that "we have not looked" is not a
    fact worth one — which was right while a separate Updates pane existed to explain the
    absence. With the pane gone, a silent page is the page saying nothing is available."""
    from zcli_vsphere.pageview import host_update_rows as _update_row

    row = {"config.product.version": "8.0.3", "config.product.build": "24022515"}
    lifecycle.forget()
    (label, value, _style), = _update_row(row)
    # Both keys, and the case they are actually bound in: `u` opens the pane, `r` in it
    # fetches. This asserted `"U" in value`, which passed on a sentence naming a key that
    # does not exist — the pane fetched as it opened back then, so nothing noticed.
    assert label == "update" and "no release data" in value
    assert "u opens" in value and "r fetches" in value

    lifecycle.save("esxi", esxi.releases)
    # `str()` because the update row is a Text now — it carries the arrow in the accent
    # colour and the expand hint in muted, which a plain string cannot do.
    rows = {label: str(value) for label, value, _ in _update_row(row)}
    assert rows["update"].startswith("↑ ESXi 8.0")
    assert "released" in rows and "release data" in rows


def test_both_detail_pages_render_the_update_the_same_way(esxi):
    """The vCenter's page and a host's ask the same question, so they must not answer it
    in two shapes — an operator should not have to notice which kind of thing they are
    looking at to read it."""
    vcenter = _feed("vcenter")
    lifecycle.save("esxi", esxi.releases)

    host = lifecycle.lines(
        lifecycle.for_host(esxi, {"config.product.version": "8.0.3",
                                  "config.product.build": "24022515"}), esxi)
    vc = lifecycle.lines(lifecycle.newer(vcenter, "8.0.3", 24022515), vcenter)
    assert [label for label, _ in host] == [label for label, _ in vc]


def test_the_host_column_keeps_json_clean(esxi):
    """`--json` carries the bare version. A script must not have to know what ↑ means."""
    from zcli_vsphere.objects import HOST

    lifecycle.save("esxi", esxi.releases)
    lifecycle.forget()
    row = {"config.product.version": "8.0.3", "config.product.build": "24022515"}
    column = next(c for c in HOST.columns if c.header == "VER")
    assert column.get(row) == "8.0.3 ↑"
    assert column.raw(row) == "8.0.3"


def test_a_host_on_the_newest_build_has_nothing_to_copy(esxi):
    """`Ctrl+Y` on a fully-patched host must offer nothing rather than an empty row, which
    reads as a fetch that failed."""
    newest = max(r.build for r in esxi.releases.values() if r.line == "8.0")
    update = lifecycle.for_host(esxi, {"config.product.version": "8.0.3",
                                       "config.product.build": str(newest)})
    assert update is None
    assert lifecycle.copyables(update) == []


def test_each_product_offers_what_it_actually_publishes(esxi):
    """The two feeds are not the same shape and neither is a subset of the other.

    vCenter publishes a release-notes URL for every release. ESXi publishes none at all —
    it publishes the image profile and the patch identifier instead, which are the better
    answer anyway: they are strings you type into `esxcli software profile update` and a
    baseline, rather than a page you read.

    ESXi does get a notes URL now, worked out from Broadcom's own structure rather than
    read from the feed — which is a different claim, and `notes_source` is what tells the
    two apart.
    """
    update = lifecycle.for_host(esxi, {"config.product.version": "8.0.3",
                                       "config.product.build": "24022515"})
    host = dict(lifecycle.copyables(update))
    assert "image profile" in host and "patch release" in host
    assert update.latest.notes == "", "the ESXi feed does not carry a release-notes field"
    assert update.latest.notes_source == "derived"

    vcenter = _feed("vcenter")
    latest = lifecycle.newer(vcenter, "8.0.3", 24022515)
    vc = dict(lifecycle.copyables(latest))
    assert vc.get("release notes url", "").startswith("http")
    assert latest.latest.notes_source == "feed", "the vCenter feed publishes the link"
    assert "image profile" not in vc


def test_the_version_row_names_the_release_that_is_running(esxi):
    """Asked for: show the current `vCenter Server 8.0 U3x`, not only the newest one.

    `8.0.3 build 24674346` is not a thing anybody says out loud — everyone says U3e — and
    the page named the release it was *offering* while leaving the one actually installed
    as a bare number.
    """
    vcenter = _feed("vcenter")
    named = next(iter(vcenter.releases.values()))

    assert lifecycle.version_text("8.0.3", named.build, vcenter) == \
        f"8.0.3   build {named.build}   ({named.name})"

    # A build the feed has never heard of — a nightly, an OEM image, a feed not yet
    # fetched — falls back to what was shown before rather than to an empty column.
    assert lifecycle.version_text("8.0.3", 1, vcenter) == "8.0.3   build 1"
    assert lifecycle.version_text("8.0.3", 1, lifecycle.Feed("vcenter")) == "8.0.3   build 1"
    assert lifecycle.version_text("8.0.3", None, vcenter) == "8.0.3   build None"


def test_a_fully_patched_host_still_says_which_release_it_is_on(esxi):
    """The case `Update.current` cannot serve: it exists only when there is an update, and
    a host on the newest build is exactly the one whose release name is worth stating."""
    newest = max((r for r in esxi.releases.values() if r.line == "8.0"),
                 key=lambda r: r.build)

    assert lifecycle.for_host(esxi, {"config.product.version": "8.0.3",
                                     "config.product.build": str(newest.build)}) is None
    assert lifecycle.running(esxi, newest.build) is newest
    assert newest.name in lifecycle.version_text("8.0.3", newest.build, esxi)


def test_the_release_name_is_parenthesised_and_muted():
    """Asked for: the name in parentheses, in the light grey other secondary values use.

    It is a gloss on the build number rather than a second fact — `8.0.3 build 24674346`
    and `vCenter Server 8.0 U3e` are one thing said twice — so rendering them at equal
    weight reads as two.
    """
    from zcli_vsphere import theme
    from zcli_vsphere.pageview import version_line

    vcenter = _feed("vcenter")
    named = next(iter(vcenter.releases.values()))
    line = version_line("8.0.3", named.build, vcenter)

    assert line.plain == f"8.0.3   build {named.build}   ({named.name})"
    muted = [line.plain[s.start:s.end] for s in line.spans if theme.MUTED in str(s.style)]
    assert muted == [f"   ({named.name})"], f"the name is not the muted part: {muted}"

    # Nothing to gloss, nothing in parentheses — and no stray empty brackets.
    plain = version_line("8.0.3", 1, vcenter)
    assert plain.plain == "8.0.3   build 1" and "(" not in plain.plain

    # The host row carries a prefix and must not lose the styling to it.
    esxi_line = version_line("8.0.3", named.build, vcenter, prefix="ESXi ")
    assert esxi_line.plain.startswith("ESXi 8.0.3   build")
    assert any(theme.MUTED in str(s.style) for s in esxi_line.spans)


def test_a_patch_to_an_older_update_train_is_not_an_upgrade(esxi):
    """Reported from the release pane: ESXi 8.0 U2e and 8.0f were listed as newer than
    8.0 U3c because their build numbers are higher.

    They are — build numbers rise with time, not with version, and a patch to an older
    train ships after a newer one all the time. Going from U3c to U2e is a downgrade, so
    the train has to be part of the ordering. The feed states it: `releaseLevel` says
    `VMware ESXi 8.0.0 Update 3` on one and `VMware ESXi 8.0.0 Update 2` on the other.
    """
    by_name = {r.name: r for r in esxi.releases.values()}
    u3c, u2e = by_name["ESXi 8.0 Update 3c"], by_name["ESXi 8.0 Update 2e"]

    assert u2e.build > u3c.build, "the fixture no longer shows the trap"
    assert (u3c.update, u2e.update) == (3, 2)

    update = lifecycle.newer(esxi, "8.0.3", u3c.build)
    offered = {r.name for r in update.between}

    assert "ESXi 8.0 Update 2e" not in offered, "offered a downgrade to an older train"
    assert not [r for r in update.between if r.update < 3], (
        [r.name for r in update.between if r.update < 3])
    # And the base train — `ESXi 8.0f`, no update in its name — is out for the same reason.
    assert not [r for r in update.between if r.update == 0]
    # What is left is still an answer: the newest U3 build.
    assert update.latest.update == 3 and update.latest.build > u3c.build


def test_a_newer_train_is_still_offered_to_an_older_one(esxi):
    """The other direction has to keep working: U2 to U3 is exactly the upgrade somebody
    opens this pane to plan, and a rule that only allowed the same train would hide it."""
    by_name = {r.name: r for r in esxi.releases.values()}
    u2e = by_name["ESXi 8.0 Update 2e"]

    update = lifecycle.newer(esxi, "8.0.2", u2e.build)

    assert update is not None
    assert update.latest.update == 3, update.latest.name
    assert any(r.update == 3 for r in update.between)


@pytest.mark.parametrize("version,level", [
    ("8.0.3", 3), ("8.0.3.00900", 3), ("9.0.2.0", 2), ("8.0", 0), ("", 0), (None, 0),
])
def test_update_of_reads_the_third_component(version, level):
    """Both products spell the update train there — an ESXi host reports `8.0.3` and a
    vCenter reports `8.0.3.00900` — which is the one piece of luck in this file."""
    assert lifecycle.update_of(version) == level


def test_the_version_tree_lines_up_across_environments(monkeypatch):
    """Asked for: `env version --all-envs` sized each environment's block to its own rows,
    so five vCenters produced five alignments and a reader comparing a version down the
    page had to find the column again in each block.

    Measured across every row now. The block that happens to hold the longest name sets the
    column for all of them, which is what makes them one table with gaps between the groups
    rather than five tables that happen to be stacked.
    """
    import io

    from rich.console import Console

    from zcli_vsphere import render, theme
    from zcli_vsphere.cli.lifecycle_cmds import _print_tree

    def row(env, name, kind, running, available=""):
        return {"_env": env, "name": name, "kind": kind, "running": running,
                "available": available, "behind": 2 if available else 0,
                "build": "1", "available_build": "2" if available else "",
                "version": running, "notes_url": "", "notes_are_specific": False,
                "image_profile": ""}

    rows = [
        row("short", "vcsa.a", "vCenter", "9.1.0"),
        row("short", "esxi1.a", "ESXi", "9.1.0", "9.1.0.0200"),
        row("longer-environment", "vcsa.a-very-long-hostname.example.com", "vCenter", "8.0"),
        row("longer-environment", "esxi11.a-very-long-hostname.example.com", "ESXi", "8.0",
            "8.0 Update 3k"),
    ]

    buffer = io.StringIO()
    console = Console(file=buffer, width=200, no_color=True, highlight=False,
                      theme=theme.RICH_THEME)
    monkeypatch.setattr(render, "console", lambda **_kw: console)
    _print_tree(console, rows, notes={})
    text = buffer.getvalue()

    # The kind column starts at the same cell in both blocks, which is the whole ask.
    starts = {line.index("vCenter") for line in text.splitlines() if "vCenter" in line}
    assert len(starts) == 1, f"the vCenter rows begin at {starts}"
    esxi = {line.index("ESXi") for line in text.splitlines() if "ESXi" in line}
    assert len(esxi) == 1, f"the host rows begin at {esxi}"
    # The kind column is shared by both levels — that is what "lines up" means. What the
    # tree shows is in the *name* column: a vCenter starts three cells left of its hosts.
    lines = text.splitlines()
    root = next(line for line in lines if "vcsa.a " in line or line.rstrip().endswith("vcsa.a"))
    child = next(line for line in lines if "esxi1.a" in line)
    assert root.index("vcsa.a") < child.index("esxi1.a")
