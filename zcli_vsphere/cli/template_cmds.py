"""``template`` — the local catalog of OVA URLs and your default property values.

The catalog is deliberately independent of any vCenter: it survives environments being
rebuilt, which is the whole point. Nothing here talks to vSphere except ``list``, which
marks which templates are already present on the current environment.
"""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import config, importer, ovf, render, theme
from ..errors import UsageError, ZcliError
from ..objects import human_bytes, plural
from .across import report_unreachable

app = typer.Typer(no_args_is_help=True)

ASK = "— ask at deploy"


def _get(cfg: config.Config, name: str) -> config.Template:
    if name in cfg.templates:
        return cfg.templates[name]
    near = [n for n in cfg.templates if name.lower() in n.lower()]
    raise UsageError(
        f"no template named {name} in the catalog",
        detail="did you mean: " + ", ".join(near) if near else None,
        hint="zcli-vsphere template list",
    )


def _apply_descriptor(tpl: config.Template, desc: ovf.Descriptor) -> tuple[list[str], list[str]]:
    """Kept as a name the commands below already use; the rule itself lives in ovf."""
    return ovf.merge_into(tpl, desc)


def _stored_url(url: str) -> str:
    """What goes in the catalog: an absolute `file://` URI for anything on this machine.

    `vm export` prints `template add NAME --url <path>` as the line to run next, and a
    relative path in a catalog entry is only right from the directory it was typed in —
    the catalog is read from anywhere. `ovf.fetch` takes either spelling, so this only
    settles which one is *kept*.
    """
    from pathlib import Path
    from urllib.parse import urlparse

    if urlparse(url).scheme in ("http", "https"):
        return url
    resolved = Path(url[len("file://"):] if url.startswith("file://") else url)
    return resolved.expanduser().resolve().as_uri()


@app.command("add")
def template_add(
    ctx: typer.Context,
    name: str,
    url: str = typer.Option(..., "--url", help="http(s):// or file:// path to the OVA."),
    description: str = typer.Option("", "--description"),
    props: list[str] = typer.Option(None, "--props", help="k=v default, repeatable."),
    no_fetch: bool = typer.Option(False, "--no-fetch", help="Do not read the descriptor yet."),
) -> None:
    """Add an OVA to the catalog, reading its properties up front."""
    from . import state_of

    state = state_of(ctx)
    cfg = state.cfg
    if name in cfg.templates:
        raise UsageError(
            f"template {name} already exists", hint=f"zcli-vsphere template edit {name}"
        )

    tpl = config.Template(name=name, url=_stored_url(url), description=description)
    out = render.console()

    if no_fetch:
        cfg.templates[name] = tpl
        config.save(cfg)
        out.print(Padding(Text(f"{theme.OK} catalogued {name} (not read yet)", style="ok"), (1, 0, 1, 2)))
        return

    with render.working(f"reading the OVF descriptor from {url.split('/')[-1]}"):
        desc = ovf.fetch(url)
    _apply_descriptor(tpl, desc)

    render.step(out, "head", f"{human_bytes(desc.size)}", "accept-ranges: bytes → ranged read" if desc.ranged else "streamed")
    render.step(out, "ovf", f"{desc.name or name}.ovf", "first tar member")
    render.step(out, "parsed", f"{desc.product or name} {desc.version or ''}".strip(),
          f"{len(desc.disks)} disk {desc.disk_gb:g} GB · {len(desc.networks)} network")
    configurable = len(desc.configurable)
    with_defaults = len(desc.with_defaults)
    note = f"{with_defaults} with defaults" if with_defaults else "0 with defaults"
    render.step(out, "props", f"{len(desc.properties)} found, {configurable} configurable", note,
          warn=not with_defaults)

    if not desc.single_vm:
        out.print(
            Padding(
                Text(
                    f"{theme.WARN} this OVA holds several VMs — it imports as a vApp, not a template",
                    style="warn",
                ),
                (1, 0, 0, 2),
            )
        )

    for assignment in props or []:
        key, _, value = assignment.partition("=")
        _set_value(tpl, key, value)

    cfg.templates[name] = tpl
    config.save(cfg)

    line = Text("  ")
    line.append(f"{theme.OK} catalogued", style="ok")
    line.append(f" {name}", style="bold")
    line.append("   set defaults with: ", style="muted")
    line.append(f"zcli-vsphere template set {name} k=v", style="head")
    out.print(Padding(line, (1, 0, 1, 0)))


