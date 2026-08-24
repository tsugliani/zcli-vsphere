"""``vm guest set|get|list|delete|get-all`` — data sets on a VM object.

The commands are thin on purpose: everything that talks to vCenter lives in
:mod:`zcli_vsphere.datasets`, and this file parses, confirms and prints. The one piece of
judgement it does carry is telling the operator when a data set the write succeeded into
cannot be read by the guest, because that is the failure the feature is prone to and it
does not announce itself.
"""

from __future__ import annotations

import sys
from pathlib import Path

import typer
from rich.padding import Padding
from rich.text import Text

from .. import datasets, inventory, render, theme
from ..errors import Aborted, TaskFailed, UsageError

# The access levels, offered in help text the same way everywhere.
_ACCESS_HELP = "NONE, READ_ONLY or READ_WRITE."


def _resolve(state, ref: str) -> dict:
    """The VM row, resolved exactly the way every other VM command resolves one."""
    return inventory.resolve_one(state.session(), ref, "vm")


def _identity(row: dict) -> dict:
    """The identity block every ``--json`` payload opens with."""
    return {"vm": row.get("name"), "moref": row.get("moref"), "path": row.get("path")}


def _warn_blind(out, blind: list[str]) -> None:
    """Say, once and plainly, that the guest will not be able to read this.

    The whole point of a data set is the guest reading it, and every other signal in the
    command says success — vCenter accepted the write, the value reads back, the entry is
    listed. Without this line the operator finds out when the appliance does not configure
    itself.
    """
    if not blind:
        return
    out.print(Padding(
        Text(f"{theme.WARN} guest access is NONE on {', '.join(blind)} — "
             "the guest is refused every entry in it", style="warn"), (0, 0, 0, 2)))
    out.print(Padding(
        Text("set it with --guest-access READ_ONLY", style="muted"), (0, 0, 0, 4)))


def _print_sets(row: dict, found: list) -> None:
    """The `list` table: one row per data set, access control included.

    Access control is in the table rather than behind `--long` because it is the field that
    decides whether the data set does anything at all, and a listing that hid it would be a
    listing of names.
    """
    out = render.console()
    out.print()
    if not found:
        out.print(Padding(Text(f"no data sets on {row['name']}", style="muted"), (0, 0, 1, 2)))
        out.print(Padding(Text(f"zcli-vsphere vm guest set {row['name']} key value",
                               style="muted"), (0, 0, 1, 2)))
        return

    grid = render.grid(padding=(0, 1))
    grid.add_column("NAME", width=24)
    grid.add_column("HOST", width=11)
    grid.add_column("GUEST", width=11)
    grid.add_column("KEYS", width=5, justify="right")
    grid.add_column("USED", width=8, justify="right")
    # Whole, and last: the widths above are floors, so a long description grows into the
    # terminal it has rather than being cut to a number chosen here.
    grid.add_column("DESCRIPTION", no_wrap=False, overflow="fold")

    for item in found:
        grid.add_row(
            Text(item.name, style="ink"),
            Text(item.host, style="muted"),
            Text(item.guest, style="ok" if item.guest_readable else "warn"),
            str(len(item.keys)),
            f"{item.used} B",
            Text(item.description or "", style="muted"),
        )
    out.print(Padding(grid, (0, 0, 1, 2)))
    blind = datasets.guest_blind(found)
    _warn_blind(out, blind)
    out.print(Padding(
        Text(f"{len(found)} data set" + ("" if len(found) == 1 else "s")
             + " · the guest reads these with vmtoolsd, over no network", style="muted"),
        (1 if blind else 0, 0, 1, 2)))


def _print_entries(row: dict, entries: list, found: list, dataset: str | None) -> None:
    """The `get-all` table: every key and its value, nothing shortened."""
    out = render.console()
    out.print()
    if not entries:
        where = f" in {dataset}" if dataset else ""
        out.print(Padding(Text(f"no entries{where} on {row['name']}", style="muted"),
                          (0, 0, 1, 2)))
        return

    grid = render.grid(padding=(0, 1))
    if not dataset:
        grid.add_column("DATASET", width=24)
    grid.add_column("KEY", width=18)
    # Folded rather than clipped, and wrapping rather than `no_wrap`: a value is the reason
    # the row exists. A multi-line value keeps its lines and a long one keeps its
    # characters — this column never cuts.
    grid.add_column("VALUE", no_wrap=False, overflow="fold")

    for item in entries:
        cells = [Text(item.key, style="ink"), Text(item.value, style="accent")]
        if not dataset:
            cells.insert(0, Text(item.dataset, style="muted"))
        grid.add_row(*cells)

    out.print(Padding(grid, (0, 0, 1, 2)))
    blind = datasets.guest_blind(found)
    _warn_blind(out, blind)
    out.print(Padding(Text(f"{len(entries)} entr" + ("y" if len(entries) == 1 else "ies"),
                           style="muted"), (1 if blind else 0, 0, 1, 2)))


