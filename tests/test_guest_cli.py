"""`vm guest ps|kill|run|login|logout` and `vm guest files …`, driven as commands.

Against the recorded estate's own guest fake (`demo._GuestOps`): every zbox answers the
lab's login and no other, keeps a small process table and a small tree, and ends a started
program on the second poll. What is asserted is what an operator meets — the exit code, the
payload shape, the plan a dry run prints, the refusal that comes before the password is
asked for — and what the fixture looked like afterwards.

The live half, a real `uname -a` through a real vmtoolsd, is in `tests/test_live_cli.py`.
"""

from __future__ import annotations

import json

import pytest

from tests.clirun import Mutated, demo_session, forbid_mutation, invoke
from zcli_vsphere import config, guest, inventory

pytestmark = pytest.mark.unit

VM = "zbox-35"


def cli(monkeypatch, argv, *, answers=None, session=None):
    return invoke(monkeypatch, argv, session=session or demo_session(), answers=answers)


def payload(monkeypatch, argv, *, session=None):
    result, out = cli(monkeypatch, ["--json", *argv], session=session)
    assert result.exit_code == 0, f"{' '.join(argv)} exited {result.exit_code}: {out[-400:]}"
    return json.loads(out)


# ── ps ───────────────────────────────────────────────────────────────────────


def test_ps_lists_pid_user_name_and_command(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "ps", VM])
    assert result.exit_code == 0, out
    assert "PID" in out and "COMMAND" in out
    assert "systemd" in out and "vmtoolsd" in out
    assert "processes" in out


def test_ps_filters_on_name_owner_or_command_and_says_how_many_of_how_many(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "ps", VM, "--filter", "sshd"])
    assert result.exit_code == 0
    assert "sshd" in out and "systemd-udevd" not in out
    assert " of " in out, "a narrowed listing says what it was narrowed from"


def test_ps_json_opens_with_the_identity_and_carries_machine_values(monkeypatch):
    data = payload(monkeypatch, ["vm", "guest", "ps", VM, "-f", "ssh"])
    assert data["vm"] == VM and data["moref"].startswith("vm-") and data["path"]
    (proc,) = data["processes"]
    assert isinstance(proc["pid"], int) and proc["name"] == "sshd"
    assert proc["running"] is True and proc["exit_code"] is None
    assert set(proc) == {"pid", "name", "owner", "cmd", "started", "ended", "exit_code", "running",
                         "cpu_percent", "mem_percent"}


def test_a_guest_without_tools_is_refused_before_a_password_is_asked_for(monkeypatch):
    from tests.shapes import shaped

    session = shaped(guest_without_tools=True)
    stopped = max(session.cached("vm"), key=lambda row: row["name"])["name"]
    # Without the fixture's login, so a prompt would be the only way to one — and the
    # refusal has to arrive before it.
    result, out = invoke(monkeypatch, ["vm", "guest", "ps", stopped], session=session,
                         guest_login=False)
    assert result.exit_code == 2, out
    assert "Tools" in (result.stderr or "") + out


def test_a_wrong_password_exits_3_and_names_the_login_command(monkeypatch):
    session = demo_session()
    monkeypatch.setenv("ZCLI_VSPHERE_GUEST_PASSWORD", "nope")
    result, out = invoke(monkeypatch, ["vm", "guest", "ps", VM, "-U", "root"], session=session)
    assert result.exit_code == 3, out
    assert "vm guest login" in (result.stderr or "") + out


def test_without_a_login_and_without_a_terminal_the_command_says_what_to_do(monkeypatch):
    """No saved login, no flag, no variable, no terminal to ask on: a usage error that names
    both ways out, rather than Click's silent abort."""
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    result, out = invoke(monkeypatch, ["vm", "guest", "ps", VM], session=demo_session(),
                         guest_login=False)
    assert result.exit_code == 2, out
    assert "vm guest login" in (result.stderr or "") + out


# ── kill ─────────────────────────────────────────────────────────────────────


