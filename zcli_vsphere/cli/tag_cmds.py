"""``tag`` and ``vm tag`` — the one part of the tool that is not SOAP."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.table import Table
from rich.text import Text

from .. import inventory, render, rest, theme
from ..errors import UsageError


def register(app: typer.Typer, vm_app: typer.Typer) -> None:
    tag_app = typer.Typer(no_args_is_help=True)
    app.add_typer(tag_app, name="tag", help="vSphere tags (via the REST API).")

    @tag_app.command("list")
    def tag_list(ctx: typer.Context) -> None:
        """Categories, their tags, and how many objects carry each."""
        from . import state_of

        state = state_of(ctx)
        client = rest.client_for(state.session())
        tags = client.tags()
        categories = client.categories()

        counts: dict[str, int] = {}
        for ids in client.attached_map([]).values():
            for tag_id in ids:
                counts[tag_id] = counts.get(tag_id, 0) + 1

        if state.as_json:
            render.print_json(
                [
                    {
                        "category": t.category_name,
                        "name": t.name,
                        "label": t.label,
                        "id": t.id,
                        "cardinality": t.cardinality,
                        "objects": counts.get(t.id, 0),
                        "description": t.description,
                    }
                    for t in tags.values()
                ]
            )
            return

        out = render.console()
        out.print()
        if not tags:
            out.print(Padding(Text("no tags on this vCenter", style="muted"), (0, 0, 1, 2)))
            return

        grid = Table(box=None, show_edge=False, pad_edge=False, padding=(0, 1),
                     header_style="table.header")
        grid.add_column("CATEGORY", width=16)
        grid.add_column("CARDINALITY", width=12)
        grid.add_column("TAG", width=20)
        grid.add_column("OBJECTS", width=8, justify="right")
        grid.add_column("DESCRIPTION", width=30)

        seen: set[str] = set()
        for tag in sorted(tags.values(), key=lambda t: (t.category_name, t.name)):
            first = tag.category_id not in seen
            seen.add(tag.category_id)
            grid.add_row(
                Text(tag.category_name if first else "", style="info"),
                (categories[tag.category_id].cardinality.lower()
                 if first and tag.category_id in categories else ""),
                Text(tag.name, style="ink"),
                str(counts.get(tag.id, 0)),
                Text(tag.description[:29], style="muted"),
            )
        out.print(Padding(grid, (0, 0, 0, 2)))
        out.print(
            Padding(
                Text(f"{len(categories)} categories · {len(tags)} tags", style="muted"),
                (1, 0, 1, 2),
            )
        )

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
        for row in rows:
            out.print(Padding(Text(f"{row.get('name', ''):<28}", style="ink")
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
        for label in labels:
            tag = client.find_tag(label)
            result = client.attach(tag, row["moref"])
            line = Text("   ")
            line.append(theme.OK, style="ok")
            line.append(f" {tag.label:<26}", style="ink")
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
        for label in labels:
            tag = client.find_tag(label)
            client.detach(tag, row["moref"])
            line = Text("   ")
            line.append(theme.OK, style="ok")
            line.append(f" {tag.label:<26}", style="ink")
            line.append("detached", style="muted")
            out.print(line)
        out.print()

    @tag_app.command("create")
    def tag_create(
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
