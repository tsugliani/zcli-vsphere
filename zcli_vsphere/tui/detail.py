"""The full view of one object: everything known about it, and everything you can do to it.

Reached with <kbd>Enter</kbd> from the explorer or any list. Two panes — information on the
left, actions on the right — because the question "what is this?" and the question "what
can I do about it?" are usually asked together.

Actions come from :mod:`zcli_vsphere.tui.actions`, so this screen never knows what a VM or
a host specifically supports.
"""

from __future__ import annotations

import contextlib
import json
import textwrap

from pyVmomi import vim
from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Input, Static

from .. import config, hostinfo, inventory, metrics, ops, render, telemetry, theme
from .. import storage as storage_mod
from ..errors import fault_text
from ..log import mod
from ..objects import FIT_MAX as NAME_MAX
from ..objects import (
    TYPES,
    human_bytes,
    shares_text,
    vm_consumed_pct,
    vm_cpu_pct,
    vm_mem_pct,
)
from . import actions as action_table
from .deploy import DeployRunner
from .resilient import guarded
from .widgets import (
    HeaderBar,
    KeyHints,
    PaneBar,
    checkbox,
    chips,
    key_hint,
    pane_hints,
    pane_title,
    solid_chip,
    type_marker,
)

log = mod("detail")

GB = 1024**3

# Terminal width below which the action pane goes compact. An 80-column terminal gave the
# information pane 38 cells, which is not enough for a table with a label column; the
# actions are a keyed list and lose far less by narrowing. The cut sits under 100 because
# everything fits in the 56 cells a standard terminal leaves, so that layout is unchanged.
NARROW_TERMINAL = 90
COMPACT_ACTIONS = 24

# Fallback only: #actionpane's width from style.tcss, plus both pane borders and the info
# pane's scrollbar. The first version of this number was one cell short at every terminal
# size — arithmetic about someone else's layout is always worth about that much — and it
# was corrected against the measurement, so the estimate and the widget now agree.
_PANE_OVERHEAD = 44


def info_width(screen_width: int) -> int:
    """Estimated content width of the information pane, from the terminal width.

    Used only before the first layout, when the widget has no size yet. Prefer
    :meth:`DetailScreen.content_width`, which asks the widget.
    """
    overhead = _PANE_OVERHEAD - (40 - COMPACT_ACTIONS) if screen_width < NARROW_TERMINAL \
        else _PANE_OVERHEAD
    return max(30, screen_width - overhead)


# Column widths for the per-host cluster table: bar, percentage, and for memory the
# absolute GB alongside it.
# What sits beside a bar in a section row and cannot be given to it: the label column, the
# section indent, the percentage, and the figures that follow. Two shapes cover every row
# on these pages — one with trailing figures, one without.
# "  62%  " between a bar and the figures that follow it, and the three cells the section
# renderer puts in front of a full-width row.
PCT_CELL = 7
SECTION_INDENT = 3

# What each kind of storage-policy fact looks like. FTT is the one an operator scans for,
# so it takes the accent; the level it implies sits beside it in the informational hue;
# a rule that trades away a guarantee is warned about rather than listed.
POLICY_COLOURS = {"ftt": theme.AMBER, "raid": theme.BLUE, "plain": theme.MUTED,
                  "warn": theme.ORANGE}

# The label column _sections gives a row that has one: its floor of fourteen plus the two
# cells of gutter. Sections whose labels run longer measure their own; the utilisation
# blocks that use this one do not.
LABEL = 16

# A row of label · bar · percentage and nothing after it. Both earlier guesses at this
# number were a cell or two short, which is how the bar ended up one cell over the pane.
BARE_RESERVE = SECTION_INDENT + LABEL + len(" 100%")

# Everything in a per-host cell that is not the bar: the percentage and its gutter, plus
# the "123G" a memory cell carries. Column width is one of these plus the bar.
CPU_FIGURES = 6
MEM_FIGURES = 11
NET_COL = 9


# A blank label means "full width, this row does its own alignment" — the topology diagram
# and the attached-VM lists rely on it. A label of one space is the other case: a value
# continued onto another line, which should sit under the value column above it.
CONTINUED = " "


def _pct(part: float, whole: float) -> float:
    return 0.0 if not whole else max(0.0, min(100.0, part / whole * 100))


def _rate(kbps: float) -> str:
    """Throughput in the unit that shows it. A busy-enough guest doing 10 KB/s reads as
    ``0.01 MB/s``, which is indistinguishable from idle at a glance."""
    if kbps >= 1024:
        return f"{kbps / 1024:.2f} MB/s"
    return f"{kbps:.0f} KB/s"


def _bar_cell(pct: float, suffix: str = "", bar_width: int = 6, pad: int = 0,
              colour: str = "") -> Text:
    """A bar and its percentage as a fixed-width table cell, with no label of its own.

    Used where a column header names the metric, so repeating it on every row would be
    thirteen wasted cells per host and one more thing between the eye and the numbers.

    ``colour`` opts out of the usage gradient, for a column where a high number is the
    normal state rather than a warning — consumed memory being the case that matters.
    """
    out = Text()
    # Three digits is all a percentage needs, and the cell it saves becomes the gutter
    # between this column and the next.
    out.append(theme.bar_pct(pct, bar_width), style=colour or theme.gradient(pct))
    if suffix:
        out.append(f" {suffix:>4}", style=theme.MUTED)
    if pad:
        out.append(" " * max(1, pad - out.cell_len))
    return out


def _gauge(label: str, pct: float, suffix: str = "", width: int = 6) -> Text:
    """One labelled bar, coloured by the shared usage gradient.

    Three of these sit side by side on a host row, so it is deliberately narrow: the
    comparison being made is between hosts down the column, not between metrics across it.
    """
    out = Text(f"{label} ", style=theme.MUTED)
    out.append(theme.bar_pct(pct, width), style=theme.gradient(pct))
    if suffix:
        out.append(f" {suffix:>4}", style=theme.MUTED)
    out.append("  ")
    return out


def address_silence(vm, guest, tools_running: bool) -> tuple[str, str | None]:
    """Why there are no addresses to show, in the terms the operator can act on.

    Three different situations that look identical as a blank line: nobody to ask, nobody
    listening, and nothing to say. The last one is the interesting case — a VM with a
    connected adapter whose guest reports no interface at all is a guest whose networking
    did not come up, and that is worth seeing on the page rather than discovering later.
    """
    if not tools_running:
        return "unknown — VMware Tools is not running", theme.MUTED
    try:
        adapters = list(ops.nics(vm))
    except Exception:  # noqa: BLE001 - the page must not die for a device list
        adapters = []
    if not adapters:
        return "none — this VM has no network adapter", theme.MUTED
    if not any(bool(d.connectable and d.connectable.connected) for d in adapters):
        return "none — every adapter is disconnected", theme.ORANGE
    return "none reported by the guest — interface down, or waiting on DHCP", theme.ORANGE


def guest_addresses(guest) -> list[tuple[str, str]]:
    """Every address VMware Tools reports, with the interface it is on.

    Two sources, because guests differ: `ipConfig` carries the prefix length and the
    state, and is what a modern open-vm-tools fills in — but a guest that reports only
    the flat `ipAddress` list had nothing on screen at all, which is the report this
    exists for. The flat list is read as a fallback per NIC rather than as a replacement,
    so nothing is shown twice.

    `guest.ipAddress` is appended last when it is in neither: vCenter picks a primary from
    what Tools sent, and an address it knows about that no NIC claimed is worth showing
    rather than dropping on a technicality.
    """
    out: list[tuple[str, str]] = []
    seen: set[str] = set()

    for nic in (getattr(guest, "net", None) or []):
        where = nic.network or nic.macAddress or ""
        configured = [(f"{a.ipAddress}/{a.prefixLength}", a.ipAddress)
                      for a in (nic.ipConfig.ipAddress if nic.ipConfig else [])]
        if not configured:
            configured = [(address, address) for address in (nic.ipAddress or [])]
        for shown, bare in configured:
            if bare in seen:
                continue
            seen.add(bare)
            out.append((shown, where))

    primary = getattr(guest, "ipAddress", None)
    if primary and primary not in seen:
        out.append((primary, ""))
    return out


def _action_note(action, usable: bool, limit: int = 0) -> tuple[str, str]:
    """What follows an action's name: why it cannot run, or what running it means.

    Shared by the pane on `x` and the list the detail page draws beside it — they are the
    same actions, and they were cutting their notes at two different lengths.

    ``limit`` is what the caller can actually spend. The modal is auto-width and passes
    none, so a note is read in full there; the detail page's column is fixed and narrow,
    and a note that wraps onto a second line there costs a row for every action below it.
    """
    if not usable:
        # Say why rather than just greying it out: "needs off" is actionable, and
        # "already in maintenance" answers the question before it is asked.
        wanted = action.needs if isinstance(action.needs, str) else (action.needs or ("",))[0]
        short = {"poweredOn": "needs on", "poweredOff": "needs off",
                 "inMaintenance": "not in maintenance",
                 "notInMaintenance": "already in maintenance"}.get(
            wanted, f"needs {wanted}")
        return short, theme.MUTED
    if action.confirm:
        # The confirmation itself where it is short enough to read here: "confirms" alone
        # says an operation is dangerous without saying how.
        room = limit or 46
        return (action.confirm if len(action.confirm) <= room else "confirms"), theme.ORANGE
    if action.prompt:
        return "asks first", theme.MUTED
    note = action.note
    if limit and len(note) > limit:
        # Cut with a marker: a note silently ending mid-word reads as the whole note.
        note = note[: max(1, limit - 1)].rstrip() + "…"
    return note, theme.MUTED


def _spaced(name: str) -> str:
    """`VmToHostAntiAffinityRuleViolation` -> `Vm To Host Anti Affinity Rule Violation`."""
    import re

    return re.sub(r"(?<!^)(?=[A-Z])", " ", name)


def _widths(items, *getters, gap: int = 2) -> list[int]:
    """Column widths measured across the rows, each with a guaranteed gap after it.

    A hardcoded width is a guess about somebody else's naming, and it is wrong the moment
    a real estate is pointed at it: a driver called `nvmxnet3_ens` in a twelve-cell column
    and a portgroup called `mgmt-domain-cl01-vds01-pg-vsan` in an eighteen-cell one both
    ran straight into the next column with no space at all — `nvmxnet3_ensuplink for …`,
    which reads as one word that exists nowhere.

    Measured, the column fits whatever is in it, and the gap is what guarantees the space
    rather than the estimate having slack in it.
    """
    return [max((len(str(get(item))) for item in items), default=0) + gap
            for get in getters]


def _pnic_line(nic, widths: list[int]) -> Text:
    """Address, link, driver and the two versions a firmware advisory is written against.

    `nmlx5_core 4.23.6.5 · fw 16.34.1002` is the line an operator otherwise opens an ssh
    session to get, and it is on the object the page has already fetched.
    """
    mac_w, speed_w, driver_w, version_w = widths
    out = Text()
    out.append(f"{nic.mac:<{mac_w}}", style=theme.MAC)
    out.append(f"{nic.speed:<{speed_w}}",
               style=theme.state_colour("up" if nic.speed_mb else "down"))
    # The driver's *name* stays quiet — it is the same string on every row of a matched
    # set — while the two versions are lit: they are what a vendor advisory is written
    # against, and what anybody comparing two hosts is actually comparing.
    out.append(f"{nic.driver:<{driver_w}}", style=theme.MUTED)
    out.append(f"{nic.driver_version or theme.DASH:<{version_w}}", style=theme.VERSION)
    if nic.firmware:
        out.append("fw ", style=theme.MUTED)
        out.append(f"{nic.firmware:<12}", style=theme.VERSION)
    if nic.uplink_for:
        out.append(f"uplink for {nic.uplink_for}", style=theme.INK)
    else:
        out.append("unused", style=theme.MUTED)
    return out


def _vmk_line(vmk, widths: list[int]) -> Text:
    address_w, portgroup_w, mtu_w = widths
    out = Text()
    out.append(f"{vmk.address:<{address_w}}", style=theme.IP)
    out.append(f"{vmk.portgroup:<{portgroup_w}}", style=theme.INK)
    out.append(f"mtu {vmk.mtu:<{mtu_w}}", style=theme.MUTED)
    for index, service in enumerate(vmk.services):
        if index:
            out.append(" ", style=theme.MUTED)
        # Each service in its own colour: a glance at a host says which port carries what.
        out.append_text(solid_chip(service, theme.service_colour(service)))
    if vmk.dhcp:
        out.append("  dhcp", style=theme.MUTED)
    return out


def _hba_line(hba, widths: list[int]) -> Text:
    """Driver, model, and how many devices are behind it.

    Not the status. Every adapter on every host of two independent production estates
    reports `unknown` — SATA, PCIe and parallel SCSI alike — because vSphere only fills
    that field in for adapter classes with a link to have a state: Fibre Channel and
    iSCSI. A column reading "unknown" twenty-six times on a healthy host is not a status,
    it is a rumour, and it is shown now only when the adapter actually reports one.
    """
    model_w, driver_w, protocol_w = widths
    out = Text()
    out.append(f"{hba.driver or theme.DASH:<{driver_w}}", style=theme.MUTED)
    out.append(f"{hba.protocol or theme.DASH:<{protocol_w}}", style=theme.CYAN)
    out.append(f"{hba.model:<{model_w}}", style=theme.INK)
    if hba.devices:
        out.append(f"{hba.devices} device{'s' if hba.devices != 1 else ''}", style=theme.CYAN)
    else:
        out.append("no devices", style=theme.MUTED)
    if hba.status and hba.status not in ("unknown", "—"):
        out.append(f"   {hba.status}", style=theme.state_colour(hba.status))
    return out


def lun_widths(luns) -> list[int]:
    """The device section's column widths, measured across every row.

    Five columns measured in one place because every row in a column has to agree about
    its width or they do not line up at all — and because four tests were each rebuilding
    this list by hand, which is three more chances to measure it differently from the
    screen.
    """
    return _widths(luns, lambda lun: f"{lun.gb:.0f}", gap=0) + _widths(
        luns,
        lambda lun: " ".join(p for p in (lun.vendor, lun.model) if p) or lun.display,
        lambda lun: ("fw " + lun.firmware) if lun.firmware else "",
        # The tag column, measured across the section so the identifiers after it stay in
        # one column — a host with a vSAN disk group and one without must not read as two
        # differently-shaped tables. Measured as the chips render: two spaces of padding
        # each, one between.
        lambda lun: "".join(f" {tag}  " for tag in (lun.tags or ("none",))),
        _partition_count)


def _partition_count(lun) -> str:
    """`(5 partitions)`, or nothing when there are none or the table could not be read."""
    count = getattr(lun, "partitions", None)
    if not count:
        return ""
    return f"({count} partition{'s' if count != 1 else ''})"


def _lun_line(lun, widths: list[int]) -> Text:
    """Size, media, what the drive is, and which adapter it hangs off.

    The display name used to be the whole line: `Local NVMe Disk (eui.3634…004)`, whose
    bracketed half repeats the identifier the row is already labelled with and whose other
    half is three words for what the media, the locality and the adapter say precisely. It
    made a section where twenty-six rows differed only in a hex string nobody reads left
    to right — and where the one question a storage section exists to answer, which
    controller a disk is on, was not answered at all.
    """
    size_w, model_w, firmware_w, tag_w, parts_w = widths
    out = Text()
    out.append(f"{lun.gb:>{size_w}.0f} GB  ", style=theme.INK)
    kind = "SSD" if lun.ssd else "HDD" if lun.ssd is False else theme.DASH
    out.append(f"{kind:<5}", style=theme.CYAN if lun.ssd else theme.MUTED)

    what = " ".join(part for part in (lun.vendor, lun.model) if part) or lun.display
    out.append(f"{what:<{model_w}}", style=theme.INK)
    if lun.firmware:
        out.append("fw ", style=theme.MUTED)
        out.append(f"{lun.firmware:<{firmware_w - 3}}", style=theme.VERSION)
    else:
        out.append(" " * firmware_w)
    out.append(f"{lun.adapter or theme.DASH:<9}", style=theme.MAC)
    out.append(f"{'local' if lun.local else 'shared' if lun.local is False else '':<8}",
               style=theme.MUTED)
    # What has claimed the device, as chips — the same lit tag the VMkernel ports and the
    # storage policies use, because they are read the same way: at a glance, as a set.
    # An unclaimed device is chipped too: on a host of identical drives, which ones are
    # free is the question, and a blank space is not an answer. `none` rather than a
    # sentence — it sits in a column of `vsan` and `vmfs6`, where it can only mean one
    # thing, and a column sized to a sentence pushes every identifier to the right.
    marks = chips([(tag, theme.claim_colour(tag)) for tag in (lun.tags or ("none",))],
                  solid=True)
    out.append_text(marks)
    out.append(" " * max(0, tag_w - marks.cell_len))
    # How many partitions are on it, after what claimed it — the claim is the answer, this
    # is the detail behind it. A disk with none carries no count: the `none` chip is
    # already that answer, and "(0 partitions)" beside it is the same sentence twice. An
    # unreadable partition table is blank too, and says so by having no claim either.
    out.append(f"{_partition_count(lun):<{parts_w}}", style=theme.MUTED)
    # The identifier last and in full. It is the longest thing on the line by three times
    # and the least read — a section that leads with seventy-four characters of hex is a
    # section nobody reads to the end of — but it is also the string that goes into
    # `esxcli storage core device list -d`, so it is never shortened.
    out.append(lun.name, style=theme.MUTED)
    return out


