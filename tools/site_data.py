"""What the website is: six sections, and the pages under them.

**Six**, and a reader should be able to hold them in their head: what it is
(`index`), how to get it (`quickstart`), what changed (`changelog`), what it is *for*
(`use-cases`), everything it does (`reference`), and who wrote it and what it does not
promise (`about`).

It was eleven topics with a page per subsection — ninety pages, two levels of rail, and no
front door. Before that it was one scroll with every screenshot on it, which was fine at
four features and unreadable at forty. The shape that survives both is a landing page that
shows the tool, a reference read in chapters, and stories in between: somebody deciding
whether to install this needs a picture and a command, not a table of contents.

A *use case* is one question and both answers: the pane the TUI opens and the command the
CLI runs, as two tabs over the same thing. That pairing is the point of the rebuild. The
TUI is the default tab because it is what somebody opens first; the CLI tab is the same
question asked in a way you can put in a script.

Shots: `tui=` names a snapshot from `tests/__snapshots__/test_tui_snapshot`, so a screen
cannot appear here unless a test renders it. `cli=` names a capture from
`site/website/assets/cli`, written by `tools/cli_shots.py` against a real vCenter.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Case:
    """One question, answered on both surfaces."""

    slug: str
    title: str
    prose: str
    tui: str = ""          # snapshot name
    cli: str = ""          # capture name
    keys: str = ""         # the keystrokes, when the TUI answer is a sequence
    command: str = ""      # the command line, when the CLI answer is one
    note: str = ""         # what to notice in the pictures


@dataclass(frozen=True)
class Cast:
    """One screencast: a real session on one surface, recorded by `tools/screencasts.py`.

    A case is two pictures of one question. A cast is one surface *in motion* — the key,
    the pane that answers, the next key — which is the thing a picture cannot carry.
    `file` names a recording in `site/website/assets/casts`, so a cast cannot appear here
    unless something recorded it.
    """

    slug: str
    title: str
    prose: str
    surface: str           # "tui" or "cli"
    file: str              # recording name, without the .cast
    autoplay: bool = False  # start on its own when it scrolls into view; one per page at most
    # The frame shown before play, as a time into the recording: past the connect, on the
    # first screen worth seeing. A blank terminal is a picture of nothing.
    poster: str = "npt:0:05"


@dataclass(frozen=True)
class Page:
    slug: str
    title: str
    blurb: str = ""
    intro: str = ""
    cases: tuple[Case, ...] = field(default_factory=tuple)
    casts: tuple[Cast, ...] = field(default_factory=tuple)
    # Raw HTML *before* the cases, for the page whose first thing is not a picture: the
    # quickstart's install card was in `extra` and therefore under two screenshots of a
    # tool the reader has not installed yet.
    lead: str = ""
    extra: str = ""        # raw HTML appended after the cases
    # The topic this page sits under in the rail. Empty for a topic page itself.
    parent: str = ""


@dataclass(frozen=True)
class Release:
    """One version, and the handful of things in it worth looking at.

    The changelog itself stays in `CHANGELOG.md` and is read from there — a second copy
    would be a second thing to keep true. What lives here is the part a file of prose
    cannot carry: which entries are worth a picture, and which picture.
    """

    version: str
    date: str
    headline: str
    highlights: tuple[Case, ...] = field(default_factory=tuple)


# Newest first, as the changelog is. A release with no highlights still gets its section —
# the entries from CHANGELOG.md are the floor, and the pictures are what is added.
RELEASES: tuple[Release, ...] = (
    Release(
        version="0.3.24",
        date="2026-12-09",
        headline="The first release on PyPI: `uvx zcli-vsphere tui` now works anywhere uv does, "
                 "and `uv tool install zcli-vsphere` keeps it on PATH. The website has its own "
                 "address, zcli-vsphere.tsugliani.fr. Also fixed: the release-notes link of an "
                 "ESXi 9.1 build, an OVA exported from vCenter 8 naming its network by a moref, "
                 "`vapp on && vapp suspend` failing on vCenter 8, and `alarm ack` naming the "
                 "entity twice.",
        highlights=(
            Case(
                slug="rel-0324-notes",
                title="Release notes that open, on every ESXi 9 build",
                prose="""Broadcom files ESXi 9 release notes under three shapes of address —
                one for 9.0, one for an update, one for a patch — and the link was built in
                the newest shape only, so a 9.1 build's <em>notes</em> opened a 404. Each
                shape is built for the builds that use it now, and a live test fetches one
                page of every shape rather than trusting the newest three in the feed.""",
                tui="release_pane",
                cli="updates",
                command="zcli-vsphere env version",
            ),
        ),
    ),
    Release(
        version="0.3.23",
        date="2026-12-07",
        headline="A small one. `vm hw set --nested-hv` exposes hardware assisted virtualization "
                 "to the guest, which a hypervisor inside it needs — nested ESXi, KVM on Talos — "
                 "and since vSphere changes it only with the VM off, a running VM reports it as "
                 "skipped rather than sending a task that fails. Also fixed: `vm hw set` applied "
                 "CPU and memory under `--dry-run`, and `vm screenshot` could not find the "
                 "datacenter of a VM inside a vApp.",
        highlights=(
            Case(
                slug="rel-0323-nested-hv",
                title="A hypervisor in the guest, and the plan first",
                prose="""<code>--nested-hv</code> is the vSphere Client&#x27;s <em>Expose
                hardware assisted virtualization to the guest OS</em>, on the same verb that
                changes CPU and memory. vSphere takes it only from a VM that is off, so on a
                running one it is reported as skipped with the reason, like a CPU change
                without hot-add. And <code>vm hw set</code> now honours
                <code>--dry-run</code>: it printed nothing and applied the change, and the
                plan below is what it prints instead.""",
                cli="vm-hw-set-plan",
                command="zcli-vsphere --dry-run vm hw set zbox-35 --cpu 4 --nested-hv",
            ),
        ),
    ),
    Release(
        version="0.3.22",
        date="2026-10-08",
        headline="The release that holds the command line to the TUI's promises. Every verb "
                 "that changes the estate rehearses with `--dry-run` — fourteen never read the "
                 "flag, and `vm rm --dry-run` destroyed — and every verb the protected registry "
                 "names is refused before its plan on both surfaces; `vm on`, `shutdown`, "
                 "`restart`, the vApp power verbs, `host maintenance enter` and `vm xvmotion` "
                 "ask first, as the panes always did, and `--confirm NAME` is gone because `-y` "
                 "is the one way past a prompt. Every kind of value wears its role's colour on "
                 "both surfaces, every TUI column is as wide as its longest value, every footer "
                 "tells the truth and a pane that waits says so inside itself. The guest process "
                 "pane and `vm guest ps` read like `top`. Also fixed: `vm disk list` crashed "
                 "without `--json`, advanced search could not open a vCenter found in another "
                 "environment's index, and two rows wrapped at 120 columns.",
        highlights=(
            Case(
                slug="rel-0322-rehearse",
                title="Rehearse first, and be asked",
                prose="""<code>--dry-run</code> prints the plan and stops, on every command that
                changes the estate — fourteen reached their call without reading the flag, and
                <code>vm rm</code> destroyed under the one option that promises nothing happens.
                The power verbs, maintenance and cross-vCenter migration ask before they act,
                with the sentence the pane shows, and a verb the protected registry names is
                refused before its plan and before its prompt. The red confirm on the right is
                the same question the command line now asks.""",
                tui="every_pane_has_a_picture[detail.ConfirmActionScreen]",
                cli="ds-rm-plan",
                command="zcli-vsphere --dry-run datastore rm NFS-02",
            ),
            Case(
                slug="rel-0322-roles",
                title="One colour per kind of value",
                prose="""An environment, a moref, a VLAN, an age, an available update: each has
                a role in <code>theme.py</code>, and the places that drew them had kept picking
                hues — the update arrow was green in four places and cyan in a fifth, a
                disconnected NIC was red, orange or grey by command. Every identifier on an
                <code>info</code> page is in the identity colour the TUI&#x27;s identity line
                already used, and a change to a role reaches the forty places that spelled it
                by hand.""",
                tui="detail_screen_vm",
                cli="vm-info",
                command="zcli-vsphere vm info zbox-35 -s 'identity, utilisation, vmware-tools'",
            ),
            Case(
                slug="rel-0322-top",
                title="The guest's processes, heaviest first",
                prose="""The CPU and memory shares come from the guest&#x27;s own
                <code>ps</code> through the same Tools channel and wear the usage gradient the
                bars wear. <kbd>P</kbd> and <kbd>M</kbd> order the pane, <code>--sort</code>
                the command line, and the title says which. The command line is off the row —
                it pushed every column about and was cut anyway — and <kbd>⏎</kbd> opens the
                process whole, with <kbd>K</kbd> to end it from there behind the red confirm.""",
                tui="every_pane_has_a_picture[guest.GuestProcessScreen]",
                cli="guest-ps",
                command="zcli-vsphere vm guest ps zbox-35 --filter systemd",
            ),
            Case(
                slug="rel-0322-widths",
                title="Measured, never cut",
                prose="""Every TUI list column is as wide as its longest value, so a
                distributed portgroup&#x27;s full name, a switch&#x27;s and a guest with its
                version keep their tails; a table scrolls sideways, which is what the design
                asks for. Panes that cannot scroll end a long value in <code>…</code> rather
                than cutting it at a number somebody picked, and the identity line under every
                screen pads to its moref. On the command line the policy list measures its name
                column and the file listing caps the policy column against the terminal.""",
                tui="network_list",
                cli="net-list",
                command="zcli-vsphere network list",
            ),
        ),
    ),
    Release(
        version="0.3.21",
        date="2026-10-02",
        headline="The release that reaches inside a guest over VMware Tools. `vm guest ps`, "
                 "`kill`, `run` and a `vm guest files` group — and `t`, `!` and `f` on a VM's "
                 "actions pane — list what a guest is running, run a command and bring its "
                 "output and exit code back, and browse, fetch, send, make and remove its "
                 "files, with no network to the VM needed. Guest logins are remembered per VM "
                 "and sealed under the config passphrase. Every write is refused on a "
                 "protected VM before it is asked, a transfer can be aborted, and the pane "
                 "says that Tools is slow before you move something large. Also fixed: the "
                 "connection manager could not switch environments with a passphrase set — a "
                 "0.3.20 regression — and `config show` now says whether the store is sealed.",
        highlights=(
            Case(
                slug="rel-0321-files",
                title="The guest's files, from the terminal",
                prose="""<kbd>f</kbd> on a VM browses its filesystem: directories first,
                <kbd>⏎</kbd> into one and onto a file to fetch it, <kbd>←</kbd> back up,
                <kbd>u</kbd> to send one, <kbd>m</kbd> for a directory, <kbd>D</kbd> behind the
                red confirm. The command line has the same six verbs with the same refusals —
                never a root, never a directory with anything in it — because the check is in
                the library both surfaces call. This is the pane the project declined to draw
                for a year as a fourth kind of pane; drawn as a modal with a path in its title,
                it is the same shape as every other.""",
                tui="every_pane_has_a_picture[guest.GuestFilesScreen]",
                cli="guest-files",
                command="zcli-vsphere vm guest files list zbox-35 /var/log",
            ),
            Case(
                slug="rel-0321-run",
                title="Ask the guest directly",
                prose="""Tools starts a program and returns a pid; it has no stdout. So
                <kbd>!</kbd> and <code>vm guest run</code> run the line through the guest&#x27;s
                shell with its output into a temporary file in the guest, wait for the process
                to end, and bring the file back. What the guest printed is printed here, as it
                was, and the exit code is the guest&#x27;s own — the one command in this tool
                whose code is not its own, the way <code>host esxcli</code> is the one whose
                output is not.""",
                tui="every_pane_has_a_picture[guest.GuestRunScreen]",
                cli="guest-run",
                command="zcli-vsphere vm guest run zbox-35 'uname -srm' -y",
            ),
            Case(
                slug="rel-0321-ps",
                title="What is it running?",
                prose="""<kbd>t</kbd> on a VM, or <code>vm guest ps</code>: <code>top</code>
                over Tools — pid, user, the CPU and memory shares in the usage gradient, when it
                started, the name — heaviest first, <kbd>P</kbd> and <kbd>M</kbd> to order by
                processor or memory. The figures come from the guest's own <code>ps</code>
                through the same channel. <kbd>⏎</kbd> opens a process whole, command line and
                all; the pane opens on its filter because a guest has a hundred of these, and
                <kbd>K</kbd> ends the one under the cursor behind the red confirm — the same
                sentence the CLI prints before <code>vm guest kill</code>. A protected VM is
                listed and not acted on.""",
                tui="every_pane_has_a_picture[guest.GuestProcessScreen]",
                cli="guest-ps",
                command="zcli-vsphere vm guest ps zbox-35 --filter systemd",
            ),
        ),
    ),
    Release(
        version="0.3.20",
        date="2026-10-02",
        headline="The release that let you lock the credential store behind a passphrase of "
                 "your own. `config passphrase set` seals every stored vCenter password with a "
                 "scrypt-derived key that is never written down — asked for only when you "
                 "connect, and supplied by `ZCLI_VSPHERE_PASSPHRASE` for CI — and it is opt-in "
                 "and reversible. Alongside it: a vCenter URL pasted into the host field is "
                 "trimmed to the bare FQDN with its port moved into Port, and renaming an "
                 "environment in the TUI no longer leaves a duplicate behind.",
        highlights=(
            Case(
                slug="rel-0320-passphrase",
                title="Lock the credential store behind a passphrase",
                prose="""The environments you register — each a vCenter with a stored password —
                are encrypted at rest, but the key sits beside them. <code>config passphrase
                set</code> seals the passwords with a key derived from a passphrase of your own
                and never written down, so a copy of the config cannot be read without it. It is
                opt-in, asked for only when you connect, and <code>ZCLI_VSPHERE_PASSPHRASE</code>
                supplies it unattended. The list still shows names, hosts and users — never a
                password — on either surface.""",
                cli="env-list",
                tui="env_manager",
                command="zcli-vsphere env list",
            ),
            Case(
                slug="rel-0320-host",
                title="A pasted URL becomes a clean host",
                prose="""Paste <code>https://vcsa.lab:8443/ui</code> into the host field — in
                <code>env add</code> or this form — and it is stored as the bare
                <code>vcsa.lab</code>, with the scheme, path and slash dropped and the port moved
                into Port. The field took the string verbatim before, so a pasted URL quietly
                broke the connection test.""",
                tui="env_add_form",
            ),
        ),
    ),
    Release(
        version="0.3.19",
        date="2026-09-22",
        headline="The release that made vSphere HA something you read and reset from the command "
                 "line. `cluster vsphere-ha info` lays the whole HA picture out in one page — the "
                 "switch, the policy, the heartbeat datastores HA actually chose, the advanced "
                 "`das.*` options, and each host's elected role — and `reset` disables and "
                 "re-enables it without changing a single setting, drawing the exact `cluster "
                 "list --tree` table live as the hosts drop their agents and re-elect a master. "
                 "Disabling and resetting confirm, and a protected cluster refuses them.",
        highlights=(
            Case(
                slug="rel-0319-ha-info",
                title="The whole HA picture, in one read",
                prose="""<code>cluster vsphere-ha info</code> reads what the vSphere Client
                spreads across several tabs: whether HA is on, its admission-control and
                monitoring policy, the <strong>heartbeat datastores</strong> HA actually chose —
                the runtime selection, because a default cluster picks a couple automatically and
                the manual list is empty — the advanced <code>das.*</code> options an admin set by
                hand, and each host's elected role. On a vSAN cluster it warns when HA is off,
                because vSAN leans on HA to restart a failed host's VMs.""",
                cli="vsphere-ha-info",
                command="zcli-vsphere cluster vsphere-ha info mgmt-domain-cl01",
            ),
            Case(
                slug="rel-0319-ha-reset",
                title="Reset it live, without changing a setting",
                prose="""<code>cluster vsphere-ha reset</code> disables HA and re-enables it,
                waiting at each step for the reconfigure task <em>and</em> for the hosts to finish
                electing a master, and draws the one live view the CLI has — this exact
                <code>cluster list --tree</code> table, redrawing in place as the cluster's HA cell
                spins <code>disabling</code> then <code>enabling</code> and each host spins
                <code>electing</code> then settles to its role. Only the switch is touched; every
                other HA parameter is left as it was. It confirms, takes <code>-y</code>, rehearses
                with <code>--dry-run</code>, and a cluster on the <code>protected</code> list
                refuses it.""",
                cli="cluster-tree",
            ),
        ),
    ),
    Release(
        version="0.3.18",
        date="2026-09-22",
        headline="The release that lets you name what must not be touched. `protected add` "
                 "declares any object — a VM, a host, a datastore, a portgroup — off-limits, "
                 "and the guard refuses every impacting verb against it *before* it draws a "
                 "plan or asks for a name, wearing one loud shield across both surfaces. The "
                 "website grew a **Gallery** of every capture at full size and **Live "
                 "Screencasts** that play a real session rather than picturing it; and three "
                 "readability fixes land — disks that read the same on every datastore, an ISO "
                 "that warns of pinning only when it truly pins, and a storage-policy name "
                 "shown in full when the row has the room.",
        highlights=(
            Case(
                slug="rel-0318-protect",
                title="Declare an object off-limits",
                prose="""<code>protected add &lt;ref&gt;</code> puts any object on a list the
                tool keeps and refuses to touch — a jump host, the datastore a cluster leans
                on, the management portgroup. Adding confirms what is now off-limits and what
                it costs in one bordered <strong>PROTECTED</strong> panel. Protection is a
                moref held under the vCenter it belongs to, so it survives a rename and never
                leaks across environments; <code>--all-envs</code> protects the same name in
                each vCenter that has it, one honest entry apiece.""",
                cli="protected-add",
            ),
            Case(
                slug="rel-0318-refuse",
                title="The guard refuses before it asks",
                prose="""<code>vm rm</code> against a protected object never draws a plan and
                never asks you to type its name — the refusal fires first, on
                <code>stderr</code> with exit <code>2</code>, in the same shield panel. No
                <code>-y</code> gets past it; the way through is the deliberate
                <code>protected rm</code>. In the TUI the page leads its flags with an inverted
                <strong>PROTECTED</strong> chip, so the guard is visible before you reach for
                the verb, not at it.""",
                cli="protected-refused",
                tui="detail_screen_protected_vm",
                command="zcli-vsphere vm rm sddcmgr",
            ),
            Case(
                slug="rel-0318-actions",
                title="Every guarded verb, greyed where you act",
                prose="""In the actions pane the verbs the guard would refuse are greyed with
                <code>protected</code> beside them — for every object type, exactly as a power
                state greys a verb — so the two-keystroke path to anything irreversible meets
                the guard too. One library check drives the panel, the chip and the greyed
                verbs, so the CLI and the TUI cannot disagree about what is protected.""",
                tui="actions_pane_on_a_protected_vm",
            ),
        ),
    ),
    Release(
        version="0.3.17",
        date="2026-09-15",
        headline="The release that made the environment answer for itself. `env report` lays "
                 "a whole vCenter out as one page — the counts, what needs attention and "
                 "*why*, and the capacity roll-up — and a first-class `vsan` group reads the "
                 "cluster's own storage, health, capacity and disks from its management "
                 "endpoint. `policy storage` makes and manages SPBM policies, guarded so "
                 "vCenter's own are never written and one in use is never deleted. And every "
                 "`--json` key now tracks its vSphere API property and carries its unit.",
        highlights=(
            Case(
                slug="rel-0317-env-report",
                title="A whole environment, on one page",
                prose="""<code>env report</code> makes one read-only pass over an
                environment — or several, with <code>-e a,b</code> or
                <code>--all-envs</code> — and lays out what the per-object commands read as a
                single page. The counts, then a <strong>NEEDS ATTENTION</strong> list where
                every line carries <em>why</em> — a triggered alarm, a host not connected, a
                non-green vSAN check, a datastore past 85%, a snapshot older than a week, a
                failed task — then a capacity roll-up for compute, storage grouped by kind,
                and the busiest networks. <code>--json</code> returns the whole thing as a
                document, for a dashboard or a cron.""",
                cli="env-report",
                command="zcli-vsphere env report",
            ),
            Case(
                slug="rel-0317-vsan",
                title="The cluster's own storage, read first-class",
                prose="""The <code>vsan</code> group reads vSAN from its management endpoint
                rather than inferring it from the datastore. <code>vsan capacity</code>
                breaks the usage down by object type and names what dedup and compression
                save against the physical figure; <code>vsan disks</code> draws the disk
                groups or ESA storage pools as a tree, each disk with its operational status;
                and <code>vsan health</code> names the failing checks under a not-green group,
                each with vCenter's own reason rather than only a colour. The cluster page and
                <code>cluster info</code> share the one summary, so the two surfaces cannot
                disagree.""",
                tui="detail_screen_cluster_vsan_esa",
                cli="vsan-capacity",
                command="zcli-vsphere vsan capacity",
            ),
            Case(
                slug="rel-0317-ftt0",
                title="An FTT=0 policy for a zPod, made and inspected",
                prose="""The tool read a datastore file's policy in a column; it can now
                make the policies themselves. <code>policy storage create zpod-ftt0 --vsan-ftt 0</code>
                is the FTT=0 policy a one-host vSAN wants, with <code>--rule KEY=VALUE</code>
                reaching any other vSAN capability, each validated and typed against what
                vCenter declares. <code>policy storage get</code> names its rules and — the field
                that decides whether it is safe to touch — everything that references it. A
                system-created policy is read but never written, and one in use is never
                deleted.""",
                cli="policy-ftt0",
                command="zcli-vsphere policy storage get zpod-ftt0",
            ),
            Case(
                slug="rel-0317-detail",
                title="A detail sidebar that fits, and names its chords",
                prose="""The detail sidebar is a fifth of the terminal now, between a
                sensible floor and ceiling, and the usage bar it draws measures itself against
                the pane rather than inheriting whatever view rendered last — which had left
                it huge and out of proportion after switching views and back. Its actions name
                the whole chord — <code>x-u</code>, <code>x-i</code> — with the <code>x</code>
                prefix in yellow, in the preview and the pane's own title. And the Tasks pane
                holds still under a storm: a host entering maintenance with many VMs no longer
                flickers it or jumps the scrollbar.""",
                tui="detail_screen_vm",
            ),
        ),
    ),
    Release(
        version="0.3.16",
        date="2026-09-04",
        headline="An export pulls every disk at once and draws a bar for each — a "
                 "keepalive on its own thread so a long one keeps its lease, a clean stop "
                 "on Ctrl+C — with a matching import and import-spec, vCenter's three "
                 "advanced checkboxes as flags, and host settings that set and filter "
                 "several keys in one command.",
        highlights=(
            Case(
                slug="rel-0316-export",
                title="Every disk at once, and a bar for each",
                prose="""<code>vm export</code> now overlaps the disks of a multi-disk VM —
                <code>--max-concurrent</code> (default 4), the way the vSphere Client does,
                which wins where a per-connection cap makes one stream slower than several.
                A compact line states the run — the form, the parallelism, whether mounted
                media travels, which of vCenter's three advanced options are on — then a bar
                per disk in the lease's order: a finished one solid green, one streaming
                with a size the host will not declare pulsing in blue, one queued reading
                <em>in queue</em>. A keepalive on its own thread ticks whatever the transfer
                is doing, so a long export no longer loses its lease; Ctrl+C aborts the
                lease, removes every file the run wrote, and exits clean.""",
                cli="vm-export",
                command="zcli-vsphere vm export vcsa-export-test -o vcsa.ova "
                        "--max-concurrent 8",
            ),
            Case(
                slug="rel-0316-options",
                title="vCenter's checkboxes, and a plan that says what travels",
                prose="""The three checkboxes the vSphere Client offers are flags now, all
                off by default as they are there: <code>--include-bios-uuid</code>,
                <code>--include-mac</code> and <code>--include-extra-config</code> — without
                them an OVA is a clean machine to copy, where copies sharing a BIOS UUID or
                a MAC are the classic way two of them fight. <code>--dry-run</code> reads the
                VM and prints exactly what the OVA would carry before a byte moves, and
                <code>vm import</code> / <code>vm import-spec</code> are the counterpart —
                a path or a URL back to a VM, with the same JSON placement skeleton govc's
                <code>import.spec</code> prints, edited and fed back with
                <code>--spec</code>.""",
                cli="vm-export-no-images",
                command="zcli-vsphere vm export zbox-13.8 -o zbox-13.8.ova "
                        "--no-images --dry-run",
            ),
            Case(
                slug="rel-0316-settings",
                title="Several settings, several filters, one command",
                prose="""Reading back what you changed is one run now:
                <code>host settings list --filter</code> takes several comma-separated terms
                and <code>--changed</code> keeps the ones off their default, so a two-key
                audit across a cluster is a single command rather than two. The write side
                matches — <code>host settings set --set KEY=VALUE</code>, repeated, applies
                several advanced settings across a host or a whole cluster in one form
                (<code>--set Mem.ShareForceSalting=2 --set Mem.AllocGuestLargePage=1</code>),
                each still typed and range-checked per key, each written and read back on its
                own so a refusal names which one, the confirmation listing every change with
                the value that puts it back.""",
                cli="host-settings-mem-after",
                command="zcli-vsphere host settings list esxi11.zcli-qa.zpod.io "
                        "--filter Mem. --changed",
            ),
        ),
    ),
    Release(
        version="0.3.15",
        date="2026-08-31",
        headline="Protection you can see before it refuses — the chip on the page, the "
                 "greyed pane, the refusal before the prompt — a Photon guest is protected "
                 "by default, the explorer's networks lens stops hiding portgroups, and "
                 "the CLI's vmrc link finally logs you in.",
        highlights=(
            Case(
                slug="rel-0315-chip",
                title="A protected VM says so, on both surfaces",
                prose="""The guard was invisible until it refused: nothing on a VM's page
                said it was a management appliance, and the first sign was the refusal
                after the verb was picked. The page now leads its flags with
                <code>PROTECTED</code> and the product it was recognised from — on the
                TUI's detail page and in <code>vm info</code> alike, drawn by the one
                renderer they share, from properties the listing already collected.""",
                tui="detail_screen_protected_vm",
                cli="protected-info",
                keys="enter on sddcmgr",
                command="zcli-vsphere vm info sddcmgr -s identity",
            ),
            Case(
                slug="rel-0315-refusal",
                title="The refusal comes before the ceremony",
                prose="""On the pane, the guarded verbs — the power verbs, destroy, the
                snapshot writes, and now <code>grow disk</code> and the NIC edits — are
                greyed with <code>protected</code> beside them and run nothing: not on
                Enter, not on their accelerator. On the command line the same guard fires
                before anything is asked: <code>vm rm</code> on a protected appliance is
                refused outright, not after you have read the plan and typed a name into
                a confirmation the guard was always going to refuse.""",
                tui="actions_pane_on_a_protected_vm",
                cli="protected-refused",
                keys="x",
                command="zcli-vsphere vm rm sddcmgr",
            ),
            Case(
                slug="rel-0315-photon",
                title="A Photon guest is protected by default",
                prose="""The VCF services runtime VMs are critical to VCF and carry no OVF
                stamp — and Photon is Broadcom's appliance OS, not something anybody
                deploys as a workload. So a Photon guest OS is now a protecting signal on
                its own, beside the session's own vCenter and the OVF product stamp: the
                audit on this lab finds ten protected VMs of twenty-one, four of them
                caught by the guest OS alone.""",
                cli="protected-photon",
                command="zcli-vsphere vm protected",
            ),
            Case(
                slug="rel-0315-lens",
                title="The networks lens draws a portgroup under every host",
                prose="""<code>ls --tree</code> and the network view already drew a
                standard portgroup under every host that runs it; the explorer's N lens
                still placed it by vCenter's single back-reference — under the first
                host's copy of the switch, whichever host that happened to be. The lens
                now places portgroups through the same matcher the other trees share, so
                the four surfaces finally agree about where a portgroup is.""",
                tui="explorer_networks_every_host_carries_its_portgroup",
                cli="net-tree",
                keys="1 N",
                command="zcli-vsphere network list --tree",
            ),
        ),
    ),
    Release(
        version="0.3.14",
        date="2026-08-30",
        headline="A snapshot can be reverted now — guarded harder than the two verbs that "
                 "came before it — the tool names every appliance it refuses to touch, and "
                 "each tree draws a portgroup under every host it is on, not just the first.",
        highlights=(
            Case(
                slug="rel-0314-revert",
                title="Reverting a snapshot, guarded the hardest of the three",
                prose="""Taking a snapshot is cheap, deleting one is a merge, and reverting
                one throws away everything since — so the three verbs are not guarded the
                same. <code>vm snapshot revert</code> reads the tree, tells you the state
                it will leave the VM in, and asks for the snapshot's name typed back before
                it moves; the id beside each node is a moref you can paste rather than a
                name you might mistype. <code>vm snapshot tree</code> reads that tree once
                and prints it three ways — plain, <code>--json</code>, and here — with the
                current node marked and every id in view.""",
                cli="snapshot-tree",
                command="zcli-vsphere -e zcli-qa vm snapshot tree",
            ),
            Case(
                slug="rel-0314-protected",
                title="What the tool will not touch, listed rather than discovered",
                prose="""The vCenter you are pointed at, and the appliances that run the
                platform, are refused by name before any verb that would change them — not
                by a blocklist you maintain, but by the product stamp on the appliance's
                own OVF. <code>vm protected</code> turns that guard into an audit: it walks
                the inventory and lists every VM the tool would refuse to power off, delete,
                or revert, and why. It is a field in <code>--json</code>, so "everything the
                guard covers" is one query rather than a discovery you make the hard way.""",
                cli="protected",
                command="zcli-vsphere -e zcli-qa vm protected",
            ),
            Case(
                slug="rel-0314-networks",
                title="A portgroup under every host it is on",
                prose="""A portgroup that spans a cluster used to appear under the first
                host that carried it and nowhere else — the CLI tree and the network lens
                disagreed with what vCenter showed. Both now draw the portgroup under every
                host it is present on, matched by reference for a vDS and by name-and-host
                for a standard switch, so an isolated lab network shows up under all the
                ESXi hosts that actually have it. The two surfaces render the same
                grouping.""",
                cli="net-tree",
                tui="the_network_view_groups_portgroups_under_their_switch",
                command="zcli-vsphere network list --tree",
            ),
        ),
    ),
    Release(
        version="0.3.13",
        date="2026-08-29",
        headline="The storage policy behind every file on a vSAN datastore, joined onto the "
                 "listing and named per disk on a VM's page — and a maximum that counts a "
                 "disk with no redundancy once, not at the home policy's mirror.",
        highlights=(
            Case(
                slug="rel-0313-files",
                title="The policy behind each file, and each disk",
                prose="""On vSAN the policy is the point of a folder: two disks of one VM can
                be mirrored and left with no redundancy, and a file browser shows them
                identically. <code>datastore files list</code> joins the SPBM policy on as
                the last column — one read of the datastore, one call to SPBM — and a VM's
                detail page names each disk's policy in a column of its own. It is a field in
                <code>--json</code>, so "every disk on a policy it should not be" is a
                <code>jq</code> filter rather than a per-disk walk of the client.<br><br>
                Best-effort throughout: a vCenter without SPBM, or an account without the
                privilege, leaves the column off rather than failing a listing.""",
                cli="ds-files-policies",
                command="zcli-vsphere datastore files list mgmt-domain-cl01-ds-vsan01:zbox-policy-demo",
                note="Joined by VM and disk through SPBM, the service that owns the policy — "
                     "not guessed from the datastore default, which a disk may have moved off.",
            ),
            Case(
                slug="rel-0313-maximum",
                title="A maximum that does not charge FTT=0 for a mirror",
                prose="""The same VM's storage maximum used to apply the home policy's replica
                factor to the whole VM — so a disk on <code>FTT=0</code>, which keeps one
                copy, was charged for a second it does not have. It is summed per disk now,
                from each disk's own policy: <code>8&nbsp;GB × 2 + 8&nbsp;GB × 1 =
                24&nbsp;GB</code>, read as <code>mixed policies</code>, where charging both at
                the mirror projected 32&nbsp;GB.<br><br>The measured figures were always right
                — vCenter reports real per-object consumption — it was the projection that
                over-counted the disk with no redundancy.""",
                cli="vm-storage-policies",
                command="zcli-vsphere vm info zbox-policy-demo -s storage",
                note="The disk list and the maximum read the policies from one SPBM call, "
                     "cached per VM for the page.",
            ),
        ),
    ),
    Release(
        version="0.3.12",
        date="2026-08-29",
        headline="A host's esxcli, run over the SOAP API without an ssh session — one host "
                 "or a whole cluster, the layout and the errors the host's own shell would "
                 "give, and the namespaces listed when you stop short of a command.",
        highlights=(
            Case(
                slug="rel-0312-esxcli",
                title="esxcli, over the API, across a cluster",
                prose="""The reflex when a host misbehaves is to enable the ESXi Shell and
                ssh in — which is to make the host less safe in order to look at it, and to
                look at one host at a time. <code>host esxcli</code> runs the same command
                over the connection the tool already holds: the line after <code>--</code>
                is esxcli unchanged, and a <code>get</code> against a <strong>cluster</strong>
                runs it on every host and prints a block each.<br><br>The value you came for
                is one line in a page of rows that agree — here, the one host of three whose
                clock points at the same NTP server as its neighbours and is not synchronised
                to it. A change fans out to nothing: any verb but <code>get</code> and
                <code>list</code> names exactly one host and is confirmed first.""",
                cli="esxcli-ntp",
                command="zcli-vsphere host esxcli mgmt-domain-cl01 -- system ntp get",
                note="The reads went over the API with the shell and ssh left off — no "
                     "exception to file, and nothing enabled that has to be turned off after.",
            ),
            Case(
                slug="rel-0312-browse",
                title="It lists what is there when you stop short",
                prose="""Nobody types <code>esxcli storage core device list</code> from
                memory the first time, and a host shell that only answers commands you
                already know is unusable. Stop at a namespace and it lists what is under it —
                the child namespaces and the commands — read from the host&#x27;s own command
                tree, the way the shell&#x27;s esxcli does.<br><br>Output then follows what
                fits: a narrow <code>list</code> stays a table, a wide record is a block per
                row led by its id, and a failure shows the reason the host gave —
                <code>No BMC Device found</code> — rather than the unlocalised key vCenter
                wraps it in.""",
                cli="esxcli-browse",
                command="zcli-vsphere host esxcli esxi11.zcli-qa.zpod.io -- network",
                note="A mistyped verb is walked back to the deepest namespace that exists and "
                     "shows the commands beside it, rather than an error with nothing in it.",
            ),
        ),
    ),
    Release(
        version="0.3.11",
        date="2026-08-29",
        headline="The same answers in a third of the round trips, a keyboard page that "
                 "cannot fall behind the app, and every guardrail naming the test that "
                 "holds it.",
        highlights=(
            Case(
                slug="rel-0311-roundtrips",
                title="The same answers, a third of the questions",
                prose="""Every batched read paid a three-round-trip tax — create a view,
                retrieve, destroy it — and <code>find</code> spent 69 of its 73 round trips
                on exactly that. Views now live as long as the login does, the
                whole-inventory walks prime through one multi-type call instead of one per
                type, and the <code>info</code> pages seed the same read-once wrapper the
                TUI pane always had — <code>vm info</code> really was fetching
                <code>config</code> eight times for one render.<br><br>Measured against the
                lab, before and after: <code>find</code> <strong>73 → 27</strong> round
                trips and 1314 → 610 ms on the wire, <code>related</code> and
                <code>ls</code> the same, <code>vm info</code> <strong>38 → 16</strong>,
                every listing roughly halved — with the payloads, the pictures and the
                recorded budgets byte-identical at every step.""",
                cli="find-ip",
                tui="palette_finds_an_ip_address",
                keys="Ctrl+K",
                command="zcli-vsphere find 10.60.59.35",
                note="What keeps it this way: every test run now compares each command's "
                     "recorded question count with the last release, beside the screenshot "
                     "and payload drift — and a command that quietly starts asking more "
                     "fails the build unless the rise is declared with a reason.",
            ),
            Case(
                slug="rel-0311-keys",
                title="Every key, derived from the code",
                prose="""A hand-written shortcuts reference existed once, opened with
                &quot;checked against the code&quot;, and did not mention the
                <code>Q</code> that quits the app. The rules now live in
                <code>design/keys.md</code> — the four kinds of key, and the context
                exceptions each with its reason — and the bindings themselves are walked
                out of the classes that own them, printed on this site&#x27;s new
                <a href="keys.html">keyboard page</a> at build time. A parity test fails
                the moment the page stops matching what the app binds, which is the claim
                the old document could only make in its opening line.""",
                tui="help_overlay",
                keys="?",
            ),
        ),
    ),
    Release(
        version="0.3.10",
        date="2026-08-28",
        headline="Cutting a release changes four files on this website instead of ninety — "
                 "the version and the navigation rail are chrome, and chrome belongs in the "
                 "assets every page already loads.",
        highlights=(
            Case(
                slug="rel-0310-chrome",
                title="A diff that touches everything hides the change actually made",
                prose="""Reported three times. The version was written into every page&#x27;s
                masthead and the navigation rail into every page&#x27;s markup, so cutting a
                release rewrote all ninety files by a line or two each — and the one change
                that mattered was somewhere in the middle of that.<br><br>Both are
                <em>chrome</em>: identical on every page, and nothing to do with what the
                page says. The version now lives in <code>assets/site.css</code>, as the test
                counts beside it already did, and the rail in <code>assets/nav.js</code>,
                with the browser marking the active entry from <code>&lt;body
                data-page&gt;</code>. Measured rather than claimed — bump the version, add a
                changelog section, rebuild, compare hashes: four files, plus
                <code>nav.js</code> when a page is added.""",
                cli="template-list",
                tui="template_catalog_pair",
                keys="Ctrl+T",
                command="zcli-vsphere template list",
                note="Two guards keep it that way: one fails if a page writes the version "
                     "into its markup, one if a page writes the rail into its markup. The "
                     "single-file bundle still carries both inline — a published artifact "
                     "cannot ask for a second file.",
            ),
        ),
    ),
    Release(
        version="0.3.9",
        date="2026-08-28",
        headline="Snapshots can be taken and removed, and the guard on removing one is "
                 "knowing which one you meant — plus every command that changes an estate "
                 "is now run against one.",
        highlights=(
            Case(
                slug="rel-039-snapshots",
                title="Two verbs added, and one still deliberately absent",
                prose="""This namespace read snapshots and would not touch them. The line
                has moved rather than disappeared, and where it sits is the design: a
                snapshot <em>taken</em> by mistake costs disk, one <em>removed</em> by
                mistake costs the ability to go back, and one <em>reverted</em> by mistake
                costs everything written since it was taken. So <code>create</code> is an
                ordinary command, <code>rm</code> is a guarded one, and there is still no
                <code>revert</code>.<br><br>The guard is identification rather than
                ceremony. <strong>A name is not an identifier</strong>: vSphere allows two
                snapshots of one VM to share a name, including two children of the same
                parent, so a name matching more than one node is refused with every
                candidate&#x27;s id instead of resolved by taking the first. Removing one
                draws what would go, says whether children survive and whether you named the
                node the VM would revert to, and then asks for the name to be typed.""",
                cli="snapshot-tree",
                command="zcli-vsphere -e zcli-qa vm snapshot tree",
                note="`--memory` and `--quiesce` are refused rather than downgraded when "
                     "their precondition is missing: a crash-consistent copy wearing the "
                     "name `quiesced` is worse than an error.",
            ),
            Case(
                slug="rel-039-coverage",
                title="Every command that changes an estate is now run against one",
                prose="""The band of commands that had only ever been tested against a
                recording is empty. A recording cannot refuse, cannot time out and has no
                power state to change — and that band is where every fault this project has
                found was living. Covering it turned up four more: <code>vapp ip</code> sent
                the word a person types where vSphere&#x27;s enum wants
                <code>fixedPolicy</code>, so it had <em>never</em> worked; <code>vapp
                clone</code> built the wrong spec type and raised before a call left the
                machine; a vApp export still wrote <code>capacity=&quot;0&quot;</code>; and
                mounting a share a host already had was reported as a
                failure.<br><br><strong>106 of 142 commands are proven against a real
                vCenter</strong>, the 30 that remain unit-only are all reads, and the six
                nothing runs are named with their reasons.""",
                cli="vm-export-plan",
                tui="template_catalog_pair",
                keys="Ctrl+T",
                command="zcli-vsphere --dry-run vm export zbox-13.8 -o zbox-13.8.ova",
                note="The live suite's own teardown had a hole that destroyed two templates "
                     "in this lab — it skipped its ownership check whenever an object would "
                     "not give its name. No name, no destroy, and the name is now recorded "
                     "when the object is created and checked before it is removed.",
            ),
        ),
    ),
    Release(
        version="0.3.8",
        date="2026-08-28",
        headline="An export carries what the machine has and leaves out what somebody left "
                 "in the drive — and the four faults that were only findable by running the "
                 "whole loop are all fixed.",
        highlights=(
            Case(
                slug="rel-038-no-images",
                title="What an export packs, and what it leaves in the drive",
                prose="""An installer left in a CD drive is packed into the archive
                byte-for-byte and then written out beside every VM deployed from it, as
                vCenter&#x27;s own <code>_deviceImage-0.iso</code>. One template in the lab
                was carrying a 918&nbsp;MB appliance OVA that way, mounted once and copied
                ever since — 47% of every copy of it.<br><br><code>--no-images</code> leaves
                out <em>what is mounted in a removable drive, and nothing else</em>. Disks
                and NVRAM always travel: on a UEFI machine that second file is the firmware
                state, and a VM that arrives without it does not boot. And the flag empties
                the drive in the <em>descriptor</em> as well, which is the half that is not
                obvious — a drive still declared as holding an ISO sends the import looking
                for the source&#x27;s own copy of it.""",
                cli="vm-export-no-images",
                tui="template_manager",
                command="zcli-vsphere vm export zbox-13.8 -o zbox-13.8.ova --no-images",
                note="`vm export` takes a template as well as a VM now — a golden image is "
                     "usually what somebody wants an OVA of, and it answered *no object "
                     "named latest* while the template sat in the same folder.",
            ),
            Case(
                slug="rel-038-roundtrip",
                title="Four faults, each behind the one in front of it",
                prose="""Reported as one line — <em>Line 9: Invalid value &#x27;0&#x27; for
                attribute &#x27;capacity&#x27;</em> — and it took running the whole loop to
                find the rest. A vApp export still wrote that zero after the single-VM case
                was fixed, because the lease names a member&#x27;s files
                <code>/resgroup-v368/vm-370/…</code> rather than <code>/vm-370/…</code>. A
                failed export left a truncated <code>x.ova</code> wearing a finished name.
                Mounting a share a host already had, under its own name, was reported as a
                failure. <br><br>The tests that found them are the story: the live tier now
                runs export → catalogue → sync → deploy as four commands, and a new suite
                covers what the transfer does when it goes <em>wrong</em> — the class a
                recorded estate cannot express, because it never returns a fault and never
                times out.""",
                cli="vm-export-plan",
                tui="template_catalog_pair",
                keys="Ctrl+T",
                command="zcli-vsphere --dry-run vm export zbox-13.8 -o zbox-13.8.ova",
                note="Coverage moved with it: `vapp export` and `vm net set` are proven "
                     "against a real vCenter for the first time, and both found a bug on "
                     "their first run.",
            ),
        ),
    ),
    Release(
        version="0.3.7",
        date="2026-08-28",
        headline="An OVA this tool exports can be imported again — four faults in one loop, "
                 "each hiding behind the one in front — and the `config` namespace answers "
                 "instead of printing what it holds.",
        highlights=(
            Case(
                slug="rel-037-roundtrip",
                title="Export, catalogue, sync, deploy — the loop, not the four commands",
                prose="""Reported as one line: <em>Line 9: Invalid value &#x27;0&#x27; for
                attribute &#x27;capacity&#x27; on element &#x27;Disk&#x27;</em>, syncing back
                an OVA this tool had just written. Every OVA it had ever written carried that
                zero — <code>CreateDescriptor</code> writes the caller&#x27;s file list
                verbatim, and the exporter passed <code>capacity=0</code> for every
                disk.<br><br>Behind it were three more, each invisible until the one in front
                was fixed: a <strong>CD-ROM holding an ISO</strong> exported as a drive
                pointing at nothing, so the import went looking for the source&#x27;s
                <code>_deviceImage-0.iso</code>; <code>template add NAME --url thing.ova</code>
                — the line the export prints — catalogued as a <strong>web address</strong>,
                so the sync handed a path to an HTTP client; and an upload whose
                <strong>HTTP verb overwrote the transfer method</strong>, streaming what it
                said it had cached and POSTing a file the host only takes by PUT.""",
                cli="",
                tui="template_manager",
                command="zcli-vsphere template sync zbox-13.6 --datastore NFS-04",
                note="The live tier now runs the whole loop as four commands against a real "
                     "vCenter — a VM with a thin disk and an ISO in the drive, exported, "
                     "catalogued by relative path from another directory, synced and "
                     "deployed. None of the four faults was visible to the tests as they "
                     "stood: they exported a VM with no devices and imported over HTTP.",
            ),
            Case(
                slug="rel-037-config",
                title="`config` says what each setting is for, and which you have changed",
                prose="""<code>config settings</code> printed a name, a value and a sentence
                — and printed <code>tree-expanded</code> <strong>nine times</strong>, because
                it walked the pane&#x27;s controls rather than the settings. One row per
                setting now, grouped under the headings <kbd>F10</kbd> uses, with the default
                shown beside anything you have changed and what the setting will
                <em>take</em>, which is the half you need before typing
                <code>config set</code>.<br><br><code>config settings &lt;name&gt;</code>
                reads one in full. <code>config set</code> takes words and lists —
                <code>theme</code> and <code>log-level</code> were unsettable from the command
                line at all — and refuses a value outside the range <em>with</em> the range
                rather than clamping it quietly. <code>config path</code> marks which paths
                exist, how large each has grown and what lives there, and lists the log file
                at last. <code>config show</code> is a summary on a terminal and the same
                redacted JSON when it is piped.""",
                cli="config-settings",
                tui="settings_screen",
                command="zcli-vsphere config settings",
                note="The rule the last one follows is now written down: a command whose "
                     "whole answer is a payload still reads its audience — a summary for a "
                     "person, the payload unchanged for `jq`, and the pipe is the test.",
            ),
        ),
    ),
    Release(
        version="0.3.6",
        date="2026-08-27",
        headline="Every namespace's help shows you a line to type, with the guardrail on "
                 "the ones that change something — and a listing stops cutting values the "
                 "terminal had room for.",
        highlights=(
            Case(
                slug="rel-036-examples",
                title="`-h` shows you a line to type",
                prose="""<code>zcli-vsphere host -h</code> said <code>Hosts.</code> and then
                listed nine commands — a table of contents, written for people who already
                know the answer. Every top-level namespace ends with examples now: a
                <code>#</code> comment saying what the example answers, then the line to
                type, the comment drawn a shade back from the command so the two read as the
                different things they are.<br><br><strong>A namespace that can change
                something ends with the line that protects you from it</strong> — the
                <code>--dry-run</code>, the confirmation, <code>--keep-vms</code> — because
                the place to learn that a command asks first is before running it. Fifty-one
                examples across fourteen namespaces, and the sweep that runs every command
                line this documentation prints runs them too: a renamed flag is a failing
                test rather than a help text that lies.""",
                cli="",
                tui="detail_screen_host_maintenance",
                command="zcli-vsphere host -h",
                note="It caught two of its author&#x27;s own examples on the first run — a "
                     "field that does not exist, and a command called something else.",
            ),
            Case(
                slug="rel-036-width",
                title="The terminal is the only thing allowed to cut a value",
                prose="""Reported against <code>host settings list --changed</code>: a
                scratch location came out as
                <code>/vmfs/volumes/6a04fffe-e1a57e61-d…</code> on a terminal with eighty
                cells to spare. There was a constant in the command doing the cutting, and
                a path somebody is about to paste is the one thing a listing must not
                shorten.<br><br>The value column takes a <em>ceiling computed from what the
                other columns leave</em> — a number from the terminal and the data rather
                than one written in the code. On a wide terminal nothing is cut at all, and
                when something must give it is the value rather than the key, which is the
                row&#x27;s identity.""",
                cli="host-settings-changed",
                tui="detail_screen_host_maintenance",
                command="zcli-vsphere host settings list esxi11.zcli-qa.zpod.io --changed",
                note="Sizing every column by hand and sizing none of them were both tried "
                     "first; the notes on why each failed are in the commit.",
            ),
        ),
    ),
    Release(
        version="0.3.5",
        date="2026-08-27",
        headline="A host's advanced settings can be read and written, a cluster draws the "
                 "hosts in it with the HA primary marked, and every colour in the app is "
                 "named after the thing it draws rather than the hue it happens to be.",
        highlights=(
            Case(
                slug="rel-035-settings",
                title="A host's advanced settings, against the defaults they came from",
                prose="""<code>esxcli system settings advanced list</code> without an ssh
                session. The default column is the whole point: a thousand current values
                answer nothing on their own, and beside the defaults they answer what
                somebody changed. <code>--changed</code> is then the fifteen that are not
                stock, and naming a <strong>cluster</strong> answers the other half of the
                question — whether the hosts in it agree.<br><br>Writing one types the value
                from the key&#x27;s declared type before it is sent, refuses a number
                outside the declared range with the range, and says <em>already</em> rather
                than writing a value a host holds. There is no <code>add</code> and no
                <code>rm</code>: the catalogue is fixed by the ESXi build.""",
                cli="host-settings-mem",
                tui="detail_screen_host_maintenance",
                command="zcli-vsphere host settings list esxi11.zcli-qa.zpod.io --filter Mem.Share",
                note="Amber marks the value that is not the default — the palette's own "
                     "word for amber is *a value you set*.",
            ),
            Case(
                slug="rel-035-cluster-tree",
                title="A cluster, its hosts, and the one HA elected",
                prose="""<code>cluster info</code> counts hosts without naming the master,
                <code>host list</code> does not say which cluster a host is in, and neither
                says who won the election. <code>cluster list --tree</code> is all three in
                one line each: <code>*</code> amber for the primary, <code>-</code> violet
                for the secondaries, <code>!</code> orange for a host HA cannot account for
                — the marks the cluster page has always drawn, now read by both surfaces
                from one table.<br><br>Across several vCenters it is one table with the
                environment as its first column, and a blank line before each cluster,
                because two clusters of the same name in one vCenter is a real
                arrangement.""",
                cli="cluster-tree",
                tui="detail_screen_cluster",
                command="zcli-vsphere cluster list --tree",
                note="VMS is summed from the hosts — vCenter&#x27;s cluster summary counts "
                     "hosts and nothing about what is running.",
            ),
            Case(
                slug="rel-035-colour",
                title="Every colour named after the thing it draws",
                prose="""An audit of every <code>style=</code> in the tool found the same
                value drawn two ways in fifteen places: a warning orange in the CLI and
                amber in the TUI, a moref muted in one surface and cyan in the other, an
                available update green in three files and orange in two, three alarm
                severity tables that disagreed about two of their four
                values.<br><br>Each was a call site picking a hue instead of naming a thing.
                <code>theme.py</code> now holds <em>semantic</em> roles beside the palette
                ones — <code>theme.ENV</code>, <code>theme.MOREF</code>,
                <code>theme.PROTOCOL</code>, <code>theme.FREE_SPACE</code> — derived from
                the palette, so both surfaces follow and re-tuning the whole app is one
                block in one file.""",
                cli="ds-list",
                tui="datastore_list",
                command="zcli-vsphere datastore list",
                note="Free space is a ramp now: green at the top, amber at half, orange "
                     "from a quarter down, red at the last twentieth.",
            ),
        ),
    ),
    Release(
        version="0.3.4",
        date="2026-08-26",
        headline="A file can be deleted from a datastore, a vApp takes its VMs with it, and "
                 "the log waits to be asked — one rung per -v, and a line at the end saying "
                 "what the run cost.",
        highlights=(
            Case(
                slug="rel-034-rm",
                title="A delete on a datastore, guarded rather than absent",
                prose="""0.3.3 shipped without one deliberately: a datastore holds the disks
                of running VMs and <code>DeleteDatastoreFile_Task</code> takes a path and
                asks nothing. So it arrived guarded, and the guards are the feature — never a
                datastore&#x27;s <strong>root</strong>, never one of the <strong>dotted
                directories vSphere keeps</strong> there, and never a <strong>registered
                VM&#x27;s home</strong>, which is refused <em>by the VM&#x27;s name</em>
                because that is the fact you need. Everything that would go is drawn as a
                tree with its count and size, and then a red confirmation that defaults to
                no.""",
                cli="ds-files-rm-plan",
                tui="detail_screen_datastore",
                command="zcli-vsphere --dry-run datastore files rm NFS-05:/ISOS",
                note="The dry run prints the same tree and stops — nothing was deleted.",
            ),
            Case(
                slug="rel-034-vapp",
                title="A vApp takes the VMs in it",
                prose="""<code>vapp rm</code> printed <code>⚠ DESTRUCTIVE</code>, listed every
                member as <code>relocate</code>, moved them out and removed an empty
                container. vCenter&#x27;s <code>destroyWithParent</code> is what
                <code>Destroy_Task</code> reads, and it is <em>false</em> for a VM moved into
                a vApp after the fact — which is how every vApp this tool builds is built, so
                the command and the outcome disagreed. It sets the flag on every member now,
                and <code>--keep-vms</code> is how you get the old behaviour on
                purpose.""",
                cli="vapp-info",
                tui="detail_screen_vapp",
                command="zcli-vsphere vapp info zbox-lab",
                note="The confirmation names every VM that is going, on both surfaces, in "
                     "the same words.",
            ),
            Case(
                slug="rel-034-verbose",
                title="A log that waits to be asked, and says what the run cost",
                prose="""The console started at <code>WARNING</code>, which lets
                <code>ERROR</code> through, so every failed command printed itself twice —
                the log record, then the <code>✗</code> the renderer draws. Now it is a
                ladder that starts at silence: <code>-v</code> errors, <code>-vv</code> info,
                <code>-vvv</code> debug, <code>-vvvv</code> every call and its arguments, and
                <code>-v 3</code> names a rung instead of counting to it — from anywhere on
                the line, which <code>ls -vv</code> could not manage before. A verbose run
                opens with the instant it began and closes with <code>total 1.110s · 73 round
                trips, 893ms on the wire</code>, as the last line written.""",
                tui="log_viewer",
                keys="F12",
                note="The TUI&#x27;s viewer reads the same records — and got the same fix, "
                     "since a table logged as one record was one entry fourteen lines tall.",
            ),
        ),
    ),
    Release(
        version="0.3.3",
        date="2026-08-26",
        headline="Files go onto a datastore and an ISO into a VM, folders can be removed "
                 "again, switches are objects with the portgroups under them — and the "
                 "test suite runs the commands rather than the functions behind them.",
        highlights=(
            Case(
                slug="rel-033-files",
                title="An ISO onto a datastore, and into a VM",
                prose="""<code>vm hw iso</code> could mount an ISO from a datastore and
                nothing here could put one there — a gap a coverage sweep found rather than
                a report. <code>datastore files list · mkdir · upload</code> closes it: the
                listing reads the datastore browser, so the kind of each file is what
                vCenter calls it rather than a guess from the extension, and on vSAN the
                name you know is shown beside the object UUID the path is made
                of.<br><br><strong>There is no delete, deliberately.</strong> A datastore
                holds the disks of running VMs, and the safe version of that command looks
                exactly like the one that is not.""",
                cli="ds-files-vsan",
                tui="detail_screen_datastore",
                command="zcli-vsphere datastore files list mgmt-domain-cl01-ds-vsan01",
                note="""`--tree` walks a level at a time, eight folders at once: the version
                that asked vCenter for the whole subtree took minutes on a vSAN datastore
                and printed nothing while it did.""",
            ),
            Case(
                slug="rel-033-switches",
                title="A portgroup hangs off a switch",
                prose="""Both kinds are objects now, and both are parents. A
                <strong>vDS</strong> has a version, an upgrade when vCenter offers a newer
                one, an MTU and a discovery protocol that apply everywhere; a
                <strong>vSS</strong> is one host&#x27;s own — vCenter has no managed object
                for one — so it exists once per host and carries the security and teaming
                policy <em>that host</em> applies. Two pages, not one page with half its
                rows blank, and <code>network list --tree</code> puts every portgroup under
                the switch it is on.""",
                cli="net-tree",
                tui="the_network_view_groups_portgroups_under_their_switch",
                keys="2",
                command="zcli-vsphere network list --tree",
            ),
            Case(
                slug="rel-033-folders",
                title="A folder can be removed, guarded",
                prose="""<code>vm deploy</code> and <code>template sync</code> create a
                folder when the path does not exist, and nothing could remove one — so a lab
                collects them and the only way out is the client. <code>folder rm</code> is
                guarded rather than absent: an empty folder only, and the refusal names what
                it found; never one of the four a datacenter owns; every match of a glob
                checked before anything is asked of vCenter. No <code>--force</code>, no
                <code>--recursive</code>, and a test asserts neither has appeared.""",
                cli="folder-rm-plan",
                command="zcli-vsphere --dry-run folder rm /mgmt-domain-dc01/vm/lab-staging",
                note="""vCenter&#x27;s own destroy on a folder takes everything underneath
                it, disks included, and does not ask.""",
            ),
            Case(
                slug="rel-033-tests",
                title="The tests run the commands now",
                prose="""The suite proved the library and never ran a command line. It runs
                46 of them against a real vCenter, 70 more harvested from the README and
                this website — which caught <code>find --fields name,ST,VER</code> still
                printed a week after <code>ST</code> became <code>STATUS</code> — and every
                command that offers <code>--dry-run</code>, which caught
                <code>vm export</code> accepting the flag and exporting anyway.""",
                cli="doctor",
                tui="help_overlay",
                keys="?",
                command="uv run pytest",
                note="""1,591 unit · 56 live read-only · 33 live mutating. The live half
                runs against the two labs described in `tests/lab.toml`, and everything it
                creates it removes.""",
            ),
        ),
    ),
    Release(
        version="0.3.2",
        date="2026-08-25",
        headline="A datastore can be removed from a host again — guarded rather than "
                 "refused — datastore clusters are a type the tool lists and reads, and "
                 "every view redraws itself when the vCenter changes rather than only the "
                 "tree.",
        highlights=(
            Case(
                slug="rel-032-remove",
                title="Removing an NFS datastore, guarded rather than refused",
                prose="""There was no unmount here, deliberately, and the reasons were good
                ones: a share with a running VM on it is not recoverable from this side of
                the API, the consequences land on machines nobody was looking at, and the
                operation reads identically to the safe one right up until it does not.
                <br><br>All three are answerable, so they are answered — before anything is
                asked of a host. NFS only, because a VMFS datastore is a LUN and removing it
                is a different operation. Nothing <em>registered</em> on it, which is not
                the same as nothing running: a powered-off VM and a template are as
                unrecoverable as a live one, and the check names what it found rather than
                saying no. And both surfaces confirm with the datastore and the hosts
                named.<br><br>The check runs against the <em>datastore</em> rather than the
                host, because a share mounted on four hosts and holding one VM is unsafe to
                remove from any of them — including the three the VM is not on.""",
                tui="every_pane_has_a_picture[mount.RemoveScreen]",
                cli="ds-rm-plan",
                keys="x, then d",
                command="zcli-vsphere --dry-run datastore rm NFS-02",
                note="""`--dry-run` is the only form of it a screenshot may be taken of, as
                with the mount beside it: the verb is refused by the capture tool. The plan
                is printed after the guards run, so a share with anything registered on it
                never gets one.""",
            ),
            Case(
                slug="rel-032-clusters",
                title="Datastore clusters, on both surfaces",
                prose="""The type had a descriptor, a place in the tree and a detail page in
                the TUI — and no way to list one on either surface. The Storage view puts
                them with the datastores in them: the cluster first, its own shares under
                it, the ones in no cluster last. One list rather than a seventh lens,
                because they are one question — where can this VM go, and how full is it —
                and a lens that is empty on most vCenters is a lens nobody opens.<br><br>
                <code>datastore cluster list</code> and <code>datastore cluster info</code>
                are the same question on the command line, from the same factories as every
                other type, so the filters, <code>--fields</code> and the JSON shape came
                with them. The page itself moved to the shared builder, where the parity
                test compares the two.""",
                tui="detail_screen_datastore_cluster",
                cli="ds-cluster-info",
                command="zcli-vsphere datastore cluster info sddc-ds-cluster",
                note="""It never drew its members, on either surface: it resolved the pod's
                `childEntity` refs, and a list of managed objects is recorded as its
                *length*, so against the fixture it matched none of them and drew an empty
                section that the test — which read the method's source for the word
                DATASTORES — was happy with.""",
            ),
            Case(
                slug="rel-032-cluster-page",
                title="A cluster page in the order the questions are asked",
                prose="""Capacity, utilisation, DRS, HA, per host, virtual machines. How a
                cluster is <em>set up</em> belongs beside what it is doing, and both were
                underneath everything — so on a cluster of eighteen guests a reader scrolled
                past every one of them to find out whether HA was even on, which is how HA
                was reported as having no section at all.<br><br>The section itself was
                wrong where it was read: it reported a failover level for a policy that
                reserves a percentage, and leaked a pyVmomi class name doing it. It now says
                what admission control reserves and what that was computed from, what HA
                does when a <em>datastore</em> goes away rather than a host, and the two
                enums whose vSphere spelling says least in words. The per-host table marks
                which host HA elected and how long each has been up.""",
                tui="detail_screen_cluster",
                cli="cluster-drs",
                command='zcli-vsphere cluster info mgmt-domain-cl01 -s "drs, high-availability"',
                note="""The fixture could not draw either section: the recording carried no
                `configurationEx`, so both said *not available* in every published picture
                of a cluster — and the vSAN block below them had been returning empty for
                the same reason.""",
            ),
            Case(
                slug="rel-032-live",
                title="Every view is live, not only the tree",
                prose="""The inventory watcher started when the tree mounted and stopped
                when it unmounted, so the moment a reader moved to the Networks lens, the
                storage list or Advanced Search, nothing was watching. Two portgroups
                created by hand in the client reached none of those views, and a share
                removed from a host left the page behind the pane saying it was still
                mounted on three.<br><br>It belongs to the app now, and a change reaches
                every screen in the stack — including the page <em>underneath</em> a pane,
                which is usually the page the pane is changing. A detail page follows the
                object it is about: it rebuilds from the new row, or closes and says which
                object went.""",
                tui="network_list",
                cli="net-list",
                command="zcli-vsphere network list",
                note="""And quitting used to leave the process running: those watcher
                threads are not daemons, Python joins them at exit, and one was blocked in
                `WaitForUpdatesEx` with a loop that waits again when the wait times out.""",
            ),
        ),
    ),
    Release(
        version="0.3.1",
        date="2026-08-24",
        headline="Every picture on this site is now one estate: the pane and the command "
                 "beside it are the same object, in the same vCenter. Plus the hardware "
                 "upgrade the tool could report and not perform.",
        highlights=(
            Case(
                slug="rel-031-parity",
                title="The same object on both sides of the page",
                prose="""The pairing is the argument this project makes — the pane on the
                left and the command on the right are one codebase answering one question —
                and the pictures had quietly stopped making it. The TUI half came from an
                invented estate and the CLI half from a real one, so a page about reading a
                VM showed a <em>host</em> page beside <code>vm info</code>, a datastore page
                showed a datacenter, and the page about <code>related</code> showed an
                explorer where the key had never been pressed. Every one of those passed
                every test: a snapshot test asserts that a picture has not changed, never
                that it is the right picture. The fixture mirrors the environment the
                captures are taken in now, and a guard reads the object type out of each
                page's command and the pane title out of its picture and fails when they
                disagree.""",
                tui="detail_screen_vm",
                cli="vm-info",
                command="zcli-vsphere vm info zbox-35",
                note="""It caught two mistakes in the change that introduced it, and an
                older guard caught a third: the capture named `vapp-info` had contained
                `vapp list` for releases, on a page about reading a single vApp.""",
            ),
            Case(
                slug="rel-031-hardware",
                title="Raising a VM's hardware version",
                prose="""Data sets need virtual hardware 20 or newer, and a VM cloned from a
                template built before that arrives at 14. The feature is on the vCenter, on
                the host, and refused on the VM — and this tool said so and could do nothing
                about it. The four boxes these captures come from had to be upgraded through
                raw pyVmomi first, which is the clearest statement of the gap there is.
                <code>vm hw upgrade</code> takes the newest version the host supports, and
                refuses a running VM rather than scheduling the change for some later
                reboot.""",
                tui="the_hardware_upgrade_is_offered_on_a_powered_off_vm",
                cli="vm-hw-upgrade",
                command="zcli-vsphere vm hw upgrade zbox-03 -y",
                note="""`U` in the actions pane is the same operation. Not `u`: that is
                *Available Updates* on a host, which opens a pane and runs nothing.""",
            ),
            Case(
                slug="rel-031-datasets",
                title="A VM's data sets, with what is in them",
                prose="""The section drew a name, a key count, a size and an access word —
                everything about a data set except its contents, while the keys were already
                in hand. Each key gets a row with its value now. Values are the part that
                costs, one GET each with no batch read in the API, so the page spends a fixed
                number and says where it stopped.""",
                tui="",
                cli="guest-datasets",
                command="zcli-vsphere vm guest list zbox-35",
                note="""The set at `guest-access NONE` is in the picture on purpose: it is
                the failure that looks like success, and the warning belongs where it can be
                seen rather than described beside it.""",
            ),
        ),
    ),
    Release(
        version="0.3.0",
        date="2026-08-23",
        headline="Configure a machine that has no network path to it — and let it answer "
                 "back. Plus a command tree swept for names that meant two things.",
        highlights=(
            Case(
                slug="rel-030-datasets",
                title="A firewall you cannot reach, configured anyway",
                prose="""A data set is key/value data on the VM's <em>vCenter object</em>,
                and VMware Tools inside the guest reads it over the hypervisor backdoor. No
                route, no port, no address, no credential, nothing listening. The case it
                answers has no other good answer: an appliance cloned from a template has no
                address yet, and the thing that would give it one needs a network to arrive.
                <code>vm guest set-all</code> puts the whole configuration on in one command
                — from repeated <code>--set</code>, from a flat JSON object, or piped in on
                stdin by whatever computed it. The example on the page delivers the packet
                filter rule that <em>opens management ssh</em>, so there is no way in until
                it lands and no way to land it but this.""",
                tui="",
                cli="guest-bundle",
                command="zcli-vsphere vm guest get-all zbox-36 -d com.zpod.fw",
                note="""Driven hard against a lab rather than reasoned about. The three
                ceilings were bisected and one of them was wrong here — a description is
                4096 bytes, not the documented 1024, so this tool had been refusing
                descriptions vCenter accepts. A 1 MB value reaches the guest byte-exact
                (md5 checked <em>inside</em> the VM), and nothing caps the total: 40 MB went
                into one data set without a complaint.""",
            ),
            Case(
                slug="rel-030-guest-writes",
                title="…and the guest can answer back",
                prose="""The channel runs both ways, and nobody had tried it. A data set
                created with <code>--guest-access READ_WRITE</code> accepts
                <code>vmtoolsd --cmd &#x27;datasets-set-entry …&#x27;</code> from inside, so an
                appliance can report the address it chose or a build can say it finished —
                still with no route to anything. A loop in the guest rewriting a token every
                ten seconds shows up on the command line <strong>within the poll
                resolution</strong>, and nothing is cached. The guest cannot <em>create</em> a
                data set, only write into one you made; <code>READ_ONLY</code> and
                <code>NONE</code> both refuse it loudly.""",
                tui="",
                cli="guest-beacon",
                command="zcli-vsphere vm guest get-all zbox-35 -d com.zpod.beacon",
                note="""Two things to design around, both measured: a guest-written value
                carries <em>no provenance</em> — vCenter records nothing about who wrote it —
                and reading several keys is several round trips, so a bundle read while the
                guest is writing can be torn.""",
            ),
            Case(
                slug="rel-030-sections",
                title="Every section of every page is also a command",
                prose="""<code>host info esxi11 -s vmkernel-ports</code> is the fourth thing
                you type in a row and there was no shorter way to say it. Now
                <code>host vmkernel-ports esxi11</code> <em>is</em> that call, with
                <code>--section</code> bound by a factory built from <code>info</code>'s own
                signature — so a flag added to <code>info</code> arrives on all sixty of them
                the same day, and a test compares the two outputs byte for byte. Seven types,
                every section each of them can draw.""",
                tui="host_detail_update_block",
                cli="host-network",
                keys="Enter on a host",
                command='zcli-vsphere host info esxi11.zcli-qa.zpod.io -s "network-topology, vmkernel-ports"',
            ),
            Case(
                slug="rel-030-vmknics",
                title="`host vmknics`, with the facts that tell adapters apart",
                prose="""It printed <code>esxi11  vmk0 vmk1 vmk10 vmk50</code> — four names
                and no facts, on a command whose whole purpose is picking the adapter on the
                storage subnet. It now prints the address, netmask, gateway, VLAN and
                services, measured across every host in the answer so an adapter on the wrong
                subnet is visible without reading a row. Two of those were not being read at
                all: a gateway belongs to the TCP/IP stack a port sits on, and a VLAN to the
                portgroup behind it. It also moved out of <code>datastore</code>, where it
                had been hidden from everybody asking the question for any other reason.""",
                tui="",
                cli="vmknics",
                command="zcli-vsphere host vmknics",
            ),
            Case(
                slug="rel-030-names",
                title="Names that meant two things, swept",
                prose="""<code>net</code> → <code>network</code>, <code>ds</code> →
                <code>datastore</code>, <code>tasks</code>/<code>events</code> singular,
                <code>updates</code> → <code>env version</code>, <code>tag create</code> →
                <code>tag add</code>, <code>vapp add</code>/<code>remove</code> →
                <code>vapp vm add</code>/<code>rm</code> — that last pair sat beside
                <code>vapp create</code>/<code>rm</code> with the opposite blast radius. Four
                TUI keys moved for the same reason, each having meant two things. Three
                <code>--json</code> fields changed to agree with every other command. All of
                it now, before the tool is on PyPI, rather than frozen by a version
                number.""",
                tui="help_overlay",
                cli="find-sections",
                keys="?",
                command="zcli-vsphere host info esxi11.zcli-qa.zpod.io --section ?",
            ),
        ),
    ),
    Release(
        version="0.2.5",
        date="2026-08-21",
        headline="Storage vMotion, NFS datastores mounted where they are missing, and a "
                 "command tree that reads the same way everywhere.",
        highlights=(
            Case(
                slug="rel-025-svmotion",
                title="Storage vMotion, with the number that decides it",
                prose="""`x` then `S` on a VM: the datastores its host can see, each
                carrying what the target would be at <em>once this VM lands on it</em>.
                `20% → 25%` and `94% → 99%` are different decisions and neither is visible
                from the two numbers it is computed from. What has to fit is what the disks
                <em>occupy</em>, not what they were provisioned as — a thin 200 GB disk with
                8 GB written moves 8 GB. A datastore the host cannot see is greyed rather
                than hidden, because "why is that one missing" is a question. vCenter is
                asked about every candidate before the list settles, and the relocate is
                followed with a real progress bar.""",
                tui="svmotion_pane_shows_what_the_move_would_cost",
                cli="",
                keys="x, then S",
                command="zcli-vsphere --dry-run vm move zbox-35 --datastore NFS-01",
                note="""Driven against a lab until it was true: 3.2 GB moved between two
                NFS datastores in 2m 12s, with the bar tracking it.""",
            ),
            Case(
                slug="rel-025-mount",
                title="Mount an NFS datastore on the hosts that are missing it",
                prose="""`m` on a datastore lists the hosts that do <em>not</em> have it —
                never every host with the mounted ones ticked, because a ticked box reads as
                something you could untick, and unticking would mean unmount. Each host gets
                a line: a spinner, then a tick, or the host's own words. `+` adds a new
                share in five steps, including which VMkernel adapter each host mounts it
                through. There is no unmount, and a test enforces it.""",
                tui="mount_pane_shows_what_each_host_said",
                cli="ds-mount-plan",
                keys="x, then m",
                command="zcli-vsphere --dry-run datastore add NFS-06 --server nfs.zcli-qa.zpod.io --folder /NFS-06",
                note="""The reason a failure is readable at all: vCenter reports one as
                <em>an error occurred during host configuration: .</em> and hides what the
                host said in a field beside it. Every fault in this tool reads that field
                now.""",
            ),
            Case(
                slug="rel-025-env-version",
                title="`env version`: the estate's builds, as a tree",
                prose="""It was `updates`, at the top level, in a tree of a hundred and
                twenty singular names — and renaming it singular made it worse: a command
                called `update` that has never applied an update and never will. It moved to
                the group whose subject it already was, and became a tree: the environment,
                its vCenter, its hosts underneath. Three hosts thirteen releases behind in
                one cluster is <em>one</em> problem, and a flat listing left that to the
                reader.""",
                tui="host_list_marks_what_is_behind",
                cli="updates-two",
                keys="u on a host or the vCenter",
                command='zcli-vsphere -e "zcli-qa, cloud" env version',
            ),
            Case(
                slug="rel-025-names",
                title="`ls` everywhere, filters on `task`, and each NIC's card",
                prose="""`ls` answers wherever `list` does, registered by walking the
                command tree rather than typed out sixteen times. `task` grew the filters
                that turn a wall of history into an answer — `--user`, `--name`,
                `--message`, `--since`, `--until`, each a substring or a regular expression
                in slashes. A running task is a play mark in blue rather than the same grey
                dot as queued. And every physical NIC will now tell you what card it is,
                behind `b` in the TUI and `--long` on the command line: it was never shown
                anywhere because it is not on the NIC, it is on the host's PCI device
                list.""",
                tui="host_detail_update_block",
                cli="tasks-filtered",
                command="zcli-vsphere task -n 60 --name nas --since 7d",
            ),
        ),
    ),
    Release(
        version="0.2.4",
        date="2026-08-21",
        headline="A light theme on both surfaces and on this site, NFS datastores mounted "
                 "on the hosts that are missing them, and faults that say what the host "
                 "actually said.",
        highlights=(
            Case(
                slug="rel-024-light",
                title="A light theme — this tool's own, not somebody else's",
                prose="""The palette was built for a dark terminal and there was nothing
                else. There are two now, on both surfaces, and the light one is the dark
                one mirrored rather than a palette borrowed for the occasion: every role
                keeps its counterpart's exact hue, so amber is the same amber and green
                means the same thing in both. What could not be mirrored is the spread —
                the dark theme runs from 4:1 to 12:1 against its ground, which on a light
                background is the difference between reading and being shouted at, so the
                signals sit in one band near 5:1 and the text at 9:1 rather than black on
                white. `--theme dark|light|auto` and the same three in F10; `auto` asks the
                terminal what colour it is painted, which is the one method that survives
                ssh.""",
                tui="explorer_in_the_light_theme",
                cli="vm-list",
                keys="F10, appearance",
                command="zcli-vsphere --theme light vm list --limit 8",
                note="""This site switches too, from the same captures — every colour in
                them is a variable now, so one screenshot is drawn in whichever theme you
                are reading in. The button is at the top of the rail.""",
            ),
            Case(
                slug="rel-024-mount",
                title="Mount an NFS datastore on the hosts that are missing it",
                prose="""A share exists and some of the hosts in the cluster can see it.
                `m` on a datastore lists the ones that <em>cannot</em> — never every host
                with the mounted ones ticked, because a ticked box reads as something you
                could untick, and unticking would mean unmount. Pick, press Enter, and each
                host gets a line: a spinner, then a tick, or the host's own words. They run
                in parallel, because one host with a firewall in the way should not hold up
                the other three.""",
                tui="mount_pane_shows_what_each_host_said",
                cli="ds-mount-plan",
                keys="x, then m",
                command="zcli-vsphere --dry-run datastore add NFS-06 --server nfs.zcli-qa.zpod.io --folder /NFS-06",
                note="""There is no unmount, and a test enforces it: a datastore with a
                running VM on it is not recoverable from this side of the API.""",
            ),
            Case(
                slug="rel-024-wizard",
                title="Adding one, including which adapter each host mounts it through",
                prose="""Five steps: NFS 3 or 4.1 (4.1 says <em>not implemented</em> rather
                than pretending), the share, the hosts, the VMkernel adapter — one for all
                of them, or one each on the second tab — and a recap, because the last
                moment a typo is cheap is before four hosts report the same refusal. The
                binding is real and was checked on a live host: the same share bound to an
                adapter on the storage subnet mounts, and bound to one on the wrong subnet
                answers <em>unable to connect to NFS server</em>.""",
                tui="add_datastore_wizard_reads_the_plan_back",
                cli="ds-mount-plan",
                keys="x, then +",
                command="zcli-vsphere --dry-run datastore add NFS-06 "
                        "--server zcore.zcli-qa.zpod.io --folder /FILER/STORAGE01/NFS-06",
            ),
            Case(
                slug="rel-024-faults",
                title="A failure says what the host said",
                prose="""vCenter reports a failed mount as <code>An error occurred during
                host configuration: .</code> — a template with an empty slot where the
                reason should be — and puts the reason in a field beside it, wrapped in
                "Operation failed, diagnostics report:" and finished with a VSI node
                reference that means something to VMware support and nothing to anybody
                else. Every fault in this tool now reads that field and prints the sentence
                between the two, so a denied export, a wrong path and an adapter on the
                wrong subnet are three different problems instead of one shrug.""",
                tui="mount_pane_shows_what_each_host_said",
                cli="doctor",
                command="zcli-vsphere doctor",
            ),
        ),
    ),
    Release(
        version="0.2.3",
        date="2026-08-20",
        headline="Two days of using the tool in anger, and the list of everything it got "
                 "wrong: snapshots came back read-only, --json returns data rather than "
                 "pictures of it, and every reading command answers for every vCenter you "
                 "name.",
        highlights=(
            Case(
                slug="rel-023-snapshots",
                title="Snapshots, reading and only reading",
                prose="""Implemented once, removed with the operations it came with, and
                what went with it was the part asked for most: which machines are carrying
                snapshots, how old, and what they are costing. `list` sweeps an environment
                in one batched call and sorts by size; `tree` draws the chain, because on a
                branched tree the <em>shape</em> is the information and a date-sorted list
                hides it; `info` is one snapshot in full. All three take a VM, a path or
                nothing at all, and all three take `--all-envs`. There is no create, no
                revert, no delete, and a test walks the command tree and fails the build if
                one appears.""",
                tui="detail_screen_vm",
                cli="snapshot-tree",
                keys="Enter, then the STORAGE section",
                command="zcli-vsphere -e zcli-qa vm snapshot tree",
                note="""Sizes are the redo logs the snapshots are pinning. On a branched
                tree they are left blank rather than guessed — the nth redo log belongs to
                the nth snapshot only on a straight chain.""",
            ),
            Case(
                slug="rel-023-json",
                title="--json returns data, not pictures of it",
                prose="""Seven reports in a row: <code>"evc": "—"</code>,
                <code>"hosts": "3"</code>, <code>"cpu": "56 GHz"</code>, sections carrying
                bar glyphs and box-drawing topology diagrams. Every column on every type now
                declares a machine value beside the one it prints; every `info` section is
                built from the sources its rows read rather than from the rows; and a set of
                fields you chose yourself goes through the same door. Two tests walk the
                descriptors and every payload and fail on a string carrying a drawing or a
                number in quotes. `-j` is `--json`, because the flag typed most often was
                the longest one on the line.""",
                tui="every_pane_has_a_picture[detail.CopyScreen]",
                cli="vm-list",
                keys="Ctrl+Y, then J",
                command="zcli-vsphere vm list --limit 8",
                note="""The TUI emits the same shape rather than one that resembles it:
                the same test reads both.""",
            ),
            Case(
                slug="rel-023-across",
                title="Everything that should span vCenters, does",
                prose="""`alarm list`, `tag list`, `template list`, `events`, `tasks`,
                `updates`, `env test` and `doctor --connect` all accepted `--all-envs` and
                `-e "cloud, timetest"` and answered about one vCenter — which is worse than
                refusing the flag, because it looks like an answer. A test now enumerates
                the command tree and runs every command that offers the flag against two
                stub vCenters, so the next one added is covered whether or not anybody
                remembers. `updates` was rewritten while it was there: each end of the
                comparison is one value, and how far behind is coloured by how far.""",
                tui="explorer_with_two_vcenters",
                cli="updates-two",
                keys="a, to open a second vCenter in the tree",
                command='zcli-vsphere -e "zcli-qa, cloud" env version',
                note="""Ctrl+K searches every vCenter open in the tree, and `@` still
                reaches the ones you are not connected to.""",
            ),
            Case(
                slug="rel-023-icons",
                title="Type markers everywhere, and a flag for terminals without them",
                prose="""The explorer's icons now appear wherever the command line names a
                type — `ls`, `find`, `related`, the index tree and every listing — in the
                same colours, and never in `--json`. `--no-icons` swaps them for three
                coloured letters, for an ssh session onto a stock box or a terminal whose
                font draws boxes where the glyphs should be. Both forms are four cells wide,
                so nothing reflows when you change your mind.""",
                tui="explorer_without_icons",
                cli="no-icons",
                keys="F10, appearance",
                command="zcli-vsphere --no-icons ls /",
            ),
            Case(
                slug="rel-023-index",
                title="The local index says what it holds",
                prose="""`index list` gives each environment a heading — objects and age —
                with a tree of what is in it underneath, one line per type in the
                inventory's own order, vCenter at the top and virtual machines at the
                bottom. `index refresh --all-envs` writes them all in one run and prints
                what went in, which is also how you find out that a type the account cannot
                see was skipped. Above it, three lines saying what the index is, what reads
                it and what it costs.""",
                tui="palette_groups_every_type",
                cli="index",
                keys="Ctrl+K, then @",
                command="zcli-vsphere index list",
                note="""Names, paths, morefs and the addresses a search matches — nothing
                that is not already on your screen, and nothing fetched behind your back.""",
            ),
        ),
    ),
    Release(
        version="0.2.2",
        date="2026-08-19",
        headline="Activity reads like a log — the newest at the bottom, with the day it "
                 "happened — and every command on this site comes with its output as text.",
        highlights=(
            Case(
                slug="rel-022-tasks",
                title="Tasks: the recent ones, and which day they happened",
                prose="""`tasks` answered with the <em>oldest</em> tasks vCenter still
                remembers — it rewound the history collector and read forward — and printed
                `19:56` with no date, so four nightly jobs from four different days read as
                one job printed four times. It also skipped the ten newest of everything:
                a history collector keeps those in its own `latestPage`, and the scroll
                position sits below it. Both readers take that page first now, both surfaces
                carry the date, and the command prints oldest first so the newest row is the
                one beside your prompt.""",
                tui="task_pane",
                cli="tasks",
                keys="Tab to Tasks",
                command="zcli-vsphere task -n 8",
                note="""`-n` still means the N most recent, and `--json` still answers
                newest-first — a pipe has no bottom of the screen.""",
            ),
            Case(
                slug="rel-022-events",
                title="Events had the same ten-item hole",
                prose="""The same collector, the same skipped page — a few seconds' worth
                for events rather than a week's, which is why it went unnoticed for months.
                Worth stating plainly: this was found while fixing tasks, not by anyone
                noticing the events were short.""",
                tui="events_pane_filtered",
                cli="events",
                keys="v",
                command="zcli-vsphere event esxi11.zcli-qa.zpod.io -n 8",
            ),
            Case(
                slug="rel-022-text",
                title="Every capture on this site is text as well as a picture",
                prose="""`--html` writes what a run printed as a `&lt;pre&gt;` block from
                the same replay `--svg` draws, so the two cannot disagree. All thirty-seven
                CLI captures now carry both: the text leads, and <em>picture</em> beside the
                tabs shows the drawing. Select it, copy it, search it with the browser's own
                find — none of which a screenshot does.""",
                tui="every_pane_has_a_picture[inspector.InspectorScreen]",
                cli="inspect",
                keys="i",
                command="zcli-vsphere inspect esxi11.zcli-qa.zpod.io",
            ),
        ),
    ),
    Release(
        version="0.2.1",
        date="2026-08-19",
        headline="Panels open before their data does, and a captured command is text you "
                 "can select.",
        highlights=(
            Case(
                slug="rel-021-instant",
                title="Every panel switch is instant",
                prose="""Explorer, network, storage, alarms, tasks, advanced search and
                Ctrl+K each fetched from vCenter <em>before</em> drawing anything, so every
                switch paused on a round trip. They mount empty now, show the loading state,
                and paint when the worker lands — and a keystroke that arrives first waits
                rather than starting the same fetch a moment early.""",
                tui="a_view_is_on_screen_before_its_data",
                cli="host-list",
                keys="1 … 5",
                command="zcli-vsphere host list",
                note="""The pane is on screen with its frame, its title and its footer
                before the answer exists; only the middle is still filling in.""",
            ),
            Case(
                slug="rel-021-html",
                title="A capture you can select, copy and search",
                prose="""<code>--html</code> writes what a run printed as one
                <code>&lt;pre&gt;</code> block with the colours inline, from the same replay
                <code>--svg</code> draws. Give both and the picture and the text are one run
                seen twice. Every CLI tab on this site leads with the text now — this page
                included — with <em>picture</em> beside the tabs for when exact layout is
                the point.""",
                tui="task_pane",
                cli="tasks",
                keys="Tab to Tasks",
                command="zcli-vsphere task -n 8",
            ),
            Case(
                slug="rel-021-ssh",
                title="ssh asks who you mean to be",
                prose="""<kbd>h</kbd> handed the command to <code>ssh</code> as whoever
                launched the app — which is almost never who was meant, since the host or
                the guest belongs to somebody else. It prompts first, prefilled with
                <code>root</code> for a host and left blank for a VM.""",
                tui="every_pane_has_a_picture[detail.PromptScreen]",
                cli="",
                keys="h",
                command="zcli-vsphere host ssh esxi11.zcli-qa.zpod.io --user root",
            ),
        ),
    ),
    Release(
        version="0.2.0",
        date="2026-08-15",
        headline="The release where the two surfaces became one tool.",
        highlights=(
            Case(
                slug="rel-020-sections",
                title="The CLI shows everything the detail page does",
                prose="""<code>info</code> carries every section its TUI page draws, on
                every type, and <code>--section</code> picks from them — repeatable,
                comma-separated, with <code>--section ?</code> listing what an object has.
                The selection and the decoding are shared code, so the two surfaces cannot
                drift.""",
                tui="detail_screen_vm",
                cli="find-sections",
                keys="Enter",
                command="zcli-vsphere host info esxi11.zcli-qa.zpod.io --section ?",
            ),
            Case(
                slug="rel-020-storage",
                title="A host's devices say what has claimed them",
                prose="""<code>vsan</code>, <code>vsan cache</code>, <code>vmfs6</code>,
                <code>esx-osdata</code> or <code>none</code>, as chips before the device
                identifier, with the partition count beside it. A disk holding an unmounted
                VMFS used to read as unclaimed; the partition table is consulted now, and an
                ESA host keeps its vSAN tags.""",
                tui="explorer_storage",
                cli="host-storage",
                keys="4",
                command="zcli-vsphere host info esxi11.zcli-qa.zpod.io -s storage-devices",
            ),
            Case(
                slug="rel-020-updates",
                title="Newer builds, on each thing's own release line",
                prose="""<kbd>x</kbd> then <kbd>u</kbd> on a vCenter or a host: every
                release newer than the one it runs, newest first, with the running build as
                the last row for scale. A 7.0 host is offered 7.0 U3w and never 8.0.
                Information only — there is no <code>--apply</code>.""",
                tui="release_pane",
                cli="updates",
                keys="x u",
                command="zcli-vsphere env version",
            ),
            Case(
                slug="rel-020-vmotion",
                title="vMotion, with vCenter's verdict before you choose",
                prose="""<kbd>V</kbd> lists every host, the VM's own cluster first, and asks
                vCenter about each with <code>CheckMigrate_Task</code> before the list
                settles — so a host that cannot take the VM says so in vCenter's own words
                rather than by failing four minutes into the task. Each candidate carries CPU
                and memory bars, because choosing a destination is choosing where the load
                goes.""",
                tui="every_pane_has_a_picture[vmotion.VMotionScreen]",
                cli="host-evacuation",
                keys="V",
                command="zcli-vsphere host info esxi11.zcli-qa.zpod.io -s evacuation",
            ),
            Case(
                slug="rel-020-events",
                title="Events, from the right end of history",
                prose="""The events pane and <code>events</code> had been reading vCenter's
                history from the <em>oldest</em> end for months, so "recent" meant whatever
                happened first. Both now rewind to the newest and read backwards, page by
                page, and a test that would have caught it on the day sits behind them.""",
                tui="events_pane_filtered",
                cli="events",
                keys="v",
                command="zcli-vsphere event esxi11.zcli-qa.zpod.io -n 8",
            ),
        ),
    ),
)

