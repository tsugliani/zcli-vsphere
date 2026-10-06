"""One descriptor per object type; every surface reads it.

Ten types times six surfaces would be sixty places to forget something. So each type is
described once, as data, and the CLI tables, TUI lists, explorer tree, Ctrl+K palette,
``find --type`` and ``--json`` are all plain functions over these records.

Deliberately no inheritance tree: a type is a record of facts about itself.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pyVmomi import vim

from . import theme

GB = 1024**3
MB = 1024**2


def tint(role: str | None) -> str:
    """A descriptor's colour role as a hex, in the palette in force.

    Resolved at draw time rather than at import: a descriptor is built once, when the
    module loads, and the palette can be switched afterwards — by `--theme light`, or by
    somebody choosing it in F10 while the app is running.
    """
    if role and role.startswith("#"):
        return role
    return getattr(theme, role or "", "") or theme.CYAN


@dataclass(frozen=True)
class Column:
    header: str
    width: int
    get: Callable[[dict], str]
    align: str = "left"  # "right" for numerics — the rule lives here, once
    grow: bool = False  # a bar column: takes whatever the fixed columns leave over
    # Size to the longest value instead of the declared width. Names are the column an
    # operator reads, and a datastore called `storageLocal_10.0.0.51` truncated to twenty
    # cells on a 200-column terminal is the table lying about how much room it has.
    fit: bool = False
    style: Callable[[dict], str] | None = None
    raw: Callable[[dict], Any] | None = None  # machine value for --json
    # The key this column's machine value takes in a `--json` payload, where it must differ
    # from the header. The payload tracks the vSphere property and its unit —
    # `capacity_bytes` off a CAPACITY column — while the header stays the short word a
    # person scans; empty falls back to the header lowercased. See design/cli.md §zcli_json.
    json_key: str = ""
    # What to call this column, and what to put in it, where it is shown one per line
    # rather than under a table header. `ST` reads fine above a four-cell column and as
    # `st  mnt` on a detail panel it reads as neither a word nor a value. Both fall back
    # to the table forms, so a column only declares them where the short form hurts.
    label: str = ""
    long: Callable[[dict], str] | None = None

    def title(self) -> str:
        """The name to show beside a value, on its own line."""
        return self.label or self.header.lower()

    def full(self, row: dict) -> str:
        """The value to show there — in full, where there is room for it."""
        return self.long(row) if self.long else self.get(row)


@dataclass(frozen=True)
class ObjectType:
    tag: str  # "vm" — tree glyph, --type value, palette prefix
    label: str  # "Virtual machine"
    plural: str  # "VIRTUAL MACHINES" — palette group header
    vim_type: type
    props: tuple[str, ...]  # exactly what the collector fetches
    columns: tuple[Column, ...]
    search_fields: tuple[str, ...] = ("name",)
    # Which columns the Ctrl+K palette shows beside a match, by header. Empty means the
    # default — the three after the name — which is right for most types. A type sets it
    # where one of those three is noise in a *find* pane (a VM's CPU count says nothing
    # about which VM this is) or a better column sits further along (its IP address, which
    # is the thing a search off a firewall log actually matches).
    palette_preview: tuple[str, ...] = ()
    detail: Callable[[dict, Any], list[tuple[str, list[tuple[str, str]]]]] | None = None
    container: bool = False  # can hold children in the explorer
    # Title-case of the plural is right for every type but the intercapped ones:
    # "VAPPS".title() is "Vapps", and vApp is a product name, not a word.
    heading: str = ""
    # Nerd Font glyph, from the Font Awesome range (U+F000–U+F2FF). That range has been in
    # every Nerd Font release since v1 and survives the v2→v3 renumbering that moved most
    # Material Design icons, so it is the safest bet for "whatever font they patched".
    icon: str = ""  # circle
    # The *name* of a palette role — "CYAN", "MAC" — rather than a hex, because a hex
    # written here is read at import and the palette can change after that. `tint` below
    # resolves it against whichever palette is in force. This was `theme.CYAN` until the
    # light theme arrived and every type marker in it came out in the dark theme's colours.
    colour: str = ""      # a role name; falls back to CYAN
    extra: dict = field(default_factory=dict)

    @property
    def title(self) -> str:
        """Heading for a pane showing many of these."""
        return self.heading or self.plural.title()

    @property
    def preview_columns(self) -> tuple[Column, ...]:
        """The columns the command palette draws beside a match — `palette_preview`
        resolved to the real columns, or the three after the name when it is unset."""
        if not self.palette_preview:
            return self.columns[1:4]
        by_header = {column.header: column for column in self.columns}
        return tuple(by_header[header] for header in self.palette_preview)


# vSphere's four inventory root folders. vCenter does not show them and neither do we —
# they are plumbing, one per lens, and each lens is already named after its own.
ROOT_FOLDERS = ("vm", "host", "network", "datastore")

# Which root each lens lives under, so a folder from another subtree cannot leak in.
LENS_ROOT = {"vms": "vm", "hosts": "host", "storage": "datastore", "networks": "network"}


def folder_root(path: str) -> str:
    """The inventory root a path sits under: ``/dc/datastore/…`` -> ``datastore``."""
    parts = [p for p in path.split("/") if p]
    return parts[1] if len(parts) > 1 else ""


def is_root_folder(row: dict) -> bool:
    path = row.get("path", "")
    parts = [p for p in path.split("/") if p]
    return row.get("tag") == "f" and len(parts) == 2 and parts[1] in ROOT_FOLDERS


def is_root_pool(row: dict) -> bool:
    """The invisible "Resources" pool every cluster and standalone host carries.

    Its parent is the compute resource itself rather than another pool, which is what
    distinguishes it from a pool somebody created. vCenter's own inventory does not show
    it either — the cluster *is* that pool.

    Presentation only: it must stay in the inventory rows, because it is a perfectly valid
    placement target and is the pool ``sync`` and ``deploy`` auto-select when a cluster has
    no others.
    """
    if row.get("tag") != "rp":
        return False
    parent = row.get("parent")
    return parent is not None and isinstance(parent, vim.ComputeResource)


# Set by `--no-icons` for the length of one run. `None` means "ask the saved setting",
# which is what the TUI does through F10 — a flag is for the terminal you happen to be on
# right now (an ssh session into a box with no Nerd Font, a CI log), not a preference worth
# saving.
_ICONS: bool | None = None


def set_icons(on: bool | None) -> None:
    """Force icons on or off for this run, or hand the answer back to the config."""
    global _ICONS
    _ICONS = on


def icons_on() -> bool:
    """Whether to draw type icons, flag first and the saved setting second."""
    if _ICONS is not None:
        return _ICONS
    from . import config

    return config.settings().icons


def marker(tag: str) -> Any:
    """`type_marker` for whatever this run decided about icons."""
    return type_marker(tag, icons_on())


def type_marker(tag: str, icons: bool) -> Any:
    """The "what kind of thing is this" cell, as an icon or as coloured text.

    Both forms are exactly four cells wide, so a list does not reflow when the setting
    changes. Without a Nerd Font the icons render as boxes, which is why the text form
    exists and why it is coloured rather than plain: the type is still conveyed, by hue and
    three letters instead of a glyph.

    Lives here rather than in the TUI's widgets because the command line wants the same
    marker and cannot import Textual to get it — and two implementations of "what colour
    is a datastore" is exactly the drift the descriptors exist to prevent.
    """
    from rich.text import Text

    spec = TYPES.get(tag)
    colour = tint(spec.colour if spec else "")
    if icons and spec and spec.icon:
        return Text(f"{spec.icon}   ", style=colour)
    return Text(f"{tag:<4}", style=colour)


def is_agent(row: dict) -> bool:
    """A VM whose lifecycle something else owns: vCLS, EAM appliances and the like.

    These are infrastructure, not workload. They belong in the VMs & Folders view, where
    you go to see everything, and not in Hosts & Clusters, where they are noise between
    the machines someone actually deployed.
    """
    return row.get("tag") == "vm" and row.get("config.managedBy") is not None


# ── formatting helpers ───────────────────────────────────────────────────────


def _g(row: dict, key: str, default: Any = None) -> Any:
    value = row.get(key, default)
    return default if value is None else value


def mhz_limit(allocation) -> str:
    """A CPU limit in the unit an operator reads. ``-1`` means unlimited, not minus one."""
    if allocation is None:
        return theme.DASH
    limit = getattr(allocation, "limit", None)
    if limit is None or limit < 0:
        return "unlimited"
    return f"{limit / 1000:.1f} GHz" if limit >= 1000 else f"{limit} MHz"


def mb_limit(allocation) -> str:
    if allocation is None:
        return theme.DASH
    limit = getattr(allocation, "limit", None)
    if limit is None or limit < 0:
        return "unlimited"
    return f"{limit / 1024:.0f} GB" if limit >= 1024 else f"{limit} MB"


def _limit_of(allocation) -> int | None:
    """A resource limit as a number, or `null` for unlimited — never the word."""
    limit = getattr(allocation, "limit", None) if allocation is not None else None
    return None if limit is None or limit < 0 else int(limit)


def _shares_of(allocation):
    """`{"level": "normal"}`, or the number when somebody set one themselves."""
    shares = getattr(allocation, "shares", None) if allocation is not None else None
    if shares is None:
        return None
    level = getattr(shares, "level", "") or ""
    out = {"level": str(level)}
    if str(level) == "custom":
        out["shares"] = getattr(shares, "shares", None)
    return out


def shares_text(allocation) -> str:
    """``normal`` or ``custom 8000`` — the level unless somebody set a number themselves."""
    if allocation is None:
        return theme.DASH
    shares = getattr(allocation, "shares", None)
    if shares is None:
        return theme.DASH
    level = getattr(shares, "level", "")
    return f"custom {shares.shares}" if level == "custom" else str(level)


def size_gb(value: int | None) -> str:
    if not value:
        return theme.DASH
    gb = value / GB
    return f"{gb:.1f} TB".replace(f"{gb:.1f}", f"{gb / 1024:.1f}") if gb >= 1024 else f"{gb:.0f} GB"


def human_bytes(value: int | float | None) -> str:
    if not value:
        return theme.DASH
    gb = float(value) / GB
    if gb >= 1024:
        return f"{gb / 1024:.1f} TB"
    if gb >= 1:
        return f"{gb:.1f} GB"
    return f"{float(value) / MB:.0f} MB"


def file_size(value: int | float | None) -> str:
    """The same ladder as `human_bytes`, two rungs lower.

    `human_bytes` floors at megabytes because everything it was written for — a datastore,
    a disk, a VM's committed storage — is measured in them, and `0 MB` beside a VM is a
    truthful rounding. A datastore's *files* are not: the heartbeat files vSphere HA writes
    are 315 bytes, a `.vmx` is a couple of kilobytes, and a listing that calls all of them
    `0 MB` has answered a question nobody asked.
    """
    if not value:
        return "0 B"
    if value < 1024:
        return f"{int(value)} B"
    if value < MB:
        return f"{float(value) / 1024:.0f} KB"
    return human_bytes(value)


def plural(count: int, noun: str, many: str = "") -> str:
    """`1 host`, `3 hosts`. Defined twice byte-for-byte — in `storage` and in the detail
    screen — while its siblings above it lived here, and written inline eighteen more
    times, one of which printed `1 tasks` beside a comment complaining about it.

    `many` for the nouns English does not pluralise with an `s`: `plural(6, "child",
    "children")`. Passing the whole word rather than a suffix, because the ones that need
    this are the ones that change more than their ending.
    """
    if count == 1:
        return f"{count} {noun}"
    if many:
        return f"{count} {many}"
    # `switch` → `switches`, not `switchs`, which is what a bare `+ "s"` printed under the
    # standard-switch listing. The sibilant rule covers every noun this tool has: switch,
    # box, class. Anything else English does differently is what `many` is for.
    suffix = "es" if noun.endswith(("ch", "sh", "s", "x", "z")) else "s"
    return f"{count} {noun}{suffix}"


def ago(seconds: float | None, *, never: str = "never") -> str:
    """How long ago, in one unit, for something whose age is worth a glance.

    Four copies of this existed — the environment manager's, the CLI's, the search
    index's and the release feed's — with three different sets of thresholds. These are
    the sticky ones the two cache displays used: a unit holds until half again past its
    ceiling, so a value does not flip to `1m ago` at sixty-one seconds and back on the
    next redraw. A minute is the floor, because `0m ago` reads as broken.
    """
    if not seconds and seconds != 0:
        return never
    seconds = int(max(0.0, seconds))
    if seconds < 90:
        return f"{seconds}s ago"
    if seconds < 5400:
        return f"{max(seconds // 60, 1)}m ago"
    if seconds < 172800:
        return f"{seconds // 3600}h ago"
    return f"{seconds // 86400}d ago"


def short_host(name: str) -> str:
    """Drop the domain from a hostname — but never from an address.

    Every host in a cluster shares a domain, so it is noise. Splitting on the first dot
    turns 10.0.0.50 into "172", which is how a perfectly good table starts lying.
    """
    first = name.split(".")[0]
    return name if first.isdigit() else first


def short_guest(row: dict) -> str:
    """Guest OS names are written for a form field, not a column: "Other 3.x or later
    Linux (64-bit)" is 33 characters of which four matter."""
    name = _g(row, "config.guestFullName", theme.DASH)
    return (
        name.replace(" or later", "")
        .replace("(64-bit)", "(64)")
        .replace("(32-bit)", "(32)")
        .replace("Microsoft Windows", "Windows")
    )


