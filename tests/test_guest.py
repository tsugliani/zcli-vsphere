"""Guest operations, the library half: paths, the run protocol, the file guards, the faults.

What is tested here is what an operator meets and what a wrong guess would cost: a path
written the way they would write it, the exact shell line handed to the guest (the one thing
that cannot be checked without a guest, so it is pinned), a run that waits for the end time
and cleans up after itself, a delete that refuses a root and a full directory, and every
guest fault landing on the exit code the CLI contract promises.

The stubs are `SimpleNamespace` managers; the recorded estate's own guest fake is driven by
`tests/test_guest_cli.py` through the commands. The live half — a real `uname -a` through a
real vmtoolsd — is in `tests/test_live_cli.py`.
"""

from __future__ import annotations

import inspect
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as N

import pytest
from pyVmomi import vim

from zcli_vsphere import guest
from zcli_vsphere.errors import AuthFailed, NotFound, TaskFailed, UsageError

pytestmark = pytest.mark.unit

CREDS = guest.Credentials("root", "VMware1!")


# ── paths ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("written,text,is_root", [
    ("/", "/", True),
    ("/var/log", "/var/log", False),
    ("/var/log/", "/var/log", False),
    ("//var//log//", "/var/log", False),
    ("  /etc/hostname ", "/etc/hostname", False),
])
def test_a_posix_path_is_tidied_and_knows_its_root(written, text, is_root):
    where = guest.GuestPath.parse(written)
    assert (where.text, where.is_root, where.windows) == (text, is_root, False)


def test_a_posix_path_walks_up_and_down():
    where = guest.GuestPath.parse("/var/log/syslog")
    assert where.name == "syslog"
    assert where.parent.text == "/var/log"
    assert where.parent.parent.parent.text == "/"
    assert where.parent.parent.parent.parent.text == "/", "a root's parent is the root"
    assert where.parent.child("auth.log").text == "/var/log/auth.log"
    assert guest.GuestPath.parse("/").child("etc").text == "/etc"
    assert guest.GuestPath.parse("/").name == ""


@pytest.mark.parametrize("written,text", [
    ("C:\\", "C:\\"),
    ("c:", "C:\\"),
    ("C:/Users/Administrator", "C:\\Users\\Administrator"),
    ("C:\\Users\\Administrator\\", "C:\\Users\\Administrator"),
    ("D:/Logs//app.log", "D:\\Logs\\app.log"),
])
def test_a_windows_path_takes_either_slash_and_a_bare_drive_is_its_root(written, text):
    where = guest.GuestPath.parse(written)
    assert where.text == text
    assert where.windows
    assert where.is_root == (len(text) == 3)
    root = guest.GuestPath.parse("C:/Users").parent
    assert (root.text, root.is_root) == ("C:\\", True)
    assert root.child("Temp").text == "C:\\Temp"


def test_a_trailing_separator_means_into_this_directory():
    assert guest.GuestPath.parse("/tmp/").directory
    assert not guest.GuestPath.parse("/tmp").directory
    assert guest.GuestPath.parse("C:/Temp/").directory
    assert not guest.GuestPath.parse("/").directory, "the root is a root, not a request"


@pytest.mark.parametrize("written,windows", [
    ("var/log", False), ("", False), ("   ", False), ("/Users", True), ("Users", True),
])
def test_a_relative_or_empty_guest_path_is_refused(written, windows):
    with pytest.raises(UsageError):
        guest.GuestPath.parse(written, windows=windows)


def test_a_mode_reads_the_way_ls_prints_it():
    assert guest.mode_text(0o755) == "rwxr-xr-x"
    assert guest.mode_text(0o640) == "rw-r-----"
    assert guest.mode_text(None) == ""


# ── stubs ────────────────────────────────────────────────────────────────────


def _session(**managers):
    """A session shaped enough for `guest._managers`: the three managers, and an env."""
    ops_manager = N(processManager=managers.get("processes", N()),
                    fileManager=managers.get("files", N()),
                    authManager=managers.get("auth", N()))
    return N(content=N(guestOperationsManager=ops_manager, about=N(instanceUuid="uuid-A")),
             env=N(host="vcsa.lab", insecure=True, name="lab"), si=None)


