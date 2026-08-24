"""The pushed-task watcher's delta merge.

``WaitForUpdatesEx`` is incremental: ``enter`` carries a whole object, ``modify`` carries
only the fields that changed. Merging that wrongly is invisible in a screenshot — the pane
still renders, it just shows a task with no name or a progress bar stuck at 0 — so the merge
is tested directly rather than through the UI.

No vCenter needed: the updates are built by hand, exactly as the collector emits them.
"""

from __future__ import annotations

import pytest
from pyVmomi import vim

from zcli_vsphere.metrics import TaskWatcher

pytestmark = pytest.mark.unit


class FakeChange:
    def __init__(self, name, val):
        self.name, self.val = name, val


class FakeUpdate:
    def __init__(self, moref, kind, changes=None, obj=None):
        self.obj = obj if obj is not None else vim.Task(moref)
        self.kind = kind
        self.changeSet = [FakeChange(k, v) for k, v in (changes or {}).items()]


def watcher() -> TaskWatcher:
    return TaskWatcher(session=None)


def test_enter_then_modify_keeps_the_fields_enter_carried():
    """The whole point of the mechanism: `modify` must merge, never replace."""
    w = watcher()
    w._apply(FakeUpdate("task-1", "enter", {
        "info.state": "queued",
        "info.entityName": "zbox-01",
        "info.descriptionId": "VirtualMachine.createSnapshot",
    }))
    w._apply(FakeUpdate("task-1", "modify", {"info.state": "running"}))
    w._apply(FakeUpdate("task-1", "modify", {"info.progress": 40}))

    task = w.tasks()[0]
    assert task.state == "running"
    assert task.progress == 40
    assert task.target == "zbox-01"      # arrived with `enter`, must survive two modifies
    assert task.name == "createSnapshot"


def test_leave_removes_the_task():
    w = watcher()
    w._apply(FakeUpdate("task-1", "enter", {"info.state": "running"}))
    w._apply(FakeUpdate("task-2", "enter", {"info.state": "running"}))
    assert len(w.tasks()) == 2

    w._apply(FakeUpdate("task-1", "leave"))
    assert [t.state for t in w.tasks()] == ["running"]
    assert "task-1" not in w._order


def test_task_manager_updates_are_ignored():
    """The filter also matches TaskManager.recentTask; only real tasks are rows."""
    w = watcher()
    w._apply(FakeUpdate("", "modify", {"recentTask": []}, obj=vim.TaskManager("TaskManager")))
    assert w.tasks() == []


def test_newest_first():
    w = watcher()
    for n in (1, 2, 3):
        w._apply(FakeUpdate(f"task-{n}", "enter", {"info.entityName": f"vm{n}"}))
    assert [t.target for t in w.tasks()] == ["vm3", "vm2", "vm1"]


def test_success_pins_progress_to_100():
    """vCenter often reports a finished task with a null progress; 100 is the truth."""
    w = watcher()
    w._apply(FakeUpdate("task-1", "enter", {"info.state": "running", "info.progress": 20}))
    w._apply(FakeUpdate("task-1", "modify", {"info.state": "success", "info.progress": None}))
    assert w.tasks()[0].progress == 100


def test_user_falls_back_to_system():
    """Tasks vCenter starts itself have a non-user reason and must not render blank."""
    w = watcher()
    w._apply(FakeUpdate("task-1", "enter", {"info.reason": vim.TaskReasonSystem()}))
    assert w.tasks()[0].user == "system"

    w._apply(FakeUpdate("task-2", "enter",
                        {"info.reason": vim.TaskReasonUser(userName="CLOUD\\admin")}))
    assert w.tasks()[0].user == "CLOUD\\admin"


def test_stop_is_safe_before_start():
    """Leaving the pane before the filter was built must not raise."""
    w = watcher()
    w.stop()          # no collector yet
    assert w.wait() is None