def _bundle_grid(items, cell, header: str) -> object:
    """The key column of a bundle, measured over its own keys so nothing is cut.

    `cell(key, value)` supplies whatever goes beside each key, and `header` names it —
    the plan shows the value, the report shows what became of it. Shared by the two because
    they are read against each other: the report is the answer to the plan, and a key that
    moved column between them would be read as a different key.
    """
    grid = render.grid(padding=(0, 1))
    grid.add_column("KEY", width=render.pad_column([key for key, _ in items], minimum=8))
    grid.add_column("SIZE", justify="right", width=8)
    grid.add_column(header, no_wrap=False, overflow="fold")
    for key, value in items:
        grid.add_row(Text(key, style="ink"),
                     Text(f"{len(value.encode())} B", style="muted"),
                     cell(key, value))
    return grid


def _summary(items, total: int) -> str:
    """`6 entries · 512 B`, the line both shapes end on."""
    return (f"{len(items)} entr" + ("y" if len(items) == 1 else "ies")
            + f" · {total} B")


def _set_all_plan(state, row: dict, dataset: str, items, total: int) -> None:
    """`--dry-run` for the bundle: every key, its size, and nothing sent.

    Worth more here than on the single-key `set`, because a bundle is usually built by
    something else — a JSON file, a pipe out of a CI job — and this is the only way to read
    back what that thing actually produced before it lands on a machine nobody can reach.
    """
    if state.as_json:
        render.print_json({"dry_run": True, "action": "set-all", **_identity(row),
                           "dataset": dataset, "bytes": total,
                           "entries": [{"key": key, "bytes": len(value.encode()),
                                        "lines": len(value.splitlines()) or 1}
                                       for key, value in items]})
        return
    out = render.console()
    out.print()
    out.print(Padding(Text("would set ", style="bold") + Text(dataset, style="ink")
                      + Text("   created if it does not exist", style="muted"), (0, 0, 1, 2)))
    out.print(Padding(_bundle_grid(items, _preview, "VALUE"), (0, 0, 1, 2)))
    out.print(Padding(Text(f"{_summary(items, total)} · nothing was changed", style="muted"),
                      (0, 0, 1, 2)))


def _preview(_key: str, value: str) -> Text:
    """The first line of a value, and how many more there are.

    A bundle holds an SSH key and a config blob beside a netmask, and printing those whole
    turns the plan into the file it came from. The count is the part that matters — a
    multi-line value that arrived as one line is the mistake this is read to catch — so it
    is stated rather than left to be inferred from the drawing.
    """
    lines = value.splitlines() or [""]
    head = Text(lines[0], style="accent", no_wrap=True, overflow="ellipsis")
    if len(lines) > 1:
        head.append(f"  +{len(lines) - 1} more line" + ("" if len(lines) == 2 else "s"),
                    style="muted")
    return head


def _set_all_report(row: dict, dataset: str, what: str, item, results) -> None:
    """One line per key: what was written, what was refused, what never went.

    The third of those is the reason this is a table rather than a tally. A run that stops
    halfway leaves the operator needing to know exactly where it stopped, and "4 of 6" does
    not say which four.
    """
    out = render.console()
    out.print()
    render.step(out, "dataset", dataset, what)
    outcome = {result.key: result for result in results}

    def cell(key: str, _value: str) -> Text:
        result = outcome[key]
        if result.ok:
            return Text(f"{theme.OK} written", style="ok")
        if result.error == "not attempted":
            return Text(f"{theme.DASH} not attempted — the run stopped before this",
                        style="muted")
        # vCenter's own sentence. It is the whole reason this was run here rather than
        # in the client.
        return Text(f"{theme.FAIL} {result.error}", style="crit")

    out.print()
    out.print(Padding(
        _bundle_grid([(r.key, r.value) for r in results], cell, "RESULT"), (0, 0, 1, 2)))
    render.step(out, "guest", item.guest,
                "the guest can read these" if item.guest_readable
                else "the guest is refused every entry", warn=not item.guest_readable)
    blind = datasets.guest_blind(item)
    if blind:
        out.print()
    _warn_blind(out, blind)

    # The tally counts what *landed*, not what was asked for: on a run that stopped
    # halfway, "7 entries" would be the plan and this line is the outcome.
    written = [result for result in results if result.ok]
    tally = _summary(written, sum(len(result.value.encode()) for result in written))
    if len(written) != len(results):
        tally = f"{len(written)} of {len(results)} · {tally}"
    out.print(Padding(Text(tally, style="muted"), (1, 0, 1, 2)))