# What each guide page shows on each surface: `(tui snapshot, cli capture, the command)`.
# The subsections carried over from the old page already name a TUI screenshot where one
# existed; this fills the gaps on both sides. Where a page genuinely has no counterpart —
# the settings pane is not a command — the entry says so with an empty string rather than
# being left out, so the guard can tell "nothing to show" from "nobody looked".
PAGE_SHOTS: dict[str, tuple[str, str, str]] = {
    # The explorer draws a tree, so the command beside it draws one too — `ls / --tree`,
    # not the flat `ls /` that used to sit here against the same picture.
    "find-explorer": ("explorer_hosts_and_clusters", "ls-tree", "zcli-vsphere ls / --tree"),
    "find-lenses": ("explorer_storage", "ds-list", "zcli-vsphere datastore list"),
    "find-lists": ("network_list", "net-list", "zcli-vsphere network list"),
    "find-palette": ("palette_groups_every_type", "find", "zcli-vsphere find zbox"),
    # Both halves search the same address now — the palette and `find`, the IP off a
    # firewall log — rather than a picture of an IP search beside a capture of a name one.
    "find-address": ("palette_finds_an_ip_address", "find-ip", "zcli-vsphere find 10.60.59.35"),
    "find-nothing": ("palette_no_matches", "refused",
                     "zcli-vsphere vm info zbox-35 --section nope"),
    "find-advanced": ("search_view_options", "find-fields",
                      'zcli-vsphere find esxi --type h --fields "name,ver,cpu,mem"'),
    # The same address asked of every vCenter, both surfaces: the palette grouping the
    # answer by environment, and `--all-envs find` doing the same on the command line.
    "find-across": ("palette_finds_across_two_vcenters", "find-ip-all",
                    "zcli-vsphere --all-envs find 10.60.59.35"),
    # The index the page above reads from, and what refreshing every one of them prints.
    "find-index": ("palette_groups_every_type", "index", "zcli-vsphere index list"),
    "find-cli": ("search_pane", "find-sections",
                 "zcli-vsphere host info esxi11.zcli-qa.zpod.io --section ?"),
    "read-detail": ("detail_screen_vm", "vm-info", "zcli-vsphere vm info zbox-35"),
    "read-live": ("detail_screen_vm", "vm-utilisation",
                  'zcli-vsphere vm info zbox-35 -s "utilisation, resources"'),
    "read-host": ("detail_screen_host_maintenance", "host-info", "zcli-vsphere host info esxi11.zcli-qa.zpod.io"),
    "read-cluster": ("detail_screen_cluster", "cluster-info",
                     'zcli-vsphere cluster info mgmt-domain-cl01 -s "capacity, utilisation"'),
    "read-related": ("related_objects_for_a_vm", "related", "zcli-vsphere related zbox-35"),
    "read-copy": ("every_pane_has_a_picture[detail.CopyScreen]", "vm-info",
                  "zcli-vsphere vm info zbox-35"),
    "read-events": ("events_pane_filtered", "events", "zcli-vsphere event esxi11.zcli-qa.zpod.io -n 8"),
    "read-alarms": ("alarm_pane", "alarms", "zcli-vsphere alarm list"),
    "storage-vm": ("detail_screen_vm", "vm-storage",
                   'zcli-vsphere vm info zbox-35 -s "storage, guest-filesystems"'),
    "storage-mount": ("mount_pane_shows_what_each_host_said", "ds-mount-plan",
                      'zcli-vsphere --dry-run datastore add NFS-06 '
                      '--server zcore.zcli-qa.zpod.io --folder /FILER/STORAGE01/NFS-06'),
    "storage-datastore": ("detail_screen_datastore", "ds-info",
                          "zcli-vsphere datastore info NFS-01"),
    "storage-clusters": ("detail_screen_datastore_cluster", "ds-cluster-info",
                         "zcli-vsphere datastore cluster info sddc-ds-cluster"),
    "storage-vsan": ("detail_screen_vsan_datastore", "ds-vsan",
                     "zcli-vsphere datastore info mgmt-domain-cl01-ds-vsan01 -s vsan"),
    "storage-policy": ("detail_screen_vm", "vm-storage",
                       "zcli-vsphere vm info zbox-35 -s storage"),
    "storage-snapshots": ("detail_screen_vm", "snapshot-tree",
                          "zcli-vsphere -e zcli-qa vm snapshot tree"),
    # Disk balance is the vSAN section's own figure, per device — the flat datastore list
    # does not carry it, so this reads it from the same place the pane does.
    "storage-balance": ("detail_screen_vsan_datastore", "ds-vsan",
                        "zcli-vsphere datastore info mgmt-domain-cl01-ds-vsan01 -s vsan"),
    "storage-host": ("detail_screen_host_maintenance", "host-storage",
                     "zcli-vsphere host info esxi11.zcli-qa.zpod.io -s storage-devices"),
    # The VLAN column this subsection is about is on the *list*, filled from the hosts'
    # configuration — `mixed` where they disagree — so the command beside the list is the
    # list, not one portgroup's page.
    "net-standard": ("network_list", "net-list", "zcli-vsphere network list"),
    "net-topology": ("detail_screen_host_maintenance", "host-network",
                     'zcli-vsphere host info esxi11.zcli-qa.zpod.io -s "network-topology, vmkernel-ports"'),
    "net-vm": ("every_pane_has_a_picture[nics.NicScreen]", "vm-network",
               "zcli-vsphere vm info zbox-35 -s network"),
    # The actions pane is a menu, and its items are the commands the subsections below
    # picture one at a time — there is no single command that is "the menu", so this is
    # honestly TUI-only rather than paired with an unrelated read.
    "op-actions": ("every_pane_has_a_picture[detail.ActionScreen]", "", ""),
    "op-nics": ("every_pane_has_a_picture[nics.NicScreen]", "nic-targets",
                "zcli-vsphere vm net targets zbox-35"),
    # The CLI half is the Tools block, not a power command: whether a guest operation can
    # reach this VM at all is what the section is about, and it is the read that answers
    # it. There was a captured `vm shutdown` here — see the note in tools/cli_shots.py.
    "op-hardware": ("the_hardware_upgrade_is_offered_on_a_powered_off_vm", "vm-hw-upgrade",
                    "zcli-vsphere vm hw upgrade zbox-03 -y"),
    # The confirm pane and the command that raises it: a power change, on both surfaces,
    # not a confirm beside an unrelated read. The command carries `--dry-run` so the page
    # shows the plan-and-stop the confirm is the pane's version of.
    "op-power": ("every_pane_has_a_picture[detail.ConfirmActionScreen]",
                 "", "zcli-vsphere --dry-run vm off zbox-35"),
    "op-maint": ("detail_screen_host_maintenance", "host-evacuation",
                 "zcli-vsphere host info esxi11.zcli-qa.zpod.io -s evacuation"),
    # The pane costs the move; `vm move --dry-run` costs the same move — the plan, not a
    # search of task history for one that already ran.
    "op-svmotion": ("svmotion_pane_shows_what_the_move_would_cost", "",
                    "zcli-vsphere --dry-run vm move zbox-35 --datastore NFS-01"),
    "op-console": ("every_pane_has_a_picture[detail.ConsoleScreen]", "", ""),
    # The three guest-operations panes, each beside the command that answers the same
    # question about the same VM: the pane pictures are drawn over zbox-35 in the fixture,
    # and the captures are zbox-35 on the lab. `run` carries `-y` because the capture has
    # nobody to answer the confirmation, and the documented sweep runs the same line.
    "op-guest-ps": ("every_pane_has_a_picture[guest.GuestProcessScreen]", "guest-ps",
                    "zcli-vsphere vm guest ps zbox-35 --filter systemd"),
    "op-guest-run": ("every_pane_has_a_picture[guest.GuestRunScreen]", "guest-run",
                     "zcli-vsphere vm guest run zbox-35 'uname -srm' -y"),
    "op-guest-files": ("every_pane_has_a_picture[guest.GuestFilesScreen]", "guest-files",
                       "zcli-vsphere vm guest files list zbox-35 /var/log"),
    # No TUI half: data sets are a CLI feature so far, and an empty string is how this
    # table says "nothing to show" rather than "nobody looked".
    "op-datasets": ("", "guest-datasets", "zcli-vsphere vm guest list zbox-35"),
    # The bundle read back, and the beacon the *guest* wrote. Both are readings: the shot
    # list refuses a mutating verb, and `set-all` is one however it is spelled.
    "op-datasets-bulk": ("", "guest-bundle",
                         "zcli-vsphere vm guest get-all zbox-36 -d com.zpod.fw"),
    "op-datasets-guest": ("", "guest-beacon",
                          "zcli-vsphere vm guest get-all zbox-35 -d com.zpod.beacon"),
    "op-tasks": ("task_pane", "tasks", "zcli-vsphere task -n 8"),
    # The cross-vCenter move wizard, and the command that is that move — not a host
    # listing. It names a second environment, so it is covered live rather than run here.
    "op-xvmotion": ("every_pane_has_a_picture[xvmotion.XvMotionWizard]", "",
                    "zcli-vsphere vm xvmotion zbox-35 --to cloud --datastore NFS-01"),
    "deploy-catalog": ("template_manager", "template-list", "zcli-vsphere template list"),
    # The sync pane and the sync command are the same push of a template to a datastore;
    # the deploy wizard and `vm deploy` are the same clone — not a template listing beside
    # either. Both need a catalogued OVA and a real placement, so both are covered live.
    "deploy-sync": ("sync_in_progress", "",
                    "zcli-vsphere template sync zbox-13.6 --datastore NFS-04"),
    "deploy-deploy": ("deploy_wizard", "",
                      "zcli-vsphere vm deploy --template zbox-13.6 --name zbox-99"),
    "deploy-placement": ("compute_picker", "ds-list", "zcli-vsphere datastore list"),
    "deploy-properties": ("template_property_sheet", "vm-info",
                          "zcli-vsphere vm info zbox-35"),
    "lifecycle-updates": ("host_detail_update_block", "updates", "zcli-vsphere env version"),
    "lifecycle-releases": ("release_pane", "updates", "zcli-vsphere env version"),
    "lifecycle-none": ("detail_says_when_no_release_data_was_fetched", "updates",
                       "zcli-vsphere env version"),
    "auto-shape": ("every_pane_has_a_picture[app.FilterScreen]", "vm-list",
                   "zcli-vsphere vm list --limit 8"),
    "auto-fields": ("search_view_options", "find-fields",
                    'zcli-vsphere find esxi --type h --fields "name,ver,cpu,mem" --sort -cpu'),
    # The same reading command asked of every registered vCenter, both surfaces: the palette
    # grouping an address's matches by environment, and `--all-envs find` doing the same.
    "auto-envs": ("palette_finds_across_two_vcenters", "find-ip-all",
                  "zcli-vsphere --all-envs find 10.60.59.35"),
    "auto-across": ("explorer_with_two_vcenters", "updates-two",
                    'zcli-vsphere -e "zcli-qa, cloud" env version'),
    "auto-activity": ("task_pane", "tasks-filtered",
                      'zcli-vsphere task -n 60 --name nas --since 7d'),
    "auto-inspect": ("every_pane_has_a_picture[inspector.InspectorScreen]", "inspect",
                     "zcli-vsphere inspect esxi11.zcli-qa.zpod.io"),
    "auto-json": ("every_pane_has_a_picture[detail.CopyScreen]", "", ""),
    "auto-logs": ("log_viewer", "doctor", "zcli-vsphere doctor"),
    "auto-exit": ("every_pane_has_a_picture[detail.ConfirmActionScreen]", "refused",
                  "zcli-vsphere vm info zbox-35 --section nope"),
    "auto-playbooks": ("", "find-all-envs", "zcli-vsphere --all-envs find zbox"),
    "connect-manage": ("env_manager", "env-list", "zcli-vsphere env list"),
    # The add form and the add command register the same vCenter; `env list` is the result,
    # which is its own subsection below. The command prompts for the password, so it is not
    # run here.
    "connect-add": ("every_pane_has_a_picture[envs.EnvFormScreen]", "",
                    "zcli-vsphere env add cloud --host vcsa.cloud.zpod.io "
                    "--user administrator@cloud.zpod.io --insecure --default"),
    # No TUI shot: the sync method is a field on the form `connect-add` already pictures,
    # and this page is about what the three values *do*, which no screenshot shows.
    "connect-sync": ("", "env-list", "zcli-vsphere env list"),
    # The probe pane tests a connection step by step; `env test` is that same probe on the
    # command line — TCP, TLS, login, privileges — not a listing of what is registered.
    "connect-probe": ("env_probe", "", "zcli-vsphere env test cloud"),
    "connect-first": ("env_manager_first_run", "env-list", "zcli-vsphere env list"),
    "connect-session": ("env_manager_shows_what_is_in_the_tree", "env-list",
                        "zcli-vsphere env list"),
    "look-icons": ("explorer_without_icons", "no-icons",
                   "zcli-vsphere --no-icons ls /"),
    "look-settings": ("settings_screen", "", ""),
    "look-tree": ("explorer_vms_and_folders", "ls", "zcli-vsphere ls /"),
    "look-bars": ("host_list_marks_what_is_behind", "host-list", "zcli-vsphere host list"),
    # The rest of the pages that had a screen and no command.
    "read-vm": ("detail_screen_vm", "vm-info", "zcli-vsphere vm info zbox-35"),
    "read-datastore": ("detail_screen_datastore", "ds-info", "zcli-vsphere datastore info NFS-01"),
    # The capture named `vapp-info` contains `vapp list` — one of two captures named
    # for a command they do not show (`pool-info` is the other). Stating the truth
    # here rather than the intent: the page is honest and wrong-shaped until the
    # capture is re-taken as a real `vapp info`, which needs a live vCenter.
    "read-vapp": ("detail_screen_vapp", "vapp-info", "zcli-vsphere vapp info zbox-lab"),
    "net-list": ("network_list", "net-list", "zcli-vsphere network list"),
    "op-alarms": ("alarm_pane", "alarms", "zcli-vsphere alarm list"),
    "deploy-add": ("template_add_form", "template-list", "zcli-vsphere template list"),
    "deploy-wizard": ("deploy_wizard", "template-list", "zcli-vsphere template list"),
    "lifecycle-rule": ("host_detail_update_block", "updates", "zcli-vsphere env version"),
    "lifecycle-arrow": ("host_list_marks_what_is_behind", "host-list",
                        "zcli-vsphere host list"),
    "lifecycle-data": ("release_pane", "updates", "zcli-vsphere env version"),
    # The CLI's own "what can I ask for": `--help` cannot be captured, so this is the
    # same idea one level down.
    "look-help": ("help_overlay", "find-sections",
                  "zcli-vsphere host info esxi11.zcli-qa.zpod.io --section ?"),
}