def test_kill_names_the_process_and_declining_kills_nothing(monkeypatch):
    session = demo_session()
    result, out = cli(monkeypatch, ["vm", "guest", "kill", VM, "612"], answers=[False],
                      session=session)
    assert result.exit_code == 6, out
    assert "sshd" in out and guest.KILL_CONSEQUENCE in out
    assert "sshd" in payload(monkeypatch, ["vm", "guest", "ps", VM, "-f", "sshd"],
                             session=session)["processes"][0]["name"]


def test_kill_with_yes_terminates_it_and_the_listing_no_longer_shows_it(monkeypatch):
    session = demo_session()
    result, out = cli(monkeypatch, ["vm", "guest", "kill", VM, "612", "-y"], session=session)
    assert result.exit_code == 0, out
    assert "killed" in out and "sshd" in out
    assert payload(monkeypatch, ["vm", "guest", "ps", VM, "-f", "sshd"],
                   session=session)["processes"] == []


def test_kill_of_a_pid_that_is_not_there_is_not_found(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "kill", VM, "99999", "-y"])
    assert result.exit_code == 4, out


def test_kill_of_pid_one_is_the_guests_refusal_not_ours(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "kill", VM, "1", "-y"])
    assert result.exit_code == 5, out


def test_kill_dry_run_shows_the_process_and_changes_nothing(monkeypatch):
    session = demo_session()
    forbid_mutation(monkeypatch)
    result, out = cli(monkeypatch, ["--dry-run", "vm", "guest", "kill", VM, "612"],
                      session=session)
    assert result.exit_code == 0, out
    assert "would kill" in out and "sshd" in out and "nothing was changed" in out
    data = payload(monkeypatch, ["--dry-run", "vm", "guest", "kill", VM, "612"], session=session)
    assert data["dry_run"] is True and data["action"] == "kill"
    assert data["process"]["name"] == "sshd" and data["vm"] == VM


# ── run ──────────────────────────────────────────────────────────────────────


def test_run_prints_the_guests_output_raw_and_exits_zero(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "run", VM, "uname -a", "-y"])
    assert result.exit_code == 0, out
    assert out.startswith("Linux zbox-35"), "raw, with nothing drawn in front of it"


def test_run_passes_the_guests_exit_code_through(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "run", VM, "exit 3", "-y"])
    assert result.exit_code == 3, out
    result, out = cli(monkeypatch, ["vm", "guest", "run", VM, "false", "-y"])
    assert result.exit_code == 1, out


def test_run_json_carries_the_output_and_the_exit_code(monkeypatch):
    data = payload(monkeypatch, ["vm", "guest", "run", VM, "hostname", "-y"])
    assert data["vm"] == VM and data["exit_code"] == 0
    assert data["output"].strip().startswith("zbox-35")
    assert data["shell"] == "/bin/sh" and data["detached"] is False and data["timed_out"] is False
    assert isinstance(data["pid"], int)


def test_run_asks_first_and_declining_runs_nothing(monkeypatch):
    forbid_mutation(monkeypatch)
    result, out = cli(monkeypatch, ["vm", "guest", "run", VM, "reboot"], answers=[False])
    assert result.exit_code == 6, out
    assert "RUN" in out and "root" in out


def test_run_detached_prints_the_pid_and_waits_for_nothing(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "run", VM, "sleep 300", "--detach", "-y"])
    assert result.exit_code == 0, out
    assert "started" in out and "pid" in out


def test_run_that_outlives_the_timeout_exits_5_and_names_the_pid(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "run", VM, "sleep 300", "-y",
                                    "--timeout", "0.01"])
    assert result.exit_code == 5, out
    said = " ".join(((result.stderr or "") + out).split())
    assert "still running" in said and "vm guest kill" in said


def test_run_dry_run_prints_the_shell_line_and_never_asks_for_a_password(monkeypatch):
    forbid_mutation(monkeypatch)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    # Without the fixture's login: the plan must still print, saying it would prompt.
    result, out = invoke(monkeypatch, ["--dry-run", "vm", "guest", "run", VM, "uname -a"],
                         session=demo_session(), guest_login=False)
    assert result.exit_code == 0, out
    assert "would run" in out and "/bin/sh" in out and "would prompt" in out
    assert "nothing was run" in out