def _set_value(tpl: config.Template, key: str, value: str) -> str:
    """Set one property value, accepting a unique short key."""
    resolved = ovf.resolve_key(tpl.properties, key.strip())
    for prop in tpl.properties:
        if prop.key == resolved:
            prop.value = value or None
            return resolved
    raise UsageError(f"no property {key}")


@app.command("list")
def template_list(
    ctx: typer.Context,
    everywhere: bool = typer.Option(False, "--all-envs",
                                    help="A synced column per registered environment. "
                                         "Accepted before the command too."),
) -> None:
    """List catalogued templates, and where each one has been synced to.

    The catalog is local — the same list whatever you are connected to — so `--all-envs`
    and `-e "a, b"` do not change *which* templates are shown. They change how many
    columns say whether it is there, which is the question the catalog exists to raise:
    a template synced to two of your four vCenters looks identical to one synced to all
    four until something says so.
    """
    from . import state_of

    state = state_of(ctx)
    cfg = state.cfg

    # Which environments to ask, and what each one has. An environment that will not
    # answer gets a column of question marks rather than ending the listing: the catalog
    # is readable with no vCenter at all, and that must not get worse for having asked.
    #
    # `None` is how that is carried, and it had to be: an unreachable environment used to
    # become an empty set, which draws as the same `-` as a vCenter that genuinely does
    # not have the template and reports `false` in the payload. The two facts lead to
    # opposite next actions.
    names = state.env_names(everywhere)
    synced: dict[str, set[str] | None] = {}
    elsewhere: dict[str, dict[str, list[str]]] = {}
    unreachable: list[tuple[str, str]] = []
    for name in names or []:
        try:
            session = state.session(name)
            # In *that* environment's folder. Asked per environment because it is a
            # different question per environment: the folder resolves from the
            # environment's own settings, with `$dc` expanded to its own datacenter.
            synced[session.env.name], elsewhere[session.env.name] = (
                importer.synced_names(session, cfg))
        except Exception as exc:  # noqa: BLE001 - one environment must not end the listing
            synced[name] = None
            unreachable.append((name, exc.message if isinstance(exc, ZcliError) else str(exc)))
            continue

    if not synced:
        # No environment named: the current one, which is what the table has always shown.
        # Above the JSON rather than below it, where it used to be — `--json template list`
        # answered `"synced": {}` while the table beside it answered the question, and the
        # payload is the surface that cannot be read around.
        try:
            session = state.session()
            synced[session.env.name], elsewhere[session.env.name] = (
                importer.synced_names(session, cfg))
        except Exception as exc:  # noqa: BLE001 - the catalog still lists fine offline
            unreachable.append(("the current environment",
                                exc.message if isinstance(exc, ZcliError) else str(exc)))

    if state.as_json:
        render.print_json(
            [
                {
                    "name": t.name,
                    "url": t.url,
                    "description": t.description,
                    "size_bytes": t.size,
                    "properties": len(t.properties),
                    "defaults": len([p for p in t.properties if p.value is not None]),
                    "single_vm": t.single_vm,
                    # Where it is, by environment: the answer `--all-envs` was asked for
                    # and the payload never carried at all.
                    "synced": {name: (t.name in found) if found is not None else None
                               for name, found in synced.items()},
                    # And where the same-named template actually is, when it is not ours.
                    # "no" and "no, and there is one over there" lead to different next
                    # actions, and the pane has said which since it learned to.
                    "elsewhere": {name: paths for name, other in elsewhere.items()
                                  for paths in [other.get(t.name, [])] if paths},
                }
                for t in cfg.templates.values()
            ]
        )
        report_unreachable(unreachable)
        return

    out = render.console()
    if not cfg.templates:
        out.print(Padding(Text("the catalog is empty", style="muted"), (1, 0, 0, 2)))
        out.print(
            Padding(
                Text("zcli-vsphere template add NAME --url https://…/x.ova", style="head"),
                (0, 0, 1, 2),
            )
        )
        return

    grid = render.grid(padding=(0, 1))
    grid.add_column("NAME", width=20)
    # The description gives way when there are environments to show: which vCenters have
    # a template is the question this listing is for, and a truncated sentence beside it
    # is worth less than an answer.
    grid.add_column("DESCRIPTION", width=24 if len(synced) < 2 else 14)
    grid.add_column("SIZE", width=9, justify="right")
    grid.add_column("PROPS", width=6, justify="right")
    grid.add_column("DEFAULTS", width=9, justify="right")
    grid.add_column("CACHED", width=8, justify="right")
    for name in synced:
        # `ON cloud` reads as a heading over one column and as nonsense over four, where
        # the row above already says these are environments.
        grid.add_column(f"ON {name}" if len(synced) == 1 else name,
                        width=max(9, len(name) + 2))
    if not synced:
        grid.add_column("ON ENV", width=10)

    for tpl in cfg.templates.values():
        configurable = [p for p in tpl.properties if p.user_configurable]
        chosen = [p for p in configurable if p.value is not None]
        cached = config.cache_dir() / f"{tpl.name}.ova"
        grid.add_row(
            Text(tpl.name, style="bold"),
            # Whole: the grid's widths are floors, and what a template *is* is the
            # question this listing answers.
            tpl.description,
            human_bytes(tpl.size),
            str(len(tpl.properties)),
            f"{len(chosen)}/{len(configurable)}" if configurable else theme.DASH,
            human_bytes(cached.stat().st_size) if cached.exists() else theme.DASH,
            *[Text("?", style="warn") if found is None
              else Text(f"{theme.OK} synced", style="ok") if tpl.name in found
              else Text(f"{theme.WARN} elsewhere", style="warn")
              if elsewhere.get(name, {}).get(tpl.name)
              else Text(theme.DASH, style="muted")
              for name, found in synced.items()],
            *([] if synced else [Text(theme.DASH, style="muted")]),
        )

    out.print()
    out.print(Padding(grid, (0, 0, 0, 2)))
    total = len(cfg.templates)
    from .. import objects as _objects

    note = _objects.marker("tpl")
    note.append_text(Text(
                f"{plural(total, 'template')} · "
                + ("DEFAULTS = user-configurable properties you have pre-answered"
                   if len(synced) < 2 else
                   "✓ = synced to that vCenter · ? = could not ask · "
                   f"{len(synced)} environments"),
                style="muted",
    ))
    out.print(Padding(note, (1, 0, 1, 2)))
    report_unreachable(unreachable)


