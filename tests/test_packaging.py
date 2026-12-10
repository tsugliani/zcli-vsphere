"""The two entry points must agree about their dependencies.

pyproject.toml is authoritative and the PEP 723 block duplicates it by necessity. This is
the only thing stopping the packaged install and the zero-install script from drifting
apart, so it ships with the skeleton rather than later.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.unit


def _pep723_block(text: str) -> dict:
    match = re.search(r"^# /// script\n(.*?)^# ///$", text, re.M | re.S)
    assert match, "zcli-vsphere.py has no PEP 723 script block"
    body = "".join(
        line[2:] if line.startswith("# ") else line[1:]
        for line in match.group(1).splitlines(keepends=True)
    )
    return tomllib.loads(body)


def _names(specs: list[str]) -> set[str]:
    return {re.split(r"[<>=!~\[]", spec, maxsplit=1)[0].strip() for spec in specs}


def test_dependency_lists_match():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    script = _pep723_block((ROOT / "zcli-vsphere.py").read_text())

    assert _names(script["dependencies"]) == _names(project["dependencies"]), (
        "zcli-vsphere.py and pyproject.toml declare different dependencies"
    )
    assert script["requires-python"] == project["requires-python"]


def test_console_script_target_is_importable():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    target = project["scripts"]["zcli-vsphere"]
    module, _, attr = target.partition(":")
    imported = __import__(module, fromlist=[attr])
    assert callable(getattr(imported, attr))


def test_version_is_single_sourced():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    # The readme is dynamic too, but only so a hook can rewrite its links: still one file.
    assert "version" in project["project"]["dynamic"]
    assert "version" not in project["project"]
    assert project["tool"]["hatch"]["version"]["path"] == "zcli_vsphere/__init__.py"


@pytest.mark.slow
def test_the_built_wheel_installs_and_runs(tmp_path):
    """Building and importing are not the same as installing and running.

    Every other test in this file runs against the checkout, where `zcli_vsphere` is
    importable because the working directory says so. This builds the artefact a user
    actually gets, installs it into an empty environment, and runs the console script from
    outside the repository — which is the only way to catch a missing package in
    `[tool.hatch.build]`, an entry point pointing at a function that moved, or a dependency
    that is imported but never declared.

    Marked slow and excluded from the default run: it builds a wheel. CI runs it on every
    push, which is where it belongs — see `.github/workflows/ci.yml`.
    """
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    dist = tmp_path / "dist"
    venv = tmp_path / "venv"

    def run(*args, **kw):
        return subprocess.run(args, capture_output=True, text=True, check=False, **kw)

    built = run("uv", "build", "--out-dir", str(dist), cwd=root)
    assert built.returncode == 0, built.stderr
    wheels = list(dist.glob("*.whl"))
    assert wheels, f"no wheel produced: {built.stdout}"

    # The check the release job runs before `uv publish`, on the real build: no lab
    # credentials in the sdist, no relative link in the README PyPI shows.
    from zcli_vsphere import __version__
    checked = run(sys.executable, str(root / "tools/check_dist.py"), str(dist),
                  "--version", __version__)
    assert checked.returncode == 0, checked.stderr

    assert run("uv", "venv", str(venv)).returncode == 0
    env = {**os.environ, "VIRTUAL_ENV": str(venv)}
    installed = run("uv", "pip", "install", str(wheels[0]), env=env)
    assert installed.returncode == 0, installed.stderr

    script = venv / ("Scripts/zcli-vsphere.exe" if sys.platform == "win32"
                     else "bin/zcli-vsphere")
    assert script.exists(), f"the console script was not installed: {sorted(venv.iterdir())}"

    # From outside the checkout, so nothing on the path can stand in for the wheel.
    shown = run(str(script), "--version", cwd=tmp_path)
    assert shown.returncode == 0, shown.stderr
    assert "zcli-vsphere" in shown.stdout

    # And a command that touches the config, the log and the release cache — the paths
    # that differ between a checkout and an installed package.
    doctor = run(str(script), "--json", "doctor", cwd=tmp_path,
                 env={**env, "ZCLI_VSPHERE_CONFIG_DIR": str(tmp_path / "cfg"),
                      "ZCLI_VSPHERE_STATE_DIR": str(tmp_path / "state")})
    assert doctor.returncode == 0, doctor.stderr
    assert json.loads(doctor.stdout)["version"]["zcli-vsphere"]


def test_every_glyph_the_app_draws_is_in_the_embedded_font():
    """The published pages carry their own font, subsetted to 9 KB.

    That subset was cut by hand once, and the cost was invisible: a thirteenth object type
    meant its icon rendered as a box for every reader of the website while looking correct
    in the terminal of whoever added it. The vCenter type shipped with *no* icon because of
    it. Private-use codepoints are the ones that matter — no system font has a fallback for
    them, so a missing one is a box and not a slightly different shape.

    Regenerate with:  uv run --with fonttools --with brotli python tools/subset_font.py
    """
    from fontTools.ttLib import TTFont

    from zcli_vsphere.objects import TYPES

    root = Path(__file__).resolve().parent.parent
    embedded = set(TTFont(root / "zcli_vsphere/assets/mono-nf.woff2").getBestCmap())

    missing = {
        spec.tag: f"U+{ord(spec.icon):04X}"
        for spec in TYPES.values()
        if spec.icon and ord(spec.icon) not in embedded
    }
    assert not missing, (
        f"type icons missing from the embedded font: {missing} — "
        "run tools/subset_font.py, then rebuild the pages"
    )

    # And every other glyph any committed capture draws. The registries above only know
    # what somebody put in a registry: `⏎` in every pane footer, `‹ ›` between wizard steps
    # and `◐` on a host in maintenance are literals where they are drawn, so all three were
    # absent from the subset for as long as it has existed and fell back to whatever
    # monospace the reader had — a footer's return symbol in a different face from the
    # words beside it. A picture is what the app drew, so the pictures are the source.
    import re

    from tools.subset_font import NOT_IN_ANY_NERD_FONT

    drawn: set[int] = set()
    for directory in ("tests/__snapshots__/test_tui_snapshot", "site/website/assets/cli"):
        for path in sorted((root / directory).glob("*.svg")):
            for run in re.findall(r"<text[^>]*>(.*?)</text>", path.read_text(), re.S):
                drawn.update(ord(ch) for ch in run
                             if ord(ch) >= 0x20 and ch not in "<>&;#")

    absent = sorted(drawn - embedded - NOT_IN_ANY_NERD_FONT)
    assert not absent, (
        "glyphs the captures draw that the embedded font has no answer for: "
        f"{[f'U+{point:04X} {chr(point)!r}' for point in absent]} — "
        "run tools/subset_font.py, then rebuild the pages")


def test_the_embedded_font_carries_its_own_licence():
    """The font's licence asks that every copy of it contain its copyright and licence.

    The project is MIT; this 9 KB subset of Maple Mono NF is the one third-party file in
    the package, and it travels inside every picture `--svg` writes, the README's and the
    website's — far from the FONT-LICENSE.txt that sits beside it in the package. It used
    to lose both with the rest of its name table. They are in its own name fields now, in
    that file's words, and every copy a committed picture or page carries is that copy.

    Regenerate with:  uv run --with fonttools --with brotli python tools/subset_font.py
    """
    import base64
    import io
    import re

    from fontTools.ttLib import TTFont

    from tools.subset_font import NOTICE

    root = Path(__file__).resolve().parent.parent
    shipped = (root / "zcli_vsphere/assets/mono-nf.woff2").read_bytes()
    names = TTFont(io.BytesIO(shipped))["name"]
    assert {key: names.getDebugName(key) for key in NOTICE} == NOTICE, (
        "the embedded font has lost its copyright or licence — run tools/subset_font.py")

    licence = (root / "zcli_vsphere/assets/FONT-LICENSE.txt").read_text()
    copyright_line = NOTICE[0].split(" Icons:")[0].removesuffix(".")
    assert copyright_line in licence, "the font and FONT-LICENSE.txt name different authors"
    assert "SIL Open Font License, Version 1.1" in licence and "CC BY 4.0" in licence

    face = re.compile(r"font-family:'zmono';src:url\(data:font/woff2;base64,([A-Za-z0-9+/=]+)\)")
    stale = sorted(
        str(path.relative_to(root))
        for pattern in ("*.svg", "*.html", "*.css")
        for path in (root / "site").rglob(pattern)
        if any(base64.b64decode(match) != shipped
               for match in face.findall(path.read_text(errors="replace"))))
    assert not stale, (
        f"{len(stale)} picture(s) or page(s) carry an older copy of the font, e.g. "
        f"{stale[:3]} — rebuild them (AGENTS.md §1)")


def test_the_python_versions_are_claimed_in_one_voice():
    """Three places say which Pythons this runs on, and they were free to disagree.

    `requires-python` is what a resolver enforces, the classifiers are what PyPI shows,
    and the CI matrix is the only one of the three that is *tested*. A classifier for a
    version nothing runs is the same kind of claim the Windows classifier used to make.
    """
    import tomllib
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]

    claimed = {line.rsplit(" :: ", 1)[1] for line in project["classifiers"]
               if line.startswith("Programming Language :: Python :: 3.")}
    workflow = (root / ".github/workflows/ci.yml").read_text()
    matrix = re.search(r'^\s*python:\s*\[(.*?)\]', workflow, re.M)
    assert matrix, "the CI matrix no longer lists its Python versions where this can read them"
    tested = {value.strip().strip('"\'') for value in matrix.group(1).split(",")}

    assert claimed == tested, (
        f"the classifiers claim {sorted(claimed)} and CI runs {sorted(tested)}")

    floor = project["requires-python"].lstrip(">=~ ")
    assert floor in tested, f"requires-python is {floor}, which nothing in CI runs"
    assert floor == min(tested, key=lambda v: [int(part) for part in v.split(".")]), \
        f"CI runs {sorted(tested)}, so requires-python should be the lowest of them"


def test_the_readme_badge_states_the_real_test_count():
    """A badge is a claim with a number in it, and this one was two hundred tests stale.

    The pages that state counts are generated from `tools/testcount.py`; the badge was
    typed once and then left, which is exactly the failure mode counting them was meant
    to end.
    """
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(root / "tools"))
    from testcount import counts

    badge = re.search(r"tests-(\d+)%20unit%20%C2%B7%20(\d+)%20screens",
                      (root / "README.md").read_text())
    assert badge, "the README no longer carries a test badge in the shape this reads"

    snapshots = len(list((root / "tests/__snapshots__/test_tui_snapshot").glob("*.svg")))
    assert int(badge.group(1)) == counts()["unit"], (
        f"the badge says {badge.group(1)} unit tests, there are {counts()['unit']}")
    assert int(badge.group(2)) == snapshots, (
        f"the badge says {badge.group(2)} screens, there are {snapshots}")


def test_the_package_needs_nothing_but_pip():
    """Asked whether this only works because of uv and PEP 723. It does not.

    The project is plain hatchling with a console script, so `pip install` into a venv is
    the ordinary path and `uv` is a convenience. The single-file `zcli-vsphere.py` with its
    PEP 723 header is a *second* way in, kept in lockstep by the test above — not the
    mechanism.

    What this pins is the part that would break a PyPI upload: the entry point, and an
    sdist that does not carry the generated website. `site/` is ten megabytes of inlined
    SVG that nobody installing this needs.
    """
    import tomllib
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    data = tomllib.loads((root / "pyproject.toml").read_text())

    assert data["build-system"]["build-backend"] == "hatchling.build"
    assert data["project"]["scripts"]["zcli-vsphere"] == "zcli_vsphere.cli:main", (
        "the console script is how anybody who pip-installed this runs it")
    assert "uv" not in data["project"].get("dependencies", []), "a dependency on the runner"

    sdist = data["tool"]["hatch"]["build"]["targets"]["sdist"]
    assert not any(path.split("/")[0] in ("site", "docs", "runs", ".claude")
                   for path in sdist["only-include"]), (
        "the sdist would carry the generated website, scratch, or local settings")
    for secret in ("tests/lab.toml", "tools/lab_setup.py"):
        assert secret in sdist["exclude"], f"the sdist would publish {secret}'s credentials"

    # And the readme the upload renders from is the one in the repository, through the
    # hook that makes its links absolute.
    assert "readme" in data["project"]["dynamic"]
    hook = data["tool"]["hatch"]["metadata"]["hooks"]["fancy-pypi-readme"]
    assert [fragment["path"] for fragment in hook["fragments"]] == ["README.md"]
    assert (root / "README.md").exists()


def _check_dist():
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    import check_dist

    return check_dist


def test_the_readme_pypi_shows_has_no_relative_link():
    """PyPI has no repository to resolve `site/img/explorer.svg` against: every picture in
    the README was a broken image there and every link a 404, twenty-five of them. The
    hook in `pyproject.toml` rewrites them at build time; this applies its substitutions
    the way it does and checks with the release check's own pattern, without a build."""
    data = tomllib.loads((ROOT / "pyproject.toml").read_text())
    readme = (ROOT / "README.md").read_text()
    for sub in data["tool"]["hatch"]["metadata"]["hooks"]["fancy-pypi-readme"]["substitutions"]:
        readme = re.sub(sub["pattern"], sub["replacement"], readme)

    left = sorted(set(_check_dist().RELATIVE.findall(readme)))
    assert not left, f"still relative on PyPI: {left}"
    assert "https://raw.githubusercontent.com/tsugliani/zcli-vsphere/main/site/img/" in readme


