"""The two rules that only have teeth at release time, held by tests like everything else.

1. **What the tool looks like is compared between releases.** The snapshot suite guards
   each picture against the last committed one; nothing guarded the accumulated difference
   between what 0.2.5 showed a reader and what 0.3.0 shows them. `tools/svg_drift.py`
   answers that, `tests/svg_drift_plugin.py` runs it after every session, and the tests
   here fail if either stops being wired in — the failure mode of a check like this is
   that it quietly compares nothing.

2. **Every tag gets the changelog section it already has, on GitHub.** The Releases tab
   listed six versions with no notes under any of them. `tools/release_notes.py` publishes
   the section, `.github/workflows/release.yml` runs it when a tag is pushed, and the tests
   here fail if a tag exists that the changelog never described.

3. **The agent skill describes the tool that exists.** `SKILL.md` at the repository root
   is generated from the command tree by `tools/agent_skill.py`, for the same reason the
   README's command table is: by 0.2.5 sixteen commands in that hand-written table did not
   exist. A person who types a renamed command gets an error and moves on; an agent that
   reads one from a file picks something else that runs, and the wrong thing running is a
   worse ending. The test here fails when the file on disk is not what the generator
   writes.

All three are written up in AGENTS.md. These are what make them true rather than
remembered.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.unit


def _tool(name: str):
    sys.path.insert(0, str(ROOT / "tools"))
    return __import__(name)


def _in_a_git_checkout() -> bool:
    return subprocess.run(("git", "rev-parse", "--git-dir"), cwd=ROOT,
                          capture_output=True).returncode == 0


# ── rule one: the pictures are compared between releases ─────────────────────────────


def test_the_drift_check_runs_after_every_session():
    """Registered in conftest rather than behind a flag.

    Holds: AGENTS.md §The five release-time rules

    A check you have to remember to pass is a check that runs on the day you write it and
    never again, which is exactly how the pictures drifted far enough to need this.
    """
    conftest = (ROOT / "tests/conftest.py").read_text()
    assert "tests.svg_drift_plugin" in conftest, (
        "the screenshot drift plugin is no longer loaded by tests/conftest.py — "
        "every run is supposed to report what moved since the last release")

    plugin = (ROOT / "tests/svg_drift_plugin.py").read_text()
    assert "def pytest_terminal_summary" in plugin, (
        "the plugin no longer implements the hook that makes it run")
    assert "_calls_drift" in plugin and "call_drift" in plugin, (
        "the call-budget drift is no longer reported beside the pictures and the "
        "payloads — tests/test_call_budget.py fails on a rise, and this report is "
        "the sentence that explains one before the failure does")


def test_every_surface_that_ships_a_picture_still_points_at_pictures():
    """The way this check dies is silently: a directory is renamed, nothing is found, and
    it reports "unchanged" forever after. So the directories are asserted to hold SVGs.

    The set is named rather than counted because dropping one is the failure that hides:
    `docs/img/` sat outside this tool for two releases on the argument that it only copies
    the other two, and three of its copies went stale unnoticed.
    """
    svg_drift = _tool("svg_drift")

    assert {surface.key for surface in svg_drift.SURFACES} == {"tui", "cli", "readme"}, (
        "every set of committed pictures gets a section of the report — a surface that "
        "leaves this tuple stops being compared with the last release")
    for surface in svg_drift.SURFACES:
        where = ROOT / surface.directory
        assert where.is_dir(), f"{surface.label} captures are no longer at {where}"
        assert list(where.glob("*.svg")), f"no {surface.label} captures in {where}"


def test_every_capture_is_taken_at_the_one_declared_size():
    """The size of a screenshot is a decision, and it was nine of them.

    The TUI snapshots carried a default plus eight per-test overrides; the CLI shots
    carried seven widths — 100, 104, 110, 118, 120, 124, 130 — each chosen by whoever hit a
    truncation that day. The cost is invisible where they are taken and plain where they
    are read: the website scales a capture to its column, so a 150-wide shot renders in
    smaller text than the 100-wide one beside it, and the two surfaces shown side by side
    were being compared at two zoom levels.

    So both read `tools/capture_size.py`, and this fails when either grows a second
    opinion. It reads the source rather than the pictures on purpose: a literal here is the
    thing that comes back, and it comes back one test at a time.
    """
    import re

    capture_size = _tool("capture_size")

    assert isinstance(capture_size.TUI, tuple) and len(capture_size.TUI) == 2
    assert capture_size.TUI[0] == capture_size.CLI_WIDTH, (
        "the two surfaces are drawn side by side on every page of the website — one width")

    snapshots = (ROOT / "tests/test_tui_snapshot.py").read_text()
    literals = re.findall(r"terminal_size=\((\d+)[^)]*\)", snapshots)
    assert not literals, (
        f"snapshots taken at a size of their own: {literals} — "
        "the size comes from tools/capture_size.py")

    shots = _tool("cli_shots")
    widths = {shot[0]: shot[2] for shot in shots.SHOTS
              if len(shot) > 2 and isinstance(shot[2], int) and shot[2] > 20}
    assert not widths, (
        f"CLI shots carrying their own terminal width: {widths} — "
        "the width comes from tools/capture_size.py, and an exit code is what slot 2 is")


def test_a_picture_identical_to_another_one_is_still_found():
    """Two captures with the same bytes are one git blob.

    Keying the baseline off the blob's sha lost whichever name came second, and the tool
    then reported a picture that had existed for months as *added since the last release*.
    Reading every name a blob is stored under is the fix, and counting is the check: what
    git has at HEAD and what is on disk have to be the same number of pictures.
    """
    import subprocess

    if not _in_a_git_checkout():
        pytest.skip("not a git checkout")
    svg_drift = _tool("svg_drift")

    for surface in svg_drift.SURFACES:
        listing = subprocess.run(
            ("git", "ls-files", "--", surface.directory),
            cwd=ROOT, capture_output=True, text=True, check=True).stdout
        tracked = [line for line in listing.splitlines() if line.endswith(".svg")]
        found = svg_drift._pictures_at("HEAD", surface.directory)

        assert len(found) == len(tracked), (
            f"{surface.label}: git tracks {len(tracked)} captures and the baseline read "
            f"back {len(found)} — identical files sharing one blob are being dropped")


def test_a_capture_can_be_read_back_as_text():
    """The difference between "these bytes differ" and "this line moved" is the whole
    value of the report: a restyle and a screen that now says something else want
    different attention. That reading is a regex over Rich's export, so it is asserted
    against a real committed capture rather than a hand-made one."""
    svg_drift = _tool("svg_drift")

    capture = ROOT / "docs/website/assets/cli/vm-list.svg"
    lines = svg_drift.svg_to_lines(capture.read_text())

    assert lines, "a committed capture read back as no text at all"
    assert any("zcli-vsphere" in line for line in lines), (
        "the command that was run is not in the text of its own capture")


def test_two_captures_on_one_page_do_not_share_class_names():
    """Rich's class names are global — `terminal-r1` in both — so a report that puts a
    before and an after side by side has to namespace them, or the second picture is
    drawn in the first one's colours."""
    svg_drift = _tool("svg_drift")

    capture = (ROOT / "docs/website/assets/cli/vm-list.svg").read_text()
    before = svg_drift._inline(capture, "b1")
    after = svg_drift._inline(capture, "a1")

    assert "b1-terminal-" in before and "a1-terminal-" in after
    assert "b1-terminal-" not in after and "a1-terminal-" not in before
    # And nothing in the report reaches for a font over the network to draw a local diff.
    assert "@font-face" not in before


