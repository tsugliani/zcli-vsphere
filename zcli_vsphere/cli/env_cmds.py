"""``env`` — the connection manager, and ``config`` — the store itself."""

from __future__ import annotations

import datetime as dt

import typer
from rich.padding import Padding
from rich.text import Text

from .. import config, index, probe, render, theme
from ..errors import UsageError
from ..objects import ago

app = typer.Typer(no_args_is_help=True)
config_app = typer.Typer(no_args_is_help=True)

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
        marker = Text(f"{theme.ON} " if is_default else "  ", style="accent")
        # The name in the same amber as the dot beside it and as the ENV column of every
        # listing: one colour for one kind of thing. Bold is what says *this is the
        # default*, which is a different fact from *this is an environment*.
        marker.append(env.name, style="bold accent" if is_default else "accent")
        # Port and sync method are shown by `env info`; they are almost never non-default
        # and cost the columns that make the rest readable at 100 cells.
        host = env.host if env.port == 443 else f"{env.host}:{env.port}"
        grid.add_row(
            marker,
            host,
            env.user,
            Text("skip" if env.insecure else "verify", style="warn" if env.insecure else "ok"),
            env.api_version or theme.DASH,
            Text(_ago(env.last_ok), style="ok" if env.last_ok else "muted"),
        )

    out.print()
    out.print(Padding(grid, (0, 0, 0, 2)))
    tail = Text("  ")
    tail.append(theme.ON, style="accent")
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
    if not state.yes and not typer.confirm(f"  Remove environment {name}?", default=False):
        raise typer.Exit(6)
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


@config_app.command("path")
def config_path_cmd() -> None:
    """Print where configuration lives."""
    from .. import log as log_mod

    out = render.console()
    out.print()
    for label, path in (
        ("config", config.config_path()),
        # The generation before the last save. A backup nobody can find is not a backup,
        # and the day it is wanted is a day nobody is reading source: `cp` it over the
        # line above and the environments are back.
        ("previous", config.previous_path()),
        ("key", config.key_path()),
        ("cache", config.cache_dir()),
        ("index", index.directory()),
        # The one path a bug report actually needs, and the one this command used to omit.
        # It is also the only one whose location differs per platform, which is exactly why
        # nobody can be expected to know it.
        ("log", log_mod.log_path()),
    ):
        # Nine, not eight: `previous` is eight characters and ran into its own path.
        out.print(Padding(Text(f"{label:<9}", style="muted") + Text(str(path)), (0, 0, 0, 2)))
    out.print()


@config_app.command("set")
def config_set(
    key: str = typer.Argument(..., help="setting name, e.g. auto-bars"),
    value: str = typer.Argument(..., help="on/off, or a number"),
) -> None:
    """Change a display setting.

    The CLI half of F10. Both surfaces read the same stored settings, so a bar width
    pinned here is the width the TUI draws, and vice versa.
    """
    from ..config import Settings

    attr = key.replace("-", "_")
    fields = Settings.model_fields
    if attr not in fields:
        raise UsageError(
            f"unknown setting {key!r}",
            hint="one of: " + ", ".join(f.replace("_", "-") for f in fields),
        )

    if fields[attr].annotation is bool:
        if value.lower() not in _TRUTHY | _FALSY:
            raise UsageError(f"{key} is on or off, not {value!r}")
        parsed: object = value.lower() in _TRUTHY
    else:
        if not value.lstrip("-").isdigit():
            raise UsageError(f"{key} takes a number, not {value!r}")
        parsed = int(value)

    cfg = config.load()
    setattr(cfg.settings, attr, parsed)
    # Re-validate rather than trusting the assignment: the field validators are what keep
    # a hand-typed 900 from becoming a 900-cell bar.
    cfg.settings = Settings.model_validate(cfg.settings.model_dump())
    config.save(cfg)

    out = render.console()
    out.print()
    out.print(Padding(Text(f"{theme.OK} ", style="ok")
                      + Text(f"{key} = ", style="muted")
                      + Text(str(getattr(cfg.settings, attr))), (0, 0, 0, 2)))
    out.print()


@config_app.command("settings")
def config_settings() -> None:
    """Show the display settings and what each one does."""
    from ..tui.settings import OPTIONS

    settings = config.load().settings
    out = render.console()
    out.print()
    for option in OPTIONS:
        value = getattr(settings, option.attr)
        shown = ("on" if value else "off") if isinstance(value, bool) else str(value)
        out.print(Padding(
            Text(f"{option.attr.replace('_', '-'):<16}", style="muted")
            + Text(f"{shown:<6}") + Text(option.why, style="muted"), (0, 0, 0, 2)))
    out.print()


@config_app.command("show")
def config_show(ctx: typer.Context) -> None:
    """Print the configuration with secrets redacted."""
    from . import state_of

    print(config.export_json(state_of(ctx).cfg, redacted=True))
