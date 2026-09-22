"""Typer application: global options, error handling, and the session helper.

Two rules hold this together. Every command reads data through ``zcli_vsphere.inventory``
so the CLI and the TUI cannot diverge, and every error leaves here as a ``ZcliError``
carrying its own exit code — tracebacks only appear under ``-v``.
"""

from __future__ import annotations

import importlib
import re
import shlex
import sys
from dataclasses import dataclass, field
from functools import cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import typer

from .. import __version__, config, log, render, telemetry, vsphere
from ..errors import UsageError, ZcliError
from ..vsphere import Session, connect


@dataclass
class Ctx:
    """Resolved global options, carried on the Typer context."""

    env_name: str | None = None
    # `-e` for all of them. Global as well as per-command, because `-e` is global and an
    # operator who has just typed `-e cloud,timetest` reaches for the same position next
    # time — a flag that works only after the subcommand reads as a flag that is missing.
    all_envs: bool = False
    as_json: bool = False
    verbose: int = 0
    quiet: bool = False
    yes: bool = False
    long: bool = False
    moref: bool = False
    insecure: bool | None = None
    dry_run: bool = False
    cfg: config.Config = field(default_factory=config.Config)
    # Keyed by environment name, because `-e cloud,timetest` on a listing addresses
    # several at once and each is connected at most once per run.
    _sessions: dict[str, Session] = field(default_factory=dict)
    # Whether this run has already said which vCenter it is talking to. Once, at the top,
    # and only when nobody named one.
    _said_where: bool = False

    def env_list(self) -> list[str]:
        """The environments `-e` named, when it named several. Empty otherwise.

        Empty rather than "the one" on purpose: a single-environment run must resolve its
        environment lazily, when and only when it connects, exactly as it always has.
        Naming it up front would make every listing depend on a resolvable configuration
        before it had asked for anything.
        """
        if not (self.env_name and "," in self.env_name):
            return []
        names = [name.strip() for name in self.env_name.split(",") if name.strip()]
        # Checked before anything connects. A typo caught here is a usage error with the
        # list of what exists; caught later it arrives as "unreachable", which sends the
        # operator to look at a vCenter that was never the problem.
        unknown = [n for n in names if n not in self.cfg.environments]
        if unknown:
            from ..errors import UsageError

            raise UsageError(f"unknown environment: {', '.join(unknown)}",
                             hint="zcli-vsphere env list")
        return names

    def env_names(self, everywhere: bool = False) -> list[str]:
        """Which environments this run covers: all of them, the ones `-e` named, or none.

        None means "the one, resolved lazily when it connects" — the ordinary single
        environment run, which must not depend on a resolvable configuration before it has
        asked for anything. Every command that reads rather than acts takes both spellings
        through here, so `--all-envs` and `-e a,b` cannot mean one thing on the listings
        and another on the next command somebody writes.
        """
        if everywhere or self.all_envs:
            return list(self.cfg.environments)
        return self.env_list()

    def session(self, name: str | None = None) -> Session:
        """Connect, or hand back the connection already made for this environment.

        Without a name and with several asked for, this refuses rather than picking one.
        A command that acts — `vm rm`, `vm off` — has no meaning across environments, and
        quietly using the first of them is how the wrong vCenter gets changed.
        """
        if name is None and self.env_name and "," in self.env_name:
            from ..errors import UsageError

            raise UsageError(
                f"-e names several environments: {self.env_name}",
                hint="one -e per command; the list views take --all-envs",
            )
        key = name or ""
        if key not in self._sessions:
            env = config.resolve_env(self.cfg, name or self.env_name, insecure=self.insecure)
            # A name here means the caller already decided which vCenter this is — the
            # fan-out over `--all-envs` or `-e "a, b"` passes one per environment. That is
            # the test, rather than the global `--all-envs` flag: a command that declares
            # its own `--all-envs` keeps it, so the flag never reaches the global one and
            # `vm snapshot list --all-envs` announced `cloud` above a listing of four.
            self._announce(env, named=bool(name))
            self._sessions[key] = connect(env)
            OPENED.append(self._sessions[key])
        # `--long` rides on the session so a page builder can honour it without every
        # builder between here and there taking a parameter it does not use. One flag, one
        # place, read by whoever draws something that has a longer form.
        self._sessions[key]._zcli_long = self.long
        return self._sessions[key]

    def _announce(self, env, *, named: bool = False) -> None:
        """Say which vCenter this is, when nobody said which vCenter this is.

        A command with no `-e` and no `--all-envs` runs against the default, and the
        default is invisible: the report that led here was a path from one environment run
        against another, where the only clue was an error that did not name either. So the
        run says it once, before the first answer, and only in the case where it could
        surprise somebody — naming an environment yourself is not surprising, and `--json`
        is read by a program that asked for exactly this.
        """
        if (self._said_where or named or self.env_name or self.all_envs
                or self.as_json or self.quiet):
            return
        self._said_where = True

        from rich.padding import Padding
        from rich.text import Text

        from .. import render, theme

        line = Text("  ")
        line.append(env.name, style=theme.AMBER)
        # Host without the account: an SSO username already contains an `@`, and
        # `administrator@cloud.zpod.io@vcsa.cloud.zpod.io` reads as a typo. `env list` is
        # where the accounts are.
        #
        # And nothing after it. It said "the default — -e names another", which is a
        # sentence explaining a flag to somebody who has just used the tool: the point is
        # to know *which* vCenter answered, and the name is that.
        line.append(f" · {env.host}", style=theme.MUTED)
        render.console().print(Padding(line, (1, 0, 0, 0)))