def _guide(anchor: str) -> str:
    """The long-form part of the old page for one topic, with its screenshots.

    The rebuild is about *structure*, not about throwing the writing away: every one of
    these was written against a real screen and most carry the reasoning for a decision
    somebody will otherwise ask about. They move under the topic they belong to, below the
    use cases, where a reader who wants the detail can find it and a reader who wants the
    picture is not scrolling past it.
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from shots import tui as tui_shot
    from spec_content import SECTIONS

    for slug, title, _blurb, prose, subsections in SECTIONS:
        if slug != anchor:
            continue
        parts = [f'<section class="guide" id="guide-{slug}"><h2>{title}</h2>{prose}']
        for sub_id, sub_title, sub_prose, shots, extra in subsections:
            pictures = "".join(
                f'<div class="shots one">{tui_shot(name, f"g-{sub_id}-{index}")}</div>'
                for index, name in enumerate(shots))
            parts.append(
                f'<article class="case" id="{sub_id}"><h3>{sub_title}</h3>'
                f'<div class="prose">{sub_prose}</div>{extra}{pictures}</article>')
        parts.append("</section>")
        return "".join(parts)
    raise KeyError(f"no section named {anchor!r}")


def _gallery() -> str:
    """The front page's pictures: six panes, each linking to the chapter it comes from.

    A landing page has one job — show somebody who has never run this what it looks like —
    and a wall of prose was doing it badly. The captures are the real ones, taken from a
    lab vCenter on every build, so this is a gallery rather than an illustration.
    """
    import sys
    from pathlib import Path as _Path

    sys.path.insert(0, str(_Path(__file__).resolve().parent))
    from shots import tui as tui_shot

    cards = (
        ("explorer_storage", "Storage, as a tree", "storage",
         "Datastore clusters, the shares in them, and what is on each"),
        ("detail_screen_vm", "Everything about one VM", "objects",
         "Identity, utilisation, storage, network, tools, snapshots"),
        ("palette_groups_every_type", "One search, every type", "search",
         "Names, addresses, MACs and guest hostnames at once"),
        ("task_pane", "What is happening right now", "activity",
         "Running tasks and recent events, pushed rather than polled"),
        ("detail_screen_cluster", "A cluster, in the order you ask", "objects",
         "Capacity, utilisation, DRS, HA, per host, virtual machines"),
        ("deploy_wizard", "Deploy with the answers filled in", "templates",
         "An OVA from the catalogue, its properties pre-answered"),
    )
    tiles = "".join(
        f'<a class="gcard" data-page="{page}" href="{page}.html">'
        f'<div class="gshot">{tui_shot(name, f"gal-{name}")}</div>'
        f"<span>{title}</span><em>{blurb}</em></a>"
        for name, title, page, blurb in cards)
    return f'<section class="gallery"><h2>What it looks like</h2><div class="gtiles">{tiles}</div></section>'


def _reference(anchor: str) -> str:
    """A card from the old single page, reused rather than rewritten.

    The reference material — how to run it, the conventions, the keymap, the exit codes,
    the object model, the verification tiers, the honest comparison — was already written
    and already correct; what was wrong was that it sat at the bottom of a scroll behind
    every screenshot. It moves here whole.
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from spec import REFERENCE

    for slug, title, blurb, prose, extra in REFERENCE:
        if slug == anchor:
            return (f'<section class="ref" id="{slug}"><h3>{title}</h3>'
                    f'<p class="eyebrow">{blurb}</p><div class="prose">{prose}</div>'
                    f"{extra}</section>")
    raise KeyError(f"no reference card named {anchor!r}")


