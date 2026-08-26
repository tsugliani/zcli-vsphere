"""Read-only inventory commands. One implementation, parameterised by object type."""

from __future__ import annotations

import typer
from rich.text import Text

from .. import inventory, render
from ..objects import TYPES
from .across import across as _across
from .across import report_unreachable as _report_unreachable

SECTION_HELP = "Only these sections, repeatable. `--section ?` lists them."

from .apps import (  # noqa: E402 - the groups, not a second set of them
    cluster_app,
    ds_app,
    ds_cluster_app,
    host_app,
    net_app,
    pool_app,
    vapp_app,
    vm_app,
)


def _list_for(spec_tag: str):
    """Build a `list` command for one type. Every list view shares these flags, which is
    the point of the descriptor table — there is nothing type-specific to write."""

    def command(
        ctx: typer.Context,
        pattern: str = typer.Argument(None, help="Inventory path or glob to scope to."),
        filter_: list[str] = typer.Option(None, "--filter", help="Substring match, repeatable."),
        tag: list[str] = typer.Option(None, "--tag", help="category:tag, ANDed, repeatable."),
        sort: str = typer.Option(None, "--sort",
                                 help="Column to sort by. Prefix with - to reverse."),
        limit: int = typer.Option(0, "-n", "--limit",
                                  help="Stop after this many. 0 is everything."),
        fields_: list[str] = typer.Option(
            None, "--fields",
            help="Extra columns, repeatable. Use --fields ? to list what is offered."),
        everywhere: bool = typer.Option(
            False, "--all-envs",
            help="Every registered environment, live. -e a,b names a subset instead. "
                 "Also accepted before the command."),
    ) -> None:
        from . import state_of

        state = state_of(ctx)
        spec = TYPES[spec_tag]
        _check_fields(fields_)
        # Either position means the same thing; neither wins over the other.
        names = (list(state.cfg.environments) if everywhere or state.all_envs
                 else state.env_list())

        def gather(session):
            return _scoped(session, spec_tag, pattern, filter_, tag, fields_)

        rows, total, unreachable = _across(state, names, gather)

        if sort:
            # Through `fields.sorted_rows`, which is what `find --sort` uses: a `-` prefix
            # reverses and the rows with nothing in that column stay at the end either
            # way. This had its own two-line sort with neither, so the same flag on two
            # commands ordered the same rows differently.
            from .. import fields as field_rules
            from ..errors import UsageError

            wanted = sort.lstrip("-")
            index = {c.header.lower(): c.header for c in spec.columns}
            if wanted.lower() not in index:
                raise UsageError(
                    f"unknown sort column: {wanted}",
                    hint="columns: " + ", ".join(c.header.lower() for c in spec.columns),
                )
            # `name` is its own field in that vocabulary; every other column is `col:`.
            header = index[wanted.lower()]
            key = "name" if header == "NAME" else f"col:{header}"
            rows = field_rules.sorted_rows(rows, key, spec_tag,
                                           reverse=sort.startswith("-"))
        if limit:
            rows = rows[:limit]

        render.print_list(
            spec,
            rows,
            long=state.long,
            moref=state.moref,
            as_json=state.as_json,
            tags="_tags" in (rows[0] if rows else {}),
            envs=len(names) > 1,
            summary=_summary(spec_tag, rows, total, filter_, pattern, tag,
                             envs=names if len(names) > 1 else None),
        )
        _report_unreachable(unreachable)

    # The one thing that *is* type-specific, and it was missing: nine `list` commands came
    # out of this factory with no help at all, so `--help` and the website's generated
    # reference both had a blank line where the sentence goes. Written from the descriptor
    # rather than passed in, so a type added to the table cannot arrive without one.
    spec = TYPES[spec_tag]
    command.__doc__ = f"List {spec.plural.lower()}, one row each."
    return command


# Every extra column `--fields` offers, and what it costs. One entry today, and the reason
# this is a table rather than a string literal in an `if` is that the option read as
# though there were several — "e.g. tags" — while anything else was silently ignored.
EXTRA_COLUMNS = {
    "tags": "vSphere tag labels attached to each object · one extra REST call",
}


def listed(values) -> list[str]:
    """`a,b`, `"a b"` and `-x a -x b` are the same request.

    One splitter for `--fields`, `--section` and anything else that takes a set: a comma is
    what anybody types first, and a flag that refuses it teaches nothing — it means
    retyping the line with more flags in it. `--fields` already worked this way, which is
    what made the other two look broken rather than different.
    """
    return [part.strip() for value in (values or [])
            for part in str(value).replace(" ", ",").split(",") if part.strip()]


def _check_fields(fields_: list[str] | None) -> None:
    """Answer `--fields ?`, and refuse what is not on offer.

    Ignoring an unknown value is the worst of the three possible behaviours: the command
    succeeds, the column is absent, and nothing says why. `--fields ?` on `find` already
    works this way, so the question mark is the idiom rather than a new one.
    """
    from ..errors import UsageError

    asked = listed(fields_)
    if "?" in asked:
        out = render.console()
        out.print()
        for name, what in EXTRA_COLUMNS.items():
            line = Text(f"  {name:<8}", style="info")
            line.append(what, style="muted")
            out.print(line)
        out.print()
        raise typer.Exit()
    unknown = [value for value in asked if value and value not in EXTRA_COLUMNS]
    if unknown:
        raise UsageError(
            f"--fields does not offer: {', '.join(unknown)}",
            hint="--fields " + " · --fields ".join(EXTRA_COLUMNS),
        )


