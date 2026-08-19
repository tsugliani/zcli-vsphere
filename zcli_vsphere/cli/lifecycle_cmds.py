"""``zcli-vsphere updates`` — newer builds, on each thing's own release line.

The CLI half of the TUI's Updates pane, and the same refusal: a 7.0 host is told about
7.0 U3w and never about 8.0, because "there is a newer major version" is not an update,
it is a project.

Nothing here changes anything. There is no ``--apply``, and there will not be one.
"""

from __future__ import annotations

import typer
from rich.padding import Padding
from rich.text import Text

from .. import lifecycle, render, theme


def updates_cmd(
    ctx: typer.Context,
    refresh: bool = typer.Option(
        False, "--refresh", help="Fetch the release feeds from virten.net first."),
    behind_only: bool = typer.Option(
        False, "--behind", help="Only what has a newer build available."),
    notes: bool = typer.Option(
        False, "--notes", help="Print where to read about each available build."),
    everywhere: bool = typer.Option(
        False, "--all-envs",
        help="Every registered environment, live. -e a,b names a subset instead. "
             "Also accepted before the command."),
) -> None:
    """What newer builds exist for this vCenter and its hosts, within their release lines.

    Read from a cached copy of the Virten community release feeds. ``--refresh`` is the
    only thing here that goes to the network — without it this command works offline, and
    says how old the data it used is.
    """
    from . import state_of

    state = state_of(ctx)
    out = render.console()

    if refresh:
        with render.working("fetching release data", quiet=state.as_json):
            lifecycle.refresh_all()

    feeds = {product: lifecycle.load(product) for product in lifecycle.FEEDS}

    from .. import inventory
    from .across import across, report_unreachable

    def gather(session):
        """One environment's vCenter and hosts, against the release lines they are on."""
        found = []
        about = lifecycle.about_of(session)
        if about is not None:
            found.append(_row("vCenter", session.env.host,
                              getattr(about, "version", ""), getattr(about, "build", ""),
                              lifecycle.for_session(feeds["vcenter"], session),
                              feeds["vcenter"]))
        for host in inventory.rows_for(session, "h"):
            found.append(_row("ESXi", host.get("name", "?"),
                              host.get("config.product.version", ""),
                              host.get("config.product.build", ""),
                              lifecycle.for_host(feeds["esxi"], host),
                              feeds["esxi"]))
        return found, len(found)

    # `-e a,b` and `--all-envs` mean here what they mean on every listing. This command
    # answered for one environment whichever was asked for, which is the worst of the
    # three possible behaviours: it looked like it had answered.
    names = state.env_names(everywhere)
    rows, _total, unreachable = across(state, names, gather)
    envs = len(names) > 1

    if behind_only:
        rows = [r for r in rows if r["available"]]

    if state.as_json:
        render.print_json(rows)
        return

    known = [f for f in feeds.values() if f]
    if not known:
        out.print()
        out.print(Padding(Text("no release data cached — run with --refresh", style="warn"),
                          (0, 0, 1, 2)))
        return

    out.print()
    width = max([3, *(len(row.get("_env", "")) for row in rows)]) if envs else 0
    for row in rows:
        line = Text("  ")
        if envs:
            line.append(f"{row.get('_env', ''):<{width + 2}}", style="accent")
        # Padded two wider than it truncates, so a name of exactly the maximum length
        # still has a gap after it: `vcsa.lab-a.examplevCenter` was one row of
        # this listing, read off a real vCenter.
        line.append(f"{row['name']:<28.26}", style="ink")
        line.append(f"{row['kind']:<9}", style="muted")
        line.append(f"{row['version']:<9}{row['build']:<11}", style="muted")
        line.append(f"{_without_product(row['running'] or ''):<14.14}", style="muted")
        if row["available"]:
            line.append(f"{theme.UP} ", style="ok")
            # Also without the product name, so the build you are on and the build on
            # offer are written the same way and can be read as one comparison.
            line.append(f"{_without_product(row['available']):<14.14}  ", style="ok")
            # No `build` label: the column to its left is a build number too, and the row
            # was running past a hundred and twenty columns to say the word twice.
            line.append(f"{row['available_build']}", style="muted")
            if row["behind"] > 1:
                line.append(f"   {row['behind']} behind", style="muted")
        else:
            line.append(f"{theme.OK} newest on its line", style="muted")
        out.print(line)
        if notes and row["notes_url"]:
            # Indented under the thing it is about, because a column of URLs is a column
            # nothing else fits beside — and half of them are a hundred characters.
            label = "notes" if row["notes_are_specific"] else "builds"
            out.print(Padding(Text(f"{label}  {row['notes_url']}", style="muted"),
                              (0, 0, 0, 6)))
            if row["image_profile"]:
                out.print(Padding(Text(f"esxcli  {row['image_profile']}", style="muted"),
                                  (0, 0, 0, 6)))

    oldest = max(known, key=lambda f: f.age)
    behind = sum(1 for r in rows if r["available"])
    note = Text()
    note.append(f"{behind} behind" if behind else "everything is on its newest build",
                style="warn" if behind else "ok")
    note.append(f"   ·   release data {oldest.age_text()}"
                f"{'  (stale)' if not oldest.fresh() else ''}   ·   virten.net",
                style="muted")
    out.print()
    out.print(Padding(note, (0, 0, 1, 2)))
    report_unreachable(unreachable)


