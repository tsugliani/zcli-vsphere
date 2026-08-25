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
            type(self).collected.append(list(props))
            if "info.entity" in props:
                # What reading it costs on this vCenter, in one call or in one each:
                # pyVmomi cannot deserialise a `ContentLibrary` reference either way.
                raise KeyError("ContentLibrary")
            return {
                "task-1": {"info.descriptionId": "com.vmware.content.Library.sync",
                           "info.state": "error", "info.entityName": "false",
                           "info.error": SimpleNamespace(msg="The remote library is not reachable.")},
                "task-2": {"info.descriptionId": "com.vmware.content.Library.sync",
                           "info.state": "success",
                           "info.entityName": "provider content library"},
            }

    _Session.collected = []
    rows = metrics.recent_tasks(_Session())

    assert len(rows) == 2, "a task pyVmomi cannot fully deserialise was dropped"
    # Newest first, as the view shows them: `recentTask` is oldest first.
    assert [r.state for r in rows] == ["success", "error"]
    assert rows[1].error == "The remote library is not reachable."
    assert rows[0].target == "provider content library"
    # A finished task reports no progress, and 0 would read as stuck.
    assert rows[0].progress == 100

    # It must ask for the fields it renders and never for `info` whole — the whole is
    # exactly what cannot be deserialised.
    rendered = next(props for props in _Session.collected if "info.state" in props)
    assert "info.entity" not in rendered, "the entity rode along with the rendered fields"
    assert "info" not in rendered
    # The entity is asked for on its own, so a reply nobody can deserialise loses only
    # the moref and never a row. The rows above are the proof; this is the field.
    assert any(props == ["info.entity"] for props in _Session.collected)
    assert [r.entity for r in rows] == ["", ""], "an unreadable entity must answer empty"


def test_the_first_paint_and_the_live_watcher_read_the_same_fields():
    """They were two lists of the same paths, which is how a view comes to show one thing
    on opening and another the moment anything changes."""
    from zcli_vsphere import metrics

    assert list(metrics.TaskWatcher.PATHS) == list(metrics.TASK_PATHS)


def test_a_refused_operation_reads_as_a_sentence():
    """Reported from a limited account on a production vCenter: stopping TSM-SSH is denied,
    as it should be, and the refusal came out as

        stop TSM-SSH failed: (vim.fault.NoPermission) {
           dynamicType = <unset>, …

    `str()` on a pyVmomi fault prints the wire structure — eleven lines of scaffolding
    around the one sentence that matters.
    """
    from pyVmomi import vim

    from zcli_vsphere.errors import fault_text

    denied = vim.fault.NoPermission()
    denied.msg = "Permission to perform this operation was denied."
    denied.privilegeId = "Host.Config.Settings"
    denied.object = vim.HostSystem("host-42", None)

    text = fault_text(denied)
    assert "\n" not in text and "dynamicType" not in text
    # The privilege by name: that is the thing to ask for, and "denied" alone is not.
    assert text == "permission denied — this account is missing Host.Config.Settings"

    # Some versions send the per-entity breakdown instead of the single id.
    breakdown = vim.fault.NoPermission()
    breakdown.missingPrivileges = [
        vim.fault.NoPermission.EntityPrivileges(privilegeIds=["Host.Config.Settings",
                                                              "Host.Config.Connection"])]
    assert fault_text(breakdown) == (
        "permission denied — this account is missing "
        "Host.Config.Settings, Host.Config.Connection")

    # Neither: still a sentence, never a struct.
    assert fault_text(vim.fault.NoPermission()) == "permission denied"


def test_other_faults_keep_the_message_vcenter_wrote():
    """vCenter's own localised sentence is better than anything this tool would compose,
    so the translator uses it and only invents wording where there is none."""
    from pyVmomi import vim

    from zcli_vsphere.errors import fault_text

    state = vim.fault.InvalidPowerState()
    state.msg = "The attempted operation cannot be performed in the current state (Powered off)."
    assert fault_text(state) == state.msg

    # A fault with no message: its own name, spaced and lowered, beats the struct dump.
    assert fault_text(vim.fault.NotFound()) == "not found"
    assert fault_text(vim.fault.InvalidPowerState()) == "invalid power state"


def test_anything_that_is_not_a_vsphere_fault_is_left_alone():
    """A translator, not a filter. Swallowing the text of an unexpected error would be
    worse than an ugly one — that text is the only clue there is."""
    from zcli_vsphere.errors import fault_text

    assert fault_text(ValueError("something else entirely")) == "something else entirely"
    assert fault_text(TimeoutError()) == ""


def test_a_task_reports_how_long_it_took():
    """Asked for: an ENDED column and the duration between the two, computed.

    vCenter reports the timestamps and no duration, and subtracting them in your head is
    not reading a table.
    """
    from datetime import datetime, timedelta

    from zcli_vsphere.metrics import RunningTask
    from zcli_vsphere.theme import human_duration

    began = datetime(2026, 8, 8, 11, 0, 0)

    done = RunningTask("clone", "vm", "success", 100, "u",
                       started=began, completed=began + timedelta(seconds=134))
    assert human_duration(done.seconds) == "2m 14s"

    # A task still running counts up, against the clock it was given — the fixture freezes
    # that clock, so a screenshot taken twice is the same screenshot.
    running = RunningTask("clone", "vm", "running", 40, "u",
                          started=began, now=began + timedelta(seconds=75))
    assert human_duration(running.seconds) == "1m 15s"

    # Nothing to measure: never started, or finished without a start time.
    assert RunningTask("x", "y", "queued", 0, "u").seconds is None
    assert human_duration(None) == ""