def mem_cell(row: dict) -> str:
    """A 128 MB appliance must not render as "0 GB"."""
    mb = _g(row, "config.hardware.memoryMB", 0)
    return f"{mb / 1024:.0f} GB" if mb >= 1024 else f"{mb:.0f} MB"


def power_cell(row: dict) -> str:
    glyph, _ = theme.power_glyph(_g(row, "runtime.powerState", ""))
    state = _g(row, "runtime.powerState", "")
    return f"{glyph} {'on' if state == 'poweredOn' else 'off' if state == 'poweredOff' else 'susp'}"


def power_style(row: dict) -> str:
    return theme.power_glyph(_g(row, "runtime.powerState", ""))[1]


def vm_cpu_pct(row: dict) -> float:
    """Usage against what this VM could use: its vCPUs times the host's clock, which
    vCenter totals into `summary.runtime.maxCpuUsage` so nothing has to ask the host."""
    used = _g(row, "summary.quickStats.overallCpuUsage", 0)
    ceiling = _g(row, "summary.runtime.maxCpuUsage", 0)
    return (used / ceiling * 100) if ceiling else 0.0


def vm_mem_pct(row: dict) -> float:
    """Active memory against configured.

    Active rather than consumed: the question a group of VMs is read for is which one is
    working, and consumed answers what the host handed over — which stays high long after
    the guest went quiet.
    """
    used = _g(row, "summary.quickStats.guestMemoryUsage", 0)
    total = _g(row, "config.hardware.memoryMB", 0)
    return (used / total * 100) if total else 0.0


def vm_consumed_pct(row: dict) -> float:
    """Consumed memory against configured — what the host handed over.

    Routinely sits near 100% and stays there, which is the normal steady state rather than
    a problem, so surfaces draw it in a flat colour instead of the usage gradient.
    """
    used = _g(row, "summary.quickStats.hostMemoryUsage", 0)
    total = _g(row, "config.hardware.memoryMB", 0)
    return (used / total * 100) if total else 0.0


def tools_cell(row: dict) -> str:
    running = _g(row, "guest.toolsRunningStatus", "")
    if running == "guestToolsRunning":
        return "running"
    if running == "guestToolsNotRunning":
        return "stopped"
    return theme.DASH


def tools_style(row: dict) -> str:
    status = _g(row, "guest.toolsVersionStatus2", "")
    if _g(row, "guest.toolsRunningStatus") != "guestToolsRunning":
        return "muted"
    return "warn" if status in ("guestToolsNeedUpgrade", "guestToolsSupportedOld") else "ok"


# Cells for the bar inside a usage cell. Module-level because a Column.get takes only the
# row: how wide the output may be is a property of the terminal, not of the object being
# rendered. render.table sets it once per table from the space the fixed columns leave.
_bar_cells = 10

# The " 100%" that follows every bar, so a column width and a bar width convert cleanly.
USAGE_SUFFIX = 5


def set_bar_cells(cells: int) -> None:
    global _bar_cells
    _bar_cells = cells


def bar_cells() -> int:
    return _bar_cells


def column_width(column: Column, rows: list[dict], extra: int = 0) -> int:
    """What a column needs for the rows it is about to show — measured, and never capped.

    A bar is not measured at all: its cell count is what the cell rendering was computed
    from, so it has to be decided before the row exists. Every other column is as wide as
    its longest value, and no wider than that.

    It was capped — a name at forty cells, everything else at its declared width — on the
    argument that one long value pushes the columns after it off a narrow terminal. But
    this is a `DataTable`, which scrolls sideways where a fixed terminal would truncate,
    and design/tui.md §zcli_list names that cap as the bug: a value cut short is exactly
    the value that tells one row from another, and `host list` on the command line showed
    the same hosts whole. `dvportgroup-11738`, a `Segment-Lab-Admin-Net` portgroup, a guest
    name with its version — each had been losing its tail here and nowhere else.

    `extra` is the deepest indent a grouped view prepends to this column's cell (two cells
    per level, in the name column). It is added on top of the measured width so a nested
    name is not truncated by the stem in front of it.
    """
    if column.grow:
        return column.width
    widest = max((len(str(column.get(row))) for row in rows), default=0)
    return max(len(column.header), widest) + extra


def usage_cell(used: float, total: float) -> str:
    if not total:
        return theme.DASH
    pct = used / total * 100
    return theme.bar_pct(pct, _bar_cells)


# ── Virtual machine ──────────────────────────────────────────────────────────

VM_PROPS = (
    "name",
    # Set by whatever owns the VM's lifecycle. vCLS agents report
    # ("VirtualCenter", "vcls-entity"); EAM agents report their own extension. It is the
    # supported way to recognise a system VM — far better than matching on a name prefix.
    "config.managedBy",
    "runtime.powerState",
    # A VM waiting on an answer is powered on, frozen, and looks perfectly healthy in
    # every list. One scalar to make it visible.
    "runtime.question",
    "runtime.host",
    # Where it belongs when it is not yet running anywhere. A VM being cloned has no host
    # for the length of the copy but knows its pool from the start, and the pool knows its
    # cluster — which is the place the tree should draw it, rather than beside its
    # datacenter for a minute and then jumping.
    "resourcePool",
    "runtime.bootTime",
    # The OVF product an appliance was deployed with — what `ops.protection_of` reads to
    # mark a management appliance in the page's flags and the actions pane. Collected with
    # everything else so saying "protected" costs no call; the guard at the point of
    # action reads the live object and does not depend on this being here.
    "config.vAppConfig.product",
    "config.template",
    "config.uuid",
    "config.instanceUuid",
    "config.version",
    "config.firmware",
    "config.guestFullName",
    "config.annotation",
    "config.hardware.numCPU",
    "config.hardware.numCoresPerSocket",
    "config.hardware.memoryMB",
    "config.cpuHotAddEnabled",
    "config.memoryHotAddEnabled",
    "guest.hostName",
    "guest.ipAddress",
    "guest.toolsRunningStatus",
    "guest.toolsVersionStatus2",
    "guest.toolsVersion",
    "summary.quickStats.overallCpuUsage",
    "summary.quickStats.guestMemoryUsage",
    # What the host has actually handed over, as against what the guest is touching. The
    # pair is the point: a wide gap is memory that could be reclaimed.
    "summary.quickStats.hostMemoryUsage",
    # The denominator for that usage, which vCenter has already worked out: vCPUs times
    # the host's clock. One more scalar on a list collect, and it is what lets a vApp draw
    # a CPU bar per member without asking the host anything.
    "summary.runtime.maxCpuUsage",
    "summary.storage.committed",
    "summary.storage.uncommitted",
    "parent",
)