app = typer.Typer(
    add_completion=True,
    no_args_is_help=False,
    rich_markup_mode=None,
    context_settings={"help_option_names": ["-h", "--help"]},
    help="An opinionated CLI and TUI for everyday vSphere operations.",
)


def _version() -> str:
    """What this code *is*, which is not always what was installed beside it.

    `__version__` first, and the installed distribution only as a fallback. It was the
    other way round, and in a checkout the dist-info is whatever the venv was built at:
    `--version` said 0.3.3 for the whole of 0.3.4's development, from a tree that had 0.3.4
    written in it. A wheel has the two in step, so nothing changes there; an editable
    install is exactly where they drift, and there the source is the answer.
    """
    if __version__:
        return __version__
    try:
        return version("zcli-vsphere")
    except PackageNotFoundError:
        return "unknown"


def _write_svg() -> None:
    """Write the `--svg` and `--html` exports, if asked for, and say where they went.

    On every exit path including the failures: the reason to want a picture of a terminal
    is usually that something went wrong in it, and an exporter that only fires on success
    would miss every run worth exporting.
    """
    line = command_line()
    for written in (render.write_svg(command=line), render.write_html(command=line)):
        if written:
            render.err_console().print(f"  wrote {written}", style="muted")


def command_line(argv: list[str] | None = None) -> str:
    """What was run, as somebody would type it — and as the picture should say it was.

    The export used to be titled with the raw argument list, which meant every screenshot
    carried `--svg /Users/somebody/some/path/out.svg` across its title bar: the one part
    of the line that is about *taking the picture* rather than about the command. It is
    dropped here, along with its value, and so is `--html` for the same reason.
    """
    tokens = list(argv if argv is not None else sys.argv[1:])
    out: list[str] = []
    skip = False
    for token in tokens:
        if skip:
            skip = False
            continue
        name = token.split("=", 1)[0]
        if name in ("--svg", "--html"):
            skip = "=" not in token
            continue
        out.append(shlex.quote(token) if " " in token else token)
    return "zcli-vsphere " + " ".join(out)