def test_the_release_check_refuses_what_must_stay_home(tmp_path):
    """`tools/check_dist.py` is the last look before PyPI, where a version cannot be
    uploaded twice. The first sdist built carried `tests/lab.toml`, `tools/lab_setup.py`
    and `.claude/settings.local.json`; this is that sdist, in miniature."""
    import io
    import tarfile
    import zipfile

    def build(sdist_files, readme, version="1.0", carried=True):
        dist = tmp_path / version
        dist.mkdir()
        with tarfile.open(dist / f"zcli_vsphere-{version}.tar.gz", "w:gz") as tar:
            for name in sdist_files:
                info = tarfile.TarInfo(f"zcli_vsphere-{version}/{name}")
                tar.addfile(info, io.BytesIO(b""))
        with zipfile.ZipFile(dist / f"zcli_vsphere-{version}-py3-none-any.whl", "w") as whl:
            whl.writestr(f"zcli_vsphere-{version}.dist-info/METADATA",
                         f"Metadata-Version: 2.4\nName: zcli-vsphere\n\n{readme}")
            for name in _check_dist().CARRIED if carried else ():
                whl.writestr(name, b"")
        return dist

    check = _check_dist().check
    clean = build(["zcli_vsphere/__init__.py", "tests/test_cli.py"],
                  '<img src="https://example.org/a.svg"> [x](https://example.org) [y](#z)')
    assert check(clean, "1.0") == []
    assert check(clean, "1.1"), "a tag naming another version went through"

    leaky = build(["tests/lab.toml", "tools/lab_setup.py", ".claude/settings.local.json",
                   "tests/live.local.toml", "site/img/a.png", "zcli_vsphere/cli.py"],
                  '<img src="site/img/a.svg"> [d](design/README.md)', version="2.0")
    problems = "\n".join(check(leaky, "2.0"))
    for name in ("tests/lab.toml", "tools/lab_setup.py", ".claude/settings.local.json",
                 "tests/live.local.toml", "site/img/a.png", 'src="site/img/a.svg"',
                 "](design/README.md)"):
        assert name in problems, f"{name} was not refused"
    assert "zcli_vsphere/cli.py" not in problems

    # And a wheel without the font `--svg` embeds: every export would fail, and no test run
    # from a checkout — where the file is on disk — would notice.
    fontless = build(["zcli_vsphere/__init__.py"], "fine", version="3.0", carried=False)
    problems = "\n".join(check(fontless, "3.0"))
    assert "zcli_vsphere/assets/mono-nf.woff2" in problems, "a wheel without the font went through"


