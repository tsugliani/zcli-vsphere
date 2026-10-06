"""Inside a guest, over VMware Tools: its processes, a command, and its files.

A VM you cannot ssh to still has Tools, and Tools can answer the three questions an
operator opens a console for — *what is running in there*, *run this one thing*, and *get
that file out* (or in). vSphere calls the API guest operations; every call takes the guest's
own login, not vCenter's, and travels the VMX channel rather than the guest's network, so a
VM with no address, a broken firewall or a wrong gateway is exactly the one this is for.

Three groups, one auth, one fault table:

* **processes** — `ListProcessesInGuest`, and `TerminateProcessInGuest` for one of them.
* **run** — `StartProgramInGuest` is fire-and-forget: it returns a PID and nothing else, and
  the API has no stdout. So `run` writes the output to a temporary file *in the guest*,
  waits for the process record to carry an end time, pulls the file back over the transfer
  endpoint and deletes it. That is what "run a command and show me the output" costs over
  Tools, and it is what every tool that offers it does.
* **files** — list, download, upload, mkdir, rm, mv. The transfers are HTTPS to a URL the
  API hands out, with `*` where the host goes: through vCenter, that is vCenter's own
  address and vCenter proxies to the host, so this works from wherever the tool is run.

**The refusals are the library's, so both surfaces make the same ones.** A delete never
takes a root or a directory with anything in it — there is no recursive delete here, by the
same rule `datastore files rm` follows — and every write is refused on a protected VM before
a password is asked for. See `design/README.md` §Guardrails and AGENTS.md §8b.

**Windows is untested, not unsupported.** The lab has no Windows guest. The shell line and
the path rules for one are written from the API's documentation and pinned by tests, so a
correction is one edit; the docstrings say which half that is.
"""

from __future__ import annotations

import re
import shlex
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from pyVmomi import vim, vmodl

from . import config
from .errors import Aborted, AuthFailed, NotFound, TaskFailed, UsageError, fault_text
from .log import mod, register_secret

log = mod("guest")

# Read and written in chunks, as the datastore upload is: a log file is small, a core dump
# is not, and the progress bar is the reason anybody watches a transfer.
CHUNK = 1024 * 1024
# How much of a command's output `run` brings back before it stops reading. Eight MiB is
# more than any terminal shows and less than the disk image somebody will eventually `cat`.
MAX_OUTPUT = 8 * 1024 * 1024
# A finished process keeps its record in Tools for minutes, so this cadence cannot miss an
# end time; `ops.task` polls vCenter at 0.4 s for the same reason.
POLL = 0.5

RUNNING = "guestToolsRunning"
# Above this, a transfer is worth a second thought before it starts. Tools moves a file at
# a few megabytes a second on a good day — a script or a log is a moment, a disk image is
# an afternoon with no way to tell from this side how long it has left. Both surfaces say
# so; neither refuses.
SLOW_TRANSFER_BYTES = 64 * 1024 * 1024
TRANSFER_NOTE = ("transfers go through VMware Tools and are slow — fine for a script or a "
                 "log, not for anything large")
POSIX_SHELL = "/bin/sh"
# `ProgramSpec.programPath` must be absolute and Tools does not expand `%ComSpec%`.
# Unverified against a Windows guest — see the module docstring.
WINDOWS_SHELL = r"C:\Windows\System32\cmd.exe"

# The two sentences a confirmation says, exported so the CLI and the TUI print the same
# words rather than two copies of them.
KILL_CONSEQUENCE = "the process is terminated — it is not asked to exit cleanly"
REMOVE_FILE_CONSEQUENCE = "the file will be DELETED from the guest, and there is no undo from here"
REMOVE_DIR_CONSEQUENCE = "the empty directory will be DELETED from the guest"

ENV_USER = "GUEST_USER"
ENV_PASSWORD = "GUEST_PASSWORD"


class LoginRefused(AuthFailed):
    """The guest did not accept the login. Its own class so a pane can ask again rather than
    show a fault: a wrong password is the one error whose fix is typing."""


# ── credentials ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Credentials:
    """A guest login. `source` says where it came from — the flag, the environment, the
    saved store or a prompt — for the plan and the log, never beside the password."""

    user: str
    password: str
    source: str = ""

    def __post_init__(self) -> None:
        register_secret(self.password)

    def auth(self) -> vim.vm.guest.NamePasswordAuthentication:
        return vim.vm.guest.NamePasswordAuthentication(
            username=self.user, password=self.password, interactiveSession=False)


def vcenter_uuid(session) -> str:
    """The vCenter's `instanceUuid` — what saved guest logins are filed under, the same key
    `protected` uses: a moref means something in exactly one vCenter."""
    return getattr(getattr(session.content, "about", None), "instanceUuid", "") or ""


def saved_credentials(cfg: config.Config, session, row: dict, *,
                      prompt: bool = True) -> Credentials | None:
    """The login remembered for this VM, or `None`.

    `prompt=False` is the TUI's reading: a sealed password whose passphrase is not to hand
    comes back as `None` rather than as a `getpass` under a full-screen app, and the pane
    asks for the login instead.
    """
    entry = config.guest_credential(cfg, vcenter_uuid(session), row.get("moref", ""))
    if entry is None:
        return None
    if not prompt and not config.passphrase_ready(cfg):
        return None
    return Credentials(entry.user, config.open_password(entry.password, cfg), source="saved")