def test_run_on_a_protected_appliance_is_refused_before_the_plan_or_the_prompt(monkeypatch):
    forbid_mutation(monkeypatch)
    result, out = cli(monkeypatch, ["vm", "guest", "run", "sddcmgr", "uname -a", "-y"])
    assert result.exit_code == 2, out
    assert "PROTECTED" in (result.stderr or "") + out
    result, out = cli(monkeypatch, ["--dry-run", "vm", "guest", "run", "sddcmgr", "uname -a"])
    assert result.exit_code == 2, "the guard runs before the plan"


# ── files ────────────────────────────────────────────────────────────────────


def test_files_list_shows_directories_first_with_their_slash(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "files", "list", VM, "/var/log"])
    assert result.exit_code == 0, out
    assert f"{VM}:/var/log" in out
    assert out.index("apt/") < out.index("syslog")
    assert "file(s)" in out and "folder(s)" in out


def test_files_list_defaults_to_the_root_and_long_adds_mode_and_owner(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "files", "list", VM])
    assert result.exit_code == 0 and f"{VM}:/" in out and "etc/" in out
    result, out = cli(monkeypatch, ["-l", "vm", "guest", "files", "list", VM, "/etc"])
    assert "MODE" in out and "rw-r--r--" in out and "OWNER" in out


def test_files_list_json_mirrors_the_datastore_listing_keys(monkeypatch):
    data = payload(monkeypatch, ["vm", "guest", "files", "list", VM, "/etc"])
    assert data["directory"] == "/etc" and data["truncated"] is False
    entry = next(item for item in data["entries"] if item["name"] == "hostname")
    assert entry["kind"] == "file" and isinstance(entry["size_bytes"], int)
    assert entry["folder"] is False and entry["mode"] == "0644" and entry["owner"] == "root"
    assert entry["path"] == "/etc/hostname"
    link = next(item for item in data["entries"] if item["kind"] == "symlink")
    assert link["symlink_target"].startswith("/usr/share/zoneinfo")


def test_files_list_match_narrows_by_regular_expression(monkeypatch):
    data = payload(monkeypatch, ["vm", "guest", "files", "list", VM, "/etc", "--match", "^host"])
    assert sorted(item["name"] for item in data["entries"]) == ["hostname", "hosts"]


def test_files_list_of_a_missing_directory_is_not_found(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "files", "list", VM, "/nope"])
    assert result.exit_code == 4, out


def test_files_rm_refuses_the_root_and_a_full_directory_before_asking(monkeypatch):
    forbid_mutation(monkeypatch)
    result, out = cli(monkeypatch, ["vm", "guest", "files", "rm", VM, "/", "-y"])
    assert result.exit_code == 2, out
    result, out = cli(monkeypatch, ["vm", "guest", "files", "rm", VM, "/var/log", "-y"])
    assert result.exit_code == 2, out
    assert "not empty" in (result.stderr or "") + out


def test_files_rm_shows_the_file_asks_in_red_and_declining_deletes_nothing(monkeypatch):
    session = demo_session()
    forbid_mutation(monkeypatch)
    result, out = cli(monkeypatch, ["vm", "guest", "files", "rm", VM, "/var/log/dpkg.log"],
                      answers=[False], session=session)
    assert result.exit_code == 6, out
    assert "DELETE" in out and "no undo" in out and guest.REMOVE_FILE_CONSEQUENCE in out


def test_files_rm_with_yes_deletes_a_file_and_an_empty_directory(monkeypatch):
    session = demo_session()
    result, out = cli(monkeypatch, ["vm", "guest", "files", "rm", VM, "/var/log/dpkg.log", "-y"],
                      session=session)
    assert result.exit_code == 0, out
    names = [item["name"] for item in
             payload(monkeypatch, ["vm", "guest", "files", "list", VM, "/var/log"],
                     session=session)["entries"]]
    assert "dpkg.log" not in names
    data = payload(monkeypatch, ["vm", "guest", "files", "rm", VM, "/var/log/apt", "-y"],
                   session=session)
    assert data["deleted"] == "/var/log/apt" and data["kind"] == "directory"


