"""Read-only inventory commands. One implementation, parameterised by object type."""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import inventory, objects, render, theme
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
    vds_app,
    vm_app,
    vss_app,
)


def _list_for(spec_tag: str, *, tree_of: tuple[str, ...] = (), children: str = ""):
    """Build a `list` command for one type. Every list view shares these flags, which is
    the point of the descriptor table — there is nothing type-specific to write.

    `tree_of` names the types that *contain* this one, and gives the command a `--tree`
    that draws them as parents. One type has any: a portgroup hangs off a switch, and a
    flat list of forty portgroups with the switch repeated in a column is the shape that
    made this worth doing.

    `children` is the same flag pointing the other way — the type each listed row *holds*,
    drawn indented under it. A cluster and its hosts is the case: the question "which host
    is the HA primary" is about a cluster and answerable nowhere else in one line.
    """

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
        tree: bool = typer.Option(
            False, "--tree",
            help="Group under the switch each one hangs off." if not children
                 else f"Show the {TYPES[children].plural.lower()} under each one."),
        cluster: str = typer.Option(None, "--cluster",
                                    help="Only what is in this cluster."),
    ) -> None:
        from . import state_of

        state = state_of(ctx)
        spec = TYPES[spec_tag]
        _check_fields(fields_)
        # A listing whose `--cluster` was stripped from the signature never has it bound,
        # so the parameter keeps its *declared default* — which is the `OptionInfo` object
        # itself, not the `None` inside it. `if cluster:` on that is true, and the first
        # thing it reached asked whether an `OptionInfo` looks like a moref. Coerced here,
        # where the one line covers every type rather than every use site.
        cluster = cluster if isinstance(cluster, str) else None
        # Either position means the same thing; neither wins over the other.
        names = (list(state.cfg.environments) if everywhere or state.all_envs
                 else state.env_list())

        def gather(session):
            return _scoped(session, spec_tag, pattern, filter_, tag, fields_, cluster)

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

        if tree and children:
            _print_children(state, spec, rows, children,
                            summary=_summary(spec_tag, rows, total, filter_, pattern, tag,
                                             envs=names if len(names) > 1 else None,
                                             cluster=cluster))
            _report_unreachable(unreachable)
            return

        if tree and tree_of:
            _print_grouped(state, spec, rows, tree_of,
                           summary=_summary(spec_tag, rows, total, filter_, pattern, tag,
                                            envs=names if len(names) > 1 else None))
            _report_unreachable(unreachable)
            return

        render.print_list(
            spec,
            rows,
            long=state.long,
            moref=state.moref,
            as_json=state.as_json,
            tags="_tags" in (rows[0] if rows else {}),
            envs=len(names) > 1,
            summary=_summary(spec_tag, rows, total, filter_, pattern, tag,
                             envs=names if len(names) > 1 else None, cluster=cluster),
        )
        _report_unreachable(unreachable)

    if not tree_of and not children:
        # Only the listing that has parents or children gets the flag, rather than every listing
        # getting one that does nothing. Removed from the *signature* Typer reads, not from
        # the function: the parameter keeps its default, so the body still runs with
        # `tree=False`. Editing `__defaults__` instead — which is what this did first —
        # shifted every other option's default by one and made `pattern` required.
        import inspect

        signature = inspect.signature(command)
        command.__signature__ = signature.replace(
            parameters=[p for name, p in signature.parameters.items() if name != "tree"])

    if spec_tag not in CLUSTERABLE:
        # Same rule as `--tree`, same mechanism: a cluster holds hosts, pools, vApps and —
        # through its hosts — VMs, and nothing else in this table. Offering `--cluster` on
        # `datastore list` would be offering a filter that answers nothing.
        import inspect

        signature = inspect.signature(command)
        command.__signature__ = signature.replace(
            parameters=[p for name, p in signature.parameters.items() if name != "cluster"])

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


# The listings a cluster can scope. A cluster contains hosts, pools and vApps by *path* —
# they live under `/dc/host/<cluster>/` — and it runs VMs and templates through the hosts
# in it. Everything else it does not contain at all: a datastore is mounted by hosts rather
# than held by a cluster, and a portgroup belongs to a switch. Those lists do not get the
# option, the way only the listing with parents gets `--tree`, because an option that
# always answers "nothing" is worse than one that is not offered.
CLUSTERABLE = ("h", "vm", "tpl", "rp", "va")