@app.callback(invoke_without_command=True)
def main_callback(
    ctx: typer.Context,
    env: str = typer.Option(
        None, "-e", "--env",
        help="Which registered vCenter to use. The list views also take a comma-separated "
             "set: -e cloud,timetest."),
    as_json: bool = typer.Option(False, "--json", "-j",
                                 help="Machine-readable output."),
    verbose: int = typer.Option(
        0, "-v", "--verbose", count=True,
        help="Log to the screen, one level per v: -v errors, -vv info, -vvv debug, "
             "-vvvv every call and its arguments. Also -v 3. Off by default."),
    quiet: bool = typer.Option(
        False, "-q", "--quiet",
        help="The answer and nothing around it: no environment heading, no progress line, "
             "and no log however many -v are given. Errors still print."),
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip confirmations."),
    long: bool = typer.Option(
        False, "-l", "--long",
        # It grew a second job — expanding the fields a detail page keeps behind a `▸`,
        # a NIC's model name being the one people ask for — and the help still described
        # only the first, which is how a flag comes to be documented on a website because
        # nobody could guess it from `--help`.
        help="Add the inventory path column, and expand collapsed detail fields."),
    moref: bool = typer.Option(False, "-i", "--moref", help="Show managed object references."),
    insecure: bool = typer.Option(None, "--insecure", help="Skip TLS verification."),
    dry_run: bool = typer.Option(False, "--dry-run", help="Resolve and print the plan only."),
    log_file: Path = typer.Option(
        None, "--log-file",
        help="Also write this run to PATH. The always-on log keeps its own copy."),
    svg: Path = typer.Option(
        None, "--svg",
        help="Also write this run's output to PATH as an SVG, as the TUI is screenshotted."),
    as_html: Path = typer.Option(
        None, "--html",
        help="Also write this run's output to PATH as an HTML <pre> block: the same "
             "capture as --svg, but as text a page can select, copy and search."),
    all_envs: bool = typer.Option(
        False, "--all-envs",
        help="List views: every registered environment, live. Accepted after the command "
             "too."),
    no_color: bool = typer.Option(False, "--no-color", help="Disable colour."),
    theme_name: str = typer.Option(
        None, "--theme",
        help="dark, light or auto. Auto asks the terminal what colour it is painted — "
             "over ssh that answer comes from the terminal you are sitting at. The saved "
             "setting (F10) is used when this is not given."),
    no_icons: bool = typer.Option(
        False, "--no-icons",
        help="Three coloured letters instead of Nerd Font glyphs, for a terminal whose "
             "font has none. Colour is untouched; --no-color is separate."),
    show_version: bool = typer.Option(False, "--version", help="Show version and exit."),
) -> None:
    if show_version:
        typer.echo(f"zcli-vsphere {_version()}")
        raise typer.Exit()

    log.setup(verbose=verbose, quiet=quiet, log_file=log_file)
    # Before the console: it is built with the Rich theme of whichever palette is in force,
    # and a console built first is a console in the other one.
    if theme_name is not None and theme_name not in ("auto", "dark", "light"):
        raise UsageError(f"no theme named {theme_name!r}", hint="--theme dark|light|auto")
    from .. import palette

    palette.apply(theme_name, config.settings().theme)
    # Before the console is built: Rich decides at construction whether to keep a copy of
    # what it prints, and a console already handed out cannot start recording.
    if (svg or as_html) and as_json:
        # `--json` writes straight to stdout rather than through the console, on purpose:
        # a pipe should get the bytes unwrapped. Nothing reaches the recorder, so the SVG
        # would be a blank picture. Say so rather than write one.
        taken = "--svg" if svg else "--html"
        raise UsageError(f"{taken} captures rendered output, which --json bypasses",
                         hint=f"drop one of {taken} / --json")
    # Before anything draws: the marker helpers read this, and a run that decided halfway
    # through would draw two kinds of row in one table.
    from ..objects import set_icons

    set_icons(False if no_icons else None)
    render.record_svg(str(svg) if svg else None, str(as_html) if as_html else None)
    render.console(no_color=no_color)

    # The first line of any report: what was run, and with what. Nothing else in the file
    # says which command produced the pages of collector traffic underneath it, and the
    # version matters because half of what gets reported is already fixed.
    cli = log.mod("cli")
    cli.info(f"zcli-vsphere {_version()} · {' '.join(sys.argv[1:]) or '(tui)'}")
    cli.debug(f"python {sys.version.split()[0]} on {sys.platform} · log {log.log_path()}")
    # Recorded at the top of `main`, printed here, because nothing may be logged before the
    # sinks exist. It is what the `total` on the last line is measured from, and it is
    # written to the microsecond so the two can be checked against each other.
    cli.debug(f"started {telemetry.run_began()}")

    state = Ctx(
        env_name=env,
        all_envs=all_envs,
        as_json=as_json,
        verbose=verbose,
        quiet=quiet,
        yes=yes,
        long=long,
        moref=moref,
        insecure=insecure,
        dry_run=dry_run,
        cfg=config.load(),
    )
    ctx.obj = state
    # Precedence bugs are otherwise invisible: -e beats ZCLI_VSPHERE_ENV beats the saved
    # default, and "it used the wrong vCenter" is unanswerable without knowing which of
    # the three won.
    cli.debug(f"env: flag={env or '-'} default={state.cfg.default_env or '-'} "
              f"registered={len(state.cfg.environments)} · json={as_json} dry-run={dry_run}")

    # No subcommand prints the help. It used to launch the TUI, from back when that was
    # the only way in and there was no `tui` command; there is one now, and a bare name
    # typed by somebody meeting the tool should answer "here is what I can do" rather than
    # taking over their terminal with a full-screen application they then have to work out
    # how to leave.
    if ctx.invoked_subcommand is None:
        typer.echo(ctx.get_help())
        raise typer.Exit()


