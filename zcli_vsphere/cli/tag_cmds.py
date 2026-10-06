"""``tag`` and ``vm tag`` — the one part of the tool that is not SOAP."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, render, rest, theme
from ..errors import UsageError


def tags_sorted(found: dict) -> list:
    """Tags in the order the table draws them: by category, then by name."""
    return sorted(found.values(), key=lambda tag: (tag.category_name, tag.name))


def register(app: typer.Typer, vm_app: typer.Typer) -> None:
    tag_app = typer.Typer(no_args_is_help=True)
    from .examples import help_for

    app.add_typer(tag_app, name="tag",
                  help=help_for("tag", "vSphere tags (via the REST API)."))

    @tag_app.command("list")
    def tag_list(
        ctx: typer.Context,
        everywhere: bool = typer.Option(False, "--all-envs",
                                        help="Every registered environment. Accepted "
                                             "before the command too."),
    ) -> None:
        """Categories, their tags, and how many objects carry each.

        Tags are per-vCenter — a category defined on one is not the same object as one
        with the same name on another — so `--all-envs` and `-e "a, b"` list each
        environment's own, with the environment named. They used to be accepted and
        ignored, which showed the default vCenter's tags under a flag asking for four.
        """
        from . import state_of
        from .across import across, report_unreachable

        state = state_of(ctx)
        names = state.env_names(everywhere)
        several = len(names) > 1

        def gather(session):
            client = rest.client_for(session)
            found = client.tags()
            categories = client.categories()
            counts: dict[str, int] = {}
            for ids in client.attached_map([]).values():
                for tag_id in ids:
                    counts[tag_id] = counts.get(tag_id, 0) + 1
            rows = [
                {
                    "category": tag.category_name,
                    "name": tag.name,
                    "label": tag.label,
                    "id": tag.id,
                    "cardinality": (categories[tag.category_id].cardinality.lower()
                                    if tag.category_id in categories else None),
                    "objects": counts.get(tag.id, 0),
                    "description": tag.description,
                    "_category_id": tag.category_id,
                }
                for tag in tags_sorted(found)
            ]
            return rows, len(rows)

        rows, _total, unreachable = across(state, names, gather)
        report_unreachable(unreachable)

        if state.as_json:
            render.print_json([{key: value for key, value in row.items()
                                if not key.startswith("_")} | (
                                    {"env": row["_env"]} if "_env" in row else {})
                               for row in rows])
            return

        out = render.console()
        out.print()
        if not rows:
            where = "these vCenters" if several else "this vCenter"
            out.print(Padding(Text(f"no tags on {where}", style="muted"), (0, 0, 1, 2)))
            return

        grid = render.grid(padding=(0, 1))
        if several:
            grid.add_column("ENV", width=11)
        grid.add_column("CATEGORY", width=16)
        grid.add_column("CARDINALITY", width=12)
        grid.add_column("TAG", width=20)
        grid.add_column("OBJECTS", width=8, justify="right")
        grid.add_column("DESCRIPTION", width=30)

        seen: set[tuple[str, str]] = set()
        for row in rows:
            where = row.get("_env", "")
            key = (where, row["_category_id"])
            first = key not in seen
            seen.add(key)
            cells = [
                Text(row["category"] if first else "", style="info"),
                (row["cardinality"] or "") if first else "",
                Text(row["name"], style="ink"),
                str(row["objects"]),
                # Whole: `render.grid` widths are floors, so the column grows to hold a
                # description and gives way first when the terminal cannot. Cutting it
                # here defeated that — the column was padded to exactly what it cut at.
                Text(row["description"] or "", style="muted"),
            ]
            if several:
                cells.insert(0, Text(where, style=theme.ENV))
            grid.add_row(*cells)
        out.print(Padding(grid, (0, 0, 0, 2)))
        categories_seen = len({(row.get("_env", ""), row["_category_id"]) for row in rows})
        summary = (f"{categories_seen} categor{'y' if categories_seen == 1 else 'ies'} · "
                   f"{len(rows)} tag{'' if len(rows) == 1 else 's'}")
        if several:
            summary += f" · {len(names)} environments: {', '.join(names)}"
        out.print(Padding(Text(summary, style="muted"), (1, 0, 1, 2)))

    @tag_app.command("vms")
    def tag_vms(ctx: typer.Context, label: str) -> None:
        """Which VMs carry a tag."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        client = rest.client_for(session)
        tag = client.find_tag(label)
        morefs = set(client.objects_for(tag))

        rows = [r for r in inventory.rows_for(session, "vm") if r["moref"] in morefs]
        if state.as_json:
            render.print_json(
                [{"name": r.get("name"), "moref": r["moref"], "path": r["path"]} for r in rows]
            )
            return

        out = render.console()
        out.print()
        width = render.pad_column([row.get("name", "") for row in rows], minimum=28)
        for row in rows:
            out.print(Padding(Text(f"{row.get('name', ''):<{width}}", style="ink")
                              + Text(row["path"], style="muted"), (0, 0, 0, 2)))
        out.print(
            Padding(Text(f"{len(rows)} VM(s) tagged {tag.label}", style="muted"), (1, 0, 1, 2))
        )

    # ── per-VM tag operations ────────────────────────────────────────────────
    vm_tag_app = typer.Typer(no_args_is_help=True)
    vm_app.add_typer(vm_tag_app, name="tag", help="Tags on a VM.")

    @vm_tag_app.command("list")
    def vm_tag_list(ctx: typer.Context, ref: str) -> None:
        """Tags on one VM."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")
        client = rest.client_for(session)
        tags = client.tags_for(row["moref"])

        if state.as_json:
            render.print_json(
                [{"label": t.label, "category": t.category_name, "name": t.name, "id": t.id}
                 for t in tags]
            )
            return

        out = render.console()
        out.print()
        if not tags:
            out.print(Padding(Text(f"{row['name']} has no tags", style="muted"), (0, 0, 1, 2)))
            return
        line = Text("  ")
        for tag in sorted(tags, key=lambda t: t.label):
            line.append(tag.category_name, style="info")
            line.append(f" {tag.name}   ", style="ink")
        out.print(line)
        out.print(
            Padding(
                Text(f"{len(tags)} tag(s) in {len({t.category_id for t in tags})} categories",
                     style="muted"),
                (1, 0, 1, 2),
            )
        )

    @vm_tag_app.command("add")
    def vm_tag_add(ctx: typer.Context, ref: str, labels: list[str] = typer.Argument(...)) -> None:
        """Attach tags. A single-cardinality category replaces its current tag."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")
        client = rest.client_for(session)

        out = render.console()
        out.print()
        width = render.pad_column(labels, minimum=26)
        for label in labels:
            tag = client.find_tag(label)
            result = client.attach(tag, row["moref"])
            line = Text("   ")
            line.append(theme.OK, style="ok")
            line.append(f" {tag.label:<{width}}", style="ink")
            # Saying so matters: otherwise the previous tag looks like it vanished.
            line.append(result if result != "attached" else "attached", style="muted")
            out.print(line)
        out.print()

    @vm_tag_app.command("rm")
    def vm_tag_rm(ctx: typer.Context, ref: str, labels: list[str] = typer.Argument(...)) -> None:
        """Detach tags."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = inventory.resolve_one(session, ref, "vm")
        client = rest.client_for(session)

        out = render.console()
        out.print()
        width = render.pad_column(labels, minimum=26)
        for label in labels:
            tag = client.find_tag(label)
            client.detach(tag, row["moref"])
            line = Text("   ")
            line.append(theme.OK, style="ok")
            line.append(f" {tag.label:<{width}}", style="ink")
            line.append("detached", style="muted")
            out.print(line)
        out.print()

    @tag_app.command("add")
    def tag_add(
        ctx: typer.Context,
        label: str = typer.Argument(..., help="category:tag"),
        cardinality: str = typer.Option("SINGLE", "--cardinality"),
        description: str = typer.Option("", "--description"),
    ) -> None:
        """Create a tag, and its category if needed."""
        from . import state_of

        state = state_of(ctx)
        client = rest.client_for(state.session())
        category_name, _, tag_name = label.partition(":")
        if not tag_name:
            raise UsageError("give category:tag", hint="zcli-vsphere tag create env:prod")

        existing = {c.name: c for c in client.categories().values()}
        if category_name in existing:
            category_id = existing[category_name].id
            made_category = False
        else:
            category_id = client.create_category(category_name, cardinality=cardinality.upper())
            made_category = True

        client.create_tag(tag_name, category_id, description)
        out = render.console()
        out.print()
        if made_category:
            out.print(Padding(Text(f"{theme.OK} created category {category_name}", style="ok"),
                              (0, 0, 0, 2)))
        out.print(Padding(Text(f"{theme.OK} created tag {label}", style="ok"), (0, 0, 1, 2)))

    @tag_app.command("rm")
    def tag_rm(ctx: typer.Context, label: str) -> None:
        """Delete a tag. The category is left alone."""
        from . import state_of

        state = state_of(ctx)
        client = rest.client_for(state.session())
        tag = client.find_tag(label)
        if not state.yes and not typer.confirm(f"  Delete tag {tag.label}?", default=False):
            raise typer.Exit(6)
        client.delete_tag(tag.id)
        render.console().print(
            Padding(Text(f"{theme.OK} deleted {tag.label}", style="ok"), (1, 0, 1, 2))
        )