@app.command("info")
def template_info(ctx: typer.Context, name: str) -> None:
    """The property sheet: your default versus the value the OVA ships with."""
    from . import state_of

    state = state_of(ctx)
    tpl = _get(state.cfg, name)

    if state.as_json:
        render.print_json(tpl.model_dump())
        return

    out = render.console()
    out.print()
    out.print(Padding(render.panel(tpl.name, tpl.description), (0, 0, 0, 2)))

    render.sections(
        [
            (
                "SOURCE",
                [
                    render.kv("url", tpl.url),
                    render.kv("size", human_bytes(tpl.size)),
                    render.kv("cached", _cached_note(tpl)),
                ],
            ),
            (
                "CONTENTS",
                [
                    render.kv("product", f"{tpl.product or '?'} {tpl.version or ''}".strip()),
                    render.kv("vendor", tpl.vendor or theme.DASH),
                    render.kv(
                        "contents",
                        "1 VirtualSystem → imports as a template"
                        if tpl.single_vm
                        else "VirtualSystemCollection → imports as a vApp",
                    ),
                    render.kv("disks", f"{tpl.disk_gb or 0:g} GB"),
                    render.kv("networks", ", ".join(tpl.networks) or theme.DASH),
                ],
            ),
        ]
    )

    if not tpl.properties:
        out.print(Padding(Text("no OVF properties recorded", style="muted"), (0, 0, 1, 4)))
        return

    configurable = [p for p in tpl.properties if p.user_configurable]
    out.print(Padding(Text("OVF PROPERTIES", style="sect"), (0, 0, 0, 2)))
    grid = render.grid(padding=(0, 1))
    grid.add_column("KEY", width=23)
    grid.add_column("TYPE", width=9)
    grid.add_column("YOUR DEFAULT", width=18)
    grid.add_column("OVA DEFAULT", width=13)
    grid.add_column("LABEL", width=22)

    for prop in tpl.properties:
        secret = "password" in prop.key.lower()
        if prop.value is None:
            value = Text(ASK, style="muted") if prop.user_configurable else Text("locked", style="muted")
        else:
            value = Text("••••••••" if secret else prop.value, style="accent")
        grid.add_row(
            Text(prop.key, style="ink" if prop.user_configurable else "muted"),
            prop.type,
            value,
            Text(prop.ova_default or theme.DASH, style="muted"),
            # Whole: an OVF property label is written as a sentence and is the only
            # human-readable name a key like `guestinfo.cis.appliance.net.addr` has.
            Text(prop.label, style="muted"),
        )
    out.print(Padding(grid, (0, 0, 0, 2)))

    chosen = len([p for p in configurable if p.value is not None])
    note = Text("  ")
    note.append(f"{len(tpl.properties)} total · {len(configurable)} configurable · ", style="muted")
    note.append(f"{chosen} set by you", style="accent")
    if not any(p.ova_default for p in configurable):
        note.append(" · this OVA ships no defaults, so the catalog supplies every value",
                    style="muted")
    out.print(Padding(note, (1, 0, 1, 0)))


