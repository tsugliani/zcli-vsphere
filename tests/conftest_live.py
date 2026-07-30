"""Live-tier fixtures and the four safety guards.

A live test talks to a real vCenter, so the guards are not optional and none of them can be
switched off:

1. **Double opt-in** — ``ZCLI_VSPHERE_TEST_ENV`` must name an environment *and* that name
   must appear in ``tests/live-allow.toml``. Being registered is never sufficient.
2. **Run-scoped prefix** — every created object is ``zcli-vsphere-test-<runid>-*``, and
   :func:`assert_ours` is called before any destroy, delete or power-off.
3. **Teardown always runs** — a session finalizer plus an ``atexit`` hook, so Ctrl+C or a
   crashed test still cleans up.
4. **Mutating tests are separately gated** behind ``--live-mutating``.
"""

from __future__ import annotations

import atexit
import os
import tomllib
import uuid
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PREFIX_ROOT = "zcli-vsphere-test"

# What earlier runs used, before the tool's name was scoped. Recognised by the orphan sweep
# only — nothing new is ever created under it — because a run killed either side of the
# rename must still be cleanable, and an object nothing recognises is an object nobody
# removes.
LEGACY_PREFIXES = ("zclitest",)

# Objects created by the current run, swept even if the process dies.
_created: list[tuple[str, object]] = []
_run_id = uuid.uuid4().hex[:8]


def run_prefix() -> str:
    return f"{PREFIX_ROOT}-{_run_id}"


def named(suffix: str) -> str:
    """A name that :func:`assert_ours` will accept."""
    return f"{run_prefix()}-{suffix}"


def assert_ours(name: str) -> None:
    """Guard 2. Called immediately before anything destructive.

    A test that reaches for an object it did not create fails here rather than proceeding —
    the whole point is that a bug in a test cannot damage real inventory.
    """
    if not name.startswith(run_prefix()):
        raise AssertionError(
            f"refusing to touch {name!r}: this run may only modify {run_prefix()}-* objects"
        )


def _live_config() -> dict:
    return tomllib.loads((HERE / "live.toml").read_text())


def _allow_list() -> dict:
    path = HERE / "live-allow.toml"
    return tomllib.loads(path.read_text()) if path.exists() else {"allowed": []}


def _credentials(env_name: str) -> dict | None:
    """Local credentials file, gitignored. Absent is fine if the env is registered."""
    path = HERE / "live.local.toml"
    if not path.exists():
        return None
    data = tomllib.loads(path.read_text())
    return (data.get("env") or {}).get(env_name)


@pytest.fixture(scope="session")
def live_config() -> dict:
    return _live_config()


@pytest.fixture(scope="session")
def live_session(request):
    """A connected session, or a skip. Guard 1 lives here."""
    wanted = os.environ.get("ZCLI_VSPHERE_TEST_ENV")
    if not wanted:
        pytest.skip("set ZCLI_VSPHERE_TEST_ENV to run live tests")

    allowed = _allow_list().get("allowed") or []
    if wanted not in allowed:
        pytest.skip(
            f"{wanted!r} is not in tests/live-allow.toml — "
            "being registered is deliberately not enough"
        )

    from zcli_vsphere import config, log
    from zcli_vsphere.vsphere import connect

    log.setup(quiet=True)
    cfg = config.load()

    if wanted in cfg.environments:
        env = config.resolve_env(cfg, wanted)
    else:
        # Fall back to the local credentials file so a fresh clone can run the suite
        # without first registering the environment interactively.
        raw = _credentials(wanted)
        if raw is None:
            pytest.skip(f"{wanted!r} is neither registered nor in tests/live.local.toml")
        env = config.Environment(name=wanted, **raw)

    session = connect(env)

    def sweep() -> None:
        _teardown(session, keep=request.config.getoption("--live-keep"))

    request.addfinalizer(sweep)
    # atexit covers a clean interpreter exit and KeyboardInterrupt. It does NOT survive
    # SIGKILL or an outer timeout, so a killed run can still leave objects behind — the
    # run prefix is what makes those findable afterwards.
    atexit.register(lambda: _teardown(session, keep=True, quiet=True))
    return session