def state_of(ctx: typer.Context) -> Ctx:
    return ctx.obj  # type: ignore[return-value]


# A module of commands attaches them to the group in `apps.py` when it loads, so importing
# it *is* the registration — and registration order is the order they appear in `--help`.
#
# Which makes the order load-bearing, and an alphabetical import block the wrong place to
# keep it: `ds_cmds` sorts before `inv_cmds`, so `ds mount` came out in front of `ds list`
# the first time this file was split. Written out, in the order a reader meets them.
for _module in ("inv_cmds", "pages", "find_cmds", "activity_cmds", "host_cmds",
                "ds_cmds", "files_cmds", "alarm_cmds", "snapshot_cmds", "index_cmds",
                "inspect_cmds"):
    importlib.import_module(f".{_module}", __name__)

from . import (  # noqa: E402
    activity_cmds,
    apps,
    doctor_cmds,
    env_cmds,
    examples,
    files_cmds,
    find_cmds,
    folder_cmds,
    ha_cmds,
    index_cmds,
    inspect_cmds,
    inv_cmds,
    keys_cmds,
    lifecycle_cmds,
    ops_cmds,
    pages,
    policy_cmds,
    protected_cmds,
    report_cmds,  # noqa: F401 - registers `env report` on import
    snapshot_cmds,  # noqa: F401 - registers `vm snapshot` on import
    sync_cmds,
    tag_cmds,
    template_cmds,
    tui_cmds,
    vapp_cmds,
    vsan_cmds,  # noqa: F401 - registers `vsan` on import
)

app.add_typer(env_cmds.app, name="env",
              help=examples.help_for("env", "Manage vSphere connections."))
app.add_typer(apps.vm_app, name="vm",
              help=examples.help_for("vm", "Virtual machines."))
app.add_typer(apps.host_app, name="host",
              help=examples.help_for("host", "Hosts."))
app.add_typer(apps.cluster_app, name="cluster",
              help=examples.help_for("cluster", "Clusters."))
apps.cluster_app.add_typer(ha_cmds.app, name="vsphere-ha",
                           help="vSphere HA on a cluster — enable, disable, reset, info.")
app.add_typer(apps.net_app, name="network",
              help=examples.help_for("network", "Networks."))
app.add_typer(apps.ds_app, name="datastore",
              help=examples.help_for("datastore", "Datastores."))
app.add_typer(apps.vapp_app, name="vapp",
              help=examples.help_for("vapp", "vApps (VirtualApp containers)."))
app.add_typer(apps.pool_app, name="pool",
              help=examples.help_for("pool", "Resource pools."))
app.add_typer(apps.policy_app, name="policy",
              help=examples.help_for("policy", "Storage & compute policies."))
app.add_typer(protected_cmds.app, name="protected",
              help=examples.help_for("protected", "Objects the tool refuses to touch."))
app.add_typer(apps.vsan_app, name="vsan",
              help=examples.help_for("vsan", "vSAN cluster health, capacity, resync and disks."))
app.add_typer(folder_cmds.app, name="folder",
              help=examples.help_for(
                  "folder",
                  "Inventory folders: what is in one, making one, removing an empty one."))
app.add_typer(apps.alarm_app, name="alarm",
              help=examples.help_for("alarm", "Triggered alarms."))

# Mutating commands are attached after the read-only ones so `vm list` stays first in help.
ops_cmds.register(apps.vm_app)
keys_cmds.register(apps.vm_app, env_cmds.config_app)
sync_cmds.register(template_cmds.app, apps.vm_app)
vapp_cmds.register(apps.vapp_app, apps.vm_app)
policy_cmds.register(apps.policy_app)
tag_cmds.register(app, apps.vm_app)
app.add_typer(template_cmds.app, name="template",
              help=examples.help_for("template", "Your OVA template catalog."))
app.add_typer(env_cmds.config_app, name="config",
              help=examples.help_for("config", "Configuration store."))
app.command("ls")(find_cmds.ls_cmd)
app.command("find")(find_cmds.find_cmd)
app.command("related")(find_cmds.related_cmd)
app.command("inspect")(inspect_cmds.inspect_cmd)
app.command("event")(activity_cmds.events_cmd)
# The twin, at the same level. `vm tasks` remains the per-group spelling and runs the
# same code — what was inconsistent was having only one of the pair at the top.
app.command("task")(activity_cmds.tasks_cmd)
app.add_typer(index_cmds.index_app, name="index",
              help=examples.help_for("index", "The cross-environment search index."))