def test_the_lab_setup_spec_is_coherent():
    """`tools/lab_setup.py` rebuilds the standing test objects after an env reset. The
    orchestration needs a live vCenter, but the spec it drives is pure data and worth
    pinning: unique names and addresses, well-formed data sets, and the vApp members
    naming the vApp the run creates."""
    import sys

    if not (ROOT / "tools/lab_setup.py").exists():
        pytest.skip("the sdist leaves tools/lab_setup.py out: it holds the lab's credentials")
    sys.path.insert(0, str(ROOT / "tools"))
    import lab_setup

    names = [vm.name for vm in lab_setup.VMS]
    assert len(names) == len(set(names)), "two VMs share a name in the spec"

    octets = [vm.octet for vm in lab_setup.VMS]
    assert len(octets) == len(set(octets)), "two VMs share an address in the spec"
    assert all(1 < o < 255 for o in octets), "an octet is out of range"

    for vm in lab_setup.VMS:
        # The upper bound is the guard that matters: `--memory` takes gigabytes, and a
        # bare `4096` meant to be megabytes once set a VM to 4 TB and thrashed a host into
        # the ground. A zbox is a 2-4 GB box; anything past 64 is a unit slip, not a spec.
        assert 1 <= vm.cpu <= 16, f"{vm.name} has an implausible CPU count"
        assert 1 <= vm.mem_gb <= 64, f"{vm.name} has an implausible memory size (GB)"
        if vm.vapp is not None:
            assert vm.vapp == lab_setup.VAPP, (
                f"{vm.name} names a vApp the run does not create: {vm.vapp}")
        for entry in vm.datasets:
            assert len(entry) == 6, f"{vm.name} has a malformed data-set row: {entry}"
            _ds, _key, _value, host_access, guest_access, _desc = entry
            assert host_access in ("NONE", "READ_ONLY", "READ_WRITE")
            assert guest_access in ("NONE", "READ_ONLY", "READ_WRITE")

    # The template it clones from is the one the lab config catalogues.
    lab = tomllib.loads((ROOT / "tests" / "lab.toml").read_text())
    assert lab["env"]["zcli-qa"]["template"]["name"] == lab_setup.TEMPLATE
