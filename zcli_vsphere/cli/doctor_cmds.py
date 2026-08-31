"""``zcli-vsphere doctor`` — one block to paste into a bug report.

Everything it prints was already available: the version from ``--version``, the paths from
``config path``, the log from the state directory, the connection from ``env test``. What
was missing was one command that gathers them, so a report is a description and a paste
rather than a conversation about where things live.

Nothing here connects unless asked. ``--connect`` runs the probe; without it this is a
local self-check that works on a plane, which is exactly when someone is writing the
report. And nothing here prints a secret: the password is never read, only whether one is
stored, because the whole point is that the output can be pasted without thinking about it.
"""

from __future__ import annotations

import platform
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as pkg_version

import typer
from rich.padding import Padding
from rich.text import Text

from .. import config, log, render, theme

# What the tool cannot work without. Reported with the version actually loaded, because
# "it does not work on my machine" and "pyvmomi 7.0 is installed" are the same report.
DEPENDENCIES = ("pyvmomi", "textual", "rich", "typer", "pydantic", "httpx", "cryptography")


def _dep_versions() -> list[tuple[str, str]]:
    out = []
    for name in DEPENDENCIES:
        try:
            out.append((name, pkg_version(name)))
        except PackageNotFoundError:
            out.append((name, "MISSING"))
    return out


def _versioned(value: str) -> Text:
    """A version, in the colour a version has everywhere else in this app."""
    return Text(value, style="crit" if value == "MISSING" else theme.VERSION)


def _env_line(env, widths: tuple[int, int]) -> Text:
    """One environment, in columns, with each fact in the colour that kind of fact has.

    It was one muted-to-ink string with `·` between the parts, and the parts are different
    lengths — so six environments made six ragged lines with nothing lining up down the
    block, and the two longest wrapped. The fields are columns now, measured across the
    environments there are, which is what every table in this tool does.

    They are not one kind of thing either: a hostname is a value, a TLS mode is a verdict —
    `skip` and `verify`, the words `env list` already uses for it — an API version is a
    version, and a credential is the one fact on the line somebody is checking for.
    """
    host_w, user_w = widths
    line = Text(f"{env.host}:{env.port}".ljust(host_w), style="ink")
    line.append("  ")
    line.append(env.user.ljust(user_w), style="muted")
    line.append("  ")
    line.append(f"{'skip' if env.insecure else 'verify':<7}",
                style="warn" if env.insecure else "ok")
    line.append(f"{env.api_version or '?':<9}", style=theme.VERSION)
    line.append(f"{theme.OK} credential" if env.password
                else f"{theme.FAIL} no credential",
                style="ok" if env.password else "crit")
    return line


def _tilde(path) -> str:
    """`/Users/somebody/.config/zcli-vsphere/config.enc` -> `~/.config/…`.

    This command exists to be pasted into a bug report, and a home directory is a person's
    name most of the time. The log sink already redacts secrets before anything is written;
    printing whose laptop it was undoes some of that for no diagnostic gain — the part that
    matters is *which* file, not who owns it.
    """
    from pathlib import Path

    text = str(path)
    home = str(Path.home())
    return "~" + text[len(home):] if text.startswith(home) else text


def doctor_cmd(
    ctx: typer.Context,
    connect: bool = typer.Option(
        False, "--connect", help="Also probe the environment, as `env test` does."),
) -> None:
    """Print everything a bug report needs: versions, paths, and what is configured.

    Safe to paste. No password, no session token and no NFC ticket is read, let alone
    printed — only whether a credential is stored at all.
    """
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    cfg = state.cfg

    try:
        installed = pkg_version("zcli-vsphere")
    except PackageNotFoundError:
        from .. import __version__

        installed = f"{__version__} (not installed as a package — PEP 723 or a checkout)"

    feeds = _release_feeds()
    # `(label, value, drawn)` — the value is what `--json` carries and what a bug report
    # quotes; `drawn` is the same thing with each part in the colour that kind of fact has,
    # and `None` where the plain value is already right. The whole page had been one ink,
    # which reads as one kind of thing when it is six.
    blocks: list[tuple[str, list[tuple]]] = [
        ("VERSION", [
            ("zcli-vsphere", installed, _versioned(installed)),
            ("python", f"{platform.python_version()} ({platform.python_implementation()})",
             Text(platform.python_version(), style=theme.VERSION)
             + Text(f" ({platform.python_implementation()})", style="muted")),
            ("platform", f"{platform.system()} {platform.release()} · {platform.machine()}",
             Text(platform.system(), style="ink")
             + Text(f" {platform.release()}", style=theme.VERSION)
             + Text(f" · {platform.machine()}", style="muted")),
            # Named because the one platform nobody has run this on is the one most likely
            # to be reporting something strange.
            ("tested on", "Linux and macOS · Windows is untested",
             Text("Linux and macOS", style="ok")
             + Text(" · Windows is untested", style="warn")),
            *((name, value, _versioned(value)) for name, value in _dep_versions()),
        ]),
        ("PATHS", [
            ("config", _tilde(config.config_path()), None),
            ("key", _tilde(config.key_path()), None),
            ("cache", _tilde(config.cache_dir()), None),
            ("log", _tilde(log.log_path()), None),
        ]),
        ("CONFIG", _config_rows(cfg)),
        ("RELEASE DATA", feeds),
    ]

    if state.as_json:
        render.print_json({
            heading.lower(): {label: value for label, value, *_drawn in rows}
            for heading, rows in blocks
        })
        if connect:
            _probe_json(state)
        return

    out.print()
    for heading, rows in blocks:
        out.print(Padding(Text(heading, style="sect"), (0, 0, 0, 2)))
        width = max((len(label) for label, *_rest in rows), default=10)
        for label, value, *drawn in rows:
            # An environment's *name* is amber wherever it appears, including in the label
            # column of a report — that is where somebody looks first to find their own.
            style = theme.ENV if label.startswith("env ") else "muted"
            line = Text(f"{label:<{width}}  ", style=style)
            body = drawn[0] if drawn and drawn[0] is not None else Text(
                str(value), style="crit" if value == "MISSING" else "ink")
            line.append_text(body)
            out.print(Padding(line, (0, 0, 0, 4)))
        out.print()

    if connect:
        _probe(state, out)
    else:
        out.print(Padding(
            Text("--connect also probes the environment", style="muted"), (0, 0, 1, 2)))