def _vm(name="web-01", *, family="linuxGuest"):
    return N(name=name, _moId="vm-7", guest=N(toolsRunningStatus="guestToolsRunning",
                                             guestFamily=family, hostName=name, ipAddress="",
                                             net=[]),
             config=N(vAppConfig=None, guestFullName="Debian GNU/Linux 12 (64-bit)"),
             runtime=N(powerState="poweredOn"))


def _info(pid, *, ended=None, code=None):
    return vim.vm.guest.ProcessManager.ProcessInfo(name="sh", pid=pid, owner="root",
                                                  cmdLine="/bin/sh", endTime=ended,
                                                  exitCode=code)


class _Transport:
    """What `guest._transport` hands back on a session that carries `_guest_http`."""

    def __init__(self, data=b"", *, fail=False):
        self.data = data
        self.fail = fail
        self.fetched: list[str] = []
        self.put_calls: list[tuple[str, int]] = []

    def fetch(self, url, *, limit):
        self.fetched.append(url)
        if self.fail:
            raise TaskFailed("could not read the output")
        return self.data[:limit], len(self.data) > limit

    def fetch_to(self, url, path, on_chunk, cancel=None):
        self.fetched.append(url)
        if cancel is not None and cancel.is_set():
            from zcli_vsphere.errors import Aborted

            Path(path).write_bytes(self.data[:1])  # a chunk landed, then the flag was seen
            raise Aborted("download cancelled")
        Path(path).write_bytes(self.data)
        on_chunk(len(self.data))
        return len(self.data)

    def put(self, url, local, size, on_chunk, cancel=None):
        self.put_calls.append((url, size))
        if cancel is not None and cancel.is_set():
            from zcli_vsphere.errors import Aborted

            raise Aborted("upload cancelled")
        on_chunk(size)


# ── the shell line ───────────────────────────────────────────────────────────


def test_the_posix_run_line_quotes_the_command_and_redirects_inside_sh():
    """The redirect has to be *inside* the `-c` string, where the guest's shell reads it;
    outside it, vmtoolsd would hand `>` to `sh` as an argument and the output would be
    nowhere. Pinned exactly, because this is the half of the feature no unit test can see
    the effect of and a quoting slip costs the operator's command."""
    program, arguments = guest.shell_line("echo 'hi there'", windows=False,
                                          capture="/tmp/zcli-1.out")
    assert program == "/bin/sh"
    assert arguments == "-c '( echo '\"'\"'hi there'\"'\"' ) >/tmp/zcli-1.out 2>&1'"
    # The subshell is the point: a redirect binds to the last simple command, so without
    # it a compound line captured only its `exit` — found live, on the first such line.
    _, arguments = guest.shell_line("echo a; echo b 1>&2; exit 4", windows=False,
                                    capture="/tmp/zcli-2.out")
    assert arguments == "-c '( echo a; echo b 1>&2; exit 4 ) >/tmp/zcli-2.out 2>&1'"
    # Detached: the command alone, quoted once.
    assert guest.shell_line("uname -a", windows=False) == ("/bin/sh", "-c 'uname -a'")


def test_the_windows_run_line_uses_cmd_and_quotes_the_capture_file():
    program, arguments = guest.shell_line("dir C:\\", windows=True,
                                          capture=r"C:\Windows\Temp\zcli-1.out")
    assert program == r"C:\Windows\System32\cmd.exe"
    assert arguments == '/c ( dir C:\\ ) > "C:\\Windows\\Temp\\zcli-1.out" 2>&1'
    assert guest.shell_line("ipconfig", windows=True) == (program, "/c ipconfig")


# ── run ──────────────────────────────────────────────────────────────────────