def _in_cluster(session, rows: list[dict], name: str) -> list[dict]:
    """The rows of one cluster: by path where the type lives under it, by host where it
    runs on it.

    Two rules rather than one because vCenter files things in two places. A host, a
    resource pool and a vApp are *under* `/dc/host/<cluster>/`, so their inventory path
    says so. A VM is under `/dc/vm/`, wherever it happens to be running, so the only thing
    that ties it to a cluster is the host it is on — which is a property this tool already
    collects for every VM, so this costs no round trip either way.
    """
    cluster = inventory.resolve_one(session, name, "cl")
    under = f"{str(cluster.get('path', '')).rstrip('/')}/"
    hosts = {row["moref"] for row in inventory.rows_for(session, "h")
             if str(row.get("path", "")).startswith(under)}

    def belongs(row: dict) -> bool:
        if str(row.get("path", "")).startswith(under):
            return True
        return getattr(row.get("runtime.host"), "_moId", "") in hosts

    return [row for row in rows if belongs(row)]


def _scoped(session, spec_tag, pattern, filter_, tag, fields_, cluster=None):
    """One environment's rows, scoped and filtered. Returns the rows and the total seen.

    Lifted out of the command unchanged so that running it against four environments is
    running the same code four times rather than a second implementation that agrees with
    it today.
    """
    rows = inventory.rows_for(session, spec_tag)
    total = len(rows)

    if spec_tag == "cl":
        # vCenter's cluster summary counts hosts and nothing else — no VM total — so it is
        # summed from the hosts, here, where the session is to hand and the host rows are
        # already cached. Stamped on a copy: the rows belong to the inventory cache and
        # writing a derived field onto them would follow them everywhere else.
        hosts = inventory.rows_for(session, "h")
        rows = [dict(row, _vms=sum(
            len(host.get("vm") or []) for host in hosts
            if str(host.get("path", "")).startswith(f"{str(row.get('path', '')).rstrip('/')}/")
        )) for row in rows]

    if cluster:
        rows = _in_cluster(session, rows, cluster)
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


def _as_a_network_row(switch: dict) -> dict:
    """A switch, in the fields a network listing's columns read.

    The alternative is a second header row, and a table has one: the storage view draws a
    datastore cluster through the datastore's columns for the same reason. What a switch
    does not have — a VLAN, a switch of its own — the column says it does not have.
    """
    if switch.get("tag") == "vss":
        return {"_kind": "vss", "_vlan": "", "_switch": switch.get("_host", ""),
                "_ports": str(switch.get("_ports") or ""),
                "host": [switch.get("_host_moref")], "vm": []}
    return {"_kind": "vds", "_vlan": "", "_switch": "",
            "_ports": str(switch.get("summary.numPorts") or ""),
            "host": list(switch.get("summary.hostMember") or []), "vm": []}


def _as_a_cluster_row(host: dict) -> dict:
    """A host, in the fields a cluster listing's columns read.

    The same move `_as_a_network_row` makes, in the other direction: a table has one header
    row, so a host drawn under its cluster is drawn through the cluster's columns. Its
    totals go into a stand-in summary — the cluster's CPU and MEM columns read one off
    `row["summary"]`, and a host's own hardware is exactly what belongs there — and the
    columns a host has no answer for say so rather than borrowing the cluster's.
    """
    from types import SimpleNamespace

    # The host's own properties are collected as flattened paths — `summary.hardware` is
    # not an object on the row, `summary.hardware.numCpuCores` is a key on it.
    cores = host.get("summary.hardware.numCpuCores") or 0
    mhz = host.get("summary.hardware.cpuMhz") or 0
    return {
        "summary": SimpleNamespace(
            numHosts=None,
            totalCpu=cores * mhz or None,
            totalMemory=host.get("summary.hardware.memorySize"),
            currentEVCModeKey=None,
        ),
        # DRS is a cluster's setting; a host has no answer and the column says so.
        "configuration.drsConfig.enabled": None,
    }


def _under_this_path(session, row: dict, child_tag: str) -> list[dict]:
    """Children by inventory path: a host, a pool or a vApp under `/dc/host/<cluster>/`."""
    under = f"{str(row.get('path', '')).rstrip('/')}/"
    if under == "/":
        return []
    return [child for child in inventory.rows_for(session, child_tag)
            if str(child.get("path", "")).startswith(under)]