def _delete_plan(state, row: dict, dataset: str, going: list[str], whole: bool) -> None:
    """`--dry-run` for both shapes of delete: what would go, and nothing touched."""
    if state.as_json:
        render.print_json({"dry_run": True,
                           "action": "delete data set" if whole else "delete entry",
                           **_identity(row), "dataset": dataset, "keys": going})
        return
    out = render.console()
    out.print()
    out.print(Padding(Text("would delete", style="bold"), (0, 0, 1, 2)))
    for name in going or ["(no entries)"]:
        out.print(Padding(Text(f"{dataset}  ", style="muted") + Text(name), (0, 0, 0, 4)))
    if whole:
        out.print(Padding(Text(f"and the data set {dataset} itself", style="muted"),
                          (1, 0, 0, 4)))
    out.print(Padding(Text("nothing was changed", style="muted"), (1, 0, 1, 2)))


def _confirm_delete(row: dict, dataset: str, going: list[str], whole: bool) -> None:
    """Name what is about to be lost, then ask. Refusing raises `Aborted`."""
    out = render.console()
    out.print()
    what = (f"delete the data set {dataset} and its {len(going)} "
            f"entr{'y' if len(going) == 1 else 'ies'}" if whole
            else f"delete {dataset}/{going[0]}")
    out.print(Padding(Text(f"{theme.WARN} {what} on {row['name']}?", style="warn"), (0, 0, 1, 2)))
    for name in going:
        out.print(Padding(Text(name, style="bold"), (0, 0, 0, 4)))
    out.print(Padding(
        Text("anything inside the guest that reads this at boot will stop finding it",
             style="muted"), (1, 0, 1, 4)))
    if not typer.confirm("  Continue?", default=False):
        raise Aborted("cancelled by the operator")


def register(guest_app: typer.Typer) -> None:
    """Hang the data set commands off `vm guest`.

    Split in two along the line that matters when reading them: the three that only read,
    and the three that change something. Not for tidiness — the writing half is where the
    confirmations, the `--dry-run` branches and the guest-access warning live, and it had
    grown past the point where one function held it all.
    """
    _register_reading(guest_app)
    _register_writing(guest_app)


def _register_reading(guest_app: typer.Typer) -> None:
    @guest_app.command("list")
    def guest_list(ctx: typer.Context, ref: str) -> None:
        """The data sets on a VM, with the access control that decides who can read them."""
        from . import state_of

        state = state_of(ctx)
        row = _resolve(state, ref)
        found = datasets.sets(state.session(), row["moref"])

        if state.as_json:
            render.print_json({**_identity(row),
                               "datasets": [item.as_json() for item in found]})
            return
        _print_sets(row, found)

    @guest_app.command("get")
    def guest_get(
        ctx: typer.Context,
        ref: str,
        key: str,
        dataset: str = typer.Option(datasets.DEFAULT_SET, "--dataset", "-d",
                                    help="Which data set the key lives in."),
    ) -> None:
        """Print one value, whole.

        Bare on stdout with no decoration, so it substitutes:
        ``ADDR=$(zcli-vsphere vm guest get web01 address)``.
        """
        from . import state_of

        state = state_of(ctx)
        row = _resolve(state, ref)
        value = datasets.get(state.session(), row["moref"], dataset, key)

        if state.as_json:
            render.print_json({**_identity(row), "dataset": dataset, "key": key,
                               "value": value, "bytes": len(value.encode()),
                               "lines": len(value.splitlines()) or 1})
            return

        # Written, not printed. The Rich console would wrap a long value to the terminal,
        # read its square brackets as markup and colour it; `print` would add a second
        # newline to a value that already ends in one, which is what a value read from a
        # file almost always does — `get motd | wc -c` then disagrees with `--json`'s
        # `bytes` by one. So: the value exactly as stored, and a newline added only when it
        # has none, so an interactive prompt still lands on its own line.
        sys.stdout.write(value if value.endswith("\n") or not value else value + "\n")

    @guest_app.command("get-all")
    def guest_get_all(
        ctx: typer.Context,
        ref: str,
        dataset: str = typer.Option(None, "--dataset", "-d",
                                    help="Only this data set. Default: every one."),
    ) -> None:
        """Every key and value on the VM — the whole of what the guest could read."""
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _resolve(state, ref)

        if dataset:
            entries = datasets.entries(session, row["moref"], dataset)
            found = [datasets.info(session, row["moref"], dataset)]
        else:
            entries = datasets.all_entries(session, row["moref"])
            found = datasets.sets(session, row["moref"], with_keys=False)

        if state.as_json:
            render.print_json({**_identity(row),
                               "entries": [item.as_json() for item in entries]})
            return
        _print_entries(row, entries, found, dataset)