VM = ObjectType(
    tag="vm",
    colour="INK",
    icon="\uf108",  # desktop
    label="Virtual machine",
    plural="VIRTUAL MACHINES",
    vim_type=vim.VirtualMachine,
    props=VM_PROPS,
    search_fields=("name", "guest.ipAddress", "guest.hostName"),
    # No CPU count in Ctrl+K — it does not say which VM this is. Power, guest OS and the
    # IP address do, and the IP is what a search off a firewall log matched to get here.
    palette_preview=("PWR", "GUEST", "IP ADDRESS"),
    columns=(
        Column("NAME", 20, lambda r: _g(r, "name", "?"), fit=True),
        Column("PWR", 5, power_cell, style=power_style,
               json_key="power_state", raw=lambda r: _g(r, "runtime.powerState")),
        Column("GUEST", 20, short_guest, json_key="guest_full_name", raw=lambda r: _g(r, "config.guestFullName")),
        Column("CPU", 4, lambda r: str(_g(r, "config.hardware.numCPU", 0)), align="right",
               json_key="num_cpu", raw=lambda r: _g(r, "config.hardware.numCPU", 0)),
        Column("MEM", 7, mem_cell, align="right",
               json_key="memory_mb", raw=lambda r: _g(r, "config.hardware.memoryMB", 0)),
        Column("IP ADDRESS", 15, lambda r: _g(r, "guest.ipAddress", theme.DASH),
               style=lambda r: theme.IP if _g(r, "guest.ipAddress") else theme.MUTED,
               json_key="ip_address", raw=lambda r: _g(r, "guest.ipAddress")),
        Column("TOOLS", 8, tools_cell, style=tools_style,
               raw=lambda r: _g(r, "guest.toolsRunningStatus")),
    ),
)

TEMPLATE = ObjectType(
    tag="tpl",
    colour="AMBER",
    icon="\uf24d",  # clone
    label="Template",
    plural="TEMPLATES",
    vim_type=vim.VirtualMachine,
    props=VM_PROPS,
    # Same reason as the VM: a template's vCPU count is not how you pick it out of a list.
    palette_preview=("GUEST", "MEM", "SIZE"),
    columns=(
        Column("NAME", 26, lambda r: _g(r, "name", "?"), fit=True),
        Column("GUEST", 24, short_guest, json_key="guest_full_name", raw=lambda r: _g(r, "config.guestFullName")),
        Column("CPU", 4, lambda r: str(_g(r, "config.hardware.numCPU", 0)), align="right",
               json_key="num_cpu", raw=lambda r: _g(r, "config.hardware.numCPU", 0)),
        Column("MEM", 7, mem_cell, align="right",
               json_key="memory_mb", raw=lambda r: _g(r, "config.hardware.memoryMB", 0)),
        Column("SIZE", 9, lambda r: human_bytes(_g(r, "summary.storage.committed")),
               json_key="size_bytes", align="right", raw=lambda r: _g(r, "summary.storage.committed")),
    ),
)

# ── Host ─────────────────────────────────────────────────────────────────────

HOST_PROPS = (
    "name",
    "runtime.connectionState",
    "runtime.powerState",
    "runtime.inMaintenanceMode",
    "runtime.bootTime",
    # Which host HA elected as the primary, and what the others are doing. One property,
    # and the only place a client can read the role from: vCenter reports it per host and
    # not on the cluster, so the cluster's own HA block cannot say who is master.
    "runtime.dasHostState.state",
    # Seconds since the host booted. vCenter's own figure rather than one derived from
    # `bootTime` and the clock on this laptop, which are two different clocks.
    "summary.quickStats.uptime",
    "summary.hardware.model",
    "summary.hardware.vendor",
    "summary.hardware.cpuModel",
    "summary.hardware.cpuMhz",
    "summary.hardware.numCpuCores",
    "summary.hardware.numCpuPkgs",
    "summary.hardware.memorySize",
    "summary.quickStats.overallCpuUsage",
    "summary.quickStats.overallMemoryUsage",
    "config.product.version",
    "config.product.build",
    "vm",
    "datastore",
    "network",
    "parent",
)


def being_created(row: dict) -> bool:
    """Whether this VM is registered but not finished being built.

    A clone appears in the inventory seconds after it starts — measured at 2.4s, with the
    task at 40% — and vCenter gives a client no way to tie it to the task that is making
    it: the task belongs to the source, and the destination carries none. What the
    destination does lack is its instance uuid, which is assigned when the copy completes.
    Every finished VM has one.
    """
    if row.get("tag") not in ("vm", "tpl"):
        return False
    # Two signals, because either alone is ambiguous. An unset property is *absent* from a
    # collected row rather than None, so "no uuid" cannot be told from "never asked for
    # it" — and a VM can briefly have no host for other reasons. Together they are only
    # true of something vCenter is still building: every registered VM has both.
    return not row.get("config.instanceUuid") and not row.get("runtime.host")


def host_state(row: dict) -> str:
    """`● ok`, `◐ mnt`, `○ disconnected` — the same shape a VM's power cell has.

    A glyph *and* a word, never one of them: colour is not the only carrier of meaning
    anywhere in this app, and the states this column is read to find — `notResponding` and
    `disconnected` — are exactly the ones a reader must not have to tell apart by hue.

    `ok` and `mnt` are abbreviations, words chosen to be short. `state[:9]` was not: it
    printed `disconnec` and `notRespon`. The column's declared width is a floor, so it
    grows to hold the whole word on the rare row that has one.
    """
    state = _g(row, "runtime.connectionState", "")
    if state and state != "connected":
        # A host vCenter cannot reach is the urgent fact, whatever its maintenance flag says:
        # a rebooted host sits `inMaintenanceMode` *and* `notResponding` at once, and the
        # second is the one an operator has to act on. Connection state wins.
        return f"{host_state_glyph(row)} {state}"
    if _g(row, "runtime.inMaintenanceMode"):
        return f"{theme.PARTIAL} mnt"
    return f"{host_state_glyph(row)} ok"


def host_state_glyph(row: dict) -> str:
    """The mark beside a host's state: the filled dot a running VM gets when all is well.

    Half-filled for a host vCenter can see but is not hearing from, and hollow for one it
    has lost — the same three glyphs the power column uses, meaning the same three things.
    Connection state is read before the maintenance flag, because a host that is not
    responding is not responding whether or not somebody had put it in maintenance.
    """
    state = _g(row, "runtime.connectionState", "")
    if state == "notResponding":
        return theme.PARTIAL
    if state == "disconnected":
        return theme.OFF
    return theme.PARTIAL if _g(row, "runtime.inMaintenanceMode") else theme.ON


def host_state_long(row: dict) -> str:
    """The same answer with room to say it. `mnt` is a column heading's worth of state."""
    state = _g(row, "runtime.connectionState", "")
    if state == "notResponding":
        return "Not Responding"
    if state == "disconnected":
        return "Disconnected"
    if _g(row, "runtime.inMaintenanceMode"):
        return "Maintenance Mode"
    return state or "unknown"


def host_version_long(row: dict) -> str:
    """`ESXi 8.0 Update 3c` — the name everybody actually says.

    Not `8.0.3 build 24414501 (ESXi 8.0 Update 3c)`: the version and the build are the
    same fact said twice more, and nobody discusses a host by its build number. Where the
    feed cannot name the build — never fetched, or an OEM image it does not carry — the
    version and build are all there is, and they are better than an empty field.
    """
    from . import lifecycle

    version = _g(row, "config.product.version", "")
    build = _g(row, "config.product.build", "")
    named = lifecycle.running(lifecycle.cached("esxi"), build)
    return named.name if named else lifecycle.version_text(version, build,
                                                           lifecycle.cached("esxi"))


def host_state_style(row: dict) -> str:
    # Connection first, like the glyph and the word: a host vCenter cannot reach is red
    # whatever its maintenance flag says. Maintenance is the amber only when it is the whole
    # story — the host is connected and deliberately parked.
    state = _g(row, "runtime.connectionState")
    if state and state != "connected":
        return theme.state_colour(state)
    if _g(row, "runtime.inMaintenanceMode"):
        return theme.WARNING
    return theme.state_colour(state)


def _host_cpu_pct(row: dict) -> float:
    total = _g(row, "summary.hardware.cpuMhz", 0) * _g(row, "summary.hardware.numCpuCores", 0)
    return (_g(row, "summary.quickStats.overallCpuUsage", 0) / total * 100) if total else 0.0


def _host_mem_pct(row: dict) -> float:
    total = _g(row, "summary.hardware.memorySize", 0) / MB
    return (_g(row, "summary.quickStats.overallMemoryUsage", 0) / total * 100) if total else 0.0


def host_version(row: dict) -> str:
    """The running version, marked when a newer build exists on its own release line.

    Display only — the machine value stays the bare version, because a script branching on
    an ESXi version must not have to know what an arrow means.
    """
    from . import lifecycle

    version = _g(row, "config.product.version", theme.DASH)
    if lifecycle.for_host(lifecycle.cached("esxi"), row) is not None:
        return f"{version} {theme.UP}"
    return version


def host_version_style(row: dict) -> str:
    from . import lifecycle

    if lifecycle.for_host(lifecycle.cached("esxi"), row) is not None:
        # The role, not a hue: `theme.UPDATE` was chosen against the green this drew.
        return theme.UPDATE
    return theme.INK


def host_cpu(row: dict) -> str:
    total = _g(row, "summary.hardware.cpuMhz", 0) * _g(row, "summary.hardware.numCpuCores", 0)
    return usage_cell(_g(row, "summary.quickStats.overallCpuUsage", 0), total)


def host_mem(row: dict) -> str:
    total = _g(row, "summary.hardware.memorySize", 0) / MB
    return usage_cell(_g(row, "summary.quickStats.overallMemoryUsage", 0), total)