TOPICS: tuple[Page, ...] = (
    Page(
        slug="index",
        title="Overview",
        blurb="What this is, and what it is for",
        intro="""
        <section class="hero">
          <p class="eyebrow">TUI + CLI · one codebase · vSphere 7, 8 and 9</p>
          <h1>The Swiss army knife for vSphere — walk it in a TUI, script it from the
          CLI.</h1>
          <p class="lede">Every blade on one handle: <em>find anything across every
          vCenter, read everything about it, change one thing safely</em> — from a pane you
          can walk at 2am, or a command you can pipe into <code>jq</code> at nine the next
          morning. Same codebase, same answers, <code>--json</code> on all of it.</p>
          <div class="hero-cmd"><span>$</span><code>uvx zcli-vsphere tui</code>
            <em>no install needed</em></div>
          <p class="hero-note">New to <a href="https://docs.astral.sh/uv/"
            rel="noopener">uv</a>? It is a Python package manager that fetches the
            interpreter too, so that line works on a machine with no Python on it.
            <code>pipx</code> and <code>pip</code> work as well — the
            <a data-page="quickstart" href="quickstart.html">quickstart</a> has all
            three.</p>
          <div class="btns">
            <a class="btn primary" data-page="quickstart" href="quickstart.html">Quickstart
              →</a>
            <a class="btn" data-page="screencasts" href="screencasts.html">Watch it live</a>
            <a class="btn" data-page="use-cases" href="use-cases.html">See it answer a real
              question</a>
            <a class="btn" href="https://github.com/tsugliani/zcli-vsphere"
               rel="noopener">Source</a>
          </div>
        </section>""",
        cases=(
            Case(
                slug="explorer",
                title="The same inventory, either way",
                prose="""Four hierarchies over one estate — hosts and clusters, VMs and
                folders, storage, networks — with the detail page one <kbd>Enter</kbd> away
                and every action behind <kbd>x</kbd>. The command line answers the same
                question in a shape you can pipe. Both are one codebase: every section the
                page draws, <code>info</code> prints, and a test compares them rather than
                anybody remembering.""",
                tui="explorer_hosts_and_clusters",
                cli="ls-tree",
                keys="Enter",
                command="zcli-vsphere ls / --tree",
            ),
        ),
        extra=_gallery() + """
        <section class="cols">
          <div>
            <h3>Find it</h3>
            <p>One palette over every object type, matching names, IP, MAC and guest
            hostnames at once — and <code>--all-envs</code> asks every registered vCenter in
            one command.</p>
          </div>
          <div>
            <h3>See all of it</h3>
            <p>A detail page that answers the questions you would otherwise open four tabs
            for: where the space went, which host cannot see that datastore, what happened
            to this VM in the last hour, whether a newer build exists.</p>
          </div>
          <div>
            <h3>Change one thing safely</h3>
            <p>Every operation confirms with what it <em>does</em> rather than asking
            whether you are sure. Reverting a snapshot makes you type its name, because it
            cannot be undone. Removing a datastore refuses while anything is registered on
            it.</p>
          </div>
        </section>
        <section class="cta">
          <h2>It reads before it writes, and so should you.</h2>
          <p class="prose">Nothing in the quickstart changes your estate: install, register
          a vCenter, look around. The pictures on this site are taken from a real one on
          every build.</p>
          <div class="btns">
            <a class="btn primary" data-page="quickstart" href="quickstart.html">Install
              it →</a>
            <a class="btn" data-page="about" href="about.html">How it was built</a>
          </div>
        </section>""",
    ),
    Page(
        slug="screencasts",
        title="Live Screencasts",
        blurb="Real sessions against a lab, replayed — not a video, the terminal itself",
        intro="""<p>A picture shows what a screen looks like. These show the <em>rhythm</em>
        of using the tool — a key, the pane that answers, the next key — recorded with
        <a href="https://asciinema.org/" rel="noopener">asciinema</a> against the same lab
        vCenter the rest of the site's pictures are taken from. Nothing here is a video:
        it is the text the terminal received, replayed, so it is sharp at any size and
        every word in it can be selected and copied while it plays. Press play, or scrub
        the bar; <kbd>space</kbd> pauses, <kbd>f</kbd> goes full screen.</p>
        <p>Each is a scripted minute, taken again whenever the tool changes, by
        <code>tools/screencasts.py</code>. Two overviews to start with — one per surface —
        and the same discipline as the captures: every command in them is read-only, and
        the environment they show is a disposable lab.</p>""",
        casts=(
            Cast(
                slug="cast-tui",
                title="The TUI in a minute",
                prose="""The explorer opens on Hosts &amp; Clusters with the inventory as
                vCenter has it. <kbd>V</kbd> swaps the lens to VMs &amp; Folders,
                <kbd>Ctrl+K</kbd> opens the search palette and a VM is found by typing part
                of its name and opened with <kbd>Enter</kbd> — its detail page, with every
                action listed beside it and each one two keystrokes away behind
                <kbd>x</kbd>, none on a bare key. Then the Storage view and a datastore's
                page, the Alarms view, and <kbd>?</kbd> for the help overlay, generated from
                the app's own bindings.""",
                surface="tui",
                file="tui-overview",
                autoplay=True,
            ),
            Cast(
                slug="cast-cli",
                title="The CLI in a minute",
                prose="""The same inventory from the command line: the registered vCenters
                and which one is the default, the hosts, every VM, one search across every
                object type, the datastores with a usage bar each, and vSAN read from its own
                endpoint. The last line is the argument for the whole surface —
                <code>--json</code> on the same command, piped into <code>jq</code>, is the
                same answer as data.""",
                surface="cli",
                file="cli-overview",
                poster="npt:0:12",
            ),
        ),
    ),
    Page(
        slug="quickstart",
        title="Quickstart",
        blurb="Installed, connected and looking at your estate in two minutes",
        intro="""<p>A few commands to a working tool: install it, point it at a vCenter —
        which tests the connection before it saves — and look. Nothing is written to your
        estate by any of them.</p>""",
        cases=(
            Case(
                slug="connect",
                title="Point it at a vCenter",
                prose="""<code>env add</code> takes the connection and <em>tests it before
                saving</em> — there is no way to store an environment that has never
                connected. On the command line it is one line with the host and account; in
                the TUI it is the same fields in a form. The password is read from the
                keyring, an environment variable or a prompt, in that order, and is never
                written to the config file.""",
                tui="env_add_form_filled",
                keys="Ctrl+E",
                command="zcli-vsphere env add cloud --host vcsa.cloud.zpod.io "
                        "--user administrator@cloud.zpod.io --insecure --default",
            ),
            Case(
                slug="registered",
                title="Registered, and the default marked",
                prose="""It connected, so it saved. <code>env list</code> shows every vCenter
                you have registered and which one is the default — the one a command uses when
                no <code>-e</code> names another. Several can be registered; every command
                takes <code>-e</code> to pick one and <code>--all-envs</code> to ask all of
                them at once.""",
                tui="env_manager",
                cli="env-list",
                keys="Ctrl+E",
                command="zcli-vsphere env list",
            ),
            Case(
                slug="look",
                title="Look at it",
                prose="""<code>tui</code> opens the explorer: four hierarchies over the same
                inventory, a detail page on <kbd>Enter</kbd>, and every action behind
                <kbd>x</kbd>. The command line answers the same question in a shape you can
                pipe — <code>ls / --tree</code> draws the very tree the explorer walks, so
                the two are one inventory seen two ways.""",
                tui="explorer_hosts_and_clusters",
                cli="ls-tree",
                keys="tui",
                command="zcli-vsphere ls / --tree",
            ),
        ),
        lead=_reference("install"),
        extra="""
        <section class="ref" id="docker">
          <h3>Or run it in a container</h3>
          <p class="eyebrow">Docker, with your configuration mounted — one alias and it feels installed</p>
          <div class="prose">
            <p>The repository ships a <code>Dockerfile</code>: a small (~93&nbsp;MB, Alpine,
            non-root) image whose entrypoint is the CLI, so <code>docker run zcli-vsphere ls /</code>
            passes the command straight through. The one thing to mount is your
            <strong>configuration directory</strong> — the image points
            <code>ZCLI_VSPHERE_CONFIG_DIR</code> at <code>/config</code>, so a bind mount there
            brings every vCenter you have registered with it: the encrypted store and its key
            sit side by side in that directory.</p>
            <p>Where is that directory? <strong>If zcli-vsphere already runs on this
            host</strong>, <code>zcli-vsphere config path</code> prints exactly where — mount
            the folder on its <code>config</code> line. <strong>If Docker is your only
            copy</strong> — the likely case, having just built the image — there is nothing to
            find yet: mount any directory writable and <code>env add</code> in the container
            creates the store there. The platform default is <code>~/.config/zcli-vsphere</code>
            on Linux and <code>~/Library/Application&nbsp;Support/zcli-vsphere</code> on macOS;
            <code>XDG_CONFIG_HOME</code> moves it on either.</p>
          </div>
          <pre class="term">$ docker build -t zcli-vsphere .

# point Docker at the folder holding config.enc:
#   installed on this host?  `zcli-vsphere config path` prints it
#   Docker only?  pick any dir — `env add` in the container creates it there
$ CFG="$HOME/.config/zcli-vsphere"                       # Linux
# CFG="$HOME/Library/Application Support/zcli-vsphere"   # macOS

$ docker run --rm -it -v "$CFG:/config" zcli-vsphere ls /
$ docker run --rm -it -v "$CFG:/config" zcli-vsphere tui</pre>
          <div class="prose">
            <p><strong>One alias, and it feels installed.</strong> The <strong>log</strong> is
            a separate directory — written inside the container by default, so it is gone with
            <code>--rm</code>. Point <code>ZCLI_VSPHERE_STATE_DIR</code> at the same mount and
            config and log both persist to the one folder you control:</p>
          </div>
          <pre class="term">$ alias zcli='docker run --rm -it \\
    -e ZCLI_VSPHERE_STATE_DIR=/config \\
    -v "$HOME/.config/zcli-vsphere:/config" zcli-vsphere'

$ zcli vm list
$ zcli tui</pre>
          <div class="prose">
            <p>Colours work out of the box — the image declares
            <code>COLORTERM=truecolor</code>, so the theme renders in full rather than the
            sixteen a bare container would quantise it to. Mount <code>:ro</code> to browse
            without letting the container write; drop it so <code>env add</code> persists
            back. The container needs network reach to your vCenter — the default bridge
            usually has it.</p>
          </div>
        </section>
        <section class="ref" id="next">
          <h3>Where to go next</h3>
          <p class="eyebrow">Three ways in, depending on what you came for</p>
          <div class="prose"><ul>
            <li><a data-page="use-cases" href="use-cases.html">Use cases</a> — the tool
              answering a real question, start to finish.</li>
            <li><a data-page="reference" href="reference.html">Reference</a> — every
              feature, with both surfaces pictured.</li>
            <li><a data-page="changelog" href="changelog.html">Changelog</a> — what
              changed in the last release, with pictures of it.</li>
          </ul></div>
        </section>""",
    ),
    Page(
        slug="use-cases",
        title="Use cases",
        blurb="A real question, answered end to end, on both surfaces",
        intro="""<p>Each of these starts where the work actually starts — a ticket, an
        alert, a firewall log with an address in it — and follows it to the answer. They are
        written one at a time, against the lab the pictures are taken in, and every command
        in them is one this tool accepts.</p>
        <p>The pairing is the argument: the pane and the command are one codebase answering
        one question, so you can start in whichever surface suits the moment and finish in
        the other.</p>""",
    ),
    Page(
        slug="gallery",
        title="Gallery",
        blurb="Every capture, grouped and full size",
        intro="""<p>Everything this tool draws, in one place. Every command captured from a
        lab vCenter, and every screen the terminal app renders — grouped so the shape of
        what it does is visible at a glance, and drawn large rather than as thumbnails. The
        pictures are the real ones the tests take on each build, the same captures the rest
        of the site pairs into use cases.</p>""",
    ),
    Page(
        slug="reference",
        title="Reference",
        blurb="Conventions, the keymap, exit codes and the object model",
        cases=(
            Case(
                slug="keys",
                title="What each surface answers to",
                prose="""<kbd>?</kbd> opens the help overlay, grouped by task and generated
                from the application's own bindings. The command line answers
                <code>doctor</code> with everything a bug report needs.""",
                tui="help_overlay",
                cli="doctor",
                keys="?",
                command="zcli-vsphere doctor",
            ),
        ),
        intro="""<p>The parts that are the same everywhere: the global options and how a
        value resolves, how an ambiguous name is refused, what the TUI answers to, what a
        script can branch on, and how the whole thing is put together.</p>""",
        # `install` is not here: it is the first thing a reader needs and it lives on the
        # Quickstart, where they will already be.
        extra=("".join(_reference(name) for name in
                       ("conventions", "identity", "sections", "keymap",
                        "errors", "objects", "colours"))),
    ),
    Page(
        slug="changelog",
        title="Changelog",
        blurb="Every release, and what it looks like",
        intro="""<div class="prose">Each release, newest first: the handful of
        changes worth looking at, shown as captures — both surfaces where a change touched
        both — followed by everything else that went into it. The list is read from
        <code>CHANGELOG.md</code> — the file in the repository is the changelog, and this
        page is that file with the pictures attached.</div>""",
    ),
    Page(
        slug="about",
        title="About",
        blurb="What it is, how it was built, and what it does not promise",
        intro="""<p><strong>zcli-vsphere is a personal tool, built in the open.</strong> It
        exists because the vSphere client answers a question in six clicks that a terminal
        can answer in one line, and because the two surfaces most people reach for — a web
        UI and a pile of PowerCLI — do not agree with each other about anything.</p>""",
        lead="""<div class="disclaimer">
          <p><strong>Disclaimer.</strong> zcli-vsphere is a personal, <strong>vibe-coded</strong>
          tool — nearly every line was written by an AI assistant under human direction. It is
          provided <strong>as is</strong>, under the MIT licence, <strong>without warranty of
          any kind</strong>, express or implied. It talks to live vCenters and can change and
          destroy real infrastructure: <strong>you use it entirely at your own risk, and you
          alone are responsible and liable for whatever it does to the systems you point it
          at.</strong> Run it somewhere that does not matter before anything that does.</p>
        </div>""",
        extra="""
        <section class="ref" id="vibe">
          <h3>It was written with an AI assistant, on purpose and in the open</h3>
          <p class="eyebrow">Vibe-coded, and then held to account</p>
          <div class="prose">
          <p>Nearly every line of this tool was written by a large language model working
          against a human&#x27;s direction, review and lab. That is worth saying plainly
          rather than leaving for somebody to notice in the commit log: it changes what you
          should trust and what you should check.</p>
          <p><strong>What that buys.</strong> The pace, and the parts nobody funds — a test
          suite whose real, current count is on the <a data-page="verification"
          href="verification.html">verification page</a> rather than typed here to go stale,
          a design specification the code is checked against, a build book that records the
          reasoning behind decisions, a website regenerated from the repository on every
          change, and screenshots taken from a real vCenter rather than drawn.
          Consistency at that scale is exactly what an assistant is good at, and it is
          usually the first thing a side project drops.</p>
          <p><strong>What it does not buy.</strong> Judgement about your estate. The guards
          in this tool are real and tested — nothing destructive runs without a confirmation
          that names what will happen, reverting a snapshot makes you type its name, and
          removing a datastore refuses while anything is registered on it — but they were
          written by the same
          process that wrote the rest, and no amount of tests makes a tool responsible for
          the machine it is pointed at.</p>
          <p><strong>How it is checked.</strong> Three tiers: unit tests that need no
          vCenter, contract tests that drive both surfaces against a recorded estate, and a
          live tier that runs against a real lab. Both surfaces are compared to each other
          by tests rather than by anybody remembering. The <a data-page="verification"
          href="verification.html">verification page</a> is the honest version of this
          paragraph.</p>
          </div>
        </section>
        <section class="ref" id="read-first">
          <h3>Read first, write deliberately</h3>
          <p class="eyebrow">Why there are fewer commands than there could be</p>
          <div class="prose">
          <p>This began as a read-only tool. The operations that change state arrived one at
          a time, each for a task somebody actually had, and there are now more of them than
          that original scope implied — enough that the line is worth stating rather than
          left to move quietly. It will not be extended towards completeness: a write path
          keeps its value while its edges are known, and the absence of a bulk snapshot
          delete — you name the one you mean, and reverting makes you type it — is the shape
          of that decision rather than an unfinished corner.</p>
          <p>Two things follow, and neither is a disclaimer. A confirmation prevents a slip,
          not a misunderstanding: what this tool shortens is the distance to the API call,
          never its consequences on the other side, and an operator running a destructive
          command should be able to say what it will do to the objects underneath before it
          runs. And it is worth running somewhere that does not matter first.</p>
          </div>
        </section>
        <section class="ref" id="fine-print">
          <h3>The fine print</h3>
          <p class="eyebrow">Read this before pointing it at production</p>
          <div class="prose"><ul>
            <li><strong>No warranty, no liability.</strong> MIT licensed, offered as-is,
              with no warranty of any kind — you use it at your own risk and are responsible
              and liable for what it does to your estate. It is used daily against nested
              labs and a small production estate; yours is not either of those.</li>
            <li><strong>Read first, write deliberately.</strong> It began read-only. Every
              command that changes something was added one at a time, each with a
              confirmation that says what it does rather than asking whether you are
              sure.</li>
            <li><strong>Windows is untested.</strong> Development and testing are on Linux
              and macOS. Nothing is known to be broken; nothing has been run there.</li>
            <li><strong><a href="https://www.virten.net" rel="noopener">virten.net</a> is
              credited.</strong> The update check reads two release feeds maintained there
              as a community effort — the only machine-readable index of VMware build
              numbers there is, and the reason that feature can exist at all.</li>
            <li><strong>zcli-vsphere is MIT; what it borrows keeps its own licence.</strong>
              Every picture on this site, in the README and in an <code>--svg</code> carries a
              9 KB subset of <a href="https://github.com/subframe7536/maple-font"
              rel="noopener">Maple Mono NF</a>, under the SIL Open Font License 1.1, whose
              object icons are <a href="https://fontawesome.com" rel="noopener">Font
              Awesome</a>'s by way of <a href="https://www.nerdfonts.com" rel="noopener">Nerd
              Fonts</a>, under CC BY 4.0; <a href="https://github.com/tsugliani/zcli-vsphere/blob/main/zcli_vsphere/assets/FONT-LICENSE.txt"
              rel="noopener">its licence</a> ships beside it. The recordings here play in
              <a href="https://github.com/asciinema/asciinema-player"
              rel="noopener">asciinema-player</a>, under Apache 2.0. The full list is in the
              <a href="https://github.com/tsugliani/zcli-vsphere#license"
              rel="noopener">README's License section</a>.</li>
            <li><strong>VMware, vSphere, vCenter and ESXi</strong> are trademarks of
              Broadcom. This project is not affiliated with or endorsed by them.</li>
          </ul></div>
        </section>""",
    ),
)


