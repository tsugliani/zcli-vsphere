"""The log file an operator is asked to send in — where it is, and what is in it.

The three things here are the three that were wrong at once: the file's location was
documented for one platform out of three, `--log-file` said it added a sink while it
quietly replaced one, and the command that prints where things live did not print it.
"""

from __future__ import annotations

import pytest
from loguru import logger

from zcli_vsphere import log

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _restore_sinks():
    """Leave logging as it was found: these tests reconfigure the global logger."""
    yield
    logger.remove()


def test_the_log_lives_in_the_state_directory(tmp_path, monkeypatch):
    """State, not config: it is machine-local, disposable and regenerated, and must not
    end up in whatever the operator syncs their config with."""
    monkeypatch.setenv("ZCLI_VSPHERE_STATE_DIR", str(tmp_path / "state"))
    assert log.log_path() == tmp_path / "state" / "zcli-vsphere.log"
    assert log.log_path().parent.is_dir()


def test_setup_returns_the_path_it_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("ZCLI_VSPHERE_STATE_DIR", str(tmp_path / "state"))
    written = log.setup(quiet=True)
    log.mod("test").info("hello")
    logger.remove()
    assert written == log.log_path()
    assert "hello" in written.read_text()


HANDOFF = """
import os, sys, tempfile
os.environ["ZCLI_VSPHERE_STATE_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, {root!r})
from zcli_vsphere import log
target = log.setup(quiet=True)
log.mod("test").info("the last thing that happened before the hand-off")
{handoff}
os.execvp(sys.executable, [sys.executable, "-c",
                          "import sys; sys.stdout.write(open(sys.argv[1]).read())",
                          str(target)])
"""


def _handoff_run(tmp_path, *, closing: bool):
    """Run a process that logs, then replaces itself the way `vm ssh` does.

    A subprocess because the fault only exists in a process that never shuts down: the
    semaphores are released by finalizers and the queue is drained by an atexit hook, and
    `os.execvp` runs neither. Nothing observable in-process distinguishes the two.
    """
    import subprocess
    import sys
    from pathlib import Path

    script = tmp_path / "handoff.py"
    script.write_text(HANDOFF.format(
        root=str(Path(__file__).resolve().parent.parent),
        handoff="log.handoff()" if closing else "",
    ))
    return subprocess.run([sys.executable, str(script)], capture_output=True, text=True)


def test_the_hand_off_to_ssh_leaves_nothing_leaking(tmp_path):
    """Reported as a Python warning printed over the top of an SSH session:

        resource_tracker: There appear to be 8 leaked semaphore objects to clean up

    The always-on file sink is enqueued, which on POSIX costs a `SimpleQueue`, an `Event`
    and a `Lock` — eight named semaphores between them — plus a resource-tracker child
    watching them. `vm ssh` ends in `os.execvp`, which replaces the process image without
    running a single finalizer, so the tracker saw its pipe close with all eight still
    registered and said so, on the terminal ssh was starting on.
    """
    done = _handoff_run(tmp_path, closing=True)
    assert "leaked semaphore" not in done.stderr, (
        "closing the sinks before exec must release the semaphores:\n" + done.stderr)
    assert "resource_tracker" not in done.stderr


def test_the_hand_off_keeps_the_records_of_the_run_that_led_to_it(tmp_path):
    """The half of the same fault nobody saw. With `enqueue=True` a record is handed to a
    writer thread, and `os.execvp` kills that thread wherever it had got to — so the log
    of a run ending in `vm ssh` stopped several lines short of the hand-off, every time,
    losing exactly the lines that say which object was resolved and where the session was
    sent. Draining the queue is the same call that releases the semaphores."""
    done = _handoff_run(tmp_path, closing=True)
    assert "the last thing that happened before the hand-off" in done.stdout, (
        "the last record before the hand-off never reached the file")


def test_the_ssh_commands_close_the_log_before_replacing_themselves(tmp_path):
    """The call belongs immediately before the exec, and there is exactly one exec in the
    tree. Read as source rather than run, because running it means either replacing the
    test process or stubbing out the very call being checked."""
    import inspect

    from zcli_vsphere.cli.inv_cmds import _ssh_cmd

    source = inspect.getsource(_ssh_cmd)
    assert "log.handoff()" in source, "nothing closes the sinks before the exec"
    assert source.index("log.handoff()") < source.index("os.execvp"), (
        "closing the sinks after the exec is closing them in a process that no longer runs")


