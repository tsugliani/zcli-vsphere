"""Pushed task updates against a real vCenter.

The claim being tested is a latency one, and only a live vCenter can settle it: a task fired
now must appear in the watcher within a fraction of a second, not on the next poll tick.
"""

from __future__ import annotations

import threading
import time

import pytest

from zcli_vsphere import inventory, metrics

from .conftest_live import named, track

pytestmark = [pytest.mark.live, pytest.mark.mutating]

# Generous enough not to flake on a loaded lab, tight enough that a 2s poll would fail it.
MAX_PUSH_LATENCY = 1.5


def test_task_updates_are_pushed_not_polled(live_session, live_config, mutating):
    """A task fired from another thread must show up almost immediately.

    The task is a *rename of a folder this test creates*. Guard 2 says a live test never
    touches an object it did not create, and "just snapshot an existing VM" is exactly the
    shortcut that guard exists to forbid — a rename is a real vCenter Task and costs nothing.
    """
    datacenter = inventory.resolve_one(live_session, live_config["target"]["datacenter"], "dc")
    parent = datacenter["obj"].vmFolder
    original = named("pushtest")
    folder = parent.CreateFolder(original)
    track("folder", folder)

    watcher = metrics.TaskWatcher(live_session, wait_seconds=10)
    watcher.start()
    try:
        # Fire only after the filter exists, or the update would predate anyone waiting.
        renamed = named("pushtest-renamed")
        fired = time.monotonic()
        folder.Rename_Task(renamed)

        seen: dict[str, float] = {}
        deadline = fired + 60
        while time.monotonic() < deadline and "success" not in seen:
            tasks = watcher.wait()
            if not tasks:
                continue
            for task in tasks:
                # `info.entityName` is captured when the task is created, so it holds the
                # name the folder had *before* the rename, not the one it is getting.
                if task.name == "rename" and task.target == original:
                    seen.setdefault(task.state, time.monotonic() - fired)

        assert "success" in seen, f"rename never completed; saw {sorted(seen)}"
        first = min(seen.values())
        assert first < MAX_PUSH_LATENCY, (
            f"first update took {first:.2f}s — that is poll latency, not push latency"
        )
    finally:
        watcher.stop()


def test_stop_unblocks_a_waiting_thread(live_session):
    """`stop()` must cancel the wait, not leave the worker parked until it times out."""
    watcher = metrics.TaskWatcher(live_session, wait_seconds=600)
    watcher.start()

    done = threading.Event()
    threading.Thread(target=lambda: (watcher.wait(), done.set()), daemon=True).start()
    time.sleep(1.0)  # let the thread reach the blocking call

    watcher.stop()
    assert done.wait(timeout=10), "CancelWaitForUpdates did not release the waiting thread"
