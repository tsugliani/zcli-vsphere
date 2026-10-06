"""Every published release on this thing's line, and what each one actually says.

The detail page answers one question — *is there something newer* — in one line, and it
should stay that size. Everything past that is a different job: which releases, published
when, what each is called in a patch baseline, and where to read about it. That was a
`space` toggle expanding a block inside a page about something else, which is how a page
ends up with two subjects.

So it is a pane, opened from the actions list on a vCenter or a host. The running build is
in it too, not just the newer ones: "am I four behind" and "what am I on" are asked in the
same breath, and a list that starts above your own version makes you find it elsewhere.

Every field the feed carried is shown for the selected release, verbatim. Virten adds
fields from time to time and this tool should not need a release to display them — and the
fields it does not model are often the useful ones: `patchRelease` goes into a baseline,
`imageProfile` into `esxcli software profile update`.
"""

from __future__ import annotations

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Static

from .. import lifecycle, theme
from ..errors import fault_text
from .widgets import PaneBar, pane_hints, pane_title, wait_begin, wait_end, waiting

# A field worth reading in full rather than as a name. The URL is the point of the pane.
LONG = ("releaseNotes",)


class ReleaseScreen(ModalScreen[None]):
    """The release line for one vCenter or host: what is running, and what is newer."""

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        Binding("enter", "open_browser", "open", show=False),
        Binding("ctrl+y", "copy", "copy", show=False),
        Binding("r", "refresh", "refresh", show=False),
    ]

    def __init__(self, row: dict):
        super().__init__()
        self.row = row
        self.product = "vcenter" if row.get("tag") == "vc" else "esxi"
        self.releases: list[lifecycle.Release] = []
        self.running_build: int | None = None
        self.cursor = 0
        self.note: str | None = None
        self.busy = False

    def compose(self) -> ComposeResult:
        with Vertical(id="releases", classes="pane-modal"):
            yield PaneBar(pane_title(self._title()), id="releases-title",
                          classes="pane-title")
            body = VerticalScroll(Static(id="releases-list"), id="releases-body",
                                  classes="pane-body")
            body.can_focus = False
            yield body
            yield PaneBar(self._hints(), id="releases-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self._gather()
        self._paint()
        # Again once the pane has been laid out. The first paint happens before it has a
        # width, so anything measured against it — the URL cut to the room on the line —
        # is measured against zero, and that frame is the one that stays on screen until
        # something else moves.
        self.call_after_refresh(self._paint)

    # ── the list ─────────────────────────────────────────────────────────────

    def _gather(self) -> None:
        """The running build and everything published on its line, newest first.

        Read from the object rather than from an `Update`: `newer()` answers *nothing* on
        a vCenter that is fully patched, which is the one whose release line you are most
        likely reading — and a pane that forgot which build it was on because there was
        nothing newer would be exactly backwards.
        """
        feed = lifecycle.cached(self.product)
        self.running_build, version = _running(self.row)
        line = lifecycle.line_of(version)
        if not line and self.running_build is not None:
            running = feed.releases.get(self.running_build)
            line = running.line if running else ""

        # Only what is newer, plus the build it is on as the bottom of the list. The full
        # line is a product's entire patch history — thirty-six releases for an 8.0 host —
        # and none of it below the running build is a decision anybody is making. The
        # running one stays because it is the boundary the rest are measured from.
        #
        # Newer by update train first and build second, never by build alone: ESXi 8.0
        # U2e carries a higher build than 8.0 U3c and shipped months later, and offering
        # it to a U3 host is offering a downgrade.
        known = feed.releases.get(self.running_build)
        here = ((known.update if known else lifecycle.update_of(version)),
                self.running_build or 0)
        on_line = [r for r in feed.releases.values()
                   if (not line or r.line == line)
                   and (self.running_build is None or (r.update, r.build) >= here)]
        if self.running_build is not None and self.running_build not in feed.releases:
            # A build the feed does not carry is not an error to hide: an OEM image, a
            # build older than the feed keeps, or a feed that has not been fetched since
            # it shipped. The pane's first job is "what am I on", so it says so and lets
            # the rest of the list explain itself.
            on_line.append(lifecycle.Release(
                build=self.running_build, line=line or "",
                name=f"build {self.running_build}", version=version, date="",
                fields=(("build", str(self.running_build)),
                        ("version", version),
                        ("note", "this build is not in the virten feed"))))
        # Newest first, by the same key: the reason to open this is almost always the
        # newest one, and a list that puts it at the bottom is a list you scroll before
        # you can read.
        self.releases = sorted(on_line, key=lambda r: (r.update, r.build), reverse=True)
        self.cursor = min(self.cursor, max(0, len(self.releases) - 1))

    @property
    def selected(self) -> lifecycle.Release | None:
        return self.releases[self.cursor] if self.releases else None

    # ── painting ─────────────────────────────────────────────────────────────

    def _title(self) -> str:
        name = self.row.get("name", "?")
        product = "vCenter" if self.product == "vcenter" else "ESXi"
        return f"{name} · {product} releases"

    def _hints(self) -> Text:
        if self.busy:
            return pane_hints(("", "fetching…"))
        return pane_hints(("⏎", "open release notes"), ("↑↓", "move"), ("^Y", "copy"),
                          ("r", "refresh"), ("q/esc", "close"))

    def _paint(self) -> None:
        self.query_one("#releases-title", PaneBar).update(pane_title(self._title()))
        self.query_one("#releases-list", Static).update(self._body())
        self.call_after_refresh(self._follow_cursor)

    def _pane_width(self) -> int:
        """How wide the pane is, once it has been laid out.

        Zero before that, and a value measured against zero is why this is a method with
        a comment rather than an expression: the caller falls back to the screen, which is
        the only other bound there is.
        """
        return self.query_one("#releases").size.width or self.size.width

    def _follow_cursor(self) -> None:
        try:
            body = self.query_one("#releases-body", VerticalScroll)
        except Exception:  # noqa: BLE001 - painted before the pane finished mounting
            return
        top = body.scroll_offset.y
        height = max(1, body.size.height)
        if self.cursor < top:
            body.scroll_to(y=self.cursor, animate=False)
        elif self.cursor >= top + height:
            body.scroll_to(y=self.cursor - height + 1, animate=False)

    def _body(self) -> Text:
        if self.busy:
            out = Text("\n  ")
            out.append_text(waiting("fetching from virten.net"))
            out.append("\n")
            return out
        if not self.releases:
            # Named, not merely absent. This used to fetch as the pane opened, on the
            # argument that opening it is as clear a request as pressing a key — which is
            # true enough, and still not what this module promises. `lifecycle` opens by
            # saying nothing is fetched behind your back and that fetching is something you
            # ask for, and a promise of that shape is worth being exactly true: an operator
            # on an air-gapped box should not have a pane reach the internet because they
            # looked at it. So the pane says what it has, what would get more, and which
            # key does it.
            return Text(f"\n  {self.note or 'no release data — r fetches it from '
                                            'virten.net'}\n", style=theme.MUTED)
        if len(self.releases) == 1 and self.releases[0].build == self.running_build:
            # The good outcome, said out loud. A pane holding one row and no explanation
            # reads as a pane that failed to load.
            out = Text("\n   nothing newer on this line — this is the current release\n\n",
                       style=theme.GREEN)
            out.append_text(self._detail())
            return out

        out = Text()
        width = max(len(r.name) for r in self.releases)
        for index, release in enumerate(self.releases):
            selected = index == self.cursor
            running = release.build == self.running_build
            newer = self.running_build is not None and release.build > self.running_build
            out.append(f" {theme.CURSOR if selected else ' '} ", style=theme.AMBER)
            # Three states down one column: what you are on, what you could be on, and
            # what is behind you. Colour alone would carry it; the mark carries it on a
            # terminal without colour and in a snapshot.
            mark = "●" if running else ("↑" if newer else " ")
            out.append(f"{mark} ", style=theme.GREEN if running else
                       (theme.UPDATE if newer else theme.LINE))
            out.append(f"{release.name:<{width}}  ",
                       style=theme.INK if running or selected else theme.MUTED)
            # The build number in the blue every build number in this tool is written in
            # — `updates` colours both ends of its comparison that way — rather than in the
            # ink the names use or the grey of the line. It is the thing you match against
            # what `vm info` and vCenter itself report, so it is read on every row rather
            # than glanced past, and it is one kind of value wherever it appears.
            out.append(f"{release.build:<10}", style=theme.BLUE)
            out.append(release.date, style=theme.MUTED)
            out.append("\n")
        out.append("\n")
        out.append_text(self._detail())
        return out

    def _detail(self) -> Text:
        """Every field the feed carried for the selected release, verbatim."""
        release = self.selected
        out = Text()
        if release is None:
            return out
        fields = list(release.fields) or _fallback_fields(release)
        width = max(len(key) for key, _value in fields)
        # A release-notes URL is 140 characters. Left whole it ran past the pane and took
        # the alignment of everything above it with it — so it is cut to the room on the
        # line, from the middle: the host says whose documentation it is and the last
        # segment says which release, and the part in between is the part nobody reads.
        # Nothing is lost — `⏎` opens it and `^Y` copies it in full.
        room = max(24, self._pane_width() - width - 10)
        for key, value in fields:
            # The label grey the rest of the app uses for field names. `theme.LINE` is
            # the colour of a rule, not of text, and a field name drawn in it is the same
            # near-black the build number was reported for.
            out.append(f"   {key:<{width}}  ", style=theme.MUTED)
            out.append(_fit(value, room), style=theme.AMBER if key in LONG else theme.INK)
            out.append("\n")
        # Said where the operator is about to press `o`, and only where it changes what
        # they will get. The ESXi feed carries no link at all, so two of these three are
        # this tool's work rather than the feed's, and a link that turns out to be about
        # the product should say so before it is clicked rather than after.
        note = {
            "derived": "   notes url worked out from Broadcom's own structure — the feed "
                       "carries none for ESXi",
            "history": "   no per-release notes for this one — `o` opens the build "
                       "history",
        }.get(release.notes_source)
        if note:
            out.append(f"\n{note}\n", style=theme.MUTED)
        return out

    # ── acting ───────────────────────────────────────────────────────────────

    def _move(self, by: int) -> None:
        if not self.releases:
            return
        self.cursor = max(0, min(self.cursor + by, len(self.releases) - 1))
        self._paint()

    def action_next(self) -> None:
        self._move(1)

    def action_prev(self) -> None:
        self._move(-1)

    def action_open_browser(self) -> None:
        """Hand the notes to a browser, or say why there is none to hand it to."""
        import os
        import webbrowser

        release = self.selected
        if release is None:
            return
        if os.environ.get("SSH_CONNECTION"):
            # The same rule the console-links pane follows: over SSH `webbrowser` would
            # succeed by launching a text browser on the far end, which is not what
            # anybody meant by "open it".
            self.notify("no local browser over SSH   [^y to copy the url, then paste it "
                        "locally]", severity="warning")
            return
        webbrowser.open(release.notes_url)
        self.notify(f"opened {release.notes_url}")

    def action_copy(self) -> None:
        from .detail import CopyScreen

        release = self.selected
        if release is None:
            return
        self.app.push_screen(CopyScreen(f"{release.name}",
                                        lifecycle.release_copyables(release)))

    def action_refresh(self) -> None:
        """Fetch the feed. The one thing here that goes to the network."""
        if self.busy:
            return
        self.busy = True
        wait_begin(self, self._paint)
        self._paint()
        self._fetch()

    @work(thread=True, exclusive=True, group="releases")
    def _fetch(self) -> None:
        try:
            feed = lifecycle.refresh(self.product)
            note = f"{len(feed.releases)} {self.product} releases from virten.net"
        except Exception as exc:  # noqa: BLE001 - a feed we could not reach is reported
            note = fault_text(exc)
        self.app.call_from_thread(self._fetched, note)

    def _fetched(self, note: str) -> None:
        self.busy = False
        wait_end(self)
        self.note = note
        self._gather()
        self._paint()
        self.notify(note)

    def action_close(self) -> None:
        self.dismiss(None)


def _fit(value: str, room: int) -> str:
    """A value cut to the space on the line, keeping the parts that identify it.

    For a URL that means the host, whole, and then as much of the tail as fits: on a
    narrow pane a plain middle cut left `https://techdoc…tes.html`, which says neither
    whose documentation it is nor which page. The host is the one part worth guaranteeing
    — it is what tells you the link goes to Broadcom rather than to virten — and the last
    segment is what names the release.

    Anything else is cut from the middle, where the least information is.
    """
    if len(value) <= room:
        return value
    keep = room - 1
    scheme, sep, rest = value.partition("://")
    if sep:
        host, slash, path = rest.partition("/")
        # The scheme is the first thing to go when space is short: every one of these is
        # https, so it carries no information, and dropping it buys eight characters of
        # the part that does.
        for prefix in (f"{scheme}://{host}{slash}", f"{host}{slash}"):
            if len(prefix) + 8 <= keep:
                return f"{prefix}…{path[-(keep - len(prefix)):]}"
    head = keep * 2 // 3
    return f"{value[:head]}…{value[-(keep - head):]}"


def _running(row: dict) -> tuple[int | None, str]:
    """What this object is running: its build and its version.

    Both spellings, because the two rows are collected by different code — a host carries
    `config.product.*` from the property collector, the vCenter carries `about.*` built
    from the session — and this pane is opened on either.
    """
    build = row.get("config.product.build") or row.get("about.build")
    version = row.get("config.product.version") or row.get("about.version") or ""
    try:
        return int(build), version
    except (TypeError, ValueError):
        return None, version


def _fallback_fields(release: lifecycle.Release) -> list[tuple[str, str]]:
    """What to show for a feed cached before the raw fields were kept.

    A pane that showed nothing until the operator pressed refresh would be blaming them
    for an upgrade they did not know about.
    """
    pairs = [("build", str(release.build)), ("release", release.name),
             ("line", release.line), ("version", release.version),
             ("released", release.date)]
    if release.profile:
        pairs.append(("imageProfile", release.profile))
    if release.patch:
        pairs.append(("patchRelease", release.patch))
    if release.notes:
        pairs.append(("releaseNotes", release.notes))
    return [(key, value) for key, value in pairs if value]