def remember(cfg: config.Config, session, row: dict, user: str, password: str) -> bool:
    """Store a login for this VM and save the config. Returns whether it was sealed."""
    config.put_guest_credential(cfg, vcenter_uuid(session), row.get("moref", ""),
                                user=user, password=password, name=row.get("name", ""),
                                label=getattr(session.env, "name", ""))
    config.save(cfg)
    log.info(f"remembered guest login {user} for {row.get('name')} ({row.get('moref')})")
    return cfg.passphrase is not None


def forget(cfg: config.Config, session, row: dict) -> bool:
    """Drop the login remembered for this VM. Returns whether there was one."""
    gone = config.forget_guest_credential(cfg, vcenter_uuid(session), row.get("moref", ""))
    if gone:
        config.save(cfg)
        log.info(f"forgot guest login for {row.get('name')} ({row.get('moref')})")
    return gone


# ── the rows ─────────────────────────────────────────────────────────────────


_DRIVE = re.compile(r"^[A-Za-z]:(?:[\\/]|$)")


@dataclass(frozen=True)
class GuestPath:
    """An absolute path inside the guest, in the guest's own spelling.

    Two spellings and no third: `/var/log` on a POSIX guest, `C:\\Users` on Windows — where
    `C:/Users` is accepted and rewritten, since a shell on this side eats backslashes. There
    is no working directory to be relative to, so a relative path is refused rather than
    guessed at. `directory` remembers a trailing separator, the way `DsPath` does: it is the
    one way to say *into this directory* that costs no round trip.
    """

    text: str
    windows: bool = False
    directory: bool = False

    @classmethod
    def parse(cls, text: str, *, windows: bool = False) -> GuestPath:
        raw = (text or "").strip()
        if not raw:
            raise UsageError("no guest path given", hint="/var/log   ·   C:\\Users on Windows")
        said_directory = raw.endswith(("/", "\\")) and raw not in ("/", "\\")
        if windows or _DRIVE.match(raw):
            fixed = raw.replace("/", "\\")
            if not _DRIVE.match(fixed):
                raise UsageError(f"{text!r} is not an absolute Windows path",
                                 detail="a path in a Windows guest starts with a drive letter",
                                 hint="C:\\Users\\Administrator")
            drive = fixed[:2].upper()
            rest = "\\".join(part for part in fixed[2:].split("\\") if part)
            return cls(f"{drive}\\{rest}" if rest else f"{drive}\\", windows=True,
                       directory=said_directory)
        if not raw.startswith("/"):
            raise UsageError(f"{text!r} is not an absolute path",
                             detail="guest paths are absolute — there is no working "
                                    "directory to be relative to",
                             hint="/var/log")
        parts = [part for part in raw.split("/") if part]
        return cls("/" + "/".join(parts), directory=said_directory)

    @property
    def sep(self) -> str:
        return "\\" if self.windows else "/"

    @property
    def is_root(self) -> bool:
        return self.text == "/" or bool(re.fullmatch(r"[A-Za-z]:\\", self.text))

    @property
    def name(self) -> str:
        """The last segment; empty at a root."""
        return "" if self.is_root else self.text.rsplit(self.sep, 1)[-1]

    @property
    def parent(self) -> GuestPath:
        """The directory holding this. A root's parent is the root."""
        if self.is_root:
            return GuestPath(self.text, windows=self.windows)
        head = self.text.rsplit(self.sep, 1)[0]
        if self.windows:
            return GuestPath(head if len(head) > 2 else head + "\\", windows=True)
        return GuestPath(head or "/")

    def child(self, name: str) -> GuestPath:
        base = self.text if self.is_root else self.text + self.sep
        return GuestPath(base + name, windows=self.windows)

    @property
    def display(self) -> str:
        return self.text

    def __str__(self) -> str:
        return self.text


def _basename(info_path: str) -> str:
    """The name out of what `ListFilesInGuest` reports as a path.

    The API documents `GuestFileInfo.path` as the complete path and returns the bare name
    on every guest this was tried against. Taking the last segment is right either way.
    """
    tidy = info_path.replace("\\", "/").rstrip("/")
    return tidy.rsplit("/", 1)[-1] or info_path


def mode_text(mode: int | None) -> str:
    """`rwxr-xr-x` out of the numeric mode — what `ls -l` prints and what a person reads."""
    if mode is None:
        return ""
    bits = "rwx" * 3
    return "".join(bits[i] if mode & (0o400 >> i) else "-" for i in range(9))


def _owner_text(uid: int | None) -> str | None:
    """A POSIX id as a name where one is certain. Tools reports ids, not names, and uid 0
    is root on every POSIX guest; the rest are shown as the number they are."""
    if uid is None:
        return None
    return "root" if int(uid) == 0 else str(uid)


