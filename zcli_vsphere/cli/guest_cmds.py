"""``vm guest ps|kill|run|login|logout`` and ``vm guest files …`` — inside a guest, over Tools.

Thin on purpose, like the data-set commands beside them: everything that talks to the guest
lives in :mod:`zcli_vsphere.guest`, and this file resolves, asks, confirms and prints. The one
piece of judgement it carries is *where the guest login comes from* — the flag, the
environment, the login saved for the VM, or a prompt — in that order, in one function, so
every command here answers the question the same way.

The order inside every command that changes something is the house order: resolve the VM,
refuse without Tools, refuse a protected VM, print the plan under ``--dry-run`` — all before a
password is asked for — then the credentials, the confirmation, and the one call.
"""

from __future__ import annotations

import sys
from pathlib import Path

import typer
from rich.padding import Padding
from rich.progress import BarColumn, Progress, TextColumn
from rich.text import Text

from .. import config, guest, inventory, ops, render, theme
from ..errors import Aborted, NotFound, TaskFailed, UsageError
from ..objects import file_size, plural
from .dataset_cmds import _identity

PATH_HELP = "An absolute path in the guest: /var/log, or C:\\Users on Windows."

GUEST_USER = typer.Option(
    None, "-U", "--guest-user",
    help="The guest account. Its password comes from ZCLI_VSPHERE_GUEST_PASSWORD, the login "
         "saved by `vm guest login`, or a hidden prompt.")


def _resolve(state, ref: str) -> dict:
    return inventory.resolve_one(state.session(), ref, "vm")


def _ask_password(user: str) -> str:
    """A hidden prompt — or a usage error naming the two ways round it when there is no
    terminal to ask on, rather than Click's silent abort."""
    if not sys.stdin.isatty():
        raise UsageError(
            f"no password for {user}",
            detail="stdin is not a terminal to ask on",
            hint="set ZCLI_VSPHERE_GUEST_PASSWORD, or zcli-vsphere vm guest login VM -U USER")
    return typer.prompt(f"  Password for {user}", hide_input=True)


def _credentials(state, session, row: dict, user: str | None, *,
                 prompt: bool = True) -> guest.Credentials | None:
    """The guest login, from wherever it comes: the flag, then the environment, then the
    login saved for this VM, then a prompt.

    `prompt=False` is the dry run's reading: a plan never asks for a password, and comes
    back with `None` so the plan can say *would prompt*. Named in `source` so the plan and
    the log can say which won — "it ran as the wrong user" is otherwise unanswerable.
    """
    env_user = config.env_var(guest.ENV_USER)
    env_password = config.env_var(guest.ENV_PASSWORD)

    if user:
        if env_password is not None:
            return guest.Credentials(user, env_password, source="--guest-user")
        saved = guest.saved_credentials(state.cfg, session, row, prompt=prompt)
        if saved is not None and saved.user == user:
            return saved
        if not prompt:
            return None
        return guest.Credentials(user, _ask_password(user), source="prompt")

    if env_user and env_password is not None:
        return guest.Credentials(env_user, env_password, source="environment")
    saved = guest.saved_credentials(state.cfg, session, row, prompt=prompt)
    if saved is not None:
        return saved
    if not prompt:
        return None
    if not sys.stdin.isatty():
        raise UsageError(
            f"no guest login for {row.get('name', '?')}",
            detail="nothing saved for it, no -U given, and stdin is not a terminal to ask on",
            hint=f"zcli-vsphere vm guest login {row.get('name', 'VM')} -U root   ·   "
                 "or -U USER with ZCLI_VSPHERE_GUEST_PASSWORD")
    user = typer.prompt("  Guest user")
    return guest.Credentials(user, _ask_password(user), source="prompt")


def _source(creds: guest.Credentials | None) -> str:
    """What the plan says about the login it would use — never the password."""
    if creds is None:
        return "(would prompt)"
    return f"{creds.source} ({creds.user})"


def _plan(out, title: str, fields: list[tuple[str, str]], promise: str) -> None:
    """The dry-run shape every command here prints: what would happen, to what, and the
    sentence that says nothing did."""
    out.print()
    out.print(Padding(Text(title, style="bold"), (0, 0, 1, 2)))
    width = render.pad_column([label for label, _ in fields], minimum=6)
    for label, value in fields:
        line = Text("    ")
        line.append(f"{label:<{width}}", style="muted")
        line.append(value, style="ink")
        out.print(line)
    out.print(Padding(Text(promise, style="muted"), (1, 0, 1, 2)))


def _stamp(when) -> str:
    return when.strftime("%m-%d %H:%M") if when else ""


def _path(text: str | None, vm) -> guest.GuestPath:
    """A guest path as typed, or the guest's root when none was."""
    if text is None:
        return guest.root_of(vm)
    return guest.GuestPath.parse(text, windows=guest.is_windows(vm))


# ── processes ────────────────────────────────────────────────────────────────


