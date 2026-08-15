"""What the website is: pages, and the use cases on them.

Structured rather than sequential. The old page was one scroll with every screenshot on
it, which was fine at four features and unreadable at forty — a reader looking for "how do
I find a VM by MAC" had to know it was two thirds of the way down.

A *use case* is one question and both answers: the pane the TUI opens and the command the
CLI runs, as two tabs over the same thing. That pairing is the point of the rebuild. The
TUI is the default tab because it is what somebody opens first; the CLI tab is the same
question asked in a way you can put in a script.

Shots: `tui=` names a snapshot from `tests/__snapshots__/test_tui_snapshot`, so a screen
cannot appear here unless a test renders it. `cli=` names a capture from
`docs/website/assets/cli`, written by `tools/cli_shots.py` against a real vCenter.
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
class Page:
    slug: str
    title: str
    blurb: str = ""
    intro: str = ""
    cases: tuple[Case, ...] = field(default_factory=tuple)
    extra: str = ""        # raw HTML appended after the cases
    # The topic this page sits under in the rail. Empty for a topic page itself.
    parent: str = ""


def guide_pages(anchor: str) -> list[Page]:
    """One page per subsection of a topic, instead of one long page for the topic.

    Reported on the first rebuild: the pages were still long. They were — a topic page
    carried its use cases *and* the whole of the old page's writing about that topic, which
    is four screens of scrolling in a site whose point was to stop scrolling. Each
    subsection is a page now, and the rail nests them under their topic.
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from shots import tui as tui_shot
    from spec_content import SECTIONS

    for slug, _title, _blurb, _prose, subsections in SECTIONS:
        if slug != anchor:
            continue
        pages = []
        for sub_id, sub_title, sub_prose, shots, extra in subsections:
            pictures = "".join(
                f'<div class="shots one">{tui_shot(name, f"g-{sub_id}-{index}")}</div>'
                for index, name in enumerate(shots))
            pages.append(Page(
                slug=sub_id, title=sub_title, blurb="", parent=anchor,
                extra=f'<div class="prose wide-prose">{sub_prose}</div>{extra}{pictures}'))
        return pages
    raise KeyError(f"no section named {anchor!r}")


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
        intro="""<p>A CLI and a TUI over the vSphere API, built around the first ten
        minutes of a problem: <em>find it, see everything about it, see what happened to
        it, change one thing safely</em> — across several vCenters at once.</p>
        <p>Both surfaces know the same things. Every section a detail page draws,
        <code>info</code> prints; every list the pane offers, a command prints. That is
        held by tests that compare the two rather than by anybody remembering, and the
        pages here show them side by side so you can check.</p>""",
        cases=(
            Case(
                slug="explorer",
                title="The explorer, and the same inventory as a list",
                prose="""Four hierarchies — hosts and clusters, VMs and folders, storage,
                networks — the same four the vSphere client has, so nothing has to be
                learned. The list views are the same objects with the columns an operator
                sorts by.""",
                tui="explorer_hosts_and_clusters",
                cli="vm-list",
                keys="1",
                command="zcli-vsphere vm list --limit 8",
            ),
        ),
    ),
    Page(
        slug="find",
        title="Finding",
        blurb="By name, address, MAC or guest hostname — across every vCenter",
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
                command="zcli-vsphere -e cloud find vcsa",
            ),
            Case(
                slug="by-address",
                title="By address or MAC",
                prose="""A partial MAC works — the last three octets are what a switch port
                shows you — and so does a partial address.""",
                tui="palette_finds_a_mac_address",
                cli="find",
                keys="Ctrl+K",
                command='zcli-vsphere -e "cloud, timetest" find 98:0a:82',
                note="""The command takes a list of environments, and every row says which
                vCenter it came from. One that will not answer falls back to its cached
                index, with the age on the row.""",
            ),
        ),
    ),
    Page(
        slug="objects",
        title="Reading an object",
        blurb="Everything the page shows, one section at a time",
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
                command='zcli-vsphere vm info vcsa -s "identity, utilisation, vmware-tools"',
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
                command='zcli-vsphere host info esxi11 -s "state, hardware, load"',
            ),
            Case(
                slug="host-storage",
                title="A host's storage devices",
                prose="""Which of twenty-six identical drives are in use, and by what. The
                claims come from the host's own configuration; a device nothing mounted
                accounts for is checked against the partition table, so a detached
                datastore reads <em>vmfs unmounted</em> rather than <em>none</em>.""",
                cli="host-storage",
                command="zcli-vsphere host info esxi11 -s storage-devices",
                note="""<em>none</em> is what somebody reads immediately before
                reformatting a disk, which is why the unmounted case is orange.""",
            ),
            Case(
                slug="host-network",
                title="A host's network",
                prose="""The switch topology with the uplinks joined to their portgroups,
                then every VMkernel port with the services it carries.""",
                cli="host-network",
                command='zcli-vsphere host info esxi11 -s "network-topology, vmkernel-ports"',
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
                command="zcli-vsphere ds info NFS-01",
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
                command="zcli-vsphere inspect esxi11",
            ),
        ),
    ),
    Page(
        slug="history",
        title="What happened",
        blurb="Events and tasks, on the object or on the whole vCenter",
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
                command="zcli-vsphere events esxi11 -n 8",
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
                command="zcli-vsphere vm tasks",
            ),
        ),
    ),
    Page(
        slug="operate",
        title="Operating",
        blurb="Power, maintenance, migration and network changes",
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
                command="zcli-vsphere vm net targets vcsa",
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
                cli="updates",
                keys="x  u",
                command='zcli-vsphere -e "cloud, timetest" updates',
            ),
        ),
    ),
    Page(
        slug="lifecycle",
        title="Templates and deployment",
        blurb="A catalogue of OVAs, synced and deployed with the answers filled in",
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
        title="Automating",
        blurb="--json everywhere, exit codes that mean something, and the log",
        intro="""<p>Everything the TUI does has a command behind it, and everything a
        command prints has a machine-readable form. What follows is how to shape it, how
        to branch on it, and what to send when it went wrong on somebody else's
        machine.</p>""",
    ),
    Page(
        slug="reference",
        title="Reference",
        blurb="Conventions, the keymap, exit codes and the object model",
        intro="""<p>The parts that are the same everywhere: the global options and how a
        value resolves, how an ambiguous name is refused, what the TUI answers to, what a
        script can branch on, and how the whole thing is put together.</p>""",
        extra=("".join(_reference(name) for name in
                       ("install", "conventions", "identity", "sections", "keymap",
                        "errors", "objects"))),
    ),
    Page(
        slug="compare",
        title="How it compares",
        blurb="Honestly: what it is faster at, and what it is not",
        extra=_reference("compare"),
    ),
    Page(
        slug="verification",
        title="Verification",
        blurb="Three tiers, and four guards on the live one",
        extra=_reference("testing"),
    ),
)


# The topic pages carry the use cases; the writing that used to sit under them is now one
# page per subsection, nested in the rail. Long pages were the thing being fixed.
CHILDREN: dict[str, tuple[str, ...]] = {
    "find": ("find",),
    "objects": ("read", "storage", "network"),
    "operate": ("operate",),
    "lifecycle": ("deploy", "lifecycle"),
    "reference": ("connect", "appearance"),
    "history": (),
    "automate": ("automate",),
    "index": (),
}


def _all_pages() -> tuple[Page, ...]:
    """Topics, each followed by its children — and a child's `parent` is the *topic*.

    `guide_pages` sets it to the section it came from, which is a detail of where the
    writing lives rather than of where the reader finds it.
    """
    from dataclasses import replace

    out: list[Page] = []
    for page in TOPICS:
        out.append(page)
        for anchor in CHILDREN.get(page.slug, ()):
            out.extend(replace(child, parent=page.slug) for child in guide_pages(anchor))
    return tuple(out)


PAGES: tuple[Page, ...] = _all_pages()
