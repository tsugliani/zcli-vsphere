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


def test_readme_documents_the_log_for_every_platform():
    """It documented the Linux path only, which is wrong on macOS and Windows — including
    on the machine this is developed on."""
    from pathlib import Path

    readme = (Path(__file__).parent.parent / "README.md").read_text()
    assert ".local/state/zcli-vsphere" in readme          # Linux
    assert "Library/Application Support/zcli-vsphere" in readme  # macOS
    assert "LOCALAPPDATA" in readme                        # Windows
    assert "config path" in readme  # and the command that prints it, whatever the platform