def test_a_duration_never_shows_three_units():
    """`1h 02m 33s` is a number nobody parses in a table column, and the third unit is
    always the one that does not matter. Under a minute keeps its seconds, because four
    seconds and forty are different events."""
    from zcli_vsphere.theme import human_duration

    assert human_duration(4) == "4s"
    assert human_duration(59) == "59s"
    assert human_duration(72) == "1m 12s"
    assert human_duration(3600) == "1h 00m"
    assert human_duration(200000) == "2d 07h"
    for seconds in (0, 5, 61, 3599, 3601, 86399, 86401, 999999):
        assert human_duration(seconds).count(" ") <= 1, human_duration(seconds)


def test_the_cli_shows_the_same_duration_as_the_tui():
    """A column that exists on one surface and not the other is the drift the parity rules
    exist to stop — and this one is computed, so it could have been computed differently."""
    from datetime import datetime, timedelta

    from zcli_vsphere.cli.ops_cmds import task_duration
    from zcli_vsphere.metrics import RunningTask
    from zcli_vsphere.theme import human_duration

    began = datetime(2026, 8, 8, 11, 0, 0)
    ended = began + timedelta(seconds=134)

    from_cli = task_duration({"start": began, "end": ended, "state": "success"})
    from_tui = human_duration(
        RunningTask("c", "v", "success", 100, "u", started=began, completed=ended).seconds)

    assert from_cli == from_tui == "2m 14s"
    assert task_duration({"start": None, "end": None, "state": "success"}) == ""
    assert task_duration({"start": began, "end": None, "state": "success"}) == ""


def test_one_unnameable_task_entity_does_not_hide_the_others():
    """The reason `info.entity` is fetched on its own and never in the task filter.

    A Content Library sync puts a `ContentLibrary` reference in `TaskInfo.entity`.
    pyVmomi's vim25 map has no class for that type, and the failure happens while
    *deserialising the reply* — so asking for it alongside the other task fields loses
    every task in the same response, which is how four library syncs went missing from a
    production Tasks view. Batched here, and retried one at a time when the batch comes
    back poisoned: the task nobody can name answers "" and costs the others nothing.
    """
    from types import SimpleNamespace as N

    from zcli_vsphere.metrics import entity_refs

    poison = N(_moId="task-2")

    class Collector:
        def __init__(self):
            self.calls = []

        def collect_for(self, objs, props):
            self.calls.append([o._moId for o in objs])
            assert tuple(props) == ("info.entity",)
            if any(o is poison for o in objs):
                raise KeyError("ContentLibrary")
            return {o._moId: {"info.entity": N(_moId=f"vm-{o._moId[-1]}")} for o in objs}

    session = Collector()
    tasks = [N(_moId="task-1"), poison, N(_moId="task-3")]

    # Three answers, not two. A moref for the ones that were read, and `""` for the one
    # that was read and cannot be named — permanent, so the watcher may remember it.
    assert entity_refs(session, tasks) == {"task-1": "vm-1", "task-2": "", "task-3": "vm-3"}
    # One batch, then one call per task once the batch failed — and never again, because
    # the watcher caches what came back.
    assert session.calls == [["task-1", "task-2", "task-3"],
                             ["task-1"], ["task-2"], ["task-3"]]
    assert entity_refs(session, []) == {}


def test_a_task_whose_entity_could_not_be_reached_is_asked_about_again():
    """The third answer: absent, meaning "not read", which must not be cached as "no".

    A `ContentLibrary` entity is unnameable forever and a dropped socket is unnameable for
    a moment, and the two need opposite treatment. Remembering a dropped socket as "this
    task has no entity" would match it by name for as long as it runs — which for a
    storage vMotion is minutes, and is exactly the two-VMs-one-spinner fault that
    `RunningTask.entity` exists to prevent, arriving by accident and unreproducibly.
    """
    import http.client
    from types import SimpleNamespace as N

    from zcli_vsphere.metrics import TaskWatcher, entity_refs

    dropped = N(_moId="task-9")

    class Collector:
        def __init__(self):
            self.calls = []

        def collect_for(self, objs, props):
            self.calls.append([o._moId for o in objs])
            if any(o is dropped for o in objs):
                raise http.client.RemoteDisconnected("connection closed")
            return {o._moId: {"info.entity": N(_moId="vm-7")} for o in objs}

    session = Collector()
    # Left out entirely rather than answered "" — the caller is meant to ask again.
    assert entity_refs(session, [N(_moId="task-8"), dropped]) == {"task-8": "vm-7"}

    # And the watcher does ask again: the task stays pending instead of being pinned.
    watcher = TaskWatcher.__new__(TaskWatcher)
    watcher.session = session
    watcher._pending = {"task-9": dropped}
    watcher._entity = {}
    watcher._name_entities()
    assert watcher._entity == {}, "a dropped connection was remembered as 'no entity'"
    assert set(watcher._pending) == {"task-9"}, "and it will never be asked about again"
