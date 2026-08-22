"""The blocks a detail page is made of, for every object type.

`DetailScreen` was 2,473 lines and 91 methods, of which 42 were renderers: ten
`_*_blocks` that assemble a page for one object type, sixteen `_*_rows` that build a
section of one, and the readers that feed them. That is a rendering library wearing a
Screen costume — the class docstring said so — and it made the screen's own job, which is
composing widgets and handling keys, hard to find inside it.

A mixin rather than free functions, and deliberately: these read `self.row`,
`self.app.session`, `self.bar_cells_for()` and the width the pane has been given, so
turning them into functions means inventing a context object and threading it through
1,500 lines. Splitting the class across two files is the change that is safe to make in
one commit; giving the renderers a smaller thing to stand on is a design question, and
merging them with the CLI's copies — which is where that question leads — is item 20.
"""
from __future__ import annotations

import contextlib

from rich.text import Text

from .. import (
    hostinfo,
    hostview,
    inventory,
    metrics,
    ops,
    pageview,
    telemetry,
    theme,
)
from .. import storage as storage_mod
from ..errors import fault_text
from ..hostview import (
    chips,
)
from ..log import absent as log_absent
from ..log import mod
from ..objects import FIT_MAX as NAME_MAX
from ..objects import (
    human_bytes,
    plural,
    shares_text,
    vm_consumed_pct,
    vm_cpu_pct,
    vm_mem_pct,
)
from .layout import (
    BARE_RESERVE,
    CONTINUED,
    CPU_FIGURES,
    GB,
    LABEL,
    MEM_FIGURES,
    NET_COL,
    PCT_CELL,
    POLICY_COLOURS,
    SECTION_INDENT,
    _backing_ref,
    _bar_cell,
    _pct,
    _rate,
    _update_row,
    short_host,
    update_rows,
    version_line,
)
from .widgets import (
    checkbox,
)

log = mod("blocks")