HOST = ObjectType(
    tag="h",
    colour="CYAN",
    icon="\uf233",  # server
    label="Host",
    plural="HOSTS",
    vim_type=vim.HostSystem,
    props=HOST_PROPS,
    container=True,
    columns=(
        Column("NAME", 21, lambda r: _g(r, "name", "?"), fit=True),
        Column("STATUS", 6, host_state, style=host_state_style,
               label="status", long=host_state_long,
               raw=lambda r: _g(r, "runtime.connectionState")),
        Column("CPU", 15, host_cpu, grow=True, style=lambda r: theme.gradient(_host_cpu_pct(r)),
               json_key="cpu_usage_percent", raw=lambda r: round(_host_cpu_pct(r), 1)),
        Column("MEM", 15, host_mem, grow=True, style=lambda r: theme.gradient(_host_mem_pct(r)),
               json_key="memory_usage_percent", raw=lambda r: round(_host_mem_pct(r), 1)),
        Column("VMS", 4, lambda r: str(len(_g(r, "vm", []) or [])), align="right",
               raw=lambda r: len(_g(r, "vm", []) or [])),
        Column("VER", 8, host_version, style=host_version_style,
               label="version", long=host_version_long,
               raw=lambda r: _g(r, "config.product.version")),
        # How long since it booted, which is the column a list of hosts is scanned down
        # after a maintenance window — and the one fact about a host that was collected
        # (`runtime.bootTime`, for years) and shown nowhere.
        Column("UPTIME", 7, lambda r: uptime_text(_g(r, "summary.quickStats.uptime")),
               align="right", label="uptime",
               json_key="uptime_seconds", raw=lambda r: _g(r, "summary.quickStats.uptime", None)),
    ),
)

# ── Cluster ──────────────────────────────────────────────────────────────────

CLUSTER_PROPS = (
    "name",
    "summary",
    "configuration.drsConfig.enabled",
    "configuration.drsConfig.defaultVmBehavior",
    "configuration.dasConfig.enabled",
    "host",
    # A cluster's shared storage and networks. Collected because `related` reads reference
    # properties off the row it was given, and without these a cluster page could reach
    # its hosts and its VMs but not the datastores or the portgroups they all depend on —
    # which are the two questions a cluster is usually opened to answer.
    "datastore",
    "network",
    "resourcePool",
    "parent",
)


def uptime_text(seconds: float | None) -> str:
    """`43m`, `22h`, `3 days`. Short enough for a column, obvious without a legend.

    One unit, never two: the question a list of hosts answers with this is "has anything
    rebooted", and `5d 6h 12m` makes the reader parse three numbers to find out that the
    answer is no. The VM page keeps the precise form — one machine, one line, and there the
    minutes matter.
    """
    return _uptime(seconds, days="day")


def uptime_short(seconds: float | None) -> str:
    """The same, one letter shorter: `43m`, `22h`, `5d`.

    For the per-host table, where this rides in the label column beside the host's name
    rather than in a column of its own — a column would have cost the three usage bars
    eight cells between them and tipped the whole table into its two-line form on the
    width a detail pane actually has.
    """
    return _uptime(seconds, days="d")


def _uptime(seconds: float | None, *, days: str) -> str:
    total = int(seconds or 0)
    if total <= 0:
        return theme.DASH
    if total < 3600:
        return f"{total // 60}m"
    if total < 86400:
        return f"{total // 3600}h"
    count = total // 86400
    return plural(count, days) if days != "d" else f"{count}d"


# vSphere's own words for what HA has elected each host to be, and the mark each gets.
# `*` and `-` because they are one cell, they are not glyphs anybody has to have a font
# for, and the difference between them is visible down a column at a glance — which is
# the whole job. Anything else HA reports is a host that is not doing its job: isolated,
# partitioned from the master, or not answering at all. That is not a secondary, and
# drawing it as one would hide the one row worth looking at.
HA_ROLES = {"master": ("*", "primary"), "connectedToMaster": ("-", "secondary")}

# What each mark is drawn in. Amber for the primary, because amber is what this app
# colours the one thing in a list that is different; violet for the secondaries, which is a
# colour that reads as a category rather than as a warning; orange for a host HA cannot
# account for, which is the one row worth stopping at.
#
# Role names, resolved when the row is drawn: a hex written into a table like this one is
# read before anybody has chosen a palette, and stays the colour it was. Beside `HA_ROLES`
# rather than in `pageview`, where it started, because the cluster listing's HA column and
# the cluster page's per-host table are the same fact drawn twice and a second copy of this
# would be the first one to go stale.
HA_INK = {"*": "AMBER", "-": "VIOLET", "!": "ORANGE"}


def ha_marker(row: dict) -> tuple[str, str]:
    """`(mark, why)` for a host's HA role. Empty when the cluster has no HA."""
    state = str(_g(row, "runtime.dasHostState.state", "") or "")
    if not state:
        return "", ""
    if state in HA_ROLES:
        return HA_ROLES[state]
    return "!", _spaced_lower(state)


def _spaced_lower(name: str) -> str:
    """`networkPartitionedFromMaster` -> `network partitioned from master`."""
    return re.sub(r"(?<!^)(?=[A-Z])", " ", name).lower()


def _sum(row: dict, attr: str, default: Any = None) -> Any:
    """Read an attribute off an already-fetched summary object.

    Some summary fields are not addressable as property paths (currentEVCModeKey is
    rejected on 8.0.3), so the whole summary is collected and read locally. Still one
    round trip, and immune to per-version path differences.
    """
    value = getattr(row.get("summary"), attr, None)
    return default if value is None else value


def cluster_vms_cell(row: dict) -> str:
    """How many VMs are in a cluster, or on one host under it."""
    count = cluster_vms_raw(row)
    return str(count) if count is not None else ""


def cluster_vms_raw(row: dict):
    if row.get("tag") == "h":
        return len(_g(row, "vm", []) or [])
    # `_vms`, because a cluster's own summary does not carry one: it is summed from the
    # hosts by whoever gathered the rows, which is the only place the host rows are to
    # hand. Absent rather than zero when nothing summed it — a cluster with no VMs and a
    # cluster nobody counted are different answers.
    return row.get("_vms")


def cluster_uptime_cell(row: dict) -> str:
    if row.get("tag") != "h":
        return ""
    return uptime_text(_g(row, "summary.quickStats.uptime"))


def cluster_only(cell):
    """A cluster column, blank on a host drawn under one.

    HOSTS, DRS and EVC are facts about a cluster and there is no host answer to any of
    them — a host is not a container of hosts, and `0` in that column reads as a cluster
    with none. The columns say they have nothing rather than borrowing the parent's value
    or inventing a zero.
    """
    def get(row: dict) -> str:
        return "" if row.get("tag") == "h" else cell(row)

    return get


def cluster_ha_cell(row: dict) -> str:
    """The HA column, for a cluster row and for a host drawn under one.

    One column, two facts of the same kind: whether the cluster has HA on, and — for a host
    in it — which side of the election it came out on. A second column for the second fact
    would be a column that is empty on every cluster row.

    Through `ha_marker`, which the cluster page's per-host table has always used: the mark
    and the word are one decision, made once, so the two surfaces cannot come to disagree
    about what `*` means.
    """
    if row.get("tag") != "h":
        return "on" if _g(row, "configuration.dasConfig.enabled") else "off"
    mark, why = ha_marker(row)
    return f"{mark} {why}" if mark else theme.DASH


def cluster_ha_style(row: dict) -> str:
    """The colour, from the same table the cluster page draws its marks from."""
    if row.get("tag") != "h":
        return "ok" if _g(row, "configuration.dasConfig.enabled") else "muted"
    mark, _why = ha_marker(row)
    return theme.role(HA_INK.get(mark, "MUTED"))


def drs_cell(row: dict) -> str:
    if not _g(row, "configuration.drsConfig.enabled"):
        return "off"
    behaviour = str(_g(row, "configuration.drsConfig.defaultVmBehavior", ""))
    # The three vSphere knows are abbreviated by name. Anything else is a value this tool
    # has not met, and `behaviour[:4]` turned it into four characters of nonsense rather
    # than admitting so — the column's five cells are a floor and can hold the whole word.
    return {"fullyAutomated": "full", "partiallyAutomated": "part", "manual": "man"}.get(
        behaviour, behaviour
    )


CLUSTER = ObjectType(
    tag="cl",
    colour="CYAN",
    icon="\uf0e8",  # sitemap
    label="Cluster",
    plural="CLUSTERS",
    vim_type=vim.ClusterComputeResource,
    props=CLUSTER_PROPS,
    container=True,
    columns=(
        Column("NAME", 20, lambda r: _g(r, "name", "?"), fit=True),
        Column("HOSTS", 6, cluster_only(lambda r: str(_sum(r, "numHosts", 0))),
               align="right", raw=lambda r: _sum(r, "numHosts", 0)),
        Column("CPU", 11, lambda r: f"{_sum(r, 'totalCpu', 0) / 1000:.0f} GHz", align="right",
               json_key="total_cpu_mhz", raw=lambda r: _sum(r, "totalCpu", 0)),   # MHz, as vCenter reports it
        Column("MEM", 9, lambda r: human_bytes(_sum(r, "totalMemory")), align="right",
               json_key="memory_size_bytes", raw=lambda r: _sum(r, "totalMemory", 0)),
        Column("DRS", 5, cluster_only(drs_cell),
               style=lambda r: "ok" if _g(r, "configuration.drsConfig.enabled") else "muted",
               raw=lambda r: _g(r, "configuration.drsConfig.defaultVmBehavior")
               if _g(r, "configuration.drsConfig.enabled") else None),
        # Wide enough for `- secondary`, which is what this column holds on a host drawn
        # under its cluster by `cluster list --tree`.
        Column("HA", 11, cluster_ha_cell, style=cluster_ha_style,
               raw=lambda r: bool(_g(r, "configuration.dasConfig.enabled"))),
        # `null` rather than the em dash the table draws: a mode that is not set is
        # absent, and a script testing for it should test for absence.
        Column("EVC", 10, cluster_only(lambda r: _sum(r, "currentEVCModeKey", theme.DASH)),
               raw=lambda r: _sum(r, "currentEVCModeKey", None)),
        # Summed from the hosts for a cluster, counted off the row for a host. vCenter's
        # cluster summary has no VM count in it — `numHosts` and the totals, and nothing
        # about what is running — so the number is derived where the rows are gathered.
        # Beside UPTIME rather than beside HOSTS: both are facts about what is *on* the
        # thing rather than what it is made of, and the host listing keeps its own VMS in
        # the same neighbourhood.
        Column("VMS", 5, cluster_vms_cell, align="right", raw=cluster_vms_raw),
        # A cluster's uptime is not a thing; a host's is, and this column exists for the
        # hosts drawn under one by `cluster list --tree`. Last, where the host listing
        # also keeps it.
        # Eight, not the host listing's seven: `292 days` is eight cells and this column
        # is the last one, so a cell short cuts it to `292 da…` — a value the terminal had
        # room for.
        Column("UPTIME", 8, cluster_uptime_cell,
               json_key="uptime_seconds", raw=lambda r: _g(r, "summary.quickStats.uptime")),
    ),
)

