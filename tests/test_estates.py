"""The recorded estates, which one a picture may be taken of, and what a test may talk to.

`zcli-qa` is the estate. `cloud` is the second one, and exists so that having two vCenters
can be shown — `--all-envs`, `-e cloud`, a second root in the tree. Everything else uses
the first, and the tests here are what keeps that a rule rather than a habit.

The bug they exist for shipped for eight releases: the fixture's environment was named
`cloud` and pointed at `vcsa.zcli-qa.zpod.io`, so every screenshot on the website named one
vCenter and showed another, and nothing in the suite could tell. An identity assembled by
hand from two estates is exactly what `test_a_recorded_estate_is_one_vcenter` refuses.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from zcli_vsphere import demo

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parent.parent
SNAPS = ROOT / "tests" / "__snapshots__" / "test_tui_snapshot"

# The snapshots that are *about* having more than one vCenter. Everything else is taken of
# `zcli-qa` alone, and a name landing in this list is a decision rather than an accident.
MULTI_ENV_SNAPSHOTS = {
    "test_env_manager",
    "test_explorer_two_environments",
    "test_palette_across_environments",
    "test_xvmotion_wizard",
}


def test_the_two_estates_are_recorded_and_named():
    """Two files, one per vCenter, and the names the rest of this repository uses."""
    assert demo.PRIMARY == "zcli-qa"
    assert demo.SECOND == "cloud"
    for name in (demo.PRIMARY, demo.SECOND):
        assert demo.estate_file(name).exists(), (
            f"{name} has no recording — `uv run python tools/record_estate.py {name}`")


@pytest.mark.parametrize("name", ["zcli-qa", "cloud"])
def test_a_recorded_estate_is_one_vcenter(name):
    """The name, the host and the account must be the same estate's.

    This is the test the original bug needed. `cloud` over `vcsa.zcli-qa.zpod.io` with
    `administrator@cloud.zpod.io` passed everything in this suite, because nothing
    compared the three to each other.
    """
    meta = json.loads(demo.estate_file(name).read_text())["meta"]
    assert meta["env"] == name, f"{name}.json says it is {meta['env']}"
    assert meta["host"].endswith(f".{name}.zpod.io"), (
        f"{name} is recorded against {meta['host']}, which is another estate")
    assert meta["user"].endswith(f"@{name}.zpod.io"), (
        f"{name}'s account is {meta['user']}, which belongs to another estate")


def test_the_default_session_is_the_primary_estate():
    """A session nobody gave an environment to is `zcli-qa`, never the second one."""
    session = demo.DemoSession()
    assert session.env.name == demo.PRIMARY
    assert demo.PRIMARY in session.env.host
    assert demo.SECOND not in session.env.host


def test_the_two_estates_share_morefs_and_stay_apart_anyway():
    """The worst case, and it did not have to be invented.

    A moref names an object inside one vCenter and something else in the next, and the
    fixture used to manufacture that by adding a thousand to every id on the second
    estate. It turns out not to need manufacturing: both labs were built the same way and
    both assigned `host-12`, so the same id really is two different machines here.

    That is the case every per-vCenter lookup has to survive, which is why it is asserted
    rather than tolerated — if a future recording stops colliding, this test says so and
    the isolation tests below it get weaker without anybody noticing.
    """
    first = demo.DemoSession()
    second = demo.DemoSession(env=demo.environment_for(demo.SECOND))
    assert second.env.name == demo.SECOND

    ours = {r["moref"]: r["name"] for r in first.cached("h")}
    theirs = {r["moref"]: r["name"] for r in second.cached("h")}
    shared = set(ours) & set(theirs)
    assert shared, "the two estates no longer share a moref — the hard case is gone"
    for moref in shared:
        assert ours[moref].endswith(f"{demo.PRIMARY}.zpod.io")
        assert theirs[moref].endswith(f"{demo.SECOND}.zpod.io")
        assert ours[moref] != theirs[moref], (
            f"{moref} is the same host on both estates, which cannot be")


def test_no_single_environment_snapshot_shows_the_second_estate():
    """The rule, checked against the pictures rather than against anybody's memory.

    A capture that is not about having two vCenters may not name the second one. That is
    what went wrong: `cloud` in the header of every picture in the documentation, on an
    estate that was not cloud's.
    """
    offenders = []
    for svg in sorted(SNAPS.glob("*.svg")):
        if svg.stem in MULTI_ENV_SNAPSHOTS:
            continue
        # The header renders one character per `<text>` element, so the env name is read
        # back by joining them rather than by searching the markup for a word.
        line = "".join(re.findall(r">([^<>])</text>", svg.read_text()))
        if re.search(rf"env\s*{demo.SECOND}\b", line):
            offenders.append(svg.stem)
    assert not offenders, (
        "these captures are of one vCenter and name the second one:\n  "
        + "\n  ".join(offenders))


def test_every_snapshot_names_the_estate_it_is_showing():
    """The other half: a header that names an estate must name the one on screen."""
    missing = []
    for svg in sorted(SNAPS.glob("*.svg")):
        line = "".join(re.findall(r">([^<>])</text>", svg.read_text()))
        if "env" not in line:
            continue
        if demo.PRIMARY not in line and svg.stem not in MULTI_ENV_SNAPSHOTS:
            missing.append(svg.stem)
    assert not missing, (
        "these captures show a header naming no estate this repository records:\n  "
        + "\n  ".join(missing))


def test_the_estate_is_exactly_what_was_recorded():
    """Nothing is added to a recorded estate. Not one object.

    There used to be an overlay — a datastore cluster, a local datastore, a child resource
    pool, a standard portgroup, a host held back a build, a host in maintenance, a guest
    with its Tools stopped — each added because a pane had nothing to draw without it.
    Every one was defensible and the set was wrong, because of where these pictures go: a
    page on the website answers one question on both surfaces, the TUI half from this
    fixture and the CLI half from the vCenter. An estate holding objects the vCenter does
    not makes those halves disagree, and the reader who checks is right.

    `storageLocal-esxi11` was on seven pages beside a CLI capture correctly showing the two
    datastores that exist. That is what this test is for.

    A shape a *test* needs is built by the test — `tests/shapes.py` — where it reaches no
    capture.
    """
    recorded = json.loads(demo.estate_file(demo.PRIMARY).read_text())["rows"]
    wired = demo.ROWS

    added = {tag: len(wired.get(tag, [])) - len(recorded.get(tag, []))
             for tag in set(wired) | set(recorded)}
    invented = {tag: count for tag, count in added.items() if count > 0}
    assert not invented, (
        f"the fixture holds {invented} more rows than the lab does — a picture taken of "
        "it would show objects the CLI capture beside it cannot")

def test_loading_the_second_estate_does_not_rename_the_first_one():
    """A session's datacenter is its own, whatever has been loaded since.

    The bug this is for was a global. `_overlay` assigned the module's `DC` as it wired an
    estate, so the *second* estate to load renamed the first one's datacenter under every
    session already holding it. Nothing failed directly: the template screen expands `$dc`
    to work out whether a template sits in this environment's folder, so a capture of it
    said `synced` or `elsewhere` depending on which tests had happened to run in the same
    xdist worker first. Three different snapshots failed on three different runs, and each
    one passed when run on its own.
    """
    session = demo.DemoSession()
    before = session.datacenter_name()
    assert before, "the primary estate has no datacenter"

    demo.estate_rows(demo.SECOND)          # what any two-vCenter test does
    assert session.datacenter_name() == before, (
        "loading the second estate renamed the first one's datacenter")

    second = demo.DemoSession(env=demo.environment_for(demo.SECOND))
    assert second.datacenter_name() != before, (
        "both estates report the same datacenter, so this proves nothing")


def test_the_two_estates_do_not_share_a_device_table_entry():
    """`_wire` fills one module-level table of virtual hardware, keyed by moref.

    The estates share host morefs on purpose — that is the hard case — and they happen not
    to share a *VM* moref, which is the only reason one table is safe. This says so out
    loud: a future recording that collides would hand one estate's disks and NICs to the
    other, silently, and the pictures would be of hardware that is not there.
    """
    ours = {r["moref"] for r in demo.ROWS["vm"]}
    theirs = {r["moref"] for r in demo.estate_rows(demo.SECOND)["vm"]}
    assert ours and theirs
    assert not (ours & theirs), (
        "the estates now share VM morefs, so `demo.DEVICES` gives one estate's hardware "
        "to the other — it has to become per-estate before this recording can be used")


def test_no_test_names_one_estate_and_points_at_another():
    """An environment in a fixture must be one vCenter, the way a recorded one must.

    The bug this repository spent a day on was `name="cloud"` beside
    `host="vcsa.zcli-qa.zpod.io"`, and a fixture that does the same thing is where the next
    one comes from — `tests/test_config.py` had exactly that, which is where it was found.

    Only lab-shaped hosts are checked: `vcsa.<estate>.zpod.io` names its estate in the
    middle label, so the two can be compared. A host like `vcsa.invalid` or `h` names no
    estate and is what most fixtures should use when the identity is not the point.
    """
    import ast
    import re

    here = Path(__file__).resolve().parent
    wrong = []
    for source in sorted(here.glob("*.py")):
        tree = ast.parse(source.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if getattr(node.func, "attr", getattr(node.func, "id", "")) != "Environment":
                continue
            named = {kw.arg: kw.value for kw in node.keywords}
            name, host, user = (named.get("name"), named.get("host"), named.get("user"))
            if not isinstance(host, ast.Constant):
                continue
            estate = re.fullmatch(r"[^.]+\.([^.]+)\.zpod\.io", str(host.value))
            if not estate:
                continue
            if isinstance(name, ast.Constant) and estate.group(1) != str(name.value):
                wrong.append(f"{source.name}:{node.lineno}: "
                             f"{name.value!r} points at {host.value!r}")
            # The account too. `administrator@cloud.zpod.io` beside a host on `zcli-qa` is
            # the same fault in the field a reader is most likely to copy — it was in the
            # picture that teaches somebody how to register a vCenter, and it named an
            # estate the form was not pointed at.
            if isinstance(user, ast.Constant):
                domain = str(user.value).rsplit("@", 1)[-1]
                theirs = re.fullmatch(r"(?:[^.]+\.)?([^.]+)\.zpod\.io", domain)
                if theirs and theirs.group(1) != estate.group(1):
                    wrong.append(f"{source.name}:{node.lineno}: "
                                 f"{user.value!r} logs into {host.value!r}")
    assert not wrong, ("an environment named after one estate and pointed at another:\n  "
                       + "\n  ".join(wrong))


def test_no_published_picture_types_an_identity_by_hand():
    """The snapshot suite draws what the website publishes, and every environment in it is
    the one that was recorded.

    The guard above catches an `Environment(...)` naming one estate and pointing at
    another. This catches the shape it cannot see: an identity *typed* — as keystrokes into
    the environment form, as a line of a written-down probe, as a row of a log viewer. The
    quickstart's first picture had `cloud`, `vcsa.zcli-qa.zpod.io` and
    `administrator@cloud.zpod.io` in three consecutive fields, and no guard could see it
    because none of them was an argument to anything.

    `demo.ESTATE` and `demo.ACCOUNT` are what a picture uses instead: one copy of the
    identity, the one the recording carries.
    """
    import re

    source = (Path(__file__).resolve().parent / "test_tui_snapshot.py").read_text()
    code = "\n".join(line for line in source.splitlines()
                     if not line.lstrip().startswith("#"))
    typed = sorted(set(re.findall(r"administrator@[\w.-]*zpod\.io", code)))
    assert not typed, (
        "a published picture types an account rather than reading it from the recording — "
        f"use `demo.ACCOUNT`: {typed}")


def test_no_snapshot_is_taken_a_frame_early():
    """`snap_compare(press=[...])` pumps one pause per key and reads the frame that key
    *started*, not the one it finished.

    Twenty-four tests did, and under `-n auto` the difference showed as a pane beside a
    modal rendering one line further on — an intermittent failure that moves between tests
    and passes on a rerun, which is the kind nobody reads. `pressing()` presses and then
    settles. This is what stops the twenty-fifth being written the old way.
    """
    source = (Path(__file__).resolve().parent / "test_tui_snapshot.py").read_text()
    assert "press=[" not in source, (
        "a snapshot test drives the app with `press=[...]`; use `run_before=pressing(...)`, "
        "which waits for the app to go quiet after each key")


def test_the_address_the_find_shots_search_for_is_zbox_35s():
    """`find-ip` and `find-mac` type an address into a picture, and it must find something.

    The website answers "by address or MAC" on both surfaces: the palette types one and the
    CLI runs `find <it>`, and both search for `zbox-35`. They have to be the *same* address
    or the page shows one question asked two ways — which it did once, the fixture inventing
    its own MACs while the capture searched the lab's. The shots no longer carry a literal:
    `cli_shots._zbox35_identity` reads the address and MAC from the recorded estate at
    capture time. This checks that resolution finds zbox-35's real values, so a re-record
    keeps the shots current on its own and a capture is never a search that found nothing.
    """
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    from cli_shots import _zbox35_identity

    from zcli_vsphere import inventory

    session = demo.DemoSession()
    row = next(r for r in inventory.rows_for(session, "vm") if r["name"] == "zbox-35")
    address, mac = _zbox35_identity("zcli-qa")
    assert address == row.get("guest.ipAddress"), (
        f"the find shots resolve to {address}, zbox-35 answers on {row.get('guest.ipAddress')}")
    macs = inventory.macs(session).get(row["moref"], [])
    assert mac in macs, f"the find shots resolve to {mac}, zbox-35's MACs are {macs}"