def test_the_file_sink_records_debug_however_quiet_the_console_is(tmp_path, monkeypatch):
    """`-q` silences the console, not the record. An operator who has already hit the
    problem should not have to reproduce it under `-v` to have anything to send."""
    monkeypatch.setenv("ZCLI_VSPHERE_STATE_DIR", str(tmp_path / "state"))
    log.setup(verbose=0, quiet=True)
    log.mod("test").debug("a detail nobody asked to see")
    logger.remove()
    assert "a detail nobody asked to see" in log.log_path().read_text()


def test_log_file_adds_a_sink_rather_than_moving_the_default(tmp_path, monkeypatch):
    """The bug this file exists for. `--log-file` used to replace the always-on log, so
    an operator told to re-run with one stopped writing to the place they had just been
    told to look — while the flag's help text claimed it was an *extra* sink."""
    monkeypatch.setenv("ZCLI_VSPHERE_STATE_DIR", str(tmp_path / "state"))
    extra = tmp_path / "run.log"

    log.setup(quiet=True, log_file=extra)
    log.mod("test").info("in both places")
    logger.remove()

    assert "in both places" in extra.read_text()
    assert "in both places" in log.log_path().read_text()


def test_both_sinks_are_redacted(tmp_path, monkeypatch):
    """Redaction is applied at the sink, so it cannot apply to one file and not the other
    — which is the whole reason the log is safe to paste into an issue."""
    monkeypatch.setenv("ZCLI_VSPHERE_STATE_DIR", str(tmp_path / "state"))
    extra = tmp_path / "run.log"

    log.register_secret("hunter2-the-password")
    log.setup(quiet=True, log_file=extra)
    log.mod("test").info("connecting with hunter2-the-password and password=other")
    logger.remove()

    for path in (extra, log.log_path()):
        text = path.read_text()
        assert "hunter2-the-password" not in text
        assert "password=other" not in text
        assert "***" in text


def test_a_password_given_as_a_flag_is_redacted_space_form_included():
    """The command line is logged verbatim as the first record of every run, so a password
    passed as a flag has to be scrubbed there. The `key=value` patterns caught `--password=x`
    but not the space form `--password x` an operator actually types, nor esxcli's `-p x` in a
    passthrough — the gap this closes. `--password-stdin`, and an unrelated `-p`-shaped token,
    stay intact."""
    from zcli_vsphere.log import redact

    for line in ("env add vc --user admin --password S3cret!",
                 "env add vc --password=S3cret!",
                 "host esxcli esxi11 -- system account add -i svc -p S3cret!",
                 "host esxcli esxi11 -- system account add -p=S3cret!"):
        assert "S3cret!" not in redact(line), line
        assert "***" in redact(line), line

    # No value follows `--password-stdin`, and a hostname that merely contains `-p` is not a
    # flag — neither should be touched.
    assert redact("env add vc --password-stdin --user admin") == \
        "env add vc --password-stdin --user admin"
    assert redact("ssh to esxi-p1 with --dry-run") == "ssh to esxi-p1 with --dry-run"


def test_config_path_prints_the_log_location(tmp_path, monkeypatch, capsys):
    """The one path a bug report needs, and the one this command used to omit — also the
    only one that differs per platform, which is why nobody can be expected to know it."""
    monkeypatch.setenv("ZCLI_VSPHERE_STATE_DIR", str(tmp_path / "state"))
    from zcli_vsphere import render
    from zcli_vsphere.cli.env_cmds import config_path_cmd

    # A pytest tmp path is long enough for Rich to wrap it, which would fail this test for
    # a reason that has nothing to do with what it is checking. The console is cached, so
    # the width has to be set before the first one is built.
    monkeypatch.setattr(render, "_console", None)
    monkeypatch.setenv("COLUMNS", "400")

    config_path_cmd()
    printed = capsys.readouterr().out
    assert str(log.log_path()) in printed
    assert "log " in printed  # labelled, not just present


# ── what a DEBUG log has to be able to answer ────────────────────────────────
#
# The point of the file is that a report can be "here is what I did and here is the log".
# That only works if the paths a report comes from actually write something, so the ones
# that answer the first questions asked of any report are held here rather than left to
# whoever edits them next.


def _capture(monkeypatch, tmp_path):
    monkeypatch.setenv("ZCLI_VSPHERE_STATE_DIR", str(tmp_path / "state"))
    log.TAIL.clear()
    log.setup(quiet=True)
    return log.TAIL