def _register_writing(guest_app: typer.Typer) -> None:
    @guest_app.command("set")
    def guest_set(
        ctx: typer.Context,
        ref: str,
        key: str,
        value: str = typer.Argument(None, help="The value. Omit with --from-file."),
        dataset: str = typer.Option(datasets.DEFAULT_SET, "--dataset", "-d",
                                    help="Data set to write into; created if absent."),
        from_file: Path = typer.Option(None, "--from-file",
                                       help="Read the value from a file, or - for stdin."),
        description: str = typer.Option("", "--description",
                                        help="Set only when the data set is created."),
        host_access: str = typer.Option(None, "--host-access", help=_ACCESS_HELP),
        guest_access: str = typer.Option(None, "--guest-access", help=_ACCESS_HELP),
        omit_from_snapshot: bool = typer.Option(
            False, "--omit-from-snapshot",
            help="Do not carry this data set into snapshots or clones."),
    ) -> None:
        """Write one key into a data set the guest can read.

        The data set is created on first use with ``guest=READ_ONLY``, so the ordinary case
        needs no ceremony::

            vm guest set edge01 address 10.0.0.5/24

        A value with newlines, spaces or shell punctuation is the shell's business — quote
        it, or keep it in a file and use ``--from-file`` (``-`` reads stdin), which is the
        only way to be sure a multi-line value arrives as written.
        """
        from . import state_of

        state = state_of(ctx)
        datasets.check_access(*(a for a in (host_access, guest_access) if a))

        if from_file is not None:
            if value is not None:
                raise UsageError("give a value or --from-file, not both")
            text = sys.stdin.read() if str(from_file) == "-" else _read(from_file)
        elif value is None:
            raise UsageError("no value given",
                             hint=f"vm guest set {ref} {key} <value>   ·   --from-file f")
        else:
            text = value

        row = _resolve(state, ref)
        session = state.session()

        if state.dry_run:
            plan = {"dry_run": True, "action": "set", **_identity(row),
                    "dataset": dataset, "key": key, "bytes": len(text.encode())}
            if state.as_json:
                render.print_json(plan)
                return
            out = render.console()
            out.print()
            out.print(Padding(Text("would set", style="bold"), (0, 0, 1, 2)))
            render.step(out, "dataset", dataset, "created if it does not exist")
            render.step(out, "key", key, f"{len(text.encode())} bytes")
            out.print(Padding(Text("nothing was changed", style="muted"), (1, 0, 1, 2)))
            return

        item, what = datasets.ensure(session, row["moref"], dataset,
                                     description=description, host=host_access,
                                     guest=guest_access,
                                     omit_from_snapshot_and_clone=omit_from_snapshot or None)
        datasets.put(session, row["moref"], dataset, key, text)
        item = datasets.info(session, row["moref"], dataset)

        if state.as_json:
            render.print_json({**_identity(row), "dataset": dataset, "key": key,
                               "value": text, "bytes": len(text.encode()),
                               "dataset_state": what,
                               "guest_readable": item.guest_readable})
            return

        out = render.console()
        out.print()
        render.step(out, "dataset", dataset, what)
        render.step(out, "key", key, f"{len(text.encode())} bytes")
        render.step(out, "guest", item.guest,
                    "the guest can read this" if item.guest_readable
                    else "the guest is refused every entry", warn=not item.guest_readable)
        out.print()
        _warn_blind(out, datasets.guest_blind(item))
        if datasets.guest_blind(item):
            out.print()

    @guest_app.command("set-all")
    def guest_set_all(
        ctx: typer.Context,
        ref: str,
        pairs: list[str] = typer.Option(None, "--set", metavar="KEY=VALUE",
                                        help="One entry. Repeat for as many as you like."),
        from_json: Path = typer.Option(None, "--from-json", metavar="FILE",
                                       help='A flat {"key": "value"} object, or - for stdin.'),
        from_env_file: Path = typer.Option(None, "--from-env-file", metavar="FILE",
                                           help="KEY=value lines, or - for stdin."),
        dataset: str = typer.Option(datasets.DEFAULT_SET, "--dataset", "-d",
                                    help="Data set to write into; created if absent."),
        description: str = typer.Option("", "--description",
                                        help="Set only when the data set is created."),
        host_access: str = typer.Option(None, "--host-access", help=_ACCESS_HELP),
        guest_access: str = typer.Option(None, "--guest-access", help=_ACCESS_HELP),
        omit_from_snapshot: bool = typer.Option(
            False, "--omit-from-snapshot",
            help="Do not carry this data set into snapshots or clones."),
    ) -> None:
        """Write many entries in one command — the shape the feature exists for.

        Configuring a machine you cannot reach is never one key. It is an address, a
        netmask, a gateway, resolvers and a hostname, and they are only useful together, so
        they should arrive together:

            vm guest set-all edge01 --set address=10.0.0.5/24 --set gateway=10.0.0.1
            terraform output -json net | vm guest set-all edge01 --from-json -
            vm guest set-all edge01 --from-json base.json --set hostname=edge07
            vm guest set-all edge01 --from-env-file ./bootstrap.env --dry-run

        A script or a CI job already holds its answer as a JSON object, which is why that is
        the file shape: it can pipe one in rather than build a command line. The three
        sources combine and are applied in the order above — ``--from-json``, then
        ``--from-env-file``, then ``--set`` — so an override on the command line wins over
        the bundle it came with.

        Values are strings and are never coerced: a JSON number or a nested object is
        refused by name, because a data set stores nothing but strings and guessing an
        encoding on somebody's behalf is how a guest ends up parsing quotes off a value.

        There is no batch call in the API, so this is one round trip per key. Everything
        checkable is checked before the first one goes out, and a refusal from vCenter stops
        the run and names every key that never went — an appliance holding an address with
        no gateway is worse off than one holding nothing, because the first looks
        configured.

        **What it costs, measured against a lab vCenter:** about 13 keys a second, so 50
        keys take ~3 seconds and 200 take ~16. The spinner counts as it goes and names the
        key it is on, because a bundle of a few hundred is long enough that a still line
        cannot be told from a hung one.

        **The ceilings, bisected against a live vCenter rather than read:** a key is 4096
        bytes, a value is 1 MB exactly, a description is 4096 bytes — each accepted at the
        number and refused one byte over. vCenter's own answer to any of them is the same
        sentence and it names neither the field nor the size, so this refuses them here, by
        name, before anything is sent. Nothing caps the *total*: 40 MB went into one data
        set without complaint, and how much configuration belongs on a VM object is a
        judgement the API will not make for you.
        """
        from . import state_of

        state = state_of(ctx)
        datasets.check_access(*(a for a in (host_access, guest_access) if a))

        stdin_used = [flag for flag, path in (("--from-json", from_json),
                                              ("--from-env-file", from_env_file))
                      if path is not None and str(path) == "-"]
        if len(stdin_used) > 1:
            raise UsageError("only one source can read stdin",
                             detail=" and ".join(stdin_used) + " both asked for it")

        items = datasets.merge(
            datasets.entries_from_json(_source(from_json)) if from_json is not None else [],
            datasets.entries_from_env(_source(from_env_file))
            if from_env_file is not None else [],
            datasets.entries_from_pairs(pairs),
        )
        if not items:
            raise UsageError(
                "nothing to set",
                hint=f"vm guest set-all {ref} --set key=value   ·   --from-json f.json")

        # Before the VM is even resolved: a bundle that cannot be written is a bundle the
        # operator should hear about without a round trip having happened.
        datasets.check_entries(items)

        row = _resolve(state, ref)
        session = state.session()
        total = sum(len(value.encode()) for _key, value in items)

        if state.dry_run:
            _set_all_plan(state, row, dataset, items, total)
            return

        item, what = datasets.ensure(session, row["moref"], dataset,
                                     description=description, host=host_access,
                                     guest=guest_access,
                                     omit_from_snapshot_and_clone=omit_from_snapshot or None)
        with render.working(f"writing {len(items)} entries into {dataset}",
                            quiet=state.as_json) as say:
            results = datasets.put_many(
                session, row["moref"], dataset, items,
                # One round trip per key, so the count is the only thing that says the
                # command is still moving. The key is on the line too: when a bundle stops,
                # the name it stopped on is the first thing worth knowing.
                progress=lambda done, total, key:
                    say(f"writing {dataset} · {done + 1}/{total} · {key}"))
        item = datasets.info(session, row["moref"], dataset)
        failed = [r for r in results if not r.ok]

        if state.as_json:
            render.print_json({**_identity(row), "dataset": dataset, "dataset_state": what,
                               "guest_readable": item.guest_readable,
                               "written": sum(1 for r in results if r.ok),
                               "results": [r.as_json() for r in results]})
        else:
            _set_all_report(row, dataset, what, item, results)
        if failed:
            # Exit non-zero on a partial write, so a CI job that pipes a bundle in does not
            # go on to boot the appliance. The report above has already named every key.
            raise TaskFailed(
                f"{len(failed)} of {len(results)} entries were not written to {dataset}",
                detail=failed[0].error if failed[0].error != "not attempted" else None,
                hint=f"zcli-vsphere vm guest get-all {row['name']} -d {dataset}")

    @guest_app.command("delete")
    def guest_delete(
        ctx: typer.Context,
        ref: str,
        key: str = typer.Argument(None, help="Omit to delete the whole data set."),
        dataset: str = typer.Option(datasets.DEFAULT_SET, "--dataset", "-d",
                                    help="Which data set."),
        yes: bool = typer.Option(False, "-y", "--yes"),
    ) -> None:
        """Delete one entry, or a whole data set.

        Destructive in a way that is easy to underestimate: something inside a guest may be
        reading this at boot, and there is no undo and no snapshot of it. Both forms confirm
        and list what is about to go, and ``--dry-run`` prints the plan without touching it.
        """
        from . import state_of

        state = state_of(ctx)
        session = state.session()
        row = _resolve(state, ref)

        whole = key is None
        # Read before destroying: the confirmation has to name what is actually there, not
        # what was asked for. A typo'd data set name should report "no such data set"
        # rather than prompt to delete something that does not exist.
        item = datasets.info(session, row["moref"], dataset)
        going = item.keys if whole else [key]
        if not whole and key not in item.keys:
            from ..errors import NotFound

            raise NotFound(f"no key {key} in {dataset}",
                           near=item.keys,
                           hint=f"zcli-vsphere vm guest get-all {row['name']}")

        if state.dry_run:
            _delete_plan(state, row, dataset, going, whole)
            return

        if not (state.yes or yes):
            _confirm_delete(row, dataset, going, whole)

        if whole:
            datasets.delete_set(session, row["moref"], dataset)
        else:
            datasets.delete(session, row["moref"], dataset, key)

        if state.as_json:
            render.print_json({**_identity(row), "dataset": dataset, "deleted": going,
                               "data_set_removed": whole})
            return

        out = render.console()
        out.print()
        for name in going:
            render.step(out, "deleted", f"{dataset}/{name}", "")
        if whole:
            render.step(out, "deleted", dataset, "the data set itself")
        out.print()


def _source(path: Path) -> str:
    """A bundle's text, from a file or from stdin. `-` is stdin, as it is on `set`."""
    return sys.stdin.read() if str(path) == "-" else _read(path)


def _read(path: Path) -> str:
    """A value out of a file, whole and undecoded.

    Read as text and never stripped: a trailing newline is part of a value somebody may be
    matching on exactly, and a file is how a multi-line value gets here in the first place.
    """
    if not path.exists():
        raise UsageError(f"no such file: {path}")
    try:
        return path.read_text()
    except UnicodeDecodeError as exc:
        raise UsageError(f"{path} is not text",
                         detail="a data set entry is a string; binary has to be encoded "
                                "(base64) before it can be one") from exc
