"""`protected` — the objects the operator declares off-limits, and the audit of the guard.

A top-level group because the object is no longer only a VM: `add`/`rm` take any type the
inventory resolves, and `list` shows both what the tool *recognises* (its own vCenter, the
management appliances) and what *you* declared. See `design/protected.md`.
"""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import config, inventory, objects, ops, render, theme
from ..errors import UsageError

app = typer.Typer(no_args_is_help=True)

# Inventory tags to the type names the guard's `IMPACTING` registry uses.
_TYPE_OF_TAG = {"vm": "vm", "h": "host", "ds": "ds", "pg": "pg", "va": "vapp",
                "f": "folder", "tpl": "template", "cl": "cluster", "rp": "rp"}


def _uuid(session) -> str:
    return getattr(getattr(session.content, "about", None), "instanceUuid", "") or ""


def _type_of(row: dict) -> str:
    return _TYPE_OF_TAG.get(row.get("tag", ""), row.get("tag", "") or "object")


def _refused_verbs(entry: config.ProtectedEntry) -> list[str]:
    """What an entry blocks, for the audit and the add panel: its own verbs, or every
    impacting verb for its type when it is a block-all."""
    if entry.read_only:
        return ["every mutation (read-only)"]
    return list(entry.verbs) or list(ops.IMPACTING.get(entry.type, ())) or ["every change"]


def _parse_verbs(spec: str | None, ptype: str) -> list[str]:
    if not spec:
        return []
    known = ops.IMPACTING.get(ptype, ())
    wanted = [v.strip() for v in spec.split(",") if v.strip()]
    unknown = [v for v in wanted if v not in known]
    if unknown:
        raise UsageError(
            f"{ptype} has no verb {', '.join(unknown)}",
            detail=f"impacting verbs for a {ptype}: {', '.join(known) or '(none yet)'}",
            hint="name the verbs you would type, comma-separated",
        )
    return wanted


def _reload(session, cfg: config.Config) -> None:
    """Push the current vCenter's list into the live guard, so a mutation this process makes
    is enforced immediately — which matters in the long-running TUI."""
    entries = cfg.protected.get(_uuid(session), [])
    ops.set_declared({entry.moref: entry for entry in entries})


@app.command("add")
def protected_add(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Name, path, moref or glob — any object type."),
    verbs: str = typer.Option(None, "--verbs", help='Block only these, e.g. "off, rm". '
                              "Default: every impacting verb for the type."),
    read_only: bool = typer.Option(False, "--read-only", help="Block every mutation, "
                                   "including on/mount/snapshot create."),
    note: str = typer.Option("", "--note", help="Why, for the audit."),
) -> None:
    """Declare an object off-limits: the guard refuses every impacting verb on it until
    `protected rm` lifts it. See `design/protected.md`."""
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    session = state.session()
    rows = inventory.resolve(session, ref, many=True)
    added: list[tuple] = []

    for row in rows:
        reason = ops.protection_of(row)
        if reason and reason != "declared":
            where = "the vCenter this session connects through" \
                if reason == "this session's vCenter" else reason
            if len(rows) == 1:
                raise UsageError(
                    f"{row['name']} is already protected — {where}",
                    detail="it is recognised automatically; there is nothing to add",
                )
            continue
        entry = config.ProtectedEntry(
            moref=row["moref"], type=_type_of(row), name=row["name"] or row["moref"],
            verbs=_parse_verbs(verbs, _type_of(row)), read_only=read_only, note=note)
        cfg = config.load()
        lst = cfg.protected.setdefault(_uuid(session), [])
        lst[:] = [e for e in lst if e.moref != entry.moref] + [entry]
        cfg.vcenter_labels[_uuid(session)] = session.env.name
        config.save(cfg)
        _reload(session, cfg)
        added.append((session, entry))

    if not added:
        raise UsageError(f"nothing to protect matched {ref!r}")

    if state.as_json:
        render.print_json([_entry_json(s, e) for s, e in added])
        return

    out.print()
    for session, entry in added:
        body = [
            _kv("Refuses", " · ".join(_refused_verbs(entry))),
            Text(),
            _kv("Lift it", f"zcli-vsphere protected rm {entry.name}", accent=True),
        ]
        out.print(render.shield_panel(entry.name, moref=entry.moref, env=session.env.name,
                                      body=body))
    out.print()


