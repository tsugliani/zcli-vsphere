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
    assert project["project"]["dynamic"] == ["version"]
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
    embedded = set(TTFont(root / "tools/assets/mono-nf.woff2").getBestCmap())

    missing = {
        spec.tag: f"U+{ord(spec.icon):04X}"
        for spec in TYPES.values()
        if spec.icon and ord(spec.icon) not in embedded
    }
    assert not missing, (
        f"type icons missing from the embedded font: {missing} — "
        "run tools/subset_font.py, then rebuild the pages"
    )