def _on_this_switch(session, row: dict, _child_tag: str) -> list[dict]:
    """The portgroups of one switch, from the function both surfaces already use.

    Not by path: a portgroup lives under `/dc/network/`, and what ties it to a switch is
    `_switch_ref` for a distributed one and the switch's own name for a standard one —
    which `switches.portgroups_of` knows, because the switch pages have asked it since they
    existed.
    """
    from .. import switches

    return switches.portgroups_of(session, row)


# How each parent type finds what hangs off it. A listing with `children=` and no entry
# here falls back to the path, which is what containment means for most of the tree.
CHILD_FINDERS = {"pg": _on_this_switch}


def _as_a_switch_row(portgroup: dict) -> dict:
    """A portgroup, in the fields a switch listing's columns read.

    The same move `_as_a_cluster_row` makes. A portgroup has ports and hosts, which are
    columns the switch spec already has; it has no version, no MTU of its own and no
    uplinks, and those columns say so rather than borrowing the switch's.
    """
    return {
        "_version": "", "_mtu": None, "_uplinks": [], "_pgs": "",
        "_portgroups": [],
        "summary.numPorts": portgroup.get("_ports") or 0,
        "_ports": portgroup.get("_ports") or 0,
        "summary.hostMember": portgroup.get("host") or [],
        # A standard switch's listing has a HOST column; the portgroup is on the same host
        # as the switch above it, and repeating it is a column of one repeated value.
        "_host": "",
    }


def _print_children(state, spec, rows: list[dict], child_tag: str, *, summary: str) -> None:
    """The listing, with each child indented under the row that holds it.

    The inverse of `_print_grouped`, which puts a row under its *parent*: here the listed
    rows are the parents, and what hangs under them is another type. A cluster and its
    hosts is the case it was written for — `cluster list --tree` — and the arrangement is
    the same one every tree in this tool uses: the stem and the name share a column, so
    everything after them lines up.

    **One environment at a time, always.** Reported against `--all-envs`: the children were
    read from the *default* session and matched to parents by inventory path, and a path is
    not unique across vCenters — `/Datacenter/host/Cluster/` exists in two of them. So one
    lab's hosts were drawn under another lab's cluster, three times over, and the cluster
    whose hosts were real showed none. Each environment's children now come from that
    environment's own session, and when a run spans several the tables are separated by a
    heading naming which vCenter each is from: one table with six clusters from four
    vCenters and a tree under some of them is a shape nobody can read.
    """
    groups: dict[str, list[dict]] = {}
    for row in rows:
        groups.setdefault(row.get("_env", ""), []).append(row)
    several = len(groups) > 1
    find = CHILD_FINDERS.get(child_tag, _under_this_path)

    ordered_by_env: list[tuple[str, list[tuple[int, dict]]]] = []
    for env, parents in groups.items():
        session = state.session(env) if env else state.session()
        ordered: list[tuple[int, dict]] = []
        for row in parents:
            ordered.append((0, row))
            for child in find(session, row, child_tag):
                # The child belongs to the environment its parent came from, and the
                # payload says so for the same reason every other row does.
                ordered.append((1, dict(child, _env=env) if env else child))
        ordered_by_env.append((env, ordered))

    if state.as_json:
        # Each row through its *own* type, the way `ls --tree --json` answers: a host under
        # a cluster is a host, with a host's fields, and `depth` is what says where it sat.
        # `ha_role` is added because it is the thing the tree was drawn for and no host
        # column carries it — a value, never the mark drawn beside it.
        payload = []
        for _env, ordered in ordered_by_env:
            for level, row in ordered:
                item = {**render.json_row(TYPES[row["tag"]], row), "depth": level}
                if row.get("tag") == "h":
                    item["ha_role"] = objects._g(row, "runtime.dasHostState.state", None) or None
                payload.append(item)
        render.print_json(payload)
        return

    out = render.console()
    out.print()
    if not any(ordered for _env, ordered in ordered_by_env):
        out.print(Padding(Text("nothing to show", style="muted"), (0, 0, 1, 2)))
        return

    ordered_by_env = [(env, ordered) for env, ordered in ordered_by_env if ordered]

    # One table, with the environment as its first column when a run spans several — the
    # shape every other listing already uses for this. It was a heading and a blank line
    # over a table per environment, which lines up only if every table is measured
    # together and costs three lines per vCenter to say one word.
    drawn: list[dict | None] = []
    for _env, ordered in ordered_by_env:
        stems = render.tree_prefixes([level for level, _row in ordered], indent="")
        for (level, row), stem in zip(ordered, stems, strict=True):
            # A blank line before each parent but the first. Two clusters of the same name
            # in one vCenter is a real arrangement — and without a gap their two trees run
            # together into one block with a cluster row somewhere in the middle of it.
            if level == 0 and drawn:
                drawn.append(None)
            copy = dict(row)
            copy["name"] = f"{stem}{row.get('name', '?')}" if level else row.get("name", "?")
            if level:
                copy.update(_as_a_switch_row(row) if row.get("tag") == "pg"
                            else _as_a_cluster_row(row))
                # The environment is on the line above, and repeating it under every child
                # is a column of the same word — the rule the switch column follows in
                # `_print_grouped`.
                copy["_env"] = ""
            drawn.append(copy)

    out.print(Padding(render.table(spec, drawn, long=state.long, moref=state.moref,
                                   envs=several),
                      (0, 0, 0, 2)))

    line = objects.marker(spec.tag)
    line.append(summary, style="muted")
    out.print(Padding(line, (1, 0, 1, 2)))