class _CollectingSession:
    """A session that actually runs the builder.

    Not `DemoSession`: that one serves fixture rows straight out of a dict and never calls
    the collector, so a test written against it would pass while the line it is checking
    was never reached.
    """

    def __init__(self, rows):
        self.rows = rows

    def cached(self, _tag, builder):
        return builder()

    def collect(self, _vim_type, _props):
        return [dict(row) for row in self.rows]

    def path(self, ref):
        return f"/dc/host/{ref}"


def test_the_collector_records_type_count_and_time(monkeypatch, tmp_path):
    """*Why is the list empty* and *why did it take nine seconds* are the same missing
    line: without it both look identical in a log."""
    from zcli_vsphere import inventory

    tail = _capture(monkeypatch, tmp_path)
    inventory.rows_for(_CollectingSession([{"moref": "host-20", "name": "esxi11"}]), "h")
    logger.remove()

    said = " ".join(e.message for e in tail if e.mod == "inventory")
    assert "h: 1 rows ready in 0." in said


def test_an_empty_inventory_says_so_rather_than_logging_nothing(monkeypatch, tmp_path):
    """Legitimate on a small vCenter and a symptom on a large one — either way the reader
    should not have to infer it from a line that is not there."""
    from zcli_vsphere import inventory

    tail = _capture(monkeypatch, tmp_path)
    inventory.rows_for(_CollectingSession([]), "h")
    logger.remove()

    assert any("no objects" in e.message and e.level == "INFO" for e in tail)


def test_resolving_an_environment_says_which_source_won(monkeypatch, tmp_path):
    """`-e` beats the env var beats the saved default, and *it connected to the wrong
    vCenter* is unanswerable without knowing which of the three did."""
    from zcli_vsphere import config

    tail = _capture(monkeypatch, tmp_path)
    cfg = config.Config(
        default_env="zcli-qa",
        environments={"zcli-qa": config.Environment(
            name="zcli-qa", host="vcsa.zcli-qa.zpod.io",
            user="administrator@zcli-qa.zpod.io")},
    )
    config.resolve_env(cfg, None)
    config.resolve_env(cfg, "zcli-qa")
    logger.remove()

    messages = [e.message for e in tail if e.mod == "config"]
    assert any("from saved default" in m for m in messages)
    assert any("from --env" in m for m in messages)


def test_every_vsphere_task_is_logged_by_the_one_funnel(monkeypatch, tmp_path):
    """Forty mutating functions, one place they all wait. The log belongs there, or it
    falls out of step with whichever operation is added next."""
    from types import SimpleNamespace

    from pyVmomi import vim

    from zcli_vsphere import ops

    tail = _capture(monkeypatch, tmp_path)
    handle = SimpleNamespace(info=SimpleNamespace(
        state=vim.TaskInfo.State.success, result="done",
        descriptionId="VirtualMachine.powerOn", entityName="zbox-01"))
    assert ops.task(handle) == "done"
    logger.remove()

    done = [e for e in tail if e.level == "INFO"]
    assert len(done) == 1, "one line per task at INFO, not one before and one after"
    assert "VirtualMachine.powerOn on zbox-01 ok in" in done[0].message
    # The opening line is still there for the case it exists for — a task that never
    # finishes — it just does not compete with the one that carries the outcome.
    assert any("started" in e.message and e.level == "DEBUG" for e in tail)


def test_a_failed_task_is_logged_at_error_with_the_fault(monkeypatch, tmp_path):
    from types import SimpleNamespace

    import pytest as _pytest
    from pyVmomi import vim

    from zcli_vsphere import ops
    from zcli_vsphere.errors import TaskFailed

    tail = _capture(monkeypatch, tmp_path)
    handle = SimpleNamespace(info=SimpleNamespace(
        state=vim.TaskInfo.State.error,
        error=SimpleNamespace(msg="The operation is not allowed in the current state."),
        descriptionId="VirtualMachine.powerOn", entityName="zbox-01"))
    with _pytest.raises(TaskFailed):
        ops.task(handle)
    logger.remove()

    failure = [e for e in tail if e.level == "ERROR"]
    assert failure and "not allowed in the current state" in failure[0].message


def test_a_task_handle_that_cannot_describe_itself_still_logs(monkeypatch, tmp_path):
    """The description runs on the failure path too, so it must never be the thing that
    raises while reporting a failure."""
    from types import SimpleNamespace

    from pyVmomi import vim

    from zcli_vsphere import ops

    class Awkward:
        @property
        def info(self):
            raise RuntimeError("no info on this handle")

    assert ops._task_subject(Awkward()) == "task"

    tail = _capture(monkeypatch, tmp_path)
    handle = SimpleNamespace(info=SimpleNamespace(
        state=vim.TaskInfo.State.success, result=None, descriptionId=None, entityName=None))
    ops.task(handle)
    logger.remove()
    assert any(e.message.startswith("task ") for e in tail)