def test_a_restyle_is_told_apart_from_a_new_answer():
    svg_drift = _tool("svg_drift")
    surface = svg_drift.SURFACES[0]

    restyle = svg_drift.Change(surface, "x.svg", "changed", "a", "b", diff=[],
                               lines_changed=0)
    reworded = svg_drift.Change(surface, "y.svg", "changed", "a", "b", diff=[],
                                lines_changed=4)

    assert restyle.restyled and not reworded.restyled
    # An added picture is not a restyle of anything, whatever its line count says.
    assert not svg_drift.Change(surface, "z.svg", "added", "", "b").restyled


# ── rule two: every tag gets its changelog section on GitHub ─────────────────────────


def test_every_tag_has_a_changelog_section():
    """A tag nobody wrote a section for is a release nobody can read about.

    This is the check the publishing step would otherwise fail on, moved to where it is
    seen first — before the tag is pushed rather than after.
    """
    if not _in_a_git_checkout():
        pytest.skip("not a git checkout")
    release_notes = _tool("release_notes")
    if not release_notes.tags():
        pytest.skip("no release tags here — a shallow or tagless clone")

    gaps = release_notes.missing_sections()
    assert not gaps, ("tagged, but CHANGELOG.md never described them: "
                      + ", ".join(gaps))


def test_the_version_about_to_ship_has_a_section():
    """`__init__.py` moves with the changelog heading — the release procedure says so, and
    a bump without a section is a release whose notes would be published empty."""
    from zcli_vsphere import __version__

    release_notes = _tool("release_notes")
    assert __version__ in release_notes.sections(), (
        f"zcli_vsphere/__init__.py says {__version__}, and CHANGELOG.md has no section "
        "for it — the version and the heading are cut together")