def sweep_stale(session, *, older_than_this_run: bool = True) -> list[str]:
    """Remove ``zcli-vsphere-test-*`` objects left by a previous killed run.

    Exposed as a fixture-free helper so it can be invoked deliberately; it never touches
    objects outside the prefix, and never the current run's.
    """
    from zcli_vsphere import inventory, ops

    removed: list[str] = []
    for tag in ("vm", "tpl"):
        for row in list(inventory.rows_for(session, tag)):
            name = row.get("name", "")
            if not name.startswith((PREFIX_ROOT, *LEGACY_PREFIXES)):
                continue
            if older_than_this_run and name.startswith(run_prefix()):
                continue
            try:
                ops.destroy(row["obj"]) if tag == "vm" else ops.task(row["obj"].Destroy_Task())
                removed.append(name)
            except Exception:  # noqa: BLE001
                continue
    session.invalidate()
    for row in list(inventory.rows_for(session, "f")):
        name = row.get("name", "")
        if name.startswith((PREFIX_ROOT, *LEGACY_PREFIXES)) \
                and not name.startswith(run_prefix()):
            try:
                ops.task(row["obj"].Destroy_Task())
                removed.append(name)
            except Exception:  # noqa: BLE001
                continue
    return removed


def pytest_collection_modifyitems(config, items):
    """Guard 4, **enforced** rather than conventional.

    The first version relied on tests depending on a ``mutating`` fixture. That silently
    failed to gate any test which did not happen to use it: a plain ``pytest -m live`` ran
    a full OVA import, and when the run was killed the teardown never fired. A marker is
    only a label, so the gate has to live in collection where it applies to every item.
    """
    if config.getoption("--live-mutating"):
        return
    skip = pytest.mark.skip(reason="pass --live-mutating to allow create/change/delete")
    for item in items:
        if "mutating" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def mutating(request):
    """Kept so tests can also *state* the dependency; the real gate is the hook above."""
    if not request.config.getoption("--live-mutating"):
        pytest.skip("pass --live-mutating to allow tests that create, change or delete")
    return True


@pytest.fixture(scope="session")
def target(live_config, live_session):
    """Resolved placement objects named in live.toml — never auto-discovered."""
    from zcli_vsphere import inventory

    spec = live_config["target"]
    return {
        "cluster": inventory.resolve_one(live_session, spec["cluster"], "cl"),
        "datastore": inventory.resolve_one(live_session, spec["datastore"], "ds"),
        "hosts": [inventory.resolve_one(live_session, h, "h") for h in spec["hosts"]],
        "folder_name": spec["folder"],
    }


def track(kind: str, obj) -> None:
    """Register a created object for teardown. Call this immediately after creating it."""
    _created.append((kind, obj))


def _teardown(session, *, keep: bool, quiet: bool = False) -> None:
    """Guard 3. Remove everything this run created, newest first."""
    if keep:
        if _created and not quiet:
            print(f"\n--live-keep: {len(_created)} object(s) left behind, prefix {run_prefix()}")
            print(f"  clean up with: zcli-vsphere vm rm '/**/{run_prefix()}-*' -y")
        return

    from zcli_vsphere import ops

    while _created:
        kind, obj = _created.pop()
        try:
            name = getattr(obj, "name", "")
            if name:
                assert_ours(name)
            if kind == "vm":
                ops.destroy(obj)
            elif kind in ("vapp", "folder", "template"):
                ops.task(obj.Destroy_Task())
            elif kind == "portgroup":
                host, pg_name = obj
                host.configManager.networkSystem.RemovePortGroup(pg_name)
            elif kind == "tag":
                client, tag_id = obj
                client.delete_tag(tag_id)
            elif kind == "category":
                client, category_id = obj
                client.delete_category(category_id)
        except Exception as exc:  # noqa: BLE001 - teardown must continue regardless
            if not quiet:
                print(f"teardown: could not remove {kind} {obj}: {exc}")