# The reference's chapters: one page each, every subsection on it, both surfaces
# pictured. They were a topic apiece with a page per subsection — ninety pages, and
# a rail nobody could hold in their head. A chapter is what a reference is read in.
CHAPTER_PAGES: tuple[Page, ...] = (
    Page(
        slug="search",
        title="Finding things",
        blurb="ls · find · related · inspect · index — by name, address, MAC or guest hostname",
        intro="""<p>The lookup an incident starts with. What you have in your hand is an
        address off a firewall log or a MAC off a switch port, and neither is the name of
        anything — so both are searched, along with the name and the guest hostname. The
        inventory path never is: a folder name is not the object you are looking for.</p>""",
        cases=(
            Case(
                slug="search",
                title="One search over every object type",
                prose="""<kbd>Ctrl+K</kbd> searches everything and groups the answer by
                type; <code>find</code> does the same and takes <code>--type</code> to
                narrow it. Both match on name, address, MAC and guest hostname.""",
                tui="palette_groups_every_type",
                cli="find",
                keys="Ctrl+K",
                command="zcli-vsphere -e zcli-qa find zbox",
            ),
            Case(
                slug="by-address",
                title="By address or MAC",
                prose="""A partial MAC works — the last three octets are what a switch port
                shows you — and so does a partial address.""",
                tui="palette_finds_a_mac_address",
                cli="find-mac",
                keys="Ctrl+K",
                command="zcli-vsphere find 00:50:56:97:7e:af",
                note="""Both halves search for the same adapter. MACs are not on the rows a
                collector hands back, so the first MAC-shaped query builds an index of them
                and the rest are answered from it.""",
            ),
        ),
    ),
    Page(
        slug="objects",
        title="Objects and their pages",
        blurb="info — every section it shows, for every type of object",
        intro="""<p>A detail page and <code>info</code> carry the same sections. On the
        command line they are filterable — <code>--section ?</code> lists what an object
        has, <code>-s "a, b"</code> picks — and <code>--json</code> carries the same
        sections as data.</p>""",
        cases=(
            Case(
                slug="vm",
                title="A virtual machine",
                prose="""Identity, live utilisation, VMware Tools with every address the
                guest admits to, resources, network cards, storage, guest filesystems and
                OVF properties.""",
                tui="detail_screen_vm",
                cli="vm-info",
                keys="Enter on a VM",
                command='zcli-vsphere vm info zbox-35 -s "identity, utilisation, vmware-tools"',
            ),
            Case(
                slug="host",
                title="A host",
                prose="""State, hardware, load and a maintenance-mode pre-flight, then the
                configuration: switch topology, physical NICs, VMkernel ports, storage
                adapters and storage devices.""",
                tui="vcenter_detail",
                cli="host-info",
                keys="Enter on a host",
                command='zcli-vsphere host info esxi11.zcli-qa.zpod.io -s "state, hardware, load"',
            ),
            Case(
                slug="host-storage",
                title="A host's storage devices",
                prose="""Which of twenty-six identical drives are in use, and by what. The
                claims come from the host's own configuration; a device nothing mounted
                accounts for is checked against the partition table, so a detached
                datastore reads <em>vmfs unmounted</em> rather than <em>none</em>.""",
                cli="host-storage",
                command="zcli-vsphere host info esxi11.zcli-qa.zpod.io -s storage-devices",
                note="""<em>none</em> is what somebody reads immediately before
                reformatting a disk, which is why the unmounted case is orange.""",
            ),
            Case(
                slug="host-settings",
                title="A host's advanced settings",
                prose="""<code>esxcli system settings advanced list</code> without an ssh
                session, and the audit it exists for. Every value is drawn beside the
                <em>default</em> the host declares for it, which is the only way a thousand
                rows answer anything: <code>--changed</code> is then the fifteen somebody
                moved, and <code>--filter Mem.Share</code> is the page-sharing family you
                came to check across a cluster.<br><br>Writing one is
                <code>host settings set</code>, and the value is typed for you from the
                key's declared type — a <code>long</code> option handed the string
                <code>"60"</code> is refused by vCenter with a fault that names nothing.
                Out of range is refused here, with the range. There is no
                <code>add</code> and no <code>rm</code>: the catalogue is fixed by the ESXi
                build.""",
                cli="host-settings-mem",
                tui="detail_screen_host_maintenance",
                command="zcli-vsphere host settings list esxi11.zcli-qa.zpod.io --filter Mem.Share",
                note="The host page carries the same answer as its ADVANCED SETTINGS "
                     "section — the changed ones, each beside what it was.",
            ),
            Case(
                slug="host-network",
                title="A host's network",
                prose="""The switch topology with the uplinks joined to their portgroups,
                then every VMkernel port with the services it carries.""",
                cli="host-network",
                command='zcli-vsphere host info esxi11.zcli-qa.zpod.io -s "network-topology, vmkernel-ports"',
            ),
            Case(
                slug="datastore",
                title="A datastore",
                prose="""Capacity, what is attached, where the space actually went, and —
                on vSAN — the health, the partition state and whether anything is
                resyncing.""",
                tui="detail_screen_datastore",
                cli="ds-info",
                keys="Enter on a datastore",
                command="zcli-vsphere datastore info NFS-01",
            ),
            Case(
                slug="inspect",
                title="The raw object",
                prose="""When the shaped views have not answered it: the VMODL type, every
                property with its declared type and live value, <code>--methods</code> for
                the signatures and the privilege each needs, <code>--path</code> to
                descend.""",
                cli="inspect",
                keys="x  i",
                command="zcli-vsphere inspect esxi11.zcli-qa.zpod.io",
            ),
        ),
    ),
    Page(
        slug="activity",
        title="Tasks, events and alarms",
        blurb="task · event · alarm — what happened, on one object or on the whole vCenter",
        intro="""<p>The question after <em>why is it like that</em>. Both surfaces read the
        newest end of vCenter's history — which sounds obvious and was wrong for months,
        until a live test read the dates.</p>""",
        cases=(
            Case(
                slug="events",
                title="Events",
                prose="""Newest first, wrapped rather than cut, and filterable. The pane
                reads a hundred to begin with and pages as you scroll; the command takes
                <code>-n</code>, which pages past the thousand vCenter allows in one
                read.""",
                tui="events_pane_filtered",
                cli="events",
                keys="v",
                command="zcli-vsphere event esxi11.zcli-qa.zpod.io -n 8",
            ),
            Case(
                slug="tasks",
                title="Tasks",
                prose="""What the vCenter is doing, pushed as it happens in the TUI and
                printed for one object or the whole environment on the command line. A
                failed task's fault message wraps rather than being cut at forty
                characters.""",
                tui="task_pane",
                cli="tasks",
                keys="Tab to Tasks",
                command="zcli-vsphere task -n 8",
            ),
        ),
    ),
    Page(
        slug="vm",
        title="Virtual machines",
        blurb="vm — power, devices, migration, the guest, and everything else under one noun",
        intro="""<p>Every action in the TUI has a command behind it, and a test fails the
        build if one appears without. The reverse is not a rule: the CLI goes deeper in
        places, because an operation that wants a form and a confirmation is a different
        thing from a flag on a command you already run in a loop.</p>""",
        cases=(
            Case(
                slug="actions",
                title="The actions pane",
                prose="""<kbd>x</kbd> on any object. Availability is shown rather than
                hidden — an action that needs the VM off says so instead of quietly doing
                nothing — and the destructive ones state the consequence.""",
                tui="detail_screen_vapp",
                keys="x",
                command="zcli-vsphere vm on · off · shutdown · restart · reset",
            ),
            Case(
                slug="nics",
                title="Which network each leg is on",
                prose="""<kbd>x</kbd> <kbd>w</kbd> lists every adapter with its MAC and
                portgroup, then the portgroups that VM's <em>host</em> can see — a list you
                type at, with a green dot on the one it is on now. The command prints the
                same list.""",
                cli="nic-targets",
                keys="x  w",
                command="zcli-vsphere vm net targets zbox-35",
                note="""Not every network in the vCenter: a portgroup on a switch this host
                is not attached to is accepted by <code>ReconfigVM_Task</code> and then
                leaves the guest on a network with no uplink.""",
            ),
            Case(
                slug="updates",
                title="What is behind",
                prose="""Every host and vCenter against <em>its own</em> release line —
                7.0 U3w for a 7.0 host, never 8.0. Information only: there is no
                <code>--apply</code>, because this tool does not upgrade a vCenter and a
                screen that offered to would be lying.""",
                tui="host_detail_update_block",
                cli="updates-two",
                keys="x  u",
                command='zcli-vsphere -e "zcli-qa, cloud" env version',
            ),
        ),
    ),
    Page(
        slug="templates",
        title="Templates and deployment",
        blurb="template — a catalogue of OVAs, synced and deployed with the answers filled in",
        intro="""<p>Your own list of OVA URLs with the property values you always use, so a
        deployment is a name and a placement rather than a form.</p>""",
        cases=(
            Case(
                slug="catalog",
                title="The catalogue",
                prose="""What is catalogued, what is synced into this vCenter, and what is
                stale — in one table rather than two screens.""",
                tui="template_catalog_pair",
                keys="Ctrl+T",
                command="zcli-vsphere template list",
            ),
            Case(
                slug="deploy",
                title="Deploying",
                prose="""The wizard fills its defaults from the template's own settings and
                says what each choice costs; the command takes the same answers as
                flags.""",
                tui="deploy_wizard",
                keys="x  D",
                command="zcli-vsphere vm deploy zbox --name lab-01 --wait-for-ip",
            ),
        ),
    ),
    Page(
        slug="automate",
        title="Scripting it",
        blurb="--json everywhere, exit codes that mean something, and the log",
        intro="""<p>Everything the TUI does has a command behind it, and everything a
        command prints has a machine-readable form. What follows is how to shape it, how
        to branch on it, and what to send when it went wrong on somebody else's
        machine.</p>""",
        cases=(
            Case(
                slug="shape",
                title="Shape it, then pipe it",
                prose="""The same three controls wherever they appear —
                <code>--filter</code>, <code>--sort</code>, <code>--limit</code> — and
                <code>--json</code> on everything, carrying both identifiers because a
                name is not unique in vSphere.""",
                tui="every_pane_has_a_picture[app.FilterScreen]",
                cli="vm-list",
                keys="/",
                command="zcli-vsphere vm list --limit 8",
            ),
            Case(
                slug="refuse",
                title="And when it cannot answer",
                prose="""An unknown value is refused with what was on offer rather than
                dropped: a table that succeeded with a column missing is read as an
                answer. Exit 2 is usage, and a script can branch on it.""",
                tui="every_pane_has_a_picture[detail.ConfirmActionScreen]",
                cli="refused",
                command="zcli-vsphere vm info zbox-35 --section nope",
            ),
        ),
    ),
    Page(
        slug="env",
        title="Environments and config",
        blurb="env · config · doctor — several vCenters, one at a time or all at once",
        intro="""<p>An environment is a host, an account and where the password lives. It is
        tested before it is saved, kept in the keyring rather than the config file, and
        every command takes <code>-e</code> to pick one or <code>--all-envs</code> to ask
        every one of them.</p>""",
    ),
    Page(
        slug="storage",
        title="Storage",
        blurb="datastore — clusters, files, what is on them and where the space went",
        intro="""<p>Where a VM&#x27;s disks are, how full the datastore is, which hosts can
        see it, and what would happen if you moved it. Mounting a share is here too, and so
        is removing one — guarded rather than refused.</p>""",
    ),
    Page(
        slug="hosts",
        title="Hosts, clusters and pools",
        blurb="host · cluster · pool — what is running where, and how much room is left",
        intro="""<p>Three nouns and one question. A host is where a VM actually runs, a
        cluster is the set of hosts DRS and HA move things between, and a resource pool is
        how that capacity is divided up — and the reason to look at any of them is usually
        the same one: something is slow, or something needs somewhere to go.</p>
        <p>Every listing here is measured rather than nominal. A host&#x27;s memory column is
        what is <em>consumed</em>, not what is configured; a cluster&#x27;s capacity is what
        is left after HA has reserved what it needs; and a pool&#x27;s shares are shown
        beside the limits that make them matter. <code>host maintenance enter</code> is the
        one command here that moves other people&#x27;s workloads, and it says what it would
        move before it moves anything.</p>""",
        cases=(
            Case(
                slug="cluster",
                title="A cluster, and what is left in it",
                prose="""Capacity, utilisation, DRS, HA, then a line per host — in that
                order, because the question that brings anybody here is whether one more
                workload fits and what happens when a host goes. The HA marks in the per-host
                table say which host is the primary; the uptime column is the other figure
                worth reading before a Friday evening.""",
                tui="detail_screen_cluster",
                cli="cluster-info",
                keys="Enter on a cluster",
                command="zcli-vsphere cluster info mgmt-domain-cl01",
            ),
            Case(
                slug="hostlist",
                title="Hosts, with what is behind them",
                prose="""Status as a glyph and a colour — connected, in maintenance, not
                responding — then CPU and memory as bars over the figures, the VM count, the
                build, and how long it has been up. A host that is behind on patches is
                marked in the version column rather than in a report nobody runs.""",
                tui="host_list_marks_what_is_behind",
                cli="host-list",
                keys="2",
                command="zcli-vsphere host list",
            ),
            Case(
                slug="pool",
                title="Resource pools",
                prose="""Shares, reservations and limits, beside what the pool is actually
                using. A pool with a limit it is pressed against is the answer to a question
                that usually gets asked about the host instead.""",
                tui="detail_screen_resource_pool",
                cli="pool-info",
                keys="Enter on a pool",
                command="zcli-vsphere pool info Resources",
            ),
        ),
    ),
    Page(
        slug="organise",
        title="Folders, vApps and tags",
        blurb="folder · vapp · tag — how an estate is arranged, and the guards on removing it",
        intro="""<p>None of these run anything. They are how an estate is arranged so that
        the things that <em>do</em> run can be found: a folder is where a VM sits in the
        inventory, a vApp is a set of VMs with a start order, and a tag is a label that
        crosses all of it — the only one of the three a VM can have several of.</p>
        <p>All three can be removed, and all three are guarded, because the damage each does
        is different. A folder is removed only when it is empty — vCenter&#x27;s own destroy
        takes everything underneath it and asks nothing. A vApp asks you to type its name,
        because destroying one destroys the VMs in it. A tag is the harmless one, and the
        confirmation says how many objects it is attached to.</p>""",
        cases=(
            Case(
                slug="folders",
                title="Folders, and what is in them",
                prose="""The children column is the whole guard: <code>folder rm</code>
                refuses anything with a VM, a template, a vApp or another folder in it, and
                names what it found. This tool creates folders — <code>vm deploy</code> and
                <code>template sync</code> both do, when the path does not exist — so it had
                better be able to remove the ones it left behind.""",
                cli="folder-list",
                command="zcli-vsphere folder list",
                tui="explorer_vms_and_folders",
                keys="1",
            ),
            Case(
                slug="folder-rm",
                title="Removing one, as a plan",
                prose="""A glob is checked in full before anything is asked of vCenter: one
                folder in the match with something in it refuses the whole run rather than
                removing the empty ones and stopping half way. There is no
                <code>--force</code> and no <code>--recursive</code>, and a test asserts
                that neither has appeared.""",
                cli="folder-rm-plan",
                command="zcli-vsphere --dry-run folder rm /mgmt-domain-dc01/vm/lab-staging",
            ),
            Case(
                slug="vapps",
                title="vApps",
                prose="""A container with a start order, which is why powering one on is not
                the same as powering on the VMs in it. The page reads the entity config
                vCenter keeps — order, start action, the Tools wait — and
                <code>vapp rm</code> asks you to type the name, because destroying the
                container destroys what is in it.""",
                tui="detail_screen_vapp",
                cli="vapp-info",
                keys="Enter on a vApp",
                command="zcli-vsphere vapp info zbox-lab",
            ),
        ),
    ),
    Page(
        slug="vsan",
        title="vSAN, decoded",
        blurb="What a policy does not say, measured — and OSA against ESA",
        intro="""<p>vSAN is the one datastore where <em>what a VM costs</em> and <em>what a
        VM is worth</em> are different numbers, and where the policy that decides both may
        not tell you what it chose. This chapter is what this tool can work out from the
        API it speaks, and where the line is.</p>""",
        cases=(
            Case(
                slug="vsan-datastore",
                title="The three questions before touching a vSAN cluster",
                prose="""Health, membership and resync — and two of them turn out not to
                need the vSAN Management SDK at all. <code>QueryHostStatus</code> per host
                gives health, the master/backup/agent role and, the useful part, how many
                members <em>that host</em> can see; <code>QuerySyncingVsanObjects</code>
                gives the resync queue. Membership is checked even when it passes: a
                partition halves your availability while every VM keeps running.""",
                tui="detail_screen_vsan_datastore",
                cli="ds-vsan",
                command="zcli-vsphere datastore info mgmt-domain-cl01-ds-vsan01 -s vsan",
            ),
            Case(
                slug="vsan-cluster-esa",
                title="The cluster's storage on demand — ESA storage pools",
                prose="""That datastore view is per host and SDK-free; the cluster-wide
                picture — the Skyline health rollup, raw capacity, the resync queue and
                every physical disk by tier — is the <code>vsan</code> group, which does
                ask the vSAN management endpoint. The same summary is a VSAN section on the
                cluster page, drawn from one function, so <code>cluster info</code> carries
                it too and the two surfaces cannot disagree. On ESA the disks come back as
                one storage pool per host. The API version is negotiated rather than
                defaulted, so the same code reaches vSAN 7.0u3 through 9.x.""",
                tui="detail_screen_cluster_vsan_esa",
                cli="vsan-disks",
                command="zcli-vsphere vsan disks",
            ),
            Case(
                slug="vsan-cluster-osa",
                title="The same on OSA, where a disk has failed",
                prose="""OSA is disk groups — a cache SSD in front of capacity disks — not
                storage pools, and one <code>QueryVsanManagedDisks</code> call returns
                whichever the host runs, so <code>vsan disks</code> reads both and names the
                architecture from the disks it actually got, never from a container that
                comes back empty. This cluster's Physical-disk check is red because a
                capacity disk is absent. Rendered from an <em>anonymised</em> capture of a
                production OSA cluster: the host names and disk serials never leave it, and
                the offline tests replay the same capture so both architectures are proven
                with no lab in reach.""",
                tui="detail_screen_cluster_vsan_osa",
                cli="vsan-disks-osa",
                command="zcli-vsphere vsan disks",
            ),
            Case(
                slug="vsan-cost",
                title="What a VM's disks actually cost, and what that buys",
                prose="""A 50 GB thick disk occupying 78.5 GB is not a bug and not a full
                disk: it is erasure coding, and the ratio between the two numbers is the
                only place the scheme is written down when the policy is auto-managed. The
                page divides it back out — so <code>written</code> is the guest's view
                again — names the scheme it is consistent with, and says what that
                survives.""",
                tui="detail_screen_vm",
                cli="vm-storage",
                command='zcli-vsphere vm info zbox-35 -s "storage, guest-filesystems"',
            ),
        ),
        extra="""
        <section class="ref" id="vsan-raid">
          <h3>RAID on vSAN is across <em>hosts</em>, not disks</h3>
          <p class="eyebrow">Which is what the (2+1) in RAID-5 (2+1) is counting</p>
          <div class="prose">
          <p>Parity rotates exactly as it does in classic RAID-5 — no dedicated parity
          member, every component carrying a mix. What differs is the members: vSAN stripes
          an object across <em>fault domains</em>, which on an ordinary cluster means hosts.
          <code>(2+1)</code> is the stripe width: two data fragments and one parity
          fragment, on three different hosts. Lose any one of them and the missing fragment
          is rebuilt from the other two.</p>
          <p>The capacity cost is just that ratio, and it is the number this tool measures
          off a thick disk:</p>
          </div>
          <div class="cmds"><table><tbody>
          <tr><td>RAID-1 · 2 copies</td><td><b>2.0×</b> · survives 1 host · needs 3</td></tr>
          <tr><td>RAID-1 · 3 copies</td><td><b>3.0×</b> · survives 2 hosts · needs 5</td></tr>
          <tr><td>RAID-5 (2+1)</td><td><b>1.5×</b> · survives 1 host · needs 3 — ESA only</td></tr>
          <tr><td>RAID-5 (3+1)</td><td><b>1.33×</b> · survives 1 host · needs 4 — the OSA RAID-5</td></tr>
          <tr><td>RAID-5 (4+1)</td><td><b>1.25×</b> · survives 1 host · needs 6</td></tr>
          <tr><td>RAID-6 (4+2)</td><td><b>1.5×</b> · survives 2 hosts · needs 6</td></tr>
          </tbody></table></div>
          <p class="note">Two schemes cost 1.5×, and no measurement can tell them apart —
          so the host count does: a cluster of three cannot be running RAID-6. Where the
          number matches nothing in the table within a tenth, the page says so rather than
          naming the nearest, because naming the wrong scheme is worse than naming none.</p>
        </section>

        <section class="ref" id="vsan-osa-esa">
          <h3>OSA and ESA are two different products wearing one name</h3>
          <p class="eyebrow">And the difference decides what your data costs</p>
          <div class="cmds"><table><tbody>
          <tr><td>devices</td><td><b>OSA</b> disk groups — one cache device in front of up to seven capacity devices, up to five groups per host. <b>ESA</b> one storage pool of NVMe: every device serves reads and writes, and there is no cache tier to lose.</td></tr>
          <tr><td>a device failing</td><td><b>OSA</b> a dead cache device takes its whole disk group with it. <b>ESA</b> a dead device is a dead device.</td></tr>
          <tr><td>erasure coding</td><td><b>OSA</b> all-flash only, and it costs write performance — which is why most OSA clusters mirror. <b>ESA</b> RAID-5/6 at close to mirror performance, so it is the default rather than the exception.</td></tr>
          <tr><td>the small cluster</td><td><b>OSA</b> RAID-5 needs four hosts (3+1). <b>ESA</b> RAID-5 (2+1) works on three, which is the whole reason a three-host lab is at 1.5× rather than 2×. ESA's wider RAID-5 (4+1) needs six hosts, not five.</td></tr>
          <tr><td>compression</td><td><b>OSA</b> per disk group, and dedup-and-compression is all or nothing across the group. <b>ESA</b> per object, always on, and applied before the data is written rather than after.</td></tr>
          <tr><td>the write path</td><td><b>OSA</b> write buffer on the cache device, destaged to capacity. <b>ESA</b> a small mirrored <em>performance leg</em> — a durable log — in front of the capacity leg, which is where a little of the overhead beyond the RAID ratio comes from.</td></tr>
          <tr><td>policy</td><td><b>OSA</b> the policy states FTT and the replica preference, and this tool reads them. <b>ESA</b> may delegate both to the cluster with a single <code>autoManagedRAID</code> rule — the case this chapter exists for.</td></tr>
          </tbody></table></div>
          <p class="note">The tool reports which architecture a cluster is on from
          <code>vsanConfigInfo</code>, on the datastore's own page: <em>ESA (express
          storage)</em> or <em>OSA (original)</em>. It also decides how capacity is
          counted — ESA claims every device into one pool and has no cache tier to exclude,
          which is why the disk-balance table is headed <em>storage pool</em> there and
          <em>disk group</em> on OSA.</p>
        </section>

        <section class="ref" id="vsan-measured">
          <h3>Why it is measured, and where the measurement stops</h3>
          <p class="eyebrow">The honest version</p>
          <div class="prose">
          <p>A thick object is fully allocated, so what it occupies over what it was given
          <em>is</em> the factor. That is the whole method, and it is why the page can name
          a scheme that no policy on the cluster states.</p>
          <p><strong>A thin disk cannot be measured this way.</strong> Its occupancy is the
          fill and the factor multiplied together, and no arithmetic separates them — so
          the page says that rather than guessing.</p>
          <p><strong>The measurement is a little above the ratio.</strong> A 50 GB thick
          disk under RAID-5 (2+1) measured 1.57× rather than 1.50× on the lab these
          pictures come from: about 3.5 GB beside the data, which is ESA's mirrored log and
          per-object metadata. Whether that is a constant or proportional is not settled by
          two VMs of the same size, and <code>vsan capacity</code> reports the cluster's
          physical use after dedup and compression without breaking it down per object —
          hence a window rather than a claim.</p>
          <p><strong>What is not here.</strong> Per-object placement and per-object
          compliance. The health check catalogue is on <code>vsan health</code> and the
          dedup and compression savings on <code>vsan capacity</code>, both read from the
          vSAN Management API since 0.3.17; the per-object views are what the vSphere
          client still has over this page, and the page says so rather than approximating
          them.</p>
          </div>
        </section>

        <section class="ref" id="vsan-files">
          <h3>Putting a file on a vSAN datastore</h3>
          <p class="eyebrow">The root holds objects; a file needs a folder</p>
          <div class="prose">
          <p>Uploading to the root of a vSAN datastore does not work, and it fails in the
          most expensive way: vCenter accepts the request, takes the whole transfer, and
          then answers <code>HTTP 500</code> with an empty body. Broadcom&#x27;s own
          procedure starts by selecting a folder — <em>&quot;You must upload a vmdk file to
          virtual machine home folder&quot;</em> — because every folder on vSAN is its own
          object, and a file beside them belongs to none of them. It also inherits the
          datastore&#x27;s default storage policy rather than any policy it had before —
          which is the sentence the tool&#x27;s refusal used to carry and this page carries
          instead, because a refusal is read in a hurry.</p>
          <p>So the sequence is a directory first, then the file into it. Both spellings of
          the target work, and the file keeps its own name when the target is a
          folder:</p>
          <pre class="term">$ zcli-vsphere datastore files mkdir mgmt-domain-cl01-ds-vsan01:/ISOS
   <span class="g">✓</span> created     mgmt-domain-cl01-ds-vsan01:/ISOS

$ zcli-vsphere datastore files upload ./zbox-13.6.ova mgmt-domain-cl01-ds-vsan01:/ISOS/
   upload     <span class="g">━━━━━━━━━━━━━━━━━━━━━━━━━━━━</span> 100%  zbox-13.6.ova  1003 MB
   <span class="g">✓</span> wrote       mgmt-domain-cl01-ds-vsan01:/ISOS/zbox-13.6.ova   1003 MB

$ zcli-vsphere datastore files upload ./zbox-13.6.ova mgmt-domain-cl01-ds-vsan01:/plop
   <span class="r">✗ usage</span>  vSAN does not allow uploading to the root directory
           fix: zcli-vsphere datastore files mkdir mgmt-domain-cl01-ds-vsan01:/ISOS</pre>
          <p class="aside">The refusal happens before a byte leaves, because the
          datastore&#x27;s type is on its row and the target&#x27;s parent is either the root
          or it is not. The dry run refuses the same thing rather than printing a plan for a
          transfer that cannot work.</p>
          </div>
        </section>

        <section class="ref" id="vsan-sources">
          <h3>Sources</h3>
          <p class="eyebrow">The numbers above are Broadcom's; the measurements are this lab's</p>
          <div class="prose"><ul>
            <li><a rel="noopener" href="https://techdocs.broadcom.com/us/en/vmware-cis/vcf/vcf-9-0-and-later/9-1/vsan-deployment-administration-and-monitoring/administering-vmware-vsan/increasing-space-efficiency-in-a-vsan-cluster/using-raid-5-6-erasure-coding-in-vsan-cluster.html">Selecting
              the best RAID configuration for a vSAN storage cluster</a> — where the
              placement schemes, their overheads and their host minimums come from:
              RAID-5 (2+1) at 1.5× on three hosts, RAID-5 (4+1) at 1.25× on <em>six</em>,
              RAID-6 (4+2) at 1.5× on six.</li>
            <li><a rel="noopener" href="https://techdocs.broadcom.com/us/en/vmware-cis/vsan/vsan/8-0/vsan-administration/using-vsan-policies/about-the-vsan-default-storage-policy.html">What
              are vSAN default storage policies</a> — auto-policy management, and the
              <code>ClusterName - Optimal Datastore Default Policy</code> name this chapter
              is about. Note what it does <em>not</em> publish: a table mapping cluster size
              to the scheme it picks. That is the gap the measurement fills.</li>
            <li><a rel="noopener" href="https://techdocs.broadcom.com/us/en/vmware-cis/vsan/vsan/8-0/vsan-administration/device-management-in-a-vsan-cluster/managing-storage-devices-in-vsan-cluster/create-a-disk-group-or-storage-pool-in-vsan-cluster.html">Create
              a disk group or storage pool</a> — one storage pool per host on ESA whatever
              the device count, against OSA's cache device in front of capacity devices.</li>
            <li><a rel="noopener" href="https://techdocs.broadcom.com/us/en/vmware-cis/vcf/vcf-9-0-and-later/9-0/vsan-deployment-administration-and-monitoring/administering-vmware-vsan/configuring-and-managing-a-vsan-cluster/upload-files-or-folders-to-vsan-datastores.html">Upload
              files or folders to vSAN datastores</a> — the procedure that selects a folder
              first, the sentence this tool quotes when it refuses an upload to the root,
              and the note that an uploaded vmdk inherits the datastore&#x27;s default
              policy rather than the one it came with.</li>
            <li><a rel="noopener" href="https://techdocs.broadcom.com/us/en/vmware-cis/vsan/vsan/8-0/planning-and-deployment/designing-and-sizing-a-virtual-san-cluster/designing-and-sizing-virtual-san-hosts.html">Designing
              and sizing vSAN hosts</a> — the failure-domain difference: a disk group is
              lost with its cache device, and ESA's pool has no such single point.</li>
          </ul>
          <p>Where a document and this lab disagree, both are stated. Broadcom's own pages
          differ on whether auto-policy will choose RAID-5 on a three-host cluster; the
          cluster these pictures come from has three hosts, an auto-managed policy, and a
          measured 1.57× — which is RAID-5 (2+1) and not mirroring.</p>
          </div>
        </section>""",
    ),
    Page(
        slug="network",
        title="Networking",
        blurb="network — switches, portgroups, VLANs, uplinks and what a VM is attached to",
        intro="""<p>Type comes from the object&#x27;s class, never its name: a real estate
        has a distributed portgroup called <code>VM Network</code>, and any check keying off
        that name is wrong on the first vCenter it meets.</p>
        <p>A portgroup hangs off a switch, and there are two kinds. A <strong>distributed
        switch</strong> is one object across every host that joins it: it has a version, it
        can be upgraded, and its MTU, discovery protocol and Network I/O Control settings
        apply everywhere. A <strong>standard vSwitch</strong> is one host&#x27;s own —
        vCenter has no managed object for it at all, it is a stanza in each host&#x27;s
        network config — so it exists once per host, has no version, and carries the
        security and teaming policy that <em>that host</em> applies. Two pages, not one page
        with half its rows blank.</p>""",
        cases=(
            Case(
                slug="tree",
                title="Portgroups, under the switch they are on",
                prose="""<code>--tree</code> groups the listing the way the estate is built:
                every portgroup under its switch, both kinds of switch as parents, and
                anything orphaned at the end. The switch rows are drawn through the
                portgroup&#x27;s own columns — a table has one header row, and what a switch
                does not have, the column says it does not have.""",
                cli="net-tree",
                tui="the_network_view_groups_portgroups_under_their_switch",
                keys="2",
                command="zcli-vsphere network list --tree",
            ),
            Case(
                slug="vds",
                title="A distributed switch, and whether it is current",
                prose="""Version first, because it is the first thing anybody asks a switch,
                and an <code>↑</code> beside it when vCenter offers a newer one — the same
                mark a host behind on builds carries. The answer comes from
                <code>QueryAvailableDvsSpec</code>, which is the list the client&#x27;s own
                <em>New Distributed Switch</em> wizard offers, so it cannot go stale the way
                a table of versions written into a tool does.""",
                cli="vds-info",
                tui="detail_screen_distributed_switch",
                keys="Enter on a switch",
                command="zcli-vsphere network vds info mgmt-domain-cl01-vds01",
                note="MTU, uplinks, LLDP, NIOC and the health checks — all set once, for every host.",
            ),
            Case(
                slug="vswitch",
                title="A standard vSwitch, which is one host's",
                prose="""No version and no upgrade, because it has neither. What it does have
                — and what differs between two hosts running &quot;the same&quot;
                <code>vSwitch0</code> — is the security policy, the teaming policy and the
                uplinks, so that is what the page shows. A switch with no physical uplinks
                says so in words: an isolated vSwitch is how a lab network with no physical
                path is built on purpose, and a dash reads as missing data.""",
                cli="vss-info",
                tui="detail_screen_standard_switch",
                keys="Enter on a vSwitch",
                command=("zcli-vsphere network vss info "
                         "/mgmt-domain-dc01/host/mgmt-domain-cl01/esxi11.zcli-qa.zpod.io/vSwitch-lab"),
            ),
        ),
    ),
    Page(
        slug="tui",
        title="The TUI, and making it yours",
        blurb="tui — icons, bar widths, themes and the keymap",
        intro="""<p>The defaults are one person&#x27;s taste, and the handful of things that
        differ by terminal rather than by opinion are settings: Nerd Font icons, how wide a
        usage bar is, and which theme the two surfaces draw in.</p>""",
    ),
)