def _print_grouped(state, spec, rows: list[dict], parents: tuple[str, ...],
                   *, summary: str) -> None:
    """The listing, with each row under the switch it hangs off.

    Drawn through *this* spec's columns, the way the storage view draws a datastore cluster
    through the datastore's: a table has one header row, and what a switch does not have,
    the column says it does not have. The stem and the name share a column so everything
    after them lines up — the arithmetic `ls --tree` and `vm snapshot tree` use.

    A standard portgroup is defined per host, once on each host's own vSwitch, and vSphere
    folds those copies into one network object carrying the hosts it is on. It is drawn under
    *every* host's copy of the switch it is actually on — so `lab-isolated`, on three hosts,
    appears under all three `vSwitch-lab` rows, which is what the HOSTS column already counts
    and what the TUI's network lens already draws.
    """
    session = state.session()
    switches = [row for parent in parents for row in inventory.rows_for(session, parent)]
    by_moref = {row["moref"]: row for row in switches}

    ordered: list[tuple[int, dict]] = []
    claimed: set[str] = set()
    for switch in switches:
        if switch.get("tag") == "vss":
            # Matched by switch name and host, not the one `_switch_ref` `objects` had to
            # pick out of the per-host copies — that ref named a single host, which is why a
            # portgroup on three of them used to appear under only the first.
            host = switch.get("_host_moref")
            children = [row for row in rows
                        if row.get("_kind") == "std"
                        and row.get("_switch") == switch.get("name")
                        and host in {getattr(h, "_moId", h) for h in (row.get("host") or [])}]
        else:
            children = [row for row in rows if row.get("_switch_ref") == switch["moref"]]
        if not children and switch["moref"] not in by_moref:
            continue
        ordered.append((0, switch))
        ordered.extend((1, child) for child in children)
        claimed.update(child["moref"] for child in children)
    ordered.extend((0, row) for row in rows if row["moref"] not in claimed)

    if state.as_json:
        # The same shape `ls --tree --json` uses: every row it drew, in the order it drew
        # them, with the depth that says what it hung off. A `--tree` that answered with
        # the flat listing was a flag a script could pass and not notice.
        render.print_json([
            {**render.json_row(TYPES[row["tag"]], row), "depth": level}
            for level, row in ordered
        ])
        return

    out = render.console()
    out.print()
    if not ordered:
        out.print(Padding(Text("nothing to show", style="muted"), (0, 0, 1, 2)))
        return

    stems = render.tree_prefixes([level for level, _row in ordered], indent="")
    drawn = []
    for (level, row), stem in zip(ordered, stems, strict=True):
        # A copy, because the name is the row's own and this is a decoration on it.
        copy = dict(row)
        copy["name"] = f"{stem}{row.get('name', '?')}" if level else row.get("name", "?")
        if level:
            # The switch is the line above; repeating it on every child is a column of the
            # same word.
            copy["_switch"] = ""
        else:
            copy.update(_as_a_network_row(row))
        drawn.append(copy)

    out.print(Padding(render.table(spec, drawn, long=state.long, moref=state.moref),
                      (0, 0, 0, 2)))
    line = objects.marker(spec.tag)
    line.append(summary, style="muted")
    out.print(Padding(line, (1, 0, 1, 2)))