@dataclass(frozen=True)
class GuestEntry:
    """One row of a guest directory listing."""

    path: GuestPath
    kind: str                     # "file" | "directory" | "symlink", as the API says it
    size: int = 0
    modified: datetime | None = None
    accessed: datetime | None = None
    owner: str | None = None
    group: str | None = None
    mode: int | None = None
    target: str | None = None     # where a symlink points

    @classmethod
    def from_info(cls, base: GuestPath, info) -> GuestEntry:
        attrs = getattr(info, "attributes", None)
        posix = isinstance(attrs, vim.vm.guest.FileManager.PosixFileAttributes)
        mode = getattr(attrs, "permissions", None) if posix else None
        return cls(
            path=base.child(_basename(str(info.path))),
            kind=str(info.type or "file"),
            size=int(info.size or 0),
            modified=getattr(attrs, "modificationTime", None),
            accessed=getattr(attrs, "accessTime", None),
            owner=_owner_text(getattr(attrs, "ownerId", None)) if posix else None,
            group=_owner_text(getattr(attrs, "groupId", None)) if posix else None,
            mode=int(mode) if mode is not None else None,
            target=getattr(attrs, "symlinkTarget", None) or None,
        )

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def is_dir(self) -> bool:
        return self.kind == "directory"

    @property
    def is_link(self) -> bool:
        return self.kind == "symlink"

    @property
    def label(self) -> str:
        """What to call it on screen: a directory wears its slash, a link its `@`."""
        return self.name + ("/" if self.is_dir else "@" if self.is_link else "")

    def as_json(self) -> dict:
        return {
            "name": self.name,
            "path": self.path.display,
            "kind": self.kind,
            "size_bytes": self.size,
            "modified": self.modified.isoformat() if self.modified else None,
            "accessed": self.accessed.isoformat() if self.accessed else None,
            "owner": self.owner,
            "group": self.group,
            # Octal as a string: `420` is what `0644` looks like as an integer, and nobody
            # reads it back.
            "mode": format(self.mode & 0o7777, "04o") if self.mode is not None else None,
            "symlink_target": self.target,
            "folder": self.is_dir,
        }


@dataclass(frozen=True)
class Listing:
    """What a directory holds, and whether the cap cut it short."""

    entries: list[GuestEntry]
    truncated: bool = False


@dataclass(frozen=True)
class Process:
    pid: int
    name: str
    owner: str
    cmd: str
    started: datetime | None = None
    ended: datetime | None = None
    exit_code: int | None = None
    # What the guest's own `ps` says, when it could be asked (`usage`): Tools' process list
    # carries no figures, and a process list nobody can sort by load is not `top`.
    cpu_percent: float | None = None
    mem_percent: float | None = None

    @classmethod
    def from_info(cls, info) -> Process:
        return cls(pid=int(info.pid), name=str(info.name or ""), owner=str(info.owner or ""),
                   cmd=str(info.cmdLine or ""), started=info.startTime, ended=info.endTime,
                   exit_code=info.exitCode)

    @property
    def running(self) -> bool:
        return self.ended is None

    def as_json(self) -> dict:
        return {
            "pid": self.pid,
            "name": self.name,
            "owner": self.owner,
            "cmd": self.cmd,
            "started": self.started.isoformat() if self.started else None,
            "ended": self.ended.isoformat() if self.ended else None,
            "exit_code": self.exit_code,
            "running": self.running,
            "cpu_percent": self.cpu_percent,
            "mem_percent": self.mem_percent,
        }


@dataclass(frozen=True)
class RunResult:
    """What came back from a command: its output and the code it left with.

    `exit_code` is `None` in three cases the fields tell apart: `detached` (nobody waited),
    `timed_out` (it is still running, as `pid`, writing `output_path`), or neither — the
    process record vanished before it was read, which Tools does after a few minutes and a
    guest reboot does at once.
    """

    pid: int
    command: str
    shell: str
    exit_code: int | None
    output: str = ""
    output_bytes: int = 0
    truncated: bool = False
    duration_s: float = 0.0
    detached: bool = False
    timed_out: bool = False
    output_path: str | None = None

    def as_json(self) -> dict:
        return {
            "pid": self.pid,
            "command": self.command,
            "shell": self.shell,
            "exit_code": self.exit_code,
            "output": self.output,
            "output_bytes": self.output_bytes,
            "truncated": self.truncated,
            "duration_s": round(self.duration_s, 3),
            "detached": self.detached,
            "timed_out": self.timed_out,
            "output_path": self.output_path,
        }


@dataclass
class Transfer:
    """How far a transfer has got, for whoever is drawing the bar — the twin of
    `files.Progress`. `target` is where it lands, decided before the first byte."""

    total: int
    sent: int = 0
    target: GuestPath | None = None
    local: Path | None = None     # the file on this side, once a download has decided it

    @property
    def percent(self) -> float:
        return 100.0 * self.sent / self.total if self.total else 100.0


# ── the guest, and whether it can answer ──────────────────────────────────────


def tools_running(row: dict) -> bool:
    """Read off the row first — every listing collects it — and off the object when a bare
    one was handed over, the way the actions pane decides the same thing."""
    status = row.get("guest.toolsRunningStatus")
    if status is None:
        guest = getattr(row.get("obj"), "guest", None)
        status = getattr(guest, "toolsRunningStatus", None)
    return status == RUNNING


def require_tools(row: dict) -> None:
    """Refuse before a password is asked for: nothing below works without Tools, and the
    fault vCenter sends instead names neither the VM nor the fix."""
    if not tools_running(row):
        raise UsageError(
            f"VMware Tools is not running in {row.get('name', '?')}",
            detail="guest operations need a powered-on VM with Tools running",
            hint=f"zcli-vsphere vm guest info {row.get('name', '')}".rstrip(),
        )


def is_windows(vm) -> bool:
    guest = getattr(vm, "guest", None)
    return (getattr(guest, "guestFamily", "") or "") == "windowsGuest"


def root_of(vm) -> GuestPath:
    """Where a file browser starts: the one root a POSIX guest has, or the system drive."""
    return GuestPath("C:\\", windows=True) if is_windows(vm) else GuestPath("/")