# Under About: the two pages that answer *should I trust this*.
ABOUT_PAGES: tuple[Page, ...] = (
    Page(
        slug="compare",
        title="How it compares",
        blurb="Honestly: what it is faster at, and what it is not",
        cases=(
            Case(
                slug="one-question",
                title="The same question, both ways",
                prose="""What the comparison below is about: an address off a firewall log,
                answered in a pane you can walk and in a line you can pipe — across every
                registered vCenter in one command.""",
                tui="palette_finds_across_two_vcenters",
                cli="find-ip-all",
                keys="Ctrl+K",
                command="zcli-vsphere --all-envs find 10.60.59.35",
            ),
        ),
        extra=_reference("compare"),
    ),
    Page(
        slug="verification",
        title="Verification",
        blurb="Three tiers, and four guards on the live one",
        cases=(
            Case(
                slug="what-a-report-needs",
                title="What a bug report needs",
                prose="""<code>doctor</code> prints the versions, the paths and the state
                of every registered environment, so a report starts with the facts. The log
                viewer is the same information as it happened.""",
                tui="log_viewer",
                cli="doctor",
                keys="F12",
                command="zcli-vsphere doctor",
            ),
        ),
        extra=_reference("testing"),
    ),
    Page(
        slug="protected",
        title="Protected Objects",
        blurb="What the tool refuses to touch",
        intro="""<p><strong>Some objects run the estate, and losing one is an outage, not a
        task.</strong> The tool refuses impacting actions on them outright — no confirmation
        to click through, no <code>-y</code> to skip — because a reflex revert or power-off
        on the control plane is exactly the mistake a guard exists to prevent.</p>
        <p>Two kinds are covered. What the tool <strong>recognises</strong> on its own — the
        vCenter this session connects through, and every Broadcom/VMware management appliance
        — and what <strong>you declare</strong> with <code>protected add</code>: any object,
        off-limits until <code>protected rm</code> lifts it. Both refuse the same way, in the
        same shield panel.</p>""",
        cases=(
            Case(
                slug="protected-declare",
                title="Protect an object yourself",
                prose="""What the tool recognises is the control plane; what you know is your
                estate — the jump host nobody should power off, the database under change
                control, the datastore a cluster leans on. <code>protected add
                &lt;ref&gt;</code> declares any object off-limits, and the guard refuses every
                impacting verb on it — the same refusal, in the same shield panel — until
                <code>protected rm</code> lifts it. It is stored per vCenter, so protection
                follows the vCenter whatever alias reaches it; <code>--verbs</code> narrows it
                to a subset and <code>--note</code> records why.""",
                cli="protected-add",
                command="zcli-vsphere protected add zbox-35 --note 'PCI scope'",
                note="`protected list` audits both halves at once — what is recognised and "
                     "what you declared. `protected rm` is the only way to lift a declared "
                     "one; a recognised one cannot be lifted.",
            ),
            Case(
                slug="protected-list",
                title="The objects the tool will not touch, and why",
                prose="""<code>vm protected</code> is the audit: it lists the vCenter this
                session connects through and every Broadcom/VMware management appliance in
                the inventory, read the same way the guard decides one VM — so the list
                cannot promise a protection the guard does not keep, or miss one it does.
                <code>-e "a, b"</code> or <code>--all-envs</code> asks it of several vCenters
                at once, each row named with the environment it came from.""",
                cli="protected",
                command="zcli-vsphere -e zcli-qa vm protected",
                note="Reads only. There is no flag on this command and nothing it changes — "
                     "it answers one question: what will the tool refuse, and why.",
            ),
        ),
        extra="""
        <section class="ref" id="protected-two">
          <h3>Two kinds, one rule</h3>
          <div class="prose">
          <p><strong>The vCenter this session connects through.</strong> There is no safe
          way to power it off, reset it or revert its snapshot <em>through this session</em>
          — the request and the appliance that would carry it out are the same one, and
          vCenter cannot power itself back on afterwards. Recognised by evidence — the
          endpoint the session talks to, matched against the addresses the guest reports —
          not by the name <code>vcsa</code>. A VM merely called <code>vcsa</code>, managed
          from somewhere else, is an ordinary VM.</p>
          <p><strong>Any other Broadcom/VMware management appliance</strong> — a second
          vCenter, an NSX or SDDC manager, a VCF Operations node, an Aria appliance.
          Recognised from the OVF product it was deployed with: the <em>vendor</em> and the
          <em>product name</em> together, never the display name, which an operator renames
          and a clone repeats. A missed one is not catastrophic: it lands on the ordinary
          typed-name confirmation, not on nothing.</p>
          <p><strong>Any VM whose guest OS is Photon.</strong> The signal for
          infrastructure that ships without an OVF stamp — the VCF services runtime VMs
          are critical to VCF and carry none — and Photon is Broadcom&#x27;s appliance OS,
          not something anybody deploys as a workload. <code>Photon CRX</code>, the vCLS
          agents, counts too: they run the cluster&#x27;s own services. Read from
          <code>config.guestFullName</code> — what the VM was configured as, which a clone
          repeats and an operator rarely touches.</p>
          </div>
        </section>
        <section class="ref" id="protected-actions">
          <h3>What is refused, and what stays open</h3>
          <div class="prose">
          <p><strong>Refused, absolutely:</strong> power off, guest shutdown, restart,
          reset, hardware upgrade, destroy, <code>snapshot revert</code> and
          <code>snapshot rm</code> — and the reconfigures that reach the same place with a
          smaller keystroke: growing a disk, and moving, connecting or disconnecting a NIC.
          No <code>-y</code> gets past it — consent is not the problem a reflex on the
          control plane has.</p>
          <p><strong>Open on purpose:</strong> every read, power-on, and <code>snapshot
          create</code> — a snapshot before you touch an appliance is the safety net, not
          the hazard. When a change to an appliance is genuinely intended, it is done from
          the vSphere Client or the appliance's own lifecycle tooling, where the blast
          radius is in front of you.</p>
          </div>
        </section>
        <section class="ref" id="protected-visible">
          <h3>You see it before you try</h3>
          <div class="prose">
          <p><strong>On the page:</strong> a protected VM leads its flags with
          <code>PROTECTED · &lt;product&gt;</code> — the same chip row that carries an old
          snapshot or an attached CD — on the TUI's detail page and in <code>vm info</code>
          alike, since both draw from the same renderer. It reads the OVF stamp the listing
          already collected, so showing it costs nothing.</p>
          <p><strong>On the actions pane:</strong> the guarded verbs are greyed with
          <code>protected</code> beside them and do not run — not on Enter, not on their
          accelerator — exactly the way an action a power state forbids behaves. What the
          guard leaves open stays available.</p>
          <p><strong>On the command line:</strong> the refusal comes before the ceremony.
          <code>vm rm</code>, <code>vm off</code>, <code>vm reset</code>, the snapshot
          writes, <code>vm disk grow</code> and the <code>vm net</code> edits refuse a
          protected target before the plan is drawn and before anything is asked — nobody
          types a name into a confirmation the guard was always going to refuse.</p>
          </div>
        </section>""",
    ),
)