def test_the_readme_documents_the_log_for_every_platform():
    """It documented the Linux path only, which is wrong on macOS and Windows — including
    on the machine this is developed on."""
    from pathlib import Path

    readme = (Path(__file__).parent.parent / "README.md").read_text()
    assert ".local/state/zcli-vsphere" in readme          # Linux
    assert "Library/Application Support/zcli-vsphere" in readme  # macOS
    assert "LOCALAPPDATA" in readme                        # Windows
    assert "config path" in readme  # and the command that prints it, whatever the platform


# ── doctor ───────────────────────────────────────────────────────────────────


def _doctor(monkeypatch, tmp_path, capsys, **kw) -> str:
    from zcli_vsphere import config, render
    from zcli_vsphere.cli import Ctx
    from zcli_vsphere.cli.doctor_cmds import doctor_cmd

    monkeypatch.setenv("ZCLI_VSPHERE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(render, "_console", None)
    monkeypatch.setenv("COLUMNS", "400")

    cfg = config.Config(
        default_env="cloud",
        environments={"cloud": config.Environment(
            name="cloud", host="vcsa.demo.local", user="administrator@vsphere.local",
            password="hunter2-the-password", insecure=True, api_version="8.0.3.0")},
    )

    class Context:
        obj = Ctx(cfg=cfg, **kw)

    doctor_cmd(Context(), connect=False)
    return capsys.readouterr().out


def test_doctor_never_prints_a_credential(monkeypatch, tmp_path, capsys):
    """The whole value of one paste-able block is that it can be pasted without reading
    it first. Anything that has to be checked before sharing is not that."""
    from zcli_vsphere import theme

    printed = _doctor(monkeypatch, tmp_path, capsys)

    assert "hunter2-the-password" not in printed
    # Whether one exists is still worth reporting — as a mark and the word, since a block
    # of six environments is read down a column rather than along a sentence.
    assert "credential" in printed, "whether one exists is still worth reporting"
    assert f"{theme.OK} credential" in printed or f"{theme.FAIL} no credential" in printed


def test_doctor_reports_what_a_bug_report_needs(monkeypatch, tmp_path, capsys):
    """Version, platform, dependency versions, every path, and what is configured — the
    questions asked of every report, answered before they are asked."""
    from zcli_vsphere import log as log_mod

    printed = _doctor(monkeypatch, tmp_path, capsys)

    for expected in ("zcli-vsphere", "python", "platform", "pyvmomi", "textual",
                     "Windows is untested", str(log_mod.log_path()),
                     "vcsa.demo.local", "environments"):
        assert expected in printed, f"{expected!r} missing from doctor"


def test_doctor_needs_no_network(monkeypatch, tmp_path, capsys):
    """It is most needed exactly when something cannot be reached, so it must not itself
    need to reach anything. `--connect` is the opt-in."""
    import socket

    def refuse(*a, **k):
        raise AssertionError("doctor opened a socket without --connect")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "socket", refuse)
    assert _doctor(monkeypatch, tmp_path, capsys)


def test_yes_reaches_the_state_the_commands_read():
    """`-y` is the only thing that skips a confirmation, and the callback is where it lands
    on the state every command reads. Invoked rather than grepped, because building that
    state is the only way to know what it ends up holding."""
    from zcli_vsphere.cli import main_callback

    class Context:
        obj = None
        invoked_subcommand = "vm"

    ctx = Context()
    main_callback(ctx, env=None, as_json=False, verbose=0, quiet=True, yes=True,
                  long=False, moref=False, insecure=None,
                  dry_run=False, log_file=None, no_color=True, theme_name="dark",
                  show_version=False)

    assert ctx.obj.yes is True
    assert not hasattr(ctx.obj, "non_interactive"), "the --non-interactive flag is gone"