@app.command("rm")
def protected_rm(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Name, path, moref or glob."),
) -> None:
    """Lift protection — remove an object from the declared list. Never touches a recognised
    protection (the vCenter, an appliance): those are not yours to lift."""
    from . import state_of

    state = state_of(ctx)
    out = render.console()
    session = state.session()
    uuid = _uuid(session)
    cfg = config.load()
    lst = cfg.protected.get(uuid, [])
    try:
        morefs = {row["moref"] for row in inventory.resolve(session, ref, many=True)}
    except Exception:  # noqa: BLE001 - a gone object is still removable by its moref or name
        morefs = {ref}
    keep = [e for e in lst if e.moref not in morefs and e.name != ref and e.moref != ref]
    removed = [e for e in lst if e not in keep]

    if not removed:
        raise UsageError(f"nothing on the declared list matched {ref!r}",
                         hint="zcli-vsphere protected list")
    cfg.protected[uuid] = keep
    config.save(cfg)
    _reload(session, cfg)
    out.print()
    for entry in removed:
        out.print(Text(f"  {theme.OK} unprotected  {entry.name}", style="ok")
                  .append(f"   ·   {session.env.name}", style=theme.ENV))
    out.print()


@app.command("list")
def protected_list(
    ctx: typer.Context,
    type_filter: str = typer.Option(None, "--type", help="vm|host|ds|pg|…"),
    everywhere: bool = typer.Option(False, "--all-envs"),
) -> None:
    """The audit: what the tool will not touch, and why — recognised and declared alike."""
    from . import state_of
    from .across import across, report_unreachable

    state = state_of(ctx)
    out = render.console()
    names = state.env_names(everywhere)

    def gather(session):
        uuid = _uuid(session)
        vm_rows = inventory.rows_for(session, "vm")
        items = ops.protected_in(session, vm_rows)          # recognised VMs + declared VMs
        seen = {it["moref"] for it in items}
        for entry in config.load().protected.get(uuid, []):  # declared of every other type
            if entry.moref not in seen:
                items.append({"name": entry.name, "moref": entry.moref, "type": entry.type,
                              "reason": "declared", "source": "declared",
                              "verbs": list(entry.verbs), "note": entry.note})
        return items, len(vm_rows)

    rows, scanned, unreachable = across(state, names, gather)
    report_unreachable(unreachable)
    if type_filter:
        rows = [r for r in rows if (r.get("type") or "vm") == type_filter]

    if state.as_json:
        render.print_json(rows)
        return

    out.print()
    if not rows:
        out.print(Padding(Text("nothing protected here beyond the vCenter this session "
                               "connects through, which is protected wherever it appears.",
                               style="muted"), (0, 0, 1, 2)))
        return

    multi = len(names) > 1
    name_col = render.pad_column((r["name"] or "?" for r in rows), minimum=28)
    env_col = render.pad_column((r.get("_env", "") for r in rows), minimum=12)
    for r in rows:
        declared = r.get("source") == "declared"
        line = Text("  ")
        if multi:
            line.append(f"{r.get('_env', ''):<{env_col}}", style=theme.ENV)
        line.append(f"{'you ' if declared else 'auto'}  ",
                    style=theme.SHIELD if declared else "muted")
        line.append_text(objects.marker(_tag_of(r)))
        line.append(f"{(r['name'] or '?'):<{name_col}}", style="ink")
        why = (r.get("note") or "declared") if declared else \
            (r.get("product") or "this session's vCenter")
        line.append(why, style=theme.SHIELD if declared else theme.AMBER)
        out.print(line)
    out.print(Padding(Text(f"  {len(rows)} protected · {scanned} VM(s) scanned"
                           + (f" · {len(names)} environments" if multi else ""),
                           style="muted"), (1, 0, 1, 0)))


def _tag_of(row: dict) -> str:
    for tag, ptype in _TYPE_OF_TAG.items():
        if ptype == (row.get("type") or "vm"):
            return tag
    return "vm"


def _kv(label: str, value: str, *, accent: bool = False) -> Text:
    line = Text(f"{label:<9}", style="muted")
    line.append(value, style="head" if accent else "ink")
    return line


def _entry_json(session, entry: config.ProtectedEntry) -> dict:
    return {"env": session.env.name, "vcenter_instance_uuid": _uuid(session),
            "moref": entry.moref, "type": entry.type, "name": entry.name,
            "verbs": _refused_verbs(entry), "read_only": entry.read_only,
            "note": entry.note, "added": entry.added.isoformat()}