# ── the use cases, hand-written one at a time ────────────────────────────────────────
# A story rather than a feature: what happened, what you typed, what came back, and what it
# saved. They are the front door for somebody deciding whether to install this at all, so
# each one has to stand on its own — and each names commands the CLI actually accepts,
# which a test checks.
USE_CASE_PAGES: tuple[Page, ...] = (
    Page(
        slug="uc-address",
        title="An address off a firewall log",
        blurb="Which machine is 10.60.59.35, and where does it live?",
        intro="""<p>The alert has an address in it and nothing else. In the vSphere client
        that is a search per vCenter, and the client does not search on IP at all — it
        searches names. You have four vCenters and the machine is on one of them.</p>""",
        cases=(
            Case(
                slug="palette",
                title="Type the address into the palette",
                prose="""<kbd>Ctrl+K</kbd> takes a name, an address, a MAC or a guest
                hostname and matches on all of them at once. The result names the object,
                its type and its path, so you know which vCenter and which folder before you
                open anything.""",
                tui="palette_finds_an_ip_address",
                cli="find-ip",
                keys="Ctrl+K",
                command="zcli-vsphere find 10.60.59.35",
            ),
            Case(
                slug="across",
                title="Or ask every vCenter at once",
                prose="""<code>--all-envs</code> runs the same search against every
                registered environment and prints which one answered — and the palette does
                the same, grouping the address's matches by the vCenter they came from. One
                command, one table, and an environment that is down says so rather than
                failing the run.""",
                tui="palette_finds_across_two_vcenters",
                cli="find-ip-all",
                keys="Ctrl+K",
                command="zcli-vsphere --all-envs find 10.60.59.35",
            ),
        ),
        extra="""<div class="prose"><p><strong>What it saved.</strong> Four
        client logins, a search that cannot take an address, and the tab-juggling that goes
        with them. The answer is a path you can paste into the next command.</p></div>""",
    ),
    Page(
        slug="uc-nfs",
        title="A new NFS share, on the hosts that are missing it",
        blurb="Mount it on four hosts, see what each one said",
        intro="""<p>The filer has a new export and the cluster should see it. In the client
        that is a wizard per host, and the failure — when there is one — is the same
        sentence on every host whether the export is denied, the path is wrong or the
        adapter cannot reach the filer.</p>""",
        cases=(
            Case(
                slug="pane",
                title="The hosts that do not have it",
                prose="""The pane lists the hosts that <em>cannot</em> see it — never every
                host with the mounted ones ticked, because a ticked box reads as something
                you could untick. Each host gets a line: a spinner, then a tick, or the
                host&#x27;s own words. They run in parallel, because one host with a firewall
                in the way should not hold up the other three.""",
                tui="mount_pane_shows_what_each_host_said",
                cli="ds-mount-plan",
                keys="x, then m",
                command=("zcli-vsphere --dry-run datastore add NFS-06 "
                         "--server zcore.zcli-qa.zpod.io --folder /FILER/STORAGE01/NFS-06"),
            ),
            Case(
                slug="remove",
                title="And taking one away, guarded",
                prose="""The opposite operation is deliberately harder to reach: NFS only,
                nothing <em>registered</em> on it — a powered-off VM and a template are as
                unrecoverable as a running one — and a confirmation that names the datastore
                and the hosts. The check runs against the datastore rather than the host,
                because a share holding one VM is unsafe to remove from any of the four
                hosts that have it.""",
                tui="every_pane_has_a_picture[mount.RemoveScreen]",
                cli="ds-rm-plan",
                keys="x, then d",
                command="zcli-vsphere --dry-run datastore rm NFS-02",
            ),
        ),
        extra="""<div class="prose"><p><strong>What it saved.</strong> Four
        wizards, and the twenty minutes that go into working out which of the three
        identical error messages meant the export was denied.</p></div>""",
    ),
    Page(
        slug="uc-iso",
        title="An ISO onto a datastore, and into a VM",
        blurb="Upload it, attach it, and read it from inside the guest",
        intro="""<p>A driver disk, a rescue image, an installer. The file is on your laptop
        and it needs to be in a VM&#x27;s CD drive, and between those two facts the vSphere
        client puts a file browser, a drag, a wizard and a reload — none of which can be
        scripted and all of which need the client open.</p>
        <p>This was the gap a coverage sweep found rather than a report: <code>vm hw
        iso</code> could mount an ISO from a datastore, and nothing in the tool could put
        one there. Four commands close it, and the last one reads the disk from inside the
        guest without an SSH key or a network to reach it on.</p>""",
        cases=(
            Case(
                slug="mkdir",
                title="Somewhere to put it",
                prose="""Parents are created with it, so <code>NFS-05:/ISOS/linux</code> is
                one command rather than two, and running it twice is not an error — an
                operator who typed it again meant it. A datastore path may be written three
                ways and all three are accepted: <code>NFS-05:/ISOS</code>,
                <code>NFS-05/ISOS</code>, and vSphere&#x27;s own
                <code>[NFS-05] ISOS</code>.""",
                cli="ds-files-mkdir-plan",
                command="zcli-vsphere --dry-run datastore files mkdir NFS-05:/ISOS/linux",
                note="A dry run, because a capture that makes a directory leaves one behind.",
            ),
            Case(
                slug="upload",
                title="Send the file",
                prose="""Streamed to vCenter&#x27;s own file endpoint with a progress bar, so
                a gigabyte of ISO is a bar rather than a wait. The target may be a directory
                — the file keeps its name — or the full path to write, which is how it gets
                renamed on the way. Overwriting is refused without <code>--force</code>: the
                file being replaced could be the ISO a running VM booted from.""",
                cli="ds-files-upload-plan",
                command="zcli-vsphere --dry-run datastore files upload pyproject.toml NFS-05:/ISOS",
                note=("A dry run again — and the real one ends by printing the `vm hw iso` "
                      "command to run next, in a spelling that command accepts."),
            ),
            Case(
                slug="list",
                title="See what is on the share",
                prose="""The kind in the second column is read off the datastore browser
                rather than guessed from the extension, which is what makes one ISO findable
                in a folder of forty VM files. <code>--tree</code> walks the datastore a
                level at a time — two deep by default, eight folders at once — and says how
                much it did not open rather than going quiet for minutes.""",
                cli="ds-files-iso",
                command="zcli-vsphere datastore files list NFS-05:/ISOS",
            ),
            Case(
                slug="vsan",
                title="And on vSAN, where a folder is an object",
                prose="""A vSAN datastore is not a filesystem pretending to be one: every
                VM's directory is named after an object UUID, and the name you know exists
                only as a symlink beside it — which is what <code>ls -al</code> shows over
                SSH and what the browser API returns as a friendly name. Both are here, the
                name first and the object second, because the name is what you are looking
                for and the UUID is what the path is made of.""",
                cli="ds-files-vsan",
                command="zcli-vsphere datastore files list mgmt-domain-cl01-ds-vsan01",
                note="Sorted by the name, not the UUID — sorting by hex is sorting by nothing.",
            ),
            Case(
                slug="rm",
                title="And taking it away again",
                prose="""<code>datastore files rm</code> takes a file or a directory and all
                of it. It was deliberately absent at first — a datastore holds the disks of
                running VMs and <code>DeleteDatastoreFile_Task</code> takes a path and asks
                nothing — so it arrived guarded: never a datastore&#x27;s root, never one of
                the dotted directories vSphere keeps there, and never a registered VM&#x27;s
                home directory, which is refused <em>by the VM&#x27;s name</em>. Everything
                that would go is drawn as a tree above a confirmation that has to be
                answered.""",
                cli="ds-files-rm-plan",
                command="zcli-vsphere --dry-run datastore files rm NFS-05:/ISOS",
                note="A directory goes whole, in one task, so the tree is the thing to read.",
            ),
            Case(
                slug="attach",
                title="Into the drive",
                prose="""<code>zcli-vsphere vm hw iso zbox-iso-demo --iso
                NFS-05:/ISOS/zcli-demo.iso</code> takes the path the upload just printed —
                the picture below is that VM afterwards. If
                the VM has no CD drive it gets one — that used to be a refusal telling you to
                open the client — and if the ISO&#x27;s datastore is not mounted on the host
                the VM is running on, the refusal says which host and which command fixes it,
                rather than vCenter&#x27;s <em>Provided backing file is not accessible from
                host</em>.""",
                cli="vm-iso-attached",
                command="zcli-vsphere vm info zbox-iso-demo -s identity",
                note="The flags row is loud on purpose: a connected CD is why the VM will not vMotion.",
            ),
        ),
        extra="""<div class="prose">
        <h3>And read it, without a network</h3>
        <p>The VM has just booted, has no SSH key on it and may have no address yet.
        <code>vm keys</code> types at the console through
        <code>PutUsbScanCodes</code>, which is the same path the client&#x27;s console uses
        and needs nothing inside the guest; <code>vm screenshot</code> takes the picture
        back.</p>
        <pre class="term">$ zcli-vsphere vm keys zbox-iso-demo "root" @enter @wait:2s "$ROOT_PW" @enter \
      @wait:3s "mount /dev/cdrom /mnt &amp;&amp; ls -al /mnt" @enter -y
   <span class="g">✓</span> zbox-iso-demo             51 key events at 40 ms

$ zcli-vsphere vm screenshot zbox-iso-demo -o /tmp/mounted.png
   <span class="g">✓</span> wrote       /tmp/mounted.png                      12 KB
   <span class="g">✓</span> cleanup     datastore copy removed</pre>
        <p class="aside">The picture below is that PNG, taken from the lab this page is
        captured against. The ISO was built locally, uploaded with the command above, and
        mounted by a guest that has never been logged into any other way.</p>
        <img class="console" src="assets/console-iso-mounted.png"
             alt="The VM's console: root logged in, the ISO mounted at /mnt, and its three files listed">
        <p><strong>What it saved.</strong> The file browser, the drag, the wizard, and the
        console window somebody has to keep open — replaced by four commands a script can
        run, and a fifth that reads the result back.</p>
        <p><strong>And taking it away again.</strong> <code>datastore files rm</code> was
        deliberately absent at first — a datastore holds the disks of running VMs and
        <code>DeleteDatastoreFile_Task</code> takes a path and asks nothing — so when it
        arrived it arrived guarded, the way <code>datastore rm</code> is. Never a
        datastore&#x27;s root. Never one of the dotted directories vSphere keeps there: HA&#x27;s
        heartbeats, the distributed switch&#x27;s port state, vSAN&#x27;s statistics. Never a
        registered VM&#x27;s home directory — refused <em>by the VM&#x27;s name</em>, because
        deleting it destroys the disks and leaves the inventory entry pointing at
        nothing.</p>
        <p>What is left is shown before it goes. A directory is removed whole, in one task,
        so the tree is the thing to read:</p>
        <pre class="term">$ zcli-vsphere datastore files rm NFS-05:/testfolder
  Files to be deleted:

    NFS-05:/testfolder/
      ├─ nested/   folder
      │  └─ b.txt  file          6 B
      └─ a.iso     iso        900 KB

  2 files · 2 folders · 900 KB

  <span class="r">⚠ DELETE — 4 item(s) on NFS-05, and there is no undo from here</span>
  Delete NFS-05:/testfolder? [y/N]:</pre>
        <p class="aside">A single file is one line rather than a tree of one thing.
        <code>--dry-run</code> prints the same tree and stops.</p>
        </div>""",
    ),
    Page(
        slug="uc-snapshot",
        title="A snapshot before you change something",
        blurb="Take one, find it again, and remove the one you meant",
        intro="""<p>This tool read snapshots for a long time and would not touch them, and
        the reason was written at the top of the file: a terminal is unusually good at doing
        exactly what it was told to the object it was told, and a snapshot operation on the
        wrong object is not always recoverable.</p>
        <p>That reasoning does not apply equally to all three verbs, which is the order they
        arrived in and how much more guarded each is than the last. <strong>A snapshot taken
        by mistake costs disk. A snapshot removed by mistake costs the ability to go back. A
        snapshot <em>reverted</em> by mistake costs everything written since it was
        taken.</strong> So <code>create</code> is an ordinary command, <code>rm</code> is
        guarded, and <code>revert</code> is guarded the hardest of the three — it draws what
        it would do, warns that there is no undo, and makes you type the name.</p>""",
        cases=(
            Case(
                slug="taking",
                title="Taking one",
                prose="""<code>vm snapshot create zbox-35 &quot;before the 9.1 upgrade&quot;</code>,
                and the two options are the whole of what a snapshot <em>is</em>.
                <code>--memory</code> writes the guest&#x27;s RAM beside its disks — a 64&nbsp;GB
                VM writes 64&nbsp;GB — and makes the result resumable rather than
                crash-consistent; it needs the VM running, and says so rather than quietly
                taking a lesser snapshot under the name you gave it. <code>--quiesce</code>
                asks VMware Tools to still the filesystems first, so what lands on disk is a
                filesystem rather than the state after a power cut; without Tools it is
                refused for the same reason.<br><br>What it prints back is the
                <strong>id</strong>, because that is what you will need to remove it.""",
                cli="snapshot-list",
                command="zcli-vsphere -e \"zcli-qa, cloud\" vm snapshot list",
                note="A snapshot is a debt, and this is the estate-wide statement of it: "
                     "which VMs are carrying one, how many, how old and how deep.",
            ),
            Case(
                slug="finding",
                title="Finding the one you mean",
                prose="""A name is <strong>not</strong> an identifier. vSphere allows two
                snapshots of one VM to carry the same name — including two children of the
                same parent — so a tool that resolves a name by taking the first match
                deletes a node nobody asked for, and the owner finds out when they try to go
                back.<br><br>Three spellings are accepted, and only one of them can never be
                ambiguous: the <strong>id</strong> (<code>7</code>), vSphere&#x27;s own
                number for that node; the <strong>path</strong>
                (<code>/before the upgrade/after the upgrade</code>), which is what the tree
                prints; and the bare name, which is refused when it matches more than one —
                with every candidate&#x27;s id, rather than a guess.""",
                cli="snapshot-tree",
                command="zcli-vsphere -e zcli-qa vm snapshot tree",
            ),
        ),
        extra="""<h3>What a removal says before it does anything</h3>
        <p>The guard is identification and disclosure rather than ceremony. Ambiguity is
        refused outright:</p>
        <pre class="term">$ zcli-vsphere vm snapshot rm snapdemo &quot;after the vCenter step&quot; -y

  <span class="r">✗ ambiguous</span>  2 snapshots on snapdemo match &#x27;after the vCenter step&#x27;
               <span class="y">2</span>           <span class="m">/before the 9.1 upgrade/after the vCenter step</span>
               <span class="y">3</span>           <span class="m">/before the 9.1 upgrade/after the vCenter step/after the vCenter step</span>
               <span class="m">fix: name one by its id, which is unique: 2, 3</span>
               <span class="m">exit 4</span></pre>
        <p>And a removal that <em>is</em> unambiguous still says what it will do — including
        the two things a <code>y/N</code> cannot carry: that snapshots below this one survive
        and are re-parented, and whether the node named is the one the VM would otherwise
        revert to.</p>
        <pre class="term">$ zcli-vsphere --dry-run vm snapshot rm snapdemo 1

  <span class="y">⚠ 1 snapshot(s) below this one stay, re-parented by vSphere onto its parent</span>

  <span class="r">⚠ REMOVE — a snapshot removed cannot be taken back</span>

   <span class="y">⚠ remove</span>    <span class="y">1</span>      <span class="m">/before the 9.1 upgrade</span>

  <span class="m">nothing was removed</span></pre>
        <p>Then the name has to be typed — as <code>vapp rm</code> asks — or <code>-y</code>
        given deliberately. <strong><code>--children</code> is a separate instruction</strong>:
        without it only the node named goes and its delta is consolidated into its parent;
        with it the whole subtree goes, and every node in it is listed above the
        confirmation, because &quot;delete this snapshot&quot; and &quot;delete these
        six&quot; are not the same sentence.</p>
        <h3>Why <code>revert</code> is guarded the hardest</h3>
        <p>Every other guard buys a second chance. Reverting has none to offer: it discards
        everything written since the snapshot was taken, in one call, with no task to cancel
        and nothing left to restore from. So <code>vm snapshot revert &lt;vm&gt; 7</code>
        draws the plan first, says whether the VM comes back running or powered off, and
        makes you type the snapshot&#x27;s name rather than a <code>y</code>;
        <code>--dry-run</code> shows all of that and changes nothing. And it will not touch a
        management appliance at all — reverting the vCenter this session runs through, or any
        Broadcom/VMware appliance, is <a data-page="protected" href="protected.html">refused
        outright</a>, because that is an outage, not a task.</p>""",
        parent="use-cases",
    ),
    Page(
        slug="uc-export",
        title="A VM out to an OVA, and back again",
        blurb="Export it, catalogue it, sync it — and decide what rides along",
        intro="""<p>The loop is four commands and it is how a golden image is made: deploy
        one from a template, change what needs changing, export it, and put the result back
        in the catalogue so the next deployment starts from it. Every one of those steps
        goes through a descriptor that vCenter writes and vCenter reads, and a descriptor
        that names a file the archive does not carry is refused on the way back in —
        sometimes with a message about a path on a datastore that no longer exists.</p>
        <p>So the useful thing to understand about an export is <strong>which files come
        with it</strong>. There are three kinds, and only one of them is a choice.</p>""",
        cases=(
            Case(
                slug="what-travels",
                title="What an export carries",
                prose="""Three kinds of file arrive on the export lease, and the archive
                needs all three to be importable: the <strong>disks</strong>, declared with
                the capacity they actually have; the <strong>NVRAM</strong>, which on a UEFI
                machine is the firmware state — boot entries, boot order, Secure Boot keys —
                and without which the VM that arrives does not boot; and whatever is
                <strong>mounted in a drive</strong>, which is the one you get to decide
                about.<br><br>A template is exportable too, which is usually what somebody
                actually wants an OVA of. The plan says what would happen before anything
                is transferred, and a powered-on VM is refused here rather than after a
                lease is open and a gigabyte has moved.""",
                cli="vm-export-plan",
                command="zcli-vsphere --dry-run vm export zbox-13.8 -o zbox-13.8.ova",
                note="OVF export needs everything powered off; `--shutdown` does it for you "
                     "and `--restore-power` puts it back.",
            ),
            Case(
                slug="no-images",
                title="Leaving the drive's contents behind",
                prose="""An installer left in a CD drive is packed into the archive
                byte-for-byte and then written out again beside every VM deployed from it,
                as vCenter&#x27;s own <code>_deviceImage-0.iso</code>. One template in this
                lab was carrying a 918&nbsp;MB appliance OVA that way — mounted once,
                exported, imported, exported again — and it was 47% of every copy.
                <br><br><code>--no-images</code> leaves out <em>what is mounted in a
                removable drive, and nothing else</em>: the ISO in a CD-ROM, the image in a
                floppy. Disks and NVRAM always travel. ovftool spells this
                <code>--noImageFiles</code>; govc spells it <code>-i=false</code> and
                defaults to it. The default here is ovftool&#x27;s — what the machine had is
                what the archive carries — because an export that quietly drops a drive&#x27;s
                contents is a surprise in the other direction.""",
                cli="vm-export-no-images",
                command="zcli-vsphere --dry-run vm export zbox-13.8 -o zbox-13.8.ova --no-images",
                note="No short flag on purpose: `-i` reads as `--moref` elsewhere, and a "
                     "letter that means two things is worse than a word.",
            ),
            Case(
                slug="parallel",
                title="Every disk at once, and a bar for each",
                prose="""When the plan is right you drop <code>--dry-run</code> and it runs.
                A multi-disk VM transfers its disks at once — <code>--max-concurrent</code>
                (default 4), the way the vSphere Client does, which wins where a
                per-connection cap makes one stream slower than several. A compact line
                states the run — the form, the parallelism, whether mounted media travels,
                and which of vCenter&#x27;s three advanced options are on — then a bar per
                disk in the lease&#x27;s own order: a finished disk is solid green, one still
                streaming with a size the host will not declare pulses in blue, one whose
                size is known fills, and one still queued reads <em>in queue</em>. The global
                bar carries the elapsed clock, and the summary below reads the total size,
                the time and the <code>~MB/s</code> average. A keepalive on its own thread
                ticks every ten seconds whatever the transfer is doing, so a long export does
                not lose its lease to the idle timeout; there is <strong>no resume</strong> —
                the NFC endpoint ignores HTTP Range and the lease is single-use, so an
                interrupted export starts over — and Ctrl+C aborts the lease, removes every
                file the run wrote, and exits clean.""",
                cli="vm-export",
                command="zcli-vsphere vm export vcsa-export-test -o vcsa.ova "
                        "--max-concurrent 8",
                note="The three vCenter checkboxes are flags, all off by default as they "
                     "are there: `--include-bios-uuid`, `--include-mac`, "
                     "`--include-extra-config`.",
            ),
            Case(
                slug="back-in",
                title="And back into the catalogue",
                prose="""The export ends by printing the line to run next, and that line
                takes the path as typed — <code>template add golden --url
                zbox-13.8.ova</code> — and the catalogue stores it as an absolute
                <code>file://</code> URI, because an entry is read from wherever the next
                command happens to run. From there it is the ordinary catalogue, the one
                below: sync it into this vCenter, or into four of them, and deploy with the
                properties pre-answered.""",
                cli="template-list",
                tui="template_catalog_pair",
                keys="Ctrl+T",
                command="zcli-vsphere template list",
            ),
        ),
        extra="""<h3>What is in the archive</h3>
        <p>The same VM, exported both ways. The difference is exactly the size of what was
        in the drive — here a 900&nbsp;KB ISO, which is why the totals look alike; on the
        template that was carrying an appliance OVA it was 918&nbsp;MB, or 47% of the
        file.</p>
        <pre class="term">$ tar tf with-iso.ova            $ tar tf no-iso.ova
  <span class="m">with-iso-disk-0.vmdk</span>            <span class="m">no-iso-disk-0.vmdk</span>
  <span class="y">with-iso-file1.iso</span>              <span class="m">no-iso.ovf</span>
  <span class="m">with-iso.ovf</span>                    <span class="m">no-iso.mf</span>
  <span class="m">with-iso.mf</span>
  <span class="m">1004 MB</span>                         <span class="m">1003 MB</span></pre>
        <p>And the two descriptors, at the drive:</p>
        <pre class="term"><span class="m">packed</span>    &lt;File ovf:href=&quot;with-iso-file1.iso&quot; ovf:id=&quot;file1&quot; ovf:size=&quot;921600&quot;/&gt;
          &lt;rasd:ResourceSubType&gt;<span class="y">vmware.cdrom.iso</span>&lt;/rasd:ResourceSubType&gt;
          &lt;rasd:HostResource&gt;<span class="g">ovf:/file/file1</span>&lt;/rasd:HostResource&gt;

<span class="m">left out</span>  &lt;rasd:ResourceSubType&gt;<span class="g">vmware.cdrom.remotepassthrough</span>&lt;/rasd:ResourceSubType&gt;</pre>
        <p><strong>Emptying the drive is the half that is not obvious.</strong> Skipping the
        download alone leaves the descriptor saying <code>vmware.cdrom.iso</code> with
        nothing to point at, and vCenter resolves that on import against the <em>source&#x27;s</em>
        datastore:</p>
        <pre class="term">  <span class="r">✗ task failed</span>  the import lease failed
                 <span class="m">File ds:///vmfs/volumes/b2032d35-d9b81c65/_deviceImage-0.iso was not found</span></pre>
        <p>So <code>--no-images</code> rewrites the drive to a client device as well, and the
        OVA comes out the shape an appliance one is: disk, <code>.ovf</code>, <code>.mf</code>,
        and an empty drive.</p>""",
        parent="use-cases",
    ),
    Page(
        slug="uc-memory",
        title="Nested lab memory optimisations",
        blurb="Two settings, every host, and the RAM you get back",
        intro="""<p>RAM is the expensive part. A nested lab is a rack of near-identical
        machines — the same ESXi build, the same appliance, the same base image cloned
        eleven times — and identical machines hold identical pages. ESXi can collapse those
        to one copy each, and by default it mostly does not.</p>
        <p>Two settings turn it back on. They are worth applying <strong>at both
        layers</strong>: on the <em>physical</em> hosts, where the nested ESXi VMs are the
        near-identical guests sharing with each other, and inside the <em>nested</em> hosts,
        where the workload VMs are. The saving compounds — the same page shared between two
        nested hosts on the physical layer, and between two VMs inside each of them.</p>""",
        cases=(
            Case(
                slug="largepage",
                title="What large pages have to do with it",
                prose="""ESXi backs guest memory with 2&nbsp;MB pages by default, because
                large pages mean fewer TLB misses and it is the right call on a busy
                production host. Page sharing works on 4&nbsp;KB pages, so a host that backs
                everything with large pages has almost nothing to share until it is under
                memory pressure and breaks them down — which is to say, until it is already
                in trouble.<br><br><code>Mem.AllocGuestLargePage 0</code> gives up the TLB
                win and lets the sharing scanner do its work continuously instead. On a lab
                that is trading a few percent of CPU for a large fraction of its RAM,
                and on an over-committed nested lab that is not a close call.""",
                cli="host-settings-largepage",
                command="zcli-vsphere host settings get esxi11.zcli-qa.zpod.io Mem.AllocGuestLargePage",
                note="`get` carries vSphere&#x27;s own sentence about the setting, the range "
                     "it accepts, and the default it is being moved off.",
            ),
            Case(
                slug="salting",
                title="And why sharing stopped happening at all",
                prose="""Since ESXi 5.5 U2, transparent page sharing between <em>different</em>
                VMs is off by default. A CVE showed that a VM could infer another VM&#x27;s
                memory contents through the sharing table, so VMware salted the hashes per
                VM: a page in one VM and the identical page in another no longer hash the
                same, and only a VM&#x27;s own duplicate pages get collapsed.<br><br>That is
                the right default on a multi-tenant host and the wrong one on a lab whose
                tenants are all you. <code>Mem.ShareForceSalting 0</code> removes the salt
                and lets pages be shared across VMs again — which on eleven clones of one
                image is where nearly all of the saving is.""",
                cli="host-settings-salting",
                command="zcli-vsphere host settings get esxi11.zcli-qa.zpod.io Mem.ShareForceSalting",
                note="Three states, and the tool prints the range: 0 shares across VMs, "
                     "1 shares between VMs given the same salt, 2 is per-VM only.",
            ),
            Case(
                slug="cluster",
                title="Name the cluster, not the hosts",
                prose="""The question is almost never about one host. A memory tunable
                applied to two hosts of three is a cluster whose hosts behave differently
                under pressure, which is worse than not having applied it at
                all.<br><br>So the host argument takes a <strong>cluster</strong> — every
                host in it — as well as a host, a glob like <code>esxi1*</code>, or a
                comma-separated list of any of those. Every row says which host it came
                from, and the last line says the thing you came to find out: whether they
                agree. A setting that is 0 on two hosts and 1 on the third is the whole
                finding, and it is one row in a page of rows that match.""",
                cli="host-settings-cluster",
                command="zcli-vsphere host settings list mgmt-domain-cl01 --filter Mem.ShareForceSalting",
                note="`⚠ 1 setting(s) the hosts do not agree on` names the odd one out and "
                     "its value on each host.",
            ),
            Case(
                slug="applied",
                title="Both settings, every host, verified after",
                prose="""One command per host per setting, and the confirmation carries the
                old value because that is what you type to put it back. The value is typed
                from the key&#x27;s declared type before it is sent — <code>Mem.*</code> are
                <code>long</code> options, and vCenter refuses the string
                <code>&quot;0&quot;</code> with a fault that names nothing — and a number
                outside the declared range is refused locally, with the
                range.<br><br>Afterwards, <code>--changed</code> is the verification: it
                reads back from the host and lists what is no longer the default. Both
                settings are in it, each beside the value ESXi ships with.""",
                cli="host-settings-mem-after",
                tui="detail_screen_host_maintenance",
                command="zcli-vsphere host settings list esxi11.zcli-qa.zpod.io --filter Mem. --changed",
                note="The host page carries the same rows in its ADVANCED SETTINGS section, "
                     "each beside what it was.",
            ),
        ),
        extra="""<div class="prose">
        <h3>Applying it to a whole lab</h3>
        <p>Two commands per vCenter, not six. The cluster is the argument, and
        <code>-y</code> is the <code>-confirm:$false</code> of the PowerCLI one-liner this
        replaces:</p>
        <pre class="term">$ for env in zcli-qa cloud; do
    for k in Mem.AllocGuestLargePage Mem.ShareForceSalting; do
      zcli-vsphere -e $env -y host settings set mgmt-domain-cl01 $k 0
    done
  done

  <span class="g">✓</span> esxi11.zcli-qa.zpod.io: Mem.AllocGuestLargePage 1 → 0
  <span class="g">✓</span> esxi12.zcli-qa.zpod.io: Mem.AllocGuestLargePage 1 → 0
  <span class="g">✓</span> esxi13.zcli-qa.zpod.io: Mem.AllocGuestLargePage 1 → 0
  <span class="m">… and the same three for Mem.ShareForceSalting, then both across cloud</span></pre>
        <p>Every host is read first, so the confirmation is the whole plan and not a
        surprise per host, and a host that already holds the value is <em>said</em> rather
        than written. Run it twice and the second run writes nothing and exits 0 — which is
        what makes it safe to leave in the script that builds the lab.</p>
        <pre class="term">$ zcli-vsphere --dry-run host settings set mgmt-domain-cl01 Mem.ShareScanTime 90

  would set Mem.ShareScanTime on 3 host(s)
    esxi11.zcli-qa.zpod.io    60  →  90
    esxi12.zcli-qa.zpod.io    60  →  90
    esxi13.zcli-qa.zpod.io    60  →  90

  nothing was changed</pre>
        <p class="aside">One host at a time on the wire, deliberately:
        <code>UpdateOptions</code> applies a list whole, so a batch that fails names the
        fault rather than which host caused it. A host that refuses is reported and the
        rest still run; the exit code is <code>7</code> when only some of them landed.</p>
        <h3>When the shape is not a cluster</h3>
        <p>Standalone hosts, several clusters, or every host in the vCenter — the inventory
        is a payload, so the list of hosts is a <code>jq</code> filter rather than something
        typed by hand:</p>
        <pre class="term"><span class="m"># the hosts of one cluster, as names — the listing takes the scope itself</span>
$ zcli-vsphere --json host list --cluster mgmt-domain-cl01 | jq -r '.[].name'
  esxi11.zcli-qa.zpod.io
  esxi12.zcli-qa.zpod.io
  esxi13.zcli-qa.zpod.io

<span class="m"># every host in the environment, whatever it is attached to</span>
$ zcli-vsphere --json host list | jq -r '.[].name' | while read h; do
    zcli-vsphere -y host settings set "$h" Mem.ShareForceSalting 0
  done

<span class="m"># or every cluster, one command each — clusters are rows too</span>
$ zcli-vsphere --json cluster list | jq -r '.[].name' | while read c; do
    zcli-vsphere -y host settings set "$c" Mem.AllocGuestLargePage 0
  done

<span class="m"># and the same hosts with what they are running, when you want to look first</span>
$ zcli-vsphere host list --cluster mgmt-domain-cl01 --fields ver</pre>
        <p class="aside">A glob does the same thing without a pipe when the names line up:
        <code>host settings set &#x27;esxi1*&#x27; Mem.ShareForceSalting 0</code>, matched
        against the short name and the full one both.</p>
        <h3>Reading it back</h3>
        <p>Across a cluster it is one command, and the last line is the answer:</p>
        <pre class="term">$ zcli-vsphere host settings list mgmt-domain-cl01 --filter Mem.ShareForceSalting
  <span class="m">… one table per host …</span>

  <span class="g">✓</span> every host agrees on all of these</pre>
        <p>And as a payload, where every row carries the host it came from — the rule the
        <code>env</code> field follows when a run spans more than one vCenter, for the same
        reason:</p>
        <pre class="term">$ zcli-vsphere --json host settings list mgmt-domain-cl01 -f Mem.ShareForceSalting \
    | jq -r '"\\(.host)  \\(.key)=\\(.value)  changed=\\(.changed)"'

  esxi11.zcli-qa.zpod.io  Mem.ShareForceSalting=0  changed=true
  esxi12.zcli-qa.zpod.io  Mem.ShareForceSalting=0  changed=true
  esxi13.zcli-qa.zpod.io  Mem.ShareForceSalting=0  changed=true</pre>
        <p class="aside">A number stays a number in the payload and <code>changed</code> is a
        boolean, so this is a <code>jq</code> filter rather than a regular expression over a
        drawn table. <code>changed</code> is the tool comparing the value against the default
        the <em>host itself</em> declares — not against a list this tool carries, which would
        be wrong the next time the build changes one.</p>
        <h3>What to expect, and what it costs</h3>
        <p>Page sharing is a background scan, not a switch: <code>Mem.ShareScanTime</code>
        is the period over which each VM&#x27;s memory is walked, 60 minutes by default, so
        the reclaim builds over hours rather than appearing at once. The cost is the TLB
        pressure of 4&nbsp;KB pages and the CPU the scanner uses —
        <code>Mem.ShareScanGHz</code> caps that, at 4&nbsp;MB/s per GHz by
        default.</p>
        <p><strong>The security note is real and it is about who your tenants are.</strong>
        Salting exists because of a published inference attack between VMs on one host.
        Turning it off on a lab whose VMs are all yours is a reasonable trade; turning it off
        on a host running somebody else&#x27;s workload is not. That is the whole decision,
        and it is why the setting has three states rather than two.</p>
        <p><strong>And putting it back</strong> is the same command with the default in it —
        <code>host settings set esxi11 Mem.ShareForceSalting 2</code>. There is no
        <code>rm</code> for an advanced setting: the catalogue is fixed by the ESXi build,
        so a setting is read or it is written, and the confirmation prints the old value for
        exactly this reason.</p>
        </div>""",
    ),
    Page(
        slug="uc-maintenance",
        title="Taking a host out on a Friday",
        blurb="What entering maintenance mode would involve, before you ask for it",
        intro="""<p>vCenter tells you a VM cannot be migrated at the moment it fails to
        migrate it — with the host half evacuated and DRS retrying. The reasons that account
        for almost all of it are knowable in advance.</p>""",
        cases=(
            Case(
                slug="preflight",
                title="The pre-flight",
                prose="""How many VMs would move, which of them cannot and why: a mounted
                ISO on local storage, a VM pinned by affinity, a host that is the only one
                with the datastore. Read before you start rather than discovered half way
                through.""",
                tui="detail_screen_host_maintenance",
                cli="host-evacuation",
                keys="x, then m",
                command="zcli-vsphere host info esxi11.zcli-qa.zpod.io -s evacuation",
            ),
        ),
        extra="""<div class="prose"><p><strong>What it saved.</strong> The
        Friday evening where the host sits at 60% evacuated and the last four VMs will not
        move.</p></div>""",
    ),
    Page(
        slug="uc-datasets",
        title="Configuring an appliance you have no route to",
        blurb="Key/value straight into the guest, over no network at all",
        intro="""<p>A firewall cloned from a template comes up on the wrong subnet, or with
        no address at all. There is no ssh, no console you can type into quickly, and no
        route. VMware Tools reads key/value data off the VM&#x27;s vCenter object over the
        hypervisor backdoor — no port, no address, no credential, nothing listening.</p>""",
        cases=(
            Case(
                slug="write",
                title="Write the configuration, read the answer",
                prose="""One <code>vm guest set-all</code> puts a whole firewall
                configuration on the VM — including a multi-line nft rule, which is the value
                most likely to arrive as one line somewhere else — and the guest writes back
                what it did with <code>vmtoolsd --cmd datasets-set-entry</code>. The
                <code>GUEST</code> access column is the thing that decides whether any of it
                works at all, so it is in the picture rather than described beside it.""",
                tui="",
                cli="guest-bundle",
                command="zcli-vsphere vm guest get-all zbox-36 -d com.zpod.fw",
            ),
        ),
        extra="""<div class="prose"><p><strong>What it saved.</strong> A console
        session typed one character at a time through a browser, or a maintenance window
        spent moving a cable.</p></div>""",
    ),
    Page(
        slug="uc-esxcli",
        title="A host misbehaving, and ssh turned off",
        blurb="The esxcli you would have typed on the host, run over the API — one host or "
              "the whole cluster",
        intro="""<p>Something is wrong with a host and the reflex is muscle memory: enable
        the ESXi Shell, ssh in, run <code>esxcli</code>. But the shell and ssh are off by
        default because leaving them on is a finding a security review writes up, so the
        first thing the reflex asks for is to make the host <em>less</em> safe while you
        look at it. And even with them on it is one host at a time, over a second
        credential, on a port somebody had to open.</p>
        <p><code>host esxcli</code> runs the same commands over the SOAP API the rest of the
        tool is already logged in to. The command after <code>--</code> is the esxcli line
        unchanged, so nothing new is learned; what changes is that it answers on a host with
        ssh disabled, reads every host in a cluster in one line, and comes back as a payload
        when you want one.</p>""",
        cases=(
            Case(
                slug="same-command",
                title="The command you would have typed, typed the same way",
                prose="""Which vmkernel sits on which subnet — the question a network
                incident starts with — is <code>esxcli network ip interface ipv4 get</code>
                on the host. Here it is the same line after <code>--</code>, against a host
                you never opened a shell on. Everything past <code>--</code> is handed to
                esxcli verbatim, its own <code>--options</code> included, so a command copied
                from a VMware KB runs as written.""",
                cli="esxcli-ipv4",
                command="zcli-vsphere host esxcli esxi11.zcli-qa.zpod.io -- network ip interface ipv4 get",
                note="A narrow result stays a table; a wide record esxcli would list down the "
                     "page is listed down the page here too — the layout follows the data, the "
                     "way the host&#x27;s own esxcli does.",
            ),
            Case(
                slug="cluster",
                title="Every host at once, and the one that is wrong",
                prose="""&quot;Is the clock the same on every host&quot; is the question a
                <code>get</code> against a <strong>cluster</strong> answers: it runs on every
                host in it and prints a block each. The value you came for is one line in the
                middle of rows that agree — <code>esxi13</code> points at the same NTP server
                as its neighbours and is the only one not synchronised to it.""",
                cli="esxcli-ntp",
                command="zcli-vsphere host esxcli mgmt-domain-cl01 -- system ntp get",
                note="A change — any verb but get/list — may name only one host and is "
                     "confirmed first; a read fans out. A firewall rule set on two hosts of "
                     "three is the split-brain the one-host rule exists to prevent.",
            ),
            Case(
                slug="discover",
                title="When you do not remember the command",
                prose="""Nobody types <code>esxcli storage core device list</code> from
                memory the first time. Stop at a namespace and it lists what is under it, the
                way the shell&#x27;s own esxcli does when you stop short — the child
                namespaces and the commands, read from the host&#x27;s command tree, so the
                command is found rather than looked up.""",
                cli="esxcli-browse",
                command="zcli-vsphere host esxcli esxi11.zcli-qa.zpod.io -- network",
                note="A mistyped verb is walked back to the deepest namespace that exists and "
                     "shows the commands beside it, rather than an error with nothing in it.",
            ),
        ),
        extra="""<div class="prose">
        <h3>The same answer the host would give</h3>
        <p>Side by side, the esxcli you would have run on the host and the line that runs it
        over the API. Same columns, same values — the second one just did not need a shell:</p>
        <pre class="term"><span class="m">[root@esxi11:~]</span> esxcli network nic list
Name    PCI Device    Driver        Admin Status  Link Status  Speed  Duplex  MAC Address         MTU
------  ------------  ------------  ------------  -----------  -----  ------  -----------------  ----
vmnic0  0000:03:00.0  nvmxnet3_ens  Up            Up           10000  Full    00:50:56:91:57:9b  8000
vmnic1  0000:0b:00.0  nvmxnet3_ens  Up            Up           10000  Full    00:50:56:91:72:65  8000
vmnic2  0000:13:00.0  nvmxnet3      Up            Up           10000  Full    00:50:56:91:13:4e  1500

$ zcli-vsphere host esxcli esxi11.zcli-qa.zpod.io -- network firewall ruleset list
  Name          Enabled  Enable/Disable configurable  Allowed IP configurable
  sshServer     true     true                         true
  sshClient     false    true                         true
  nfsClient     true     false                        false
  <span class="m">… narrow enough to stay a table, and the whole ruleset in one read</span></pre>
        <h3>As a payload</h3>
        <p>Every field is a key, so the question becomes a filter rather than a column to
        read across. &quot;Which uplinks are not at 10&nbsp;Gb&quot; is one line, and it
        would be the same line piped from a host with forty devices:</p>
        <pre class="term">$ zcli-vsphere --json host esxcli esxi11.zcli-qa.zpod.io -- network nic list \\
    | jq -r '.result[] | select(.Speed != 10000) | "\\(.Name)  \\(.Speed)  \\(.LinkStatus)"'

  <span class="m"># nothing printed — every uplink is up at 10&nbsp;Gb, which is the answer</span></pre>
        <p class="aside">The value is the string the host serialised, so a numeric compare is
        <code>tonumber</code> where you need it; what matters is that the shape is regular —
        an <code>ArrayOfDataObject</code> becomes a list of objects, a single structure a
        single object, every time.</p>
        <h3>What it saved</h3>
        <p><strong>The security exception you did not have to file.</strong> The ESXi Shell
        and ssh stay off, and the host was read over the connection that was already open and
        already authenticated. Nothing was enabled to look, and nothing left on afterwards to
        remember to turn off.</p>
        <p class="aside">The reads fan out; a change does not. Any verb but <code>get</code>
        and <code>list</code> may alter the host, so it names exactly one, is confirmed first,
        and takes <code>--dry-run</code> — the same shape every mutating command in this tool
        has, applied to a surface that could otherwise change forty things across a cluster
        with one line.</p>
        </div>""",
    ),
    Page(
        slug="uc-policy",
        title="A disk that is not as protected as its neighbours",
        blurb="The SPBM storage policy behind every file on a vSAN datastore, joined onto the "
              "listing",
        intro="""<p>Two disks of one VM look identical in any file browser — same size,
        same kind. What differs is the <em>storage policy</em> behind each, which lives in
        SPBM and not in the file: one disk can be an FTT=0 object on vSAN and the other a
        tag-matched disk on NFS, and a datastore browser sees neither. The vSphere client
        shows it one disk at a time behind a few clicks, and the moment you want it is the
        moment something is wrong — a VM at risk, a datastore filling up, an audit of what is
        actually protected.</p>
        <p><code>datastore files list</code> joins it on as the last column. One read of the
        datastore, one call to SPBM, and every disk carries the policy behind it — wherever
        that disk lives.</p>""",
        cases=(
            Case(
                slug="per-disk",
                title="The policy behind each file, in one listing",
                prose="""Here is <code>zbox-policy-demo</code>'s folder on the vSAN
                datastore: its home objects, which carry no requirement policy and read a
                dash, and its data disk on <code>zpod-ftt0</code> — FTT=0, no redundancy. Its
                other disk is not in this folder at all; it lives on NFS-01 under a tag
                policy, which the VM page below shows beside this one. The column appears only
                when there is a policy to show, so a plain listing is unchanged, and a vCenter
                without SPBM (or an account without the privilege) simply does not grow it.""",
                cli="ds-files-policies",
                command="zcli-vsphere datastore files list mgmt-domain-cl01-ds-vsan01:zbox-policy-demo",
                note="The policy is joined by VM and disk through SPBM, the service that "
                     "actually owns it — not guessed from the datastore default, which a disk "
                     "may have been moved off.",
            ),
            Case(
                slug="on-the-page",
                title="Two disks, two policies, two datastores",
                prose="""The same VM from its detail page, and here the two halves meet:
                <code>disk1</code> on the vSAN datastore under <code>zpod-ftt0</code>, and
                <code>disk2</code> on <code>NFS-01</code> under <code>nfs-standard</code> — a
                vSAN capability rule and a tag rule, two datastore types, one VM. Each disk
                names both its policy and the datastore it sits on, and the
                <code>maximum</code> is summed per disk from what each policy actually costs
                rather than from one whole-VM factor — so a disk moved to a different policy
                or a different datastore is a line that changed, not a number you re-derive.""",
                cli="vm-storage-policies",
                command="zcli-vsphere vm info zbox-policy-demo -s storage",
                note="Both surfaces read the policies from one SPBM call, cached per VM for "
                     "the page — the disk list and the maximum do not each pay for their own.",
            ),
            Case(
                slug="which-vms",
                title="Or the reverse — which VMs are on a policy",
                prose="""The column answers <em>what policy is this disk on</em>; the other
                direction — <em>what is on this policy</em> — is
                <code>policy storage vms</code>. Here the tag-based <code>nfs-standard</code>
                carries one disk of one VM, and <code>--tree</code> names both the disk and
                the datastore it sits on: <code>zbox-policy-demo_1.vmdk</code> on
                <code>NFS-01</code>, which is exactly what the tag put it there. It
                deduplicates to the parent VM, so a VM with several disks on the policy is one
                line; the tree expands each to the home and the individual disks on it, named
                by file and datastore, a full reference rather than only a name.""",
                cli="policy-vms-tree",
                command="zcli-vsphere policy storage vms nfs-standard --tree",
                note="`policy storage get` names the same VMs under its rules; `policy storage vms --json` "
                     "gives the per-VM, per-disk breakdown for a check that runs on a schedule.",
            ),
        ),
        extra="""<div class="prose">
        <h3>Every VM on the datastore, at a glance</h3>
        <p>At the root, each VM's folder carries its home policy — so a sweep of the whole
        vSAN datastore is one screen, and the folder whose policy is not the one you expect
        is one row:</p>
        <pre class="term">$ zcli-vsphere datastore files list mgmt-domain-cl01-ds-vsan01
  NAME               KIND    …  OBJECT                                POLICY
  SPECIAL/           folder  …  e92a8f6a-4059-b1af-d4ae-005056915…    <span class="m">—</span>
  testtimo/          folder  …  0677906a-de5e-060a-700f-005056915…    Optimal Datastore Default Policy - AutoRAID
  zbox-policy-demo/  folder  …  851e936a-56ba-43a0-640b-005056915…    vSAN Default Storage Policy
  <span class="m">… one row per VM, and a blank where an object carries no policy</span></pre>
        <h3>Monitoring: which disks are on a policy they should not be</h3>
        <p>The column is a field in <code>--json</code>, so &quot;every disk with no
        redundancy&quot; is a <code>jq</code> filter rather than a click through the client
        per VM — the shape a check that runs on a schedule needs:</p>
        <pre class="term">$ zcli-vsphere --json datastore files list mgmt-domain-cl01-ds-vsan01:zbox-policy-demo \\
    | jq -r '.[] | select(.storage_policy) | "\\(.storage_policy)  \\(.name)"'

  zpod-ftt0  zbox-policy-demo.vmdk

<span class="m"># or, across a whole datastore, everything on the no-redundancy one:</span>
$ zcli-vsphere --json datastore files list mgmt-domain-cl01-ds-vsan01 --tree \\
    | jq -r '.[] | select(.storage_policy == "zpod-ftt0") | .path'</pre>
        <p class="aside">Best-effort by design: the join is a side call to SPBM, and a fault,
        a missing endpoint or a privilege the account lacks leaves the column off rather than
        failing a listing that was answered fine. <code>storage_policy</code> is
        <code>null</code> in the payload wherever no policy is known, so a script can rely on
        the key being there.</p>
        <h3>What it saved</h3>
        <p><strong>The disk you did not know was exposed.</strong> A VM restored onto scratch
        storage, a template cloned with a disk left on <code>FTT=0</code>, a policy someone
        changed on one object and not its siblings — all of them are a column now, on the
        command you already run to see what is on a datastore, rather than a per-disk walk of
        the client nobody does until after the rebuild.</p>
        </div>""",
    ),
    Page(
        slug="uc-ftt0",
        title="An FTT=0 policy for a single-node zPod",
        blurb="Make the vSAN storage policy a nested lab wants, from the command line",
        intro="""<p>A zPod — a nested vСenter with one vSAN host — has nowhere to put a
        second copy of anything, so its disks want a policy that asks for none:
        <em>FTT=0</em>, primary failures to tolerate zero, RAID-0. The vSphere client makes
        one through a five-page wizard of vSAN capabilities; from here it is one line, and
        the reads and the guards around it are the same object the client is editing.</p>
        <p><code>policy</code> is the counterpart to the policy column two pages up: that one
        reads the policy behind a disk, this one makes and manages the policies themselves —
        <code>list</code>, <code>get</code>, <code>create</code>, <code>update</code>,
        <code>rm</code>, with <code>--json</code> and <code>--dry-run</code> throughout.</p>""",
        cases=(
            Case(
                slug="ftt0-get",
                title="The FTT=0 policy a zPod runs on",
                prose="""<code>zpod-ftt0</code> is the policy the lab makes for itself:
                <code>hostFailuresToTolerate = 0</code>, no redundancy, which is exactly
                right for one host and exactly wrong for anything with data to lose.
                <code>policy storage get</code> names its rules and — the field that decides
                whether it is safe to touch — everything that references it: here
                <code>zbox-policy-demo</code>, whose vSAN disk sits on it.""",
                cli="policy-ftt0",
                command="zcli-vsphere policy storage get zpod-ftt0",
                note="`--vsan-ftt N` is the headline; `--rule KEY=VALUE` reaches any other "
                     "vSAN capability, each validated and typed against what vCenter declares.",
            ),
            Case(
                slug="ftt0-list",
                title="Every policy on the vCenter, and which are its own",
                prose="""<code>policy storage list</code> is the whole set: the lab's
                <code>zpod-ftt0</code> beside vCenter's built-in vSAN and management
                policies, each with its rule summary and whether it is a <em>user</em> or a
                <em>system</em> policy. The distinction is a guard, not a label — a
                system-created policy is vCenter's own, and <code>update</code> and
                <code>rm</code> refuse it by name rather than failing mid-call.""",
                cli="policy-list",
                command="zcli-vsphere policy storage list",
            ),
        ),
        extra="""<div class="prose">
        <h3>Making it</h3>
        <p>One line, and the policy the lab's <code>zbox-policy-demo</code> disk sits on
        exists — <code>tools/lab_setup.py</code> runs exactly this to rebuild the standing
        object after an env reset:</p>
        <pre class="term">$ zcli-vsphere policy storage create zpod-ftt0 --vsan-ftt 0 \\
    -d &quot;DANGER: no redundancy — a single disk or host failure loses the data&quot;

   <span class="g">✓</span> created   zpod-ftt0                             <span class="m">vSAN storage policy</span>
   <span class="g">✓</span> rule      FTT=0</pre>
        <p><code>--dry-run</code> prints that plan without writing it, and <code>--json</code>
        gives the rule set back as a payload — so a policy is a thing a pipeline declares,
        not a wizard somebody clicks.</p>
        <h3>The two guards</h3>
        <p><strong>A policy in use is never deleted.</strong> <code>rm</code> reads what
        references the policy first, and refuses while anything does — naming the VMs, so the
        next step is obvious rather than a surprise:</p>
        <pre class="term">$ zcli-vsphere policy storage rm zpod-ftt0
  <span class="r">✗ usage</span>  'zpod-ftt0' is in use by 1 VM — reassign them onto another policy first;
          a policy is never deleted while something depends on it
          • zbox-policy-demo</pre>
        <p><strong>A system policy is vCenter's own.</strong> The built-in vSAN and
        management policies are read but never written, so a verb that would change one is
        refused before it is attempted — not after a task fails halfway:</p>
        <pre class="term">$ zcli-vsphere policy storage rm &quot;vSAN Default Storage Policy&quot;
  <span class="r">✗ usage</span>  'vSAN Default Storage Policy' is a system policy — vCenter owns it,
          it cannot be removed</pre>
        <p><code>update</code> carries the third: because changing a policy makes vCenter
        <em>reapply</em> it to everything on it, an update to a policy in use says how many
        VMs and disks that is and asks for the name typed back before it moves.</p>
        <h3>What it saved</h3>
        <p><strong>A rebuild that does not stop for the client.</strong> Standing up a fresh
        zPod's storage policy was a wizard nobody could script, so it was the one manual step
        between an env reset and a working lab. It is a line in <code>lab_setup.py</code>
        now, idempotent, run with everything else — and the guards mean the same command is
        safe to hand to a pipeline that runs it against a vCenter that already has the
        policy, or one where something is using it.</p>
        </div>""",
    ),
    Page(
        slug="uc-vsphere-ha",
        title="Read and reset vSphere HA",
        blurb="The whole HA picture in one read — and a reset that shows the hosts re-electing a master",
        intro="""<p>vSphere HA restarts a failed host's VMs elsewhere, and now and again it
        needs re-running — a stuck agent, a maintenance step, a configuration that did not
        take. <code>cluster vsphere-ha</code> reads the whole HA picture in one page and
        resets it <em>without changing a single setting</em>, showing the hosts drop their
        agents and re-elect a master as it happens. Disabling and resetting are guarded like
        every impacting verb: they confirm, take <code>-y</code>, rehearse with
        <code>--dry-run</code>, and are refused for a cluster on the <code>protected</code>
        list.</p>""",
        cases=(
            Case(
                slug="ucha-info",
                title="The whole HA picture, in one read",
                prose="""<code>cluster vsphere-ha info</code> reads what the vSphere Client
                spreads across several tabs: whether HA is on, its admission-control and
                monitoring policy, the <strong>heartbeat datastores</strong> HA actually
                chose (a default cluster picks a couple automatically, so this is the runtime
                selection, not the empty manual list), the advanced <code>das.*</code>
                options an admin set by hand, and each host's elected role —
                <code>* primary</code> for the master, <code>- secondary</code> for the
                rest.""",
                cli="vsphere-ha-info",
                command="zcli-vsphere cluster vsphere-ha info mgmt-domain-cl01",
                note="On a vSAN cluster HA heartbeats over the vSAN network, not a datastore, "
                     "and vSAN relies on HA to restart a failed host's VMs — so `info` and the "
                     "disable confirmation both warn when a vSAN cluster's HA is going, or gone.",
            ),
            Case(
                slug="ucha-reset",
                title="Reset it, and watch the hosts re-elect",
                prose="""<code>cluster vsphere-ha reset</code> disables HA and re-enables it,
                waiting at each step for the reconfigure task <em>and</em> for the hosts to
                finish electing a master. It draws the one live view the CLI has — this exact
                <code>cluster list --tree</code> table, redrawing in place: the cluster's HA
                cell spins <code>disabling</code> then <code>enabling</code>, each host spins
                <code>electing</code> then settles to its role. Only the switch is touched;
                every admission-control, monitoring and <code>das.*</code> setting is left
                exactly as it was, which is the whole reason to reset rather than reconfigure
                by hand. The table it settles to is the listing you already know.""",
                cli="cluster-tree",
                note="`enable` and `disable` draw the same live table. `reset` is disable then "
                     "enable with the guardrails; a cluster on the `protected` list refuses it.",
            ),
        ),
    ),
    Page(
        slug="uc-protected",
        title="Keep an object off-limits",
        blurb="Declare a critical VM, host or datastore off-limits — refused in a shield panel",
        intro="""<p>The tool already refuses its own vCenter and every Broadcom/VMware
        management appliance it <em>recognises</em>. But the object that must not be touched
        is often one only you know about — the jump host every runbook goes through, the
        database under change control, the datastore a cluster leans on. <code>protected
        add</code> declares it, and the guard then treats it exactly like an appliance:
        every impacting verb refused, before the plan and before the prompt, in the same
        shield panel, with no <code>-y</code> past it.</p>""",
        cases=(
            Case(
                slug="ucp-add",
                title="Declare it off-limits",
                prose="""<code>protected add &lt;ref&gt;</code> takes any object the
                inventory resolves — a name, a path, a moref, a glob — and adds it to the
                guard's list for that vCenter. The shield panel says what is now refused and
                how to lift it; <code>--note</code> records why, for the audit. It is stored
                per vCenter by its instance UUID, so it holds whatever alias you connect
                through, and two vCenters keep separate lists.""",
                cli="protected-add",
                command="zcli-vsphere protected add zbox-35 --note 'PCI scope'",
                note="`--verbs \"off, rm\"` narrows a declaration to a subset; the default is "
                     "every impacting verb the object's type has. `protected list` audits "
                     "both halves — what is recognised and what you declared.",
            ),
            Case(
                slug="ucp-refused",
                title="And it is refused, before the ceremony",
                prose="""From then on the guarded verbs stop, the same refusal an appliance
                gets. <code>vm rm</code>, <code>vm off</code>, a snapshot revert, a disk
                grow — each is refused <em>before</em> the plan is drawn and before anything
                is asked, so nothing reaches vCenter and no name is typed into a confirmation
                that was always going to be declined. The exit code is <code>2</code> and
                nothing changed, which is what proves the object was never touched.
                <code>protected rm</code> is the one deliberate way back.""",
                cli="protected-refused",
                note="Same refusal on both surfaces: the TUI greys the guarded verbs with "
                     "`protected` beside them, and will not run them on Enter or their "
                     "accelerator.",
            ),
        ),
    ),
    Page(
        slug="uc-passphrase",
        title="Lock stored credentials behind a passphrase",
        blurb="Opt-in passphrase protection for the credential store — on both surfaces, and in CI",
        intro="""<p>The vCenter passwords this tool keeps are encrypted at rest, but the key
        sits in the config directory beside them — enough against a leaked backup or a synced
        dotfiles repo, not against someone who already has your login. A passphrase seals each
        password with a key derived from it and <em>never written down</em>, so a copy of the
        config cannot be read without the passphrase you chose. It is opt-in, reversible, and
        asked for only when you connect — and for unattended use it comes from
        <code>ZCLI_VSPHERE_PASSPHRASE</code> rather than a prompt.</p>
        <pre class="term">$ zcli-vsphere config passphrase set
  New passphrase:
  Confirm passphrase:

   <span class="g">&#10003;</span> stored passwords are now passphrase-protected</pre>
        <p>Nothing else about the store changes, and leaving it off is a supported choice:
        with no passphrase set, passwords are kept exactly as before and nothing ever
        prompts.</p>""",
        cases=(
            Case(
                slug="pp-store",
                title="The credentials it protects",
                prose="""Both surfaces list the environments you have registered — each a
                vCenter with a stored password. <code>env list</code> on the command line and
                the environment manager (<kbd>Ctrl</kbd>+<kbd>E</kbd>) in the app read the
                same encrypted store; the passphrase locks the passwords inside it, leaving
                everything the list shows — names, hosts, users — exactly as it was.""",
                cli="env-list",
                tui="env_manager",
                command="zcli-vsphere env list",
                note="Neither surface ever shows a password: the list is names and hosts, and "
                     "the passphrase lives only in memory or the environment variable.",
            ),
        ),
        extra="""<div class="prose">
        <h3>Change it, or take it off</h3>
        <p><code>change</code> asks for the current passphrase and then the new one;
        <code>remove</code> unlocks once and returns the passwords to the default store, back
        to exactly how they were kept before.</p>
        <pre class="term">$ zcli-vsphere config passphrase change
  Config passphrase:
  New passphrase:
  Confirm passphrase:

   <span class="g">&#10003;</span> passphrase changed

$ zcli-vsphere config passphrase remove
  Config passphrase:

   <span class="g">&#10003;</span> passphrase removed &mdash; passwords stored as before</pre>
        <h3>Adding a vCenter, either way</h3>
        <p>Registering an environment still works on both surfaces, and the new password is
        sealed as it is saved. On the command line <code>env add</code> prompts for it and
        tests the connection before writing. In the app the add form (<kbd>a</kbd> in the
        environment manager) does the same &mdash; and because a full-screen app has no clean
        way to ask for the passphrase, it will <em>refuse to save rather than store a password
        in the clear</em> when a passphrase is set and not already to hand: set
        <code>ZCLI_VSPHERE_PASSPHRASE</code> for the session, or add the environment from the
        command line.</p>
        <h3>Unattended, and in CI</h3>
        <p>A sealed config asks for the passphrase once per shell. A pipeline has no terminal
        to ask on, so set <code>ZCLI_VSPHERE_PASSPHRASE</code> from a secret and every command
        unlocks without a prompt &mdash; and a missing or wrong one fails loudly rather than
        hanging:</p>
        <pre class="term"><span class="m"># from a CI secret, never a command-line argument</span>
$ export ZCLI_VSPHERE_PASSPHRASE="$CI_ZCLI_PASSPHRASE"
$ zcli-vsphere env test cloud

$ unset ZCLI_VSPHERE_PASSPHRASE
$ zcli-vsphere env test cloud
  <span class="r">&#10007; usage</span>  this config's passwords are passphrase-protected
           <span class="m">no ZCLI_VSPHERE_PASSPHRASE is set and stdin is not a terminal to ask on</span></pre>
        <p>For a vCenter whose password you would rather not store at all,
        <code>ZCLI_VSPHERE_PASSWORD</code> supplies it per command and bypasses the store
        entirely &mdash; no passphrase involved.</p>
        </div>""",
    ),
    Page(
        slug="uc-guest",
        title="Inside a guest you cannot ssh to",
        blurb="Its processes, a command and its answer, its files — over VMware Tools, with "
              "no network to the VM",
        intro="""<p>The VM is up, the console shows a login prompt, and nothing else reaches
        it: the address is wrong, the firewall is wrong, or the service you would use to fix
        either is the one that is down. The reflex is the console — type blind into a tty,
        read the answer off a screenshot. Every VM with VMware Tools has a better channel
        already open: Tools can list what runs inside, start a program, and move a file in
        either direction, over the VMX channel rather than the guest&#x27;s network.</p>
        <p><code>vm guest</code> puts the three behind one login. The guest account is asked
        for once &mdash; <code>vm guest login</code> remembers it per VM, sealed under the
        config passphrase when one is set &mdash; and the TUI asks the same question once per
        VM and offers to keep it. Every write is refused on a protected VM before anything is
        asked, and a delete never takes a root or a directory with anything in it.</p>""",
        cases=(
            Case(
                slug="processes",
                title="What is it running?",
                prose="""<kbd>t</kbd> on the VM, or <code>vm guest ps</code>: <code>top</code>
                over Tools. Pid, user, the CPU and memory shares in the usage gradient, when
                it started, the name &mdash; heaviest first, <kbd>P</kbd> and <kbd>M</kbd> to
                order by processor or memory, <code>--sort</code> on the command line. Tools
                lists the processes and carries no figures; those come from the guest&#x27;s
                own <code>ps</code> through the same channel, one extra round trip, and a
                Windows guest lists without them. The pane opens on its filter because a
                guest has hundreds of these, and <kbd>K</kbd> ends the one under the cursor
                behind the red confirm &mdash; the same sentence the CLI prints before
                <code>vm guest kill</code>.""",
                tui="every_pane_has_a_picture[guest.GuestProcessScreen]",
                cli="guest-ps",
                command="zcli-vsphere vm guest ps zbox-35 --filter systemd",
                note="The same rows on both surfaces, from one library call — filtered here, "
                     "because a real guest lists a hundred kernel threads first. While the "
                     "guest answers, the pane shows the spinner and says `reading…`.",
            ),
            Case(
                slug="process",
                title="One process, whole",
                prose="""The command line is as long as somebody made it, and on the row it
                pushed every column about and was cut anyway. So the row carries the name, and
                <kbd>⏎</kbd> opens the process whole: every field Tools reports, the two
                shares, the state, and the command line with a body to wrap in. <kbd>K</kbd>
                kills from here too, through the same red confirm. On the command line the
                same record is the payload: an integer pid, an ISO start time, a boolean
                <code>running</code>, <code>cpu_percent</code> and <code>mem_percent</code>
                &mdash; for the script that wants them.""",
                tui="every_pane_has_a_picture[guest.GuestProcessDetail]",
                cli="guest-ps-one",
                command="zcli-vsphere vm guest ps zbox-35 --filter vmtoolsd",
                note="The same process on both surfaces — vmtoolsd, the daemon that answers "
                     "every one of these calls. Add `--json` for the record as a payload.",
            ),
            Case(
                slug="run",
                title="Ask it directly",
                prose="""Tools starts a program and returns a pid; it has no stdout. So the
                command runs through the guest&#x27;s shell with its output into a temporary
                file in the guest, the process is watched until it ends, and the file comes
                back and is removed. What the guest printed is printed here, as it was, and
                the exit code is the guest&#x27;s own &mdash; <code>grep</code>&#x27;s 1 and
                <code>systemctl</code>&#x27;s 3 come back untouched. The pane keeps a history
                with the code at the end of each echoed line.""",
                tui="every_pane_has_a_picture[guest.GuestRunScreen]",
                cli="guest-run",
                command="zcli-vsphere vm guest run zbox-35 'uname -srm' -y",
                note="A command asks first; `-y` skips the question, `--detach` returns the pid "
                     "without waiting, and a timeout leaves the job running and names the pid "
                     "and the file its output is still going into.",
            ),
            Case(
                slug="files",
                title="Fetch the log, put the fix back",
                prose="""<kbd>f</kbd> on the VM browses its filesystem: directories first,
                <kbd>⏎</kbd> into one and onto a file to fetch it, <kbd>←</kbd> back up,
                <kbd>u</kbd> to send a file, <kbd>m</kbd> for a directory, <kbd>D</kbd> behind
                the red confirm. The command line has the same six &mdash;
                <code>list</code>, <code>download</code>, <code>upload</code>,
                <code>mkdir</code>, <code>rm</code>, <code>mv</code> &mdash; with the same
                refusals, because the check is in the library both of them call.""",
                tui="every_pane_has_a_picture[guest.GuestFilesScreen]",
                cli="guest-files",
                command="zcli-vsphere vm guest files list zbox-35 /var/log",
                note="Transfers go through Tools at a few megabytes a second — fine for a "
                     "script or a log, not a disk image; both surfaces say so, ask above 64 MB, "
                     "and `esc` or Ctrl+C aborts one. There is no recursive delete, here or on "
                     "a datastore: a root is refused by name before a password is asked for.",
            ),
        ),
        extra="""<div class="prose">
        <h3>One login, three places it can come from</h3>
        <pre class="term"><span class="m"># remember it per VM — tested against the guest first, sealed under the passphrase when one is set</span>
$ zcli-vsphere vm guest login zbox-35 -U root
   ✓ saved     root@zbox-35                          sealed under the passphrase

<span class="m"># or for a one-off: the flag, with the password from the environment or a hidden prompt</span>
$ ZCLI_VSPHERE_GUEST_PASSWORD="$PW" zcli-vsphere vm guest ps zbox-35 -U root

<span class="m"># which VMs have one — never the password</span>
$ zcli-vsphere vm guest login --list
  VM       MOREF  USER  SAVED       VCENTER
  zbox-35  vm-44  root  2026-10-02  zcli-qa</pre>
        <p>A dry run never asks for a password: <code>--dry-run vm guest run</code> prints
        the shell line, where the output would go and whose login it would use, and stops.
        The protected guard runs before the plan &mdash; <code>vm guest run vcsa &hellip;</code>
        is refused with the shield, as every other impacting verb on the appliance is.</p>
        </div>""",
    ),
)