# Last in its group's help, as it was: a shell is the escape hatch, not the first thing
# somebody reaches for.
apps.vm_app.command("ssh")(inv_cmds._ssh_cmd("vm"))
apps.host_app.command("ssh")(inv_cmds._ssh_cmd("h"))
lifecycle_cmds.register(env_cmds.app)
doctor_cmds.register(app)
app.command("tui")(tui_cmds.tui_cmd)
files_cmds.register()


def _alias(command, name: str, *, hidden: bool = True):
    """The same command under a second name, hidden from the help.

    A copy of the registration rather than a second decorator on the function: the
    callback, its options and its help are one object, so an alias cannot drift from what
    it aliases — which is the whole reason to have one.
    """
    import copy

    other = copy.copy(command)
    other.name = name
    other.hidden = hidden
    return other


# Short names for the two groups whose full ones are worth typing out in help and not
# worth typing out at a prompt. The full name is the command — a group called `net` reads
# as an abbreviation of something, and which something is exactly what a reader of
# `--help` is trying to find out — and the short one is the shortcut it stays available
# as, the same bargain `ls` makes with `list`.
GROUP_SHORTCUTS = {"network": "net", "datastore": "ds"}


def _add_aliases(group) -> None:
    """`ls` for every `list`, and the short name for the groups that have one.

    Walked over the command tree rather than written out sixteen times: `ls` is muscle
    memory from every shell anybody has used, and a listing that answers to it in nine
    places and not the other seven is worse than one that answers nowhere.

    The old plural spellings — `tasks`, `events`, `updates` — were kept here as hidden
    aliases for a day and then removed. Nothing outside this repository has run any of
    them yet, and a name that works and is not documented is a name somebody will find and
    depend on.
    """
    for registered in list(group.registered_commands):
        if registered.name == "list":
            group.registered_commands.append(_alias(registered, "ls"))
    for sub in list(group.registered_groups):
        short = GROUP_SHORTCUTS.get(sub.name or "")
        if short:
            import copy

            other = copy.copy(sub)
            other.name = short
            other.hidden = True
            group.registered_groups.append(other)
        _add_aliases(sub.typer_instance)


_add_aliases(app)

# After everything else, and after the aliases: these are named from the pages themselves,
# and the one thing they must not do is take a name away from a command that acts. Last is
# the only position from which that can be checked.
pages.register_sections()


# ── help text that keeps the shape it was written in ─────────────────────────
#
# Click rewraps a command's docstring to the terminal's width, paragraph by paragraph, and
# a paragraph to Click is anything between two blank lines. Every example block in this
# tree is indented under a line ending in a colon — which is exactly one paragraph — so
# four command lines came out as one run-on:
#
#     zcli-vsphere task --user root --since 2h     zcli-vsphere task --name
#     snapshot --since 7d --all-envs     zcli-vsphere task --message NFS-05
#
# Click's own escape for this is a line holding `\b`, which would mean remembering it in
# forty docstrings and noticing when somebody does not. So the rule is applied where it
# belongs, once: **an indented block is written out as it was typed.** That is what
# indentation means in every other document this project has.
def _tinted(line: str) -> str:
    """An example line, with the comment above it a shade back from the command.

    The comment says what the example answers and the command says how — two different
    things on two lines, and drawn the same they read as one block of grey. Muted for the
    comment, ordinary text for the line you would paste.

    Only when there is somewhere to put a colour: a help piped into a file, `--no-color`, a
    terminal that says it has none, and this writes the plain string it always did. Rich's
    console has already worked all of that out, so it is asked rather than guessed at.
    """
    from .. import render, theme

    stripped = line.lstrip()
    if not stripped.startswith("#"):
        return line
    console = render.console()
    if console.no_color or not console.is_terminal:
        return line
    return f"\x1b[38;2;{_rgb(theme.MUTED)}m{line}\x1b[0m"


def _rgb(hexed: str) -> str:
    """`#737E8C` as `115;126;140`, which is what an SGR truecolour escape takes."""
    value = hexed.lstrip("#")
    return ";".join(str(int(value[at:at + 2], 16)) for at in (0, 2, 4))


