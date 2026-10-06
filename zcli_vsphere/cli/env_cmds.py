"""``env`` — the connection manager, and ``config`` — the store itself."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import typer
from rich.padding import Padding
from rich.text import Text

from .. import config, index, probe, render, theme
from ..errors import UsageError
from ..objects import ago

app = typer.Typer(no_args_is_help=True)
config_app = typer.Typer(no_args_is_help=True)
passphrase_app = typer.Typer(no_args_is_help=True)
config_app.add_typer(passphrase_app, name="passphrase",
                     help="Protect stored passwords with a passphrase (opt-in).")

_TRUTHY = {"on", "true", "yes", "1"}
_FALSY = {"off", "false", "no", "0"}


def _now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds")


def _run_probe(env: config.Environment) -> bool:
    """Stream the probe steps. Returns True when the environment is usable."""
    out = render.console()
    out.print(Padding(Text("Testing …", style="muted"), (1, 0, 0, 2)))
    ok = True
    for step in probe.probe(env):
        if step.ok is True:
            mark, style = theme.OK, "ok"
        elif step.ok is None:
            mark, style = "!", "warn"
        else:
            mark, style = theme.FAIL, "crit"
            ok = False
        line = Text("   ")
        line.append(mark, style=style)
        line.append(" ")
        line.append(f"{step.name:<8}", style="head")
        line.append(f"{step.text:<34}", style="crit" if step.ok is False else "ink")
        line.append(step.note, style="warn" if step.ok is None else "muted")
        out.print(line)
    return ok


@app.command("add")
def env_add(
    ctx: typer.Context,
    name: str = typer.Argument(None, help="Environment name."),
    host: str = typer.Option(None, "--host"),
    user: str = typer.Option(None, "--user"),
    password: str = typer.Option(None, "--password"),
    password_stdin: bool = typer.Option(False, "--password-stdin"),
    # None rather than a literal default so an omitted flag can be told apart from an
    # explicit one, and only the omitted ones are prompted for.
    port: int = typer.Option(None, "--port", help="Default 443."),
    insecure: bool = typer.Option(None, "--insecure/--verify", help="Skip TLS verification."),
    datacenter: str = typer.Option(None, "--datacenter"),
    sync_method: str = typer.Option(None, "--method", help="auto, stream or cache."),
    default: bool = typer.Option(None, "--default/--no-default"),
) -> None:
    """Register a vCenter. Always tested before it is saved."""
    from . import state_of

    state = state_of(ctx)
    cfg = state.cfg
    out = render.console()

    out.print(Padding(Text("Add vSphere environment", style="bold"), (1, 0, 1, 2)))

    name = name or typer.prompt("  Environment name")
    if name in cfg.environments:
        raise UsageError(f"environment {name} already exists", hint=f"zcli-vsphere env edit {name}")

    host = host or typer.prompt("  Hostname / FQDN")
    user = user or typer.prompt("  Username")
    if password_stdin:
        password = typer.get_text_stream("stdin").read().strip()
    password = password or typer.prompt("  Password", hide_input=True)

    if port is None:
        port = typer.prompt("  Port", default=443, type=int, show_default=True)
    if insecure is None:
        # Asked as "verify" because that is the safe reading of the answer: saying yes
        # keeps verification on. Nested labs are usually self-signed, hence the prompt.
        insecure = not typer.confirm("  Verify TLS certificate", default=True)
    if sync_method is None:
        sync_method = typer.prompt("  Sync method", default="auto", show_default=True)
    if sync_method not in ("auto", "stream", "cache"):
        raise UsageError(
            f"unknown sync method: {sync_method}", hint="one of: auto, stream, cache"
        )
    if default is None:
        default = not cfg.environments or typer.confirm("  Set as default", default=True)

    env = config.Environment(
        name=name,
        host=host,
        user=user,
        password=password,
        port=port,
        insecure=insecure,
        datacenter=datacenter,
        sync_method=sync_method,
    )

    if not _run_probe(env):
        raise UsageError(
            f"{name} was not saved",
            detail="the connection test did not pass",
            hint="fix the problem above and run env add again",
        )

    env.last_ok = _now()
    # Seal the password only after the probe has used the plaintext to connect, and only if
    # a passphrase is set on this config — otherwise it is stored as before.
    env.password = config.seal_password(env.password, cfg)
    cfg.environments[name] = env
    if default or not cfg.default_env:
        cfg.default_env = name
    config.save(cfg)

    line = Text("  ")
    line.append(f"{theme.OK} saved", style="ok")
    line.append(f"  {name} ", style="bold")
    line.append(f"→ {config.config_path()}", style="muted")
    if cfg.default_env == name:
        line.append("  (now the default env)", style="muted")
    out.print(Padding(line, (1, 0, 1, 0)))


@app.command("list")
def env_list(ctx: typer.Context) -> None:
    """List registered environments."""
    from . import state_of

    state = state_of(ctx)
    cfg = state.cfg
    if state.as_json:
        render.print_json(
            [
                {
                    "name": e.name,
                    "host": e.host,
                    "user": e.user,
                    "port": e.port,
                    "insecure": e.insecure,
                    "api_version": e.api_version,
                    "default": cfg.default_env == e.name,
                }
                for e in cfg.environments.values()
            ]
        )
        return

    out = render.console()
    if not cfg.environments:
        out.print(Padding(Text("no environments yet", style="muted"), (1, 0, 0, 2)))
        out.print(Padding(Text("zcli-vsphere env add", style="head"), (0, 0, 1, 2)))
        return

    grid = render.grid(padding=(0, 1))
    grid.add_column("NAME", width=11)
    grid.add_column("HOST", width=24)
    grid.add_column("USER", width=28)
    grid.add_column("TLS", width=7)
    grid.add_column("VERSION", width=8)
    grid.add_column("LAST OK", width=9)

    for env in cfg.environments.values():
        is_default = cfg.default_env == env.name
        # `▸` for the default, as the TUI's environment pane draws it: `●` there means
        # *connected*, and one glyph meaning two things across the two surfaces was the
        # first inconsistency a new user could meet.
        marker = Text(f"{theme.CURSOR} " if is_default else "  ", style=theme.ENV)
        # The name in the environment colour, the same as the ENV column of every listing:
        # one colour for one kind of thing. Bold is what says *this is the default*, which
        # is a different fact from *this is an environment*.
        marker.append(env.name, style=f"bold {theme.ENV}" if is_default else theme.ENV)
        # Port and sync method are shown by `env info`; they are almost never non-default
        # and cost the columns that make the rest readable at 100 cells.
        host = env.host if env.port == 443 else f"{env.host}:{env.port}"
        grid.add_row(
            marker,
            host,
            env.user,
            Text("skip" if env.insecure else "verify", style="warn" if env.insecure else "ok"),
            env.api_version or theme.DASH,
            # An age is context for the row, not a verdict — the TLS column carries the
            # colour here, as it does in the TUI pane.
            Text(_ago(env.last_ok), style=theme.AGE),
        )

    out.print()
    out.print(Padding(grid, (0, 0, 0, 2)))
    tail = Text("  ")
    tail.append(theme.CURSOR, style=theme.ENV)
    tail.append(" = default · override per command with ", style="muted")
    tail.append("-e NAME", style="head")
    out.print(Padding(tail, (1, 0, 1, 0)))


def _ago(stamp: str | None) -> str:
    """When this environment last answered. The formatting is shared with the two cache
    displays — four copies of it existed, with three different sets of thresholds."""
    if not stamp:
        return "never"
    then = dt.datetime.fromisoformat(stamp)
    return ago((dt.datetime.now(dt.UTC) - then).total_seconds())


@app.command("test")
def env_test(
    ctx: typer.Context,
    name: str = typer.Argument(None),
    all_envs: bool = typer.Option(False, "--all-envs",
                                  help="Every registered environment. Accepted before the "
                                       "command too."),
) -> None:
    """Probe one environment, several, or every one.

    `-e "cloud, timetest"` and `--all-envs` mean here what they mean on every other reading
    command. They used to mean nothing: `--all-envs` fell through to the default
    environment and probed that one, and a comma list was handed to the resolver as if it
    were a name — a flag accepted and ignored, which is worse than a flag refused.
    """
    from . import state_of

    state = state_of(ctx)
    cfg = state.cfg
    out = render.console()

    names = [name] if name else state.env_names(everywhere=all_envs)
    if len(names) <= 1:
        env = config.resolve_env(cfg, names[0] if names else state.env_name,
                                 insecure=state.insecure)
        if not _run_probe(env):
            raise typer.Exit(3)
        out.print()
        return

    # Several: the same probe each time, under its environment's name. Not the one-line
    # summary this used to print for `--all` — "which of my vCenters is unhappy" is
    # answered by the step that failed, and a tick per environment made you run it again
    # one at a time to find out.
    good = 0
    for position, wanted in enumerate(names):
        if position:
            out.print()
        out.print(Padding(Text(wanted, style="head"), (1, 0, 0, 2)))
        try:
            env = config.resolve_env(cfg, wanted, insecure=state.insecure)
        except Exception as exc:  # noqa: BLE001 - one bad name must not end the run
            out.print(Padding(Text(f"   {theme.FAIL} {exc}", style="crit"), (0, 0, 0, 2)))
            continue
        good += bool(_run_probe(env))
    out.print(Padding(Text(f"{good} of {len(names)} reachable", style="muted"), (1, 0, 1, 2)))
    if good != len(names):
        raise typer.Exit(7)


@app.command("use")
def env_use(ctx: typer.Context, name: str) -> None:
    """Set the default environment."""
    from . import state_of

    state = state_of(ctx)
    if name not in state.cfg.environments:
        raise UsageError(f"unknown environment: {name}", hint="zcli-vsphere env list")
    state.cfg.default_env = name
    config.save(state.cfg)
    render.console().print(
        Padding(Text(f"{theme.OK} default is now {name}", style="ok"), (1, 0, 1, 2))
    )


@app.command("rm")
def env_rm(ctx: typer.Context, name: str) -> None:
    """Forget an environment."""
    from . import state_of

    state = state_of(ctx)
    if name not in state.cfg.environments:
        raise UsageError(f"unknown environment: {name}", hint="zcli-vsphere env list")
    if not state.yes:
        from ..errors import Aborted

        out = render.console()
        out.print()
        out.print(Padding(Text(f"remove environment {name}: {config.FORGET_ENV_CONSEQUENCE}",
                               style="warn"), (0, 0, 1, 2)))
        if not typer.confirm("  Continue?", default=False):
            raise Aborted("cancelled by the operator")
    del state.cfg.environments[name]
    if state.cfg.default_env == name:
        state.cfg.default_env = next(iter(state.cfg.environments), None)
    config.save(state.cfg)
    render.console().print(Padding(Text(f"{theme.OK} removed {name}", style="ok"), (1, 0, 1, 2)))


@app.command("info")
def env_info(ctx: typer.Context, name: str = typer.Argument(None)) -> None:
    """Version, build, and inventory scope for an environment."""
    from . import state_of

    state = state_of(ctx)
    session = state.session() if name is None else None
    if session is None:
        env = config.resolve_env(state.cfg, name, insecure=state.insecure)
        from ..vsphere import connect

        session = connect(env)

    about = session.content.about
    if state.as_json:
        render.print_json(
            {
                "name": session.env.name,
                "host": session.env.host,
                "fullName": about.fullName,
                "apiVersion": about.apiVersion,
                "build": about.build,
                "datacenter": session.datacenter_name(),
            }
        )
        return

    out = render.console()
    out.print()
    out.print(Padding(render.panel(session.env.name, session.env.url), (0, 0, 0, 2)))
    render.sections(
        [
            (
                "SERVER",
                [
                    render.kv("product", about.fullName),
                    render.kv("api", f"{about.apiVersion}  build {about.build}"),
                    render.kv("user", session.env.user),
                    render.kv("tls", "skipped" if session.env.insecure else "verified"),
                ],
            ),
            ("INVENTORY", [render.kv("datacenter", session.datacenter_name())]),
        ]
    )


# ── config ───────────────────────────────────────────────────────────────────


@passphrase_app.command("set")
def passphrase_set(ctx: typer.Context) -> None:
    """Protect stored passwords with a passphrase.

    A key is derived from the passphrase (scrypt) and the passwords are re-encrypted with
    it; the passphrase itself is never written to disk. After this, connecting asks for it
    once per shell — or reads ZCLI_VSPHERE_PASSPHRASE for unattended use. Nothing else about
    the config changes, and `config passphrase remove` puts it back.
    """
    from . import state_of

    cfg = state_of(ctx).cfg
    out = render.console()
    if cfg.passphrase is not None:
        raise UsageError("a passphrase is already set",
                         hint="zcli-vsphere config passphrase change")
    new = typer.prompt("  New passphrase", hide_input=True)
    if not new:
        raise UsageError("the passphrase cannot be empty")
    if typer.prompt("  Confirm passphrase", hide_input=True) != new:
        raise UsageError("the two passphrases did not match")
    config.set_passphrase(cfg, new)
    config.save(cfg)
    out.print(Padding(Text(f"{theme.OK} stored passwords are now passphrase-protected",
                           style="ok"), (1, 0, 1, 2)))


@passphrase_app.command("change")
def passphrase_change(ctx: typer.Context) -> None:
    """Change the passphrase: asks for the current one, then the new one."""
    from . import state_of

    cfg = state_of(ctx).cfg
    out = render.console()
    if cfg.passphrase is None:
        raise UsageError("no passphrase is set", hint="zcli-vsphere config passphrase set")
    config.unlock(cfg)  # validate the current one before changing anything
    new = typer.prompt("  New passphrase", hide_input=True)
    if not new:
        raise UsageError("the passphrase cannot be empty")
    if typer.prompt("  Confirm passphrase", hide_input=True) != new:
        raise UsageError("the two passphrases did not match")
    config.set_passphrase(cfg, new)
    config.save(cfg)
    out.print(Padding(Text(f"{theme.OK} passphrase changed", style="ok"), (1, 0, 1, 2)))


@passphrase_app.command("remove")
def passphrase_remove(ctx: typer.Context) -> None:
    """Remove the passphrase, returning passwords to the default storage."""
    from . import state_of

    cfg = state_of(ctx).cfg
    out = render.console()
    if cfg.passphrase is None:
        raise UsageError("no passphrase is set")
    config.remove_passphrase(cfg)  # prompts for the current passphrase to unlock first
    config.save(cfg)
    out.print(Padding(Text(f"{theme.OK} passphrase removed — passwords stored as before",
                           style="ok"), (1, 0, 1, 2)))


@config_app.command("path")
def config_path_cmd() -> None:
    """Print where configuration lives, and whether each one is there yet."""
    from .. import log as log_mod

    places = (
        ("config", config.config_path(), "environments, templates and settings, encrypted"),
        # The generation before the last save. A backup nobody can find is not a backup,
        # and the day it is wanted is a day nobody is reading source: `cp` it over the
        # line above and the environments are back.
        ("previous", config.previous_path(), "the generation before the last save"),
        ("key", config.key_path(), "what decrypts the two above — back this up"),
        ("cache", config.cache_dir(), "staged OVAs, from `template cache`"),
        ("index", index.directory(), "the cross-environment search index"),
        # The one path a bug report actually needs, and the one this command used to omit.
        # It is also the only one whose location differs per platform, which is exactly why
        # nobody can be expected to know it.
        ("log", log_mod.log_path(), "always on, always DEBUG, rotated at 10 MB"),
    )

    out = render.console()
    out.print()
    width = max(len(label) for label, _p, _w in places) + 2
    # The sizes line up under each other rather than each one starting wherever its path
    # ended — measured over the paths, the way every other hand-drawn column here is.
    path_width = render.pad_column([path for _label, path, _what in places], gutter=3)
    for label, path, what in places:
        line = Text(f"{label:<{width}}", style="muted")
        # A path that is not there yet is not a fault — a fresh install has none of them —
        # but which of them exist is the first thing anybody asks of this list.
        exists = Path(str(path)).exists()
        line.append(f"{theme.OK} " if exists else "  ", style="ok")
        line.append(str(path), style="ink" if exists else "muted")
        size = _size_of(path) if exists else ""
        if size:
            line.pad_right(max(1, path_width - len(str(path))))
            line.append(size, style=theme.MUTED)
        out.print(Padding(line, (0, 0, 0, 2)))
        out.print(Padding(Text(f"{'':<{width}}  {what}", style="muted"), (0, 0, 0, 2)))
    out.print()


def _size_of(path) -> str:
    """How much is there, for the two that grow: the OVA cache and the log."""
    # `file_size`, not `human_bytes`: a config store is fourteen kilobytes and a log is a
    # few hundred, and a listing that calls both of them `0 MB` has answered a question
    # nobody asked.
    from ..objects import file_size

    where = Path(str(path))
    try:
        if where.is_dir():
            total = sum(item.stat().st_size for item in where.rglob("*") if item.is_file())
            return file_size(total) if total else ""
        return file_size(where.stat().st_size)
    except OSError:
        return ""


@config_app.command("set")
def config_set(
    key: str = typer.Argument(..., help="setting name, e.g. auto-bars"),
    value: str = typer.Argument(..., help="on/off, a number, a word, or a comma list"),
) -> None:
    """Change a display setting.

    The CLI half of F10. Both surfaces read the same stored settings, so a bar width
    pinned here is the width the TUI draws, and vice versa.

    All four kinds of setting are settable from here. Three of them were not: `theme` and
    `log-level` are words and this asked for a number, and the two lists had no spelling
    at all — so the pane could change them and the CLI could only watch.
    """
    from ..config import Settings
    from ..tui.settings import OPTIONS

    attr = key.replace("-", "_")
    fields = Settings.model_fields
    if attr not in fields:
        raise UsageError(
            f"unknown setting {key!r}",
            hint="one of: " + ", ".join(f.replace("_", "-") for f in fields),
        )

    option = next((entry for entry in OPTIONS if entry.attr == attr), None)
    allowed = _allowed(attr, fields[attr], option)
    annotation = fields[attr].annotation
    if annotation is bool:
        if value.lower() not in _TRUTHY | _FALSY:
            raise UsageError(f"{key} is on or off, not {value!r}")
        parsed: object = value.lower() in _TRUTHY
    elif annotation is int:
        if not value.lstrip("-").isdigit():
            raise UsageError(f"{key} takes a number, not {value!r}")
        parsed = int(value)
        if option is not None and option.hi and not option.lo <= parsed <= option.hi:
            # Clamped by the validators anyway, and saying so beats saving 900 and
            # printing 40 back as though that was what was asked for.
            raise UsageError(f"{key} is {option.lo}-{option.hi}, not {value}")
    elif annotation is str:
        choices = [choice.strip() for choice in allowed.split("|")]
        if value not in choices:
            raise UsageError(f"{key} is one of {allowed}, not {value!r}",
                             hint=f"zcli-vsphere config settings {key}")
        parsed = value
    else:
        # A list: `cl,dc,f` or `none` to empty it. Validated here rather than left to the
        # field validator, which drops what it does not know without saying so — a typo
        # would have looked like the setting refusing to take.
        known = [name.strip() for name in allowed.split(",")]
        wanted = [] if value.lower() in {"none", ""} else [
            name.strip() for name in value.split(",") if name.strip()]
        unknown = [name for name in wanted if name not in known]
        if unknown:
            raise UsageError(f"{key} does not know {', '.join(unknown)}",
                             hint=f"one of: {allowed}   ·   `none` empties it")
        parsed = wanted

    cfg = config.load()
    before = _shown(getattr(cfg.settings, attr))
    setattr(cfg.settings, attr, parsed)
    # Re-validate rather than trusting the assignment: the field validators are what keep
    # a hand-typed 900 from becoming a 900-cell bar.
    cfg.settings = Settings.model_validate(cfg.settings.model_dump())
    config.save(cfg)

    after = _shown(getattr(cfg.settings, attr))
    out = render.console()
    out.print()
    line = Text(f"{theme.OK} ", style="ok") + Text(f"{key}  ", style="muted")
    if before == after:
        line.append(after, style="muted").append("  (unchanged)", style="muted")
    else:
        line.append(before, style="muted").append("  →  ", style="muted")
        line.append(after, style="val")
    out.print(Padding(line, (0, 0, 0, 2)))
    out.print()


# What a setting is called in the pane, for the two whose `Option` is one entry per list
# member: the TUI draws nine checkboxes headed "expand these by default", and nine rows
# saying `tree-expanded` here would have been that pane transcribed rather than answered.
_LISTS = {
    "tree_expanded": ("Explorer: expand these by default",
                      "which container types open without a keystroke — everything else "
                      "opens when you ask it to"),
    "task_columns": ("Tasks: columns to draw",
                     "which columns the Tasks view shows, in the view's own order"),
}


def _allowed(attr: str, field, option) -> str:
    """What `config set` will take for this one. The reason the column is here: the range
    is checked on the way in, and being told afterwards is being told too late."""
    from ..objects import EXPANDABLE
    from ..tui.panes import TaskScreen

    if option is not None and option.choices:
        return " | ".join(option.choices)
    if option is not None and option.hi:
        # A hyphen and not an en dash, for the reason `settings.range_text` gives: the
        # website's font is subset to the glyph set in `design/README.md`, and anything
        # outside it is a box on the page.
        return f"{option.lo}-{option.hi}"
    if field.annotation is bool:
        return "on | off"
    if field.annotation is int:
        return "number"
    if attr == "tree_expanded":
        return ", ".join(sorted(EXPANDABLE))
    if attr == "task_columns":
        return ", ".join(key for key, _header, _get in TaskScreen.COLUMNS)
    return "text"


def _shown(value: object) -> str:
    """One cell for a value of any of the four kinds a setting can be.

    Lists are joined with a comma *and a space* so the column can wrap between names
    rather than folding through the middle of one.
    """
    if isinstance(value, bool):
        # A box, from `theme.CHECK`, the way the settings pane draws the same value: the
        # dot is a power or connection state everywhere else in the app.
        return f"[{theme.CHECK}] on" if value else "[ ] off"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value) or theme.DASH
    return str(value)


@config_app.command("settings")
def config_settings(
    name: str = typer.Argument("", help="one setting, or part of its name — in full"),
) -> None:
    """List the display settings, or read one of them in full.

    The CLI half of F10, and the same stored settings: what is listed here is what the TUI
    draws with. The table is one line per setting so the list stays a list; naming one
    prints what it is for, which is the paragraph the pane shows beside its control.
    """
    from ..config import Settings
    from ..tui.settings import OPTIONS

    settings = config.load().settings
    defaults = Settings()
    fields = Settings.model_fields

    # One row per *setting*. `OPTIONS` is one entry per control, and the explorer's nine
    # checkboxes are nine controls over one list — printed straight through, this command
    # drew `tree-expanded` nine times with the same value beside it.
    first: dict[str, object] = {}
    for option in OPTIONS:
        first.setdefault(option.attr, option)

    wanted = name.replace("-", "_").lower()
    if wanted and not any(wanted in attr for attr in first):
        raise UsageError(
            f"no setting matches {name!r}",
            hint="one of: " + ", ".join(f.replace("_", "-") for f in fields),
        )

    def described(attr: str) -> tuple[str, str, str, str, str, str, str]:
        option = first[attr]
        label, why = _LISTS.get(attr, (option.label, option.why))
        value = getattr(settings, attr)
        default = getattr(defaults, attr)
        # `auto` is a decision, not an answer: what the terminal was asked and what it
        # replied are different facts, and the reply is the one somebody reading a colour
        # they dislike is after.
        shown = (f"auto ({theme.active()})"
                 if attr == "theme" and value == "auto" else _shown(value))
        return (attr.replace("_", "-"), shown, _shown(default) if value != default else "",
                _allowed(attr, fields[attr], option), label, why, _shown(default))

    out = render.console()
    if wanted:
        _one_setting(out, [described(attr) for attr in first if wanted in attr], first)
        return

    groups: dict[str, list[str]] = {}
    for attr, option in first.items():
        groups.setdefault(option.section.split(" · ")[0], []).append(attr)

    rows: list[tuple[str, str, str, str, str, str, str]] = []
    changed = 0
    for heading, attrs in groups.items():
        # The heading is a row of the same table rather than a `print` between tables.
        # Five separate tables measured their own columns and no two lined up, which is
        # the one thing a list of settings has to do.
        rows.append((heading, "", "", "", "", "", ""))
        for attr in attrs:
            row = described(attr)
            rows.append(row)
            changed += bool(row[2])

    # Three of the five columns have a natural width — a name, a value, a range — and two
    # of those hold a list of type names that would otherwise take half the terminal. They
    # are capped and wrap inside the cap; the label takes what is left. `max_width`
    # throughout, never `width`, which `render.grid` treats as a floor.
    caps = {1: 22, 2: 22, 3: 26}
    widths = {column: min(caps.get(column, 999),
                          max([len(row[column]) for row in rows] + [len(header)]))
              for column, header in enumerate(("NAME", "VALUE", "DEFAULT", "ALLOWED"))}
    spare = out.width - 6 - 5 * 2 - sum(widths.values())

    table = render.grid(padding=(0, 2))
    for column, header in enumerate(("NAME", "VALUE", "DEFAULT", "ALLOWED", "WHAT IT IS")):
        table.add_column(Text(header, style="muted"), no_wrap=column == 0,
                         max_width=max(24, spare) if column == 4 else widths[column])
    for row_name, shown, default, allowed, label, _why, _plain in rows:
        if not shown and not label:
            table.add_row(Text(row_name, style="sect"), "", "", "", "")
            continue
        table.add_row(
            Text(row_name, style="ink"),
            # `val` is the style a changed setting wears in `host settings list` too: the
            # same question — is this still the shipped answer — asked of this tool rather
            # than of an ESXi host.
            Text(shown, style="val" if default else "ink"),
            Text(default or "", style="muted"),
            Text(allowed, style="muted"),
            Text(label, style="muted"),
        )

    out.print()
    out.print(Padding(table, (0, 0, 0, 2)))
    out.print()
    tail = Text("  ", style="muted")
    tail.append(f"{changed} changed from the default" if changed
                else "everything is at its default", style="val" if changed else "muted")
    tail.append("   ·   ", style="muted")
    tail.append("config settings <name>", style="ink")
    tail.append(" reads one in full   ·   ", style="muted")
    tail.append("config set <name> <value>", style="ink")
    tail.append(" changes one", style="muted")
    out.print(tail)
    out.print()


def _one_setting(out, matched, first) -> None:
    """One setting, or the few a partial name matched, the way `info` prints anything.

    The paragraph is why this form exists: the reason a setting is worth changing does not
    fit a table cell, and the pane on F10 has always shown it beside the control.
    """
    blocks = []
    for name, shown, default, allowed, label, why, plain in matched:
        attr = name.replace("-", "_")
        entries = [
            (Text(name, style="ink"), Text(label, style="muted")),
            ("now", Text(shown, style="val" if default else "ink")),
            ("default", Text(plain, style="muted")),
            ("allowed", Text(allowed, style="muted")),
        ]
        if why:
            entries += [(None, Text(why, style="muted"))]
        entries += [("change it", Text(f"zcli-vsphere config set {name} ", style="muted")
                     + Text(_suggested(allowed, plain, shown), style="ink"))]
        blocks.append((first[attr].section.split(" · ")[0], entries))
    render.sections(blocks)


def _suggested(allowed: str, plain: str, shown: str) -> str:
    """The value to put in the example line: the other choice, when there are two.

    `config set icons on` when icons are already on is an example of the syntax and
    nothing else. What somebody reading this row wants is the line that changes it.
    """
    choices = [choice.strip() for choice in allowed.split("|")] if "|" in allowed else []
    if choices:
        # The stored value, not the rendered one: `theme` renders as `auto (dark)` and
        # `icons` as `● on`, and neither of those is a word `config set` would take.
        now = shown.split(" ")[0] if shown.startswith(("●", "○")) is False else shown[2:]
        now = plain if now not in choices and plain in choices else now
        return next((choice for choice in choices if choice != now), choices[0])
    return "<value>"


@config_app.command("show")
def config_show(ctx: typer.Context) -> None:
    """What this tool has stored: environments, templates, macros and settings.

    Redacted — passwords and any OVF property whose key says password read `***`.

    On a terminal this is a summary, because the whole file is a few hundred lines of JSON
    and the questions asked of it are *which vCenters are registered*, *what is the
    default* and *has anything been changed*. Piped or under `--json` it is that JSON,
    unchanged and complete: `config show | jq` reads what it always read.
    """
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    if state.as_json or not out.is_terminal:
        print(config.export_json(state.cfg, redacted=True))
        return

    cfg = state.cfg
    defaults = config.Settings()
    changed = [name for name in config.Settings.model_fields
               if getattr(cfg.settings, name) != getattr(defaults, name)]
    cached = {path.name for path in config.cache_dir().glob("*")}

    envs = []
    # The account lines up under the account, not under whichever host happened to be
    # longest on the line above — measured over the hosts rather than picked.
    host_width = render.pad_column(
        [f"{env.host}:{env.port}" if env.port != 443 else env.host
         for env in cfg.environments.values()], gutter=3)
    for name, env in cfg.environments.items():
        host = f"{env.host}:{env.port}" if env.port != 443 else env.host
        line = Text(host, style="ink")
        line.pad_right(max(0, host_width - len(host)))
        # The account, after the host it is an account on. `user@host` reads as an ssh
        # target and is not one — every user here already has an @ in it.
        line.append(env.user, style="muted")
        if name == cfg.default_env:
            line.append(f"   {theme.OK} default", style="ok")
        # TLS is deliberately not here: `env list` has a column for it, and a second
        # place saying it is a second place to keep right.
        envs.append((Text(name, style=theme.ENV), line))

    templates = []
    url_width = render.pad_column([tpl.url for tpl in cfg.templates.values()], gutter=3)
    for name, tpl in cfg.templates.items():
        # Whole, and wrapped by the section if it has to be. A catalogue URL is the one
        # thing somebody reads this listing to copy.
        line = Text(str(tpl.url), style="muted")
        line.pad_right(max(0, url_width - len(str(tpl.url))))
        if any(entry.startswith(name) for entry in cached):
            line.append(f"{theme.OK} cached", style="ok")
        templates.append((Text(name, style="ink"), line))

    blocks = [
        ("ENVIRONMENTS", envs or [(None, Text("none registered — `env add`", style="muted"))]),
        ("TEMPLATES", templates or [(None, Text("none — `template add <url>`", style="muted"))]),
    ]
    if cfg.macros:
        blocks.append(("MACROS", [
            (Text(name, style="ink"),
             Text(macro.description or f"{len(macro.items)} keystrokes", style="muted"))
            for name, macro in cfg.macros.items()]))
    # The guest logins the `vm guest` commands saved: how many, and where the full listing
    # is. Counted here rather than tabled, because `vm guest login --list` already draws
    # the table and a second copy of it is a second place to keep right.
    logins = sum(len(per_vcenter) for per_vcenter in cfg.guest_credentials.values())
    blocks.append(("GUEST LOGINS", [
        (Text("saved", style="muted"),
         Text(f"{logins} — zcli-vsphere vm guest login --list", style="ink") if logins
         else Text("none — `vm guest login VM -U root`", style="muted")),
    ]))
    blocks.append(("SETTINGS", [
        (Text("changed", style="muted"),
         Text(", ".join(name.replace("_", "-") for name in changed), style="val")
         if changed else Text("none — all at their defaults", style="muted")),
        (Text("read them", style="muted"), Text("zcli-vsphere config settings", style="ink")),
    ]))
    blocks.append(("STORED IN", [
        (Text("file", style="muted"), Text(str(config.config_path()), style="ink")),
        # Whether the passwords inside that file — the vCenters' and the guests' — sit
        # under the passphrase or only under the key beside the file. The one fact about
        # the store somebody asks `config show` for after `config passphrase set`, and the
        # summary did not say it.
        (Text("passwords", style="muted"), _passphrase_state(cfg)),
        (Text("whole thing", style="muted"),
         Text("zcli-vsphere config show --json", style="ink")),
    ]))
    render.sections(blocks, width=18)


def _passphrase_state(cfg: config.Config) -> Text:
    """One line on the passphrase: on and unlocked, on and not, or off."""
    if cfg.passphrase is None:
        line = Text("in the clear inside the encrypted file", style="ink")
        line.append("   zcli-vsphere config passphrase set", style="muted")
        return line
    line = Text(f"{theme.OK} sealed under a passphrase", style="ok")
    if config.env_var("PASSPHRASE") is not None:
        line.append("   unlocked by ZCLI_VSPHERE_PASSPHRASE", style="muted")
    elif config.passphrase_ready(cfg):
        line.append("   unlocked this process", style="muted")
    else:
        line.append("   asked for when a command connects", style="muted")
    return line