def _managers(session):
    """The three guest managers, read once per session.

    `content.guestOperationsManager` is on the service content already fetched; each of the
    three managers hanging off it is a property read — a round trip — so the pane that
    refreshes every few seconds would otherwise pay three before it asked its question.
    """
    cached = getattr(session, "_guest_managers", None)
    if cached is None:
        manager = session.content.guestOperationsManager
        cached = (manager.processManager, manager.fileManager, manager.authManager)
        session._guest_managers = cached
    return cached


@contextmanager
def _faults(what: str, vm, creds: Credentials | None = None, *, path: str = ""):
    """Every guest fault as the error that names the actual problem and the exit code a
    script can branch on. Ordered from the specific to the general, since most of these are
    one `FileFault` or `GuestOperationsFault` family."""
    name = getattr(vm, "name", "?")
    user = creds.user if creds else "?"
    try:
        yield
    except vim.fault.InvalidGuestLogin as exc:
        raise LoginRefused(
            f"guest login failed for {user} on {name}", detail=fault_text(exc),
            hint=f"zcli-vsphere vm guest login {name}   ·   or -U USER",
        ) from exc
    except vim.fault.GuestProcessNotFound as exc:
        raise NotFound(f"no process {getattr(exc, 'pid', '?')} in {name}",
                       hint=f"zcli-vsphere vm guest ps {name}") from exc
    except vim.fault.FileNotFound as exc:
        raise NotFound(f"no such file or directory in {name}: "
                       f"{path or getattr(exc, 'file', '')}") from exc
    except vim.fault.FileAlreadyExists as exc:
        raise UsageError(f"{path or getattr(exc, 'file', '')} is already there in {name}",
                         hint="--force to replace it, or another name") from exc
    except vim.fault.NotAFile as exc:
        raise UsageError(f"{path or getattr(exc, 'file', '')} is a directory, not a file",
                         hint=f"zcli-vsphere vm guest files list {name} {path}".rstrip()) from exc
    except vim.fault.NotADirectory as exc:
        raise UsageError(f"{path or getattr(exc, 'file', '')} is a file, not a directory",
                         hint=f"zcli-vsphere vm guest files download {name} {path}".rstrip()
                         ) from exc
    except vim.fault.DirectoryNotEmpty as exc:
        raise UsageError(f"{path or getattr(exc, 'file', '')} is not empty",
                         detail="this tool deletes a file or an empty directory — there is "
                                "no recursive delete",
                         hint=f"zcli-vsphere vm guest files list {name} {path}".rstrip()) from exc
    except (vim.fault.GuestPermissionDenied, vim.fault.CannotAccessFile) as exc:
        raise TaskFailed(f"{user} may not {what} in {name}", detail=fault_text(exc)) from exc
    except (vim.fault.GuestOperationsUnavailable, vim.fault.ToolsUnavailable,
            vim.fault.InvalidState, vim.fault.InvalidPowerState,
            vim.fault.OperationDisabledByGuest, vim.fault.OperationNotSupportedByGuest,
            vim.fault.GuestComponentsOutOfDate) as exc:
        raise UsageError(f"guest operations are not available on {name}",
                         detail=fault_text(exc),
                         hint="the VM must be powered on with VMware Tools running") from exc
    except vmodl.MethodFault as exc:
        raise TaskFailed(f"could not {what} in {name}", detail=fault_text(exc)) from exc


def validate(session, vm, creds: Credentials) -> None:
    """Ask the guest whether it accepts this login, and nothing else."""
    _, _, auth_manager = _managers(session)
    with _faults("log in", vm, creds):
        auth_manager.ValidateCredentialsInGuest(vm, creds.auth())


# ── processes ────────────────────────────────────────────────────────────────


def processes(session, vm, creds: Credentials, pids: list[int] | None = None) -> list[Process]:
    procs, _, _ = _managers(session)
    with _faults("list processes", vm, creds):
        found = procs.ListProcessesInGuest(vm, creds.auth(), list(pids) if pids else None)
    return sorted((Process.from_info(info) for info in found or []), key=lambda p: p.pid)


# The one question `ps` is asked: every process, its pid and its share of the CPU and the
# memory, no header. POSIX `ps`, so it is the same on Debian, RHEL and Photon; Windows has
# no equivalent on the command line and its figures stay `—`.
USAGE_COMMAND = "ps -eo pid=,pcpu=,pmem="
USAGE_TIMEOUT = 20.0

# How a process list can be ordered, in the order the keys cycle. `cpu` first because it
# is what `top` opens on and what somebody opening a process list is looking for.
SORTS = ("cpu", "mem", "pid", "name")


def usage(session, vm, creds: Credentials, *, timeout: float = USAGE_TIMEOUT) -> dict[int, tuple[float, float]]:
    """`{pid: (cpu %, memory %)}` from the guest's own `ps`, or nothing where it cannot be asked.

    Nothing rather than an error, deliberately: the figures decorate a list that Tools
    answered without them. A Windows guest has no `ps`; a protected VM refuses `guest run`
    (a command inside a management appliance is an outage by another route, so the guard
    holds even for a read); a guest whose `ps` fails or prints something else is a guest
    with a plain list.
    """
    from .errors import Protected

    if is_windows(vm):
        return {}
    try:
        result = run(session, vm, creds, USAGE_COMMAND, timeout=timeout)
    except Protected:
        return {}
    except Exception as exc:  # noqa: BLE001 - a decoration never fails the listing
        log.info(f"usage unavailable in {getattr(vm, 'name', '?')}: {exc!r}")
        return {}
    if result.exit_code != 0:
        log.info(f"usage unavailable in {vm.name}: ps exited {result.exit_code}")
        return {}
    found: dict[int, tuple[float, float]] = {}
    for line in result.output.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        try:
            found[int(parts[0])] = (float(parts[1]), float(parts[2]))
        except ValueError:
            continue
    return found