def _format_help_text(self, ctx, formatter) -> None:
    """`Command.format_help_text`, with indented blocks left alone."""
    import inspect as _inspect

    text = _inspect.cleandoc(self.help).partition("\f")[0] if self.help is not None else ""
    if self.deprecated:
        note = f"(DEPRECATED: {self.deprecated})" if isinstance(self.deprecated, str) \
            else "(DEPRECATED)"
        text = f"{text} {note}"
    if not text:
        return

    formatter.write_paragraph()
    with formatter.indentation():
        first = True
        for block in re.split(r"\n\s*\n", text):
            if not block.strip():
                continue
            if not first:
                formatter.write_paragraph()
            first = False
            if block.startswith((" ", "\t")):
                # Verbatim, at the formatter's current indent: a command line that wraps
                # is a command line somebody cannot copy.
                pad = " " * formatter.current_indent
                for line in block.rstrip().splitlines():
                    formatter.write(
                        f"{pad}{_tinted(line.rstrip())}\n" if line.strip() else "\n")
            else:
                formatter.write_text(block)


def _teach_click_about_indentation() -> None:
    """Apply it to every command and group Typer builds, once, at import.

    On the classes rather than per command: `typer.Typer` instantiates these itself for
    every command in the tree, and a `cls=` passed at each decorator is a thing to forget.
    """
    from typer.core import TyperCommand, TyperGroup

    for klass in (TyperCommand, TyperGroup):
        klass.format_help_text = _format_help_text


_teach_click_about_indentation()


# Global options that may be written after the subcommand as well as before it. Value is
# whether the flag takes one. `--dry-run` is deliberately absent: it reads as global but is
# a per-command flag on sync and deploy, and hoisting it would move it away from the
# command that declares it.
GLOBAL_FLAGS = {
    "-e": True, "--env": True, "--json": False, "-j": False, "-v": False, "--verbose": False,
    "-q": False, "--quiet": False, "-y": False, "--yes": False,
    "-l": False, "--long": False, "-i": False,
    "--moref": False, "--insecure": False, "--log-file": True, "--svg": True, "--html": True,
    "--all-envs": False, "--no-color": False, "--no-icons": False, "--theme": True,
    # A global option since the first destructive command and never in this table, so it
    # worked before the command and nowhere else: `vm rm zbox-01 --dry-run` — the way
    # anybody would actually type it — answered "no such option".
    "--dry-run": False,
    "--version": False,
}


@cache
def _command_tree():
    """The Click tree Typer builds from this app, built once per process.

    `typer.main.get_command` does not look anything up — it walks every command in the
    tree and rebuilds each one's parameters from its function signature, which for this
    tree is fifty-four thousand objects and 0.15 s. `hoist_globals` calls it, and
    `hoist_globals` runs on every invocation before the command does, so that was 0.15 s
    on the front of `zcli-vsphere --version` and of everything else. The tree cannot
    change inside a process: the app is built at import.
    """
    import typer.main

    return typer.main.get_command(app)


def _own_options(argv: list[str]) -> set[str]:
    """The option names the command in `argv` declares for itself.

    Some commands deliberately declare an option that is also global, and mean something
    else by it: `env add --insecure` records that *this environment* has a self-signed
    certificate, where the global means "skip verification for this run". Hoisting that
    one would quietly store the wrong environment and turn verification off besides.
    """
    command = _command_tree()
    root = command
    skip = False
    for token in argv:
        if skip:
            # The value of a global option — `cloud` in `-e cloud` — is not a subcommand,
            # and reading it as one ended the walk at the root group, whose params are
            # every global. `--svg` then looked like the command's own option and was left
            # where it was, which is exactly the "No such option" this function exists to
            # prevent. Found capturing the website's CLI screenshots.
            skip = False
            continue
        name = token.split("=", 1)[0]
        if name in GLOBAL_FLAGS:
            skip = GLOBAL_FLAGS[name] and "=" not in token
            continue
        if token.startswith("-"):
            continue
        subs = getattr(command, "commands", None)
        if not subs or token not in subs:
            break
        command = subs[token]
    if command is root:
        # Nothing was found to descend into: there is no command to own an option yet, and
        # the root's own params are the globals themselves.
        return set()
    return {opt for param in getattr(command, "params", []) for opt in
            getattr(param, "opts", [])}