def _run_session(polls_before_end=2, *, code=0, output=b"Linux\n", fail_fetch=False,
                 vanish=False):
    """A guest whose process ends after `polls_before_end` listings, recording every call."""
    calls: list[str] = []
    state = {"polls": 0}

    def list_processes(vm, auth, pids=None):
        calls.append(f"list {pids}")
        state["polls"] += 1
        if vanish:
            return []
        if state["polls"] > polls_before_end:
            return [_info(4242, ended=datetime.now(), code=code)]
        return [_info(4242)]

    def start(vm, auth, spec):
        calls.append(f"start {spec.programPath} {spec.arguments}")
        return 4242

    def temp(vm, auth, prefix, suffix, directory):
        calls.append("temp")
        return f"/tmp/{prefix}0001{suffix}"

    def initiate(vm, auth, path):
        calls.append(f"transfer {path}")
        return N(url="https://*/guestFile?id=1&token=t", size=len(output), attributes=None)

    def delete(vm, auth, path):
        calls.append(f"delete {path}")

    session = _session(
        processes=N(ListProcessesInGuest=list_processes, StartProgramInGuest=start),
        files=N(CreateTemporaryFileInGuest=temp, InitiateFileTransferFromGuest=initiate,
                DeleteFileInGuest=delete))
    session._guest_http = _Transport(output, fail=fail_fetch)
    return session, calls


def test_run_polls_until_the_process_has_an_end_time_and_returns_its_exit_code():
    session, calls = _run_session(polls_before_end=2, code=3, output=b"done\n")
    result = guest.run(session, _vm(), CREDS, "exit 3", poll=0)
    assert (result.exit_code, result.output, result.pid) == (3, "done\n", 4242)
    assert not result.timed_out and not result.detached
    assert calls[0] == "temp"
    assert calls[1] == "start /bin/sh -c '( exit 3 ) >/tmp/zcli-0001.out 2>&1'"
    assert calls.count("list [4242]") == 3, "two polls while running, one that saw the end"
    assert calls[-2:] == ["transfer /tmp/zcli-0001.out", "delete /tmp/zcli-0001.out"]


def test_run_cleans_the_temp_file_even_when_the_download_fails():
    session, calls = _run_session(polls_before_end=0, fail_fetch=True)
    with pytest.raises(TaskFailed):
        guest.run(session, _vm(), CREDS, "uname -a", poll=0)
    assert calls[-1] == "delete /tmp/zcli-0001.out"


def test_run_times_out_without_killing_and_names_the_pid_and_the_file():
    session, calls = _run_session(polls_before_end=10_000, output=b"so far\n")
    result = guest.run(session, _vm(), CREDS, "sleep 300", poll=0, timeout=0.01)
    assert result.timed_out and result.exit_code is None
    assert (result.pid, result.output_path) == (4242, "/tmp/zcli-0001.out")
    assert result.output == "so far\n", "whatever was written by then comes back"
    assert not any(call.startswith("delete") for call in calls), "the file is still being written"
    assert not any("Terminate" in call for call in calls)


def test_a_vanished_process_record_comes_back_with_no_exit_code():
    session, _calls = _run_session(vanish=True)
    result = guest.run(session, _vm(), CREDS, "true", poll=0)
    assert result.exit_code is None and not result.timed_out and not result.detached


def test_detach_starts_the_command_and_creates_nothing_in_the_guest():
    session, calls = _run_session()
    result = guest.run(session, _vm(), CREDS, "apt-get -y upgrade", poll=0, detach=True)
    assert result.detached and result.pid == 4242 and result.output == ""
    assert calls == ["start /bin/sh -c 'apt-get -y upgrade'"]


def test_output_over_the_cap_is_cut_and_says_so():
    session, _calls = _run_session(polls_before_end=0, output=b"x" * 100)
    result = guest.run(session, _vm(), CREDS, "yes", poll=0, max_output=10)
    assert result.truncated and result.output == "x" * 10 and result.output_bytes == 10


def test_an_empty_command_is_refused_before_anything_is_asked():
    session, calls = _run_session()
    with pytest.raises(UsageError):
        guest.run(session, _vm(), CREDS, "   ", poll=0)
    assert calls == []


# ── files ────────────────────────────────────────────────────────────────────