def processes_with_usage(session, vm, creds: Credentials) -> list[Process]:
    """The process list, each row carrying what `ps` says it costs — one listing and one
    command, so the two surfaces draw the same figures from the same two round trips."""
    rows = processes(session, vm, creds)
    figures = usage(session, vm, creds) if rows else {}
    if not figures:
        return rows
    return [replace(proc, cpu_percent=figures[proc.pid][0], mem_percent=figures[proc.pid][1])
            if proc.pid in figures else proc for proc in rows]


def sort_processes(rows: list[Process], key: str) -> list[Process]:
    """Ordered as `top` orders: the heaviest first for `cpu` and `mem`, a row with no
    figure after every row with one; `pid` and `name` ascending."""
    if key == "cpu":
        return sorted(rows, key=lambda p: (p.cpu_percent is None, -(p.cpu_percent or 0), p.pid))
    if key == "mem":
        return sorted(rows, key=lambda p: (p.mem_percent is None, -(p.mem_percent or 0), p.pid))
    if key == "name":
        return sorted(rows, key=lambda p: (p.name.lower(), p.pid))
    return sorted(rows, key=lambda p: p.pid)


def kill(session, vm, creds: Credentials, pid: int) -> Process:
    """Terminate one process, looked up first so the caller can say what died."""
    from . import ops

    ops.refuse_if_protected(vm, "guest kill")
    found = processes(session, vm, creds, [pid])
    if not found:
        raise NotFound(f"no process {pid} in {vm.name}", hint=f"zcli-vsphere vm guest ps {vm.name}")
    procs, _, _ = _managers(session)
    with _faults(f"kill pid {pid}", vm, creds):
        procs.TerminateProcessInGuest(vm, creds.auth(), pid)
    log.info(f"killed pid {pid} ({found[0].name}) in {vm.name}")
    return found[0]


def start(session, vm, creds: Credentials, program: str, arguments: str, *,
          cwd: str | None = None) -> int:
    """`StartProgramInGuest`. The one funnel every run goes through — captured, detached,
    from either surface — so the protection guard and the test trap sit here."""
    from . import ops

    ops.refuse_if_protected(vm, "guest run")
    procs, _, _ = _managers(session)
    spec = vim.vm.guest.ProcessManager.ProgramSpec(
        programPath=program, arguments=arguments, workingDirectory=cwd)
    with _faults("run a program", vm, creds):
        pid = procs.StartProgramInGuest(vm, creds.auth(), spec)
    log.info(f"started pid {pid} in {vm.name}: {program} {arguments}")
    return int(pid)


def shell_line(command: str, *, windows: bool, capture: str | None = None) -> tuple[str, str]:
    """`(program, arguments)` that runs `command` through the guest's shell, redirecting
    everything into `capture` when one is given.

    POSIX: vmtoolsd splits `arguments` with glib's `g_shell_parse_argv`, which honours
    single quotes the way a shell does, so `shlex.quote` is the right quoting and the
    redirect goes *inside* the `-c` string where the guest's `sh` reads it. Windows: the
    string is handed to `CreateProcess` verbatim and `cmd /c` does its own parsing.

    The command runs in a **subshell** and the redirect is on the subshell, not on the
    line: a redirect binds to the last simple command, so `echo a; echo b 1>&2; exit 4`
    with `>file 2>&1` appended captured only the `exit` — nothing — and the first live run
    of a compound line came back empty with the right exit code. `exit N` inside the
    subshell is still the shell's own status, so the code comes back untouched.
    """
    if windows:
        line = command if capture is None else f'( {command} ) > "{capture}" 2>&1'
        return WINDOWS_SHELL, f"/c {line}"
    line = command if capture is None else f"( {command} ) >{shlex.quote(capture)} 2>&1"
    return POSIX_SHELL, f"-c {shlex.quote(line)}"


def _check_cancel(cancel, what: str) -> None:
    """`cancel` is anything with `is_set()` — a `threading.Event`, or the TUI's wrapper that
    also reads its worker's cancellation, so quitting the app ends a transfer too."""
    if cancel is not None and cancel.is_set():
        raise Aborted(f"{what} cancelled")


def _await_exit(session, vm, creds: Credentials, pid: int, *, timeout: float, poll: float,
                on_wait: Callable[[float, int], None] | None,
                started_at: float, cancel=None) -> tuple[int | None, bool, bool]:
    """`(exit_code, timed_out, vanished)` once the process has ended or the clock has.
    `cancel` stops the *waiting*, not the command — it carries on in the guest."""
    while True:
        _check_cancel(cancel, "waiting for the command")
        found = processes(session, vm, creds, [pid])
        if not found:
            return None, False, True
        if found[0].ended is not None:
            return found[0].exit_code, False, False
        elapsed = time.monotonic() - started_at
        if timeout and elapsed >= timeout:
            return None, True, False
        if on_wait:
            on_wait(elapsed, pid)
        time.sleep(poll)


def _delete_quietly(session, vm, creds: Credentials, path: str) -> None:
    """Best effort: the output file is the guest's temp dir's problem if this fails, and a
    warning in the log beats failing a run whose answer is already in hand."""
    _, files_mgr, _ = _managers(session)
    try:
        files_mgr.DeleteFileInGuest(vm, creds.auth(), path)
    except Exception as exc:  # noqa: BLE001 - cleanup must not mask the result
        log.warning(f"could not delete {path} in {vm.name}: {fault_text(exc)}")


