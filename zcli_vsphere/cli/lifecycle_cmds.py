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
    widths = _widths(rows)
    for row in rows:
        out.print(_line(row, width if envs else None, widths))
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


def _spell_out(name: str) -> str:
    """`8.0 U3j` → `8.0 Update 3j`.

    The two feeds write the same thing two ways — the vCenter feed abbreviates, the ESXi
    one does not — so a listing carrying both had two spellings in one column, which reads
    as two different kinds of release. Display only; `--json` keeps each feed's own name.
    """
    import re

    return re.sub(r"\bU(?=\d)", "Update ", name)


def _release_cell(name: str, build, style: str, fallback: str = "") -> Text:
    """`8.0 Update 3c(24414501)` — the release and the build it is, as one value.

    They were two columns with a bare `8.0.3` between them, and reading "what am I on"
    meant reading across three. The name is the thing you say out loud and the build is the
    thing you match against vCenter, so they belong to each other; the build keeps the blue
    every build number in this tool is written in.

    A build the feed has never heard of — a nightly, or a 9.1 release newer than the
    cached data — falls back to the version vCenter reports, so the row still says which
    line it is on rather than showing a bare number that reads as missing data.
    """
    out = Text()
    name = _spell_out(_without_product(name or "")) or fallback
    if not name:
        out.append(str(build or ""), style=theme.BLUE)
        return out
    out.append(name, style=style)
    out.append("(", style=theme.MUTED)
    out.append(str(build or ""), style=theme.BLUE)
    out.append(")", style=theme.MUTED)
    return out


def _line(row: dict, env_width: int | None, widths: dict) -> Text:
    """One printed row. Extracted so its colours can be read by a test rather than by eye.

    The two ends of the comparison are written the same way — release name and build,
    together — so the row reads as "this, and this instead" rather than as five columns of
    numbers to line up by eye.
    """
    line = Text("  ")
    if env_width is not None:
        line.append(f"{row.get('_env', ''):<{env_width + 2}}", style="accent")
    # Padded two wider than it truncates, so a name of exactly the maximum length still
    # has a gap after it: a provider's vCenter, named after the host it runs on, is
    # exactly 26 characters and printed as `…examplevCenter` — one row of this listing,
    # read off a real vCenter.
    line.append(f"{row['name']:<28.26}", style="ink")
    line.append(f"{row['kind']:<9}", style="muted")

    running = _release_cell(row["running"], row["build"], "ink", row["version"])
    line.append_text(running)
    line.append(" " * max(3, widths["running"] - len(running.plain) + 3))

    if not row["available"]:
        # Said in the same column the arrow uses, so up-to-date and behind read as two
        # answers to one question rather than as a mark and a sentence.
        line.append(f"{theme.OK} Up to date", style="ok")
        return line

    line.append(f"{theme.UP} ", style="ok")
    line.append_text(_release_cell(row["available"], row["available_build"], theme.GREEN))
    if row["behind"]:
        pad = max(3, widths["available"] -
                  len(_release_cell(row["available"], row["available_build"], "").plain) + 3)
        line.append(" " * pad)
        # How far behind, in a colour that says how far, and right-aligned so a column of
        # them can be compared without reading each one. A column of identical grey made
        # "4 behind" and "13 behind" look like the same news.
        line.append(f"{row['behind']:>2} behind",
                    style=theme.behind_colour(row["behind"]))
    return line


def _widths(rows: list[dict]) -> dict:
    """How wide the two release cells have to be for this listing."""
    running = [len(_release_cell(r["running"], r["build"], "", r["version"]).plain)
               for r in rows]
    available = [len(_release_cell(r["available"], r["available_build"], "").plain)
                 for r in rows if r["available"]]
    return {"running": max([0, *running]), "available": max([0, *available])}


def _running_name(feed, build) -> str:
    """What the build somebody is *on* is called.

    `8.0.3 · 24414501` is what vCenter reports and not what anybody says out loud: the
    answer to "which one am I running" is "8.0 Update 3e". The listing named the release it
    was offering and left the release you have as a number, so the two ends of the
    comparison were written in different languages.

    Through `lifecycle.running`, which the host page has used for this since it was
    written — the name was already being looked up one surface over. Empty for a build the
    feed has never heard of: a nightly, or newer than the cached data.
    """
    release = lifecycle.running(feed, build)
    return release.name if release else ""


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
