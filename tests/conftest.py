"""Shared fixtures. The default run is hermetic: no network, no real config."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def pytest_addoption(parser):
    parser.addoption(
        "--live-mutating",
        action="store_true",
        default=False,
        help="Allow live tests that create, change or delete objects.",
    )
    parser.addoption(
        "--live-keep",
        action="store_true",
        default=False,
        help="Leave created objects behind for inspection instead of tearing them down.",
    )


# Live fixtures live in their own module so the default (unit) run never imports pyvmomi
# machinery it does not need. The drift plugin is loaded here rather than left to a flag,
# because a check nobody remembers to pass is a check nobody runs — see AGENTS.md.
pytest_plugins = ["tests.conftest_live", "tests.svg_drift_plugin"]


@pytest.fixture(autouse=True)
def isolated_config(request, tmp_path, monkeypatch):
    """Never touch the operator's real config, even by accident.

    Live tests are exempt: they need the registered environment, and their own guards
    (allow-list plus name prefix) are what keeps them safe.
    """
    if request.node.get_closest_marker("live"):
        yield
        return
    monkeypatch.setenv("ZCLI_VSPHERE_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("ZCLI_VSPHERE_CACHE_DIR", str(tmp_path / "cache"))
    # The log sink too, or a test that configures logging appends to the
    # operator's own rotating log.
    monkeypatch.setenv("ZCLI_VSPHERE_STATE_DIR", str(tmp_path / "state"))
    for var in list(os.environ):
        if var.startswith("ZCLI_VSPHERE_") and var not in (
            "ZCLI_VSPHERE_CONFIG_DIR",
            "ZCLI_VSPHERE_CACHE_DIR",
            "ZCLI_VSPHERE_STATE_DIR",
            "ZCLI_VSPHERE_TEST_ENV",
        ):
            monkeypatch.delenv(var, raising=False)
    yield


@pytest.fixture
def demo_session():
    from zcli_vsphere.demo import DemoSession

    return DemoSession()


@pytest.fixture
def light_theme():
    """Draw this test in the light palette, and put the dark one back afterwards.

    The palette is module state — every call site reads `theme.X` at draw time, which is
    what makes switching possible at all — so a test that switches and does not restore
    hands the next test a light-themed app and an image diff nobody asked for.
    """
    from zcli_vsphere import render, theme

    theme.use("light")
    render.forget_console()
    try:
        yield
    finally:
        theme.use("dark")
        render.forget_console()