def run(session, vm, creds: Credentials, command: str, *, timeout: float = 600.0,
        poll: float = POLL, detach: bool = False, cwd: str | None = None,
        max_output: int = MAX_OUTPUT,
        on_wait: Callable[[float, int], None] | None = None, cancel=None) -> RunResult:
    """Run a shell line in the guest and bring its output and exit code back.

    The protocol, since the API offers none: a temporary file is created in the guest's
    temp directory; the shell runs the command with stdout and stderr redirected into it —
    one file, merged, because two files is two downloads and a lost ordering; the process
    record is polled until it carries an end time; the file is pulled back and deleted.

    A **timeout does not kill** the process — it may be the long job the operator meant —
    so it leaves the file in place and names both in the result. `detach` starts the
    command and returns the PID, with nothing created in the guest.
    """
    from . import ops

    command = command.strip()
    if not command:
        raise UsageError("no command given", hint='zcli-vsphere vm guest run VM "uname -a"')
    # Before the temporary file, not only in `start`: a refused run must leave nothing behind.
    ops.refuse_if_protected(vm, "guest run")

    windows = is_windows(vm)
    started_at = time.monotonic()
    if detach:
        program, arguments = shell_line(command, windows=windows)
        pid = start(session, vm, creds, program, arguments, cwd=cwd)
        return RunResult(pid=pid, command=command, shell=program, exit_code=None, detached=True,
                         duration_s=time.monotonic() - started_at)

    _, files_mgr, _ = _managers(session)
    with _faults("create a temporary file", vm, creds):
        out = str(files_mgr.CreateTemporaryFileInGuest(vm, creds.auth(), "zcli-", ".out", None))
    program, arguments = shell_line(command, windows=windows, capture=out)

    timed_out = abandoned = False
    try:
        pid = start(session, vm, creds, program, arguments, cwd=cwd)
        try:
            exit_code, timed_out, vanished = _await_exit(
                session, vm, creds, pid, timeout=timeout, poll=poll, on_wait=on_wait,
                started_at=started_at, cancel=cancel)
        except Aborted:
            abandoned = True  # still running, still writing: the file is its
            raise
        with _faults("read the output", vm, creds, path=out):
            info = files_mgr.InitiateFileTransferFromGuest(vm, creds.auth(), out)
        raw, truncated = _transport(session).fetch(info.url, limit=max_output)
    finally:
        if not timed_out and not abandoned:
            _delete_quietly(session, vm, creds, out)

    duration = time.monotonic() - started_at
    log.info(f"ran in {vm.name}: {command!r} → exit {exit_code} "
             f"({len(raw)} bytes, {duration:.1f}s{', timed out' if timed_out else ''}"
             f"{', record gone' if vanished else ''})")
    return RunResult(pid=pid, command=command, shell=program, exit_code=exit_code,
                     output=raw.decode("utf-8", errors="replace"), output_bytes=len(raw),
                     truncated=truncated, duration_s=duration, timed_out=timed_out,
                     output_path=out if timed_out else None)


# ── the transfer leg ─────────────────────────────────────────────────────────


class _HttpxTransport:
    """The HTTPS leg of a guest file transfer, to the URL the API handed out.

    The API documents `*` standing for the host, to be replaced with the address the
    session connects to; the lab hands back the ESXi host's own name instead, and the
    transfer goes straight to it. Both are handled: `*` becomes vCenter, and the certificate
    rule follows whichever host the URL names (`_verify`). The URL carries its own token;
    the session cookie rides along as it does on every other transfer here.
    """

    def __init__(self, session):
        self.session = session

    def _url(self, url: str) -> str:
        return url.replace("*", self.session.env.host, 1)

    def _verify(self, url: str) -> bool:
        """Whose certificate is on this leg. Against the lab the URL named the ESXi host
        itself (`https://esxi13…/guestFile?…`), not vCenter — so the session's `insecure`
        says nothing about the certificate that will be presented, and the host's own is
        taken on trust the way the NFC leg takes it on import and export. When the URL is
        vCenter's, vCenter's rule applies."""
        from urllib.parse import urlsplit

        host = (urlsplit(self._url(url)).hostname or "").lower()
        if host == self.session.env.host.lower():
            return not self.session.env.insecure
        return False

    def _headers(self) -> dict[str, str]:
        stub = getattr(getattr(self.session, "si", None), "_stub", None)
        cookie = getattr(stub, "cookie", None)
        return {"Cookie": cookie} if cookie else {}

    def _client(self, url: str):
        import httpx

        return httpx.Client(verify=self._verify(url),
                            timeout=httpx.Timeout(30.0, read=600.0, write=600.0))

    @staticmethod
    def _check(response, what: str, where: str) -> None:
        if response.status_code not in (200, 201):
            body = response.read().decode("utf-8", errors="replace") \
                if hasattr(response, "read") else ""
            raise TaskFailed(f"could not {what} {where}",
                             detail=f"HTTP {response.status_code} {response.reason_phrase} · "
                                    f"{body.strip()[:160]}")

    def fetch(self, url: str, *, limit: int) -> tuple[bytes, bool]:
        """Up to `limit` bytes, and whether there were more."""
        chunks: list[bytes] = []
        total = 0
        truncated = False
        with self._client(url) as client, \
                client.stream("GET", self._url(url), headers=self._headers()) as response:
            self._check(response, "read", "the output")
            for chunk in response.iter_bytes(CHUNK):
                if total + len(chunk) > limit:
                    chunks.append(chunk[: limit - total])
                    truncated = True
                    break
                chunks.append(chunk)
                total += len(chunk)
        return b"".join(chunks), truncated

    def fetch_to(self, url: str, path: Path, on_chunk: Callable[[int], None],
                 cancel=None) -> int:
        total = 0
        with self._client(url) as client, \
                client.stream("GET", self._url(url), headers=self._headers()) as response:
            self._check(response, "download", str(path))
            with path.open("wb") as handle:
                for chunk in response.iter_bytes(CHUNK):
                    _check_cancel(cancel, "download")
                    handle.write(chunk)
                    total += len(chunk)
                    on_chunk(len(chunk))
        return total

    def put(self, url: str, local: Path, size: int, on_chunk: Callable[[int], None],
            cancel=None) -> None:
        def watched():
            with local.open("rb") as handle:
                while chunk := handle.read(CHUNK):
                    # Raised from inside the body iterator, which ends the request: httpx
                    # closes the connection and the exception comes out of `client.put`.
                    _check_cancel(cancel, "upload")
                    on_chunk(len(chunk))
                    yield chunk

        headers = {**self._headers(), "Content-Type": "application/octet-stream",
                   # An explicit length: the endpoint refuses a chunked upload, as the
                   # datastore one does.
                   "Content-Length": str(size)}
        with self._client(url) as client:
            response = client.put(self._url(url), headers=headers, content=watched())
        self._check(response, "upload", local.name)