# ── Datastore ────────────────────────────────────────────────────────────────

DS_PROPS = (
    # vSphere's own answer to "is this shared storage": false for a local disk, which is
    # what tells a partial mount apart from a datastore that is meant to be on one host.
    "summary.multipleHostAccess",
    "name",
    "summary.type",
    "summary.capacity",
    "summary.freeSpace",
    "summary.uncommitted",
    "summary.accessible",
    "summary.maintenanceMode",
    "vm",
    "host",
    "parent",
)


def _ds_pct(row: dict) -> float:
    cap = _g(row, "summary.capacity", 0)
    return ((cap - _g(row, "summary.freeSpace", 0)) / cap * 100) if cap else 0.0


def ds_used(row: dict) -> str:
    cap = _g(row, "summary.capacity", 0)
    free = _g(row, "summary.freeSpace", 0)
    return usage_cell(cap - free, cap)


def _free_pct(row: dict) -> float | None:
    """How much of a datastore is left, as a percentage — or `None` when nothing knows.

    A datastore whose capacity is zero is one vCenter has not measured, not one that is
    full: the difference matters, because the first should say nothing and the second
    should be red.
    """
    capacity = _g(row, "summary.capacity", 0) or 0
    if not capacity:
        return None
    return _g(row, "summary.freeSpace", 0) / capacity * 100


def ds_used_style(row: dict) -> str:
    cap = _g(row, "summary.capacity", 0)
    if not cap:
        return "muted"
    return theme.gradient(_ds_pct(row))


def ds_kind(row: dict) -> str:
    """`vsan`, `NFS`, `VMFS` — or `cluster`, when this row is a datastore cluster.

    The Storage view lists clusters beside the datastores in them, so this column carries
    both. A pod has no `summary.type`: it is not a kind of storage, it is a set of them,
    and saying so in the column that answers "what is this row" is cheaper than a second
    column that is empty on every other line.
    """
    return _g(row, "summary.type") or ("cluster" if row.get("tag") == "pod" else theme.DASH)


def ds_vms(row: dict) -> int:
    """VMs on a datastore, or across every member of a cluster.

    `_vms` is put on a pod row by `enrich_pods`, because the question a cluster row is
    read for is the same question — how much is living here — and answering it with a
    blank would read as "none".
    """
    return row.get("_vms", 0) if row.get("tag") == "pod" else len(_g(row, "vm", []) or [])


DATASTORE = ObjectType(
    tag="ds",
    colour="BLUE",
    icon="\uf1c0",  # database
    label="Datastore",
    plural="DATASTORES",
    vim_type=vim.Datastore,
    props=DS_PROPS,
    # Said rather than left to the default "three after the name", which was TYPE,
    # CAPACITY and FREE: the fullness bar is the one thing a datastore hit is scanned
    # for, and the hosts beside it in the palette carried theirs only because their
    # bars happen to sit in those three. Free beside the bar, as the Storage view reads.
    palette_preview=("TYPE", "FREE", "USED"),
    columns=(
        Column("NAME", 20, lambda r: _g(r, "name", "?"), fit=True),
        Column("TYPE", 7, ds_kind, raw=ds_kind),
        Column("CAPACITY", 10, lambda r: human_bytes(_g(r, "summary.capacity")), align="right",
               json_key="capacity_bytes", raw=lambda r: _g(r, "summary.capacity", 0)),
        # Coloured by how much of it there is: this is the column somebody scans a page of
        # shares with, and a figure that carries its own answer saves reading across to the
        # bar for every row.
        Column("FREE", 10, lambda r: human_bytes(_g(r, "summary.freeSpace")), align="right",
               style=lambda r: theme.free_space(_free_pct(r)),
               json_key="free_bytes", raw=lambda r: _g(r, "summary.freeSpace", 0)),
        Column("USED", 16, ds_used, grow=True, style=ds_used_style,
               json_key="used_percent", raw=lambda r: round(_ds_pct(r), 1)),
        Column("VMS", 4, lambda r: str(ds_vms(r)), align="right", raw=ds_vms),
    ),
)

# ── Network ──────────────────────────────────────────────────────────────────

NET_PROPS = ("name", "summary.accessible", "host", "vm", "parent")
DVPG_PROPS = (
    "name",
    # The portgroup key, as the host's own network config refers to its ports. Collected
    # here rather than read off the managed object where it is needed: this batch already
    # crosses the wire for every portgroup, and reading `.key` per object afterwards cost
    # one round trip each — 33 of them, 1.1s, on every host page.
    "key",
    "config.defaultPortConfig",
    "config.distributedVirtualSwitch",
    "config.numPorts",
    "config.type",
    # True for the switch's uplink portgroup, which carries the physical NICs and can never
    # hold a VM. vCenter lists it beside the real ones, so anything offering a network to
    # place something on has to know the difference — the name is not reliable, since an
    # operator can rename it to anything.
    "config.uplink",
    "host",
    "vm",
    "parent",
)

def pg_kind(row: dict) -> str:
    """What the portgroup is, including the two kinds you must not place a VM on.

    An uplink is a distributed portgroup as far as vCenter is concerned, and listing it as
    one hides the only fact about it that changes what you can do with it.

    A portgroup nothing can reach says `gone` here as well as being drawn in red. It was
    red and nothing else — colour as the only carrier of the fact — so `--no-color`, a
    pipe through `cat` and a colour-blind reader all lost it entirely.
    """
    if row.get("_uplink"):
        return "uplink"
    if row.get("summary.accessible") is False:
        return "gone"
    # The networks view draws a host as the top of a host → vSwitch → portgroup group; a
    # host is not a "std" portgroup, and this column is the one that says what a row is.
    if row.get("tag") == "h":
        return "host"
    return _g(row, "_kind", "std")


def pg_kind_style(row: dict) -> str:
    if row.get("_uplink"):
        return theme.ORANGE
    if row.get("summary.accessible") is False:
        return theme.RED
    return theme.CYAN if row.get("_kind") == "dvpg" else theme.MUTED


def pg_vlan(row: dict) -> str:
    """VLAN 0 is not a VLAN. vSphere stores "no tagging" as zero, and a column of zeroes
    reads as an id somebody configured rather than as the absence of one.

    "untagged" rather than "none", because one of the provider's networks is itself called
    `none` and a column that can say the same word about two different things is worse
    than the zero it replaced.
    """
    text = str(_g(row, "_vlan", theme.DASH))
    return "untagged" if text in ("0", "0-0") else text


def pg_vlan_raw(row: dict):
    """A VLAN id as a number, a trunk as the range vCenter gave, absence as `null`.

    Three answers because vSphere has three: a plain id, a trunk carrying a list or a
    range, and zero — which is not VLAN zero but "no tagging at all", and a script reading
    `0` as an id would be reading a value nobody configured.
    """
    text = str(_g(row, "_vlan", "") or "").strip()
    if text in ("", "0", "0-0", theme.DASH):
        return None
    return int(text) if text.isdigit() else text


def pg_vlan_style(row: dict) -> str:
    text = str(_g(row, "_vlan", ""))
    if text in ("0", "0-0", "", theme.DASH):
        return theme.MUTED
    if text == "mixed":
        # The same portgroup name on different VLANs across hosts: a misconfiguration you
        # would otherwise only find when a VM lands on the wrong host.
        return theme.ORANGE
    if text.startswith("pvlan"):
        return theme.VLAN
    # A range or a list is a trunk, which is a different kind of thing from a VLAN id and
    # keeps its own colour: `0-4094` on an uplink is not a network you put a VM on.
    if "-" in text or "," in text:
        return theme.BLUE
    # And a plain id is violet, the palette's fourth categorical hue — the same change the
    # `host vmknics` VLAN column got, for the same reason. It was `INK`, which is the
    # colour of ordinary text, so the one column that view is read for looked like every
    # other column on the row. The role, so the hue is decided once, in theme.py.
    return theme.VLAN


def pg_name_style(row: dict) -> str:
    return theme.RED if row.get("summary.accessible") is False else theme.INK


NETWORK = ObjectType(
    tag="pg",
    colour="MAC",
    icon="\uf1e0",  # share-alt
    label="Network",
    plural="NETWORKS",
    vim_type=vim.Network,
    props=NET_PROPS,
    columns=(
        Column("NAME", 24, lambda r: _g(r, "name", "?"), fit=True, style=pg_name_style),
        Column("TYPE", 6, pg_kind, style=pg_kind_style, raw=pg_kind),
        Column("VLAN", 10, pg_vlan, style=pg_vlan_style, raw=pg_vlan_raw),
        Column("SWITCH", 18, lambda r: _g(r, "_switch", theme.DASH),
               raw=lambda r: _g(r, "_switch")),
        # `str`, because this column now draws switch rows too — the network view lists
        # them beside the portgroups on them — and a switch's port count is a number where
        # a portgroup's is the string vCenter answered with.
        Column("PORTS", 8, lambda r: str(_g(r, "_ports", theme.DASH)), align="right",
               # A number where vCenter gave one: an uplink group reports its port count
               # as a string and a dash where it has none.
               raw=lambda r: int(_g(r, "_ports")) if str(_g(r, "_ports", "")).isdigit()
               else None),
        # How many hosts can see it, and how many VMs are on it — of a *network*. A host is
        # a parent in the Networks lens's host→switch→portgroup tree, and neither count means
        # anything of a host: its own VMs are not "VMs on this network", and "how many hosts
        # see this host" is not a question. So a host row reads `—` in both, the way the CLI
        # normalises its parents, rather than a `0`/count that answers a different one.
        Column("HOSTS", 5,
               lambda r: theme.DASH if r.get("tag") == "h" else str(len(_g(r, "host", []) or [])),
               align="right",
               raw=lambda r: None if r.get("tag") == "h" else len(_g(r, "host", []) or [])),
        Column("VMS", 4,
               lambda r: theme.DASH if r.get("tag") == "h" else str(len(_g(r, "vm", []) or [])),
               align="right",
               raw=lambda r: None if r.get("tag") == "h" else len(_g(r, "vm", []) or [])),
    ),
)