def test_files_rm_dry_run_shows_what_would_go_and_deletes_nothing(monkeypatch):
    session = demo_session()
    forbid_mutation(monkeypatch)
    result, out = cli(monkeypatch, ["--dry-run", "vm", "guest", "files", "rm", VM,
                                    "/var/log/dpkg.log"], session=session)
    assert result.exit_code == 0, out
    assert "dpkg.log" in out and "nothing was deleted" in out
    data = payload(monkeypatch, ["--dry-run", "vm", "guest", "files", "rm", VM,
                                 "/var/log/dpkg.log"], session=session)
    assert data["action"] == "delete" and data["kind"] == "file" and data["bytes"] > 0


def test_files_mkdir_creates_once_and_says_already_there_the_second_time(monkeypatch):
    session = demo_session()
    result, out = cli(monkeypatch, ["vm", "guest", "files", "mkdir", VM, "/tmp/zcli/a/b"],
                      session=session)
    assert result.exit_code == 0 and "created" in out, out
    data = payload(monkeypatch, ["vm", "guest", "files", "mkdir", VM, "/tmp/zcli/a/b"],
                   session=session)
    assert data["created"] is False
    result, out = cli(monkeypatch, ["--dry-run", "vm", "guest", "files", "mkdir", VM, "/tmp/x"],
                      session=session)
    assert "would create" in out and "nothing was created" in out


def test_files_upload_lands_in_the_directory_and_is_refused_over_itself(monkeypatch, tmp_path):
    session = demo_session()
    source = tmp_path / "fix.sh"
    source.write_text("echo fixed\n")
    result, out = cli(monkeypatch, ["vm", "guest", "files", "upload", VM, str(source), "/tmp"],
                      session=session)
    assert result.exit_code == 0, out
    assert "/tmp/fix.sh" in out
    names = [item["name"] for item in
             payload(monkeypatch, ["vm", "guest", "files", "list", VM, "/tmp"],
                     session=session)["entries"]]
    assert "fix.sh" in names
    result, out = cli(monkeypatch, ["vm", "guest", "files", "upload", VM, str(source), "/tmp"],
                      session=session)
    assert result.exit_code == 2, "an upload overwrote without --force"
    data = payload(monkeypatch, ["vm", "guest", "files", "upload", VM, str(source),
                                 "/tmp/fix.sh", "--force"], session=session)
    assert data["guest_path"] == "/tmp/fix.sh" and data["bytes"] == 11


def test_files_upload_dry_run_names_where_it_would_land_and_sends_nothing(monkeypatch, tmp_path):
    forbid_mutation(monkeypatch)
    source = tmp_path / "fix.sh"
    source.write_text("echo fixed\n")
    result, out = cli(monkeypatch, ["--dry-run", "vm", "guest", "files", "upload", VM,
                                    str(source), "/tmp"])
    assert result.exit_code == 0, out
    assert "would upload" in out and "/tmp/fix.sh" in out and "nothing was transferred" in out
    result, out = cli(monkeypatch, ["vm", "guest", "files", "upload", VM,
                                    str(tmp_path / "missing"), "/tmp"])
    assert result.exit_code == 2


def test_files_download_writes_the_file_here_and_refuses_to_overwrite_it(monkeypatch, tmp_path):
    result, out = cli(monkeypatch, ["vm", "guest", "files", "download", VM, "/etc/os-release",
                                    str(tmp_path)])
    assert result.exit_code == 0, out
    assert (tmp_path / "os-release").read_text().startswith("PRETTY_NAME=")
    result, out = cli(monkeypatch, ["vm", "guest", "files", "download", VM, "/etc/os-release",
                                    str(tmp_path)])
    assert result.exit_code == 2, "a download overwrote without --force"
    data = payload(monkeypatch, ["vm", "guest", "files", "download", VM, "/etc/os-release",
                                 str(tmp_path / "renamed"), "--force"])
    assert data["file"].endswith("renamed") and data["bytes"] > 0
    result, out = cli(monkeypatch, ["vm", "guest", "files", "download", VM, "/etc", str(tmp_path)])
    assert result.exit_code == 2, "a directory is not a file"