def _transport(session):
    """The transport this session uses — the fixture supplies its own, so a test never
    reaches a network. The same seam `rest.client_for` reads."""
    return getattr(session, "_guest_http", None) or _HttpxTransport(session)


# ── files ────────────────────────────────────────────────────────────────────


def stat(session, vm, creds: Credentials, path: GuestPath) -> GuestEntry | None:
    """One entry, or `None` when nothing is there. A root is always a directory."""
    if path.is_root:
        return GuestEntry(path=path, kind="directory")
    _, files_mgr, _ = _managers(session)
    pattern = f"^{re.escape(path.name)}$"
    with _faults("read", vm, creds, path=path.display):
        answer = files_mgr.ListFilesInGuest(vm, creds.auth(), path.parent.text, 0, 2, pattern)
    for info in answer.files or []:
        if _basename(str(info.path)) == path.name:
            return GuestEntry.from_info(path.parent, info)
    return None


def list_files(session, vm, creds: Credentials, path: GuestPath, *, match: str | None = None,
               page: int = 200, cap: int = 5000) -> Listing:
    """What a directory holds, directories first. Pages over `remaining` until the API says
    there is none, and stops at `cap` — a listing of `/proc` is not a listing."""
    _, files_mgr, _ = _managers(session)
    auth = creds.auth()
    entries: list[GuestEntry] = []
    index = 0
    truncated = False
    with _faults("list files", vm, creds, path=path.display):
        while True:
            answer = files_mgr.ListFilesInGuest(vm, auth, path.text, index, page, match or None)
            found = list(answer.files or [])
            for info in found:
                if _basename(str(info.path)) in (".", ".."):
                    continue
                entries.append(GuestEntry.from_info(path, info))
            index += len(found)
            if not found or int(answer.remaining or 0) <= 0:
                break
            if len(entries) >= cap:
                truncated = True
                log.warning(f"{path.display} in {vm.name}: stopped listing at {cap} entries")
                break
    entries.sort(key=lambda entry: (not entry.is_dir, entry.name.lower()))
    return Listing(entries, truncated)


def lands_at(session, vm, creds: Credentials, local: Path, path: GuestPath) -> GuestPath:
    """Where an upload goes: into `path` when it is a directory, or at `path` itself."""
    if path.is_root or path.directory:
        return path.child(local.name)
    there = stat(session, vm, creds, path)
    if there is not None and there.is_dir:
        return path.child(local.name)
    return path


def download(session, vm, creds: Credentials, path: GuestPath, local: Path, *,
             force: bool = False, on_progress: Callable[[Transfer], None] | None = None,
             cancel=None) -> Transfer:
    """Bring one file out of the guest, streamed to a `.part` beside the destination and
    renamed when whole. The only write is to the operator's own disk, and even that is
    refused over an existing file without `force`. `cancel` (anything with `is_set()`) stops
    it between chunks; the `.part` goes with it."""
    local = Path(local).expanduser()
    if local.is_dir():
        local = local / path.name
    if local.exists() and not force:
        raise UsageError(f"{local} is already there", hint="--force to replace it, or another name")

    _, files_mgr, _ = _managers(session)
    with _faults("download", vm, creds, path=path.display):
        info = files_mgr.InitiateFileTransferFromGuest(vm, creds.auth(), path.text)
    transfer = Transfer(total=int(info.size or 0), target=path, local=local)

    def advance(count: int) -> None:
        transfer.sent += count
        if on_progress:
            on_progress(transfer)

    local.parent.mkdir(parents=True, exist_ok=True)
    temporary = local.with_name(local.name + ".part")
    try:
        _transport(session).fetch_to(info.url, temporary, advance, cancel=cancel)
        temporary.replace(local)
    finally:
        if temporary.exists():
            temporary.unlink()
    log.info(f"downloaded {path.display} from {vm.name} → {local} ({transfer.sent} bytes)")
    return transfer