def dvs_version(row) -> str:
    """The switch's version, with a mark when vCenter offers a newer one.

    The mark is the same `↑` a host or a vCenter behind on builds carries in its own
    listing, and it means the same thing: something newer exists and this is not on it.
    """
    version = _g(row, "_version", "") or theme.DASH
    return f"{version} {theme.UP}" if _g(row, "_upgradable") else version


def dvs_version_style(row) -> str:
    """The same colour `host list` gives the same fact. It was orange here and green
    there, on two listings a reader puts side by side."""
    return theme.UPDATE if _g(row, "_upgradable") else theme.INK


def _switch_ports(row) -> str:
    """`67 / 8` — ports in use over the portgroups they are spread across, where known."""
    return str(_g(row, "summary.numPorts", 0) or 0)


def switch_only(cell):
    """A switch column, blank on a portgroup drawn under one.

    A version, an MTU, an uplink and a count of portgroups are facts about a switch, and a
    portgroup has none of them — `—` would say *unknown* and `0` would say *none*, and both
    are answers to a question the row was never asked. The same rule `cluster_only` follows
    for a host under a cluster.
    """
    def get(row: dict) -> str:
        return "" if row.get("tag") == "pg" else cell(row)

    return get


def switch_vlan(row: dict) -> str:
    """The VLAN column on a switch listing: a portgroup's, and nothing on the switch.

    A switch has no VLAN — it carries portgroups that do — so the column is empty on the
    switch rows and filled on the portgroups drawn under them by `--tree`. The same shape
    UPTIME has on a cluster listing: a column only the children fill, because a tree has
    one header row and what a row does not have, the column says it does not have.
    """
    return pg_vlan(row) if row.get("tag") == "pg" else ""


def switch_vlan_style(row: dict) -> str:
    return pg_vlan_style(row) if row.get("tag") == "pg" else theme.MUTED


DVSWITCH = ObjectType(
    tag="vds",
    colour="MAC",
    icon="\uf0ec",  # exchange
    label="Distributed switch",
    plural="SWITCHES",
    vim_type=vim.DistributedVirtualSwitch,
    # `config` whole, rather than the three paths under it that the listing reads. The
    # collector validates a property path against the *declared* type, and `config` is
    # declared as `DVSConfigInfo` — so `config.maxMtu` is refused even though every switch
    # answers with a `VmwareDistributedVirtualSwitch.ConfigInfo` that has one. One property
    # instead of three, and the fields come off the object.
    props=("name", "summary.numPorts", "summary.hostMember", "config", "parent"),
    container=True,
    columns=(
        Column("NAME", 24, lambda r: _g(r, "name", "?"), fit=True),
        Column("VERSION", 9, switch_only(dvs_version), style=dvs_version_style,
               raw=lambda r: _g(r, "_version")),
        # Amber, which is what an MTU is drawn in everywhere else in this tool — see
        # `hostview.mtu_text`, which has said so since the host page gained its topology.
        Column("MTU", 5, switch_only(lambda r: str(_g(r, "_mtu", "") or theme.DASH)),
               align="right", style=lambda r: theme.AMBER if _g(r, "_mtu") else theme.MUTED,
               raw=lambda r: _g(r, "_mtu")),
        # Only the portgroups `--tree` draws under a switch fill this.
        Column("VLAN", 9, switch_vlan, style=switch_vlan_style,
               raw=lambda r: _g(r, "_vlan") if r.get("tag") == "pg" else None),
        Column("PORTS", 6, _switch_ports, align="right",
               raw=lambda r: _g(r, "summary.numPorts", 0)),
        Column("UPLINKS", 8, switch_only(lambda r: str(len(_g(r, "_uplinks", []) or []))),
               align="right", raw=lambda r: len(_g(r, "_uplinks", []) or [])),
        Column(
            "HOSTS", 6, lambda r: str(len(_g(r, "summary.hostMember", []) or [])),
            align="right", raw=lambda r: len(_g(r, "summary.hostMember", []) or []),
        ),
        Column("PGS", 4, switch_only(lambda r: str(_g(r, "_pgs", 0) or 0)), align="right",
               raw=lambda r: _g(r, "_pgs", 0)),
    ),
)

# A standard vSwitch, which vCenter has no managed object for: the rows are synthesised
# per host by `switches.rows`. It is a type rather than a string in a column because it is
# what a standard portgroup hangs off, and a portgroup with no parent is a portgroup whose
# uplinks, MTU and teaming policy nothing in this tool could show.
VSWITCH = ObjectType(
    tag="vss",
    colour="MAC",
    icon="\uf1e6",  # plug: the switch that is this host's own
    label="Standard switch",
    plural="STANDARD SWITCHES",
    heading="Standard switches",
    vim_type=vim.HostSystem,   # never collected as itself; see `switches.rows`
    props=("name", "config.network"),
    container=True,
    columns=(
        Column("NAME", 14, lambda r: _g(r, "name", "?"), fit=True),
        Column("HOST", 24, switch_only(lambda r: _g(r, "_host", "?")), fit=True,
               raw=lambda r: _g(r, "_host")),
        Column("MTU", 5, switch_only(lambda r: str(_g(r, "_mtu", "") or theme.DASH)),
               align="right",
               style=lambda r: theme.AMBER if _g(r, "_mtu") else theme.MUTED,
               raw=lambda r: _g(r, "_mtu")),
        Column("VLAN", 9, switch_vlan, style=switch_vlan_style,
               raw=lambda r: _g(r, "_vlan") if r.get("tag") == "pg" else None),
        Column("PORTS", 6, lambda r: str(_g(r, "_ports", 0) or 0), align="right",
               raw=lambda r: _g(r, "_ports", 0)),
        Column("UPLINKS", 8,
               switch_only(lambda r: ", ".join(_g(r, "_uplinks", []) or []) or theme.DASH),
               raw=lambda r: len(_g(r, "_uplinks", []) or [])),
        Column("PGS", 4, switch_only(lambda r: str(len(_g(r, "_portgroups", []) or []))),
               align="right", raw=lambda r: len(_g(r, "_portgroups", []) or [])),
    ),
)

# ── vApp / resource pool / folder / datacenter ────────────────────────────────

VAPP_PROPS = (
    "name",
    "vAppConfig.product",
    "vAppConfig.property",
    "vAppConfig.entityConfig",
    "vAppConfig.ipAssignment",
    "summary.config.cpuAllocation",
    "summary.config.memoryAllocation",
    "runtime.cpu",
    "runtime.memory",
    "vm",
    "resourcePool",
    "parent",
    # A vApp lives in two hierarchies at once: `parent` is the resource pool it draws
    # against, which is the path this tool builds for it, and `parentFolder` is where it
    # appears in VMs & Folders. Without the second one, `ls` of a VM folder holding four
    # vApps listed nothing — the vApps' paths all start `/dc/host/…`, so no prefix walk
    # down `/dc/vm/…` could ever reach them.
    "parentFolder",
)


def vapp_state(row: dict) -> str:
    """A vApp has no power state of its own; ``_state`` is joined in by enrich_vapps."""
    state = _g(row, "_state", "")
    glyph = {"poweredOn": theme.ON, "poweredOff": theme.OFF, "partial": theme.PARTIAL}.get(
        state, theme.DASH
    )
    label = {"poweredOn": "on", "poweredOff": "off", "partial": "partial",
             "empty": "empty"}.get(state, "?")
    return f"{glyph} {label}"


def vapp_state_style(row: dict) -> str:
    return {"poweredOn": "ok", "partial": "warn", "poweredOff": "muted"}.get(
        _g(row, "_state", ""), "muted"
    )


VAPP = ObjectType(
    tag="va",
    colour="GREEN",
    icon="\uf1b3",  # cubes
    label="vApp",
    plural="VAPPS",
    heading="vApps",
    vim_type=vim.VirtualApp,
    props=VAPP_PROPS,
    container=True,
    columns=(
        Column("NAME", 22, lambda r: _g(r, "name", "?"), fit=True),
        Column("STATE", 10, vapp_state, style=vapp_state_style,
               raw=lambda r: _g(r, "_state")),
        Column("VMS", 5, lambda r: str(len(_g(r, "vm", []) or [])), align="right",
               raw=lambda r: len(_g(r, "vm", []) or [])),
        Column("PROPS", 6, lambda r: str(len(_g(r, "vAppConfig.property", []) or [])),
               align="right", raw=lambda r: len(_g(r, "vAppConfig.property", []) or [])),
    ),
)

RESPOOL = ObjectType(
    tag="rp",
    colour="GREEN",
    icon="\uf1b2",  # cube
    label="Resource pool",
    plural="RESOURCE POOLS",
    vim_type=vim.ResourcePool,
    props=(
        "name", "vm", "resourcePool", "parent", "owner",
        # What a resource pool *is*: two allocations and what is drawn against them. A
        # pool page that shows only its name says nothing about the one thing it does.
        "config.cpuAllocation",
        "config.memoryAllocation",
        "runtime.cpu",
        "runtime.memory",
        # What the H5 client's Resource Settings panel reads: how much of the reservation
        # is spoken for, what is left, and what the guests are actually doing.
        "summary.quickStats",
        "summary.configuredMemoryMB",
        "runtime.overallStatus",
    ),
    container=True,
    columns=(
        Column("NAME", 24, lambda r: _g(r, "name", "?"), fit=True),
        Column("VMS", 5, lambda r: str(len(_g(r, "vm", []) or [])), align="right",
               raw=lambda r: len(_g(r, "vm", []) or [])),
        # `-1` is vSphere's own word for unlimited and `null` is this format's. Neither is
        # the string "unlimited", which is what the table prints and a script would have
        # had to match on.
        Column("CPU LIMIT", 11, lambda r: mhz_limit(_g(r, "config.cpuAllocation")),
               align="right", json_key="cpu_limit_mhz", raw=lambda r: _limit_of(_g(r, "config.cpuAllocation"))),
        Column("MEM LIMIT", 11, lambda r: mb_limit(_g(r, "config.memoryAllocation")),
               align="right", json_key="memory_limit_mb", raw=lambda r: _limit_of(_g(r, "config.memoryAllocation"))),
        Column("SHARES", 8, lambda r: shares_text(_g(r, "config.cpuAllocation")),
               raw=lambda r: _shares_of(_g(r, "config.cpuAllocation"))),
    ),
)

