"""Live-tier fixtures and the four safety guards.

A live test talks to a real vCenter, so the guards are not optional and none of them can be
switched off:

1. **Named target** — ``ZCLI_VSPHERE_TEST_ENV`` must name one of the labs described in
   ``tests/lab.toml``. Being registered in the user's own config is never sufficient, and
   there is no flag that adds an environment the file does not list.
2. **Run-scoped prefix** — every created object is ``zcli-vsphere-test-<runid>-*``, and
   :func:`assert_ours` is called before any destroy, delete or power-off.
3. **Teardown always runs** — a session finalizer plus an ``atexit`` hook, so Ctrl+C or a
   crashed test still cleans up.
4. **End-to-end tests are separately gated** behind ``--live-e2e``.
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

# Objects created by the current run, swept even if the process dies.
# `(kind, object, the name it was created under)`. The third field is the guard: see
# `track` and `_teardown`.
_created: list[tuple[str, object, str]] = []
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


def _labs() -> dict:
    """Every environment the repository is allowed to touch, credentials included.

    One file, committed: what a target *is* and what may be done to it were two files
    before, and the second one existed only to say "yes, really". Being described here is
    now the whole permission — see the header of tests/lab.toml.
    """
    # Not in the sdist, which is published: it holds the labs' credentials. Without it
    # there are no labs, and the live tiers skip.
    path = HERE / "lab.toml"
    return tomllib.loads(path.read_text()) if path.exists() else {}


def lab_names() -> list[str]:
    return list((_labs().get("env") or {}).keys())


def default_lab() -> str:
    return _labs().get("default") or ""


def _live_config(env_name: str | None = None) -> dict:
    """The selected lab, in the shape the tests read: env / target / network / template."""
    labs = _labs()
    name = env_name or os.environ.get("ZCLI_VSPHERE_TEST_ENV") or default_lab()
    spec = (labs.get("env") or {}).get(name) or {}
    return {
        "env": {"name": name,
                "expect_api_version": spec.get("expect_api_version", "")},
        "target": spec.get("target", {}),
        "network": spec.get("network", {}),
        "template": spec.get("template", {}),
        "limits": spec.get("limits", {}),
    }


def _credentials(env_name: str) -> dict | None:
    """Where a live test gets its password.

    ``lab.toml`` carries it, so a fresh clone can run the suite. ``live.local.toml`` is
    still read first and still gitignored: it is how a rotated password, or a lab that is
    somebody else's, stays out of the commit.
    """
    local = HERE / "live.local.toml"
    if local.exists():
        data = tomllib.loads(local.read_text())
        found = (data.get("env") or {}).get(env_name)
        if found:
            return dict(found)
    spec = (_labs().get("env") or {}).get(env_name)
    if not spec:
        return None
    return {key: spec[key] for key in ("host", "user", "password", "port", "insecure")
            if key in spec}


@pytest.fixture(scope="session")
def live_config() -> dict:
    return _live_config()


@pytest.fixture(scope="session")
def live_session(request):
    """A connected session, or a skip. Guard 1 lives here."""
    wanted = os.environ.get("ZCLI_VSPHERE_TEST_ENV")
    if not wanted:
        pytest.skip("set ZCLI_VSPHERE_TEST_ENV to run live tests")

    if wanted not in lab_names():
        pytest.skip(
            f"{wanted!r} is not described in tests/lab.toml — being registered in your own "
            f"config is deliberately not enough. Labs: {', '.join(lab_names())}"
        )

    from zcli_vsphere import config, log
    from zcli_vsphere.vsphere import connect

    log.setup(quiet=True)
    cfg = config.load()

    raw = _credentials(wanted)
    if raw is not None:
        # The described lab wins over the registered one: a test run must reach the host
        # this repository documents, not whatever the machine happens to have under that
        # name. It is also what lets a fresh clone run the suite without registering
        # anything first.
        env = config.Environment(name=wanted, **raw)
    elif wanted in cfg.environments:
        env = config.resolve_env(cfg, wanted)
    else:
        pytest.skip(f"{wanted!r} has no credentials in tests/lab.toml and is not registered")

    session = connect(env)

    # Anything an earlier run lost track of, before this one adds to it. Printed rather
    # than silent: a sweep that quietly removes objects is indistinguishable from a lab
    # nobody left anything in.
    stale = sweep_stale(session)
    if stale:
        print(f"\nswept {len(stale)} object(s) left by an earlier run: "
              f"{', '.join(sorted(stale)[:8])}"
              + (" …" if len(stale) > 8 else ""))

    def sweep() -> None:
        _teardown(session, keep=request.config.getoption("--live-keep"))

    request.addfinalizer(sweep)
    # atexit covers a clean interpreter exit and KeyboardInterrupt. It does NOT survive
    # SIGKILL or an outer timeout, so a killed run can still leave objects behind — the
    # run prefix is what makes those findable afterwards.
    atexit.register(lambda: _teardown(session, keep=True, quiet=True))
    return session


def sweep_stale(session, *, older_than_this_run: bool = True) -> list[str]:
    """Remove ``zcli-vsphere-test-*`` objects left by an earlier run.

    Called from the ``live_session`` fixture, before anything else runs. It used to exist
    only as a helper nothing invoked, which is how twenty orphan folders and four orphan
    vApps accumulated in the lab: teardown covers what a run *tracked*, and the ones that
    leak are precisely the ones a failure lost track of — a folder created inside
    ``build_plan`` before it raised, a vApp whose name collided with another module's.

    It never touches anything outside the prefix, and never the current run's own objects.
    The order is the order vCenter allows: VMs and templates first, then the vApps that
    might have held them, then the folders that held those.
    """
    from zcli_vsphere import folders as folders_mod
    from zcli_vsphere import inventory, ops

    removed: list[str] = []

    def ours(name: str) -> bool:
        return (name.startswith(PREFIX_ROOT)
                and not (older_than_this_run and name.startswith(run_prefix())))

    for tag in ("vm", "tpl"):
        for row in list(inventory.rows_for(session, tag)):
            if not ours(row.get("name", "")):
                continue
            try:
                ops.destroy(row["obj"]) if tag == "vm" else ops.task(row["obj"].Destroy_Task())
                removed.append(row["name"])
            except Exception:  # noqa: BLE001 - a sweep reports rather than fails
                continue
    session.invalidate()

    # vApps before folders: a vApp lives in a resource pool but appears in the VM tree, and
    # a folder holding one is not empty until it has gone.
    for row in list(inventory.rows_for(session, "va")):
        if not ours(row.get("name", "")):
            continue
        try:
            ops.task(row["obj"].Destroy_Task())
            removed.append(row["name"])
        except Exception:  # noqa: BLE001
            continue
    session.invalidate()

    for row in sorted(inventory.rows_for(session, "f"),
                      key=lambda item: -(item.get("path") or "").count("/")):
        if not ours(row.get("name", "")):
            continue
        try:
            # Through the same guard the command uses: an orphan folder with something in
            # it is a folder somebody's workload ended up in, and destroying it would take
            # that with it. Left behind and reported instead.
            folders_mod.destroy(session, row)
            removed.append(row["name"])
        except Exception:  # noqa: BLE001
            continue
    session.invalidate()
    return removed


def pytest_collection_modifyitems(config, items):
    """Guard 4, **enforced** rather than conventional.

    The first version relied on tests depending on an ``e2e`` fixture. That silently
    failed to gate any test which did not happen to use it: a plain ``pytest -m live`` ran
    a full OVA import, and when the run was killed the teardown never fired. A marker is
    only a label, so the gate has to live in collection where it applies to every item.
    """
    if config.getoption("--live-e2e"):
        return
    skip = pytest.mark.skip(reason="pass --live-e2e to allow create/change/delete")
    for item in items:
        if "e2e" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def e2e(request):
    """Kept so tests can also *state* the dependency; the real gate is the hook above."""
    if not request.config.getoption("--live-e2e"):
        pytest.skip("pass --live-e2e to allow tests that create, change or delete")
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
    }


@pytest.fixture(scope="module")
def scratch_vm(request, live_session, target, e2e):
    """A tiny VM this run owns, for exercising device, power and command paths.

    Here rather than in one test file because two of them want it now: the library tier
    that checks what `ops` does to a real VM, and the command tier that runs the console
    script against one. One VM per module, created and destroyed by this run, is the whole
    reason a live suite can touch a lab that has other people's workloads on it.
    """
    from pyVmomi import vim

    from zcli_vsphere import ops

    # Named after the module that asked for it. One name per run was fine while one file
    # used this; the moment a second did, both modules created `…-vm` in the same folder,
    # vCenter allowed the duplicate, and every command that resolved the name afterwards
    # found two objects and refused.
    name = named(f"vm-{request.module.__name__.rsplit('.', 1)[-1].removeprefix('test_')}")
    spec = vim.vm.ConfigSpec(
        name=name,
        memoryMB=128,
        numCPUs=1,
        guestId="otherGuest",
        files=vim.vm.FileInfo(vmPathName=f"[{target['datastore']['name']}]"),
    )
    vm = ops.task(
        target["cluster"]["obj"].parent.parent.vmFolder.CreateVM_Task(
            config=spec, pool=target["cluster"]["obj"].resourcePool
        )
    )
    track("vm", vm)
    live_session.invalidate("vm")
    return vm


def track(kind: str, obj) -> None:
    """Register a created object for teardown. Call this immediately after creating it.

    The name is recorded **now**, while the object is certainly the one that was just
    created, and checked again before anything is destroyed. A moref is not a durable
    identity: vCenter reuses `vm-320` after the object that held it is gone, so a reference
    to something this run already removed can come back pointing at somebody else's
    machine. See `_teardown`, which is where that cost real objects.
    """
    _created.append((kind, obj, _name_now(obj)))


def untrack(obj) -> None:
    """Forget an object this test destroyed itself.

    A test that removes its own object through a *command* — `template unsync`, `vapp rm` —
    must say so, or teardown holds a reference to something that no longer exists and whose
    moref vCenter is free to hand to the next thing created.
    """
    global _created
    _created = [item for item in _created if item[1] is not obj]


def _name_now(obj) -> str:
    """The object's name, or `""` if it will not answer. Never raises.

    Two kinds are tracked as a pair rather than a managed object, and answered `""` for
    every one of them once, which teardown read as "cannot be shown to be ours" and left
    behind — a vSwitch, a portgroup, a category and two tags per `--live-e2e` run:

    * `(host, name)` — a standard switch or portgroup lives on one host and has no moref to
      move on, so the name it was created under *is* its identity;
    * `(client, id)` — a tag or category, whose name is read back from vCenter by its id.
    """
    try:
        if isinstance(obj, tuple):
            owner, key = obj
            if hasattr(owner, "configManager"):
                return str(key)
            if (tag := owner.tags().get(key)) is not None:
                return tag.name
            category = owner.categories().get(key)
            return category.name if category is not None else ""
        return str(getattr(obj, "name", "") or "")
    except Exception:  # noqa: BLE001 - an object that will not answer has no name to check
        return ""


def _teardown(session, *, keep: bool, quiet: bool = False) -> None:
    """Guard 3. Remove everything this run created, newest first."""
    if keep:
        if _created and not quiet:
            print(f"\n--live-keep: {len(_created)} object(s) left behind, prefix {run_prefix()}")
            print(f"  clean up with: zcli-vsphere vm rm '/**/{run_prefix()}-*' -y")
        return

    from zcli_vsphere import ops

    while _created:
        kind, obj, created_as = _created.pop()
        try:
            name = _name_now(obj)
            # Guard 2, and it used to have a hole big enough to lose an estate through:
            # this read `if name: assert_ours(name)`, so an object that would not give its
            # name was destroyed **unchecked**. A reference to something already removed is
            # exactly that object — and vCenter reuses morefs, so by teardown it may be
            # pointing at a template somebody else created. Two of them were destroyed that
            # way. Now: no name, no destroy; and a name that is not the one this run
            # created under is a moref that has moved on.
            if not name:
                if not quiet:
                    print(f"teardown: refusing to remove {kind} {obj} — it will not give a "
                          f"name, so it cannot be shown to be ours")
                continue
            assert_ours(name)
            if created_as and name != created_as:
                if not quiet:
                    print(f"teardown: refusing to remove {kind} {name!r} — this run created "
                          f"{created_as!r} under that reference, so the moref has moved on")
                continue
            if kind == "vm":
                ops.destroy(obj)
            elif kind in ("vapp", "folder", "template"):
                ops.task(obj.Destroy_Task())
            elif kind == "portgroup":
                host, pg_name = obj
                host.configManager.networkSystem.RemovePortGroup(pg_name)
            elif kind == "vswitch":
                # After its portgroups, which is why the sweep runs newest first: a switch
                # with a portgroup on it is refused by the host.
                host, switch_name = obj
                host.configManager.networkSystem.RemoveVirtualSwitch(switch_name)
            elif kind == "vds":
                ops.task(obj.Destroy_Task())
            elif kind == "tag":
                client, tag_id = obj
                client.delete_tag(tag_id)
            elif kind == "category":
                client, category_id = obj
                client.delete_category(category_id)
        except Exception as exc:  # noqa: BLE001 - teardown must continue regardless
            if not quiet:
                print(f"teardown: could not remove {kind} {obj}: {exc}")
