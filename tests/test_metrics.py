"""Metrics that can be checked without a vCenter: tasks, alarms and their rendering."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

def test_a_task_whose_entity_type_pyvmomi_cannot_map_is_still_listed():
    """Reported: four Content Library sync tasks ran on the vCenter and none of them
    appeared in the Tasks view.

    They were in `recentTask`. Reading `task.info` raised `KeyError: 'ContentLibrary'` —
    a library sync puts a `ContentLibrary` reference in `TaskInfo.entity`, that is a vAPI
    type and pyVmomi's vim25 map has no class for it, so deserialising the *whole*
    structure failed over one field this app never reads. The `except: continue` around it
    then dropped the task entirely, silently, and the watcher that keeps the view live had
    always asked for individual paths — so the first paint lost them and nothing
    afterwards put them back.
    """
    from zcli_vsphere import metrics

    class _Task:
        def __init__(self, moid):
            self._moId = moid

        @property
        def info(self):
            raise KeyError("ContentLibrary")

    tasks = [_Task("task-1"), _Task("task-2")]

    class _Session:
        content = SimpleNamespace(taskManager=SimpleNamespace(recentTask=tasks))
        collected: list = []

        def collect_for(self, objs, props):
            type(self).collected = list(props)
            return {
                "task-1": {"info.descriptionId": "com.vmware.content.Library.sync",
                           "info.state": "error", "info.entityName": "false",
                           "info.error": SimpleNamespace(msg="The remote library is not reachable.")},
                "task-2": {"info.descriptionId": "com.vmware.content.Library.sync",
                           "info.state": "success",
                           "info.entityName": "Provider content library"},
            }

    rows = metrics.recent_tasks(_Session())

    assert len(rows) == 2, "a task pyVmomi cannot fully deserialise was dropped"
    # Newest first, as the view shows them: `recentTask` is oldest first.
    assert [r.state for r in rows] == ["success", "error"]
    assert rows[1].error == "The remote library is not reachable."
    assert rows[0].target == "Provider content library"
    # A finished task reports no progress, and 0 would read as stuck.
    assert rows[0].progress == 100

    # It must ask for the fields it renders and never for `info` whole — the whole is
    # exactly what cannot be deserialised.
    assert "info.entity" not in _Session.collected
    assert "info" not in _Session.collected
    assert "info.state" in _Session.collected


def test_the_first_paint_and_the_live_watcher_read_the_same_fields():
    """They were two lists of the same paths, which is how a view comes to show one thing
    on opening and another the moment anything changes."""
    from zcli_vsphere import metrics

    assert list(metrics.TaskWatcher.PATHS) == list(metrics.TASK_PATHS)