def _summary(spec_tag: str, rows, total: int, filters, pattern, tags=None,
             envs: list[str] | None = None, cluster: str | None = None) -> str:
    spec = TYPES[spec_tag]
    counted = total if len(rows) != total else len(rows)
    # Through `objects.plural`, which knows that a switch is switches: this had its own
    # `+ "s"` and printed `3 standard switchs` the day a type ending in one arrived.
    noun = objects.plural(counted, spec.label.lower()).split(" ", 1)[1]
    text = f"{len(rows)} of {total} {noun}" if len(rows) != total else f"{len(rows)} {noun}"
    scope = []
    if cluster:
        scope.append(f"cluster: {cluster}")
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


@vm_app.command("protected")
def vm_protected(
    ctx: typer.Context,
    everywhere: bool = typer.Option(False, "--all-envs",
                                    help="Every registered environment. Accepted before "
                                         "the command too."),
) -> None:
    """The objects this tool refuses to touch, and why — an audit of the guard.

    A revert, a power-off, a reset or a destroy on infrastructure the estate runs on is an
    outage, not a task, so it is refused outright rather than confirmed. Two kinds are
    covered: the vCenter this session connects through, and every Broadcom/VMware
    management appliance, recognised from the OVF product it was deployed with. This lists
    them read the same way the guard decides at the point of action, so it cannot promise a
    protection the guard does not keep. `-e "a, b"` or `--all-envs` asks it of several.
    """
    from .. import ops
    from . import state_of
    from .across import across, report_unreachable

    state = state_of(ctx)
    out = render.console()
    names = state.env_names(everywhere)

    def gather(session):
        rows = inventory.rows_for(session, "vm")
        found = ops.protected_in(session, rows)
        # The session's own vCenter first — it is the one whose loss is the session's — then
        # by name, so a re-run reads the same order.
        found.sort(key=lambda item: (item["reason"] != "this session's vCenter",
                                     (item["name"] or "").lower()))
        return found, len(rows)

    rows, scanned, unreachable = across(state, names, gather)
    report_unreachable(unreachable)

    if state.as_json:
        render.print_json(rows)
        return

    out.print()
    if not rows:
        where = "these vCenters" if len(names) > 1 else "this vCenter"
        out.print(Padding(
            Text(f"no protected appliances on {where} — {scanned} VM(s) scanned. The "
                 "vCenter this session connects through is protected wherever it appears.",
                 style="muted"), (0, 0, 1, 2)))
        return

    width = max(len(str(item.get("_env") or "")) for item in rows) if len(names) > 1 else 0
    name_col = render.pad_column((item["name"] or "?" for item in rows), minimum=30)
    for item in rows:
        line = Text("  ")
        if width:
            line.append(f"{item.get('_env', ''):<{width + 2}}", style="accent")
        line.append_text(objects.marker("vm"))
        line.append(f"{item['name'] or '?':<{name_col}}", style="ink")
        if item["product"]:
            line.append(item["product"], style=theme.MOREF)
        else:
            line.append("the vCenter this session is connected through", style=theme.AMBER)
        out.print(line)

    note = Text(f"  {len(rows)} protected of {scanned} VM(s) scanned", style="muted")
    note.append(" · refused on each: " + ", ".join(ops.PROTECTED_VERBS), style="muted")
    if len(names) > 1:
        note.append(f" · {len(names)} environments: {', '.join(names)}", style="muted")
    out.print(Padding(note, (1, 0, 1, 0)))


host_app.command("list")(_list_for("h"))
# `--tree` here is the *children* form: a cluster with the hosts in it under it, and each
# host's HA role beside it. Asked for as "the cluster, and the host tree, with the primary
# and secondary" — a question about a cluster that nothing in this tool answered in one
# line.
cluster_app.command("list")(_list_for("cl", children="h"))
net_app.command("list")(_list_for("pg", tree_of=("vds", "vss")))
ds_app.command("list")(_list_for("ds"))
# `datastore cluster list`, from the same factory as every other listing: the filters, the
# `--fields` selection and the JSON shape come with it rather than being written again for
# the one type that had no list at all. Reported as "the storage view does not show
# datastore clusters, nor the CLI" — the tree was the only place either surface drew them.
ds_cluster_app.command("list")(_list_for("pod"))
# `--tree` on a switch is the children form: the portgroups it carries, which is the one
# thing a switch listing is looked at for and the one thing it could not say. `network list
# --tree` is the same tree read from the other end — every portgroup, grouped under its
# switch — and both exist because both questions get asked.
vds_app.command("list")(_list_for("vds", children="pg"))
vss_app.command("list")(_list_for("vss", children="pg"))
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