class PageBlocks:
    """The renderers. Mixed into `DetailScreen`, which is the only thing that has these."""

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
        except Exception as exc:  # noqa: BLE001 - never let an alarm read break the page
            log_absent("alarm block", exc)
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

        host_name = ""
        host_ref = row.get("runtime.host")
        if host_ref is not None:
            with contextlib.suppress(Exception):
                hosts = {r["moref"]: r.get("name", "")
                         for r in inventory.rows_for(self.app.session, "h")}
                host_name = short_host(hosts.get(getattr(host_ref, "_moId", None), ""))

        state = f"{glyph} {row.get('runtime.powerState', '?')}"
        if host_name:
            state += f" ({host_name})"

        identity = [
            ("state", state, theme.hexed(style)),
            ("guest os", row.get("config.guestFullName") or theme.DASH, None),
            ("hostname", row.get("guest.hostName") or theme.DASH, None),
            ("ip", row.get("guest.ipAddress") or theme.DASH,
             theme.IP if row.get("guest.ipAddress") else theme.MUTED),
            ("hardware", f"{row.get('config.version', '?')} · {row.get('config.firmware', '?')}", None),
        ]

        tools_block = pageview.tools_rows(row, vm, continued=CONTINUED)

        cpu = row.get("config.hardware.numCPU", 0)
        memory = row.get("config.hardware.memoryMB", 0)
        # The shape of the machine, and only that — what it is *using* is UTILISATION,
        # two sections above. Cores per socket and the hot-add flags were on the command
        # line and not here, which is the drift the parity rule exists to catch.
        cores = row.get("config.hardware.numCoresPerSocket", 1)
        resources = [
            ("cpu", f"{cpu} vCPU · {cores} core/socket", None),
            ("memory", f"{memory / 1024:.0f} GB" if memory >= 1024 else f"{memory} MB", None),
            ("hot-add",
             f"cpu {'enabled' if row.get('config.cpuHotAddEnabled') else 'disabled'}"
             f" · memory {'enabled' if row.get('config.memoryHotAddEnabled') else 'disabled'}",
             None),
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
        except Exception as exc:  # noqa: BLE001 - a flag that cannot be read is not an error
            log_absent("vm blocks", exc)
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
    def _cdroms(self, vm) -> list:
        if vm is None:
            return []
        try:
            return ops.cdroms(vm)
        except Exception as exc:  # noqa: BLE001
            log_absent("cdroms", exc)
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
                rows.append((" ", chips([(text, theme.role(POLICY_COLOURS[kind])) for text, kind in tags]),
                             None))
        return rows
    def _disk_note(self, vm) -> str:
        """"across 2 disks, both thin" — the fact the three figures follow from."""
        try:
            disks = list(ops.disks(vm))
        except Exception as exc:  # noqa: BLE001
            log_absent("disk note", exc)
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
        except Exception as exc:  # noqa: BLE001
            log_absent("guest filesystems", exc)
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

        # Both surfaces build these from one function: the CLI prints the same five
        # sections, and a second copy of them is how the two came to disagree.
        for title, rows in hostview.config_blocks(detail,
                                                  nics_expanded=self._nics_expanded):
            # The section says the key exists, the triangle on each row says which rows
            # have something behind them — the pair the datastore page already uses.
            if title == "PHYSICAL NICS" and any(nic.hardware for nic in detail.pnics):
                title = self._heading_with_hint(
                    title, "b",
                    ("hide" if self._nics_expanded else "show") + " the card names")
            blocks.append((title, rows))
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
        except Exception as exc:  # noqa: BLE001 - a pre-flight that fails is not an error page
            log_absent("evacuation rows", exc)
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
                      f"{plural(plan.peers, 'other host')}",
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
        return pageview.attached_vms(self.app.session, self.row)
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
        except Exception as exc:  # noqa: BLE001
            log_absent("vapp vms", exc)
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
        except Exception as exc:  # noqa: BLE001
            log_absent("pod blocks", exc)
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
        except Exception as exc:  # noqa: BLE001
            log_absent("ds hosts", exc)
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
        except Exception as exc:  # noqa: BLE001 - the capacity block above still stands
            log_absent("ds breakdown rows", exc)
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
        except Exception as exc:  # noqa: BLE001
            log_absent("vsan rows", exc)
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
        except Exception as exc:  # noqa: BLE001 - the rest of the page is still worth showing
            log_absent("vsan health rows", exc)
            return []
        if not status.nodes:
            return []

        rows = []
        line = Text(plural(len(status.nodes), "node"),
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
            resync = Text(plural(status.resync_objects, "object"), style=theme.ORANGE)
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
                         Text(f"across {plural(status.disks, 'capacity device')} · "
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
        except Exception as exc:  # noqa: BLE001
            log_absent("vsan esa", exc)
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
        except Exception as exc:  # noqa: BLE001 - the rest of the page is still worth showing
            log_absent("vsan balance rows", exc)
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
        except Exception as exc:  # noqa: BLE001
            log_absent("network names", exc)
            return {}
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
        except Exception as exc:  # noqa: BLE001
            log_absent("ds gaps", exc)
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
        return pageview.cluster_vms(self.app.session, self.row)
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
        except Exception as exc:  # noqa: BLE001 - the rest of the page is still worth showing
            log_absent("cluster vms", exc)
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
    def _drs_rows(self):
        """DRS configuration as vCenter stores it, decoded — shared with `cluster info`."""
        return pageview.drs_rows(self.live())
    def _ha_rows(self):
        """HA configuration, including the admission-control policy in words.

        Reads the same `configurationEx` the DRS block does, and through the same cache:
        two blocks asking one cluster for one property cost one round trip, not two.
        """
        return pageview.ha_rows(self.live())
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
        out = []
        for child in pageview.children_of(self.app.session, self.row, tag):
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
        except Exception as exc:  # noqa: BLE001 - navigation must never break the page
            log_absent("children", exc)
            return []