def hoist_globals(argv: list[str]) -> list[str]:
    """Move the global options in front of the subcommand, wherever they were typed.

    Reported against `vm list --json`: Click binds an option to the command it precedes,
    so a global written after the subcommand is "No such option" — which is true and
    useless, since there is exactly one `--json` in this tool and it is unambiguous
    wherever it appears. `--all-envs` had already been fixed by declaring it twice, once
    per list command; this does it once for all of them.

    A flag the target command declares itself is left where it was: it is that command's
    option, not this one's, whatever it is called. Everything after a literal `--` is left
    alone too — past that point a token is an argument even when it looks like a flag.
    """
    local = _own_options(argv)
    head, rest = [], []
    tokens = list(argv)
    while tokens:
        token = tokens.pop(0)
        if token == "--":
            rest += [token, *tokens]
            break
        name = token.split("=", 1)[0]
        if name in GLOBAL_FLAGS and name not in local:
            head.append(token)
            # `-e cloud` is two tokens; `-e=cloud` and `--env=cloud` are one.
            if GLOBAL_FLAGS[name] and "=" not in token and tokens:
                head.append(tokens.pop(0))
            continue
        rest.append(token)
    return head + rest


# Every spelling of the verbosity flag. Click understands `-vvv` for a counting option, and
# `hoist_globals` moves a global written after the subcommand to the front — but it matched
# on the exact token, so `-v` was hoisted and `-vv` was not. `ls -v` worked and `ls -vv`
# answered "No such option: -vv": one flag, two spellings, disagreeing about where they may
# be written. Nobody can hold a rule like that, so the count is taken out of argv here,
# from any position and any spelling, and Click is handed one canonical token.
_V_COUNTED = re.compile(r"^-(v+)$")                # -v   -vv   -vvvv
_V_NUMBERED = re.compile(r"^-v=?(\d)$")            # -v3  -v=3
_V_LONG = re.compile(r"^--verbose(?:=(\d))?$")     # --verbose   --verbose=3

# What the last `main()` read out of argv, for the handlers that run after Click has given
# up and have no context left to ask.
VERBOSITY = 0

# The sessions this command line opened, which are the only ones it may close. A test
# harness hands its own connected session in by replacing `Ctx.session` — one session,
# shared by every live test in the run — and closing that on the way out of the first
# command would log the next twenty tests out.
OPENED: list = []


def strip_verbosity(argv: list[str]) -> tuple[list[str], int]:
    """`(argv with every verbosity flag removed, the level they asked for)`.

    Repeated `v`s add up, so `-v -v` and `-vv` are the same request. A number *sets* the
    level — `-v3`, `-v=3`, `--verbose=3`, `-v 3` — because that spelling is somebody naming
    a rung rather than counting to it, and `-v 0` has to be able to mean silence.

    A separated number is only taken when it is a single digit. `-v 3` is a level;
    `folder create /dc/vm/2026 -v 2026` is not, and the tree has no command that takes a
    bare integer for anything, so a single digit is the whole ambiguity and it is spent on
    the reading that was typed on purpose.

    Everything after a literal `--` is left alone, and so is a `-v` belonging to a command
    that declares one itself — the rule `--insecure` established, applied here before it is
    needed rather than after.
    """
    local = _own_options(argv)
    if "-v" in local or "--verbose" in local:
        return list(argv), 0

    kept: list[str] = []
    tokens = list(argv)
    level = 0
    while tokens:
        token = tokens.pop(0)
        if token == "--":
            kept += [token, *tokens]
            break
        counted = _V_COUNTED.match(token)
        numbered = _V_NUMBERED.match(token) or _V_LONG.match(token)
        if not counted and not numbered:
            kept.append(token)
            continue
        if numbered and numbered.group(1) is not None:
            level = int(numbered.group(1))
            continue
        # `-v` or `--verbose` on its own: a single digit after it names the level, and
        # anything else is the next token and none of this function's business.
        if tokens and len(tokens[0]) == 1 and tokens[0].isdigit():
            level = int(tokens.pop(0))
            continue
        level += len(counted.group(1)) if counted else 1
    return kept, level