def _scoped(session, spec_tag, pattern, filter_, tag, fields_):
    """One environment's rows, scoped and filtered. Returns the rows and the total seen.

    Lifted out of the command unchanged so that running it against four environments is
    running the same code four times rather than a second implementation that agrees with
    it today.
    """
    rows = inventory.rows_for(session, spec_tag)
    total = len(rows)

    if pattern:
        wanted = {r["moref"] for r in inventory.resolve(session, pattern, spec_tag, many=True)}
        rows = [r for r in rows if r["moref"] in wanted]
    for needle in filter_ or []:
        low = needle.strip().lower()
        rows = [r for r in rows if inventory.matches(session, r, low)]
    if tag:
        # One batched association fetch serves every tag filter, so this costs a
        # single extra REST call no matter how large the inventory is.
        from .. import rest

        client = rest.client_for(session)
        wanted = [client.find_tag(label) for label in tag]
        attached = client.attached_map([r["moref"] for r in rows])
        rows = [
            r for r in rows
            if all(t.id in attached.get(r["moref"], []) for t in wanted)
        ]

    if "tags" in listed(fields_) or tag:
        from .. import rest

        client = rest.client_for(session)
        attached = client.attached_map([r["moref"] for r in rows])
        known = client.tags()
        for row in rows:
            labels = [known[i].label for i in attached.get(row["moref"], []) if i in known]
            row["_tags"] = " ".join(sorted(labels))
    return rows, total


def _summary(spec_tag: str, rows, total: int, filters, pattern, tags=None,
             envs: list[str] | None = None) -> str:
    spec = TYPES[spec_tag]
    counted = total if len(rows) != total else len(rows)
    noun = spec.label.lower() + ("s" if counted != 1 else "")
    text = f"{len(rows)} of {total} {noun}" if len(rows) != total else f"{len(rows)} {noun}"
    scope = []
    if pattern:
        scope.append(pattern)
    if filters:
        scope.append("filter: " + ", ".join(filters))
    if tags:
        scope.append("tags ANDed: " + ", ".join(tags))
    if envs:
        scope.append(f"{len(envs)} environments: " + ", ".join(envs))
    return text + (" · " + " · ".join(scope) if scope else "")


vm_app.command("list")(_list_for("vm"))
host_app.command("list")(_list_for("h"))
cluster_app.command("list")(_list_for("cl"))
net_app.command("list")(_list_for("pg"))
ds_app.command("list")(_list_for("ds"))
# `datastore cluster list`, from the same factory as every other listing: the filters, the
# `--fields` selection and the JSON shape come with it rather than being written again for
# the one type that had no list at all. Reported as "the storage view does not show
# datastore clusters, nor the CLI" — the tree was the only place either surface drew them.
ds_cluster_app.command("list")(_list_for("pod"))
vapp_app.command("list")(_list_for("va"))
pool_app.command("list")(_list_for("rp"))
# `vm template list`, not `vm templates`: the tree was swept singular and this was the
# one plural left in it. A group of one command is worth the consistency — and `template`
# at the top level is the *catalog*, which is a different thing from the templates a
# vCenter is holding.
_vm_template_app = typer.Typer(no_args_is_help=True)
_vm_template_app.command("list")(_list_for("tpl"))
vm_app.add_typer(_vm_template_app, name="template",
                 help="Templates on this vCenter (the catalog is `template`).")


def _ssh_cmd(tag: str):
    def command(ctx: typer.Context,
                ref: str = typer.Argument(..., help="Name, path or moref."),
                user: str = typer.Option(
                    None, "-u", "--user",
                    help="Connect as this account. Default: root for a host, and for a VM "
                         "whatever ssh itself would use — the guest is somebody else's "
                         "machine and an invented username is a failed login."),
                print_only: bool = typer.Option(False, "--print",
                                                help="Print the command instead of running it.")) -> None:
        """Open an SSH session to this object.

        Replaces this process rather than wrapping it, so the session behaves exactly as
        if you had typed it: your keys, your agent, your escape sequences, your exit code.
        """
        import os
        import shutil

        from .. import log, ops
        from ..errors import UsageError
        from . import state_of

        state = state_of(ctx)
        row = inventory.resolve_one(state.session(), ref, tag)
        argv, why = ops.ssh_argv(row, user)
        if not argv:
            raise UsageError(why or "nothing to connect to")
        line, _ = ops.ssh_target(row, user)
        if print_only or state.as_json:
            if state.as_json:
                render.print_json({"command": line})
            else:
                render.console().print(line)
            return
        if shutil.which("ssh") is None:
            raise UsageError("ssh is not on PATH")
        # execvp does not run atexit or any finalizer, so whatever is still open here stays
        # open in a process that no longer exists to close it. Closing the log sinks is not
        # tidiness: it drains the queued records of this run and releases the semaphores
        # that were otherwise reported as leaked over the top of the session starting.
        log.handoff()
        os.execvp(argv[0], argv)

    return command

