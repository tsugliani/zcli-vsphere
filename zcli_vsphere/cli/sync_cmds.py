"""``template sync``, and ``vm deploy``.

The two halves of the core workflow: push a catalogued OVA into whichever vCenter you are
pointed at, then clone from it with the OVF properties already answered.
"""

from __future__ import annotations

import re
import time

import typer
from rich.padding import Padding
from rich.progress import BarColumn, Progress, TextColumn
from rich.text import Text

from .. import config, importer, inventory, ops, render, theme
from ..errors import Aborted, TaskFailed, UsageError
from ..objects import human_bytes


def _import_source_url(url: str) -> str:
    """An absolute `file://` URI for a local OVA, the URL untouched for a remote one.

    `build_plan` builds a throwaway `Template` from the import source, and a relative path
    in one is only right from the directory it was typed in — same rule `template add`
    keeps, without reaching into that module for the private helper.
    """
    from pathlib import Path
    from urllib.parse import urlparse

    if urlparse(url).scheme in ("http", "https"):
        return url
    raw = url[len("file://"):] if url.startswith("file://") else url
    return Path(raw).expanduser().resolve().as_uri()


def _parse_kv(pairs: list[str] | None, what: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for pair in pairs or []:
        if "=" not in pair:
            raise UsageError(f"expected key=value for {what}, got {pair}")
        key, _, value = pair.partition("=")
        out[key.strip()] = value
    return out


def _resolve_props(template: config.Template, given: dict[str, str]) -> dict[str, str]:
    """Expand short property keys against the template's own key list."""
    from .. import ovf

    return {ovf.resolve_key(template.properties, k): v for k, v in given.items()}


def _print_plan(plan: importer.Plan, *, title: str) -> None:
    out = render.console()
    out.print()
    out.print(Padding(Text(title, style="bold"), (0, 0, 1, 2)))

    rows = [
        ("pool", plan.pool.name),
        ("host", plan.host.name if plan.host else "auto (DRS)"),
        ("datastore", plan.datastore.name),
        (
            "folder",
            plan.folder_path + ("" if plan.folder_exists else "   will be created"),
        ),
        ("disk mode", plan.disk_mode),
        ("method", plan.method),
    ]
    for label, value in rows:
        line = Text("    ")
        line.append(f"{label:<12}", style="muted")
        line.append(str(value), style="warn" if "will be created" in str(value) else "ink")
        out.print(line)

    out.print()
    for declared, network in plan.network_map.items():
        line = Text("    ")
        line.append(f"{'network':<12}", style="muted")
        line.append(f"{declared} → {network.name}", style="ink")
        out.print(line)

    if plan.properties:
        out.print()
        grid = render.grid(padding=(0, 1))
        grid.add_column("PROPERTY", width=24)
        grid.add_column("VALUE", width=24)
        grid.add_column("SOURCE", width=26)
        for key, (value, source) in plan.properties.items():
            secret = "password" in key.lower()
            shown = "••••••••" if secret and value else (value or "(empty)")
            note = {
                "flag": "--props",
                "catalog": "catalog",
                "ova": "OVA default",
                "empty": "no default · set per clone",
            }[source]
            grid.add_row(
                Text(key, style="ink"),
                Text(shown, style="muted" if source == "empty" else "accent"),
                Text(note, style="warn" if source == "empty" else "muted"),
            )
        out.print(Padding(grid, (0, 0, 0, 2)))

    if plan.replaces is not None:
        out.print(
            Padding(
                Text(f"{theme.WARN} a template named {plan.entity_name} already exists",
                     style="warn"),
                (1, 0, 0, 2),
            )
        )


def _transfer(plan: importer.Plan, session, *, mark: bool = True) -> object:
    """Run the import with a live progress bar."""
    out = render.console()
    columns = [
        TextColumn("   [dim]{task.fields[stage]:<10}[/dim]"),
        BarColumn(bar_width=28, complete_style=theme.GREEN, finished_style=theme.GREEN),
        TextColumn("[bold]{task.percentage:>3.0f}%[/bold]"),
        TextColumn("[dim]{task.fields[note]}[/dim]"),
    ]

    with Progress(*columns, console=out, transient=False) as bar:
        handle = bar.add_task("import", total=100, stage="upload", note="")

        def update(progress: importer.Progress) -> None:
            note = (
                f"{human_bytes(progress.sent)} / {human_bytes(progress.total)}"
                f"  {human_bytes(progress.rate)}/s"
            )
            if progress.eta > 1:
                note += f"  eta {progress.eta:.0f}s"
            if progress.note:
                note += f"  · {progress.note}"
            bar.update(handle, completed=progress.percent, stage=progress.method, note=note)

        entity = importer.import_ova(session, plan, on_progress=update, mark_template=mark)
        bar.update(handle, completed=100, stage="done", note="")
    return entity


def register(template_app: typer.Typer, vm_app: typer.Typer) -> None:
    def _sync():
        def command(
            ctx: typer.Context,
            names: list[str] = typer.Argument(..., help="Catalogued template names."),
            force: bool = typer.Option(
                False, "--force",
                help="Replace a template that already exists on the target. It is renamed "
                     "first and destroyed only after the new import succeeds."),
            cluster: str = typer.Option(None, "--cluster"),
            pool: str = typer.Option(None, "--pool"),
            host: str = typer.Option(None, "--host"),
            datastore: str = typer.Option(None, "--datastore"),
            folder: str = typer.Option(None, "--folder", help="Overrides the configured default."),
            network: list[str] = typer.Option(None, "--network", help="SRC=DST, repeatable."),
            props: list[str] = typer.Option(None, "--props", help="k=v, repeatable."),
            disk_mode: str = typer.Option("thin", "--disk-mode"),
            method: str = typer.Option(None, "--method", help="auto, stream or cache."),
            yes: bool = typer.Option(False, "-y", "--yes"),
        ) -> None:
            from . import state_of

            state = state_of(ctx)
            session = state.session()
            cfg = state.cfg

            if disk_mode not in ("thin", "thick", "eagerZeroedThick"):
                raise UsageError(
                    f"unknown disk mode: {disk_mode}",
                    hint="one of: thin, thick, eagerZeroedThick",
                )

            datacenter = session.datacenter_name()
            folder_path = folder or config.template_folder_for(cfg, session.env, datacenter)
            chosen_method = method or session.env.sync_method

            plans: list[importer.Plan] = []
            # Resolving placement reads the inventory; on a large vCenter that is
            # several seconds before the transfer bar has anything to show.
            with render.working("resolving placement", quiet=state.as_json):
                for name in names:
                    template = cfg.templates.get(name)
                    if template is None:
                        raise UsageError(
                            f"no template named {name} in the catalog",
                            hint="zcli-vsphere template list",
                        )
                    if not template.properties and not template.networks:
                        raise UsageError(
                            f"{name} has never been read",
                            hint=f"zcli-vsphere template refresh {name}",
                        )
                    plans.append(
                        importer.build_plan(
                            session,
                            template,
                            cluster=cluster,
                            pool=pool,
                            host=host,
                            datastore=datastore,
                            folder_path=folder_path,
                            network_map=_parse_kv(network, "--network"),
                            props=_resolve_props(template, _parse_kv(props, "--props")),
                            disk_mode=disk_mode,
                            method=chosen_method,
                        )
                    )

                if state.dry_run:
                    total = sum(p.template.size or 0 for p in plans)
                    for plan in plans:
                        _print_plan(plan, title=f"Sync plan · {plan.template.name} → {session.env.name}")
                    render.console().print(
                        Padding(
                            Text(f"total {human_bytes(total)} · nothing was transferred", style="muted"),
                            (1, 0, 1, 2),
                        )
                    )
                    return

            # sync only ever creates; --force replaces. Refusing here means a mistake
            # costs nothing rather than a gigabyte and a destroyed template.
            for plan in plans:
                if plan.replaces is not None and not force:
                    raise UsageError(
                        f"template {plan.entity_name} already exists on {session.env.name}",
                        detail=f"at {plan.replaces['path']}",
                        hint=f"zcli-vsphere template sync {plan.template.name} --force",
                    )

            if force:
                for plan in plans:
                    if plan.replaces is None:
                        continue
                    dependents = importer.linked_clone_dependents(session, plan.replaces)
                    if dependents:
                        # -y must not override this: the damage is silent and lands on a
                        # running VM, not on the template being replaced.
                        raise UsageError(
                            f"{plan.entity_name} has linked clones depending on it",
                            detail="linked: " + ", ".join(dependents),
                            hint="delete or convert those VMs first",
                        )
                    _warn_replace(plan, yes=yes or state.yes)

            out = render.console()
            results = []
            for plan in plans:
                out.print()
                head = Text("  ")
                head.append(plan.template.name, style="bold")
                head.append(" → ", style="muted")
                head.append(session.env.name, style=theme.ENV)
                head.append(f" · {plan.folder_path} · {plan.datastore.name}", style="muted")
                out.print(head)

                started = time.monotonic()
                try:
                    if plan.replaces is not None:
                        outcome = importer.replace_template(
                            session, plan, lambda p=plan: _transfer(p, session)
                        )
                    else:
                        _transfer(plan, session)
                        outcome = "created"
                except TaskFailed as exc:
                    results.append((plan, "failed", exc.message))
                    render.print_error(exc)
                    continue

                elapsed = time.monotonic() - started
                session.invalidate("tpl")
                template = plan.template
                if session.env.name not in template.synced_to:
                    template.synced_to.append(session.env.name)
                config.save(cfg)

                line = Text("  ")
                line.append(f"{theme.OK} {outcome}", style="ok")
                line.append(f" {plan.entity_name}", style="bold")
                line.append(
                    f" · {plan.method} · {elapsed / 60:.0f}m{elapsed % 60:02.0f}s", style="muted"
                )
                out.print(line)
                results.append((plan, outcome, ""))

            failed = [r for r in results if r[1] == "failed"]
            if failed and len(failed) < len(results):
                from ..errors import Partial

                raise Partial(f"{len(failed)} of {len(results)} failed")
            if failed:
                raise UsageError("sync failed")

        command.__doc__ = "Push catalogued templates to the current environment."
        return command

    # One command with a flag, not two commands. `force-sync` was the only hyphenated verb
    # in the tool and the only place where "the same thing, harder" was a separate name —
    # and the flag is where the destructive half belongs, beside the confirmation.
    template_app.command("sync")(_sync())

    @template_app.command("cache")
    def template_cache(
        ctx: typer.Context,
        name: str,
        purge: bool = typer.Option(False, "--purge"),
    ) -> None:
        """Stage an OVA locally, or remove the staged copy."""
        from . import state_of

        state = state_of(ctx)
        template = state.cfg.templates.get(name)
        if template is None:
            raise UsageError(f"no template named {name}", hint="zcli-vsphere template list")

        path = importer.cache_path(template)
        out = render.console()

        if purge:
            removed = 0
            for candidate in (path, path.with_suffix(".part")):
                if candidate.exists() and not template.is_local:
                    removed += candidate.stat().st_size
                    candidate.unlink()
            out.print(
                Padding(Text(f"{theme.OK} purged {human_bytes(removed)}", style="ok"), (1, 0, 1, 2))
            )
            return

        if template.is_local:
            out.print(
                Padding(Text("a local file is always treated as cached", style="muted"), (1, 0, 1, 2))
            )
            return

        columns = [
            TextColumn("   [dim]download[/dim]"),
            BarColumn(bar_width=28, complete_style=theme.GREEN),
            TextColumn("[bold]{task.percentage:>3.0f}%[/bold]"),
            TextColumn("[dim]{task.fields[note]}[/dim]"),
        ]
        with Progress(*columns, console=out) as bar:
            handle = bar.add_task("dl", total=100, note="")

            def update(progress: importer.Progress) -> None:
                bar.update(
                    handle,
                    completed=progress.percent,
                    note=f"{human_bytes(progress.sent)} / {human_bytes(progress.total)}",
                )

            target = importer.download(template, on_progress=update)
        out.print(
            Padding(
                Text(f"{theme.OK} cached {target} · {human_bytes(target.stat().st_size)}",
                     style="ok"),
                (1, 0, 1, 2),
            )
        )

    @template_app.command("status")
    def template_status(ctx: typer.Context) -> None:
        """Which catalogued templates exist on the current environment."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        on_env = {r.get("name", ""): r for r in inventory.rows_for(session, "tpl")}

        payload = []
        for template in state.cfg.templates.values():
            row = on_env.get(template.name)
            payload.append(
                {
                    "name": template.name,
                    "synced": row is not None,
                    "path": row["path"] if row else None,
                    "cached": importer.cache_path(template).exists(),
                    "catalog_version": template.version,
                }
            )

        if state.as_json:
            render.print_json(payload)
            return

        out = render.console()
        out.print()
        grid = render.grid(padding=(0, 1))
        grid.add_column("NAME", width=20)
        grid.add_column("VERSION", width=9)
        grid.add_column(f"ON {session.env.name}", width=12)
        grid.add_column("CACHED", width=8)
        grid.add_column("PATH", width=40)
        for item in payload:
            grid.add_row(
                Text(item["name"], style="bold"),
                item["catalog_version"] or theme.DASH,
                Text(f"{theme.OK} yes", style="ok") if item["synced"]
                else Text(theme.DASH, style="muted"),
                "yes" if item["cached"] else theme.DASH,
                Text(item["path"] or "", style="muted"),
            )
        out.print(Padding(grid, (0, 0, 1, 2)))

    # ── deploy ───────────────────────────────────────────────────────────────
    @vm_app.command("deploy")
    def vm_deploy(
        ctx: typer.Context,
        template: str = typer.Option(..., "--template", help="Template name on the target."),
        name: str = typer.Option(None, "--name"),
        count: int = typer.Option(1, "--count"),
        name_pattern: str = typer.Option(None, "--name-pattern", help="e.g. 'web{n:02}'."),
        cluster: str = typer.Option(None, "--cluster"),
        pool: str = typer.Option(None, "--pool"),
        host: str = typer.Option(None, "--host"),
        datastore: str = typer.Option(None, "--datastore"),
        folder: str = typer.Option(None, "--folder"),
        network: list[str] = typer.Option(None, "--network", help="SRC=DST."),
        props: list[str] = typer.Option(None, "--props", help="k=v, repeatable."),
        power_on: bool = typer.Option(False, "--power-on"),
        wait_for_ip: bool = typer.Option(False, "--wait-for-ip"),
        strict_props: bool = typer.Option(
            False, "--strict-props", help="Refuse if any configurable property is empty."
        ),
        cloud_init: str = typer.Option(None, "--cloud-init", help="TBD — not implemented."),
        customize: str = typer.Option(None, "--customize", help="TBD — not implemented."),
    ) -> None:
        """Clone a VM from a synced template, with OVF properties pre-answered."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()

        # Reserved flag names, documented as TBD: claimed now so adding them later cannot
        # break an existing invocation.
        for flag, value in (("--cloud-init", cloud_init), ("--customize", customize)):
            if value:
                raise UsageError(
                    f"{flag} is not implemented yet",
                    detail="v1 sets guest identity through OVF properties only",
                )

        source = inventory.resolve_one(session, template, "tpl")
        names = _expand_names(name, count, name_pattern, session)
        catalog = state.cfg.templates.get(template)
        overrides = _parse_kv(props, "--props")

        # Property provenance: flag, then catalog, then whatever the template carries.
        vapp_values = _deploy_props(source, catalog, overrides)

        target_folder = (
            inventory.resolve_one(session, folder, "f")["obj"]
            if folder
            else source["obj"].parent
        )
        if pool:
            pool_obj = inventory.resolve_one(session, pool, "rp")["obj"]
        elif cluster:
            pool_obj = inventory.resolve_one(session, cluster, "cl")["obj"].resourcePool
        else:
            pool_obj = importer._one(session, "cl", None, "cluster")["obj"].resourcePool
        ds_obj = inventory.resolve_one(session, datastore, "ds")["obj"] if datastore else None
        host_obj = inventory.resolve_one(session, host, "h")["obj"] if host else None
        net_map = _parse_kv(network, "--network")

        out = render.console()
        if state.dry_run:
            out.print()
            out.print(Padding(Text(f"Deploy plan · from {template}", style="bold"), (0, 0, 1, 2)))
            for target in names:
                out.print(Padding(Text(target, style="ink"), (0, 0, 0, 4)))
            # Measured over the properties this plan carries: an OVF key is whatever the
            # appliance author called it, and one longer than the column ran into the
            # value beside it.
            key_col = render.pad_column(vapp_values, minimum=24)
            value_col = render.pad_column(
                ["••••••••" if "password" in key.lower() and value else (value or "(empty)")
                 for key, (value, _origin) in vapp_values.items()], minimum=22)
            for key, (value, origin) in vapp_values.items():
                # A dry run is printed to a terminal and pasted into tickets; a secret
                # must not appear here just because nothing was created.
                secret = "password" in key.lower()
                shown = "••••••••" if secret and value else (value or "(empty)")
                line = Text("    ")
                line.append(f"{key:<{key_col}}", style="muted")
                line.append(f"{shown:<{value_col}}", style="accent")
                line.append(origin, style="muted")
                out.print(line)
            out.print(
                Padding(Text(f"{len(names)} VM(s) · nothing was created", style="muted"),
                        (1, 0, 1, 2))
            )
            return

        # OVF has no "required" marker — only userConfigurable — so an empty value cannot
        # be judged fatal from the descriptor alone. An unset SSH key is fine; an unset
        # address usually is not. So: name them and continue, and let --strict-props refuse.
        empty = [k for k, (v, _) in vapp_values.items() if not v and _required(source, k)]
        if empty and strict_props:
            raise UsageError(
                "these OVF properties have no value",
                detail=", ".join(empty),
                hint="--props key=value, or template set to record a default",
            )
        if empty:
            out.print()
            out.print(
                Padding(
                    Text(f"{theme.WARN} empty and will be sent as \"\": " + ", ".join(empty),
                         style="warn"),
                    (0, 0, 0, 2),
                )
            )

        deployed, failed = [], []
        for target in names:
            out.print()
            head = Text("  ")
            head.append(target, style="bold")
            head.append(f" ← template {template}", style="muted")
            out.print(head)
            try:
                vm = _deploy_one(
                    session, source["obj"], target, target_folder, pool_obj, ds_obj, host_obj,
                    vapp_values, net_map, power_on=power_on,
                )
                note = ""
                if power_on and wait_for_ip:
                    address = ops.wait_for_ip(vm)
                    note = address or "no address reported"
                render.step(out, "clone", target, "CloneVM_Task")
                if power_on:
                    render.step(out, "power", "poweredOn", note)
                deployed.append(target)
            except (TaskFailed, UsageError) as exc:
                failed.append((target, exc))
                render.print_error(exc)

        out.print(
            Padding(
                Text(
                    f"{len(deployed)} deployed"
                    + (f" · {len(failed)} failed" if failed else ""),
                    style="muted",
                ),
                (1, 0, 1, 2),
            )
        )
        if failed and deployed:
            from ..errors import Partial

            raise Partial(f"{len(failed)} of {len(names)} failed")
        if failed:
            raise failed[0][1]

    # ── import, the direct counterpart of `vm export` ────────────────────────
    @vm_app.command("import-spec")
    def vm_import_spec(
        ctx: typer.Context,
        source: str = typer.Argument(..., help="OVA/OVF path or http(s):// URL."),
    ) -> None:
        """Print an import spec for an OVA — the placement and properties `vm import` fills.

        The shape govc's `import.spec` prints: a JSON skeleton of everything an import
        decides — the entity name, the disk provisioning, the network each declared one
        maps to, and every configurable OVF property with its default. Read the OVA,
        redirect this to a file, edit the values, and feed it back with
        `vm import <ova> --spec file.json`. No vCenter is touched: it reads the OVA and
        prints, so it works against a URL with nothing registered.
        """
        from .. import ovf

        # No vCenter and no config: import-spec reads the OVA and prints. `ctx` is kept in
        # the signature because every command in this app takes it.
        del ctx
        with render.working(f"reading the OVF descriptor from {source.split('/')[-1]}"):
            desc = ovf.fetch(source)

        spec = {
            "Name": desc.name or None,
            "DiskProvisioning": "thin",
            "NetworkMapping": [{"Name": n, "Network": ""} for n in desc.networks],
            "PropertyMapping": [
                {"Key": p.key, "Value": (p.value or p.ova_default or "")}
                for p in desc.configurable
            ],
        }
        # Always JSON: this is a machine artefact meant to be saved, edited and fed back,
        # so it ignores the global text/JSON switch and prints the object either way.
        render.print_json(spec)

    @vm_app.command("import")
    def vm_import(
        ctx: typer.Context,
        source: str = typer.Argument(..., help="OVA/OVF path or http(s):// URL."),
        name: str = typer.Option(None, "--name", help="Entity name (default: the OVA's)."),
        spec: typer.FileText = typer.Option(
            None, "--spec", help="An import spec from `vm import-spec`, edited."),
        cluster: str = typer.Option(None, "--cluster"),
        pool: str = typer.Option(None, "--pool"),
        host: str = typer.Option(None, "--host"),
        datastore: str = typer.Option(None, "--datastore"),
        folder: str = typer.Option(None, "--folder"),
        network: list[str] = typer.Option(None, "--network", help="SRC=DST."),
        props: list[str] = typer.Option(None, "--props", help="k=v, repeatable."),
        disk_mode: str = typer.Option("thin", "--disk-mode",
                                      help="thin, thick or eagerZeroedThick."),
        as_template: bool = typer.Option(
            False, "--as-template", help="Mark the result as a template, like a sync."),
        power_on: bool = typer.Option(False, "--power-on"),
    ) -> None:
        """Import an OVA/OVF into this vCenter — the direct counterpart of `vm export`.

        Where `template sync` imports a *catalogued* OVA and marks it a template, this
        takes a path or URL directly and leaves the result a VM. Placement is auto-chosen
        when there is exactly one candidate; a spec from `vm import-spec` (edited, fed with
        `--spec`) answers the networks and properties, and `--network`/`--props` on the
        command line win over it.
        """
        from .. import ovf
        from . import state_of

        state = state_of(ctx)
        session = state.session()

        if disk_mode not in ("thin", "thick", "eagerZeroedThick"):
            raise UsageError(f"unknown disk mode: {disk_mode}",
                             hint="one of: thin, thick, eagerZeroedThick")

        net_map = _parse_kv(network, "--network")
        overrides = _parse_kv(props, "--props")
        # A spec fills what the flags do not; the flags win over it. Read first so a bad
        # file fails before the descriptor is fetched.
        if spec is not None:
            import json

            loaded = json.load(spec)
            name = name or loaded.get("Name") or None
            disk_mode = disk_mode if disk_mode != "thin" else loaded.get(
                "DiskProvisioning", "thin")
            for pair in loaded.get("NetworkMapping", []):
                net_map.setdefault(pair.get("Name", ""), pair.get("Network", ""))
            for pair in loaded.get("PropertyMapping", []):
                overrides.setdefault(pair.get("Key", ""), pair.get("Value", ""))
            # An unfilled network in the spec is not a mapping — drop the blanks so the
            # planner's own auto-selection still runs for them.
            net_map = {k: v for k, v in net_map.items() if v}

        with render.working(f"reading the OVF descriptor from {source.split('/')[-1]}"):
            desc = ovf.fetch(source)
        template = config.Template(name=name or desc.name or "imported",
                                   url=_import_source_url(source))
        ovf.merge_into(template, desc)

        folder_path = folder or config.template_folder_for(
            state.cfg, session.env, session.datacenter_name())
        plan = importer.build_plan(
            session, template, cluster=cluster, pool=pool, host=host, datastore=datastore,
            folder_path=folder_path, network_map=net_map or None,
            props=_resolve_props(template, overrides) if overrides else None,
            disk_mode=disk_mode, entity_name=name or None,
        )

        if state.dry_run:
            if state.as_json:
                render.print_json({
                    "dry_run": True, "action": "import",
                    "name": plan.entity_name, "source": source,
                    "datastore": plan.datastore.name, "folder": plan.folder_path,
                    "disk_mode": plan.disk_mode,
                    "networks": {d: n.name for d, n in plan.network_map.items()},
                })
                return
            _print_plan(plan, title=f"import {template.name} → {session.env.name}")
            render.console().print(
                Padding(Text("nothing was written", style="muted"), (1, 0, 1, 2)))
            return

        _print_plan(plan, title=f"import {template.name} → {session.env.name}")

        entity = _transfer(plan, session, mark=as_template)
        out = render.console()
        render.step(out, "imported", plan.entity_name,
                    "template" if as_template else "vm")
        if power_on and not as_template:
            ops.power_on(entity)
            render.step(out, "power", "poweredOn", "")
        out.print(Padding(Text(f"{theme.OK} {plan.entity_name} is on {session.env.name}",
                               style="ok"), (1, 0, 1, 2)))


def _warn_replace(plan: importer.Plan, *, yes: bool) -> None:
    out = render.console()
    out.print()
    out.print(Padding(Text(f"{theme.WARN} DESTRUCTIVE", style="crit"), (0, 0, 1, 2)))
    line = Text("    delete   ")
    line.append(f"template {plan.entity_name}", style="bold")
    line.append(f"   {plan.replaces['path']}", style="muted")
    out.print(line)
    out.print(
        Padding(
            Text("the old template is renamed first and destroyed only after the new import "
                 "succeeds", style="muted"),
            (1, 0, 1, 4),
        )
    )
    if not yes and not typer.confirm(f"  Replace {plan.entity_name}?", default=False):
        raise Aborted("cancelled by the operator")


def _expand_names(name: str | None, count: int, pattern: str | None, session) -> list[str]:
    """Build the VM name list, skipping names already taken.

    ``{n}`` supports a format spec, so ``web{n:02}`` gives web01, web02.
    """
    if count > 1 or pattern:
        if not pattern:
            raise UsageError("--count needs --name-pattern", hint="--name-pattern 'web{n:02}'")
        existing = {r.get("name") for r in inventory.rows_for(session, "vm")}
        existing |= {r.get("name") for r in inventory.rows_for(session, "tpl")}
        out: list[str] = []
        index = 1
        # Skip occupied names rather than failing or overwriting: the operator asked for
        # N new VMs, not for N specific numbers.
        while len(out) < count and index < count + 200:
            candidate = pattern.replace("{n}", str(index))
            candidate = re.sub(
                r"\{n:(\d+)d?\}",
                lambda m, i=index: str(i).zfill(int(m.group(1))),
                candidate,
            )
            if candidate not in existing and candidate not in out:
                out.append(candidate)
            index += 1
        if len(out) < count:
            raise UsageError(f"could not find {count} free names for {pattern}")
        return out

    if not name:
        raise UsageError("give --name, or --count with --name-pattern")
    return [name]


def _deploy_props(source: dict, catalog, overrides: dict[str, str]) -> dict[str, tuple[str, str]]:
    """Merge property values: flag beats catalog beats what the template already carries."""
    from .. import ovf
    from ..config import OvfProperty

    present = ops.vapp_properties(source["obj"])
    # The declared type comes off the template, not out of the descriptor: a value's
    # *spelling* depends on it. `guestinfo.zboxtui=false` is what an operator types and
    # what the OVA itself carries, and vCenter refuses the clone with "Invalid value
    # 'false'" — the import path has spelled booleans through `as_vsphere` since that was
    # found, and this path had the same bug one command along.
    types = ops.vapp_property_types(source["obj"])
    keys = [OvfProperty(key=k, type=types.get(k, "string")) for k, _, _ in present]
    by_key = {prop.key: prop for prop in keys}
    resolved = {ovf.resolve_key(keys, k): v for k, v in overrides.items()} if keys else {}

    catalog_values = {}
    if catalog is not None:
        catalog_values = {p.key: p.value for p in catalog.properties if p.value is not None}

    def spelled(key: str, value: str | None) -> str:
        prop = by_key.get(key) or OvfProperty(key=key, type=types.get(key, "string"))
        return prop.as_vsphere(value)

    out: dict[str, tuple[str, str]] = {}
    for key, current, _label in present:
        if key in resolved:
            out[key] = (spelled(key, resolved[key]), "--props")
        elif key in catalog_values:
            out[key] = (spelled(key, catalog_values[key]), "catalog")
        else:
            # What the template already carries is already in vCenter's own spelling —
            # passing it back through would be harmless, and reading it as "the operator
            # said this" would not be.
            out[key] = (current or "", "template")
    return out


def _required(source: dict, key: str) -> bool:
    """A property with no value is only fatal if the OVA marked it user-configurable."""
    config_info = source["obj"].config.vAppConfig
    if config_info is None:
        return False
    for prop in config_info.property or []:
        if prop.id == key:
            return bool(prop.userConfigurable)
    return False


def _deploy_one(session, source, name, folder, pool, datastore, host, values, net_map,
                *, power_on: bool):
    from pyVmomi import vim

    location = vim.vm.RelocateSpec(pool=pool)
    if datastore is not None:
        location.datastore = datastore
    if host is not None:
        location.host = host

    spec = vim.vm.CloneSpec(location=location, powerOn=False, template=False)

    # vApp values are set as part of the clone so the guest sees them on first boot.
    if values:
        by_id = {
            p.id: p for p in (source.config.vAppConfig.property or [])
        } if source.config.vAppConfig else {}
        property_specs = [
            vim.vApp.PropertySpec(
                operation=vim.option.ArrayUpdateSpec.Operation.edit,
                info=vim.vApp.PropertyInfo(key=by_id[key].key, id=key, value=value),
            )
            for key, (value, _source) in values.items()
            if key in by_id
        ]
        if property_specs:
            spec.config = vim.vm.ConfigSpec(
                vAppConfig=vim.vApp.VmConfigSpec(property=property_specs)
            )

    vm = ops.task(source.CloneVM_Task(folder=folder, name=name, spec=spec))

    if net_map:
        for nic_device in ops.nics(vm):
            current = ops.network_name(session, nic_device)
            wanted = net_map.get(current)
            if wanted:
                target = inventory.resolve_one(session, wanted, "pg")
                ops.set_network(session, vm, ops.nic_label(nic_device), target["obj"], connect=True)

    if power_on:
        ops.power_on(vm)
    return vm