MAIN_SLUG = "changelog-main"


def pretty_key(key: str) -> str:
    """What is written on the keycap, from what Textual calls it."""
    NAMES = {"enter": "⏎", "escape": "Esc", "space": "Space", "tab": "Tab",
             "shift+tab": "Shift+Tab", "up": "↑", "down": "↓", "left": "←",
             "right": "→", "question_mark": "?", "slash": "/", "plus_sign": "+",
             "minus": "-", "backspace": "⌫", "full_stop": ".", "exclamation_mark": "!"}
    if key in NAMES:
        return NAMES[key]
    if key.startswith("ctrl+"):
        return "Ctrl+" + key[5:].upper()
    if key.startswith("f") and key[1:].isdigit():
        return key.upper()
    return key


def keys_tables() -> str:
    """The shortcuts page's body, derived from `tools/keymap.py`.

    Nothing here is a key list somebody wrote: every row is walked out of the classes
    that bind it, so the page regenerates when a binding changes and a parity test fails
    until it has. The *rules* the tables obey live in `design/tui.md`, which is where
    the reasons are.
    """
    import keymap

    rows = keymap.screen_bindings()

    def table(section_id: str, title: str, eyebrow: str, body_rows: list[str]) -> str:
        return (f'<section class="ref" id="{section_id}">\n<h3>{title}</h3>\n'
                f'<p class="eyebrow">{eyebrow}</p>\n<div class="cmds"><table><tbody>\n'
                + "\n".join(body_rows) + "\n</tbody></table></div>\n</section>")

    # Global: bound on the app itself, working from anywhere.
    global_rows = []
    seen = set()
    for row in keymap.global_keys():
        label = pretty_key(row["key"])
        if label in seen or row["key"] in ("tab", "shift+tab"):
            continue
        seen.add(label)
        global_rows.append(f"<tr><td><b>{label}</b></td>"
                           f"<td>{html_escape(row['description'])}</td></tr>")

    # Navigation: one row per gesture, every key that spells it.
    GESTURES = (("forward", "into the thing under the cursor — the object, the next "
                 "step, the tree node"),
                ("back", "back out — of the pane, the step, the section"),
                ("move", "move the cursor without committing to anything"),
                ("select", "toggle the thing under the cursor"),
                ("refresh", "ask the vCenter again"),
                ("actions", "everything that can be done to the object, in one pane"),
                ("related", "what this object touches"),
                ("identifiers", "copy the name, the moref, the path"))
    nav_rows = []
    for gesture, meaning in GESTURES:
        keys = sorted({pretty_key(r["key"]) for r in rows if r["gesture"] == gesture},
                      key=lambda label: (len(label) > 1, label))
        if not keys:
            continue
        nav_rows.append(f"<tr><td><b>{' · '.join(keys)}</b></td><td>{meaning}</td></tr>")

    # Context: the letters a narrow pane may spend, from the one exception list.
    context_rows = []
    for key, surface in sorted(keymap.EXCEPTIONS):
        described = next((r["description"] for r in rows
                          if r["key"] == key and r["surface"] == surface), "")
        context_rows.append(f"<tr><td><b>{pretty_key(key)}</b> · {surface} pane</td>"
                            f"<td>{html_escape(described)}</td></tr>")

    # Operations: what lives behind `x`, deduplicated across the types that share a verb.
    op_rows = []
    seen_ops = set()
    for entry in sorted(keymap.operation_entries(),
                        key=lambda e: (e["key_label"].lower(), e["label"])):
        mark = (entry["key_label"], entry["label"])
        if mark in seen_ops:
            continue
        seen_ops.add(mark)
        note = " ⚠" if entry["destructive"] else ""
        op_rows.append(f"<tr><td><b>{html_escape(entry['key_label'])}</b></td>"
                       f"<td>{html_escape(entry['label'])}{note}</td></tr>")

    return "\n".join((
        table("keys-global", "From anywhere", "Bound on the app itself", global_rows),
        table("keys-navigation", "Navigation", "The same gesture on every screen",
              nav_rows),
        table("keys-context", "Context keys",
              "A narrow pane may spend a letter — each pair has its reason in "
              "design/tui.md", context_rows),
        table("keys-operations", "Inside the actions pane",
              "Two keystrokes from anything irreversible, never one — ⚠ does not "
              "come back", op_rows),
    ))


def html_escape(text: str) -> str:
    import html

    return html.escape(text, quote=False)


def keys_page() -> Page:
    """The shortcuts reference, generated so it cannot lie about being current."""
    return Page(
        slug="keys",
        title="The keyboard",
        blurb="keys — every binding, derived from the code",
        intro="""<p>Four kinds of key and nothing else: navigation that is the same on
        every screen, a handful of global keys, catalog CRUD where a screen manages this
        tool&#x27;s own records, and one door — <b>x</b> — to everything that changes a
        vSphere object. The rules and their reasons are
        <a href="https://github.com/tsugliani/zcli-vsphere/blob/main/design/tui.md#the-keys">design/tui.md §The keys</a>;
        the tables below are walked out of the code by <code>tools/keymap.py</code> on
        every site build, which is why this page can say what a hand-written one cannot:
        it is current, and a test fails when it is not.</p>""",
        cases=(
            Case(
                slug="keys-help",
                title="The help overlay",
                prose="""Press <b>?</b> anywhere. What it lists is this page's shorter
                twin, drawn from the same bindings.""",
                tui="help_overlay",
                keys="?",
            ),
        ),
        extra=keys_tables(),
    )


def release_slug(version: str) -> str:
    return "changelog-" + version.replace(".", "-")


def release_pages() -> tuple[Page, ...]:
    """One page per release, newest first, and the working tree's own page above them.

    The releases page was one long scroll of every version — the same shape the whole site
    was rebuilt out of. A reader who upgraded from 0.2.5 wants 0.3.0 and nothing else, and
    a version's pictures are its own.

    The page at the top is `main`: what has landed since the last tag, written the same way
    as a release so that cutting one is a rename rather than a new page. It is the only one
    that can legitimately have no pictures at all — right after a release, nothing has
    changed yet.
    """
    pages = [Page(slug=MAIN_SLUG, title="Current main branch",
                  blurb="Landed since the last release, not shipped yet",
                  parent="changelog")]
    pages += [Page(slug=release_slug(release.version), title=f"v{release.version}",
                   blurb=f"Released {release.date}", parent="changelog")
              for release in RELEASES]
    return tuple(pages)


# Which sections of the long-form writing each chapter carries. A chapter with none is one
# whose whole content is its own cases — `history` is the one, and it is a chapter rather
# than a topic because "what happened to this object" is a question about the object rather
# than a fifth thing the tool does.
# The reference, one page per part of the command tree — which is the shape a reader
# arrives with: they have `zcli-vsphere vapp` in their hand and want the page about vApps,
# not the page about "lifecycle". Each entry is the page, the chapters of written prose it
# carries, and the command namespaces it documents; the commands themselves are generated
# from the tree by `tools/command_ref.py` and appended to the page.
#
# Ordered the way the work goes: find something, read it, act on it, then the containers,
# the catalogue, the history, and the two pages about the tool rather than the estate.
# Every top-level name belongs to exactly one page, and a test says so — a command group
# documented nowhere is the failure this table exists to prevent.
CHAPTERS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("search", ("find",), ("ls", "find", "related", "inspect", "index")),
    ("objects", ("read",), ()),
    ("vm", ("operate",), ("vm",)),
    ("hosts", (), ("host", "cluster", "pool")),
    ("storage", ("storage",), ("datastore", "policy")),
    ("vsan", (), ("vsan",)),
    ("network", ("network",), ("network",)),
    ("organise", (), ("folder", "vapp", "tag", "protected")),
    ("templates", ("deploy", "lifecycle"), ("template",)),
    ("activity", (), ("task", "event", "alarm")),
    ("env", ("connect",), ("env", "config", "doctor")),
    ("automate", ("automate",), ()),
    ("tui", ("appearance",), ("tui",)),
)


def reference_chapters() -> tuple[Page, ...]:
    """One page per chapter, with every subsection on it as a case.

    The writing was already there — a section of prose and a picture or two per subsection,
    each written against a real screen — and it was spread over sixty-nine pages nested two
    deep in a rail. A reference is read by scanning and by searching, and both want the
    chapter in one place. What each subsection gains here is the *pair*: the pane and the
    command behind two tabs, from `PAGE_SHOTS`.
    """
    import sys
    from dataclasses import replace
    from pathlib import Path as _Path

    sys.path.insert(0, str(_Path(__file__).resolve().parent))
    from shots import tui as tui_shot
    from spec_content import SECTIONS

    sections = {slug: (title, blurb, prose, subs)
                for slug, title, blurb, prose, subs in SECTIONS}
    written = {page.slug: page for page in CHAPTER_PAGES}

    from command_ref import commands_html

    pages = []
    for chapter, anchors, namespaces in CHAPTERS:
        base = written.get(chapter)
        if base is None:
            title, blurb, prose, _subs = sections[anchors[0]]
            base = Page(slug=chapter, title=title, blurb=blurb,
                        intro=f'<div class="prose">{prose}</div>')
        # A chapter with sections of its own takes them and drops the topic page's old
        # summary cases: they were written *because* the detail was three clicks away, and
        # the detail is now the paragraph below them — `op-actions` and `actions` were the
        # actions pane, twice, one above the other. A chapter with no sections is the other
        # way round: its cases are all it has.
        cases = [] if anchors else list(base.cases)
        for anchor in anchors:
            _title, _blurb, _prose, subsections = sections[anchor]
            for sub_id, sub_title, sub_prose, shots, extra in subsections:
                tui, cli, command = PAGE_SHOTS.get(sub_id, ("", "", ""))
                # The subsection's own screenshot comes first — it was chosen for the words
                # around it — and the mapping fills in whichever surface is missing.
                tui = shots[0] if shots else tui
                pictures = "".join(
                    f'<div class="shots one">{tui_shot(name, f"g-{sub_id}-{index}")}</div>'
                    for index, name in enumerate(shots[1:], start=1))
                cases.append(Case(slug=sub_id, title=sub_title,
                                  prose=f"{sub_prose}{extra}{pictures}",
                                  tui=tui, cli=cli, command=command))
        # The written half first, the generated half under it: a reader scanning for a flag
        # wants the table, and a reader learning the feature wants the prose that was
        # written against a real screen.
        pages.append(replace(base, cases=tuple(cases), parent="reference",
                             extra=base.extra + commands_html(namespaces)))
    return tuple(pages)


# The two pages under Gallery. Their bodies — every CLI capture, every TUI snapshot — are
# built in `build_site` (keyed by slug) rather than carried here, so importing `site_data`
# does not read two hundred SVGs. These are the stubs the nav and the section door read.
GALLERY_PAGES: tuple[Page, ...] = (
    Page(
        slug="gallery-cli",
        title="CLI captures",
        blurb="Every command, captured from a lab vCenter",
        intro="""<p>Every command this tool runs, captured against a live lab on each
        build and grouped by what it operates on. Each is the real output — the same
        captures the use cases pair with a pane — drawn full width to browse.</p>""",
    ),
    Page(
        slug="gallery-tui",
        title="TUI captures",
        blurb="Every screen the terminal app renders",
        intro="""<p>Every screen the TUI draws, grouped by kind — the explorer and its
        views, a single object's detail page, the panes, wizards and overlays. Each is a
        real snapshot a test renders, drawn full width to browse.</p>""",
    ),
)


def _all_pages() -> tuple[Page, ...]:
    """The seven topics, each followed by the pages under it.

    Seven rather than eleven, and two levels rather than three: somebody arriving at a tool
    they have not installed should be able to hold the whole site in their head — what it
    is, how to get it, what changed, what it is *for*, everything it draws, everything it
    does, and who wrote it.
    """
    from dataclasses import replace

    under: dict[str, tuple[Page, ...]] = {
        "changelog": release_pages(),
        "use-cases": USE_CASE_PAGES,
        "gallery": GALLERY_PAGES,
        "reference": (*reference_chapters(), keys_page()),
        "about": ABOUT_PAGES,
    }
    out: list[Page] = []
    for page in TOPICS:
        out.append(page)
        out.extend(replace(child, parent=page.slug) for child in under.get(page.slug, ()))
    return tuple(out)


PAGES: tuple[Page, ...] = _all_pages()