def test_every_released_version_produces_a_note_worth_reading():
    release_notes = _tool("release_notes")
    versions = release_notes.released_versions()
    assert versions, "the changelog lists no releases"

    tags = release_notes.tags()
    for version in versions:
        notes = release_notes.notes_for(version, slug="owner/repo")
        assert len(notes) > 200, f"the note for {version} is a stub"

        # The "full changelog" link is built from the tag *before* this version, so it can
        # only be there when that tag is. Asserted against the tags that exist rather than
        # against this version's position in the changelog, because the two disagree in
        # two ordinary situations: a shallow clone that fetched none, and a repository
        # whose history has been restarted and carries one tag for nine releases. The note
        # is correct in both — it simply has nothing to point back at.
        older = [tag for tag in tags if tag != f"v{version}"]
        if release_notes._previous_tag(version, older):
            assert "compare/" in notes, (
                f"the note for {version} has no link to what changed before it")


def test_a_pushed_tag_publishes_its_notes():
    """The rule holds because a workflow does it, not because somebody remembers to.

    Holds: AGENTS.md §The five release-time rules
    """
    import yaml

    workflow = ROOT / ".github/workflows/release.yml"
    assert workflow.exists(), "nothing publishes release notes when a tag is pushed"

    # `on:` is YAML's boolean true, which is why it is looked up both ways.
    spec = yaml.safe_load(workflow.read_text())
    triggers = spec.get("on", spec.get(True, {}))
    assert "v*" in triggers["push"]["tags"], "it no longer fires on a version tag"
    assert spec["permissions"]["contents"] == "write", (
        "creating a release is a write, and the token needs to be allowed to make it")

    body = workflow.read_text()
    assert "tools/release_notes.py" in body and "--publish" in body


def test_publishing_can_never_create_a_tag():
    """`gh release create` will happily invent the tag it cannot find. Tagging is a
    deliberate act — a typo in a version string must fail, not name a commit."""
    release_notes = (ROOT / "tools/release_notes.py").read_text()
    assert '"--verify-tag"' in release_notes, (
        "release_notes.py no longer passes --verify-tag, so a mistyped version would "
        "create a tag instead of failing")


# ── rule three: the agent skill describes the tool that exists ───────────────────────


def test_the_agent_skill_is_current():
    """Generated from the command tree, so a rename cannot leave it describing `net list`.

    Holds: AGENTS.md §The five release-time rules

    Regenerating is `uv run python tools/agent_skill.py`, and it is a release step for the
    same reason the changelog is: the version it states is the version it was read from.
    """
    agent_skill = _tool("agent_skill")

    assert agent_skill.SKILL.exists(), "the agent skill is gone"
    assert agent_skill.SKILL.read_text() == agent_skill.skill(), (
        "the agent skill no longer matches the command tree — run: "
        "uv run python tools/agent_skill.py")


def test_the_skill_states_the_version_it_was_generated_from():
    from zcli_vsphere import __version__

    agent_skill = _tool("agent_skill")
    assert f"v{__version__}" in agent_skill.SKILL.read_text(), (
        f"the skill does not say it was generated from v{__version__}")


def test_no_command_is_called_safe_to_read_unless_it_exists():
    """A stale entry in either list is a claim about a command that is not there.

    The read list is the one that matters: it is what tells an agent it may run something
    without asking, so an entry that no longer maps to a real command is a licence pointing
    at nothing.
    """
    agent_skill = _tool("agent_skill")
    real = {leaf for _group, leaf in agent_skill._tree()}

    for name, listed in (("READS", agent_skill.READS),
                         ("INTERACTIVE", agent_skill.INTERACTIVE)):
        gone = sorted(listed - real)
        assert not gone, f"{name} names commands that no longer exist: {gone}"