def _file(name, kind="file", size=12, mode=0o644, target=None):
    return vim.vm.guest.FileManager.FileInfo(
        path=name, type=kind, size=size,
        attributes=vim.vm.guest.FileManager.PosixFileAttributes(
            ownerId=0, groupId=1000, permissions=mode, symlinkTarget=target))


def test_list_files_pages_over_remaining_and_drops_the_dot_entries():
    pages = [
        N(files=[_file("."), _file(".."), _file("apt", "directory"), _file("syslog")],
          remaining=2),
        N(files=[_file("auth.log"), _file("README", "symlink", target="/usr/share/doc")],
          remaining=0),
    ]
    asked: list[tuple] = []

    def list_files(vm, auth, path, index, max_results, pattern):
        asked.append((path, index, max_results, pattern))
        return pages.pop(0)

    session = _session(files=N(ListFilesInGuest=list_files))
    listing = guest.list_files(session, _vm(), CREDS, guest.GuestPath.parse("/var/log"),
                               page=4)
    # Directories first, then by name without regard to case: `README` sorts among the
    # files, not above them.
    assert [entry.label for entry in listing.entries] == ["apt/", "auth.log", "README@", "syslog"]
    assert asked == [("/var/log", 0, 4, None), ("/var/log", 4, 4, None)]
    assert not listing.truncated
    link = next(entry for entry in listing.entries if entry.is_link)
    assert link.target == "/usr/share/doc"
    assert link.as_json()["mode"] == "0644" and link.as_json()["owner"] == "root"
    assert link.as_json()["group"] == "1000"


def test_a_listing_stops_at_the_cap_and_says_it_did():
    def list_files(vm, auth, path, index, max_results, pattern):
        return N(files=[_file(f"f{index + i}") for i in range(max_results)], remaining=10_000)

    session = _session(files=N(ListFilesInGuest=list_files))
    listing = guest.list_files(session, _vm(), CREDS, guest.GuestPath.parse("/proc"),
                               page=50, cap=100)
    assert listing.truncated and len(listing.entries) == 100


def test_rm_refuses_a_root_and_a_drive_root_before_asking_the_guest_anything():
    session = _session(files=N(ListFilesInGuest=lambda *a: pytest.fail("asked the guest")))
    for where in ("/", "C:\\"):
        with pytest.raises(UsageError) as raised:
            guest.refuse_unless_removable(session, _vm(), CREDS, guest.GuestPath.parse(where))
        assert "root" in str(raised.value)
    assert guest.refuse_remove(guest.GuestPath.parse("/")) is not None
    assert guest.refuse_remove(guest.GuestPath.parse("/tmp/x")) is None


def test_rm_refuses_a_directory_with_anything_in_it_and_names_the_listing_command():
    def list_files(vm, auth, path, index, max_results, pattern):
        if pattern:  # the stat of /var/log itself
            return N(files=[_file("log", "directory")], remaining=0)
        return N(files=[_file("."), _file(".."), _file("syslog")], remaining=0)

    session = _session(files=N(ListFilesInGuest=list_files))
    with pytest.raises(UsageError) as raised:
        guest.refuse_unless_removable(session, _vm(), CREDS, guest.GuestPath.parse("/var/log"))
    assert "not empty" in str(raised.value)
    assert "vm guest files list web-01 /var/log" in (raised.value.hint or "")


def test_rm_of_something_that_is_not_there_is_not_found():
    session = _session(files=N(ListFilesInGuest=lambda *a: N(files=[], remaining=0)))
    with pytest.raises(NotFound):
        guest.refuse_unless_removable(session, _vm(), CREDS, guest.GuestPath.parse("/nope"))


def test_mv_refuses_a_root_on_either_side():
    session = _session(files=N(ListFilesInGuest=lambda *a: pytest.fail("asked the guest")))
    for src, dst in (("/", "/tmp/x"), ("/tmp/x", "/")):
        with pytest.raises(UsageError):
            guest.move(session, _vm(), CREDS, guest.GuestPath.parse(src),
                       guest.GuestPath.parse(dst))