def _config_rows(cfg) -> list[tuple[str, str, Text | None]]:
    """What is configured, never what it is configured *with*."""
    default = cfg.default_env or theme.DASH
    rows: list[tuple[str, str, Text | None]] = [
        ("environments", str(len(cfg.environments)), None),
        ("default", default, Text(default, style=theme.ENV)),
        ("templates", str(len(cfg.templates)), None),
        ("macros", str(len(cfg.macros)), None),
    ]
    # Measured over the environments there are, not a number picked here: a name like
    # `vcenter-01.some-long-site-name.example` is as real a hostname as `vcsa.lab`.
    envs = list(cfg.environments.values())
    widths = (max((len(f"{e.host}:{e.port}") for e in envs), default=0),
              max((len(e.user or "") for e in envs), default=0))
    for env in envs:
        # Host and user, never the password — and "stored" rather than any part of it,
        # because a report should not need to be read before it is pasted.
        rows.append((
            f"env {env.name}",
            # Not `user@host`: an SSO username already contains an @, and
            # `administrator@vsphere.local@vcsa...` reads as a typo in a bug report.
            f"{env.host}:{env.port} · {env.user} · tls "
            f"{'skipped' if env.insecure else 'verified'} · api {env.api_version or '?'}"
            f" · credential {'stored' if env.password else 'MISSING'}",
            _env_line(env, widths),
        ))
    return rows


def _release_feeds() -> list[tuple[str, str, Text]]:
    from .. import lifecycle

    rows = []
    for product in lifecycle.FEEDS:
        feed = lifecycle.load(product)
        rows.append((
            product,
            f"{len(feed.releases)} releases · {feed.age_text()}",
            # The count is the value; how old the copy is, is context for it — and an age
            # is muted everywhere in this app.
            Text(f"{len(feed.releases)} releases", style="ink")
            + Text(f" · {feed.age_text()}", style=theme.AGE),
        ))
    return rows


def _probe_targets(state) -> list[str]:
    """Which environments `--connect` covers.

    `-e "cloud, timetest"` and `--all-envs` mean here what they mean everywhere else. They
    used to mean nothing: a report from somebody with four vCenters probed whichever one
    was the default, which is rarely the one they are writing about.
    """
    names = state.env_names()
    return names or [state.env_name]


def _probe(state, out) -> None:
    from .. import probe

    for name in _probe_targets(state):
        try:
            env = config.resolve_env(state.cfg, name, insecure=state.insecure)
        except Exception as exc:  # noqa: BLE001 - a bad name is part of the report
            out.print(Padding(Text(f"PROBE {name}", style="head"), (0, 0, 0, 2)))
            out.print(Padding(Text(f"{theme.FAIL} {exc}", style="crit"), (0, 0, 1, 4)))
            continue
        out.print(Padding(Text(f"PROBE {env.name}", style="head"), (0, 0, 0, 2)))
        for step in probe.probe(env):
            mark, style = ((theme.OK, "ok") if step.ok is True
                           else ("!", "warn") if step.ok is None else (theme.FAIL, "crit"))
            line = Text(f"{mark} ", style=style)
            line.append(f"{step.name:<8}", style="head")
            line.append(step.text, style="crit" if step.ok is False else "ink")
            if step.note:
                line.append(f"   {step.note}", style="muted")
            out.print(Padding(line, (0, 0, 0, 4)))
        out.print()


def _probe_json(state) -> None:
    from .. import probe

    out = {}
    for name in _probe_targets(state):
        try:
            env = config.resolve_env(state.cfg, name, insecure=state.insecure)
        except Exception as exc:  # noqa: BLE001 - reported as the environment's answer
            out[name] = [{"step": "resolve", "ok": False, "text": str(exc), "note": ""}]
            continue
        out[env.name] = [
            {"step": step.name, "ok": step.ok, "text": step.text, "note": step.note}
            for step in probe.probe(env)
        ]
    render.print_json(out)


def register(parent: typer.Typer) -> None:
    parent.command("doctor")(doctor_cmd)