def test_files_mv_renames_and_declining_moves_nothing(monkeypatch):
    session = demo_session()
    forbid_mutation(monkeypatch)
    result, out = cli(monkeypatch, ["vm", "guest", "files", "mv", VM, "/etc/hosts", "/tmp/hosts"],
                      answers=[False], session=session)
    assert result.exit_code == 6, out
    assert "MOVE" in out
    monkeypatch.undo()
    data = payload(monkeypatch, ["vm", "guest", "files", "mv", VM, "/etc/hosts", "/tmp", "-y"],
                   session=session)
    assert data["from"] == "/etc/hosts" and data["to"] == "/tmp/hosts"
    names = [item["name"] for item in
             payload(monkeypatch, ["vm", "guest", "files", "list", VM, "/tmp"],
                     session=session)["entries"]]
    assert "hosts" in names


def test_the_file_writes_are_refused_on_a_protected_appliance(monkeypatch, tmp_path):
    forbid_mutation(monkeypatch)
    source = tmp_path / "x"
    source.write_text("x")
    for argv in (["files", "rm", "sddcmgr", "/tmp/x", "-y"],
                 ["files", "mv", "sddcmgr", "/tmp/x", "/tmp/y", "-y"],
                 ["files", "upload", "sddcmgr", str(source), "/tmp"],
                 ["kill", "sddcmgr", "612", "-y"]):
        result, out = cli(monkeypatch, ["vm", "guest", *argv])
        assert result.exit_code == 2, (argv, out)


def test_the_mutation_trap_sees_every_guest_write(monkeypatch, tmp_path):
    """The suite's own guard: a run that gets past these funnels has changed nothing."""
    forbid_mutation(monkeypatch)
    source = tmp_path / "x"
    source.write_text("x")
    for argv in (["kill", VM, "612", "-y"], ["run", VM, "true", "-y"],
                 ["files", "mkdir", VM, "/tmp/q"], ["files", "rm", VM, "/etc/hosts", "-y"],
                 ["files", "mv", VM, "/etc/hosts", "/tmp/h", "-y"],
                 ["files", "upload", VM, str(source), "/tmp"]):
        result, out = cli(monkeypatch, ["vm", "guest", *argv])
        assert isinstance(result.exception, Mutated) or result.exit_code != 0, (argv, out)


# ── the saved login ──────────────────────────────────────────────────────────


def _no_env_login(monkeypatch):
    monkeypatch.delenv("ZCLI_VSPHERE_GUEST_USER", raising=False)
    monkeypatch.delenv("ZCLI_VSPHERE_GUEST_PASSWORD", raising=False)


def test_login_tests_the_account_saves_it_and_the_commands_stop_asking(monkeypatch):
    session = demo_session()
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    monkeypatch.setenv("ZCLI_VSPHERE_GUEST_PASSWORD", "VMware1!")
    result, out = invoke(monkeypatch, ["vm", "guest", "login", VM, "-U", "root"], session=session)
    assert result.exit_code == 0, out
    assert "saved" in out and "root@zbox-35" in out and "VMware1!" not in out

    cfg = config.load()
    # Keyed by moref, which the recorded estate assigns: read it rather than spell it, so a
    # lab rebuilt under the same names does not turn this into a test of last month's ids.
    moref = inventory.resolve_one(session, VM, "vm")["moref"]
    entry = config.guest_credential(cfg, guest.vcenter_uuid(session), moref)
    assert entry is not None and entry.user == "root" and entry.name == VM
    assert entry.password == "VMware1!", "no passphrase: stored as the environments are"

    # No flag, no variable, no terminal — and `ps` still answers, from the saved login.
    _no_env_login(monkeypatch)
    result, out = invoke(monkeypatch, ["vm", "guest", "ps", VM], session=session)
    assert result.exit_code == 0, out