def test_the_certificate_rule_follows_the_host_the_transfer_url_names():
    """The lab hands back the ESXi host's own address, not `*`: the session's `insecure`
    flag is about vCenter and says nothing about that host's certificate, which is taken
    on trust as the NFC leg takes it. A URL on vCenter itself keeps vCenter's rule."""
    verifying = _session()
    verifying.env = N(host="vcsa.lab", insecure=False, name="lab")
    transport = guest._HttpxTransport(verifying)
    assert transport._verify("https://*/guestFile?id=1&token=t") is True
    assert transport._verify("https://VCSA.lab:443/guestFile?id=1&token=t") is True
    assert transport._verify("https://esxi13.lab:443/guestFile?id=1&token=t") is False
    insecure = _session()  # the stub's env says insecure=True
    assert guest._HttpxTransport(insecure)._verify("https://*/guestFile?id=1") is False


def test_the_transfer_url_takes_the_session_host_for_the_star(monkeypatch):
    """The API hands back `https://*/guestFile?…`; through vCenter the star is vCenter's own
    address, which is also why vCenter's `insecure` rule is the one that applies."""
    seen = {}

    class Client:
        def __init__(self, *, verify, timeout):
            seen["verify"] = verify

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def put(self, url, headers, content):
            seen["url"] = url
            seen["headers"] = headers
            seen["body"] = b"".join(content)
            return N(status_code=200, reason_phrase="OK", read=lambda: b"")

    import httpx

    monkeypatch.setattr(httpx, "Client", Client)
    session = _session()
    session.si = N(_stub=N(cookie="vmware_soap_session=abc"))
    local = Path(__file__)
    size = local.stat().st_size
    sent = []
    guest._HttpxTransport(session).put("https://*/guestFile?id=1&token=t", local, size,
                                       sent.append)
    assert seen["url"] == "https://vcsa.lab/guestFile?id=1&token=t"
    assert seen["verify"] is False, "the session said --insecure"
    assert seen["headers"]["Content-Length"] == str(size), "chunked uploads are refused"
    assert seen["headers"]["Cookie"] == "vmware_soap_session=abc"
    assert sum(sent) == size and len(seen["body"]) == size


def test_upload_lands_inside_a_directory_and_refuses_a_missing_local_file(tmp_path):
    def list_files(vm, auth, path, index, max_results, pattern):
        return N(files=[_file("tmp", "directory")], remaining=0)

    initiated = {}

    def initiate(vm, auth, path, attributes, size, overwrite):
        initiated.update(path=path, size=size, overwrite=overwrite,
                         posix=isinstance(attributes, vim.vm.guest.FileManager.PosixFileAttributes))
        return "https://*/guestFile?id=2&token=u"

    session = _session(files=N(ListFilesInGuest=list_files, InitiateFileTransferToGuest=initiate))
    session._guest_http = _Transport()
    local = tmp_path / "fix.sh"
    local.write_text("echo hi\n")
    result = guest.upload(session, _vm(), CREDS, local, guest.GuestPath.parse("/tmp"))
    assert result.target.text == "/tmp/fix.sh" and result.sent == 8
    assert initiated == {"path": "/tmp/fix.sh", "size": 8, "overwrite": False, "posix": True}
    with pytest.raises(UsageError):
        guest.upload(session, _vm(), CREDS, tmp_path / "missing", guest.GuestPath.parse("/tmp"))


def test_download_refuses_a_local_file_in_the_way_and_writes_whole_or_not_at_all(tmp_path):
    session = _session(files=N(InitiateFileTransferFromGuest=lambda vm, auth, path: N(
        url="https://*/guestFile?id=3&token=d", size=6, attributes=None)))
    session._guest_http = _Transport(b"hello\n")
    where = guest.GuestPath.parse("/etc/hostname")
    result = guest.download(session, _vm(), CREDS, where, tmp_path)
    assert result.local == tmp_path / "hostname" and result.local.read_bytes() == b"hello\n"
    assert not list(tmp_path.glob("*.part"))
    with pytest.raises(UsageError):
        guest.download(session, _vm(), CREDS, where, tmp_path)
    guest.download(session, _vm(), CREDS, where, tmp_path, force=True)


