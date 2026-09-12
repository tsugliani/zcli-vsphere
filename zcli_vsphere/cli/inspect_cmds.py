"""`inspect` — the escape hatch from every curated view."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, render, theme


def inspect_cmd(
    ctx: typer.Context,
    ref: str = typer.Argument(..., help="Name, inventory path or moref."),
    type_: str = typer.Option(None, "--type", help="Type tag, when a name is ambiguous."),
    path: str = typer.Option(
        None, "--path",
        help="Descend into one property: --path config.hardware, or config.hardware.device.0."),
    methods: bool = typer.Option(False, "--methods", help="List the operations instead."),
    schema: bool = typer.Option(
        False, "--schema", help="The type only: no vCenter is contacted for values."),
) -> None:
    """What a managed object really is: its VMODL type, properties and methods.

    Every other view here is curated — the fields worth reading, named the way an operator
    says them. This is the raw object, for the case those cannot serve: what a property is
    actually called, what type it holds, which privilege it needs, and what vCenter has in
    it right now.

    Values come back in one batched read, and a property vCenter refuses is shown as
    refused rather than left blank — the difference between "unset" and "you may not read
    this" is most of the reason to look.
    """
    from .. import inspection
    from . import state_of

    state = state_of(ctx)
    session = state.session()
    row = inventory.resolve_one(session, ref, type_)
    obj = inspection.object_of(session, row)
    if obj is None:
        from ..errors import UsageError

        # Two types have no managed object *by nature* rather than by accident — the
        # vCenter itself and a standard vSwitch, whose rows this tool builds — so the
        # refusal says which it is and where the same information does live. It read as a
        # defect otherwise.
        synthetic = {
            "vss": ("a standard vSwitch is a stanza in one host's network config, not an "
                    "object vCenter holds",
                    f"zcli-vsphere network vss info {row.get('path', ref)}"),
            "vc": ("the vCenter itself has no managed object — everything about it comes "
                   "from the session", "zcli-vsphere env info"),
        }
        detail, hint = synthetic.get(row.get("tag", ""), ("", ""))
        raise UsageError(f"{row.get('name', ref)} has no managed object to inspect",
                         detail=detail, hint=hint)
    info = inspection.describe(obj)

    if methods:
        _inspect_methods(state, row, info)
        return

    values, refused = ({}, {})
    if not schema:
        with render.working(f"reading {len(info.props)} properties", quiet=state.as_json):
            values, refused = inspection.read(session, obj, [p.name for p in info.props])

    if path:
        _inspect_path(state, row, values, refused, path)
        return

    nodes = [
        inspection.Node(label=prop.name, type_name=prop.type_name,
                        value=values.get(prop.name), refused=refused.get(prop.name))
        for prop in info.props
    ]
    if state.as_json:
        render.print_json({
            "object": {"name": row.get("name"), "moref": row["moref"], "path": row["path"]},
            "type": _type_json(info),
            "properties": [
                {"name": prop.name, "type": prop.type_name, "optional": prop.optional,
                 "privilege": prop.privilege, "set": node.value is not None,
                 "refused": node.refused, "value": node.preview(width=0)}
                for prop, node in zip(info.props, nodes, strict=True)
            ],
        })
        return

    _inspect_header(row, info)
    _inspect_nodes(nodes, [p.optional for p in info.props])
    render.console().print(Padding(Text(
        f"{len(info.props)} properties · {len(info.methods)} methods · "
        f"--path NAME to descend · --methods for the operations", style="muted"), (1, 0, 1, 2)))


def _type_json(info) -> dict:
    return {"name": info.name, "wsdl": info.wsdl, "version": info.version,
            "inherits": info.bases}


def _inspect_header(row: dict, info) -> None:
    out = render.console()
    out.print()
    subtitle = Text(info.name, style="ink")
    subtitle.append(f"  {row['moref']}", style=theme.MOREF)
    if info.bases:
        subtitle.append("   ← " + " ← ".join(info.bases), style="muted")
    out.print(Padding(render.panel(row.get("name", "?"), subtitle), (0, 0, 0, 2)))


def _inspect_nodes(nodes, optional: list[bool] | None = None) -> None:
    """One line per field: what it is called and could hold, then what is in it.

    Two columns rather than three. The declared type rides with the name it belongs to —
    `rootFolder(Folder)` — because a column of its own is a column's worth of space taken
    from the values, which are the part being read. A trailing `?` marks an optional
    property, so an empty one can be told from a missing one.
    """
    out = render.console()
    heads = [f"{n.label}({n.type_name}{'?' if optional and optional[i] else ''})"
             for i, n in enumerate(nodes)]
    # Capped: one fully-qualified VMODL type name should not push every value on the
    # page off to the right. A longer head keeps its name and takes its value with it.
    width = min(52, max([len(h) for h in heads] + [8]))
    # The value fills what the terminal leaves after the head column and the four cells
    # ahead of it, less a little for a trailing container mark, cut only at that edge — a
    # wider terminal shows more of a long value.
    value_cap = max(24, out.width - width - 8)
    out.print()
    for node, name in zip(nodes, heads, strict=True):
        line = Text("  ")
        # A field that is set reads as ink, an unset optional as muted: the shape of the
        # object is visible down the left edge without reading a single value.
        style = "crit" if node.refused else ("ink" if node.value is not None else "muted")
        line.append(node.label, style=style)
        line.append(name[len(node.label):], style="muted")
        line.append(" " * max(2, width - len(name) + 2))
        line.append(node.preview(value_cap), style="warn" if node.refused else "info")
        if node.container:
            line.append("  ›", style="muted")
        out.print(line)


def _inspect_path(state, row, values, refused, path: str) -> None:
    """Descend into one property. Free: the batched read already brought the subtree back."""
    from .. import inspection
    from ..errors import UsageError

    head = path.split(".")[0]
    if head not in values:
        why = refused.get(head)
        raise UsageError(
            f"{head} is {'refused: ' + why if why else 'not set on this object'}",
            hint=f"zcli-vsphere inspect {row.get('name', row['moref'])}",
        )
    value, problem = inspection.walk(values[head], path.split(".", 1)[1] if "." in path else "")
    if problem:
        raise UsageError(f"{path}: {problem}",
                         hint=f"zcli-vsphere inspect {row.get('name', row['moref'])}")

    nodes = inspection.children(value)
    if state.as_json:
        render.print_json({
            "object": {"name": row.get("name"), "moref": row["moref"]},
            "path": path,
            "type": inspection.type_name(type(value)),
            "value": inspection.preview(value, width=0),
            "fields": [{"name": n.label, "type": n.type_name, "value": n.preview(width=0)}
                       for n in nodes],
        })
        return

    out = render.console()
    out.print()
    title = Text(f"  {row.get('name', '?')}", style="bold")
    title.append(f" · {path}", style="info")
    title.append(f"   {inspection.type_name(type(value))}", style="muted")
    out.print(title)
    if not nodes:
        out.print(Padding(Text(inspection.preview(value, max(24, out.width - 4)),
                               style="ink"), (1, 0, 1, 2)))
        return
    _inspect_nodes(nodes)
    out.print(Padding(Text(f"{len(nodes)} fields set · --path {path}.NAME to go deeper",
                           style="muted"), (1, 0, 1, 2)))


def _inspect_methods(state, row, info) -> None:
    """The operations, with the signature vCenter checks and the privilege it wants."""
    if state.as_json:
        render.print_json({
            "object": {"name": row.get("name"), "moref": row["moref"]},
            "type": _type_json(info),
            "methods": [
                {"name": m.name, "signature": m.signature(), "result": m.result,
                 "privilege": m.privilege,
                 "params": [{"name": p.name, "type": p.type_name, "optional": p.optional}
                            for p in m.params]}
                for m in info.methods
            ],
        })
        return

    _inspect_header(row, info)
    out = render.console()
    out.print()
    for method in info.methods:
        line = Text("  ")
        line.append(method.signature(), style="ink")
        if method.privilege:
            line.append(f"   needs {method.privilege}", style="muted")
        out.print(line)
    out.print(Padding(Text(f"{len(info.methods)} methods", style="muted"), (1, 0, 1, 2)))