def _running_name(feed, build) -> str:
    """What the build somebody is *on* is called.

    `8.0.3 · 24414501` is what vCenter reports and not what anybody says out loud: the
    answer to "which one am I running" is "8.0 Update 3e". The listing named the release
    it was offering and left the release you have as a number, so the two ends of the
    comparison were written in different languages.
    """
    try:
        # `getattr`, because a feed that could not be loaded is still a feed as far as this
        # listing is concerned: the row says what is running either way, and the name is
        # the part that goes missing.
        release = (getattr(feed, "releases", None) or {}).get(int(build))
    except (TypeError, ValueError):
        return ""
    if not release:
        # A build the feed has never heard of: a nightly, or newer than the cached data.
        # Empty rather than a guess — the row already says how old the data is.
        return ""
    return release.name


def _without_product(name: str) -> str:
    """`ESXi 8.0 Update 3j` → `8.0 Update 3j`, for a row whose second column says ESXi.

    Display only: `--json` keeps the feed's own name, because a script comparing against
    VMware's release names should get VMware's release names.
    """
    for prefix in ("VMware vCenter Server ", "vCenter Server ", "VMware ESXi ", "ESXi "):
        if name.startswith(prefix):
            return name[len(prefix):]
    return name


def _row(kind: str, name: str, version: str, build, update, feed=None) -> dict:
    """One line, shaped so ``--json`` and the printed form cannot drift apart."""
    return {
        "kind": kind,
        "name": name,
        "version": version,
        "build": str(build or ""),
        # What the running build is called, when the feed knows it. Empty for a build the
        # feed has never heard of — a nightly, or a release newer than the cached data.
        "running": _running_name(feed, build) if feed is not None else "",
        "line": lifecycle.line_of(version),
        # None rather than a sentence, because a script asking "is anything available"
        # should test for a value, not parse "newest on its line".
        "available": update.latest.name if update else None,
        "available_build": update.latest.build if update else None,
        "available_date": update.latest.date if update else None,
        "behind": update.behind if update else 0,
        # Always in the payload, never conditional on a flag: a script that has to pass
        # `--notes` to learn where the notes are is a script that will not.
        "notes_url": update.latest.notes_url if update else None,
        "notes_are_specific": bool(update and update.latest.notes_are_specific),
        "image_profile": (update.latest.profile or None) if update else None,
        "patch_release": (update.latest.patch or None) if update else None,
    }


def register(parent: typer.Typer) -> None:
    parent.command("updates")(updates_cmd)