# ── faults → exit codes ──────────────────────────────────────────────────────


@pytest.mark.parametrize("fault,error", [
    (vim.fault.InvalidGuestLogin(), AuthFailed),
    (vim.fault.GuestOperationsUnavailable(), UsageError),
    (vim.fault.ToolsUnavailable(), UsageError),
    (vim.fault.InvalidPowerState(), UsageError),
    (vim.fault.GuestPermissionDenied(), TaskFailed),
    (vim.fault.CannotAccessFile(file="/root/x"), TaskFailed),
    (vim.fault.FileNotFound(file="/nope"), NotFound),
    (vim.fault.GuestProcessNotFound(pid=9), NotFound),
    (vim.fault.FileAlreadyExists(file="/tmp/x"), UsageError),
    (vim.fault.NotAFile(file="/tmp"), UsageError),
    (vim.fault.NotADirectory(file="/etc/hosts"), UsageError),
    (vim.fault.DirectoryNotEmpty(file="/var/log"), UsageError),
    (vim.fault.NoPermission(), TaskFailed),
])
def test_every_guest_fault_maps_to_the_documented_exit_code(fault, error):
    def refuse(*_a, **_kw):
        raise fault

    session = _session(processes=N(ListProcessesInGuest=refuse))
    with pytest.raises(error):
        guest.processes(session, _vm(), CREDS)


def test_a_refused_login_is_its_own_error_so_a_pane_can_ask_again():
    def refuse(*_a, **_kw):
        raise vim.fault.InvalidGuestLogin()

    session = _session(auth=N(ValidateCredentialsInGuest=refuse))
    with pytest.raises(guest.LoginRefused) as raised:
        guest.validate(session, _vm(), CREDS)
    assert raised.value.exit_code == 3
    assert "root" in str(raised.value) and "web-01" in str(raised.value)


def test_require_tools_reads_the_row_and_refuses_with_the_vm_named():
    guest.require_tools({"name": "web-01", "guest.toolsRunningStatus": "guestToolsRunning"})
    with pytest.raises(UsageError) as raised:
        guest.require_tools({"name": "web-01", "guest.toolsRunningStatus": "guestToolsNotRunning"})
    assert "web-01" in str(raised.value)
    # A bare object, when the row did not collect it.
    guest.require_tools({"name": "web-01", "obj": _vm()})


def test_a_guest_password_is_registered_as_a_secret():
    from zcli_vsphere import log

    guest.Credentials("root", "s3cret-guest-pw")
    assert "***" in log.redact("the password was s3cret-guest-pw")


def test_every_guest_write_refuses_a_protected_vm():
    """The guard is in the library, so both surfaces make the same refusal. Read off source,
    as the ops verbs are, so a rewrite that drops one is caught."""
    for name in ("start", "run", "kill", "upload", "remove", "move"):
        assert "refuse_if_protected" in inspect.getsource(getattr(guest, name)), name
    # The reads, and the additive `mkdir`, stay open: a protected object is still readable.
    for name in ("processes", "list_files", "download", "mkdir"):
        assert "refuse_if_protected" not in inspect.getsource(getattr(guest, name)), name


def test_root_of_follows_the_guest_family():
    assert guest.root_of(_vm()).text == "/"
    assert guest.root_of(_vm(family="windowsGuest")).text == "C:\\"
    assert guest.is_windows(_vm(family="windowsGuest"))


# ── stopping a transfer ──────────────────────────────────────────────────────


def test_a_cancelled_download_stops_and_leaves_no_part_file(tmp_path):
    """`esc` in the pane, or the app quitting: the worker sees the flag between chunks and
    the `.part` goes with it — nothing half-written is left beside the destination."""
    import threading

    from zcli_vsphere.errors import Aborted

    session = _session(files=N(InitiateFileTransferFromGuest=lambda vm, auth, path: N(
        url="https://*/guestFile?id=3&token=d", size=6, attributes=None)))
    session._guest_http = _Transport(b"hello\n")
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Aborted):
        guest.download(session, _vm(), CREDS, guest.GuestPath.parse("/etc/hostname"), tmp_path,
                       cancel=cancel)
    assert not list(tmp_path.iterdir()), "a cancelled download left something behind"