FOLDER = ObjectType(
    tag="f",
    colour="MUTED",
    icon="\uf07b",  # folder
    label="Folder",
    plural="FOLDERS",
    vim_type=vim.Folder,
    props=("name", "childEntity", "parent"),
    container=True,
    columns=(
        Column("NAME", 28, lambda r: _g(r, "name", "?"), fit=True),
        Column("CHILDREN", 9, lambda r: str(len(_g(r, "childEntity", []) or [])),
               align="right", raw=lambda r: len(_g(r, "childEntity", []) or [])),
    ),
)

# The vCenter itself. Synthetic: there is no managed object for "the vCenter" to collect,
# so its row is built from the session's `about` and the environment it connected with.
# It exists to be the root of the explorer tree — a datacenter is not the top of anything,
# it is a thing *inside* a vCenter, and the tree said otherwise — and to give the vCenter
# somewhere to have a detail page, which is where its version and its available updates
# belong. It also leaves room for the obvious next step: several registered environments
# as several roots of one tree is an extra row here, not a redesign.
VCENTER = ObjectType(
    tag="vc",
    colour="AMBER",
    # A globe: the one thing that contains all the others. The three it must not be
    # confused with are taken — server is a host, building is a datacenter, sitemap is a
    # cluster — and this reads as "the whole estate" at one cell against all three.
    icon="\uf0ac",
    label="vCenter",
    plural="VCENTERS",
    vim_type=vim.Folder,  # never collected; the row is built, see `inventory.vcenter_row`
    props=("name",),
    container=True,
    columns=(Column("NAME", 28, lambda r: _g(r, "name", "?"), fit=True),),
)

DATACENTER = ObjectType(
    tag="dc",
    colour="ORANGE",
    icon="\uf1ad",  # building
    label="Datacenter",
    plural="DATACENTERS",
    vim_type=vim.Datacenter,
    props=("name", "parent"),
    container=True,
    columns=(Column("NAME", 28, lambda r: _g(r, "name", "?"), fit=True),),
)



POD_PROPS = (
    "name",
    "summary.capacity",
    "summary.freeSpace",
    "childEntity",
    "parent",
    # Storage DRS: the whole reason a datastore cluster exists rather than a folder.
    "podStorageDrsEntry.storageDrsConfig.podConfig",
)


def _pod_pct(row) -> float:
    capacity = _g(row, "summary.capacity", 0) or 0
    free = _g(row, "summary.freeSpace", 0) or 0
    return (capacity - free) / capacity * 100 if capacity else 0.0


def _pod_used(row) -> str:
    capacity = _g(row, "summary.capacity", 0) or 0
    return f"{_pod_pct(row):.0f}%" if capacity else theme.DASH


POD = ObjectType(
    tag="pod",
    label="Datastore cluster",
    plural="DATASTORE CLUSTERS",
    colour="BLUE",
    icon="\uf247",  # object-group: a set of datastores, not another datastore
    heading="Datastore Clusters",
    vim_type=vim.StoragePod,
    props=POD_PROPS,
    container=True,
    columns=(
        Column("NAME", 26, lambda r: _g(r, "name", "?"), fit=True),
        Column("DATASTORES", 11, lambda r: str(len(_g(r, "childEntity", []) or [])),
               align="right", raw=lambda r: len(_g(r, "childEntity", []) or [])),
        Column("CAPACITY", 11, lambda r: human_bytes(_g(r, "summary.capacity")),
               align="right", json_key="capacity_bytes", raw=lambda r: _g(r, "summary.capacity")),
        Column("FREE", 11, lambda r: human_bytes(_g(r, "summary.freeSpace")),
               align="right", style=lambda r: theme.free_space(_free_pct(r)),
               json_key="free_bytes", raw=lambda r: _g(r, "summary.freeSpace")),
        Column("USED", 6, _pod_used, align="right",
               json_key="used_percent", raw=lambda r: round(_pod_pct(r), 1) if _g(r, "summary.capacity") else None),
    ),
)


TYPES: dict[str, ObjectType] = {
    t.tag: t
    for t in (
        VM, TEMPLATE, HOST, CLUSTER, VAPP, RESPOOL, FOLDER, DATASTORE, POD, NETWORK,
        DVSWITCH, VSWITCH, DATACENTER, VCENTER,
    )
}

# vSphere's class name for a type back to our tag, for the surfaces that are handed a
# managed object rather than a row — an alarm says its entity is a `VirtualMachine`, and
# the reader should see the same marker the explorer uses. First tag wins, so a template
# resolves to `vm`, which is the class it actually is — and a `HostSystem` resolves to `h`
# rather than to the standard switch that borrows the class to have one at all.
# pyVmomi names its classes `vim.VirtualMachine`, so the prefix comes off both sides.
TAG_FOR_VIM: dict[str, str] = {}
for _tag, _spec in TYPES.items():
    TAG_FOR_VIM.setdefault(_spec.vim_type.__name__.replace("vim.", ""), _tag)


def tag_for_vim(name: str) -> str:
    """``"VirtualMachine"`` -> ``"vm"``. Empty when it is a type this tool does not model."""
    return TAG_FOR_VIM.get((name or "").replace("vim.", ""), "")


# Fixed group order for the Ctrl+K palette. Relevance-ordered groups would move under
# the operator's fingers between keystrokes; a stable order preserves muscle memory.
#
# From the infrastructure down to the workload: the containers first (clusters, hosts), then
# what they provide (storage, networks), then the application grouping (vApps), and the VMs
# last — a VM-heavy estate would otherwise flood the top of the pane and push the handful of
# clusters and hosts an operator is usually searching for off the first screen. Templates
# sit with the VMs they are images of, just above them.
PALETTE_ORDER = ("cl", "h", "ds", "pg", "va", "tpl", "vm")

HIERARCHIES: dict[str, dict[str, tuple[str, ...]]] = {
    # `vc` is the root of every lens: a datacenter is not the top of anything, it is a
    # thing inside a vCenter, and a tree that started at the datacenter said otherwise —
    # which left the vCenter itself with nowhere to be selected and nowhere to have a page.
    # `vm` under `dc` is not where a running VM goes — it belongs to its cluster — but a
    # VM with no host yet has nowhere else to be, and the alternative is not drawing it.
    # A clone is exactly that for the length of the copy: registered, visible in the
    # inventory, and not yet placed on a host.
    # A host is a leaf here, not a container: the Hosts & Clusters lens is about compute,
    # and a host that opens onto its standard vSwitches reads as though a switch were a
    # thing the host contains the way a cluster contains hosts. The per-host switches are a
    # networking concern and live in the networks lens, under the host they sit on.
    "hosts": {"vc": ("dc",), "dc": ("cl", "h", "vm"), "cl": ("h", "rp", "va", "vm"),
              "rp": ("rp", "va", "vm"), "va": ("vm",)},
    "vms": {"vc": ("dc",), "dc": ("f", "vm", "tpl", "va"),
            "f": ("f", "vm", "tpl", "va"), "va": ("vm",)},
    # Folders nest inside folders, in every lens. Leaving that edge out is why a vCenter
    # that organises its storage or networks into folders showed almost nothing.
    "storage": {"vc": ("dc",), "dc": ("f", "pod", "ds"),
                "f": ("f", "pod", "ds"), "pod": ("ds",)},
    # Switches are the parent of the portgroups on them — both kinds. Distributed switches
    # sit at the datacenter, where they belong; standard switches are per-host and hang
    # under the host they are on — cluster, host, then its vSwitches and their portgroups —
    # so the three `vSwitch0`s of a three-host cluster read as one each under its own host
    # rather than as three identical rows under nothing. This is the one lens that reaches
    # hosts for a networking reason; the Hosts & Clusters lens carries no switches at all.
    "networks": {"vc": ("dc",), "dc": ("f", "cl", "h", "vds", "pg"),
                 "cl": ("h",), "f": ("f", "vds", "pg"),
                 "h": ("vss",), "vds": ("pg",), "vss": ("pg",)},
}

# The types from the top of the inventory down, for a listing that has one of each rather
# than a tree of them: the vCenter, its datacenters, then compute, then the resources a
# workload sits on, then the workload itself.
#
# Derived from the hierarchy table rather than written beside it — a topological pass over
# the four lenses, breaking ties by how deep a type sits — so an edge added there cannot
# leave this behind. Sorting by count instead put a datacenter under a folder because there
# happened to be more folders, which reads as an ordering that means something and does
# not.
def _depths() -> dict[str, int]:
    """How far each type sits from the root, taking the deepest path that reaches it."""
    depth = {"vc": 0}
    for _ in range(8):  # more than the deepest chain; a fixed point is reached long before
        for lens in HIERARCHIES.values():
            for parent, children in lens.items():
                if parent not in depth:
                    continue
                for child in children:
                    if child == parent:
                        continue  # a folder inside a folder is the same rung
                    depth[child] = max(depth.get(child, 0), depth[parent] + 1)
    return depth


def _first_lens() -> dict[str, int]:
    """Which lens a type belongs to first: compute, then networks, then storage, then VMs.

    The tie-break inside a rung. Without it a template sorts between a cluster and a host
    because both happen to hang off a datacenter, which reads as a statement about the
    inventory rather than as the coin-flip it is.
    """
    order = ("hosts", "networks", "storage", "vms")
    out: dict[str, int] = {}
    for rank, lens in enumerate(order):
        for parent, children in HIERARCHIES[lens].items():
            for tag in (parent, *children):
                out.setdefault(tag, rank)
    return out