def test_the_ladder_is_one_rung_per_v_and_silent_without_one():
    """The whole contract of `-v`, in the one place that decides it.

    Nothing on the console by default is the rung that matters: the console sink used to
    start at WARNING, which let ERROR through, so every failed command printed itself twice
    — once as `ERROR cli exit 4 · not found: ...` and once as the `✗ not found` the
    renderer draws. The second one is the answer; the first one was a log record standing
    in the middle of it.
    """
    from zcli_vsphere import log as log_mod

    assert log_mod.console_level(0) is None, (
        "a run nobody asked for logging from prints the command's output and nothing else")
    assert log_mod.console_level(1) == "ERROR"
    assert log_mod.console_level(2) == "INFO"
    assert log_mod.console_level(3) == "DEBUG"
    assert log_mod.console_level(4) == "TRACE"
    assert log_mod.console_level(9) == "TRACE", (
        "-vvvvvvvvv and beyond must clamp to the top of the ladder, not fall off it")
    assert log_mod.console_level(-1) is None, "a negative count is not a level"


def test_the_traceback_needs_more_than_the_error_rung():
    """`-v` is a level, not a debugger. It turns the error line on; the traceback under it
    belongs to DEBUG, where somebody has already said they are reading the log."""
    from zcli_vsphere import log as log_mod

    assert log_mod.TRACEBACK_AT == 3
    assert log_mod.LEVELS[log_mod.TRACEBACK_AT - 1] == "DEBUG"


def test_no_console_sink_is_added_without_a_v(tmp_path, monkeypatch):
    """Asserted at the sink and not only at the ladder, because the two have disagreed:
    the level was computed correctly and the sink was added anyway."""
    import sys

    from loguru import logger

    from zcli_vsphere import log as log_mod

    monkeypatch.setenv("ZCLI_VSPHERE_STATE_DIR", str(tmp_path))
    added: list[object] = []
    real_add = logger.add

    def watch(sink, **kwargs):
        added.append(sink)
        return real_add(sink, **kwargs)

    monkeypatch.setattr(logger, "add", watch)

    log_mod.setup(verbose=0)
    assert sys.stderr not in added, "a default run must not open a console sink"

    added.clear()
    log_mod.setup(verbose=1)
    assert sys.stderr in added, "-v must open one"


def test_a_property_read_the_prefetch_missed_says_so(tmp_path, monkeypatch):
    """The round trip nobody asked for, named at TRACE.

    `PREFETCH` seeds the properties a page is known to want, and anything else is fetched
    one at a time on whatever thread the renderer is on — which is the shape of every
    "why is this page slow" so far. Knowing *which* property turns that from a bisect into
    a one-line change.
    """
    from loguru import logger

    from zcli_vsphere.vsphere import Cached

    class Fake:
        config = "seeded"
        annotation = "fetched lazily"

    said = []
    logger.remove()
    logger.add(said.append, level="TRACE", format="{message}")
    try:
        wrapped = Cached(Fake(), {"config": "seeded"})
        assert wrapped.config == "seeded"
        assert wrapped.annotation == "fetched lazily"
    finally:
        logger.remove()

    lines = [str(record) for record in said]
    assert not any("config" in line for line in lines), (
        "a property served from the prefetch is not a round trip and must not be logged "
        "as one")
    assert any("annotation" in line and "Fake" in line for line in lines), (
        f"the lazy read was not named at TRACE: {lines}")


def test_the_run_clock_starts_at_the_entry_point_and_is_reported_at_the_end():
    """What a run cost, from before the arguments were read to after the wire went quiet.

    Asked for while reading a `-vvvv` run: every line has a timestamp and none of them
    says how long the whole thing took, so the reader is left subtracting the first from
    the last — and the last line was a `Logout` two round trips *after* the answer.
    """
    from loguru import logger

    from zcli_vsphere import telemetry

    said: list[str] = []
    logger.remove()
    logger.add(said.append, level="TRACE", format="{level}|{message}")
    try:
        telemetry.start_run()
        telemetry.finish_run()
    finally:
        logger.remove()

    total = [line for line in said if "|total " in line]
    assert total, f"no total was reported: {said}"
    assert total[0].startswith("DEBUG"), (
        "the total belongs beside the spans it summarises, not two rungs above them")
    # Both numbers or neither: the elapsed time alone sends people to profile the tool
    # when most of it was vCenter answering.
    assert "round trips" in total[0] or "nothing measured" in total[0]

    began = telemetry.run_began()
    assert began != "-" and len(began.split(".")[-1]) == 6, (
        f"the start is written to the microsecond, and it said {began!r}")
    assert telemetry.run_elapsed() >= 0