def test_a_cancelled_upload_removes_what_had_landed_in_the_guest(tmp_path):
    import threading

    from zcli_vsphere.errors import Aborted

    deleted = []
    session = _session(files=N(
        ListFilesInGuest=lambda *a: N(files=[_file("tmp", "directory")], remaining=0),
        InitiateFileTransferToGuest=lambda *a: "https://*/guestFile?id=2&token=u",
        DeleteFileInGuest=lambda vm, auth, path: deleted.append(path)))
    session._guest_http = _Transport()
    local = tmp_path / "fix.sh"
    local.write_text("echo hi\n")
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Aborted):
        guest.upload(session, _vm(), CREDS, local, guest.GuestPath.parse("/tmp"), cancel=cancel)
    assert deleted == ["/tmp/fix.sh"], "half a file in the guest is worse than none"


def test_abandoning_a_run_stops_polling_and_keeps_the_capture_file():
    """Closing the pane or quitting the app stops the *waiting*, not the command: it carries
    on in the guest, still writing, so its file is not deleted from under it."""
    import threading

    from zcli_vsphere.errors import Aborted

    session, calls = _run_session(polls_before_end=10_000)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(Aborted):
        guest.run(session, _vm(), CREDS, "sleep 300", poll=0, cancel=cancel)
    assert any(call.startswith("start") for call in calls)
    assert not any(call.startswith("delete") for call in calls), "the file is still being written"


def test_the_slow_transfer_threshold_is_a_size_not_a_refusal():
    assert guest.SLOW_TRANSFER_BYTES == 64 * 1024 * 1024
    assert "VMware Tools" in guest.TRANSFER_NOTE and "slow" in guest.TRANSFER_NOTE


def test_processes_are_sorted_like_top_and_a_missing_figure_sorts_last():
    from datetime import datetime

    from zcli_vsphere import guest

    when = datetime(2026, 10, 6, 10, 0)
    rows = [guest.Process(pid=3, name="b", owner="r", cmd="", started=when, cpu_percent=1.0,
                          mem_percent=50.0),
            guest.Process(pid=1, name="c", owner="r", cmd="", started=when, cpu_percent=90.0,
                          mem_percent=0.5),
            guest.Process(pid=2, name="a", owner="r", cmd="", started=when)]
    assert [p.pid for p in guest.sort_processes(rows, "cpu")] == [1, 3, 2]
    assert [p.pid for p in guest.sort_processes(rows, "mem")] == [3, 1, 2]
    assert [p.pid for p in guest.sort_processes(rows, "pid")] == [1, 2, 3]
    assert [p.pid for p in guest.sort_processes(rows, "name")] == [2, 3, 1]


def test_the_usage_figures_come_from_ps_and_a_windows_guest_lists_without_them():
    """One `ps` through the run path, parsed into the records; nothing where the guest
    cannot be asked — a Windows guest has no `ps`."""
    from zcli_vsphere import guest
    from zcli_vsphere.demo import GUEST_PASSWORD, GUEST_USER, DemoSession

    session = DemoSession()
    creds = guest.Credentials(GUEST_USER, GUEST_PASSWORD)
    vm = next(r for r in session.cached("vm") if r["name"] == "zbox-35")["obj"]
    rows = guest.processes_with_usage(session, vm, creds)
    hot = next(p for p in rows if p.name == "zbox-tui")
    assert (hot.cpu_percent, hot.mem_percent) == (93.7, 41.2)
    assert all(p.cpu_percent is not None for p in rows), "every pid in the list was priced"
    assert "cpu_percent" in hot.as_json() and hot.as_json()["mem_percent"] == 41.2

    from types import SimpleNamespace as N

    windows = N(name="win-01", guest=N(guestFamily="windowsGuest"))
    assert guest.usage(session, windows, creds) == {}