def main() -> None:
    """Console-script entry point.

    The export runs in a `finally` because Click exits by raising `SystemExit`, so nothing
    written after `app()` would ever run — and because the runs worth exporting are as
    often the ones that failed as the ones that worked.
    """
    global VERBOSITY

    # Before anything can log. loguru installs a stderr sink at DEBUG when it is imported,
    # and `log.setup` is what removes it — so any path that ends before the callback runs
    # kept it: `zcli-vsphere --version` printed the run's own timing line underneath the
    # version, in loguru's format, with no `-v` anywhere on the line. Nothing may reach a
    # console this app did not put there.
    log.silence_until_configured()

    # Then the clock, before the arguments are even read: it has to cover the run an
    # operator waited through, not the part of it that happened after a setup they cannot
    # see.
    telemetry.start_run()
    argv, VERBOSITY = strip_verbosity(sys.argv[1:])
    argv = hoist_globals(argv)
    # In front of everything, including the hoisted globals: a counting option Click can
    # read is one written before the subcommand, and this is the only spelling of it that
    # reaches Click now.
    sys.argv[1:] = ([f"-{'v' * VERBOSITY}"] if VERBOSITY else []) + argv
    try:
        _run()
    finally:
        # Ordered, rather than left to the interpreter: log the sessions out, then say how
        # long the whole thing took, then write whatever was being captured. The two
        # `Logout` round trips used to land after the total, which made the total a
        # measurement of a run that was still going.
        while OPENED:
            vsphere.close(OPENED.pop())
        telemetry.finish_run()
        _write_svg()


def _unwrapped(exc: BaseException) -> BaseException:
    """The exception Typer was trying to annotate when it failed to.

    Typer tags every escaping exception with `__typer_developer_exception__`. A pyVmomi
    fault is a `DataObject`, which refuses attributes it does not declare — so the tagging
    raises `AttributeError` and *that* is what arrives here, with the fault it was tagging
    further down the `__context__` chain.

    Reported as `unhandled AttributeError: __typer_developer_exception__` where the real
    answer was `A specified parameter was not correct: maxCount`. The first fix matched
    that one message, and a sweep over every command then found the *other* spelling —
    pyVmomi's own machinery raises `AttributeError: type object 'object' has no attribute
    '_propInfo'` on the way, so the chain ends in an AttributeError that says nothing at
    all. So this looks for the fault rather than for a particular wrapper: the deepest
    link that carries a vSphere fault message is the answer, and if there is none the
    exception is returned as it came.
    """
    seen: list[BaseException] = []
    current: BaseException | None = exc
    while current is not None and len(seen) < 20:
        seen.append(current)
        current = current.__context__
    for candidate in reversed(seen):
        if getattr(candidate, "msg", None):
            return candidate
    return exc


def _run() -> None:
    """Turn our exceptions into clean messages + codes."""
    try:
        app()
    except ZcliError as exc:
        verbose = VERBOSITY >= log.TRACEBACK_AT
        # The log has to record how the command ended, not just what it attempted. A file
        # that stops mid-operation with no last line reads as a crash, and this is the
        # difference between "it refused, with a reason" and "it died".
        log.mod("cli").error(f"exit {exc.exit_code} · {exc.label}: {exc.message}"
                             + (f" · {exc.detail}" if exc.detail else ""))
        render.print_error(exc, verbose=verbose)
        if verbose:
            raise
        raise SystemExit(exc.exit_code) from None
    except (KeyboardInterrupt, typer.Abort):
        # 6, the code `errors.Aborted` carries: stopping a command is one event whether it
        # was stopped with Ctrl+C or by a prompt with nobody to answer it. Typer's own
        # `Abort` is caught here as well as the interrupt, because Click exits 1 for it
        # otherwise and the operator did the same thing either way.
        log.mod("cli").warning("exit 6 · interrupted by the operator")
        render.console().print("\n  aborted\n", style="warn")
        raise SystemExit(6) from None
    except Exception as exc:  # noqa: BLE001 - last resort, see below
        # pyvmomi faults are VmomiSupport objects, not ordinary exceptions: Typer tries
        # to tag them with an attribute and gets AttributeError, hiding the real cause.
        # Convert here so the operator sees the fault instead of a pyvmomi traceback.
        from ..errors import TaskFailed

        exc = _unwrapped(exc)

        # The traceback goes to the file, which always records DEBUG, and not to the
        # console: "no tracebacks unless -v" is a promise this handler was breaking, and
        # a page of pyVmomi frames is not what somebody staring at a failed command needs.
        cli = log.mod("cli")
        cli.error(f"exit 5 · unhandled {type(exc).__name__}: {exc}")
        cli.opt(exception=True).debug("the traceback for the line above")
        if VERBOSITY >= log.TRACEBACK_AT:
            raise
        render.print_error(
            TaskFailed(type(exc).__name__, detail=getattr(exc, "msg", str(exc)) or None)
        )
        raise SystemExit(5) from None