def test_a_command_is_assumed_to_change_things_unless_it_is_listed():
    """The default has to be the safe one.

    A new read-only command misfiled as a mutation costs a `--dry-run`. A mutation misfiled
    as a read costs an estate, so the generator has no way to say "safe" implicitly.
    """
    agent_skill = _tool("agent_skill")

    assert not (agent_skill.READS & agent_skill.INTERACTIVE), (
        "a command cannot be both safe to read and one that holds the terminal")
    for leaf in ("rm", "on", "off", "clone", "deploy", "set", "add", "mount", "enter"):
        assert leaf not in agent_skill.READS, f"`{leaf}` is not a read"


# ── the working guide names generators that exist ────────────────────────────────────


def test_the_regeneration_map_names_real_generators():
    """AGENTS.md tells an agent which generator to run after which kind of change.

    A map that names a script somebody renamed is worse than no map: the agent runs
    nothing, the generated file stays stale, and the parity test it then hits says to run
    the command that does not exist.
    """
    import re

    guide = (ROOT / "AGENTS.md").read_text()
    named = sorted(set(re.findall(r"tools/([a-z_]+)\.py", guide)))

    assert named, "AGENTS.md no longer names any generator"
    missing = [name for name in named if not (ROOT / "tools" / f"{name}.py").exists()]
    assert not missing, f"AGENTS.md names generators that are not there: {missing}"


def test_the_claude_guide_defers_to_the_working_guide():
    """Two documents saying the same thing disagree by the next release. CLAUDE.md keeps
    only what is Claude-specific and points at the one that is not."""
    claude = (ROOT / "CLAUDE.md").read_text()
    assert "AGENTS.md" in claude, "CLAUDE.md no longer points at the working guide"


# ── the what's new pages ─────────────────────────────────────────────────────────────


def test_every_release_has_its_own_page():
    """The list a reader lands on, and the pages it points at, come from one source.

    A card linking to a page that was never built is a dead link in the published bundle,
    where there is no server to give a 404 and the router silently falls back to the front
    page instead.
    """
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    from site_data import MAIN_SLUG, PAGES, RELEASES, release_slug

    slugs = {page.slug for page in PAGES}
    assert MAIN_SLUG in slugs, "the current-main page is gone"
    for release in RELEASES:
        assert release_slug(release.version) in slugs, (
            f"v{release.version} has no page of its own")

    children = {page.slug for page in PAGES if page.parent == "changelog"}
    assert children == {MAIN_SLUG} | {release_slug(r.version) for r in RELEASES}, (
        "the Changelog rail and the release list disagree")


def test_the_release_gallery_shows_what_that_release_changed():
    """The gallery is the drift between a release and the one before it.

    Read from git rather than curated, so it cannot describe a picture that did not move —
    and capped, because 99 captures moved between 0.2.5 and 0.3.0 and a page carrying all
    of them is a page nobody reaches the end of.
    """
    import sys

    if not _in_a_git_checkout():
        pytest.skip("not a git checkout")
    sys.path.insert(0, str(ROOT / "tools"))
    import build_site
    from site_data import RELEASES

    svg_drift = _tool("svg_drift")
    if not svg_drift.release_tags():
        pytest.skip("no release tags here")

    newest = RELEASES[0].version
    picks = build_site._gallery_picks(build_site._drift_for(newest))
    for surface, changes in picks:
        assert len(changes) <= build_site.GALLERY_PER_SURFACE, (
            f"{surface.label} shows {len(changes)} captures, over the cap")
        for change in changes:
            assert change.after, "a gallery card with no picture in it"
            assert change.status in ("added", "changed")


def test_a_release_gallery_never_shows_the_same_picture_twice():
    """`docs/img/` holds copies of pictures the gallery already shows.

    It joined the drift report so that a copy left behind by a regeneration is caught —
    three had been. The gallery is the other kind of page: a reader looking at what a
    release changed on screen, given `mount` and then the README's copy of `mount`, learns
    that the row is skippable. So a derived surface is compared and not re-shown, and this
    is the test that keeps the two questions apart when a fourth surface arrives.
    """
    import sys

    if not _in_a_git_checkout():
        pytest.skip("not a git checkout")
    sys.path.insert(0, str(ROOT / "tools"))
    import build_site

    svg_drift = _tool("svg_drift")
    derived = [surface for surface in svg_drift.SURFACES if surface.derived]
    assert derived, ("no surface is marked derived — `docs/img/` is a copy of the other "
                     "two and the gallery would show every one of its pictures twice")

    for tag in svg_drift.release_tags():
        picks = build_site._gallery_picks(build_site._drift_for(tag))
        shown = [surface for surface, _changes in picks]
        assert not [surface for surface in shown if surface.derived], (
            f"{tag}'s gallery shows a derived surface — the same screens the rows above "
            "it already show")