def test_login_with_a_wrong_password_saves_nothing(monkeypatch):
    session = demo_session()
    monkeypatch.setenv("ZCLI_VSPHERE_GUEST_PASSWORD", "nope")
    result, out = invoke(monkeypatch, ["vm", "guest", "login", VM, "-U", "root"], session=session)
    assert result.exit_code == 3, out
    assert config.load().guest_credentials == {}
    # `--no-test` is the way past a guest that cannot answer yet — it saves unchecked.
    result, out = invoke(monkeypatch, ["vm", "guest", "login", VM, "-U", "root", "--no-test"],
                         session=session)
    assert result.exit_code == 0 and "not tested" in out, out


def test_login_from_stdin_and_the_listing_never_shows_the_password(monkeypatch):
    session = demo_session()
    _no_env_login(monkeypatch)
    monkeypatch.setattr("typer.get_text_stream", lambda name: __import__("io").StringIO("VMware1!\n"))
    result, out = invoke(monkeypatch, ["vm", "guest", "login", VM, "-U", "root", "--password-stdin"],
                         session=session)
    assert result.exit_code == 0, out
    result, out = invoke(monkeypatch, ["vm", "guest", "login", "--list"], session=session)
    assert result.exit_code == 0 and VM in out and "root" in out and "VMware1!" not in out
    rows = json.loads(invoke(monkeypatch, ["--json", "vm", "guest", "login", "--list"],
                             session=session)[1])
    assert rows[0]["vm"] == VM and rows[0]["user"] == "root" and "password" not in rows[0]
    assert rows[0]["vcenter"] == session.env.name


def test_login_is_sealed_under_the_passphrase_when_one_is_set(monkeypatch):
    session = demo_session()
    monkeypatch.setenv("ZCLI_VSPHERE_PASSPHRASE", "hunter2")
    cfg = config.Config()
    config.set_passphrase(cfg, "hunter2")
    config.save(cfg)
    monkeypatch.setenv("ZCLI_VSPHERE_GUEST_PASSWORD", "VMware1!")
    result, out = invoke(monkeypatch, ["vm", "guest", "login", VM, "-U", "root"], session=session)
    assert result.exit_code == 0 and "sealed" in out, out
    decrypted = config._fernet().decrypt(config.config_path().read_bytes())
    assert b"VMware1!" not in decrypted and b"zcli-enc:" in decrypted
    # And it opens again, for the command that needs it.
    _no_env_login(monkeypatch)
    result, out = invoke(monkeypatch, ["vm", "guest", "ps", VM], session=session)
    assert result.exit_code == 0, out


def test_logout_forgets_it_and_a_second_logout_is_not_found(monkeypatch):
    session = demo_session()
    monkeypatch.setenv("ZCLI_VSPHERE_GUEST_PASSWORD", "VMware1!")
    invoke(monkeypatch, ["vm", "guest", "login", VM, "-U", "root"], session=session)
    data = json.loads(invoke(monkeypatch, ["--json", "vm", "guest", "logout", VM],
                             session=session)[1])
    assert data["forgotten"] is True
    assert config.load().guest_credentials == {}
    result, out = invoke(monkeypatch, ["vm", "guest", "logout", VM], session=session)
    assert result.exit_code == 4, out


def test_login_without_a_vm_or_list_is_a_usage_error(monkeypatch):
    result, out = cli(monkeypatch, ["vm", "guest", "login"])
    assert result.exit_code == 2, out
    result, out = cli(monkeypatch, ["vm", "guest", "login", "--list"])
    assert result.exit_code == 0 and "no guest logins saved" in out


# ── the slow-transfer note ───────────────────────────────────────────────────


