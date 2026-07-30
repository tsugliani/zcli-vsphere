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
