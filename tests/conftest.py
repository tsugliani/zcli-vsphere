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
def no_network(request, monkeypatch):
    """`unit: no network, pure functions` — enforced rather than declared and hoped for.

    The marker has said this since the first commit. It was not true: `ReleaseScreen`
    fetches on mount when nothing is cached, and in a test nothing is ever cached, so
    opening that pane called virten.net for real. Nothing failed — which is the problem.
    The call was made on a worker thread that outlived the test, `lifecycle.save` resolves
    the config directory when it *writes*, and the feed landed in whichever test happened
    to be running by then. What that looked like from the outside was a snapshot failing at
    random, in a different test each time, months after the code that caused it was written.

    So it is a rule with teeth now. A new network call fails in the test that makes it,
    naming itself, instead of becoming somebody's flake later.

    Blocked at `connect` rather than at socket creation: libraries make sockets they never
    use, and the honest line is the one where a packet would leave. `AF_UNIX` is left alone
    — it is not a network — and the two markers that are *about* reaching something keep
    their sockets.
    """
    if request.node.get_closest_marker("live") or request.node.get_closest_marker("vcsim"):
        return

    import socket

    def refuse(where):
        def blocked(self, address, *args, **kwargs):
            if getattr(self, "family", None) == getattr(socket, "AF_UNIX", object()):
                return original[where](self, address, *args, **kwargs)
            raise RuntimeError(
                f"the unit suite is hermetic and something called socket.{where}"
                f"({address!r}) — mock the client, or mark the test `vcsim` or `live`")

        return blocked

    original = {"connect": socket.socket.connect, "connect_ex": socket.socket.connect_ex}
    monkeypatch.setattr(socket.socket, "connect", refuse("connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", refuse("connect_ex"))

    def no_lookup(host, *args, **kwargs):
        raise RuntimeError(
            f"the unit suite is hermetic and something resolved {host!r} — mock the "
            "client, or mark the test `vcsim` or `live`")

    monkeypatch.setattr(socket, "getaddrinfo", no_lookup)
    monkeypatch.setattr(socket, "create_connection", no_lookup)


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

    # The two things in this app that go to somewhere other than a vCenter. `ReleaseScreen`
    # fetches on mount when nothing is cached — and in a test *nothing is ever cached*, the
    # config directory being new every time — so opening that pane made a real HTTPS call
    # to virten.net on a worker thread. The suite says it is hermetic in its first line and
    # was not.
    #
    # Worse than the call was where the answer landed. The thread outlives the test that
    # started it, `lifecycle.save` asks for the config directory when it *writes*, and by
    # then the variable above points at whichever test is running now. So a later test read
    # a release feed it had never seeded, its host page said `newest build on its release
    # line · release data 4s ago` where the picture says `no release data`, and which test
    # that hit depended on the network and the scheduler. Three different snapshots failed
    # that way across a morning of runs.
    #
    # Tests that want a feed seed one — `_seed_release_feeds` — which is both hermetic and
    # a truer test, since it fixes the content instead of asking the internet for it.
    def _no_network(*args, **kwargs):
        raise RuntimeError(
            "the unit suite is hermetic: seed a feed rather than fetching one")

    monkeypatch.setattr(lifecycle, "refresh", _no_network)
    monkeypatch.setattr(lifecycle, "refresh_all", _no_network)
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