class PromptScreen(ModalScreen[str]):
    """A one-line prompt for actions that need a value."""

    BINDINGS = [Binding("escape", "cancel", "cancel", show=False)]

    def __init__(self, question: str, initial: str = ""):
        super().__init__()
        self.question = question
        self.initial = initial

    def compose(self) -> ComposeResult:
        with Vertical(id="form", classes="pane-modal"):
            yield PaneBar(pane_title(self.question), id="form-title", classes="pane-title")
            with Vertical(id="form-body", classes="pane-body"):
                yield Input(value=self.initial, id="prompt-input", classes="finput")
            yield PaneBar(pane_hints(("enter", "confirm"), ("esc", "cancel")),
                         id="form-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self.query_one(Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value)

    def action_cancel(self) -> None:
        self.dismiss("")


class ConfirmActionScreen(ModalScreen[bool]):
    """Confirmation that states the consequence rather than just asking.

    The action itself goes in the border title, so the body carries only what you need to
    decide. Facts that are really key/value pairs — a size, a folder, a datastore — are
    passed as ``details`` and aligned in a column, because a run-on sentence joined by
    middots is harder to check than four short rows.
    """

    BINDINGS = [
        Binding("escape,n", "no", "no", show=False),
        Binding("y,enter", "yes", "yes", show=False),
    ]

    def __init__(self, what: str, consequence: str,
                 details: list[tuple[str, str]] | None = None):
        super().__init__()
        self.what = what
        self.consequence = consequence
        self.details = details or []

    def compose(self) -> ComposeResult:
        # The same skeleton as every other popup. This one used to draw its own shape — a
        # round amber border with the action in the border title — and it is the pane an
        # operator sees most, so it was the most visible exception to the rule. The warning
        # now lives in the title bar's colour rather than in a different outline.
        with Vertical(id="confirm", classes="pane-modal"):
            yield PaneBar(pane_title(self.what), id="confirm-title", classes="pane-title")
            with VerticalScroll(id="confirm-body", classes="pane-body"):
                yield Static(self._body())
            yield PaneBar(pane_hints(("y", "yes"), ("n / esc", "no")),
                         id="confirm-hints", classes="pane-hints")

    def _body(self) -> Text:
        body = Text()
        if self.details:
            width = max(len(label) for label, _v in self.details)
            for label, value in self.details:
                body.append(f" {label:<{width}}  ", style=theme.MUTED)
                body.append(f"{value}\n", style=theme.INK)
            body.append("\n")

        if self.consequence:
            body.append(f" {self.consequence}\n", style=theme.ORANGE)

        # No `y yes  n no` here. It was written before this pane had a footer, and once it
        # got one the same two keys were on screen twice, three lines apart — which reads
        # as two different questions rather than one asked clearly. Keys live in the
        # footer, in this pane as in every other.
        return body

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


def update_rows(update, feed, expanded: bool = False) -> list:
    """The update block, for either page that shows one.

    One renderer for both because it is one question — an operator should not have to
    notice which kind of thing they are looking at to read the answer. It answers that one
    question and stops: which releases, published when, and where to read about them is a
    second subject, and it has a pane of its own now (`x` then `u`).
    """
    from .. import lifecycle

    colour = theme.GREEN if update else theme.MUTED
    out: list = []
    for label, value in lifecycle.lines(update, feed):
        if label == "update" and update:
            line = Text(f"{theme.UP} {value}", style=colour)
            # The hint sits on the row it applies to, and names the two keys that get
            # there: the pane is reached through the actions list like everything else.
            line.append_text(key_hint("x u", "see every release"))
            out.append((label, line, None))
            continue
        out.append((label, value, colour if label in ("update", "released") else None))

    past = lifecycle.history(update) if expanded else []
    if past:
        # Measured, not guessed: a release name is `vCenter Server 8.0 Update 3j` on one
        # line and `ESXi 8.0 Update 3` on the next.
        width = max(len(name) for name, _detail in past) + 3
        out.append(("", Text(""), None))
        for name, detail in past:
            line = Text(f"{name:<{width}}", style=theme.INK)
            line.append(detail, style=theme.MUTED)
            out.append(("", line, None))
    return out


def version_line(version, build, feed, prefix: str = "") -> Text:
    """The version row: what is running, and what that release is called.

    The name goes in parentheses and in the muted grey, because it is a gloss on the build
    number rather than a second fact — `8.0.3 build 24674346` and `vCenter Server 8.0 U3e`
    are one thing said twice, and rendering them at equal weight reads as two.

    One function for both pages. The two rows were assembled separately and would have
    gained the name separately, which is how two pages answering one question drift into
    two answers.
    """
    from .. import lifecycle

    line = Text(f"{prefix}{version}   build {build}".strip(), style=theme.INK)
    named = lifecycle.running(feed, build)
    if named:
        line.append(f"   ({named.name})", style=theme.MUTED)
    return line


def _update_row(row: dict, expanded: bool = False) -> list:
    """The update block under a host's version."""
    from .. import lifecycle

    feed = lifecycle.cached("esxi")
    return update_rows(lifecycle.for_host(feed, row), feed, expanded)


def short_host(name: str) -> str:
    """Drop the domain from a hostname — but never from an address.

    Every host in a cluster shares a domain, so it is noise. Splitting on the first dot
    turns 10.0.0.50 into "172", which is how a perfectly good table starts lying.
    """
    first = name.split(".")[0]
    return name if first.isdigit() else first


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" + ("" if count == 1 else "s")


def _backing_ref(device) -> str:
    """The portgroup a NIC is attached to, whichever backing it uses.

    Standard portgroups name their network; a DVPG carries a port connection with the
    portgroup key. Keying off the name is what breaks on a DVPG called "VM Network".
    """
    backing = getattr(device, "backing", None)
    port = getattr(backing, "port", None)
    if port is not None:
        return getattr(port, "portgroupKey", "") or ""
    network = getattr(backing, "network", None)
    return getattr(network, "_moId", "") if network is not None else ""


def _shorten(url: str, keep: int = 58) -> str:
    """A console URL is ~250 characters of host, ticket and query string.

    Printed in full it wraps across three lines, none of which can be selected usefully in a
    terminal — and the middle is an opaque one-shot ticket nobody reads. Show the ends, which
    say *which vCenter* and *which VM*, and let the clipboard carry the rest. One line, no
    character count: the length is not a fact anyone needs while reading it.
    """
    tail = 16
    if len(url) <= keep + tail + 1:
        return url
    return f"{url[:keep]}…{url[-tail:]}"


class ChildPicker(ModalScreen[dict | None]):
    """Pick one of the objects this page mentions, and open it.

    Grouped by type, because "which datastore" and "which network" are different questions
    and a flat list of twenty rows answers neither quickly.

    Filtering is always on, so anything typed narrows the list — a host on a busy cluster
    has a hundred related objects and scrolling to one of them is not navigation. That costs
    the one-key-per-row shortcut this screen used to have: with a live filter every letter
    is a search term, and a pane where "d" sometimes opens a datastore and sometimes types a
    "d" is worse than one where it always types. The arrows, Enter and the mouse remain, and
    they work on a list of two as well as a list of two hundred.
    """

    BINDINGS = [
        # Only escape: `q` and the left arrow would be swallowed by the filter, and a
        # binding that silently stops working once a field has focus is worse than no
        # binding. Textual's Input claims left/right for its own cursor anyway.
        Binding("escape", "close", "close", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
    ]

    def __init__(self, title: str, groups: list[tuple[str, list[dict]]],
                 subtitle: str = "related objects"):
        super().__init__()
        self.title_text = title
        self.subtitle = subtitle
        self.all_groups = groups
        self.groups = groups
        self.rows = [row for _tag, rows in groups for row in rows]
        self.cursor = 0
        # Not `self.query`: that is Screen.query, the DOM lookup, and shadowing it breaks
        # the screen at push time with a TypeError from inside Textual.
        self.filter_text = ""
        self._lines: list[int] = []
        self._row_at: dict[int, int] = {}

    def compose(self) -> ComposeResult:
        with Vertical(id="picker", classes="pane-modal"):
            yield PaneBar(Text(f" {self.title_text} · {self.subtitle}",
                              style=f"bold {theme.INK}"), id="picker-title", classes="pane-title")
            yield Input(placeholder="filter…", id="picker-input")
            body = VerticalScroll(Static(id="picker-list"), id="picker-body", classes="pane-body")
            # Clicking a scrollable container gives it focus, and it would then eat the
            # arrow keys for its own scrolling and the letters the filter needs.
            body.can_focus = False
            yield body
            yield PaneBar(id="picker-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self.query_one(Input).focus()
        self._fit()
        self._paint()

    def on_resize(self) -> None:
        self._fit()
        self._scroll_to_cursor()

    def _fit(self) -> None:
        """Cap the list so the hint line stays inside the border.

        CSS could not express this. The modal is auto-height with a percentage cap, and an
        auto-height child inside it takes the space it wants and pushes the last sibling out
        of the frame — which is where the hint went: laid out at a row below the border,
        overlapping the page underneath. So the cap is computed from the one number that
        decides it, with the chrome counted rather than guessed: title, filter, hint and two
        border rows.
        """
        chrome = 5
        room = int(self.app.size.height * 0.8) - chrome
        self.query_one("#picker-body").styles.max_height = max(4, room)

    def on_input_changed(self, event: Input.Changed) -> None:
        self.filter_text = event.value
        self._filter()
        # A new query is a new list: keeping the index would leave the cursor on whichever
        # row happens to be third now.
        self.cursor = 0
        self._paint()

    def on_input_submitted(self, _event) -> None:
        self.action_open()

    def _filter(self) -> None:
        """Narrow the groups to what matches the name, or a `ds:` type prefix.

        The name and nothing else — which is what every other filter in the app matches,
        through each type's ``search_fields``. Matching the path as well, as this first did,
        makes `vm` select every object in a datacenter with a /vm folder in its path and
        `storage` select a whole tree: the query stops being about the objects and starts
        being about where they happen to live.

        A plain substring, not a ranking: these lists are already in front of you, and a
        scoring algorithm over twenty rows only makes the result harder to predict.
        """
        query = self.filter_text.strip().lower()
        tag_filter = ""
        for tag in TYPES:
            if query.startswith(f"{tag}:"):
                tag_filter, query = tag, query[len(tag) + 1 :].strip()
                break

        groups = []
        for tag, rows in self.all_groups:
            if tag_filter and tag != tag_filter:
                continue
            kept = [r for r in rows if inventory.matches(self.app.session, r, query)]
            if kept:
                groups.append((tag, kept))
        self.groups = groups
        self.rows = [row for _tag, rows in groups for row in rows]

    def _paint(self) -> None:
        out = Text()
        self._lines = []
        self._row_at = {}
        line = 0
        index = 0
        # One wider than the longest name, so the widest entry still has a gutter — and the
        # truncation is one shorter again for the same reason.
        width = min(max((len(r.get("name", "")) for r in self.rows), default=10) + 1, 34)

        for tag, rows in self.groups:
            spec = TYPES.get(tag)
            out.append(f" {spec.plural if spec else tag.upper()}", style=theme.CYAN)
            out.append(f"   {len(rows)}\n", style=theme.MUTED)
            line += 1
            for row in rows:
                selected = index == self.cursor
                self._lines.append(line)
                self._row_at[line] = index
                out.append(f" {theme.CURSOR if selected else ' '} ", style=theme.AMBER)
                out.append_text(type_marker(tag, self.app.settings.icons))
                out.append(f"{row.get('name', '?')[:width - 1]:<{width}}",
                           style=theme.INK if selected else theme.MUTED)
                out.append(self._detail(row), style=theme.MUTED)
                out.append("\n")
                line += 1
                index += 1
        self.query_one("#picker-list", Static).update(out)
        self._paint_hint()
        self._scroll_to_cursor()

    def _detail(self, row: dict) -> str:
        """Context, so two objects with similar names are told apart.

        Where it lives, which is what distinguishes them — vSphere names are unique only
        within a folder, and a picker offering two identical rows is a coin toss.
        """
        state = row.get("runtime.powerState")
        power = {"poweredOn": "on  ", "poweredOff": "off ", "suspended": "susp"}.get(state, "")
        where = row.get("path", "").rsplit("/", 1)[0]
        # Marked when it is cut, because a path silently missing its leading slash reads as
        # a relative one — and these get pasted into commands.
        if len(where) > 34:
            where = f"…{where[-33:]}"
        return f"{power}{where}"

    def _paint_hint(self) -> None:
        total = sum(len(rows) for _tag, rows in self.all_groups)
        hint = Text(" ")
        if not self.rows:
            hint.append(f"nothing matches — {total} related   esc close", style=theme.MUTED)
            self.query_one("#picker-hint", Static).update(hint)
            return
        shown = f"{len(self.rows)} of {total}" if len(self.rows) != total else str(total)
        # Inside 72 cells: the modal is 76 wide less its border and padding, and the first
        # version of this line was clipped mid-word at "esc close".
        hint.append(f"{shown} related   type filters   ↑↓ move   ⏎ open   esc close",
                    style=theme.MUTED)
        self.query_one("#picker-hint", Static).update(hint)

    def _scroll_to_cursor(self) -> None:
        if not self._lines or self.cursor >= len(self._lines):
            return
        pane = self.query_one("#picker-body", VerticalScroll)
        line = self._lines[self.cursor]
        top, height = pane.scroll_offset.y, pane.size.height or 1
        if line <= top:
            pane.scroll_to(y=max(0, line - 1), animate=False)
        elif line >= top + height:
            pane.scroll_to(y=line - height + 1, animate=False)

    def _move(self, by: int) -> None:
        if not self.rows:
            return
        self.cursor = max(0, min(self.cursor + by, len(self.rows) - 1))
        self._paint()

    def action_next(self) -> None:
        self._move(1)

    def action_prev(self) -> None:
        self._move(-1)

    def action_open(self) -> None:
        if self.rows:
            self.dismiss(self.rows[self.cursor])

    def on_click(self, event) -> None:
        if getattr(event, "widget", None) is not self.query_one("#picker-list", Static):
            return
        index = self._row_at.get(event.y)
        if index is None:
            return
        self.cursor = index
        self._paint()
        if event.chain >= 2:
            self.dismiss(self.rows[index])

    def action_close(self) -> None:
        self.dismiss(None)


class ActionScreen(ModalScreen[object]):
    """Every operation on one object, in a list you filter rather than a key you recall.

    Operations used to be single letters pressed straight on the detail page, which put
    `d` destroy next to `d` delete-a-catalog-entry and `e` reset next to `e` edit. Two
    keystrokes instead of one, and none of them can be hit by reflex — the ones that cannot
    be undone are worth the extra press.

    Availability is shown rather than hidden: an action that needs the VM off says so
    instead of quietly doing nothing.
    """

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("down", "next", "next", show=False),
        Binding("up", "prev", "previous", show=False),
        Binding("enter", "run", "run", show=False),
    ]

    def __init__(self, row: dict, actions: list):
        super().__init__()
        self.row = row
        self.actions = actions
        self.cursor = 0
        self._lines: list[int] = []
        self._row_at: dict[int, int] = {}

    def compose(self) -> ComposeResult:
        with Vertical(id="actions", classes="pane-modal"):
            yield PaneBar(pane_title(f"{self.row.get('name', '?')} · actions"),
                         id="actions-title", classes="pane-title")
            body = VerticalScroll(Static(id="actions-list"), id="actions-body",
                                  classes="pane-body")
            body.can_focus = False
            yield body
            yield PaneBar(pane_hints(("⏎", "run"), ("↑↓", "move"), ("esc", "close")),
                         id="actions-hint", classes="pane-hints")

    def on_mount(self) -> None:
        self._paint()

    def _paint(self) -> None:
        out = Text()
        self._lines, self._row_at = [], {}
        # Measured, not declared. Both columns were padded and cut at twenty, so
        # "stays red, records who" lost its last three characters and a label that was
        # exactly twenty ran straight into the word beside it. The pane is auto-width, so
        # the only thing a fixed number bought was the truncation.
        label_width = max((len(a.label) for a in self.actions), default=0) + 2
        for index, action in enumerate(self.actions):
            usable = action_table.available(action, self.row)
            selected = index == self.cursor
            self._lines.append(index)
            self._row_at[index] = index
            out.append(f" {theme.CURSOR if selected else ' '} ", style=theme.AMBER)
            out.append(f"{action.key}  ", style=theme.AMBER if usable else theme.LINE)
            out.append(f"{action.label:<{label_width}}",
                       style=(theme.INK if selected else theme.MUTED) if usable else theme.LINE)
            note, colour = _action_note(action, usable)
            if note:
                out.append(note, style=colour)
            out.append("\n")
        self.query_one("#actions-list", Static).update(out)

    def _move(self, by: int) -> None:
        if not self.actions:
            return
        self.cursor = max(0, min(self.cursor + by, len(self.actions) - 1))
        self._paint()

    def action_next(self) -> None:
        self._move(1)

    def action_prev(self) -> None:
        self._move(-1)

    def _usable(self, action) -> bool:
        return action_table.available(action, self.row)

    def action_run(self) -> None:
        """Run the action under the cursor — unless its state forbids it.

        Greying it out was only half the answer: the row still ran when Enter was pressed
        on it, which is worse than not greying it at all. The pane already says why beside
        the label, so refusing is silent — a notification would be that same sentence
        repeated at somebody looking straight at it.
        """
        if self.actions and self._usable(self.actions[self.cursor]):
            self.dismiss(self.actions[self.cursor])

    def on_click(self, event) -> None:
        if getattr(event, "widget", None) is not self.query_one("#actions-list", Static):
            return
        index = self._row_at.get(event.y)
        if index is None:
            return
        self.cursor = index
        self._paint()
        if event.chain >= 2 and self._usable(self.actions[index]):
            self.dismiss(self.actions[index])

    def on_key(self, event) -> None:
        """A letter runs its action directly — the accelerator, once the pane is open.

        The accelerator obeys the same rule as the cursor: an action its object's state
        forbids does nothing, however it was reached. The key is still swallowed, so a
        greyed `m` does not fall through to something else.
        """
        for action in self.actions:
            if event.key == action.key:
                event.stop()
                if self._usable(action):
                    self.dismiss(action)
                return

    def action_close(self) -> None:
        self.dismiss(None)


# Where the message column starts: a timestamp and a user, both fixed width.
# " MM-DD HH:MM:SS  " — one leading space, the stamp, two trailing.
EVENT_INDENT_TIME = 16


def _event_matches(item: dict, query: str) -> bool:
    """Filter on what is on screen: the message, who did it, and what kind it was."""
    if not query:
        return True
    haystack = " ".join(str(item.get(key) or "") for key in ("message", "user", "type"))
    return query in haystack.lower()


def event_lines(items: list[dict], width: int, query: str = "") -> Text:
    """The events, wrapped rather than cut.

    At module level so it can be checked without a running app, like every other renderer
    here. The message used to be truncated at ninety characters — a number with no
    relation to the pane it was drawn in — which cut exactly the vCenter events that are
    worth reading, since those are the long ones: a login records the account, the source
    address and the API it came in on, and all three were past the cut.

    `query` marks what the filter matched. Marked after the block is built rather than
    while it is: a match is found wherever it lands — in the message, in the account, in
    both — without every append site having to know about it. A match broken across a wrap
    is marked on the fragments that survive the break; textwrap breaks on whitespace, so
    that only happens to a query containing a space.
    """
    out = Text()
    if not items:
        out.append(" nothing recorded for this object\n", style=theme.MUTED)
        return out

    # The user column is sized to the users actually present rather than to a constant.
    # A fixed 18 cut `administrator@cloud.zpod.io` — the account most events are recorded
    # against — down to `administrator@clo…`, which distinguishes it from nothing. The
    # cap is a third of the pane, so one service account with a very long name cannot
    # squeeze the messages off the screen.
    users = [(item.get("user") or "").split("\\")[-1] for item in items]
    stall = max(8, min(max((len(u) for u in users), default=8), width // 3))
    indent = EVENT_INDENT_TIME + stall + 1
    room = max(24, width - indent - 2)
    for item, user in zip(items, users, strict=True):
        when = item.get("time")
        out.append(f" {when:%m-%d %H:%M:%S}  " if when else " " * EVENT_INDENT_TIME,
                   style=theme.MUTED)
        out.append(f"{theme.elide(user, stall):<{stall + 1}}", style=theme.MAC)

        message = " ".join((item.get("message") or "").split())
        # An error event is the one you opened this pane for.
        error = "error" in (item.get("type") or "").lower() or "fail" in message.lower()
        style = theme.RED if error else theme.INK
        wrapped = textwrap.wrap(message, room) or [""]
        out.append(f"{wrapped[0]}\n", style=style)
        for line in wrapped[1:]:
            # Continuations line up under the message, not under the timestamp: the left
            # two columns are the index and a wrapped line that starts in them reads as a
            # new event with no time and no user.
            out.append(" " * indent, style=theme.MUTED)
            out.append(f"{line}\n", style=style)

    if query:
        out.highlight_words([query], theme.MATCH, case_sensitive=False)
    return out


class EventScreen(ModalScreen[None]):
    """What vCenter has recorded about this object lately.

    The question after "why is it like that" is "what happened to it", and until now the
    answer was on the CLI only. Read-only, newest first, and scoped to the object itself
    rather than its children: a cluster's own events are about the cluster, and mixing in
    four hundred VM power-ons buries them.
    """

    BINDINGS = [
        Binding("escape,q,left", "close", "close", show=False),
        Binding("r", "reload", "refresh", show=False),
        # The same key the list screens filter with — a pane holding forty events is
        # exactly where "the one about that VM" is worth finding without reading past the
        # others, and it should not be a different keystroke here.
        Binding("ctrl+f,slash", "focus_filter", "filter", show=False),
    ]

    def __init__(self, session, row: dict, limit: int = 40):
        super().__init__()
        self.session = session
        self.row = row
        self.limit = limit
        self._items: list[dict] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="events", classes="pane-modal"):
            yield PaneBar(pane_title(f"{self.row.get('name', '?')} · events"),
                         id="events-title", classes="pane-title")
            # The same one-line box the search view uses, so a filter looks the same
            # wherever the app offers one.
            yield Input(placeholder="filter — message, user or type", id="events-filter")
            # Focusable, deliberately. It was not, and a pane you scroll with no cursor in
            # it has nothing else to give the page keys to — so PageUp and PageDown did
            # nothing at all on the one screen most likely to run past a screenful.
            yield VerticalScroll(Static(id="events-list"), id="events-body",
                                 classes="pane-body")
            yield PaneBar(pane_hints(("^F", "filter"), ("PgUp/PgDn", "scroll"),
                                    ("r", "refresh"), ("esc", "close")),
                         classes="pane-hints")

    def on_mount(self) -> None:
        self.query_one("#events-list", Static).update(
            Text(" reading…", style=theme.MUTED))
        self.query_one("#events-body", VerticalScroll).focus()
        self._fetch()

    def action_reload(self) -> None:
        self._fetch()

    @work(thread=True, exclusive=True, group="events")
    @guarded
    def _fetch(self) -> None:
        try:
            items = ops.recent_events(self.session, self.row.get("obj"), self.limit)
        except Exception as exc:  # noqa: BLE001 - the reason belongs on screen
            items = [{"time": None, "user": "", "type": "",
                      "message": f"events unavailable: {fault_text(exc)}"}]
        self.app.call_from_thread(self._paint, items)

    def _paint(self, items: list[dict]) -> None:
        self._items = items
        self._repaint()

    def _repaint(self) -> None:
        query = self.query_one("#events-filter", Input).value.strip().lower()
        shown = [item for item in self._items if _event_matches(item, query)]

        # Measured, not assumed. The widget knows how wide it is by the time anything is
        # painted into it; the app size is the fallback for the first paint.
        body = self.query_one("#events-list", Static)
        width = body.size.width or int(self.app.size.width * 0.9)
        body.update(event_lines(shown, width, query))

        title = Text(f" {self.row.get('name', '?')} · events", style=f"bold {theme.INK}")
        if query:
            # What was hidden, not just what is left: a filtered pane that says only its
            # own count reads as an object with very little history.
            title.append(f"   {len(shown)} of {len(self._items)}", style=theme.MUTED)
        self.query_one("#events-title", Static).update(title)

    def on_input_changed(self, _event) -> None:
        self._repaint()

    def action_focus_filter(self) -> None:
        self.query_one("#events-filter", Input).focus()

    def on_input_submitted(self, _event) -> None:
        """Enter leaves the box for the list, so the page keys work on what was found."""
        self.query_one("#events-body", VerticalScroll).focus()

    def action_close(self) -> None:
        self.dismiss(None)


class CopyScreen(ModalScreen[None]):
    """Pick one of this object's values and put it on the clipboard.

    An address or a MAC is something you go on to paste into an SSH command, a ticket or a
    firewall rule, and re-typing it off a terminal is exactly where transcription errors
    come from. One key per value, listed with the value visible so you copy what you meant.
    """

    BINDINGS = [Binding("escape,q", "close", "close", show=False)]

    # Digits first because a short list is usually what you want; letters carry the rest.
    KEYS = "123456789abcdefghijklmnoprstuvwxz"

    # The whole object rather than one field of it. Uppercase because lowercase `j` means
    # "down" in every list in this app and a key must not mean two things; `J` is bound
    # nowhere else, so it means exactly this wherever you press it.
    JSON_KEY = "J"

    def __init__(self, title: str, items: list[tuple[str, str]], row: dict | None = None):
        super().__init__()
        self.title_text = title
        self.items = items[: len(self.KEYS)]
        # Present for an inventory object, absent for the panes whose values are not one —
        # the console links. Decides which of the two JSON shapes below `J` produces.
        self.row = row

    def compose(self) -> ComposeResult:
        with Vertical(id="copy", classes="pane-modal"):
            yield PaneBar(Text(f" Copy · {self.title_text}", style=f"bold {theme.INK}"),
                         id="copy-title", classes="pane-title")
            with VerticalScroll(id="copy-body", classes="pane-body"):
                yield Static(self._body())
            yield PaneBar(Text(f" press a key to copy   {self.JSON_KEY} json   esc close",
                              style=theme.MUTED),
                         id="copy-hint", classes="pane-hints")

    def as_json(self) -> str:
        """This object as `zcli-vsphere --json` gives it.

        Through `render.json_row`, which is the CLI's own contract rather than a second
        one that looks like it: both identifiers always present, one field per column, raw
        machine values. A pane that invented its own shape would drift from the CLI the
        first time a column changed, and the point of copying JSON out of the TUI is to
        paste it somewhere that already expects that shape.

        Without a row — the console links — the listed values are the object, so they are
        what gets emitted. `J` then still means "everything here, as JSON", which is what
        makes one key safe to press anywhere in this pane.
        """
        from ..objects import TYPES

        spec = TYPES.get((self.row or {}).get("tag"))
        if spec is not None:
            # A row assembled for a screen can be missing what a column reads; falling
            # back to the visible values beats a pane that raises when you press a key.
            with contextlib.suppress(Exception):
                return json.dumps(render.json_row(spec, self.row), indent=2, default=str)
        return json.dumps(dict(self.items), indent=2, default=str)

    def _body(self) -> Text:
        out = Text()
        width = max([len(label) for label, _v in self.items] + [len("json")])
        for key, (label, value) in zip(self.KEYS, self.items, strict=False):
            out.append(f"\n   {key}  ", style=theme.AMBER)
            out.append(f"{label:<{width}}  ", style=theme.MUTED)
            # One row per value, always: a console URL wrapped over four lines here would
            # reproduce exactly the mess this chooser exists to avoid. The clipboard still
            # gets the whole string.
            shown = value if len(value) <= 52 else f"{value[:40]}…{value[-10:]}"
            out.append(_copy_style(label, shown))
        # Set apart by a blank line: it copies the object rather than one of its values,
        # and reading it as one more field is the mistake worth preventing.
        fields = len(json.loads(self.as_json()))
        out.append(f"\n\n   {self.JSON_KEY}  ", style=theme.AMBER)
        out.append(f"{'json':<{width}}  ", style=theme.MUTED)
        out.append(f"the whole object · {fields} fields", style=theme.INK)
        out.append("\n")
        return out

    def on_key(self, event) -> None:
        if event.key == self.JSON_KEY:
            event.stop()
            payload = self.as_json()
            self.app.copy_to_clipboard(payload)
            self.dismiss(None)
            self.app.notify(f"copied json · {len(json.loads(payload))} fields")
            return
        for key, (label, value) in zip(self.KEYS, self.items, strict=False):
            if event.key != key:
                continue
            event.stop()
            self.app.copy_to_clipboard(value)
            self.dismiss(None)
            self.app.notify(f"copied {label}: {value}")
            return

    def action_close(self) -> None:
        self.dismiss(None)


def _copy_style(label: str, value: str) -> Text:
    """Values keep the colour they have everywhere else, so they stay recognisable here."""
    if "mac" in label:
        return Text(value, style=theme.MAC)
    if "ip" in label or "address" in label:
        return Text(value, style=theme.IP)
    return Text(value, style=theme.INK)


class ConsoleScreen(ModalScreen[None]):
    """The console links, in a form you can actually use from a terminal.

    A console URL is ~200 characters and carries a one-shot ticket. Printing it into a
    one-line status bar — which is what this used to do — is useless: you cannot read it,
    select it, or act on it. So it gets a readable pane, a key to copy it, and a key to hand
    it to the local browser when there is one.
    """

    BINDINGS = [
        Binding("escape,q", "close", "close", show=False),
        Binding("ctrl+y", "copy_menu", "identifiers", show=False),
        Binding("o", "open_browser", "open", show=False),
    ]

    def __init__(self, name: str, urls: dict[str, str]):
        super().__init__()
        self.vm_name = name
        self.urls = urls

    def compose(self) -> ComposeResult:
        with Vertical(id="console"):
            yield Static(Text(f" Console · {self.vm_name}", style=f"bold {theme.INK}"),
                         id="console-title")
            with VerticalScroll(id="console-body"):
                yield Static(self._body())
            yield Static(
                Text(" ^y copy…   y web url   v vmrc url   o open in browser   esc close",
                     style=theme.MUTED),
                id="console-hint",
            )

    def _body(self) -> Text:
        out = Text()
        out.append("\n web console\n", style=f"bold {theme.CYAN}")
        out.append("   paste into a browser that can reach vCenter\n", style=theme.MUTED)
        out.append(f"   {_shorten(self.urls['html5'])}\n\n", style=theme.IP)

        out.append(" VMware Remote Console\n", style=f"bold {theme.CYAN}")
        out.append("   opens the VMRC desktop app, if it is installed\n", style=theme.MUTED)
        out.append(f"   {_shorten(self.urls['vmrc'])}\n\n", style=theme.IP)

        out.append(" note\n", style=f"bold {theme.CYAN}")
        out.append(
            "   both carry a one-shot ticket that expires within minutes — generate a fresh\n"
            "   one rather than reusing an old link. For keyboard access without any of this,\n"
            "   use the send-keys action instead.\n\n",
            style=theme.MUTED,
        )
        # Said once, at the end, rather than after every link.
        out.append("   both links are shown shortened · ", style=theme.MUTED)
        out.append("^Y", style=theme.AMBER)
        out.append(" copies either one in full\n", style=theme.MUTED)
        return out




    def action_copy_menu(self) -> None:
        self.app.push_screen(CopyScreen(
            f"console · {self.vm_name}",
            [("web console url", self.urls["html5"]), ("vmrc url", self.urls["vmrc"])],
        ))

    def action_open_browser(self) -> None:
        import os
        import webbrowser

        # Over SSH there is no local browser to hand it to, and webbrowser would silently
        # succeed by launching a text browser on the far end.
        if os.environ.get("SSH_CONNECTION"):
            self.notify("no local browser over SSH   [y to copy, then paste it locally]",
                        severity="warning")
            return
        webbrowser.open(self.urls["html5"])
        self.notify("opened in your browser")

    def action_close(self) -> None:
        self.dismiss(None)


class DetailScreen(DeployRunner, Screen):
    """Everything about one object, plus its actions."""

    BINDINGS = [
        # Left is back as well: it is what the arrow does in every tree, and holding to
        # one meaning across the app is worth more than reserving the key.
        Binding("escape,q,left", "leave", "back", show=False),
        Binding("r", "reload", "refresh", show=False),
        Binding("x", "actions", "actions", show=False),
        # Not `e`: that is catalog edit, and the keymap test is right that a key cannot
        # mean edit on one screen and events on another. `v` sits beside `g` — both are
        # views of what surrounds an object rather than operations on it.
        Binding("v", "events", "events", show=False),
        Binding("h", "shell", "ssh", show=False),
        Binding("g", "related", "related objects", show=False),
        Binding("ctrl+y", "copy_menu", "identifiers", show=False),
        # Shift, like `F` for force-sync and `D` for deploy: a related-but-distinct action
        # on a key of its own. `u` is already vApp suspend, and one key cannot mean two
        # things. Only the two pages that show an update offer it.
    ]

    # The pages the release feed says anything about.
    UPDATABLE = ("vc", "h")

    def __init__(self, row: dict, open_actions: bool = False, **kw):
        super().__init__(**kw)
        self.row = row
        # Opening an object from another vCenter makes that vCenter the active one.
        #
        # Everything this page does — events, alarms, metrics, actions, refresh — reads
        # the active session, and half a page reading one vCenter while the other half
        # reads another is a worse answer than switching. Done here rather than in
        # `on_mount` because the header is built during compose and would otherwise name
        # the environment you just left. The header is also why this is not a surprise:
        # it says which vCenter you are in, on every screen, all the time.
        owner = row.get("_session")
        if owner is not None and owner is not getattr(self.app, "session", None):
            self.app.session = owner
        self.spec = TYPES[row["tag"]]
        # Set when the page was opened by `x` from a list: the operations show as soon as
        # the page is up, so the extra screen costs no extra keystroke.
        self._open_actions = open_actions
        self._busy = False
        # Set by any block that picks a layout from the pane width, so a resize knows
        # whether it has to redraw or can leave the page alone.
        self._host_table_width: int | None = None
        self._host_table_one_line = True
        self._resize_timer = None
        self._built_for_width: int | None = None
        # Datastore pages collapse their per-VM disk lists; `e` toggles them.
        self._disks_expanded = False
        # ...and their per-host disk groups, on `b`.
        self._groups_expanded = False
        # ...and the pages that show an update collapse its history, on the same key.
        self._disk_cache: dict[str, list] = {}
        self._live = None
        self._fast = False
        self._width_for_build: int | None = None
        self._storage_cache = None

    def compose(self) -> ComposeResult:
        yield HeaderBar(self.app.session, id="header")
        with Horizontal(id="body"):
            info = VerticalScroll(classes="pane", id="infopane")
            info.border_title = self._pane_title()
            with info:
                yield Static(id="info")
            act = VerticalScroll(classes="pane", id="actionpane")
            # The letters in this list run inside the actions pane, not from here — the
            # title has to say so, or it is a footer promising keys that do nothing.
            act.border_title = "Actions · x"
            with act:
                yield Static(id="actionlist")
        yield Static(id="result")
        yield KeyHints(
            [("x", "actions"), ("v", "events"), ("h", "ssh"), ("g", "related"),
             ("r", "refresh"),
             # Only where it does something. A footer that names a key this page ignores
             # is the drift the keymap test exists to catch.
             # `U` only, though `space` also does something here. Expansion hints live on
             # the thing they expand — the datastore page has done it that way since it
             # gained one — and adding this to the footer pushed `^K search` and
             # `esc/q/← back` off the end of a 110-column terminal, which is a worse
             # footer than one that says less.
             ("^Y", "identifiers"),
             ("^K", "search"), ("esc/q/←", "back")],
            id="hints",
        )

    def _fit_panes(self) -> None:
        compact = self.app.size.width < NARROW_TERMINAL
        self.query_one("#actionpane").set_class(compact, "compact")

    def bar_cells_for(self, label_width: int, details) -> int:
        """Bar width for a line of label · bar · percentage · figures.

        The figures are measured rather than reserved: the bar is the only part of such a
        line that can give ground, so it has to be told exactly how much there is to give.
        A reserve that is too small wraps the line and too large wastes the bar, and every
        column collision on these pages so far has come from estimating one.
        """
        longest = max((len(str(d)) for d in details), default=0)
        return self.bar_cells(SECTION_INDENT + label_width + PCT_CELL + longest)

    def fit_figures(self, label_width: int, long, short):
        """The readable form of the figures, or the compact one when it costs the bar.

        On an 80-column terminal "7.8 GB used of 27.0 GB" and a bar do not both fit, and
        the line wraps — which is worse than either. So the prose gives way first, then
        the bar shrinks, and the name column is never touched: a truncated mount path or
        datastore name is the one thing on the line that cannot be inferred.
        """
        values = long.values() if isinstance(long, dict) else long
        if self.bar_cells_for(label_width, values) > theme.BAR_MIN:
            return long
        return short

    def bar_cells(self, reserved: int = 0) -> int:
        """How many cells a bar on this page gets: the pane, less its own columns.

        Auto-size is the default and is what makes one layout work on both an 80x24
        serial console and a 240-column ultrawide. Turning it off on F10 pins every bar to
        one width instead, for anyone who wants the picture identical between terminals.
        """
        return theme.bar_cells(self.content_width() - reserved, self.app.settings)

    def content_width(self) -> int:
        """How wide the information pane actually is, in cells.

        Textual takes the terminal size from the driver — ``shutil.get_terminal_size()``,
        i.e. ``TIOCGWINSZ``, refreshed on ``SIGWINCH`` — and then lays out the CSS on top
        of it. So the number a block should size itself against is not the terminal width
        but the width of the widget it is being drawn into, which Textual has already
        worked out. Deriving it by subtracting a hardcoded pane width duplicates the
        stylesheet in Python and was one cell wrong at every size.

        Measured once per render and held for both passes. The first paint puts content
        into a scroll container that had none, which makes a scrollbar appear and takes a
        column away from what the second paint would otherwise measure — so every bar on
        the page changed width the moment the rest of it arrived. Sizing both passes from
        one measurement is what makes the second paint an append rather than a reflow.

        The arithmetic remains as a fallback for the window before the first layout, when
        the widget genuinely has no size.
        """
        pinned = getattr(self, "_width_for_build", None)
        if pinned:
            return pinned
        try:
            measured = self.query_one("#info", Static).size.width
        except Exception:  # noqa: BLE001 - before mount there is nothing to ask
            measured = 0
        return measured or info_width(self.app.size.width)

    def _pane_title(self) -> Text:
        """Icon, name, type — the same marker every other surface uses."""
        title = Text(" ")
        if self.app.settings.icons and self.spec.icon:
            title.append(f"{self.spec.icon}  ", style=self.spec.colour or theme.CYAN)
        title.append(f"{self.row.get('name', '?')}", style=theme.INK)
        title.append(f" · {self.spec.label} ", style=theme.MUTED)
        return title

    def on_mount(self) -> None:
        self._fit_panes()
        self.render_all()
        if self._open_actions:
            self.action_actions()

    def on_resize(self, event: events.Resize) -> None:
        """Rebuild once the resize has settled, rather than during it.

        Every width on this page is baked into text — the bars, the per-host table, the
        columns that get dropped when they will not fit — so a resize changes the content
        and not merely its layout. Rebuilding re-reads performance counters, so the redraw
        is coalesced: dragging across twenty columns costs one rebuild, not twenty.
        """
        self._fit_panes()
        # The initial layout arrives as a resize too. Rebuilding on it made every page build
        # twice for one open — and the second build re-reads performance counters, so it is
        # a round trip nobody asked for and a race for anything reading the page meanwhile.
        if event.size.width == self._built_for_width:
            return
        if self._resize_timer is not None:
            self._resize_timer.stop()
        self._resize_timer = self.set_timer(0.2, self._rebuild_after_resize)

    def _rebuild_after_resize(self) -> None:
        """Rebuild, unless the screen is gone by the time the timer fires.

        A page left during the wait — or an app shutting down — leaves the timer holding a
        screen whose widgets have been unmounted, and render_all then raises NoMatches from
        inside Textual with nothing in the traceback to say which screen or why.
        """
        if self.is_mounted:
            self.render_all()

    # ── rendering ────────────────────────────────────────────────────────────
    def render_all(self) -> None:
        """Paint the frame now, fill it from a worker.

        Building a page reads from the vCenter — a datastore holding fifty VMs is a real
        query no matter how well batched — and doing that on the UI thread is what made the
        TUI look frozen with no explanation. The pane says what it is doing instead.
        """
        self._built_for_width = self.app.size.width
        self.query_one("#actionlist", Static).update(self._actions())
        # Before anything is painted into the pane, so both passes size against the same
        # number rather than against whether the first one caused a scrollbar.
        self._width_for_build = None
        self._width_for_build = self.content_width()

        # Paint what needs no round trip, now, on this thread. It is the difference
        # between a page that is readable while the rest arrives and a spinner over an
        # empty pane — and on a page whose remaining blocks are slow for reasons outside
        # this app (a vCenter under load, a host that will not answer), it is the
        # difference between a degraded page and no page.
        info = self.query_one("#info", Static)
        fast = self._fast_sections()
        if fast.plain.strip():
            fast.append("\n   reading the rest from the vCenter…\n", style=theme.MUTED)
            info.loading = False
            info.update(fast)
        else:
            # Nothing to show yet — a type whose whole page needs the wire. The spinner is
            # still better than a blank pane.
            info.loading = True
        self._build()

    @work(thread=True, exclusive=True, group="detail")
    @guarded
    def _build(self) -> None:
        telemetry.reset()  # this open, not the session's history
        # A new cache per build, so `r` genuinely re-reads rather than redrawing what was
        # already on screen.
        self._live = None
        try:
            with telemetry.span(f"page.{self.row['tag']}"):
                sections = self._sections()
        except Exception as exc:  # noqa: BLE001 - a broken page must still say why
            # A page reads managed objects directly, so an expired session surfaces here
            # rather than through the collector's own retry. One re-login and one rebuild:
            # anything else, or a second failure, is reported as it always was.
            if self.app.session.recover(exc):
                try:
                    sections = self._sections()
                except Exception as after:  # noqa: BLE001
                    sections = Text(f"\n  cannot read this object: {fault_text(after)}", style=theme.RED)
            else:
                sections = Text(f"\n  cannot read this object: {fault_text(exc)}", style=theme.RED)
        # INFO carries the shape of the problem; DEBUG carries the evidence. A page that
        # took two seconds in twelve calls and one that took two seconds in one call need
        # different fixes, and the count is the only thing that distinguishes them.
        log.info(f"page {self.row['tag']} · {telemetry.summary()}")
        log.debug(f"page {self.row['tag']} spans:\n{telemetry.report()}")
        self.app.call_from_thread(self._paint, sections)

    def _paint(self, sections: Text) -> None:
        info = self.query_one("#info", Static)
        info.loading = False
        info.update(sections)

    def _alarm_block(self):
        """Triggered alarms on this object, worst first."""
        if getattr(self, "_fast", False):
            # The vCenter's alarms are found by scanning the estate rather than by asking
            # an object, so withholding the object does not keep this off the wire.
            return []
        obj = self.live()
        if obj is None and self.row.get("tag") != "vc":
            return []
        try:
            # The vCenter has no managed object to ask, so its own alarms — certificate
            # expiry, database health — are found by their entity instead. Without this
            # they appeared in the Alarms view and on no page at all.
            alarms = (metrics.vcenter_alarms(self.app.session) if obj is None
                      else metrics.alarms_for(self.app.session, obj))
        except Exception:  # noqa: BLE001 - never let an alarm read break the page
            return []

        colours = {"critical": theme.RED, "warning": theme.AMBER,
                   "ok": theme.GREEN, "unknown": theme.BLUE}
        out = []
        for alarm in alarms:
            # Fixed-width columns first, free text last. An alarm name is arbitrary prose —
            # "High pNic error rate detected. Check the host's vSAN performance view for
            # details" — so padding it to a guessed width pushed the date off the end of
            # some rows and left a gap on others. Nothing follows the name now, so it can
            # be any length and the columns before it always line up.
            line = Text()
            line.append(f"{alarm.severity:<9}",
                        style=f"bold {colours.get(alarm.severity, theme.BLUE)}")
            when = f"{alarm.time:%Y-%m-%d %H:%M}" if alarm.time else theme.DASH
            line.append(f"{when:<18}", style=theme.MUTED)
            if alarm.acknowledged:
                line.append(f"{theme.OK} ack{' ' + alarm.acknowledged_by if alarm.acknowledged_by else ''}  ",
                            style=theme.MUTED)
            line.append(alarm.name, style=theme.INK)
            out.append(("", line, None))
        return out

    def _sections(self) -> Text:
        out = Text()
        with telemetry.span("block.alarms"):
            alarms = self._alarm_block()
        blocks = self._blocks()
        if alarms:
            blocks = [(f"ALARMS ({len(alarms)})", alarms), *blocks]
        for heading, rows in blocks:
            if not rows:
                continue
            if isinstance(heading, Text):
                out.append("\n ")
                out.append_text(heading)
                out.append("\n")
            else:
                out.append(f"\n {heading}\n", style=f"bold {theme.CYAN}")
            # Per-section label width, measured. A fixed width truncated LUN device names,
            # which are exactly the strings you paste into a support ticket.
            width = max([14] + [len(str(label)) for label, _v, _s in rows if label])
            for label, value, style in rows:
                if label:
                    out.append(f"   {label:<{width}}  ", style=theme.MUTED)
                else:
                    # A blank label means a continuation line — used by the topology, which
                    # draws its own alignment and must not be indented into a label column.
                    out.append("   ")
                # A row may hand back a Text it has already coloured (service tags, an
                # address inside a sentence); a plain string takes the row style.
                if isinstance(value, Text):
                    out.append_text(value)
                    out.append("\n")
                else:
                    out.append(f"{value}\n", style=style or theme.INK)
        return out

    # What each page reads off its managed object, as whole top-level properties. Asked
    # for in one batched call before the page is built, rather than one at a time as each
    # renderer reaches for one. A property missing here is not a fault — it is fetched
    # lazily as it always was, once — so the list is an optimisation and never a contract.
    PREFETCH = {
        "vm": ("config", "guest", "summary", "runtime", "layoutEx", "snapshot"),
        "tpl": ("config", "guest", "summary", "runtime", "layoutEx", "snapshot"),
        "h": ("config", "summary", "runtime", "hardware"),
        "va": ("vAppConfig", "summary"),
        "cl": ("configurationEx", "summary"),
        "ds": ("summary", "info"),
    }

    def _slow_blocked(self) -> bool:
        """True during the first paint, for any block that has to read something.

        The rule is stricter than "does not need this page's managed object", because a
        block can read the whole inventory without touching it — the maintenance
        pre-flight walks the cluster and every VM on the host, a datastore page lists the
        hosts that mount it, the vCenter page counts everything. All free against a warm
        cache and all a round trip against a cold one, which is precisely the case the
        first paint exists for: the first page of a session, or the first after a refresh.
        """
        return getattr(self, "_fast", False)

    def _fast_sections(self) -> Text:
        """Everything the page can draw without asking the vCenter anything.

        Not a second renderer — the same one, run with the managed object withheld. Every
        builder already has that path, because a row can legitimately arrive without a
        live object (fixture data, a stale cache entry, an account that cannot see it),
        and it renders the properties the list query already collected. So the fast pass
        is free to write and cannot drift from the real page: it *is* the real page, minus
        the parts that need a round trip.

        The blocks it produces are a prefix of the full ones in the same order, so the
        second pass appends rather than reflows. Nothing the reader has already started
        reading moves under them.
        """
        self._fast = True
        try:
            with inventory.cache_only():
                return self._sections()
        except Exception as exc:  # noqa: BLE001 - the worker is still coming; never block on this
            log.debug(f"fast pass for {self.row['tag']} produced nothing: {exc}")
            return Text()
        finally:
            self._fast = False

    def live(self):
        """The page's managed object, reading each property at most once.

        Built for the duration of one page build and thrown away with it. Renderers still
        write `vm.config.hardware.device` and mean it; what changes is that the second
        renderer to write it does not pay for it again. A VM page fetched
        `VirtualMachine.config` eight separate times before this existed.
        """
        # getattr, not attribute access: a renderer is sometimes exercised against a
        # stand-in that never ran __init__, and a cache is the last thing that should
        # decide whether a block can be rendered at all.
        # The fast pass withholds the object on purpose: every builder's no-object path
        # is the content that needs no round trip, which is exactly what the first paint
        # should contain.
        if getattr(self, "_fast", False):
            return None
        if getattr(self, "_live", None) is None:
            obj = self.row.get("obj")
            if obj is None:
                return None
            session = getattr(self.app, "session", None)
            if session is None:
                return obj  # no session to prefetch through; the object still reads
            with telemetry.span("page.prefetch"):
                self._live = session.prefetch(obj, self.PREFETCH.get(self.row["tag"], ()))
        return self._live

    def _blocks(self) -> list[tuple[str, list[tuple[str, str, str | None]]]]:
        """Per-type detail. Falls back to the descriptor's own columns for simple types."""
        row = self.row
        tag = row["tag"]
        builder = {
            "vm": self._vm_blocks,
            "tpl": self._vm_blocks,
            "h": self._host_blocks,
            "ds": self._ds_blocks,
            "pg": self._net_blocks,
            "cl": self._cluster_blocks,
            "va": self._vapp_blocks,
            "rp": self._pool_blocks,
            "pod": self._pod_blocks,
            "vc": self._vcenter_blocks,
        }.get(tag)
        if builder is not None:
            return builder()

        return [
            (
                self.spec.plural,
                [(c.title(), c.full(row), theme.hexed(c.style(row) if c.style else None))
                 for c in self.spec.columns],
            )
        ]

    def _vcenter_blocks(self):
        """The vCenter itself: what answered, who as, and what is newer.

        Every value here is already in hand — the environment it connected with and the
        `about` on the session — so opening this page costs no round trip. The counts are
        read from the caches the tree has already filled for the same reason.
        """
        from .. import inventory, lifecycle

        row = self.row
        session = self.app.session
        version = row.get("about.version", "")
        build = row.get("about.build", "")

        feed = lifecycle.cached("vcenter")
        identity = [
            ("product", row.get("about.name") or "vCenter Server", None),
            ("version", version_line(version, build, feed), None),
            ("api", row.get("about.apiVersion", "") or theme.DASH, None),
            ("os", row.get("about.osType", "") or theme.DASH, None),
        ]

        identity += update_rows(lifecycle.newer(feed, version, build), feed)

        connection = [
            ("environment", row.get("env", "") or theme.DASH, None),
            ("host", f"{row.get('name', '')}:{row.get('port', 443)}", None),
            ("user", row.get("user", "") or theme.DASH, None),
            ("tls", "verification skipped" if row.get("insecure") else "verified",
             theme.hexed("warn") if row.get("insecure") else None),
        ]

        # Counted from what is already cached rather than collected again: the tree filled
        # these to draw itself, so this is a len() on a list, not a round trip.
        scope = []
        for tag, label in (("dc", "datacenters"), ("cl", "clusters"), ("h", "hosts"),
                           ("vm", "VMs"), ("tpl", "templates"), ("ds", "datastores")):
            with contextlib.suppress(Exception):
                scope.append((label, str(len(inventory.rows_for(session, tag))), None))

        return [("VCENTER", identity), ("CONNECTION", connection), ("INVENTORY", scope)]

    def _vm_blocks(self):
        row = self.row
        # A row without a live managed object (fixture data, or a stale cache entry) still
        # has every collected property, so show those rather than failing outright.
        vm = self.live()
        glyph, style = theme.power_glyph(row.get("runtime.powerState", ""))
        tools = row.get("guest.toolsRunningStatus", "")

        identity = [
            ("state", f"{glyph} {row.get('runtime.powerState', '?')}", theme.hexed(style)),
            ("guest os", row.get("config.guestFullName") or theme.DASH, None),
            ("hostname", row.get("guest.hostName") or theme.DASH, None),
            ("ip", row.get("guest.ipAddress") or theme.DASH,
             theme.IP if row.get("guest.ipAddress") else theme.MUTED),
            ("hardware", f"{row.get('config.version', '?')} · {row.get('config.firmware', '?')}", None),
        ]

        # VMware Tools deserves its own block: three separate facts (is it running, which
        # build, is that build current) that an operator reads before deciding whether a
        # guest shutdown or a keystroke injection will work at all.
        running = {
            "guestToolsRunning": ("running", theme.GREEN),
            "guestToolsNotRunning": ("not running", theme.ORANGE),
            "guestToolsExecutingScripts": ("executing scripts", theme.CYAN),
        }.get(tools, (tools or "unknown", theme.MUTED))

        currency = {
            "guestToolsCurrent": ("current", theme.GREEN),
            "guestToolsNeedUpgrade": ("upgrade available", theme.ORANGE),
            "guestToolsSupportedOld": ("old but supported", theme.ORANGE),
            "guestToolsSupportedNew": ("newer than the host", theme.CYAN),
            "guestToolsTooOld": ("unsupported — too old", theme.RED),
            "guestToolsTooNew": ("unsupported — too new", theme.RED),
            "guestToolsBlacklisted": ("blacklisted", theme.RED),
            "guestToolsUnmanaged": ("unmanaged (open-vm-tools)", theme.MUTED),
            "guestToolsNotInstalled": ("not installed", theme.ORANGE),
        }.get(row.get("guest.toolsVersionStatus2") or "", (theme.DASH, theme.MUTED))

        version = row.get("guest.toolsVersion")
        tools_block = [
            ("status", running[0], running[1]),
            ("version", str(version) if version else theme.DASH, None),
            ("currency", currency[0], currency[1]),
            (
                "guest ops",
                "available" if tools == "guestToolsRunning" else "unavailable",
                theme.GREEN if tools == "guestToolsRunning" else theme.MUTED,
            ),
        ]
        if vm is not None:
            guest = vm.guest
            found = guest_addresses(guest)
            if not found:
                # An empty section reads as a fault in this tool — it was reported as
                # one. Silence is never the answer: either the guest cannot be asked, or
                # it was asked and had nothing to say, and those are different problems.
                why, colour = address_silence(vm, guest, tools == "guestToolsRunning")
                tools_block.append(("addresses", why, colour))
            for index, (address, where) in enumerate(found):
                line = Text(address, style=theme.IP)
                if where:
                    # Which NIC it is on, in the muted grey: on a VM with two legs the
                    # addresses are the answer and the interface is what makes them
                    # actionable — which one to ssh to, which one the firewall sees.
                    line.append(f"   {where}", style=theme.MUTED)
                tools_block.append(
                    ("addresses" if index == 0 else CONTINUED, line, None)
                )
            if guest.guestFamily:
                tools_block.insert(3, ("family", guest.guestFamily, None))

        cpu = row.get("config.hardware.numCPU", 0)
        memory = row.get("config.hardware.memoryMB", 0)
        resources = [
            ("cpu", f"{cpu} vCPU", None),
            ("memory", f"{memory / 1024:.0f} GB" if memory >= 1024 else f"{memory} MB", None),
        ]

        network, storage = [], []
        if vm is None:
            return [
                ("IDENTITY", identity),
                ("VMWARE TOOLS", tools_block),
                ("RESOURCES", resources),
            ]

        # Devices need the live object; a template that was just deleted would raise here.
        try:
            cards = list(ops.nics(vm))
            # Measured, like everywhere else: a 21-character portgroup name ran straight
            # into the backing type with no space at all.
            net_width = min(max(
                (len(ops.network_name(self.app.session, d)) for d in cards), default=18
            ) + 2, 34)
            for device in cards:
                connected = bool(device.connectable and device.connectable.connected)
                line = Text()
                line.append(f"{ops.network_name(self.app.session, device):<{net_width}}",
                            style=theme.INK)
                line.append(f"{ops.backing_kind(device):<6}", style=theme.MUTED)
                line.append(f"{device.macAddress or theme.DASH:<19}", style=theme.MAC)
                line.append(
                    "connected" if connected else "disconnected",
                    style=theme.state_colour("connected" if connected else "disconnected"),
                )
                network.append((ops.nic_label(device), line, None))
            for device in ops.disks(vm):
                backing = device.backing
                thin = getattr(backing, "thinProvisioned", False)
                filename = getattr(backing, "fileName", "") or ""
                # "[NFS-01] vm/vm.vmdk" — the datastore matters because one VM's disks can
                # live on several, and that is invisible from a single "committed" figure.
                store = filename.split("]")[0].lstrip("[") if "]" in filename else theme.DASH
                line = Text()
                line.append(f"{device.capacityInKB * 1024 / GB:>7.0f} GB  ",
                            style=theme.DISK)
                line.append(f"{'thin' if thin else 'thick':<6}", style=theme.MUTED)
                line.append(f"{store:<18}", style=theme.CYAN)
                line.append(filename.split("] ")[-1] if "] " in filename else "",
                            style=theme.MUTED)
                storage.append((ops.disk_label(device), line, None))
        except Exception as exc:  # noqa: BLE001 - a partial view beats an empty screen
            network.append(("error", str(exc), theme.RED))

        properties = [
            (key, "(withheld)" if "password" in key.lower() else (value or theme.DASH), None)
            for key, value, _label in ops.vapp_properties(vm)
        ] if vm is not None else []

        try:
            flagged = self._vm_flags(vm, self._storage_info(vm) if vm is not None else None)
        except Exception:  # noqa: BLE001 - a flag that cannot be read is not an error
            flagged = []

        return [
            ("IDENTITY", flagged + identity),
            ("UTILISATION", self._vm_utilisation(vm)),
            ("VMWARE TOOLS", tools_block),
            ("RESOURCES", resources),
            ("NETWORK", network),
            # A blank line between the totals and the disks that make them up: they are
            # two different readings, and running them together invites reading a
            # per-disk size as if it were one of the figures above.
            ("STORAGE", self._vm_storage_rows(vm)
             + ([("", Text(""), None)] if storage else []) + storage
             + self._cdrom_rows(vm)),
            ("GUEST FILESYSTEMS", self._guest_filesystems(vm)),
            ("OVF PROPERTIES", properties),
        ]

    def _vm_flags(self, vm, info) -> list:
        """The things about a VM you want to know before you touch it, as chips.

        A snapshot nobody remembers taking, a CD device pinning the VM to one host, a
        question the VM is blocked on. Each is invisible in every list and each turns a
        routine operation into an incident — so they go at the top of the page rather than
        in the section they technically belong to.
        """
        chips_out: list[tuple[str, str]] = []

        if info is not None and info.snapshots:
            oldest = max(snapshot.age_days for snapshot in info.snapshots)
            # Age is the warning, not the snapshot: one taken this morning is a backup,
            # one from last year is a datastore leak nobody is watching.
            colour = (theme.RED if oldest > 90 else
                      theme.ORANGE if oldest > 7 else theme.SNAPSHOT)
            label = storage_mod.plural(len(info.snapshots), "SNAPSHOT").upper()
            chips_out.append((f"{label} · {oldest}d", colour))

        for device in self._cdroms(vm):
            what, connected = ops.cdrom_attachment(device)
            if what and connected:
                # Loud on purpose: this is why the VM will not vMotion.
                name = what.rsplit("/", 1)[-1] if "/" in what else what
                chips_out.append((f"CDROM · {name}", theme.AMBER))

        if self.row.get("runtime.question") is not None:
            chips_out.append(("BLOCKED ON A QUESTION", theme.RED))

        if not chips_out:
            return []
        return [("flags", chips(chips_out), None)]

    def _cdroms(self, vm) -> list:
        if vm is None:
            return []
        try:
            return ops.cdroms(vm)
        except Exception:  # noqa: BLE001
            return []

    def _cdrom_rows(self, vm) -> list:
        """One row per CD device that is attached to something."""
        out = []
        for index, device in enumerate(self._cdroms(vm), start=1):
            what, connected = ops.cdrom_attachment(device)
            if not what:
                continue
            line = Text(what if connected else f"{what} (disconnected)",
                        style=theme.AMBER if connected else theme.MUTED)
            if connected:
                line.append("   pins this VM to its host", style=theme.MUTED)
            out.append((f"cdrom{index}", line, None))
        return out

    def _snapshot_rows(self, info) -> list:
        """The tree, read-only: when each was taken, how old, and what it is holding.

        No create, no revert, no delete — on either surface. A snapshot operation on the
        wrong VM is unrecoverable, and this tool has no business making it two keystrokes
        away.
        """
        if info is None or not info.snapshots:
            return []

        oldest = max(snapshot.age_days for snapshot in info.snapshots)
        head = Text(human_bytes(info.snapshot_bytes), style=theme.SNAPSHOT)
        head.append(f"   {storage_mod.plural(len(info.snapshots), 'snapshot')}",
                    style=theme.MUTED)
        head.append(f" · oldest {oldest} days",
                    style=theme.RED if oldest > 90 else
                    theme.ORANGE if oldest > 7 else theme.MUTED)
        rows = [("snapshots", head, None)]

        for snapshot in info.snapshots:
            line = Text("  " * snapshot.depth)
            line.append(f"{theme.CURSOR if snapshot.current else ' '} ",
                        style=theme.AMBER)
            line.append(f"{theme.elide(snapshot.name, 33):<35}",
                        style=theme.INK if snapshot.current else theme.MUTED)
            when = snapshot.created
            line.append(f"{when:%Y-%m-%d %H:%M}  " if when else " " * 18,
                        style=theme.MUTED)
            line.append(f"{snapshot.age_days:>4}d  ",
                        style=theme.RED if snapshot.age_days > 90 else
                        theme.ORANGE if snapshot.age_days > 7 else theme.MUTED)
            if snapshot.size is not None:
                line.append(f"{human_bytes(snapshot.size):>9}  ", style=theme.SNAPSHOT)
            # With memory is the difference between a revert that resumes and one that
            # boots, and it is the difference between a small file and one the size of RAM.
            line.append("with memory" if snapshot.has_memory else "disk only",
                        style=theme.MUTED)
            if snapshot.quiesced:
                line.append("  quiesced", style=theme.MUTED)
            rows.append((" ", line, None))
        return rows

    def _storage_info(self, vm):
        """One read per page: the policy lookup is a second endpoint, not a free call."""
        from .. import storage as storage_info

        if self._storage_cache is None:
            self._storage_cache = storage_info.vm_storage(self.app.session, vm)
        return self._storage_cache

    def _vm_storage_rows(self, vm):
        """What the VM occupies, on one axis, with each number named for what it is.

        The page used to show ``committed / (committed + uncommitted)`` as a percentage
        bar. That is not a usage figure: for any thick-provisioned VM it sits near 100%
        and turns red, and on vSAN the committed side silently includes every replica the
        policy demands. A 50 GB disk reporting "96% of 106 GB" told nobody anything.

        Three figures replace it, and thin provisioning is precisely the case where they
        differ: what the guest was promised, what the datastore has actually handed over,
        and what it would owe if every thin disk filled. They are three points on one
        axis, so they are drawn on one — a bar filled to what is written, with the other
        two marked where they fall.
        """
        try:
            info = self._storage_info(vm)
        except Exception as exc:  # noqa: BLE001
            return [("", Text(f"storage unreadable: {fault_text(exc)}", style=theme.MUTED), None)]

        ceiling = info.ceiling
        pct = info.written_pct

        allocated = Text(human_bytes(info.configured), style=theme.DISK)
        allocated.append(f"   {self._disk_note(vm)}", style=theme.MUTED)
        rows = [("allocated", allocated, None)]

        # The disks and nothing else. The swap object is not disk usage by any reading an
        # operator means, and on a VM with more memory than disk it is the majority of
        # every other figure vSphere reports — so it gets its own line below.
        figures = f"{human_bytes(info.written)} of {human_bytes(info.configured)}"
        cells = self.bar_cells_for(LABEL, [figures])
        # The bar keeps the usage gradient: its colour answers "how full", which is a
        # different question from "which part of the VM is this" — that is what the
        # figures below are coloured for.
        bar = Text(theme.bar(pct, cells), style=theme.gradient(pct))
        bar.append(f" {figures}", style=theme.INK)
        bar.append(f"  {pct:.0f}%", style=theme.MUTED)
        rows.append(("written", bar, None))

        if info.swap:
            swap = Text(human_bytes(info.swap), style=theme.SWAP)
            swap.append("   memory that is not reserved, while the VM runs",
                        style=theme.MUTED)
            rows.append(("swap", swap, None))

        terms = info.ceiling_terms()
        if len(terms) > 1 or ceiling > info.configured * 1.01:
            # Where the maximum comes from, rather than a caret pointing at it: the figure
            # is mostly the swap object for any VM with more memory than disk, and a mark
            # on the axis said "this is how far the disks could grow", which it is not.
            sum_line = Text()
            for index, (what, amount, part) in enumerate(terms):
                if index:
                    sum_line.append("  +  ", style=theme.MUTED)
                colour = theme.STORAGE_PART[part]
                sum_line.append(human_bytes(amount), style=colour)
                sum_line.append(f" {what}", style=colour)
            sum_line.append("  =  ", style=theme.MUTED)
            sum_line.append(human_bytes(ceiling), style=theme.AMBER)
            rows.append(("maximum", sum_line, None))

        rows += self._snapshot_rows(info)

        if info.policy:
            rows.append(("policy", Text(info.policy.name, style=theme.INK), None))
            tags = info.policy.tags()
            if tags:
                # The rules on their own line as chips: the name is what the policy is
                # called, these are what it does, and running them into one sentence made
                # the reader parse a line they should be able to scan.
                rows.append((" ", chips([(text, POLICY_COLOURS[kind]) for text, kind in tags]),
                             None))
        return rows

    def _disk_note(self, vm) -> str:
        """"across 2 disks, both thin" — the fact the three figures follow from."""
        try:
            disks = list(ops.disks(vm))
        except Exception:  # noqa: BLE001
            return ""
        if not disks:
            return ""
        thin = sum(1 for d in disks if getattr(d.backing, "thinProvisioned", False))
        noun = "disk" if len(disks) == 1 else "disks"
        if thin == len(disks):
            shape = "thin" if len(disks) == 1 else "all thin"
        elif not thin:
            shape = "thick" if len(disks) == 1 else "all thick"
        else:
            shape = f"{thin} thin, {len(disks) - thin} thick"
        return f"across {len(disks)} {noun}, {shape}"

    def _guest_filesystems(self, vm):
        """The only storage percentage that means anything: what the guest reports.

        Everything else on this page is an allocation figure. This is usage.
        """
        try:
            info = self._storage_info(vm)
        except Exception:  # noqa: BLE001
            return []

        if not info.mounts:
            if info.tools_running:
                return [("", Text("Tools is running but reports no filesystems",
                                  style=theme.MUTED), None)]
            return [("", Text("needs VMware Tools", style=theme.MUTED), None)]

        width = min(max(len(m.path) for m in info.mounts) + 1, 24)
        figures = self.fit_figures(
            width,
            {m.path: f"{human_bytes(m.used)} used of {human_bytes(m.capacity)}"
             for m in info.mounts},
            {m.path: f"{human_bytes(m.used)} / {human_bytes(m.capacity)}"
             for m in info.mounts},
        )
        cells = self.bar_cells_for(width, figures.values())
        rows = []
        for mount in sorted(info.mounts, key=lambda m: m.path):
            line = Text(f"{mount.path[:width - 1]:<{width}}", style=theme.INK)
            line.append(f"{theme.bar_pct(mount.pct, cells)}  ",
                        style=theme.gradient(mount.pct))
            line.append(figures[mount.path], style=theme.MUTED)
            rows.append(("", line, None))
        return rows

    def _vm_utilisation(self, vm):
        """Live CPU, memory, storage and throughput for one VM.

        Each bar is a percentage of that VM's *own* allocation, which is the only reading
        that means anything here: 80% of two vCPUs and 80% of thirty-two are the same
        colour and the same problem.
        """
        if self.row.get("runtime.powerState") != "poweredOn":
            # A powered-off VM reports zeroes, and a dashboard of empty bars reads as
            # "idle" rather than "off".
            return []

        try:
            live = metrics.vm_metrics(self.app.session, vm)
        except Exception as exc:  # noqa: BLE001 - counters must never break the page
            return [("", Text(f"counters unavailable: {fault_text(exc)}", style=theme.MUTED), None)]

        consumed = f"{live.consumed_mb / 1024:.1f} / {live.total_mb / 1024:.1f} GB"
        head = [
            f"{live.cpu_mhz / 1000:.2f} / {live.cpu_max_mhz / 1000:.2f} GHz",
            f"{live.active_mb / 1024:.1f} / {live.total_mb / 1024:.1f} GB",
        ]
        # "on the host" is the gloss on a number that routinely exceeds 100%; useful, but
        # the first thing to go when the line will not fit.
        figures = self.fit_figures(LABEL, [*head, f"{consumed} on the host"],
                                   [*head, consumed])
        # LABEL is the width _sections gives a label; these rows carry one, unlike the
        # full-width filesystem rows above.
        cells = self.bar_cells_for(LABEL, figures)

        def row(label, pct, detail, flat=False):
            # `flat` opts out of the usage gradient. A VM consuming all of its configured
            # memory is the normal steady state, not a warning — the same argument as the
            # task progress bar. Red that is always on stops meaning anything. The real
            # memory-pressure signals here are active%, ballooning and swapping.
            colour = theme.CYAN if flat else theme.gradient(pct)
            line = Text(f"{theme.bar_pct(pct, cells)}  ", style=colour)
            line.append(detail, style=theme.MUTED)
            return (label, line, None)

        out = [
            row("cpu", live.cpu_pct, figures[0]),
            row("mem active", live.active_pct, figures[1]),
            row("mem consumed", live.consumed_pct, figures[2], flat=True),
        ]

        throughput = Text()
        throughput.append(f"net {_rate(live.net_kbps):<11}", style=theme.MAC)
        throughput.append(f"disk r {_rate(live.disk_read_kbps):<11}", style=theme.CYAN)
        throughput.append(f"w {_rate(live.disk_write_kbps):<11}", style=theme.CYAN)
        if live.latency_ms:
            # Latency is the number that says whether the storage is coping. Thresholds
            # are the usual ones: 20 ms is where guests start noticing.
            colour = (theme.GREEN if live.latency_ms < 10
                      else theme.ORANGE if live.latency_ms < 20 else theme.RED)
            throughput.append(f"{live.latency_ms:.0f} ms", style=colour)
        out.append(("throughput", throughput, None))

        # Ballooning or swapping means the host is under memory pressure and taking it out
        # on this guest. Silence is the normal case, so these rows only appear when they
        # have something to say.
        if live.balloon_mb or live.swapped_mb:
            pressure = Text()
            pressure.append(f"balloon {live.balloon_mb:,.0f} MB", style=theme.ORANGE)
            pressure.append(f"   swapped {live.swapped_mb:,.0f} MB",
                            style=theme.RED if live.swapped_mb else theme.MUTED)
            out.append(("pressure", pressure, None))

        if live.uptime_s:
            days, rest = divmod(live.uptime_s, 86400)
            hours, minutes = divmod(rest // 60, 60)
            uptime = f"{days}d {hours}h {minutes}m" if days else f"{hours}h {minutes}m"
            out.append(("uptime", Text(uptime, style=theme.INK), None))
        return out

    def _host_blocks(self):
        from .. import lifecycle

        row = self.row
        blocks = [
            (
                "STATE",
                [
                    (
                        "connection",
                        row.get("runtime.connectionState", "?"),
                        theme.state_colour(row.get("runtime.connectionState")),
                    ),
                    (
                        "maintenance",
                        "yes" if row.get("runtime.inMaintenanceMode") else "no",
                        theme.WARN_C if row.get("runtime.inMaintenanceMode") else theme.MUTED,
                    ),
                    ("version", version_line(row.get("config.product.version", "?"),
                                              row.get("config.product.build", "?"),
                                              lifecycle.cached("esxi"), prefix="ESXi "),
                     None),
                    *_update_row(row),

                ],
            ),
            (
                "HARDWARE",
                [
                    ("model", f"{row.get('summary.hardware.vendor', '')} "
                              f"{row.get('summary.hardware.model', '')}".strip(), None),
                    ("cpu", f"{row.get('summary.hardware.numCpuPkgs', 0)} × "
                            f"{row.get('summary.hardware.cpuModel', '?')}", None),
                    ("cores", f"{row.get('summary.hardware.numCpuCores', 0)} @ "
                              f"{row.get('summary.hardware.cpuMhz', 0)} MHz", None),
                    ("memory", human_bytes(row.get("summary.hardware.memorySize")), None),
                ],
            ),
            ("LOAD", self._host_load(row)),
            ("EVACUATION", self._evacuation_rows(row)),
        ]

        # The deep configuration is one extra call for one host — cheap here, and far too
        # expensive to put in the host *list*, which must stay a single batched call.
        host = self.live()
        if host is None:
            return blocks

        try:
            with telemetry.span("block.host.configuration"):
                detail = hostinfo.gather(self.app.session, host)
        except Exception as exc:  # noqa: BLE001 - a partial view beats an empty screen
            return [*blocks, ("CONFIGURATION", [("error", str(exc), theme.RED)])]

        # Measured once per block rather than per row: every row in a column has to agree
        # about its width or they do not line up at all.
        pnic_w = _widths(detail.pnics, lambda n: n.mac, lambda n: n.speed,
                         lambda n: n.driver, lambda n: n.driver_version or theme.DASH)
        vmk_w = _widths(detail.vmknics, lambda v: v.address, lambda v: v.portgroup,
                        lambda v: v.mtu)
        hba_w = _widths(detail.hbas, lambda h: h.model, lambda h: h.driver or theme.DASH,
                        lambda h: h.protocol or theme.DASH)
        lun_w = lun_widths(detail.luns)

        blocks.append(
            (
                "NETWORK TOPOLOGY",
                [("", text, theme.CYAN if hint == "head" else
                  theme.MUTED if hint == "muted" else theme.INK)
                 for text, hint in hostinfo.topology(detail.switches)],
            )
        )
        blocks.append(
            (
                "PHYSICAL NICS",
                [(nic.device, _pnic_line(nic, pnic_w), None) for nic in detail.pnics],
            )
        )
        blocks.append(
            (
                "VMKERNEL PORTS",
                [(vmk.device, _vmk_line(vmk, vmk_w), None) for vmk in detail.vmknics],
            )
        )
        blocks.append(
            (
                "STORAGE ADAPTERS",
                [(hba.device, _hba_line(hba, hba_w), None) for hba in detail.hbas],
            )
        )
        blocks.append(
            (
                "STORAGE DEVICES",
                # No label: the identifier is on the line itself, at the end. As a label
                # it set the section's whole column width to its own length and pushed
                # every readable column off the right of the pane.
                [("", _lun_line(lun, lun_w), None) for lun in detail.luns],
            )
        )
        return blocks

    def _evacuation_rows(self, row):
        """What entering maintenance mode would involve, before you ask for it.

        Slow-pass only. It reads the cluster, its peers and every VM on this host — it
        does not happen to need *this* host's managed object, which is why withholding
        that was not enough to keep it off the first paint.

        vCenter tells you a VM cannot be migrated at the moment it fails to migrate it,
        with the host half evacuated and DRS retrying. The reasons that account for almost
        all of it are knowable in advance.
        """
        if self._slow_blocked():
            return []
        try:
            with telemetry.span("block.host.evacuation"):
                plan = hostinfo.evacuation(self.app.session, row)
        except Exception:  # noqa: BLE001 - a pre-flight that fails is not an error page
            return []
        if not plan.peers:
            return [("", Text("no other host in this cluster to move anything to",
                              style=theme.ORANGE), None)]

        vms = Text(f"{plan.running} running", style=theme.INK)
        if plan.stopped:
            vms.append(f" · {plan.stopped} off", style=theme.MUTED)
            vms.append("   powered-off VMs stay registered here", style=theme.MUTED)
        rows = [("vms to move", vms, None)]

        memory = Text(f"{plan.memory_needed / 1024:.0f} GB", style=theme.INK)
        memory.append(f" needed · {plan.memory_free / 1024:.0f} GB free on "
                      f"{plan.peers} other host{'s' if plan.peers != 1 else ''}",
                      style=theme.MUTED)
        if not plan.fits:
            memory.append("   will not fit", style=theme.RED)
        rows.append(("memory", memory, theme.GREEN if plan.fits else None))

        if not plan.blocked:
            rows.append(("blocked", Text(f"{theme.OK} nothing stops these VMs moving",
                                         style=theme.GREEN), None))
            return rows

        rows.append(("blocked", Text(f"{len(plan.blocked)} cannot move", style=theme.RED), None))
        for name, why in plan.blocked[:8]:
            line = Text(f"{theme.elide(name, 30):<32}", style=theme.INK)
            line.append(why, style=theme.ORANGE)
            rows.append((" ", line, None))
        return rows

    def _host_load(self, row):
        """CPU and memory usage, coloured by the gradient rather than by three buckets."""
        from ..objects import _host_cpu_pct, _host_mem_pct

        cells = self.bar_cells(BARE_RESERVE)
        out = []
        for label, pct in (("cpu", _host_cpu_pct(row)), ("memory", _host_mem_pct(row))):
            out.append((label, theme.bar_pct(pct, cells), theme.gradient(pct)))
        out.append(("vms", str(len(row.get("vm") or [])), None))
        return out

    def _ds_blocks(self):
        row = self.row
        capacity = row.get("summary.capacity", 0)
        free = row.get("summary.freeSpace", 0)
        pct = ((capacity - free) / capacity * 100) if capacity else 0
        return [
            (
                "CAPACITY",
                [
                    ("type", row.get("summary.type", "?"), None),
                    ("capacity", human_bytes(capacity), None),
                    ("free", human_bytes(free), theme.GREEN),
                    # Gradient rather than three buckets: 79% and 81% are not meaningfully
                    # different, and a hard jump at the boundary implies they are.
                    ("used", f"{theme.bar(pct, self.bar_cells(BARE_RESERVE))} {pct:.0f}%",
                     theme.gradient(pct)),
                ],
            ),
            (
                "ATTACHED",
                self._ds_hosts() + self._ds_gaps() + [
                    (
                        "accessible",
                        "yes" if row.get("summary.accessible") else "no",
                        theme.state_colour(row.get("summary.accessible")),
                    ),
                ],
            ),
            ("WHERE THE SPACE WENT", self._ds_breakdown_rows()),
            (self._vsan_heading(), self._vsan_rows()),
            (
                self._heading_with_hint(
                    f"VIRTUAL MACHINES ({len(row.get('vm') or [])})",
                    "space",
                    ("collapse" if self._disks_expanded else "expand") + " disk lists",
                ),
                self._datastore_vms(),
            ),
        ]

    def _net_blocks(self):
        row = self.row
        return [
            (
                "NETWORK",
                [
                    ("type", row.get("_kind", "std"), None),
                    ("vlan", row.get("_vlan", theme.DASH), None),
                    ("switch", row.get("_switch", theme.DASH), None),
                    ("ports", row.get("_ports", theme.DASH), None),
                    ("hosts", str(len(row.get("host") or [])), None),
                ],
            ),
            # "31 VMs" answers nothing useful. Which thirty-one is the actual question.
            (f"VIRTUAL MACHINES ({len(row.get('vm') or [])})", self._network_vms()),
        ]

    def _attached_rows(self):
        """The VMs this network or datastore carries, resolved through the cache."""
        from .. import inventory

        refs = {ref._moId for ref in (self.row.get("vm") or [])}
        if not refs:
            return []
        try:
            rows = [r for r in inventory.rows_for(self.app.session, "vm") if r["moref"] in refs]
            rows += [r for r in inventory.rows_for(self.app.session, "tpl") if r["moref"] in refs]
        except Exception:  # noqa: BLE001
            return []
        return sorted(rows, key=lambda r: r.get("name", "").lower())

    def _load_devices(self, rows) -> None:
        """Read every listed VM's hardware in one call, not one call per VM.

        Touching ``vm.config.hardware.device`` object by object costs a SOAP round trip
        each — measured at 38 ms apiece against a production vCenter, so a datastore
        holding fifty VMs froze the UI for two seconds. Scoped to exactly these VMs the
        same data takes 0.1 s.
        """
        if self._disk_cache:
            return
        objs = [r["obj"] for r in rows if r.get("obj") is not None]
        for moref, row in self.app.session.collect_for(objs, ("config.hardware.device",)).items():
            self._disk_cache[moref] = list(row.get("config.hardware.device") or [])

    def _disks_for(self, vm):
        return [d for d in self._disk_cache.get(vm.get("moref", ""), [])
                if isinstance(d, vim.VirtualDisk)]

    def _nics_for(self, vm):
        return [d for d in self._disk_cache.get(vm.get("moref", ""), [])
                if isinstance(d, vim.VirtualEthernetCard)]

    def _vm_head(self, vm, width: int = 26) -> Text:
        """One VM, with the columns after it lined up regardless of how long its name is."""
        glyph, style = theme.power_glyph(vm.get("runtime.powerState", ""))
        line = Text()
        line.append(f"{glyph} ", style=theme.hexed(style))
        name = vm.get("name", "")
        line.append(f"{name[:width - 1]:<{width}}", style=theme.INK)
        address = vm.get("guest.ipAddress")
        line.append(f"{address or theme.DASH:<16}", style=theme.IP if address else theme.MUTED)
        return line

    def _vapp_vms(self):
        """The VMs inside this vApp — the thing a vApp actually is.

        With a bar each for CPU and memory where the pane can hold them. A vApp is a
        handful of VMs that were deployed together and are read together: "which member is
        working" is the question you open one to answer, and a column of percentages makes
        you do the comparison yourself. Falls back to the plain sizes on a narrow pane,
        the same way the cluster's per-host table does.
        """
        from .. import inventory

        refs = {getattr(v, "_moId", "") for v in (self.row.get("vm") or [])}
        if not refs:
            return [("", Text("no VMs in this vApp", style=theme.MUTED), None)], 0
        try:
            rows = [r for r in inventory.rows_for(self.app.session, "vm") if r["moref"] in refs]
        except Exception:  # noqa: BLE001
            return [], 0

        rows.sort(key=lambda r: r.get("name", "").lower())
        width = min(max((len(r.get("name", "")) for r in rows), default=20) + 1, 40)

        # What _vm_head draws before the bars start: the power glyph, the name, and the
        # address column. Measured from the same numbers rather than guessed, because a
        # header that is two cells out is worse than no header.
        prefix = 2 + width + 16
        figures = 15  # "  2 vCPU    8 GB"
        spare = self.content_width() - SECTION_INDENT - prefix - figures
        # Three bars where they fit, two where they do not, none on a narrow pane.
        # Consumed goes first of the three: it is the steady state, and the pair that
        # answers "is this member working" is CPU and active.
        columns = 3 if spare >= 3 * (theme.BAR_MIN + PCT_CELL) else 2
        cells = theme.bar_cells(spare // columns - PCT_CELL, self.app.settings)
        gauges = spare >= 2 * (theme.BAR_MIN + PCT_CELL)

        out = []
        if gauges:
            head = Text(" " * prefix)
            names = ["CPU", "MEM ACTIVE", "MEM CONSUMED"][:columns]
            for name in names:
                head.append(f"{name:<{cells + PCT_CELL}}", style=theme.MUTED)
            head.append(f"{'SIZE':>{figures}}", style=theme.MUTED)
            out.append(("", head, None))

        for vm in rows:
            line = self._vm_head(vm, width)
            if gauges:
                line.append(_bar_cell(vm_cpu_pct(vm), bar_width=cells, pad=cells + PCT_CELL))
                line.append(_bar_cell(vm_mem_pct(vm), bar_width=cells, pad=cells + PCT_CELL))
            if gauges and columns > 2:
                # Flat, not the gradient: a VM consuming all of its configured memory is
                # normal, and a column that is always red stops meaning anything.
                line.append(_bar_cell(vm_consumed_pct(vm), bar_width=cells,
                                      pad=cells + PCT_CELL, colour=theme.CYAN))
            line.append(f"{vm.get('config.hardware.numCPU', 0):>3} vCPU  ", style=theme.MUTED)
            memory = vm.get("config.hardware.memoryMB", 0) or 0
            size = f"{memory / 1024:.0f} GB" if memory >= 1024 else f"{memory:.0f} MB"
            line.append(f"{size:>7}", style=theme.MUTED)
            out.append(("", line, None))
        return out, len(rows)

    def _pod_blocks(self):
        """A datastore cluster: what it holds, how full it is, and how SDRS treats it."""
        from .. import inventory

        row = self.row
        capacity = row.get("summary.capacity", 0) or 0
        free = row.get("summary.freeSpace", 0) or 0
        pct = ((capacity - free) / capacity * 100) if capacity else 0

        children = row.get("childEntity") or []
        refs = {getattr(c, "_moId", "") for c in children}
        try:
            stores = [r for r in inventory.rows_for(self.app.session, "ds")
                      if r["moref"] in refs]
        except Exception:  # noqa: BLE001
            stores = []

        short = {r.get("name", "?"): "{} / {}".format(
            human_bytes(r.get("summary.freeSpace", 0) or 0),
            human_bytes(r.get("summary.capacity", 0) or 0)) for r in stores}
        long = {r.get("name", "?"): "{} free of {}".format(
            human_bytes(r.get("summary.freeSpace", 0) or 0),
            human_bytes(r.get("summary.capacity", 0) or 0)) for r in stores}

        # Measured like the other name columns, then capped so a minimum bar and the
        # compact figures still fit: a fixed 27 put this line four cells past the pane on
        # an 80-column terminal, where the datastore names happen to be long.
        room = self.content_width() - SECTION_INDENT - PCT_CELL - theme.BAR_MIN - max(
            (len(f) for f in short.values()), default=0)
        width = max(12, min(max((len(n) for n in short), default=0) + 1, 27, room))

        figures = self.fit_figures(width, long, short)
        cells = self.bar_cells_for(width, figures.values())
        members = []
        for store in sorted(stores, key=lambda r: r.get("name", "").lower()):
            store_capacity = store.get("summary.capacity", 0) or 0
            store_free = store.get("summary.freeSpace", 0) or 0
            used = ((store_capacity - store_free) / store_capacity * 100) if store_capacity else 0
            line = Text(f"{store.get('name', '?')[:width - 1]:<{width}}", style=theme.INK)
            line.append(f"{theme.bar_pct(used, cells)}  ", style=theme.gradient(used))
            line.append(figures[store.get("name", "?")], style=theme.MUTED)
            members.append(("", line, None))

        return [
            (
                "CAPACITY",
                [
                    ("datastores", str(len(children)), None),
                    ("capacity", human_bytes(capacity), None),
                    ("free", human_bytes(free), theme.GREEN),
                    ("used", f"{theme.bar(pct, self.bar_cells(BARE_RESERVE))} {pct:.0f}%",
                     theme.gradient(pct)),
                ],
            ),
            ("STORAGE DRS", self._sdrs_rows()),
            (f"DATASTORES ({len(members)})", members),
        ]

    def _sdrs_rows(self):
        """Storage DRS configuration — the reason this is a cluster and not a folder."""
        config = self.row.get("podStorageDrsEntry.storageDrsConfig.podConfig")
        if config is None:
            return [("", Text("not available", style=theme.MUTED), None)]

        enabled = bool(getattr(config, "enabled", False))
        rows = [("enabled", "yes" if enabled else "no", theme.state_colour(enabled))]
        if not enabled:
            return rows

        behaviour = str(getattr(config, "defaultVmBehavior", "") or "?")
        space = getattr(config, "spaceLoadBalanceConfig", None)
        io_config = getattr(config, "ioLoadBalanceConfig", None)
        rows += [
            ("automation", behaviour,
             theme.GREEN if behaviour == "automated" else theme.ORANGE),
            ("keep vmdks together",
             "yes" if getattr(config, "defaultIntraVmAffinity", False) else "no", None),
            ("io load balancing",
             "yes" if getattr(config, "ioLoadBalanceEnabled", False) else "no",
             theme.state_colour(bool(getattr(config, "ioLoadBalanceEnabled", False)))),
        ]
        if space is not None:
            threshold = getattr(space, "spaceUtilizationThreshold", None)
            if threshold is not None:
                rows.append(("space threshold", f"{threshold}% used before it moves things",
                             None))
        if io_config is not None:
            latency = getattr(io_config, "ioLatencyThreshold", None)
            if latency is not None:
                rows.append(("io latency threshold", f"{latency} ms", None))
        return rows

    def _ds_hosts(self):
        """Which hosts can see this datastore, by name.

        A count answers "is it shared"; the names answer "why can that VM not start
        there", which is the question people actually arrive with.
        """
        from .. import inventory

        mounts = self.row.get("host") or []
        if not mounts:
            return [("hosts", theme.DASH, theme.MUTED)]
        try:
            names = {r["moref"]: r.get("name", "?")
                     for r in inventory.rows_for(self.app.session, "h")}
        except Exception:  # noqa: BLE001
            names = {}

        rows = [("hosts", str(len(mounts)), None)]
        for index, mount in enumerate(sorted(
            mounts, key=lambda m: names.get(getattr(m.key, "_moId", ""), "")
        )):
            name = names.get(getattr(mount.key, "_moId", ""), "?")
            state = getattr(getattr(mount, "mountInfo", None), "accessible", None)
            line = Text(f"{name:<30}", style=theme.INK)
            if state is not None:
                line.append("mounted" if state else "not accessible",
                            style=theme.state_colour("connected" if state else "disconnected"))
            rows.append((CONTINUED if index else "attached to", line, None))
        return rows

    def _ds_breakdown_rows(self):
        """What is using this datastore, by what the space actually is.

        vSphere reports usage as one number. This takes it apart from the VMs' own file
        layouts — the same classification each VM page makes — because the categories an
        operator can act on are not vSAN's internal ones: a snapshot can be deleted, a
        swap file cannot, and "not attributable to a VM" is its own answer.
        """
        from .. import inventory
        from .. import storage as storage_info

        row = self.row
        refs = {getattr(v, "_moId", None) for v in (row.get("vm") or [])}
        if not refs:
            return []
        try:
            vms = [v for v in inventory.rows_for(self.app.session, "vm")
                   if v["moref"] in refs]
            breakdown = storage_info.datastore_breakdown(self.app.session, row, vms)
        except Exception:  # noqa: BLE001 - the capacity block above still stands
            return []

        parts = breakdown.parts()
        if not parts or not breakdown.used:
            return []

        cells = self.bar_cells_for(LABEL, ["100.0 GB  100%"])
        rows = []
        for label, size, part in parts:
            pct = size / breakdown.used * 100
            colour = theme.STORAGE_PART[part]
            line = Text(theme.bar(pct, cells), style=colour)
            line.append(f" {human_bytes(size)}", style=theme.INK)
            line.append(f"  {pct:.0f}%", style=theme.MUTED)
            rows.append((label, line, None))

        rows.append((CONTINUED,
                     Text(f"{breakdown.vms} VMs read · a VM's files are counted where they "
                          f"live, so one spanning two datastores is not counted twice",
                          style=theme.MUTED), None))
        if breakdown.unattributed:
            rows.append((CONTINUED,
                         Text("what is left is vSAN's own objects, templates, and anything "
                              "this datastore does not list as a VM", style=theme.MUTED),
                         None))
        return rows

    def _vsan_heading(self):
        """The block heading carries the hint, with the key coloured like a key.

        Not the row label — that column is measured from its longest entry, so a hint
        there widens it for every row on the page — and not the header row either, which
        is already sized to the pane.
        """
        if self.row.get("summary.type") != "vsan":
            return "VSAN"
        return self._heading_with_hint(
            "VSAN", "b",
            ("collapse" if self._groups_expanded else "expand") + " disk groups",
        )

    def _heading_with_hint(self, title: str, key: str, what: str) -> Text:
        """A section heading followed by the shortcut that opens what is inside it."""
        heading = Text(title, style=f"bold {theme.CYAN}")
        heading.append("   ")
        heading.append_text(key_hint(key, what))
        return heading

    def _vsan_rows(self):
        """vSAN settings, limited to what the core API actually exposes.

        Deduplication and compression live in the vSAN Management SDK — a separate endpoint
        this tool does not speak — so they are named as unavailable rather than guessed at.
        """
        if self.row.get("summary.type") != "vsan":
            return []

        from .. import inventory

        rows = []
        balance: list = []
        try:
            clusters = inventory.rows_for(self.app.session, "cl")
        except Exception:  # noqa: BLE001
            return []

        for cluster in clusters:
            config = getattr(cluster.get("obj"), "configurationEx", None)
            vsan = getattr(config, "vsanConfigInfo", None)
            if vsan is None or not vsan.enabled:
                continue
            default = getattr(vsan, "defaultConfig", None)
            esa = getattr(vsan, "vsanEsaEnabled", None)
            rows += [
                ("cluster", cluster.get("name", "?"), None),
                ("architecture", "ESA (express storage)" if esa else "OSA (original)", None),
                ("enabled", "yes", theme.GREEN),
                ("auto-claim disks",
                 "yes" if getattr(default, "autoClaimStorage", False) else "no", None),
            ]
            checksum = getattr(default, "checksumEnabled", None)
            if checksum is not None:
                rows.append(("checksum", "yes" if checksum else "no",
                             theme.state_colour(bool(checksum))))
            balance = self._vsan_balance_rows(cluster)
            break

        if rows:
            rows += self._vsan_health_rows(cluster, esa=bool(esa))
            rows.append((
                CONTINUED,
                Text("the health check catalogue, dedup savings and per-object compliance "
                     "are reported only by the vSAN Management API, which this tool does "
                     "not speak", style=theme.MUTED),
                None,
            ))
        return rows + balance

    def _vsan_health_rows(self, cluster, *, esa: bool):
        """What you watch during maintenance: are all the nodes there, and is it rebuilding.

        A vSAN partition is the condition that halves your availability while every VM
        keeps running, so the membership check is stated even when it passes — a silent
        check is one nobody knows is being made.
        """
        from .. import inventory
        from .. import storage as storage_info

        prefix = cluster.get("path", "").rstrip("/") + "/"
        try:
            hosts = [r for r in inventory.rows_for(self.app.session, "h")
                     if r.get("path", "").startswith(prefix)]
            status = storage_info.vsan_status(self.app.session, hosts, esa=esa)
        except Exception:  # noqa: BLE001 - the rest of the page is still worth showing
            return []
        if not status.nodes:
            return []

        rows = []
        line = Text(f"{len(status.nodes)} node{'s' if len(status.nodes) != 1 else ''}",
                    style=theme.INK)
        unhealthy = [n for n in status.nodes if n.health != "healthy"]
        if unhealthy:
            line.append(f" · {len(unhealthy)} not healthy: "
                        + ", ".join(f"{n.host} ({n.health})" for n in unhealthy[:3]),
                        style=theme.RED)
        else:
            line.append("   all healthy", style=theme.GREEN)
        master = next((n.host for n in status.nodes if n.state == "master"), "")
        if master:
            line.append(f" · master {short_host(master)}", style=theme.MUTED)
        rows.append(("nodes", line, None))

        if status.partitioned:
            seen = ", ".join(f"{short_host(n.host)} sees {n.members}" for n in status.nodes)
            rows.append(("partition",
                         Text(f"{theme.WARN} nodes disagree about membership — {seen}",
                              style=theme.RED), None))
        else:
            rows.append(("partition",
                         Text(f"{theme.OK} every node sees all {len(status.nodes)}",
                              style=theme.GREEN), None))

        if status.resync_objects:
            resync = Text(f"{status.resync_objects} object"
                          f"{'s' if status.resync_objects != 1 else ''}", style=theme.ORANGE)
            if status.resync_bytes:
                resync.append(f" · {human_bytes(status.resync_bytes)} left",
                              style=theme.ORANGE)
            resync.append("   a host taken out now would rebuild twice", style=theme.MUTED)
            rows.append(("resyncing", resync, None))
        else:
            rows.append(("resyncing",
                         Text(f"{theme.OK} nothing — safe to take a host out",
                              style=theme.GREEN), None))

        if status.capacity:
            cells = self.bar_cells_for(LABEL, [f"{human_bytes(status.used)} of "
                                               f"{human_bytes(status.capacity)}"])
            bar = Text(theme.bar(status.used_pct, cells),
                       style=theme.gradient(status.used_pct))
            bar.append(f" {human_bytes(status.used)} of {human_bytes(status.capacity)}",
                       style=theme.INK)
            bar.append(f"  {status.used_pct:.0f}%", style=theme.MUTED)
            rows.append(("raw capacity", bar, None))
            rows.append((CONTINUED,
                         Text(f"across {status.disks} capacity device"
                              f"{'s' if status.disks != 1 else ''} · "
                              f"{human_bytes(status.free)} free — before the policy's "
                              f"replicas, which is what a VM's own figures already "
                              f"account for", style=theme.MUTED), None))
        return rows

    def _vsan_esa(self) -> bool:
        from .. import inventory

        try:
            for cluster in inventory.rows_for(self.app.session, "cl"):
                config = getattr(cluster.get("obj"), "configurationEx", None)
                vsan = getattr(config, "vsanConfigInfo", None)
                if vsan is not None and vsan.enabled:
                    return bool(getattr(vsan, "vsanEsaEnabled", False))
        except Exception:  # noqa: BLE001
            pass
        return False

    def _vsan_balance_rows(self, cluster):
        """Per-host capacity usage, and how evenly it sits across that host's disks.

        The host figure alone hides the thing that bites: a rebuild targets a *disk*, so
        one device at 90% while its neighbours sit at 30% refuses writes long before the
        host looks full. vSAN health calls the gap disk balance and flags it at 30%.
        """
        from .. import inventory
        from .. import storage as storage_info

        prefix = cluster.get("path", "").rstrip("/") + "/"
        try:
            hosts = [r for r in inventory.rows_for(self.app.session, "h")
                     if r.get("path", "").startswith(prefix)]
            balance = storage_info.vsan_disk_balance(self.app.session, hosts)
        except Exception:  # noqa: BLE001 - the rest of the page is still worth showing
            return []
        if not balance:
            return []

        # Budget the row against the pane. These rows are indented to the value column,
        # so the space left is smaller than it looks — and a wrapped bar is worse than a
        # short one. The optional columns give way before the bar does.
        LABEL, PCT, DISKS, PTS = 22, 7, 7, 6   # noqa: N806 - a width budget reads as one
        SPREAD, UUID = 15, 11                  # noqa: N806
        # The section renderer indents a blank-label row by three, and this table adds two
        # of its own. Both were missing from the first budget, which overran by exactly
        # that much at narrow widths.
        INDENT = 5                             # noqa: N806
        # Full width, not indented to the value column: this is a table with its own
        # header, so the label column would cost nineteen cells to repeat what the header
        # already says — and at 100 columns that was the difference between fitting and
        # wrapping every row.
        available = self.content_width() - INDENT - LABEL - PCT - DISKS - PTS

        show_spread = available - SPREAD >= 10
        show_uuid = show_spread and available - SPREAD - UUID >= 12
        # What is left after the figures is offered to the bar; theme.bar_cells applies
        # the setting and the bounds. The pane measurement behind `available` comes from
        # the terminal size Textual reports — the same value `tput cols` would give,
        # refreshed on resize.
        spent = (SPREAD if show_spread else 0) + (UUID if show_uuid else 0)
        bar_width = theme.bar_cells(available - spent, self.app.settings)

        # ESA claims every device into one pool per host; only OSA has disk groups, and a
        # column headed for the wrong architecture is a column that teaches the wrong thing.
        grouping = "STORAGE POOL" if self._vsan_esa() else "DISK GROUP"
        header = (f"{f'HOST / {grouping}':<{LABEL}}{'USED':<{bar_width + PCT}}"
                  f"{'DISKS':<{DISKS}}")
        if show_spread:
            header += "SPREAD ACROSS DISKS"
        else:
            header += "SPREAD"
        rows = [("", Text(""), None), ("", Text("  " + header, style=theme.MUTED), None)]
        for entry in balance:
            # A disclosure triangle on the row, not just a hint in the heading: a hint
            # tells you a key exists, a triangle tells you *this line* has more behind it.
            mark = "▾" if self._groups_expanded else "▸"
            rows.append(("", self._balance_line(
                f"{mark} {short_host(entry.host)}", entry, indent=2, bold=True,
                width=bar_width, spread=show_spread), None))
            if not self._groups_expanded:
                continue
            # The group is the unit that fails and rebuilds, so it is the layer between
            # "this host is fine" and "this disk is nearly full" — indented to say so.
            for number, group in enumerate(entry.group_list, start=1):
                # The uuid, not the device name: four identical drives in a host share a
                # model and even a serial suffix, so only the group uuid is unique.
                rows.append(("", self._balance_line(
                    f"group {number}", group, indent=6, width=bar_width,
                    spread=show_spread,
                    note=group.uuid[:8] if show_uuid else ""), None))
        return rows

    def _balance_line(self, label: str, entry, *, indent: int, width: int,
                      bold: bool = False, note: str = "", spread: bool = True) -> Text:
        """One row of the balance table — a host or one of its disk groups."""
        pad = " " * indent
        line = Text(f"{pad}{label:<{24 - indent}}", style=theme.INK if bold else theme.MUTED)
        # Eighth-block resolution: every disk group on a healthy cluster sits between 16%
        # and 35%, and a whole-cell bar draws all of them the same.
        line.append_text(theme.bar_text(entry.pct, width, theme.gradient(entry.pct)))
        line.append(f"{entry.pct:>4.0f}%  ", style=theme.gradient(entry.pct))
        line.append(f"{entry.disks:<7}", style=theme.MUTED)
        if spread:
            line.append(f"{entry.low:>3.0f}% → {entry.high:>3.0f}%   ", style=theme.MUTED)
        # 30 points is where vSAN health raises it; 15 is where it is worth a look.
        colour = (theme.GREEN if entry.spread < 15
                  else theme.ORANGE if entry.spread < 30 else theme.RED)
        line.append(f"{entry.spread:>2.0f} pts", style=colour)
        if note:
            line.append(f"   {note}", style=theme.LINE)
        return line


    def _network_vms(self):
        """Which NIC connects each VM here, with its MAC — and the VM's other NICs faded.

        Chasing an ARP problem means knowing the MAC on *this* segment. The other NICs are
        shown too, dimmed, because a VM answering on the wrong interface is exactly the
        failure this view is for.
        """
        rows = self._attached_rows()
        if not rows:
            return [("", Text("nothing attached", style=theme.MUTED), None)]

        self._load_devices(rows)
        this_network = self.row.get("name", "")
        names = self._network_names()

        cards = {r["moref"]: self._nics_for(r) for r in rows}
        # Every column is measured from the data. A single long portgroup name used to run
        # straight into the connection state with no gap at all.
        net_width = min(max(
            (len(names.get(_backing_ref(d), "?"))
             for devices in cards.values() for d in devices),
            default=18,
        ) + 2, 34)

        out = []
        for vm in rows:
            out.append(("", self._vm_head(vm), None))
            for device in cards.get(vm["moref"], []):
                network = names.get(_backing_ref(device), "?")
                here = network == this_network
                connected = bool(device.connectable and device.connectable.connected)
                ink = theme.INK if here else theme.LINE

                line = Text("     ")
                label = (device.deviceInfo.label if device.deviceInfo else "nic")
                line.append(f"{theme.elide(label, 8):<9}", style=ink)
                line.append(f"{device.macAddress or theme.DASH:<19}",
                            style=theme.MAC if here else theme.LINE)
                line.append(f"{network[:net_width - 2]:<{net_width}}", style=ink)
                line.append(
                    "connected" if connected else "disconnected",
                    style=theme.state_colour("connected" if connected else "disconnected")
                    if here else theme.LINE,
                )
                out.append(("", line, None))
        return out

    def _network_names(self) -> dict[str, str]:
        """moref -> portgroup name, from the inventory cache rather than per-NIC lookups."""
        from .. import inventory

        try:
            return {r["moref"]: r.get("name", "?") for r in inventory.rows_for(self.app.session, "pg")}
        except Exception:  # noqa: BLE001
            return {}

    def _disk_line(self, device, this_store: str) -> Text:
        """One disk, dimmed when it lives on some other datastore.

        Lost in a refactor and only reachable through `e` on a datastore page, which is
        why nothing noticed: the test covering that path stubbed this very method out.
        """
        filename = getattr(device.backing, "fileName", "") or ""
        store = filename.split("]")[0].lstrip("[") if "]" in filename else ""
        here = store == this_store
        ink = theme.INK if here else theme.LINE

        line = Text("     ")
        line.append(f"{ops.disk_label(device):<8}", style=ink)
        line.append(f"{device.capacityInKB * 1024 / GB:>7.0f} GB  ",
                    style=theme.DISK if here else theme.LINE)
        line.append(f"{store:<18}", style=theme.CYAN if here else theme.LINE)
        line.append(filename.split("] ")[-1] if "] " in filename else filename,
                    style=theme.MUTED if here else theme.LINE)
        return line

    def _datastore_vms(self):
        """Every VM with a disk here, and which of its disks they are.

        A VM can straddle datastores, so naming the disks is the difference between "this
        VM is involved" and "these 200 GB are here". The disks are collapsed by default:
        on a datastore holding thirty VMs the per-disk lines buried the VM names, which are
        what the page is a list of.
        """
        rows = self._attached_rows()
        if not rows:
            return [("", Text("nothing stored here", style=theme.MUTED), None)]

        self._load_devices(rows)
        this_store = self.row.get("name", "")
        # Measured, not guessed: one long VM name used to shove every later column right.
        width = min(max((len(r.get("name", "")) for r in rows), default=20) + 1, 40)
        out = []
        for vm in rows:
            head = self._vm_head(vm, width)
            disks = self._disks_for(vm)

            if not self._disks_expanded:
                here = [d for d in disks
                        if (getattr(d.backing, "fileName", "") or "").startswith(f"[{this_store}]")]
                gb = sum(d.capacityInKB for d in here) * 1024 / GB
                # What the page is about is how much of this VM lives *here*, so the
                # collapsed line answers that without being expanded. Saying "all disks
                # (17)" and "17 here" is the same fact twice, so a straddling VM gets the
                # "of" form and everything else gets the short one.
                head = Text("▸ ", style=theme.AMBER) + head
                if len(here) == len(disks):
                    head.append(plural(len(disks), "disk"), style=theme.MUTED)
                else:
                    head.append(f"{len(here)} of {plural(len(disks), 'disk')}",
                                style=theme.AMBER)
                head.append(f" · {gb:,.0f} GB here", style=theme.DISK)
                out.append(("", head, None))
                continue

            out.append(("", Text("▾ ", style=theme.AMBER) + head, None))
            for device in disks:
                out.append(("", self._disk_line(device, this_store), None))
        return out

    def _ds_gaps(self):
        """Hosts in the same cluster that cannot see this datastore.

        A datastore mounted on three hosts of four is a placement trap: everything works
        until HA or DRS puts a VM on the fourth. vCenter shows the mounts and leaves the
        subtraction to you.
        """
        from .. import inventory

        if not self.row.get("summary.multipleHostAccess"):
            # A local disk is on one host by design. Reporting "1 of 4 hosts" about it is
            # a false alarm, and a check that cries wolf is one nobody reads.
            return []

        mounted = {getattr(getattr(mount, "key", None), "_moId", None)
                   for mount in (self.row.get("host") or [])}
        try:
            hosts = inventory.rows_for(self.app.session, "h")
            clusters = inventory.rows_for(self.app.session, "cl")
        except Exception:  # noqa: BLE001
            return []

        out = []
        for cluster in clusters:
            prefix = cluster.get("path", "").rstrip("/") + "/"
            members = [h for h in hosts if h.get("path", "").startswith(prefix)]
            if not members:
                continue
            missing = [h for h in members if h["moref"] not in mounted]
            # Only where it is a gap rather than a decision: a datastore no host in the
            # cluster mounts is another cluster's storage, not a misconfiguration here.
            if missing and len(missing) < len(members):
                line = Text(f"{len(members) - len(missing)} of {len(members)} hosts",
                            style=theme.ORANGE)
                line.append(f" in {cluster.get('name', '?')} — not on ", style=theme.MUTED)
                line.append(", ".join(short_host(h.get("name", "")) for h in missing[:4]),
                            style=theme.ORANGE)
                out.append(("mounted on", line, None))
        return out

    def _cluster_blocks(self):
        row = self.row
        summary = row.get("summary")

        capacity = [
            ("hosts", str(getattr(summary, "numHosts", 0)), None),
            ("cpu", f"{getattr(summary, 'totalCpu', 0) / 1000:.0f} GHz total", None),
            ("memory", f"{getattr(summary, 'totalMemory', 0) / 1024**3:.0f} GB total", None),
            ("evc", getattr(summary, "currentEVCModeKey", None) or theme.DASH, None),
        ]

        if self.live() is None:
            return [("CAPACITY", capacity)]

        try:
            live = metrics.cluster_metrics(self.app.session, row)
        except Exception as exc:  # noqa: BLE001
            return [("CAPACITY", capacity),
                    ("UTILISATION", [("error", str(exc), theme.RED)])]

        cells = self.bar_cells_for(LABEL, [
            f"{live.used_cpu_mhz / 1000:.1f} / {live.total_cpu_mhz / 1000:.0f} GHz",
            f"{live.consumed_mem_gb:.0f} / {live.total_mem_gb:.0f} GB",
            f"{live.active_mem_gb:.0f} / {live.total_mem_gb:.0f} GB",
        ])
        usage = [
            (
                "cpu",
                Text(f"{theme.bar_pct(live.cpu_pct, cells)}  ",
                     style=theme.gradient(live.cpu_pct))
                + Text(f"{live.used_cpu_mhz / 1000:.1f} / {live.total_cpu_mhz / 1000:.0f} GHz",
                       style=theme.MUTED),
                None,
            ),
            (
                "mem consumed",
                Text(f"{theme.bar_pct(live.consumed_pct, cells)}  ",
                     style=theme.gradient(live.consumed_pct))
                + Text(f"{live.consumed_mem_gb:.0f} / {live.total_mem_gb:.0f} GB",
                       style=theme.MUTED),
                None,
            ),
            (
                "mem active",
                Text(f"{theme.bar_pct(live.active_pct, cells)}  ",
                     style=theme.gradient(live.active_pct))
                + Text(f"{live.active_mem_gb:.0f} / {live.total_mem_gb:.0f} GB",
                       style=theme.MUTED),
                None,
            ),
            ("network", f"{live.net_kbps / 1024:.1f} MB/s across the cluster", None),
            (
                "",
                Text("consumed is what hosts handed out; active is what guests are touching "
                     "— a wide gap means reclaimable memory", style=theme.MUTED),
                None,
            ),
        ]

        # Consumed and active each get their own bar. Read as bare numbers they meant
        # comparing hosts by arithmetic; the whole point of the pair is the gap between
        # them, and a gap is something you should be able to see.
        # Every host in a cluster shares a domain, so the short name is what distinguishes
        # them — and those cells are what the gauges need.
        hosts = [
            (
                short_host(name),
                sample,
                _pct(sample.mem_consumed_gb, memory_gb),
                _pct(sample.mem_active_gb, memory_gb),
            )
            for name, sample, _capacity, memory_gb in live.hosts
        ]

        # One row per host when the pane is wide enough to hold the four columns, which is
        # how the numbers are meant to be read; two lines only when it genuinely will not
        # fit, because a wrapped row is worse than a deliberate second line.
        # Three bars share this row, so the space is split three ways before the setting
        # and the bounds are applied — otherwise each bar would claim the whole pane.
        offset = 3 + max([14] + [len(name) for name, *_ in hosts]) + 2
        share = (self.content_width() - offset - NET_COL - CPU_FIGURES - 2 * MEM_FIGURES) // 3
        cells = theme.bar_cells(share, self.app.settings)
        self._host_table_width = offset + NET_COL + CPU_FIGURES + 2 * MEM_FIGURES + 3 * cells
        self._host_table_one_line = self.content_width() >= self._host_table_width
        per_host = (
            self._host_rows(hosts, cells) if self._host_table_one_line
            else self._host_rows_narrow(hosts)
        )

        per_host.append((
            "",
            Text(f"% of each host's own memory · total {live.total_mem_gb:.0f} GB",
                 style=theme.MUTED),
            None,
        ))

        vms, agents = self._cluster_vms()
        heading = f"VIRTUAL MACHINES ({len(vms)})"
        if agents:
            # Hidden, but not silently: "5 VMs" when vCenter says 7 is a discrepancy the
            # reader has to explain to themselves.
            heading += f"   {agents} agent VMs hidden"
        return [
            ("CAPACITY", capacity),
            ("UTILISATION", usage),
            ("PER HOST", per_host),
            (heading, vms),
            ("DRS", self._drs_rows()),
            ("HIGH AVAILABILITY", self._ha_rows()),
        ]

    def _cluster_vms_rows(self):
        """(VM rows, hidden agent count) — shared by the page and the open-child picker."""
        from .. import inventory
        from ..objects import is_agent

        prefix = self.row.get("path", "").rstrip("/") + "/"
        try:
            hosts = {r["moref"] for r in inventory.rows_for(self.app.session, "h")
                     if r.get("path", "").startswith(prefix)}
            everything = [
                r for r in inventory.rows_for(self.app.session, "vm")
                if r.get("runtime.host") is not None and r["runtime.host"]._moId in hosts
            ]
        except Exception:  # noqa: BLE001
            return [], 0
        rows = [r for r in everything if not is_agent(r)]
        return sorted(rows, key=lambda r: r.get("name", "").lower()), len(everything) - len(rows)

    def _cluster_vms(self):
        """Every VM in the cluster, by name, with the host it is running on.

        The per-host table answers "how loaded is each host"; this answers "what is in
        here", which is the other half of opening a cluster. Sorted by name rather than
        grouped by host, because you arrive knowing a VM name far more often than you
        arrive knowing which host it landed on.

        Returns ``(rows, hidden_agent_count)``.
        """
        from .. import inventory

        prefix = self.row.get("path", "").rstrip("/") + "/"
        try:
            hosts = {
                r["moref"]: short_host(r.get("name", ""))
                for r in inventory.rows_for(self.app.session, "h")
                if r.get("path", "").startswith(prefix)
            }
        except Exception:  # noqa: BLE001 - the rest of the page is still worth showing
            return [], 0

        rows, agents = self._cluster_vms_rows()

        # The name is measured against the names in it rather than truncated at a number
        # somebody picked — `vcfinstaller.vcf910latest.zpod.io` was cut at twenty-five
        # characters on a pane with room for all of it. Where the pane genuinely cannot
        # hold every column, the columns give way from the right rather than the name
        # doing so: the host is already in the table above, and what an operator arrives
        # here knowing is a name.
        name_col = min(NAME_MAX, max([0] + [len(r.get("name", "")) for r in rows])) + 2
        host_col = max([0] + [len(h) for h in hosts.values()])
        budget = self.content_width() - SECTION_INDENT - LABEL - 2 - name_col
        show_host = budget >= 16 + 9 + 9 + host_col
        show_size = budget >= 16 + 9 + 9
        show_cpu = budget >= 16 + 9

        out = []
        for vm in sorted(rows, key=lambda r: r.get("name", "").lower()):
            glyph, style = theme.power_glyph(vm.get("runtime.powerState", ""))
            line = Text(f"{glyph} ", style=theme.hexed(style))
            line.append(f"{vm.get('name', '')[:name_col]:<{name_col}}", style=theme.INK)
            address = vm.get("guest.ipAddress")
            line.append(f"{address or theme.DASH:<16}",
                        style=theme.IP if address else theme.MUTED)
            if show_cpu:
                line.append(f"{vm.get('config.hardware.numCPU', 0):>3} vCPU  ",
                            style=theme.MUTED)
            if show_size:
                # A 160 MB vCLS agent reading "0 GB" looks like missing data rather than a
                # small VM, so anything under a gigabyte keeps its own unit.
                memory = vm.get("config.hardware.memoryMB", 0) or 0
                size = f"{memory / 1024:.0f} GB" if memory >= 1024 else f"{memory:.0f} MB"
                line.append(f"{size:>7}  ", style=theme.MUTED)
            if show_host:
                line.append(hosts.get(vm["runtime.host"]._moId, ""), style=theme.MUTED)
            out.append(("", line, None))
        return out, agents

    def _host_rows(self, hosts, cells: int):
        """One row per host: HOST · CPU · MEM CONSUMED · MEM ACTIVE · NET."""
        cpu_col, mem_col = cells + CPU_FIGURES, cells + MEM_FIGURES
        header = Text(
            f"{'CPU':<{cpu_col}}{'MEM CONSUMED':<{mem_col}}{'MEM ACTIVE':<{mem_col}}NET",
            style=theme.MUTED,
        )
        rows = [("HOST", header, None)]
        for name, sample, consumed_pct, active_pct in hosts:
            line = _bar_cell(sample.cpu_pct, bar_width=cells, pad=cpu_col)
            line.append(_bar_cell(consumed_pct, f"{sample.mem_consumed_gb:.0f}G",
                                  bar_width=cells, pad=mem_col))
            line.append(_bar_cell(active_pct, f"{sample.mem_active_gb:.0f}G",
                                  bar_width=cells, pad=mem_col))
            line.append(f"{sample.net_kbps / 1024:>4.1f} MB/s", style=theme.MAC)
            rows.append((name, line, None))
        return rows

    def _host_rows_narrow(self, hosts):
        """The same four metrics over two lines, for a pane too narrow for the table.

        The continuation is indented two cells rather than aligned under the value column:
        matching that column costs sixteen more and puts the line straight back off the
        edge. What has to line up is the same metric down the column, host against host.
        """
        rows = []
        for name, sample, consumed_pct, active_pct in hosts:
            first = _gauge("cpu", sample.cpu_pct, width=5)
            first.append(f"net {sample.net_kbps / 1024:>5.1f} MB/s", style=theme.MAC)

            second = Text("  ")
            second.append(_gauge("cons", consumed_pct, f"{sample.mem_consumed_gb:.0f}G", width=5))
            second.append(_gauge("act", active_pct, f"{sample.mem_active_gb:.0f}G", width=5))

            rows.append((name, first, None))
            rows.append(("", second, None))
        return rows

    def _drs_rows(self):
        """DRS configuration as vCenter stores it, decoded."""
        obj = self.live()
        config = getattr(obj, "configurationEx", None)
        drs = getattr(config, "drsConfig", None)
        if drs is None:
            return [("", Text("not available", style=theme.MUTED), None)]

        enabled = bool(drs.enabled)
        rows = [
            ("enabled", "yes" if enabled else "no", theme.state_colour(enabled)),
        ]
        if enabled:
            behaviour = str(drs.defaultVmBehavior or "")
            rows += [
                ("automation", behaviour, theme.GREEN if behaviour == "fullyAutomated"
                 else theme.ORANGE),
                # 1 is most conservative, 5 most aggressive — the number alone means little.
                ("migration threshold", f"{drs.vmotionRate} of 5 "
                 f"({'conservative' if drs.vmotionRate <= 2 else 'aggressive' if drs.vmotionRate >= 4 else 'moderate'})",
                 None),
                ("vm overrides", str(len(getattr(config, "drsVmConfig", None) or [])), None),
                ("rules", str(len(getattr(config, "rule", None) or [])), None),
            ]
            proactive = getattr(config, "proactiveDrsConfig", None)
            if proactive is not None:
                rows.append(("predictive drs", "yes" if proactive.enabled else "no",
                             theme.state_colour(proactive.enabled)))
            rows += self._drs_faults(obj)
        return rows

    def _drs_faults(self, obj):
        """VMs DRS wanted to move and could not, and moves it is waiting to be told to make.

        The reason is a fault class name — `VmToHostAntiAffinityRuleViolation` — which is
        unreadable and precise, so it is spaced into words rather than translated into
        something friendlier and wronger.
        """
        rows = []
        for fault in (getattr(obj, "drsFault", None) or []):
            for entry in (fault.faultsByVm or []):
                name = getattr(entry.vm, "name", None) or "?"
                reasons = ", ".join(_spaced(type(f).__name__) for f in (entry.fault or []))
                line = Text(f"{name}  ", style=theme.INK)
                line.append(reasons or "no reason given", style=theme.ORANGE)
                rows.append(("cannot move", line, None))

        pending = getattr(obj, "recommendation", None) or []
        if pending:
            # Fully automated DRS applies these itself, so a standing recommendation means
            # somebody has to press something.
            first = pending[0]
            line = Text(f"{len(pending)} waiting", style=theme.AMBER)
            line.append(f"   {getattr(first, 'reasonText', '') or first.type}",
                        style=theme.MUTED)
            rows.append(("recommendations", line, None))
        return rows

    def _ha_rows(self):
        """HA configuration, including the admission-control policy in words.

        Reads the same `configurationEx` the DRS block does, and through the same cache:
        two blocks asking one cluster for one property cost one round trip, not two.
        """
        obj = self.live()
        config = getattr(obj, "configurationEx", None)
        das = getattr(config, "dasConfig", None)
        if das is None:
            return [("", Text("not available", style=theme.MUTED), None)]

        enabled = bool(das.enabled)
        rows = [("enabled", "yes" if enabled else "no", theme.state_colour(enabled))]
        if not enabled:
            return rows

        rows += [
            ("host monitoring", str(das.hostMonitoring or "?"),
             theme.state_colour(str(das.hostMonitoring or "").replace("Enabled", "enabled"))),
            ("vm monitoring", str(das.vmMonitoring or "?"), None),
            ("admission control", "enabled" if das.admissionControlEnabled else "disabled",
             theme.state_colour(bool(das.admissionControlEnabled))),
        ]

        policy = das.admissionControlPolicy
        if policy is not None:
            name = type(policy).__name__.replace("ClusterFailures", "").replace("AdmissionControlPolicy", "")
            detail = ""
            if hasattr(policy, "failoverLevel"):
                detail = f"tolerate {policy.failoverLevel} host failure(s)"
            elif hasattr(policy, "cpuFailoverResourcesPercent"):
                detail = (f"reserve {policy.cpuFailoverResourcesPercent}% cpu / "
                          f"{policy.memoryFailoverResourcesPercent}% memory")
            rows.append(("policy", f"{name}  {detail}".strip(), None))

        defaults = das.defaultVmSettings
        if defaults is not None:
            rows += [
                ("isolation response", str(defaults.isolationResponse or "none"), None),
                ("restart priority", str(defaults.restartPriority or "none"), None),
            ]
        rows.append(("heartbeat datastores",
                     str(das.hBDatastoreCandidatePolicy or "?"), None))
        return rows

    def _allocation_rows(self, allocation, usage, *, cpu: bool, stats=None,
                         configured_mb: int | None = None):
        """One resource's share of a pool, in the order the H5 client reads it.

        Shares, then the floor, then the ceiling, then what is spoken for, then what is
        actually happening. Reservation is a floor and limit a ceiling, and a pool with
        neither is doing nothing — worth saying plainly rather than leaving two dashes.

        The units are not symmetric in the API: allocations arrive in MHz and MB, runtime
        memory in bytes, and quickStats memory in MB again. Every conversion is here.
        """
        if allocation is None:
            return []

        def amount(value, *, mb: bool) -> str:
            if value is None or value < 0:
                return "unlimited"
            if not value:
                return "none"
            return (f"{value / 1024:.0f} GB" if mb else
                    (f"{value / 1000:.1f} GHz" if value >= 1000 else f"{value} MHz"))

        def bytes_or_mhz(value) -> str:
            if value is None:
                return theme.DASH
            return f"{value / 1000:.1f} GHz" if cpu else f"{value / 1024**3:.0f} GB"

        mb = cpu is False
        reservation = Text(f"{amount(getattr(allocation, 'reservation', None), mb=mb):<14}",
                           style=theme.INK)
        # Expandable is the difference between a guarantee and a preference, so it reads as
        # a box rather than as the word "yes" three columns away from the number it changes.
        reservation.append_text(
            checkbox("expandable", bool(getattr(allocation, "expandableReservation", False)))
        )

        rows = [
            ("shares", shares_text(allocation), None),
            ("reservation", reservation, None),
            ("limit", amount(getattr(allocation, "limit", None), mb=mb), None),
        ]
        if configured_mb and mb:
            rows.append(("configured", f"{configured_mb / 1024:.0f} GB", None))

        if usage is not None:
            used = getattr(usage, "reservationUsed", None)
            free = getattr(usage, "unreservedForVm", None)
            if used is not None and free is not None:
                line = Text(f"{bytes_or_mhz(used):<14}", style=theme.INK)
                line.append(f"{bytes_or_mhz(free)} unreserved", style=theme.MUTED)
                rows.append(("reserved", line, None))

            overall = getattr(usage, "overallUsage", None)
            ceiling = getattr(usage, "maxUsage", None)
            if overall is not None and ceiling:
                shown = (f"{overall / 1000:.1f} / {ceiling / 1000:.0f} GHz" if cpu else
                         f"{overall / 1024**3:.0f} / {ceiling / 1024**3:.0f} GB")
                pct = overall / ceiling * 100
                cells = self.bar_cells(BARE_RESERVE + len(shown) + 2)
                line = Text(f"{theme.bar_pct(pct, cells)}  ",
                            style=theme.gradient(pct))
                line.append(shown, style=theme.MUTED)
                rows.append(("in use", line, None))

        if stats is not None:
            if cpu:
                demand = getattr(stats, "overallCpuDemand", None)
                if demand is not None:
                    rows.append(("demand", f"{demand / 1000:.1f} GHz", None))
            else:
                guest = getattr(stats, "guestMemoryUsage", None)
                host = getattr(stats, "hostMemoryUsage", None)
                if guest is not None and host is not None:
                    line = Text(f"{guest / 1024:.0f} GB", style=theme.INK)
                    line.append(f" in the guests · {host / 1024:.0f} GB on the hosts",
                                style=theme.MUTED)
                    rows.append(("consumed", line, None))
                # Silence is the normal case: ballooning and swapping only appear when the
                # host has started taking memory back, which is the one thing worth seeing.
                balloon = getattr(stats, "balloonedMemory", 0) or 0
                swapped = getattr(stats, "swappedMemory", 0) or 0
                if balloon or swapped:
                    # Only what is actually happening: "0 MB ballooned" beside a real swap
                    # figure reads as two problems where there is one.
                    line = Text()
                    if balloon:
                        line.append(f"{balloon:,.0f} MB ballooned", style=theme.ORANGE)
                    if swapped:
                        if line.plain:
                            line.append("   ")
                        line.append(f"{swapped:,.0f} MB swapped", style=theme.RED)
                    rows.append(("pressure", line, None))
        return rows

    def _pool_blocks(self):
        """A resource pool is its two allocations and what sits inside it."""
        row = self.row
        vms = self._children_rows("vm")
        pools = self._children_rows("rp") + self._children_rows("va")

        stats = row.get("summary.quickStats")
        blocks = [
            ("CPU", self._allocation_rows(row.get("config.cpuAllocation"),
                                          row.get("runtime.cpu"), cpu=True, stats=stats)),
            ("MEMORY", self._allocation_rows(
                row.get("config.memoryAllocation"), row.get("runtime.memory"), cpu=False,
                stats=stats, configured_mb=row.get("summary.configuredMemoryMB"))),
        ]
        if not blocks[0][1] and not blocks[1][1]:
            blocks = [("CONFIGURATION",
                       [("", Text("this account cannot read the pool's allocation",
                                  style=theme.MUTED), None)])]
        if pools:
            blocks.append((f"POOLS AND VAPPS ({len(pools)})", pools))
        blocks.append((f"VIRTUAL MACHINES ({len(vms)})", vms))
        return blocks

    def _children_rows(self, tag: str):
        """Objects of one type whose parent is this one, as detail rows."""
        from .. import inventory

        me = self.row["moref"]
        try:
            rows = inventory.rows_for(self.app.session, tag)
        except Exception:  # noqa: BLE001
            return []
        out = []
        for child in sorted(rows, key=lambda r: r.get("name", "").lower()):
            parent = child.get("parent")
            if getattr(parent, "_moId", None) != me:
                continue
            line = Text()
            state = child.get("runtime.powerState")
            if state:
                glyph, style = theme.power_glyph(state)
                line.append(f"{glyph} ", style=theme.hexed(style))
            line.append(child.get("name", "?"), style=theme.INK)
            out.append(("", line, None))
        return out

    def _vapp_blocks(self):
        from .. import vapps

        row = self.row
        members = vapps.members(self.app.session, row["obj"]) if row.get("obj") else []
        order = []
        for entity in members:
            glyph, style = theme.power_glyph(entity.power_state)
            order.append(
                (
                    f"group {entity.order}",
                    f"{glyph} {entity.name:<24} stop {entity.stop_action}",
                    theme.hexed(style),
                )
            )
        vms, count = self._vapp_vms()
        return [
            # No "members" line: it counted vAppConfig entries, which needs the live
            # object, so an account or a session that cannot read one showed "0" above a
            # list of four VMs. The heading below already says how many there are.
            ("STATE", [("power", row.get("_state", "?"), None)]),
            (f"VIRTUAL MACHINES ({count})", vms),
            ("START ORDER", order),
        ]

    def _actions(self) -> Text:
        out = Text()
        entries = action_table.for_row(self.row)
        if not entries:
            out.append("\n  no actions for this object type\n", style=theme.MUTED)
            out.append("  its operations belong to the objects inside it\n", style=theme.MUTED)
            return out

        out.append("\n")
        # Measured from the actions this object has, like the pane on `x` — the two are
        # the same list and were cutting their notes at two different lengths.
        label_width = max((len(a.label) for a in entries), default=0) + 2
        # What is left of this column once the key and the widest label have had their
        # share. Measured off the widget, like every other width in the app.
        try:
            column = self.query_one("#actionpane").size.width
        except Exception:  # noqa: BLE001 - before the first layout there is no width
            column = 40
        room = max(8, column - label_width - 7)
        for action in entries:
            usable = action_table.available(action, self.row)
            out.append(f"  {action.key}  ", style=theme.AMBER if usable else theme.LINE)
            out.append(f"{action.label:<{label_width}}",
                       style=theme.INK if usable else theme.MUTED)
            note, colour = _action_note(action, usable, limit=room)
            out.append(f"{note}\n" if note else "\n", style=colour)
        return out

    # ── running an action ────────────────────────────────────────────────────
    def action_shell(self) -> None:
        """Hand the terminal to ssh, and take it back when the session ends.

        The tool already knows the address, and retyping it off a screen is where
        transcription errors come from. Textual's suspend restores the terminal properly
        first — without it ssh inherits a screen in raw mode and the session is unusable.
        """
        import subprocess

        command, why = ops.ssh_target(self.row)
        if not command:
            self._say(why or "nothing to connect to", warn=True)
            return

        with self.app.suspend():
            print(f"\n{command}\n", flush=True)
            try:
                subprocess.call(command.split())
            except FileNotFoundError:
                print("ssh is not on PATH", flush=True)
            except KeyboardInterrupt:
                pass
        self._say(f"back from {command}")

    def action_events(self) -> None:
        """What vCenter has recorded about this object lately.

        On the vCenter itself there is no managed object to scope to — and none is wanted:
        an unscoped filter is every event on the vCenter, which is exactly what the root of
        the tree should show. Every other type needs its reference, since without one the
        query would silently widen from "this VM" to "everything".
        """
        if self.row.get("obj") is None and self.row["tag"] != "vc":
            self._say("this object has no live reference to read events from", warn=True)
            return
        self.app.push_screen(EventScreen(self.app.session, self.row))

    def action_actions(self) -> None:
        """Open the operations for this object. The one way to run any of them."""
        entries = action_table.for_row(self.row)
        if not entries:
            self._say("no actions for this object type — its operations belong to what is "
                      "inside it", warn=True)
            return
        self.app.push_screen(
            ActionScreen(self.row, list(entries)),
            lambda action: self._begin(action) if action else None,
        )

    def on_key(self, event) -> None:
        if self._busy:
            return
        # Expansion toggles, not operations: they change what this page shows and nothing
        # on the vCenter, so they stay on their own keys.
        if self.row["tag"] == "ds" and event.key == "space":
            event.stop()
            self._disks_expanded = not self._disks_expanded
            self.render_all()
            return
        if self.row["tag"] == "ds" and event.key == "b":
            event.stop()
            self._groups_expanded = not self._groups_expanded
            self.render_all()
            return

    def _begin(self, action) -> None:
        if action.prompt:
            self.app.push_screen(
                PromptScreen(action.prompt),
                lambda value: self._maybe_confirm(action, value),
            )
        else:
            self._maybe_confirm(action, None)

    def _begin_deploy(self, answers: dict) -> None:
        """Start the clone the form described, and report where the page reports."""
        self._say(f"deploying {answers['name']} from {self.row.get('name', '?')} …")
        self._run_deploy(self.row, answers)

    def _deploy_done(self, name: str, problem: str, failed: bool) -> None:
        """What `DeployRunner` calls back into. The Template Manager has one of these too:
        the work is shared, and where its result is shown is not."""
        if failed:
            self._say(f"deploy failed: {problem}", warn=True)
            return
        self._say(f"{theme.OK} {name} deployed")
        self.app.session.invalidate("vm")

    def _open_pane(self, action) -> None:
        """Hand off to the screen this entry names."""
        if action.opens == "services":
            from .services import ServiceScreen

            self.app.push_screen(ServiceScreen(self.row))
        elif action.opens == "console":
            # Not a fire-and-report action: its whole output is a URL to read and copy.
            urls = ops.console_url(self.app.session, self.row["obj"])
            self.app.push_screen(ConsoleScreen(self.row.get("name", ""), urls))
        elif action.opens == "inspector":
            from .inspector import InspectorScreen

            self.app.push_screen(InspectorScreen(self.app.session, self.row))
        elif action.opens == "deploy":
            from .deploy import DeployForm

            self.app.push_screen(
                DeployForm(self.app.session, self.row),
                lambda answers: self._begin_deploy(answers) if answers else None,
            )
        elif action.opens == "releases":
            from .releases import ReleaseScreen

            self.app.push_screen(ReleaseScreen(self.row))
        elif action.opens == "vmotion":
            from .vmotion import VMotionScreen

            self.app.push_screen(VMotionScreen(self.app.session, self.row))
        elif action.opens == "xvmotion":
            from .xvmotion import XvMotionWizard

            others = [name for name in config.load().environments
                      if name != getattr(getattr(self.app.session, "env", None), "name", None)]
            if not others:
                self._say("no other environment is registered to migrate into", warn=True)
                return
            self.app.push_screen(XvMotionWizard(self.app.session, self.row))

    def _maybe_confirm(self, action, value) -> None:
        if action.prompt and not value:
            return
        if action.confirm:
            self.app.push_screen(
                ConfirmActionScreen(f"{action.label} · {self.row.get('name', '')}", action.confirm),
                lambda ok: self._run(action, value) if ok else None,
            )
            return
        self._run(action, value)

    def _run(self, action, value) -> None:
        # Entries that open a screen rather than run an operation. Three of them were three
        # special cases keyed off the letter, which is how a fourth would have become a
        # fourth; the table says which now.
        if getattr(action, "opens", None):
            self._open_pane(action)
            return
        self._busy = True
        self._say(f"{action.label} …")
        self._execute(action, value)

    @work(thread=True, exclusive=True)
    @guarded
    def _execute(self, action, value) -> None:
        """vSphere calls block, so they run off the UI thread."""
        try:
            result = action.run(self.app.session, self.row, value)
            self.app.call_from_thread(self._done, f"{action.label}: {result}", False)
        except Exception as exc:  # noqa: BLE001 - reported in the pane, never a crash
            message = getattr(exc, "message", None) or str(exc)
            self.app.call_from_thread(self._done, f"{action.label} failed: {message}", True)

    def _done(self, message: str, failed: bool) -> None:
        self._busy = False
        self._say(message, warn=failed)
        self.app.session.invalidate(self.row["tag"])
        self.action_reload()

    def _say(self, message: str, *, warn: bool = False) -> None:
        self.query_one("#result", Static).update(
            Text(f" {message}", style=theme.RED if warn else theme.GREEN)
        )

    # ── navigation ───────────────────────────────────────────────────────────
    def apply_settings(self) -> None:
        """Icons and bar widths are chosen as the page is drawn, so it is drawn again."""
        self.action_reload()

        self.action_reload()

    def action_reload(self) -> None:
        from .. import inventory

        try:
            self.row = inventory.resolve_one(self.app.session, self.row["moref"], self.row["tag"])
        except Exception:  # noqa: BLE001 - the object may have just been destroyed
            self.action_leave()
            return
        self._disk_cache.clear()
        self._storage_cache = None
        self.render_all()

    def action_leave(self) -> None:
        self.app.pop_screen()

    def action_related(self) -> None:
        """Open one of the objects related to this one.

        Named for the idea rather than for the picker: the explorer runs the same thing on
        the same key, and two names for one meaning is what the keymap test reads as two
        meanings — correctly, because a key that means "open a child" on one screen and
        "go to something related" on another is two keys wearing one letter.

        A detail pane is a rendered block of text, not a widget tree, so its rows cannot be
        selected. Rather than rebuild every page as a table, the objects it lists are
        offered as a chooser — the same one-key-per-entry pattern as Ctrl+Y.
        """
        groups = self._children()
        if not groups:
            self._say("nothing related to open from here", warn=True)
            return
        self.app.push_screen(
            ChildPicker(self.row.get("name", "?"), groups),
            lambda row: self.app.push_screen(DetailScreen(row)) if row else None,
        )

    def _children(self) -> list[tuple[str, list[dict]]]:
        """Every object reachable from this page, grouped by type.

        Was a per-type list of the rows the page happened to render, which covered five
        types and stopped there: from a VM there was nothing to open at all, though the page
        names its host, its datastores and its portgroups. The rule now lives in one place
        and applies to every type — see :mod:`zcli_vsphere.related`.
        """
        from .. import related

        try:
            return related.related(self.app.session, self.row)
        except Exception:  # noqa: BLE001 - navigation must never break the page
            return []

    def action_copy_menu(self) -> None:
        items = self._copyables()
        if not items:
            self._say("nothing to copy on this object", warn=True)
            return
        self.app.push_screen(CopyScreen(self.row.get("name", "?"), items, row=self.row))

    def _copyables(self) -> list[tuple[str, str]]:
        """Values worth putting on the clipboard, most useful first.

        Ordered by what you actually reach for: an address before a moref, because one goes
        into an SSH command and the other into a script you are already editing.
        """
        row = self.row
        items: list[tuple[str, str]] = []
        tag = row["tag"]

        if tag in ("vm", "tpl"):
            items += self._vm_copyables()
        elif tag == "h":
            items += self._host_copyables()
        elif tag == "ds":
            items.append(("url", getattr(row.get("summary"), "url", "") or ""))

        # What is worth copying about an available update, and the two products differ.
        # vCenter publishes a release-notes URL; ESXi publishes none and publishes instead
        # the image profile and the patch identifier — which are the better answer anyway,
        # because they are strings you type into `esxcli software profile update` and a
        # baseline rather than a page you read.
        items += self._update_copyables()

        items += [
            ("name", row.get("name", "")),
            ("path", row.get("path", "")),
            ("moref", row.get("moref", "")),
        ]
        # A blank value is worse than a missing row: it copies nothing and says it copied.
        seen: set[str] = set()
        out = []
        for label, value in items:
            value = str(value or "").strip()
            if not value or value in seen:
                continue
            seen.add(value)
            out.append((label, value))
        return out

    def _update_copyables(self):
        """The clipboard entries for this page's available update, if it has one."""
        from .. import lifecycle

        tag = self.row["tag"]
        if tag == "h":
            feed = lifecycle.cached("esxi")
            update = lifecycle.for_host(feed, self.row)
        elif tag == "vc":
            feed = lifecycle.cached("vcenter")
            update = lifecycle.newer(feed, self.row.get("about.version", ""),
                                     self.row.get("about.build"))
        else:
            return []
        return lifecycle.copyables(update)

    def _vm_copyables(self):
        row = self.row
        items = [
            ("ip address", row.get("guest.ipAddress", "")),
            ("hostname", row.get("guest.hostName", "")),
        ]
        vm = row.get("obj")
        if vm is None:
            return items

        try:
            guest = vm.guest
            for nic in guest.net or []:
                for address in (nic.ipConfig.ipAddress if nic.ipConfig else []):
                    items.append(("address", f"{address.ipAddress}/{address.prefixLength}"))
                if nic.macAddress:
                    items.append(("mac", nic.macAddress))
        except Exception:  # noqa: BLE001 - a guest without Tools still has the rest
            pass

        try:
            for device in ops.nics(vm):
                if device.macAddress:
                    items.append(("nic mac", device.macAddress))
        except Exception:  # noqa: BLE001
            pass

        items.append(("uuid", row.get("config.uuid", "")))
        return items

    def _host_copyables(self):
        items = [("name", self.row.get("name", ""))]
        host = self.row.get("obj")
        if host is None:
            return items
        try:
            detail = hostinfo.gather(self.app.session, host)
        except Exception:  # noqa: BLE001
            return items

        for vmk in detail.vmknics:
            # The management port is the one you were looking for nine times out of ten.
            label = f"{vmk.device} ip" + (" (management)" if "management" in vmk.services else "")
            items.append((label, vmk.address))
            items.append((f"{vmk.device} mac", vmk.mac))
        for pnic in detail.pnics:
            items.append((f"{pnic.device} mac", pnic.mac))
        return items