def _cached_note(tpl: config.Template) -> str:
    if tpl.is_local:
        return "local file — always treated as cached"
    path = config.cache_dir() / f"{tpl.name}.ova"
    return human_bytes(path.stat().st_size) if path.exists() else "no"


@app.command("inspect")
def template_inspect(ctx: typer.Context, url: str) -> None:
    """Read any OVA URL without cataloguing it — the ``govc import.spec`` equivalent."""
    from . import state_of

    state = state_of(ctx)
    with render.working(f"reading {url.split('/')[-1]}", quiet=state.as_json or state.quiet):
        desc = ovf.fetch(url)

    if state.as_json:
        render.print_json(
            {
                "name": desc.name,
                "product": desc.product,
                "vendor": desc.vendor,
                "version": desc.version,
                "size_bytes": desc.size,
                "single_vm": desc.single_vm,
                "cpus": desc.cpus,
                "memory_mb": desc.memory_mb,
                "disks": [{"id": i, "gb": gb} for i, gb in desc.disks],
                "networks": desc.networks,
                "deployment_options": desc.deployment_options,
                "properties": [p.model_dump() for p in desc.properties],
            }
        )
        return

    out = render.console()
    out.print()
    out.print(Padding(render.panel(desc.name or url, desc.info or ""), (0, 0, 0, 2)))
    # An OVF key is whatever the appliance author called it — `guestinfo.cis.appliance.net.addr`
    # is a real one — so the column is measured over this descriptor's own keys.
    key_col = render.pad_column([p.key for p in desc.properties], minimum=24)
    render.sections(
        [
            (
                "CONTENTS",
                [
                    render.kv("product", f"{desc.product or '?'} {desc.version or ''}".strip()),
                    render.kv("vendor", desc.vendor or theme.DASH),
                    render.kv("size", human_bytes(desc.size)),
                    render.kv("hardware", f"{desc.cpus or '?'} vCPU · {(desc.memory_mb or 0) / 1024:g} GB"),
                    render.kv("disks", ", ".join(f"{i} {gb:g} GB" for i, gb in desc.disks) or theme.DASH),
                    render.kv("networks", ", ".join(desc.networks) or theme.DASH),
                    render.kv(
                        "contents",
                        "1 VirtualSystem" if desc.single_vm else "VirtualSystemCollection (vApp)",
                    ),
                ],
            ),
            (
                "PROPERTIES",
                [
                    render.kv(
                        "count",
                        f"{len(desc.properties)} total · {len(desc.configurable)} configurable"
                        f" · {len(desc.with_defaults)} with defaults",
                    )
                ]
                + [
                    ("", Text(f"{p.key:<{key_col}}", style="ink")
                     + Text(f"{p.type:<9}", style="muted")
                     + Text(p.ova_default or ASK, style="muted"))
                    for p in desc.properties
                ],
            ),
        ]
    )


@app.command("set")
def template_set(
    ctx: typer.Context,
    name: str,
    assignments: list[str] = typer.Argument(None, help="key=value, short keys accepted."),
    unset: list[str] = typer.Option(None, "--unset", help="Revert a key to 'ask at deploy'."),
) -> None:
    """Record your default values for a template's OVF properties."""
    from . import state_of

    state = state_of(ctx)
    tpl = _get(state.cfg, name)
    out = render.console()
    out.print()

    for key in unset or []:
        resolved = ovf.resolve_key(tpl.properties, key)
        _set_value(tpl, resolved, "")
        out.print(Padding(Text(f"{theme.OK} {resolved} → {ASK}", style="muted"), (0, 0, 0, 2)))

    for assignment in assignments or []:
        if "=" not in assignment:
            raise UsageError(f"expected key=value, got {assignment}")
        key, _, value = assignment.partition("=")
        resolved = _set_value(tpl, key, value)
        shown = "••••••••" if "password" in resolved.lower() else value
        line = Text("  ")
        line.append(theme.OK, style="ok")
        line.append(f" {resolved} = ", style="muted")
        line.append(shown, style="accent")
        out.print(line)

    config.save(state.cfg)
    out.print()


