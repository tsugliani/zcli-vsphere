"""Shared fixtures. The default run is hermetic: no network, no real config."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from zcli_vsphere import lifecycle

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def pytest_addoption(parser):
    parser.addoption(
        "--live-e2e",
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


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    """Run the end-to-end tier serially, overriding the ``-n auto`` in ``addopts``.

    Its tests create and destroy objects a run-prefix cannot isolate — templates, folders,
    vApps, a datastore's mount on a host — shared lab state that only one test may hold at
    a time. Two xdist workers running them at once tear down each other's morefs, which
    surfaces as ``ManagedObjectNotFound`` on whichever test was mid-flight. So whenever
    ``--live-e2e`` is passed, force serial. xdist registers its worker session from a
    ``trylast`` ``pytest_configure`` and skips it when ``dist`` is ``no``; this runs
    ``tryfirst``, so setting the options here lands before that decision.
    """
    if config.getoption("--live-e2e", default=False) and config.pluginmanager.hasplugin("xdist"):
        config.option.numprocesses = 0
        config.option.dist = "no"


# Live fixtures live in their own module so the default (unit) run never imports pyvmomi
# machinery it does not need. The drift plugin is loaded here rather than left to a flag,
# because a check nobody remembers to pass is a check nobody runs — see AGENTS.md.
pytest_plugins = ["tests.conftest_live", "tests.svg_drift_plugin"]


@pytest.fixture(autouse=True)
def forget_release_feeds():
    """`lifecycle` memoises the parsed feed per product, in module state. Clear it.

    The memo is keyed by the file's mtime and size so that one test's feed cannot answer
    for the next — which works while the feed comes from a file. It does not when a test
    patches `lifecycle.load`: `tests/test_cli_commands.py` hands back a one-release feed to
    prove that `lifecycle` renders one, and at that moment the config directory holds no
    feed at all. So the memo learns `(0.0, 0)` — the stamp meaning *no file* — pointing at
    real content. The patch is undone when that test ends; the memo entry is not, and every
    later test in the same worker whose directory is also empty gets a hit.

    What that looked like was a snapshot failing roughly once in eight runs, in a different
    test each time, never alone and never single-threaded: a host page carrying `update:
    newest build on its release line` and a `release data 4s ago` line that pushed every
    section below it down by one. Which test it hit depended on which tests xdist put in
    the same worker, which is decided per run.

    Cleared before and after, so a test cannot inherit a memo or leave one.
    """
    lifecycle.forget()
    yield
    lifecycle.forget()


@pytest.fixture(autouse=True)
def isolated_config(request, tmp_path, monkeypatch):
    """Never touch the operator's real config, even by accident.

    Live tests are exempt: they need the registered environment, and their own guards
    (allow-list plus name prefix) are what keeps them safe.
    """
    # The terminal's opinions stay outside for every tier. FORCE_COLOR reaches Rich ahead
    # of its tty check, so a shell profile that exports it laces every captured output
    # with ANSI — fourteen substring assertions failed as "the command broke" when the
    # command was fine and the colour was new. COLUMNS is read even when stdout is a
    # pipe, so an inherited width (or a shell that exports 0) rewraps what a test reads.
    for var in ("FORCE_COLOR", "NO_COLOR", "CLICOLOR", "CLICOLOR_FORCE",
                "COLUMNS", "LINES"):
        monkeypatch.delenv(var, raising=False)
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


# How finely Textual samples wall clock against process time to decide an app has gone
# idle. Its own default is 20 ms, and that is a *floor* under every `pilot.pause()` — the
# call sleeps for it whether the app is working or has been finished for a while. This
# suite makes about three thousand of those, so the constant is worth roughly forty per
# cent of the three TUI files, and five milliseconds still tells a working process from a
# sleeping one at this size.
#
# A test that genuinely needs the coarser sampler asks for it by name:
#
#     @pytest.mark.idle_granularity(0.02)
#
# Nothing does today. The one test that failed at five was not measuring idleness at all:
# it waited `for _ in range(200)` for a worker that sleeps 0.4 s between polls, which is a
# wall-clock budget written in pauses — four seconds at 20 ms and one at five. It waits on
# a deadline now, and passes at either value.
IDLE_GRANULARITY = 0.005


@pytest.fixture(autouse=True)
def idle_granularity(request, monkeypatch):
    """Set Textual's idle-detection granularity for the duration of one test.

    Read through `hasattr` because it is a private constant of somebody else's package: if
    a future Textual renames it, this suite gets slower rather than broken.
    """
    try:
        import textual._wait as textual_wait
    except ImportError:  # a run with no TUI tests in it
        yield
        return
    if not hasattr(textual_wait, "SLEEP_GRANULARITY"):
        yield
        return

    marker = request.node.get_closest_marker("idle_granularity")
    seconds = marker.args[0] if marker and marker.args else IDLE_GRANULARITY
    monkeypatch.setattr(textual_wait, "SLEEP_GRANULARITY", seconds)
    # And the budget with it. Textual derives `SLEEP_IDLE = SLEEP_GRANULARITY / 20` once,
    # at import, and `wait_for_idle` calls an app idle when it burned less than that much
    # CPU in a window of the first. Moving one and not the other changes the *ratio*: at
    # 5 ms against the untouched 1 ms budget, "not working" would mean under 20% of a core
    # rather than under 5% — four times more willing to call a busy app idle, which is the
    # direction that produces flakes rather than speed.
    if hasattr(textual_wait, "SLEEP_IDLE"):
        monkeypatch.setattr(textual_wait, "SLEEP_IDLE", seconds / 20.0)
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