def test_the_first_release_has_no_gallery_rather_than_an_empty_one():
    """There is nothing before the first tag to compare it with, and the page says so."""
    import sys

    if not _in_a_git_checkout():
        pytest.skip("not a git checkout")
    sys.path.insert(0, str(ROOT / "tools"))
    import build_site

    svg_drift = _tool("svg_drift")
    tags = svg_drift.release_tags()
    if not tags:
        pytest.skip("no release tags here")

    first = tags[0].removeprefix("v")
    assert build_site._drift_for(first) is None, (
        f"{tags[0]} is the first release and has nothing to be compared against")
    assert build_site.gallery_html(first, "x") == "", "an empty gallery was drawn anyway"


# ── the design files ─────────────────────────────────────────────────────────────────


def test_the_design_files_are_all_there_and_linked():
    """Three files, and each pointing at the others.

    The look and feel is the thing most easily undone by somebody working on something
    else — a `Checkbox` reached for mid-task, unstyled because the task was about
    something else. That has happened three times. These files are the answer, and a
    broken link between them is the answer going unread.
    """
    # `design/`, not `docs/`: `docs/` in this repository is generated output that nobody
    # may hand-edit, and it is excluded from the sdist. The spec is source.
    design = ROOT / "design"
    shared, tui, cli = (design / "README.md", design / "tui.md", design / "cli.md")
    for path in (shared, tui, cli):
        assert path.exists(), f"design/{path.name} is gone"
    assert not list((ROOT / "docs").glob("DESIGN*")), (
        "a design file is back under docs/, where nothing is meant to be hand-written")

    body = shared.read_text()
    assert "tui.md" in body and "cli.md" in body, (
        "design/README.md no longer points at the two catalogues")
    for path in (tui, cli):
        assert "README.md" in path.read_text(), (
            f"design/{path.name} no longer points back at the shared rules")

    for guide in ("AGENTS.md", "CLAUDE.md"):
        assert "design/" in (ROOT / guide).read_text(), (
            f"{guide} no longer sends anybody to the design spec")


def test_every_named_ui_element_is_defined_once():
    """The vocabulary is only worth having if a name means one thing.

    Two files, one namespace: an element named in both would be two definitions of one
    word, which is how "panel" comes to mean the modal in one conversation and the actions
    column in the next.

    Five are exempt, and deliberately. `zcli_section`, `zcli_row`, `zcli_bar` and
    `zcli_chip` are one function in `pageview.py` drawing both surfaces, so each catalogue
    describes what that one thing has to do on its own surface. `zcli_shield` is the same
    argument one layer up: not one draw function but one guard — every surface reads
    `ops.protection_of` and draws the same identity in its own idiom (a Rich `Panel` on the
    CLI, a chip and greyed verbs in the TUI), so the two catalogues cannot invent two
    shields. That is the project's whole argument — the same question, either way — and the
    exemption is a closed list rather than a licence, so a sixth name cannot quietly join it.
    """
    import re

    shared = {"zcli_section", "zcli_row", "zcli_bar", "zcli_chip", "zcli_shield"}
    design = ROOT / "design"

    defined: dict[str, list[str]] = {}
    for name in ("tui.md", "cli.md"):
        # `##` for the frame's parts, `###` for what goes inside a panel.
        for element in re.findall(r"^#{2,3} `(zcli_[a-z_]+)`",
                                  (design / name).read_text(), re.M):
            defined.setdefault(element, []).append(name)

    twice = {name: where for name, where in defined.items()
             if len(where) > 1 and name not in shared}
    assert not twice, f"defined in both catalogues, and not one of the shared four: {twice}"

    missing = sorted(shared - set(defined))
    assert not missing, f"named as shared in design/README.md but defined nowhere: {missing}"

    assert len(defined) > 20, f"only {len(defined)} elements named — is the walk working?"
    # And every one of them is drawn in a wireframe, or referred to again — a name with a
    # section and no picture is a name nobody can point at.
    wireframes = (design / "tui.md").read_text() + (design / "cli.md").read_text()
    undrawn = [name for name in defined if wireframes.count(name) < 2]
    assert not undrawn, f"named but never drawn or referred to again: {sorted(undrawn)}"