@app.command("edit")
def template_edit(
    ctx: typer.Context,
    name: str,
    url: str = typer.Option(None, "--url"),
    description: str = typer.Option(None, "--description"),
    rename: str = typer.Option(None, "--rename"),
) -> None:
    """Change a catalog entry. Changing the URL re-reads the descriptor."""
    from . import state_of

    state = state_of(ctx)
    cfg = state.cfg
    tpl = _get(cfg, name)
    out = render.console()
    out.print()

    if description is not None:
        tpl.description = description
    if url and _stored_url(url) != tpl.url:
        tpl.url = _stored_url(url)
        with render.working(f"re-reading {tpl.name}"):
            appeared, vanished = _apply_descriptor(tpl, ovf.fetch(url))
        _report_diff(out, appeared, vanished)
    if rename:
        if rename in cfg.templates:
            raise UsageError(f"template {rename} already exists")
        del cfg.templates[name]
        tpl.name = rename
        cfg.templates[rename] = tpl

    config.save(cfg)
    out.print(Padding(Text(f"{theme.OK} updated {tpl.name}", style="ok"), (0, 0, 1, 2)))


@app.command("refresh")
def template_refresh(
    ctx: typer.Context,
    name: str = typer.Argument(None),
    all_templates: bool = typer.Option(False, "--all"),
) -> None:
    """Re-read descriptors and report what upstream changed."""
    from . import state_of

    state = state_of(ctx)
    cfg = state.cfg
    targets = list(cfg.templates.values()) if all_templates else [_get(cfg, name)]
    out = render.console()
    out.print()

    width = render.pad_column([tpl.name for tpl in targets], minimum=20)
    for tpl in targets:
        with render.working(f"re-reading {tpl.name}"):
            appeared, vanished = _apply_descriptor(tpl, ovf.fetch(tpl.url))
        line = Text("  ")
        line.append(theme.OK, style="ok")
        line.append(f" {tpl.name:<{width}}", style="bold")
        line.append(f"{len(tpl.properties)} properties", style="muted")
        out.print(line)
        _report_diff(out, appeared, vanished)

    config.save(cfg)
    out.print()


def _report_diff(out, appeared: list[str], vanished: list[str]) -> None:
    for key in appeared:
        out.print(Text(f"      + {key}", style="ok"))
    for key in vanished:
        out.print(Text(f"      - {key}  (your value is gone)", style="warn"))


@app.command("rm")
def template_rm(ctx: typer.Context, name: str) -> None:
    """Remove a template from the catalog. Never touches any vCenter."""
    from ..errors import Aborted
    from . import state_of

    state = state_of(ctx)
    _get(state.cfg, name)
    if not state.yes:
        out = render.console()
        out.print()
        out.print(Padding(Text(f"remove {name} from the catalog: {importer.FORGET_CONSEQUENCE}",
                               style="warn"), (0, 0, 1, 2)))
        if not typer.confirm("  Continue?", default=False):
            raise Aborted("cancelled by the operator")
    del state.cfg.templates[name]
    config.save(state.cfg)
    render.console().print(Padding(Text(f"{theme.OK} removed {name}", style="ok"), (1, 0, 1, 2)))


@app.command("unsync")
def template_unsync(
    ctx: typer.Context,
    name: str,
    yes: bool = typer.Option(False, "-y", "--yes", help="Skip the confirmation."),
) -> None:
    """Delete a synced template from the target environment, keeping the catalog entry.

    The counterpart to ``sync``: cleaning up an environment after a piece of work should
    not mean force-syncing a gigabyte over the template you want gone.
    """
    from .. import importer
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    row = importer.find_synced(session, name)
    if row is None:
        raise UsageError(
            f"{name} is not on {session.env.name}",
            hint=f"zcli-vsphere template sync {name}",
        )
    # The registry lists `rm` for a template, and this is the command that destroys one
    # on a vCenter — `template rm` only forgets a catalog entry.
    from .. import ops

    ops.refuse_protected_rows([row], "rm")
    if state.dry_run:
        from .ops_cmds import _dry_run

        _dry_run(state, f"delete the template from {session.env.name}", [row])
        return

    # The same shape and words as the template pane's delete: declining is exit 6, where
    # it used to return 0 — a "no" that looked like a success to the script that asked.
    from .ops_cmds import _confirm

    _confirm(state, f"delete template {name} from {session.env.name}: "
                    f"{importer.DESTROY_TEMPLATE_CONSEQUENCE}", [row], yes=yes, destructive=True)
    out = render.console()

    message = importer.unsync_template(session, name)
    if state.as_json:
        render.print_json({"template": name, "env": session.env.name, "result": message})
        return
    out.print(Padding(Text(f"{theme.OK} {message}", style="ok"), (1, 0, 1, 2)))