def test_a_large_download_is_flagged_as_slow_before_the_bar(monkeypatch, tmp_path):
    """Said, not refused: one amber line naming the size and the reason, above the bar, and
    silent under `--json` and `--quiet`."""
    monkeypatch.setattr(guest, "SLOW_TRANSFER_BYTES", 1000)   # syslog is a couple of MB
    result, out = cli(monkeypatch, ["vm", "guest", "files", "download", VM, "/var/log/syslog",
                                    str(tmp_path)])
    assert result.exit_code == 0, out
    assert "VMware Tools" in out and out.index("VMware Tools") < out.index("download")
    assert (tmp_path / "syslog").exists(), "a note is not a refusal"
    result, out = cli(monkeypatch, ["vm", "guest", "files", "download", VM, "/etc/hostname",
                                    str(tmp_path)])
    assert "VMware Tools" not in out, "a small file gets no lecture"
    result, out = cli(monkeypatch, ["--quiet", "vm", "guest", "files", "download", VM,
                                    "/var/log/syslog", str(tmp_path / "again")])
    assert "VMware Tools" not in out


def test_a_large_upload_is_flagged_as_slow_before_the_bar(monkeypatch, tmp_path):
    monkeypatch.setattr(guest, "SLOW_TRANSFER_BYTES", 10)
    source = tmp_path / "big.bin"
    source.write_bytes(b"x" * 64)
    result, out = cli(monkeypatch, ["vm", "guest", "files", "upload", VM, str(source), "/tmp"])
    assert result.exit_code == 0, out
    assert "VMware Tools" in out and out.index("VMware Tools") < out.index("upload")
    assert "/tmp/big.bin" in out


# ── guest info draws the page's Tools block ──────────────────────────────────


def test_guest_info_draws_the_tools_block_the_vm_page_draws(monkeypatch):
    """Asked for: every row of `vm guest info` was in the grey that means *context*, and the
    Tools rows were the raw API words. It prints the shared `pageview.tools_rows` now — the
    decoded state, the guest-ops line, each address in the IP role with its interface —
    so the command and the page cannot disagree about what Tools is doing."""
    result, out = cli(monkeypatch, ["vm", "guest", "info", VM])
    assert result.exit_code == 0, out
    assert "GUEST" in out and "TOOLS" in out
    assert "running" in out and "guestToolsRunning" not in out, "decoded, not the enum"
    assert "guest ops" in out and "available" in out
    assert "addresses" in out and "10.60.122.35" in out.split("addresses", 1)[1]
    assert out.count("family") == 1, "the shared block carries family; GUEST does not repeat it"
    # The JSON contract is untouched: the raw machine values, as recorded.
    data = payload(monkeypatch, ["vm", "guest", "info", VM])
    assert data["tools_status"] == "guestToolsRunning" and data["ip"] == "10.60.122.35"


def test_ps_lists_heaviest_first_with_the_shares_and_sorts_on_request(monkeypatch):
    """`top`'s order and columns on the command line too: the CPU and memory shares come
    from the guest's own `ps` through the same channel, the heaviest row first, `--sort
    mem` for the other reading, and the payload carries both figures."""
    data = payload(monkeypatch, ["vm", "guest", "ps", VM])
    assert data["sort"] == "cpu"
    first = data["processes"][0]
    assert first["name"] == "zbox-tui" and first["cpu_percent"] == 93.7
    assert first["mem_percent"] == 41.2

    by_mem = payload(monkeypatch, ["vm", "guest", "ps", VM, "--sort", "mem"])
    names = [p["name"] for p in by_mem["processes"]]
    assert names[:3] == ["zbox-tui", "systemd-journal", "vmtoolsd"], names[:3]

    result, out = cli(monkeypatch, ["vm", "guest", "ps", VM])
    assert result.exit_code == 0, out
    header = next(line for line in out.splitlines() if "PID" in line).split()
    assert header == ["PID", "USER", "CPU%", "MEM%", "STARTED", "NAME", "COMMAND"], header
    assert "by cpu" in out and "93.7" in out

    result, out = cli(monkeypatch, ["vm", "guest", "ps", VM, "--sort", "size"])
    assert result.exit_code == 2, "an unknown order is a usage error"