# What runs, as opposed to what holds or connects things. These sort last however deep the
# hierarchy puts them: the order exists so a mixed listing reads from the vCenter down to
# the workload, and a standard portgroup — four rungs down the hosts lens, under a host and
# its vSwitch — is not a workload just because it sits deeper than one.
WORKLOADS = ("vm", "tpl")


def hierarchy_order() -> tuple[str, ...]:
    """Every type, root first and workload last."""
    depth, lens = _depths(), _first_lens()
    known = list(TYPES)
    return tuple(sorted(
        known,
        key=lambda tag: (tag in WORKLOADS, depth.get(tag, 99), lens.get(tag, 9),
                         known.index(tag))))


# Every type that can hold children in at least one lens, and therefore every type whose
# default expansion is a choice worth offering. Derived from the hierarchy table rather
# than written beside it, so adding an edge there cannot leave this behind. The vCenter is
# excluded: it is the root, and a root that starts closed is a tree that starts empty.
EXPANDABLE: tuple[str, ...] = tuple(sorted({
    parent
    for lens in HIERARCHIES.values()
    for parent, children in lens.items()
    if children and parent != "vc"
}))

HIERARCHY_LABELS = {
    "hosts": "Hosts & Clusters",
    "vms": "VMs & Folders",
    "storage": "Storage",
    "networks": "Networks",
}


def enrich_vapps(session, rows: list[dict]) -> list[dict]:
    """Join each vApp's derived power state in with **one** batched call.

    A vApp's state is its members' states, and asking each member individually would be N
    round trips — exactly what the collector rule exists to prevent.
    """
    states = {
        r["moref"]: r.get("runtime.powerState")
        for r in session.collect(vim.VirtualMachine, ("runtime.powerState",))
    }
    for row in rows:
        member_states = [
            states.get(ref._moId) for ref in (row.get("vm") or []) if states.get(ref._moId)
        ]
        if not member_states:
            row["_state"] = "empty"
        elif all(s == "poweredOn" for s in member_states):
            row["_state"] = "poweredOn"
        elif all(s == "poweredOff" for s in member_states):
            row["_state"] = "poweredOff"
        else:
            row["_state"] = "partial"
    return rows


def enrich_networks(session, rows: list[dict]) -> list[dict]:
    """Merge distributed-portgroup detail into the generic network rows.

    A view on ``vim.Network`` returns standard portgroups *and* DVPGs, but DVPG-only
    property paths are invalid against the base type, so the extras need a second call.
    Type is decided by the object's class, never its name — this environment has a DVPG
    literally called "VM Network", which is exactly how name-based guessing fails.
    """
    dvpg = {
        r["moref"]: r
        for r in session.collect(vim.dvs.DistributedVirtualPortgroup, DVPG_PROPS)
    }
    switch_names = {r["moref"]: r.get("name", "?") for r in session.collect(
        vim.DistributedVirtualSwitch, ("name",)
    )}

    standard = _standard_portgroups(session)
    from . import switches as switch_info

    first_switch: dict[str, str] = {}
    for switch in sorted(switch_info.standard_switches(session),
                         key=lambda item: (item.name, item.host)):
        first_switch.setdefault(switch.name, switch.moref)

    for row in rows:
        extra = dvpg.get(row["moref"])
        if extra is None:
            row["_kind"] = "std"
            # A standard portgroup is defined on each host separately, so its VLAN and
            # switch live in the host's network config rather than on the network object.
            # Without this the column simply read "—" for every one of them.
            spec = standard.get(row.get("name", ""))
            if spec:
                row["_vlan"], row["_switch"] = spec
                # The switch row this one hangs off, so the tree and `related` have a
                # parent to point at. A standard portgroup is defined once per host, so
                # there are as many switches as hosts that have it — the first host's, by
                # name, and the listing is one line per network either way. The per-host
                # view is `host info -s network-topology`, which shows all of them.
                row["_switch_ref"] = first_switch.get(row["_switch"], "")
            continue
        row["_kind"] = "dvpg"
        row["_key"] = extra.get("key", "")
        row["_uplink"] = bool(extra.get("config.uplink"))
        row["_ports"] = str(extra.get("config.numPorts", "") or theme.DASH)
        switch = extra.get("config.distributedVirtualSwitch")
        row["_switch"] = switch_names.get(switch._moId, theme.DASH) if switch else theme.DASH
        row["_switch_ref"] = switch._moId if switch else ""
        row["_vlan"] = _vlan_text(extra.get("config.defaultPortConfig"))
    return rows


def enrich_switches(session, rows: list[dict]) -> list[dict]:
    """What a distributed switch's listing needs beyond its collected properties.

    Three things, and none of them is a second round trip per switch: the version comes
    from `config.productInfo`, which the collector now fetches; the uplink names from
    `config.uplinkPortPolicy`, likewise; and whether an upgrade is available from one
    `QueryAvailableDvsSpec` for the whole vCenter, asked once however many switches there
    are. The portgroup count is a walk over rows already collected.
    """
    from . import inventory
    from . import switches as switch_info

    newest = switch_info.newest_version(session) if rows else ""
    # The portgroups, through the cache that already holds them where it does: a switch
    # listing asked for its own count and got zero, because `cached` answers with what has
    # been collected rather than collecting. During a cache-only first paint it still does
    # exactly that — the count fills in on the second pass rather than costing a round trip
    # on the first.
    portgroups = ([] if inventory.only_cached() else inventory.rows_for(session, "pg"))
    counts: dict[str, int] = {}
    for portgroup in portgroups:
        ref = portgroup.get("_switch_ref")
        if ref:
            counts[ref] = counts.get(ref, 0) + 1

    for row in rows:
        config = row.get("config")
        product = getattr(config, "productInfo", None)
        row["_version"] = str(getattr(product, "version", "") or "")
        row["_newest"] = newest
        row["_upgradable"] = bool(
            newest and switch_info._version_key(newest) > switch_info._version_key(row["_version"]))
        row["_mtu"] = getattr(config, "maxMtu", None)
        row["_uuid"] = str(getattr(config, "uuid", "") or "")
        policy = getattr(config, "uplinkPortPolicy", None)
        row["_uplinks"] = sorted(getattr(policy, "uplinkPortName", None) or [])
        row["_pgs"] = counts.get(row["moref"], 0)
        # Same reason the standard switch rows carry one: the network view draws switches
        # through the portgroup's columns, and TYPE asked a switch what kind of portgroup
        # it was.
        row["_kind"] = "vds"
    return rows


def enrich_datastores(session, rows: list[dict]) -> list[dict]:
    """Name the datastore cluster each datastore is in, if it is in one.

    `parent` already carries it, and reading `.name` off that managed object is a round
    trip per datastore — 33 of them on a provider vCenter, on every storage list. One call
    for every pod's `childEntity` answers all of them, which is the same trade the DVPG
    enrichment above makes.

    Standalone is the empty string rather than a dash: the column decides how to draw
    "none", and a sort key is easier to reason about when absence is falsy.
    """
    members: dict[str, str] = {}
    for pod in session.collect(vim.StoragePod, ("name", "childEntity")):
        for child in pod.get("childEntity") or []:
            members[getattr(child, "_moId", "")] = pod.get("name", "?")
    for row in rows:
        row["_cluster"] = members.get(row["moref"], "")
    return rows


def enrich_pods(session, rows: list[dict]) -> list[dict]:
    """What a datastore cluster holds: how many VMs across its members.

    The cluster's own `summary` has capacity and free space but says nothing about what is
    living on it, and that is the question a row in a storage list is read for. Its members
    know, so this is one call for every datastore's `vm` list rather than a page open.
    """
    on_each = {r["moref"]: len(r.get("vm") or [])
               for r in session.collect(vim.Datastore, ("vm",))}
    for row in rows:
        row["_vms"] = sum(on_each.get(getattr(child, "_moId", ""), 0)
                          for child in (row.get("childEntity") or []))
    return rows


def _standard_portgroups(session) -> dict[str, tuple[str, str]]:
    """``name -> (vlan, vswitch)`` for every standard portgroup, across all hosts.

    One batched call for the hosts, not one per portgroup: 0.13s for four hosts on a
    provider vCenter, and the answer is cached with the rest of the network rows.

    Hosts can disagree — the same portgroup name on a different VLAN or a different
    vSwitch is a real and hard-to-spot misconfiguration — so a disagreement is reported as
    ``mixed`` rather than resolved by taking whichever host answered first.
    """
    seen: dict[str, tuple[set, set]] = {}
    try:
        hosts = session.collect(vim.HostSystem, ("config.network.portgroup",))
    except Exception:  # noqa: BLE001 - an account without host config still gets the list
        return {}

    for host in hosts:
        for portgroup in host.get("config.network.portgroup") or []:
            spec = getattr(portgroup, "spec", None)
            if spec is None:
                continue
            vlans, switches = seen.setdefault(spec.name, (set(), set()))
            vlans.add(spec.vlanId)
            switches.add(spec.vswitchName)

    def one(values: set, mixed: str) -> str:
        if len(values) > 1:
            return mixed
        return str(next(iter(values))) if values else theme.DASH

    # The raw value, not the word: `pg_vlan` spells `0` as `untagged` for the screen and
    # `pg_vlan_raw` reports it as `null` for a script, and both need the number. Putting
    # the word on the row made the payload say `"untagged"` for a standard portgroup and
    # `null` for a distributed one that is in exactly the same state.
    return {name: (one(vlans, "mixed"), one(switches, "mixed"))
            for name, (vlans, switches) in seen.items()}


def _vlan_text(port_config) -> str:
    """VLAN can be a single id, a trunk range list, or PVLAN — flatten for a column."""
    spec = getattr(port_config, "vlan", None)
    if spec is None:
        return theme.DASH
    if isinstance(spec, vim.dvs.VmwareDistributedVirtualSwitch.TrunkVlanSpec):
        ranges = ",".join(
            f"{r.start}-{r.end}" if r.start != r.end else str(r.start) for r in spec.vlanId
        )
        return ranges or theme.DASH
    if isinstance(spec, vim.dvs.VmwareDistributedVirtualSwitch.PvlanSpec):
        return f"pvlan {spec.pvlanId}"
    vlan_id = getattr(spec, "vlanId", None)
    return str(vlan_id) if vlan_id is not None else theme.DASH