def upload(session, vm, creds: Credentials, local: Path, path: GuestPath, *,
           force: bool = False, on_progress: Callable[[Transfer], None] | None = None,
           cancel=None) -> Transfer:
    """Put a local file into the guest. Refused on a protected VM, and refused over a file
    that is already there without `force` — vCenter's own `FileAlreadyExists` is that
    refusal, so no round trip is spent checking first. A transfer that is cancelled, or
    interrupted, removes what it had landed: half a file in the guest is worse than none."""
    from . import ops

    ops.refuse_if_protected(vm, "guest files upload")
    local = Path(local).expanduser()
    if not local.is_file():
        raise UsageError(f"no such file: {local}")

    target = lands_at(session, vm, creds, local, path)
    size = local.stat().st_size
    _, files_mgr, _ = _managers(session)
    attributes = (vim.vm.guest.FileManager.WindowsFileAttributes() if target.windows
                  else vim.vm.guest.FileManager.PosixFileAttributes())
    with _faults("upload", vm, creds, path=target.display):
        url = files_mgr.InitiateFileTransferToGuest(vm, creds.auth(), target.text, attributes,
                                                    size, force)
    transfer = Transfer(total=size, target=target)

    def advance(count: int) -> None:
        transfer.sent += count
        if on_progress:
            on_progress(transfer)

    log.info(f"upload {local} → {target.display} in {vm.name} ({size} bytes)")
    try:
        _transport(session).put(url, local, size, advance, cancel=cancel)
    except (Aborted, KeyboardInterrupt):
        _delete_quietly(session, vm, creds, target.text)
        raise
    return transfer


def mkdir(session, vm, creds: Credentials, path: GuestPath) -> bool:
    """Make a directory, parents included. Idempotent: `False` says it was already there."""
    _, files_mgr, _ = _managers(session)
    with _faults("make a directory", vm, creds, path=path.display):
        try:
            files_mgr.MakeDirectoryInGuest(vm, creds.auth(), path.text, True)
        except vim.fault.FileAlreadyExists:
            log.info(f"mkdir {path.display} in {vm.name} — already there")
            return False
    log.info(f"mkdir {path.display} in {vm.name}")
    return True


def refuse_remove(path: GuestPath) -> str | None:
    """The refusals that need no round trip: a root, or a path that is not a thing."""
    if path.is_root:
        return f"{path.display} is the guest's root, not a file"
    if path.name in (".", ".."):
        return f"{path.display} is not something to delete"
    return None


def refuse_unless_removable(session, vm, creds: Credentials, path: GuestPath) -> GuestEntry:
    """The guards, in the order an operator meets them; returns what would go.

    Nothing here deletes anything. A root is refused by identity before a password is
    needed; a missing path is `NotFound`; a directory with anything in it is refused with
    the listing command as the hint, because this tool deletes one thing per decision.
    """
    reason = refuse_remove(path)
    if reason:
        raise UsageError(reason, hint=f"zcli-vsphere vm guest files list {vm.name} {path.display}")
    entry = stat(session, vm, creds, path)
    if entry is None:
        raise NotFound(f"no such file or directory in {vm.name}: {path.display}")
    if entry.is_dir:
        _, files_mgr, _ = _managers(session)
        with _faults("read", vm, creds, path=path.display):
            probe = files_mgr.ListFilesInGuest(vm, creds.auth(), path.text, 0, 3, None)
        inside = [info for info in probe.files or []
                  if _basename(str(info.path)) not in (".", "..")]
        if inside:
            raise UsageError(
                f"{path.display} is not empty",
                detail="this tool deletes a file or an empty directory — there is no "
                       "recursive delete",
                hint=f"zcli-vsphere vm guest files list {vm.name} {path.display}")
    return entry


def remove(session, vm, creds: Credentials, path: GuestPath) -> GuestEntry:
    """Delete one file or one empty directory, guarded first, always."""
    from . import ops

    ops.refuse_if_protected(vm, "guest files rm")
    entry = refuse_unless_removable(session, vm, creds, path)
    _, files_mgr, _ = _managers(session)
    with _faults("delete", vm, creds, path=path.display):
        if entry.is_dir:
            files_mgr.DeleteDirectoryInGuest(vm, creds.auth(), path.text, False)
        else:
            files_mgr.DeleteFileInGuest(vm, creds.auth(), path.text)
    log.info(f"deleted {entry.kind} {path.display} in {vm.name}")
    return entry


def move(session, vm, creds: Credentials, src: GuestPath, dst: GuestPath, *,
         force: bool = False) -> GuestEntry:
    """Rename or move one file or directory. A destination that is a directory means *into
    it*, as `mv` does; a file in the way is refused without `force`."""
    from . import ops

    ops.refuse_if_protected(vm, "guest files mv")
    for where in (src, dst):
        if where.is_root:
            raise UsageError(f"{where.display} is the guest's root, not a file")
    entry = stat(session, vm, creds, src)
    if entry is None:
        raise NotFound(f"no such file or directory in {vm.name}: {src.display}")
    there = stat(session, vm, creds, dst)
    target = dst.child(src.name) if there is not None and there.is_dir else dst

    _, files_mgr, _ = _managers(session)
    with _faults("move", vm, creds, path=src.display):
        if entry.is_dir:
            files_mgr.MoveDirectoryInGuest(vm, creds.auth(), src.text, target.text)
        else:
            files_mgr.MoveFileInGuest(vm, creds.auth(), src.text, target.text, force)
    log.info(f"moved {src.display} → {target.display} in {vm.name}")
    return replace(entry, path=target)