def test_the_span_table_is_one_rung_above_the_total_and_one_record_per_row():
    """Thirty rows is a report, not a log line — so it waits for the rung that means
    everything, and the one-line summary stands in for it below that.

    One record per row, because the sink writes its time, level and module in front of a
    *record*: a table sent as one record with newlines in it arrives with a single prefix
    and every row after the first starting in column zero, under a stream where nothing
    else does. A table is the one thing that has to line up to be readable at all.
    """
    from loguru import logger

    from zcli_vsphere import telemetry

    telemetry.reset()
    with telemetry.span("soap.Fake.Call"):
        pass

    said: list[str] = []
    logger.remove()
    logger.add(said.append, level="TRACE", format="{level}|{message}")
    try:
        telemetry.start_run()
        telemetry.finish_run()
    finally:
        logger.remove()
        telemetry.reset()

    heading = [line for line in said if "where the time went" in line]
    assert heading and heading[0].startswith("TRACE"), f"not at TRACE: {said}"

    rows = [line for line in said if "soap.Fake.Call" in line]
    assert rows, f"the span is not in the table: {said}"
    assert rows[0].startswith("TRACE|"), "every row is its own record, at the same level"
    # Each record ends in one newline of the sink's own; none may contain another.
    assert not any("\n" in line.rstrip("\n") for line in said), (
        "a record with a newline in it is a table the sink cannot indent")


def test_a_session_is_logged_out_once():
    """`Disconnect` reads `si.content`, which is a call — so against a session that has
    already gone, the reconnect wrapper logs back *in* to answer it, and the second
    teardown opens a session in order to close it. Two round trips, after the run had
    finished and after the total that was supposed to be the last word."""
    from zcli_vsphere import vsphere

    class Si:
        pass

    si = Si()
    calls: list[object] = []
    original = vsphere.Disconnect
    vsphere.Disconnect = calls.append
    try:
        vsphere.close(si)
        vsphere.close(si)
        vsphere._disconnect(si)          # the atexit backstop, firing later
    finally:
        vsphere.Disconnect = original
        vsphere._CLOSED.discard(id(si))

    assert calls == [si], f"logged out {len(calls)} times"


def test_the_cli_closes_only_the_sessions_it_opened():
    """The registry is on the CLI rather than on `connect` on purpose.

    A live test run holds *one* session for the whole file and hands it to each command by
    replacing `Ctx.session`. A teardown that closed every session this process had opened
    would log that one out on the way out of the first command, and the nineteen tests
    after it would each silently reconnect.
    """
    from zcli_vsphere import cli as cli_mod

    assert cli_mod.OPENED == [], (
        "nothing connected in this test, so the entry point has nothing to close")
    source = __import__("inspect").getsource(cli_mod.Ctx.session)
    assert "OPENED.append" in source, (
        "a session the command line opens has to be registered, or it is never closed")


def test_nothing_reaches_the_console_before_the_sinks_are_chosen(tmp_path, monkeypatch):
    """loguru installs a stderr sink at DEBUG when it is imported, and `setup` removes it
    as its first act — which covers every run that reaches `setup` and no others.

    Reported against `zcli-vsphere --version`: it answers from the callback and exits
    before `setup`, and the entry point's `finally` then logs the run's timing. That line
    arrived in loguru's own format, on a command with no `-v` anywhere on it — which is the
    thing the ladder exists to prevent.
    """
    import sys

    from loguru import logger

    from zcli_vsphere import cli as cli_mod
    from zcli_vsphere import log as log_mod

    monkeypatch.setenv("ZCLI_VSPHERE_STATE_DIR", str(tmp_path))

    # A sink of loguru's kind, put back so this test is about the removal and not about
    # whatever the last test left behind.
    logger.remove()
    logger.add(sys.stderr, level="DEBUG")

    added: list[object] = []
    monkeypatch.setattr(logger, "add", lambda sink, **kw: added.append(sink))
    log_mod.silence_until_configured()

    # Nothing is added by silencing — it only takes away.
    assert added == []
    # And a record now goes nowhere rather than to a console nobody asked for.
    logger.bind(mod="test").debug("this must not reach a terminal")

    assert "silence_until_configured" in __import__("inspect").getsource(cli_mod.main), (
        "the entry point has to silence loguru before anything can log")


def test_the_version_is_the_one_in_the_tree():
    """`--version` said 0.3.3 for the whole of 0.3.4's development: it asked the installed
    distribution, and in a checkout the dist-info is whatever the venv was last built at.
    A wheel has the two in step; an editable install is exactly where they drift."""
    from zcli_vsphere import __version__
    from zcli_vsphere.cli import _version

    assert _version() == __version__
