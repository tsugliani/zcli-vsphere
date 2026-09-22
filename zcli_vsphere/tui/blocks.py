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
    pageview,
    telemetry,
    theme,
)
from ..log import absent as log_absent
from ..log import mod
from ..objects import (
    plural,
    shares_text,
    short_host,  # noqa: F401
    )
from .layout import (
    BARE_RESERVE,
    GB,
    LABEL,
    SECTION_INDENT,
    _backing_ref,
)
from .widgets import (
    checkbox,
    key_hint,
)

log = mod("blocks")

# The fixed parts of a NIC row on the network page: its own indent under the VM's name,
# the widest a MAC can be with a gap after it, and the longer of the two states. The two
# variable columns are measured from the data and cut only against what is left.
NIC_ROW_INDENT = 5
MAC_CELL = 19
STATE_CELL = len("disconnected")
# Floors, for a terminal narrow enough that something has to give.
LABEL_MIN = 9
NET_MIN = 12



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

        # `theme.SEVERITY`, not a fourth copy of it: this table used to be written out
        # here as literals and disagreed with the pane's about what a warning is.
        from .panes import severity_colour as colour_of
        out = []
        for alarm in alarms:
            # Fixed-width columns first, free text last. An alarm name is arbitrary prose —
            # "High pNic error rate detected. Check the host's vSAN performance view for
            # details" — so padding it to a guessed width pushed the date off the end of
            # some rows and left a gap on others. Nothing follows the name now, so it can
            # be any length and the columns before it always line up.
            line = Text()
            line.append(f"{alarm.severity:<9}",
                        style=f"bold {colour_of(alarm.severity)}")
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
            "vds": self._vds_blocks,
            "vss": self._vss_blocks,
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
        from .. import lifecycle

        row = self.row
        session = self.app.session
        version = row.get("about.version", "")
        build = row.get("about.build", "")

        feed = lifecycle.cached("vcenter")
        identity = [
            ("product", row.get("about.name") or "vCenter Server", None),
            ("version", pageview.version_line(version, build, feed), None),
            ("api", row.get("about.apiVersion", "") or theme.DASH, None),
            ("os", row.get("about.osType", "") or theme.DASH, None),
        ]

        identity += pageview.update_rows(lifecycle.newer(feed, version, build), feed,
                                         hint=key_hint("x u", "see every release"))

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
        """The VM page, from `pageview`. What stays here is the three measurements a pane
        can make and a terminal cannot — see `VmLayout` — and the storage reading, cached
        for the whole page build so nine rows across three sections cost one call."""
        vm = self.live()

        def utilisation(long, short):
            figures = self.fit_figures(LABEL, long, short)
            # LABEL is the width `_sections` gives a label; these rows carry one, unlike
            # the full-width filesystem rows below.
            return figures, self.bar_cells_for(LABEL, figures)

        def mounts(width, long, short):
            figures = self.fit_figures(width, long, short)
            return figures, self.bar_cells_for(width, figures.values())

        return pageview.vm_blocks(
            self.app.session, self.row, vm=vm,
            read=lambda: self._storage_info(vm),
            layout=pageview.VmLayout(
                utilisation=utilisation,
                storage_bar=lambda figures: self.bar_cells_for(LABEL, [figures]),
                mounts=mounts,
                # The pane, less the indent and the label column: what a row that draws
                # its own columns — the disks, the guest's filesystems — has to spend.
                row_width=max(40, self.content_width() - SECTION_INDENT - LABEL),
            ),
        )
    def _host_blocks(self):
        row = self.row
        blocks = [
            # STATE, HARDWARE and LOAD come from `pageview`; the key hint on the update
            # row is this surface's and is passed in.
            *pageview.host_blocks(self.app.session, row,
                                  bar_cells=self.bar_cells(BARE_RESERVE),
                                  hint=key_hint("x u", "see every release")),
            ("EVACUATION", self._evacuation_rows(row)),
        ]

        # The deep configuration is one extra call for one host — cheap here, and far too
        # expensive to put in the host *list*, which must stay a single batched call.
        host = self.live()
        if host is None:
            return blocks

        # Cached for the life of the page. `b` toggles whether each NIC prints the card
        # name that is already in this structure, and re-reading a host's whole
        # configuration to answer that is a round trip for a formatting decision.
        try:
            detail = getattr(self, "_host_cache", None)
            if detail is None:
                with telemetry.span("block.host.configuration"):
                    detail = hostinfo.gather(self.app.session, host)
                self._host_cache = detail
        except Exception as exc:  # noqa: BLE001 - a partial view beats an empty screen
            return [*blocks, ("CONFIGURATION", [("error", str(exc), theme.RED)])]

        # Both surfaces build these from one function: the CLI prints the same five
        # sections, and a second copy of them is how the two came to disagree.
        for title, rows in hostview.config_blocks(detail,
                                                  nics_expanded=self._nics_expanded,
                                                  width=self.content_width()):
            # The section says the key exists, the triangle on each row says which rows
            # have something behind them — the pair the datastore page already uses.
            if title == "PHYSICAL NICS" and any(nic.hardware for nic in detail.pnics):
                title = self._heading_with_hint(
                    title, "b",
                    ("hide" if self._nics_expanded else "show") + " the card names")
            elif title == "ADVANCED SETTINGS":
                # Say what the list is, muted beside the heading: every setting a host
                # carries that is not the shipped default, and only those. Parenthesised, not
                # dashed, so it reads as a subtitle the way the other section hints do — and
                # so the section is titled the same on both surfaces once the parenthetical
                # is set aside, which the CLI/TUI parity check requires.
                title = Text(title, style=f"bold {theme.CYAN}")
                title.append("  (non default values)", style=theme.MUTED)
            blocks.append((title, rows))
        return blocks
    def _evacuation_rows(self, row):
        """The shared pre-flight, held off the first paint: it reads the cluster, its peers
        and every VM on this host, which is slow enough to matter on the opening frame."""
        if self._slow_blocked():
            return []
        with telemetry.span("block.host.evacuation"):
            return pageview.evacuation_rows(self.app.session, row)

    def _ds_blocks(self):
        row = self.row
        # VSAN is shared as well; what stays here is the heading, which carries this
        # surface's key hint, and the four layout numbers the table budgets against.
        (_vsan_title, vsan_rows), = pageview.vsan_blocks(
            self.app.session, row,
            bar_cells=self.bar_cells_for(LABEL, ["100.0 TB of 100.0 TB"]),
            width=self.content_width() - SECTION_INDENT,
            settings=self.app.settings,
            expanded=self._groups_expanded,
        )
        return [
            # CAPACITY and ATTACHED come from `pageview`, which is where the command line
            # gets the same two. The bar's width is this pane's business and is passed in.
            *pageview.ds_blocks(self.app.session, row,
                                bar_cells=self.bar_cells(BARE_RESERVE)),
            # WHERE THE SPACE WENT is shared too; only the bar's width is this pane's.
            *pageview.ds_breakdown(
                self.app.session, row,
                bar_cells=self.bar_cells_for(LABEL, ["100.0 GB  100%"])),
            (self._vsan_heading(), vsan_rows),
            (
                self._heading_with_hint(
                    f"VIRTUAL MACHINES ({len(row.get('vm') or [])})",
                    "space",
                    ("collapse" if self._disks_expanded else "expand") + " disk lists",
                ),
                self._datastore_vms(),
            ),
        ]
    def _vds_blocks(self):
        """A distributed switch. Sections from `pageview`, as the command line gets them."""
        return list(pageview.vds_blocks(self.app.session, self.row))

    def _vss_blocks(self):
        """A standard switch — a different page, on purpose: see `pageview.vss_blocks`."""
        return list(pageview.vss_blocks(self.app.session, self.row))

    def _net_blocks(self):
        row = self.row
        return [
            # The sections come from `pageview`, which is where the command line gets the
            # same ones. What stays here is the layout: the count in the heading, and the
            # per-NIC table below, which is a page's answer rather than a listing's.
            *pageview.net_blocks(self.app.session, row),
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
    def _pod_blocks(self):
        """A datastore cluster. The sections come from `pageview`, which is where the
        command line gets the same three; the pane's width and its bar budget are this
        surface's business and are passed in."""
        return pageview.pod_blocks(self.app.session, self.row,
                                   width=self.content_width(), cells_for=self.bar_cells)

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

        # Every column is measured from the data, and the terminal decides what has to
        # give. The label column used to be elided to eight cells unconditionally, so
        # `Network adapter 1` read as `Network…` on a 200-column screen with half of it
        # empty — a cut made to fit a width nobody had measured.
        #
        # So both variable columns ask for what their longest value needs, and they are
        # only cut when the two together do not fit the pane. The portgroup name gives way
        # first: it is repeated on every row of a VM and the page is titled with it, while
        # the label is the only thing saying *which* NIC this is.
        labels = [(device.deviceInfo.label if device.deviceInfo else "nic")
                  for devices in cards.values() for device in devices]
        label_want = max((len(label) for label in labels), default=8) + 1
        net_want = min(max(
            (len(names.get(_backing_ref(d), "?"))
             for devices in cards.values() for d in devices),
            default=18,
        ) + 2, 34)

        room = (self.content_width() - SECTION_INDENT - NIC_ROW_INDENT
                - MAC_CELL - STATE_CELL)
        label_width, net_width = label_want, net_want
        if label_width + net_width > room:
            net_width = max(NET_MIN, room - label_width)
            if label_width + net_width > room:
                label_width = max(LABEL_MIN, room - net_width)

        out = []
        for vm in rows:
            out.append(("", pageview.vm_head(vm), None))
            for device in cards.get(vm["moref"], []):
                network = names.get(_backing_ref(device), "?")
                here = network == this_network
                connected = bool(device.connectable and device.connectable.connected)
                ink = theme.INK if here else theme.LINE

                line = Text(" " * NIC_ROW_INDENT)
                label = (device.deviceInfo.label if device.deviceInfo else "nic")
                line.append(f"{theme.elide(label, label_width - 1):<{label_width}}",
                            style=ink)
                line.append(f"{device.macAddress or theme.DASH:<{MAC_CELL}}",
                            style=theme.MAC if here else theme.LINE)
                line.append(f"{theme.elide(network, net_width - 1):<{net_width}}",
                            style=ink)
                line.append(
                    "connected" if connected else "disconnected",
                    style=theme.state_colour("connected" if connected else "disconnected")
                    if here else theme.LINE,
                )
                out.append(("", line, None))
        return out
    def _network_names(self) -> dict[str, str]:
        """moref -> portgroup name, from the inventory cache rather than per-NIC lookups."""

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

        def _store_of(device) -> str:
            fn = getattr(getattr(device, "backing", None), "fileName", "") or ""
            return fn.split("]")[0].lstrip("[") if "]" in fn else ""

        # The datastore column is measured across every disk *and* ISO on the page, not a
        # constant: a vSAN name is 26 cells and a fixed 18 ran the store into the path.
        store_col = min(max((len(_store_of(d)) for vm in rows
                             for d in self._disks_for(vm) + self._cdroms_for(vm)),
                            default=18), 40) + 2
        # Measured, not guessed: one long VM name used to shove every later column right.
        width = min(max((len(r.get("name", "")) for r in rows), default=20) + 1, 40)
        out = []
        for vm in rows:
            head = pageview.vm_head(vm, width)
            disks = self._disks_for(vm)
            # ISO-backed CD/DVDs whose file is on *this* datastore — the reason a share that
            # holds nobody's disk but somebody's ISO still lists the VM.
            isos_here = [d for d in self._cdroms_for(vm) if _store_of(d) == this_store]

            if not self._disks_expanded:
                here = [d for d in disks if _store_of(d) == this_store]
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
                if isos_here:
                    head.append(f" · {plural(len(isos_here), 'ISO')} here", style=theme.PEACH)
                out.append(("", head, None))
                continue

            out.append(("", Text("▾ ", style=theme.AMBER) + head, None))
            for device in disks:
                out.append(("", self._disk_line(device, this_store, store_col), None))
            for device in self._cdroms_for(vm):
                out.append(("", self._cdrom_line(device, this_store, store_col), None))
        return out
    def _cluster_blocks(self):
        """The cluster page. CAPACITY, UTILISATION and PER HOST come from `pageview`; the
        VM list, DRS and HA are still this surface's, and so are the two widths.

        Order: capacity, utilisation, DRS, HA, per host, VMs. How the cluster is *set up*
        belongs beside what it is doing, and it was underneath everything instead — a
        reader on a cluster of eighteen VMs scrolled past the whole list to find out
        whether HA was even on, which is how it was reported as having no section at all.
        The two long, scrolling blocks go last for the same reason.
        """
        row = self.row
        (_capacity_title, capacity), = pageview.cluster_capacity(row)
        if self.live() is None:
            return [(_capacity_title, capacity)]

        utilisation, per_host = pageview.cluster_load(
            self.app.session, row,
            bar_cells=self.bar_cells_for(LABEL, ["1000.0 / 1000 GHz"]),
            width=self.content_width(), settings=self.app.settings)

        vms, agents = pageview.cluster_vm_rows(
            self.app.session, row,
            width=self.content_width() - SECTION_INDENT - LABEL - 2)
        heading = f"VIRTUAL MACHINES ({len(vms)})"
        if agents:
            # Hidden, but not silently: "5 VMs" when vCenter says 7 is a discrepancy the
            # reader has to explain to themselves.
            heading += f"   {agents} agent VMs hidden"
        blocks = [
            (_capacity_title, capacity),
            utilisation,
            ("DRS", self._drs_rows()),
            ("HIGH AVAILABILITY", self._ha_rows()),
        ]
        vsan_rows = pageview.vsan_cluster_rows(self.app.session, self.live())
        if vsan_rows:
            blocks.append(("VSAN", vsan_rows))
        blocks += [per_host, (heading, vms)]
        return blocks
    def _cluster_vms_rows(self):
        """(VM rows, hidden agent count) — shared by the page and the open-child picker."""
        return pageview.cluster_vms(self.app.session, self.row)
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

        row = self.row
        (state,) = pageview.vapp_blocks(self.app.session, row)
        vms, count = pageview.vapp_member_rows(
            self.app.session, row, width=self.content_width() - SECTION_INDENT,
            settings=self.app.settings)
        return [
            state,
            (f"VIRTUAL MACHINES ({count})", vms),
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