def _percent(value: float | None) -> Text:
    """A share of the CPU or the memory, in the usage gradient the bars wear — green at
    nothing, red at everything — or a dash where the guest could not be asked."""
    if value is None:
        return Text(theme.DASH, style="muted")
    return Text(f"{value:.1f}", style=theme.gradient(value))


def _print_processes(row: dict, found: list[guest.Process], total: int,
                     sort: str = "cpu") -> None:
    out = render.console()
    out.print()
    if not found:
        out.print(Padding(Text(f"no processes in {row['name']}"
                               + (" match" if total else ""), style="muted"), (0, 0, 1, 2)))
        return
    width = render.console().width
    pid_w = max(len("PID"), *(len(str(p.pid)) for p in found))
    user_w = max(len("USER"), *(len(p.owner) for p in found))
    pct_w = len("100.0")
    stamp_w = len("MM-DD HH:MM")
    # Capped against the terminal, like the command column: a `kworker/u8:3-events_unbound`
    # measured whole took a fifth of an 80-column terminal from the command beside it.
    name_w = min(max(len("NAME"), *(len(p.name) for p in found)), max(12, width // 5))
    # The command column is last and the one that gives way. Its cap is a measurement
    # against the terminal, never a constant, and Rich does the cutting: a `no_wrap` column
    # with no cap measures as its longest cell, which on a real guest is a kernel thread's
    # argument list — the table outgrew the terminal and Rich squeezed PID, USER and STARTED
    # to nothing to make room for it.
    # Five columns at `padding=(0, 1)` is a cell either side of each, and the grid is
    # indented two: fourteen cells of chrome before a character of content.
    # `top`'s columns, in `top`'s order: the two shares beside the user, the command last.
    room = width - (pid_w + user_w + 2 * pct_w + stamp_w + name_w + 18)
    longest = max(len("COMMAND"), *(len(p.cmd) for p in found))
    grid = render.grid(padding=(0, 1))
    grid.add_column("PID", width=pid_w, justify="right")
    grid.add_column("USER", width=user_w)
    grid.add_column("CPU%", width=pct_w, justify="right")
    grid.add_column("MEM%", width=pct_w, justify="right")
    grid.add_column("STARTED", width=stamp_w)
    grid.add_column("NAME", width=name_w, no_wrap=True, overflow="ellipsis")
    grid.add_column("COMMAND", width=max(len("COMMAND"), min(longest, room)), no_wrap=True,
                    overflow="ellipsis")
    for proc in found:
        grid.add_row(
            # The pid is the process's identity — what `kill` takes — so it wears the hue
            # this app gives an identity, as a moref does.
            Text(str(proc.pid), style=theme.MOREF),
            Text(proc.owner, style="muted"),
            _percent(proc.cpu_percent),
            _percent(proc.mem_percent),
            Text(_stamp(proc.started), style=theme.AGE),
            Text(proc.name, style="ink"),
            Text(proc.cmd, style="muted"),
        )
    out.print(Padding(grid, (0, 0, 0, 2)))
    count = (f"{len(found)} of {total} processes" if len(found) != total
             else plural(len(found), "process", "processes"))
    by = {"cpu": "by cpu", "mem": "by memory", "pid": "by pid", "name": "by name"}[sort]
    if all(p.cpu_percent is None for p in found):
        by += " · no usage figures from this guest"
    out.print(Padding(Text(f"{count} · {by}", style="muted"), (1, 0, 1, 2)))


def _register_processes(guest_app: typer.Typer) -> None:
    @guest_app.command("ps")
    def guest_ps(
        ctx: typer.Context,
        ref: str,
        pattern: str = typer.Option(None, "--filter", "-f",
                                    help="Only processes whose name, owner or command "
                                         "contains this."),
        sort: str = typer.Option("cpu", "--sort", "-s",
                                 help="cpu (the default, as top opens), mem, pid or name."),
        user: str = GUEST_USER,
    ) -> None:
        """What is running inside the guest, through VMware Tools — no network to it needed.

        Heaviest first, as `top` lists them: the CPU and memory shares come from the guest's
        own `ps`, asked through the same Tools channel in one extra round trip. A Windows
        guest, or one that refuses the command, lists without the figures.

            zcli-vsphere vm guest ps zbox-35
            zcli-vsphere vm guest ps zbox-35 --sort mem
            zcli-vsphere vm guest ps zbox-35 --filter sshd
            zcli-vsphere --json vm guest ps zbox-35 | jq '.processes[] | select(.owner != "root") | .name'
        """
        from . import state_of

        state = state_of(ctx)
        if sort not in guest.SORTS:
            raise UsageError(f"--sort takes one of {', '.join(guest.SORTS)}, not {sort!r}")
        session = state.session()
        row = _resolve(state, ref)
        guest.require_tools(row)
        creds = _credentials(state, session, row, user)

        every = guest.sort_processes(guest.processes_with_usage(session, row["obj"], creds), sort)
        found = every
        if pattern:
            needle = pattern.lower()
            found = [p for p in every if needle in f"{p.name} {p.owner} {p.cmd}".lower()]

        if state.as_json:
            render.print_json({**_identity(row), "sort": sort,
                               "processes": [p.as_json() for p in found]})
            return
        _print_processes(row, found, len(every), sort)

    @guest_app.command("kill")
    def guest_kill(
        ctx: typer.Context,
        ref: str,
        pid: int = typer.Argument(..., help="The process id, from `vm guest ps`."),
        yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
        user: str = GUEST_USER,
    ) -> None:
        """Terminate one process in the guest.

        The process is looked up first, so the confirmation names what dies rather than a
        number — and a pid that is not there is "no such process", not a prompt. Refused on a
        protected VM before anything is asked.
        """
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _resolve(state, ref)
        guest.require_tools(row)
        ops.refuse_protected_rows([row], "guest kill")
        creds = _credentials(state, session, row, user, prompt=not state.dry_run)

        found = guest.processes(session, row["obj"], creds, [pid]) if creds else []
        if creds and not found:
            raise NotFound(f"no process {pid} in {row['name']}",
                           hint=f"zcli-vsphere vm guest ps {row['name']}")
        proc = found[0] if found else None

        if state.dry_run:
            if state.as_json:
                render.print_json({"dry_run": True, "action": "kill", **_identity(row),
                                   "pid": pid, "process": proc.as_json() if proc else None,
                                   "credentials": _source(creds)})
                return
            fields = [("pid", str(pid))]
            if proc:
                fields += [("name", proc.name), ("owner", proc.owner), ("command", proc.cmd)]
            fields.append(("as", _source(creds)))
            _plan(render.console(), f"would kill pid {pid} in {row['name']}", fields,
                  "nothing was changed")
            return

        out = render.console()
        if not (yes or state.yes):
            out.print()
            line = Text("    ")
            line.append(f"{proc.pid:>6}  ", style=theme.MOREF)
            line.append(f"{proc.name}  ", style="bold")
            line.append(proc.cmd, style="muted")
            out.print(line)
            out.print()
            out.print(Padding(Text(f"{theme.WARN} KILL — pid {pid} ({proc.name}) in {row['name']}",
                                   style="crit"), (0, 0, 0, 2)))
            out.print(Padding(Text(guest.KILL_CONSEQUENCE, style="muted"), (0, 0, 1, 4)))
            if not typer.confirm(f"  Kill pid {pid}?", default=False):
                raise Aborted("cancelled by the operator")

        killed = guest.kill(session, row["obj"], creds, pid)
        if state.as_json:
            render.print_json({**_identity(row), "killed": killed.as_json()})
            return
        out.print()
        render.step(out, "killed", f"pid {pid}", killed.name)
        out.print()


# ── run ──────────────────────────────────────────────────────────────────────


def _register_run(guest_app: typer.Typer) -> None:
    @guest_app.command("run")
    def guest_run(
        ctx: typer.Context,
        ref: str,
        command: str = typer.Argument(..., help="One shell line, quoted: \"journalctl -b -p err\"."),
        detach: bool = typer.Option(False, "--detach",
                                    help="Start it and print the pid; do not wait or capture."),
        timeout: float = typer.Option(600.0, "--timeout",
                                      help="Seconds to wait for it to finish. 0 waits forever."),
        cwd: str = typer.Option(None, "--cwd", help="The working directory in the guest."),
        yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
        user: str = GUEST_USER,
    ) -> None:
        """Run a command in the guest and bring its output and exit code back.

        Tools starts a program and returns a pid — nothing else. So the command runs through
        the guest's shell with its output redirected to a temporary file in the guest, the
        process is watched until it ends, and the file is read back and removed. What the
        guest printed is printed here, as it was, and **the exit code is the guest's**: the
        one command in this tool whose code is not its own, the way `host esxcli` is the one
        whose output is not. `--json` carries `exit_code` for a script that wants it named.

        A timeout does not kill the command — it may be the long job you meant — and exits
        5 naming the pid and the file the output is still going into.

            zcli-vsphere vm guest run zbox-35 "uname -a"
            zcli-vsphere vm guest run zbox-35 "journalctl -b -p err --no-pager"
            zcli-vsphere vm guest run zbox-35 --detach "apt-get -y upgrade"
            zcli-vsphere --dry-run vm guest run zbox-35 "systemctl restart nginx"
        """
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _resolve(state, ref)
        guest.require_tools(row)
        ops.refuse_protected_rows([row], "guest run")
        vm = row["obj"]
        shell, _arguments = guest.shell_line(command, windows=guest.is_windows(vm))
        creds = _credentials(state, session, row, user, prompt=not state.dry_run)

        if state.dry_run:
            if state.as_json:
                render.print_json({"dry_run": True, "action": "run", **_identity(row),
                                   "shell": shell, "command": command.strip(),
                                   "capture": None if detach else "a temporary file in the guest",
                                   "timeout_s": timeout, "detach": detach,
                                   "credentials": _source(creds)})
                return
            fields = [("command", command.strip()), ("shell", shell),
                      ("output", "not captured — --detach" if detach
                       else "a temporary file in the guest, read back and removed"),
                      ("as", _source(creds))]
            if not detach:
                fields.insert(3, ("timeout", "none" if not timeout else f"{timeout:.0f}s"))
            _plan(render.console(), f"would run in {row['name']}", fields, "nothing was run")
            return

        out = render.console()
        if not (yes or state.yes):
            out.print()
            out.print(Padding(Text(f"{theme.WARN} RUN — a command will execute inside "
                                   f"{row['name']} as {creds.user}", style="warn"),
                              (0, 0, 1, 2)))
            if not typer.confirm(f"  Run \"{command.strip()}\"?", default=False):
                raise Aborted("cancelled by the operator")

        with render.working(f"running in {row['name']}",
                            quiet=state.as_json or state.quiet) as say:
            result = guest.run(
                session, vm, creds, command, timeout=timeout, detach=detach, cwd=cwd,
                on_wait=lambda elapsed, pid: say(f"running pid {pid} in {row['name']} · "
                                                 f"{elapsed:.0f}s"))

        if state.as_json:
            render.print_json({**_identity(row), **result.as_json()})
        elif result.detached:
            out.print()
            render.step(out, "started", f"pid {result.pid}", result.command)
            out.print()
            return
        else:
            # Raw, as the guest wrote it: no markup, no wrapping, no padding, no colour — the
            # output is somebody else's and may be piped on. Through the console's low-level
            # `out` rather than `sys.stdout`, so a `--svg` capture records it too.
            text = result.output
            if text and not text.endswith("\n"):
                text += "\n"
            out.out(text, highlight=False, end="")
            if result.truncated:
                render.err_console().print(
                    f"  … output cut at {file_size(result.output_bytes)}", style="warn")

        if result.detached:
            return
        if result.timed_out:
            raise TaskFailed(
                f"still running after {timeout:.0f}s as pid {result.pid}",
                detail=f"the output so far is above; the rest is going into {result.output_path}",
                hint=f"zcli-vsphere vm guest ps {row['name']}   ·   "
                     f"zcli-vsphere vm guest kill {row['name']} {result.pid}")
        if result.exit_code is None:
            raise TaskFailed("exit code unknown",
                             detail="the process record was gone before it could be read")
        if result.exit_code != 0:
            raise SystemExit(result.exit_code)


# ── the saved login ──────────────────────────────────────────────────────────


def _print_logins(cfg: config.Config) -> None:
    out = render.console()
    out.print()
    rows = [(uuid, moref, entry) for uuid, per_vcenter in cfg.guest_credentials.items()
            for moref, entry in per_vcenter.items()]
    if not rows:
        out.print(Padding(Text("no guest logins saved", style="muted"), (0, 0, 1, 2)))
        out.print(Padding(Text("zcli-vsphere vm guest login VM -U root", style="muted"),
                          (0, 0, 1, 2)))
        return
    grid = render.grid(padding=(0, 1))
    grid.add_column("VM", width=len("VM"))
    grid.add_column("MOREF", width=len("MOREF"))
    grid.add_column("USER", width=len("USER"))
    grid.add_column("SAVED", width=len("SAVED"))
    grid.add_column("VCENTER", width=len("VCENTER"))
    # The roles, not hues: a moref is an identity (`theme.MOREF`), the vCenter is the
    # environment the `env list` column is drawn in (`theme.ENV`), a date is context for the
    # value beside it (`theme.AGE`). The user is the value, in ink.
    for uuid, moref, entry in rows:
        grid.add_row(Text(entry.name or theme.DASH, style="ink"),
                     Text(moref, style=theme.MOREF),
                     Text(entry.user, style="ink"),
                     Text(entry.saved or theme.DASH, style=theme.AGE),
                     Text(cfg.vcenter_labels.get(uuid) or uuid, style=theme.ENV))
    out.print(Padding(grid, (0, 0, 0, 2)))
    sealed = "sealed under the passphrase" if cfg.passphrase is not None else "in the encrypted config"
    out.print(Padding(Text(f"{plural(len(rows), 'login')} · {sealed}", style="muted"),
                      (1, 0, 1, 2)))


def _register_credentials(guest_app: typer.Typer) -> None:
    @guest_app.command("login")
    def guest_login(
        ctx: typer.Context,
        ref: str = typer.Argument(None, help="The VM. Omit with --list."),
        user: str = typer.Option(None, "-U", "--guest-user", help="The guest account to save."),
        password_stdin: bool = typer.Option(False, "--password-stdin",
                                            help="Read the password from stdin."),
        test: bool = typer.Option(True, "--test/--no-test",
                                  help="Check the login against the guest before saving it."),
        listing: bool = typer.Option(False, "--list",
                                     help="Which VMs have a saved login — never the password."),
    ) -> None:
        """Remember a guest login for one VM, so the guest commands stop asking.

        Stored in the same encrypted config as the vCenter passwords, under the same rule:
        sealed with the passphrase when `config passphrase set` is in force, re-sealed when it
        changes, redacted by `config show`. Tested against the guest first unless `--no-test`
        — a login saved wrong is a login that fails later, somewhere else.

            zcli-vsphere vm guest login zbox-35 -U root
            echo "$PW" | zcli-vsphere vm guest login zbox-35 -U root --password-stdin
            zcli-vsphere vm guest login --list
        """
        from . import state_of

        state = state_of(ctx)
        cfg = state.cfg
        if listing:
            if state.as_json:
                render.print_json([
                    {"vm": entry.name, "moref": moref, "user": entry.user, "saved": entry.saved,
                     "vcenter": cfg.vcenter_labels.get(uuid, ""), "vcenter_uuid": uuid}
                    for uuid, per_vcenter in cfg.guest_credentials.items()
                    for moref, entry in per_vcenter.items()])
                return
            _print_logins(cfg)
            return
        if not ref:
            raise UsageError("which VM?",
                             hint="zcli-vsphere vm guest login VM -U root   ·   --list")

        session = state.session()
        row = _resolve(state, ref)
        user = user or typer.prompt("  Guest user")
        if password_stdin:
            password = typer.get_text_stream("stdin").read().strip()
        else:
            password = config.env_var(guest.ENV_PASSWORD) or _ask_password(user)
        if not password:
            raise UsageError("the password cannot be empty")
        creds = guest.Credentials(user, password, source="login")

        if test:
            guest.require_tools(row)
            guest.validate(session, row["obj"], creds)
        sealed = guest.remember(cfg, session, row, user, password)

        if state.as_json:
            render.print_json({**_identity(row), "user": user, "sealed": sealed, "tested": test})
            return
        out = render.console()
        out.print()
        render.step(out, "saved", f"{user}@{row['name']}",
                    "sealed under the passphrase" if sealed else "in the encrypted config"
                    + ("" if test else " · not tested"))
        out.print()

    @guest_app.command("logout")
    def guest_logout(ctx: typer.Context, ref: str) -> None:
        """Forget the guest login saved for a VM."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _resolve(state, ref)
        if not guest.forget(state.cfg, session, row):
            raise NotFound(f"no guest login saved for {row['name']}",
                           hint="zcli-vsphere vm guest login --list")
        if state.as_json:
            render.print_json({**_identity(row), "forgotten": True})
            return
        out = render.console()
        out.print()
        render.step(out, "forgotten", row["name"], "")
        out.print()


# ── files ────────────────────────────────────────────────────────────────────


_KIND_STYLE = {"directory": "head", "symlink": "accent"}


def _entry_line(out, entry: guest.GuestEntry) -> None:
    line = Text("    ")
    line.append(f"{entry.kind:<10}", style="muted")
    line.append(f"{entry.path.display}  ", style="bold")
    line.append("" if entry.is_dir else file_size(entry.size), style="muted")
    out.print(line)


def _print_listing(row: dict, where: guest.GuestPath, listing: guest.Listing, *,
                   long: bool) -> None:
    out = render.console()
    out.print()
    out.print(Padding(Text(f"{row['name']}:{where.display}", style="head"), (0, 0, 1, 2)))
    if not listing.entries:
        out.print(Padding(Text("empty", style="muted"), (0, 0, 1, 4)))
        return

    grid = render.grid()
    # Floors, not widths: `render.grid` lets a column grow to its longest cell and trims
    # only when the terminal cannot hold the row.
    grid.add_column("NAME", width=len("NAME"))
    grid.add_column("KIND", width=len("KIND"))
    grid.add_column("SIZE", width=len("SIZE"), justify="right")
    grid.add_column("MODIFIED", width=len("MODIFIED"))
    if long:
        grid.add_column("MODE", width=len("MODE"))
        grid.add_column("OWNER", width=len("OWNER"))
        grid.add_column("GROUP", width=len("GROUP"))
    for entry in listing.entries:
        name = Text(entry.label, style=_KIND_STYLE.get(entry.kind, "ink"))
        if entry.is_link and entry.target:
            name.append(f" → {entry.target}", style="muted")
        cells = [name,
                 Text(entry.kind, style="muted"),
                 Text("" if entry.is_dir else file_size(entry.size)),
                 Text(_stamp(entry.modified), style=theme.AGE)]
        if long:
            cells += [Text(guest.mode_text(entry.mode), style="muted"),
                      Text(entry.owner or theme.DASH, style="muted"),
                      Text(entry.group or theme.DASH, style="muted")]
        grid.add_row(*cells)
    out.print(Padding(grid, (0, 0, 0, 2)))

    folders = sum(1 for entry in listing.entries if entry.is_dir)
    items = len(listing.entries) - folders
    size = sum(entry.size for entry in listing.entries if not entry.is_dir)
    summary = Text("  ")
    summary.append(f"{items} file(s)", style="muted")
    if folders:
        summary.append(f" · {folders} folder(s)", style="muted")
    summary.append(f" · {file_size(size)}", style="muted")
    if listing.truncated:
        summary.append(" · the listing was cut short — narrow it with --match", style="warn")
    out.print(Padding(summary, (1, 0, 1, 2)))


def _slow_note(out, size: int, *, quiet: bool) -> None:
    """One amber line before a transfer worth a second thought — said, not refused."""
    if quiet or size <= guest.SLOW_TRANSFER_BYTES:
        return
    out.print(Padding(Text(f"{theme.WARN} {file_size(size)} — {guest.TRANSFER_NOTE}",
                           style="warn"), (0, 0, 1, 2)))


def _transfer_bar(out, label: str, note: str, *, quiet: bool):
    columns = [
        TextColumn(f"   [dim]{label:<10}[/dim]"),
        BarColumn(bar_width=28, complete_style=theme.GREEN),
        TextColumn("[bold]{task.percentage:>3.0f}%[/bold]"),
        TextColumn("[dim]{task.fields[note]}[/dim]"),
    ]
    return Progress(*columns, console=out, disable=quiet), note


def _register_file_reads(files_app: typer.Typer) -> None:
    @files_app.command("list")
    def files_list(
        ctx: typer.Context,
        ref: str,
        path: str = typer.Argument(None, help=PATH_HELP + " The root when omitted."),
        match: str = typer.Option(None, "--match",
                                  help="A regular expression the names must match: '\\.log$'."),
        user: str = GUEST_USER,
    ) -> None:
        """What a directory in the guest holds, directories first.

        `--long` (the global `-l`) adds the mode, owner and group. A symlink shows where it
        points. A directory of thousands is cut at five thousand entries and says so.

            zcli-vsphere vm guest files list zbox-35 /var/log
            zcli-vsphere -l vm guest files list zbox-35 /etc --match '^host'
        """
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _resolve(state, ref)
        guest.require_tools(row)
        where = _path(path, row["obj"])
        creds = _credentials(state, session, row, user)

        listing = guest.list_files(session, row["obj"], creds, where, match=match)
        if state.as_json:
            render.print_json({**_identity(row), "directory": where.display,
                               "entries": [entry.as_json() for entry in listing.entries],
                               "truncated": listing.truncated})
            return
        _print_listing(row, where, listing, long=state.long)

    @files_app.command("download")
    def files_download(
        ctx: typer.Context,
        ref: str,
        guest_path: str = typer.Argument(..., help=PATH_HELP),
        local: Path = typer.Argument(None, help="Where to put it: a file name, or a directory "
                                                "to write into. The current directory when "
                                                "omitted."),
        force: bool = typer.Option(False, "--force", help="Replace a local file already there."),
        user: str = GUEST_USER,
    ) -> None:
        """Bring one file out of the guest.

        The only thing written is on this side, and even that is refused over a file that is
        already there without `--force`. Transfers go through VMware Tools and are slow: fine
        for a script or a log, not for anything large — above 64 MB the command says so
        before it starts. Ctrl+C stops one, and the partial file goes with it.

            zcli-vsphere vm guest files download zbox-35 /var/log/syslog
            zcli-vsphere vm guest files download zbox-35 /var/log/syslog ./zbox-35-syslog
        """
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _resolve(state, ref)
        guest.require_tools(row)
        where = _path(guest_path, row["obj"])
        if where.is_root:
            raise UsageError(f"{where.display} is the guest's root, not a file",
                             hint=f"zcli-vsphere vm guest files list {row['name']}")
        creds = _credentials(state, session, row, user)
        destination = Path(local).expanduser() if local else Path.cwd()
        # Read first, so the size is known before the bar: a refusal is a refusal rather than
        # a bar that turns into one, and a big file gets its one line of warning up front.
        entry = guest.stat(session, row["obj"], creds, where)
        if entry is None:
            raise NotFound(f"no such file in {row['name']}: {where.display}")
        if entry.is_dir:
            raise UsageError(f"{where.display} is a directory, not a file",
                             hint=f"zcli-vsphere vm guest files list {row['name']} {where.display}")

        out = render.console()
        out.print()
        _slow_note(out, entry.size, quiet=state.as_json or state.quiet)
        bar, note = _transfer_bar(out, "download", where.name,
                                  quiet=state.as_json or state.quiet)
        with bar:
            handle = bar.add_task("x", total=100, note=note)

            def update(progress: guest.Transfer) -> None:
                bar.update(handle, completed=progress.percent,
                           note=f"{where.name}  {file_size(progress.sent)}")

            result = guest.download(session, row["obj"], creds, where, destination,
                                    force=force, on_progress=update)

        if state.as_json:
            render.print_json({**_identity(row), "guest_path": where.display,
                               "file": str(result.local), "bytes": result.sent})
            return
        render.step(out, "wrote", str(result.local), file_size(result.sent))
        out.print()


def _register_file_writes(files_app: typer.Typer) -> None:
    @files_app.command("upload")
    def files_upload(
        ctx: typer.Context,
        ref: str,
        local: Path = typer.Argument(..., help="The local file to send."),
        guest_path: str = typer.Argument(..., help=PATH_HELP + " A directory, or the full "
                                                              "name to write."),
        force: bool = typer.Option(False, "--force",
                                   help="Replace a file already there in the guest."),
        user: str = GUEST_USER,
    ) -> None:
        """Put a local file into the guest.

        The target may be a directory — the file keeps its name — or the full path to write.
        Overwriting is refused without `--force`; refused outright on a protected VM.
        Transfers go through VMware Tools and are slow: fine for a script or a log, not for
        anything large — above 64 MB the command says so before it starts. Ctrl+C stops one,
        and what had landed in the guest is removed again.

            zcli-vsphere vm guest files upload zbox-35 ./nginx.conf /etc/nginx/
            zcli-vsphere --dry-run vm guest files upload zbox-35 ./fix.sh /root/fix.sh
        """
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _resolve(state, ref)
        guest.require_tools(row)
        ops.refuse_protected_rows([row], "guest files upload")
        source = Path(local).expanduser()
        if not source.is_file():
            raise UsageError(f"no such file: {source}")
        where = _path(guest_path, row["obj"])
        creds = _credentials(state, session, row, user, prompt=not state.dry_run)
        size = source.stat().st_size

        if state.dry_run:
            target = (guest.lands_at(session, row["obj"], creds, source, where) if creds
                      else where.child(source.name) if where.is_root or where.directory
                      else where)
            if state.as_json:
                render.print_json({"dry_run": True, "action": "upload", **_identity(row),
                                   "file": str(source), "bytes": size,
                                   "guest_path": target.display, "credentials": _source(creds)})
                return
            _plan(render.console(), f"would upload {source.name} into {row['name']}",
                  [("from", str(source)), ("to", target.display),
                   ("size", file_size(size)), ("as", _source(creds))],
                  "nothing was transferred")
            return

        out = render.console()
        out.print()
        _slow_note(out, size, quiet=state.as_json or state.quiet)
        bar, note = _transfer_bar(out, "upload", source.name, quiet=state.as_json or state.quiet)
        with bar:
            handle = bar.add_task("x", total=100, note=note)

            def update(progress: guest.Transfer) -> None:
                bar.update(handle, completed=progress.percent,
                           note=f"{source.name}  {file_size(progress.sent)}")

            result = guest.upload(session, row["obj"], creds, source, where, force=force,
                                  on_progress=update)

        landed = result.target or where
        if state.as_json:
            render.print_json({**_identity(row), "file": str(source), "bytes": result.sent,
                               "guest_path": landed.display})
            return
        render.step(out, "wrote", landed.display, file_size(result.sent))
        out.print()

    @files_app.command("mkdir")
    def files_mkdir(
        ctx: typer.Context,
        ref: str,
        guest_path: str = typer.Argument(..., help=PATH_HELP),
        user: str = GUEST_USER,
    ) -> None:
        """Make a directory in the guest, parents included. Idempotent: running it twice says
        *already there* rather than failing."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _resolve(state, ref)
        guest.require_tools(row)
        where = _path(guest_path, row["obj"])
        if where.is_root:
            raise UsageError(f"{where.display} is the guest's root — it is already there")
        creds = _credentials(state, session, row, user, prompt=not state.dry_run)

        if state.dry_run:
            if state.as_json:
                render.print_json({"dry_run": True, "action": "mkdir", **_identity(row),
                                   "guest_path": where.display, "credentials": _source(creds)})
                return
            _plan(render.console(), f"would create {where.display} in {row['name']}",
                  [("path", where.display), ("as", _source(creds))], "nothing was created")
            return

        created = guest.mkdir(session, row["obj"], creds, where)
        if state.as_json:
            render.print_json({**_identity(row), "guest_path": where.display, "created": created})
            return
        out = render.console()
        out.print()
        render.step(out, "created" if created else "already there", where.display, "")
        out.print()


def _register_file_removals(files_app: typer.Typer) -> None:
    @files_app.command("rm")
    def files_rm(
        ctx: typer.Context,
        ref: str,
        guest_path: str = typer.Argument(..., help="A file, or an empty directory. Never a root."),
        yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
        user: str = GUEST_USER,
    ) -> None:
        """Delete one file, or one empty directory, in the guest.

        Guarded before it asks for anything: never a root, never a directory with anything in
        it — there is no recursive delete here, by the same rule `datastore files rm` keeps.
        What would go is shown, then asked about, in red.

            zcli-vsphere vm guest files rm zbox-35 /tmp/fix.sh
            zcli-vsphere --dry-run vm guest files rm zbox-35 /var/log/old
        """
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _resolve(state, ref)
        guest.require_tools(row)
        ops.refuse_protected_rows([row], "guest files rm")
        where = _path(guest_path, row["obj"])
        reason = guest.refuse_remove(where)
        if reason:
            raise UsageError(reason, hint=f"zcli-vsphere vm guest files list {row['name']}")
        creds = _credentials(state, session, row, user, prompt=not state.dry_run)
        entry = (guest.refuse_unless_removable(session, row["obj"], creds, where)
                 if creds else None)

        if state.dry_run:
            if state.as_json:
                render.print_json({"dry_run": True, "action": "delete", **_identity(row),
                                   "guest_path": where.display,
                                   "kind": entry.kind if entry else None,
                                   "bytes": entry.size if entry else None,
                                   "credentials": _source(creds)})
                return
            out = render.console()
            out.print()
            if entry:
                _entry_line(out, entry)
            else:
                out.print(Padding(Text(where.display, style="bold"), (0, 0, 0, 4)))
            out.print(Padding(Text(f"would delete it from {row['name']} · as {_source(creds)}",
                                   style="muted"), (1, 0, 0, 2)))
            out.print(Padding(Text("nothing was deleted", style="muted"), (0, 0, 1, 2)))
            return

        out = render.console()
        if not state.as_json:
            out.print()
            _entry_line(out, entry)
        if not (yes or state.yes):
            out.print()
            out.print(Padding(
                Text(f"{theme.WARN} DELETE — {where.display} in {row['name']}, "
                     f"and there is no undo from here", style="crit"), (0, 0, 0, 2)))
            out.print(Padding(Text(guest.REMOVE_DIR_CONSEQUENCE if entry.is_dir
                                   else guest.REMOVE_FILE_CONSEQUENCE, style="muted"),
                              (0, 0, 1, 4)))
            if not typer.confirm(f"  Delete {where.display}?", default=False):
                raise Aborted("cancelled by the operator")

        gone = guest.remove(session, row["obj"], creds, where)
        if state.as_json:
            render.print_json({**_identity(row), "deleted": where.display, "kind": gone.kind,
                               "bytes": gone.size})
            return
        out.print()
        render.step(out, "deleted", where.display, gone.kind)
        out.print()

    @files_app.command("mv")
    def files_mv(
        ctx: typer.Context,
        ref: str,
        source: str = typer.Argument(..., help=PATH_HELP),
        destination: str = typer.Argument(..., help="The new path — or a directory to move "
                                                    "into, as `mv` reads it."),
        force: bool = typer.Option(False, "--force", help="Replace a file in the way."),
        yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
        user: str = GUEST_USER,
    ) -> None:
        """Rename or move one file or directory in the guest."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _resolve(state, ref)
        guest.require_tools(row)
        ops.refuse_protected_rows([row], "guest files mv")
        vm = row["obj"]
        src, dst = _path(source, vm), _path(destination, vm)
        for where in (src, dst):
            if where.is_root:
                raise UsageError(f"{where.display} is the guest's root, not a file")
        creds = _credentials(state, session, row, user, prompt=not state.dry_run)

        if state.dry_run:
            if state.as_json:
                render.print_json({"dry_run": True, "action": "move", **_identity(row),
                                   "from": src.display, "to": dst.display,
                                   "credentials": _source(creds)})
                return
            _plan(render.console(), f"would move {src.display} in {row['name']}",
                  [("from", src.display), ("to", dst.display), ("as", _source(creds))],
                  "nothing was changed")
            return

        out = render.console()
        if not (yes or state.yes):
            out.print()
            out.print(Padding(Text(f"{theme.WARN} MOVE — {src.display} → {dst.display} "
                                   f"in {row['name']}", style="warn"), (0, 0, 1, 2)))
            if not typer.confirm(f"  Move {src.display}?", default=False):
                raise Aborted("cancelled by the operator")

        moved = guest.move(session, vm, creds, src, dst, force=force)
        if state.as_json:
            render.print_json({**_identity(row), "from": src.display,
                               "to": moved.path.display, "kind": moved.kind})
            return
        out.print()
        render.step(out, "moved", src.display, f"→ {moved.path.display}")
        out.print()


def register(guest_app: typer.Typer) -> None:
    """Hang the guest-operations commands off `vm guest`, in the order the help should read:
    the processes, the command, the login, and then the `files` group — itself split along
    the lines that matter when reading it: the two that read, the two that add, and the two
    that take away or rename."""
    _register_processes(guest_app)
    _register_run(guest_app)
    _register_credentials(guest_app)
    files_app = typer.Typer(no_args_is_help=True)
    guest_app.add_typer(files_app, name="files",
                        help="Files inside the guest, over Tools: list, download, upload, "
                             "mkdir, rm, mv.")
    _register_file_reads(files_app)
    _register_file_writes(files_app)
    _register_file_removals(files_app)
