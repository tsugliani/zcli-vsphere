#!/usr/bin/env python3
"""Build the zcli-vsphere build book.

The screens are the same SVGs the snapshot suite exports; the narrative around them comes
from ``book_data.py`` so prose and code stay in one repository and one commit.

pytest-textual-snapshot normalises the SVG class names (``terminal-r1``, ``terminal-r2``
…) so snapshots are deterministic. That makes the files byte-stable but means two SVGs on
one page would fight over the same class names — ``terminal-r1`` is amber in one screen
and green in another. Every class, id and clip-path reference is therefore rewritten with
a per-screen prefix before inlining.
"""

from __future__ import annotations

import base64
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAPS = ROOT / "tests/__snapshots__/test_tui_snapshot"

# Display order and captions: the story the screens tell, not alphabetical.
SCREENS = [
    ("test_env_manager_first_run", "First run · nothing configured",
     "Launching with no config lands here rather than erroring out. The header says what "
     "state you are in and the footer says which key fixes it."),
    ("test_env_add_form", "Environment form",
     "Every field the CLI prompts for. The TLS toggle renders <code>[x]</code> or <code>[ ]</code> — the "
     "same box every list in the app draws, because Textual's own checkbox distinguishes its states by "
     "colour alone and had been displaying an unchecked box as checked — issue 24. <kbd>Enter</kbd> "
     "tests <em>then</em> saves — there is no way to store an environment that has never "
     "connected. A successful first-run save connects you straight through."),
    ("test_env_add_form_filled", "Environment form · answered",
     "The same form with a value in every field. Worth its own frame because the empty one only shows "
     "what is asked for: this shows what an answer looks like, including that the password is masked "
     "<em>as you type it</em> — the question anyone typing a vCenter administrator password into a "
     "terminal actually has. The name is what you will type after <code>-e</code> for the rest of the "
     "environment's life, which is the argument for <code>cloud</code> over <code>vcsa-prd-fra1</code>."),
    ("test_env_probe", "Connection probe · Enter or t",
     "What <em>test</em> actually tests, streamed a stage at a time rather than reported at the end. "
     "<em>Could not connect</em> is useless; knowing that TCP and TLS were fine and the login was refused "
     "is the difference between a fix and a guess. The last two stages are not connectivity at all: "
     "<code>scope</code> counts what this account can see, so a restricted service account announces "
     "itself before you wonder why the inventory looks short, and <code>privs</code> checks the four "
     "privileges the import path needs — because discovering you cannot import an OVA <em>after</em> "
     "uploading a gigabyte of it is the failure this whole tool exists to avoid. A failed stage stops "
     "the probe and nothing is saved."),
    ("test_env_manager_shows_what_is_in_the_tree", "Environments · several in the tree",
     "<kbd>c</kbd> connects a vCenter <em>without</em> switching to it — which is what "
     "<kbd>Enter</kbd> does, and why it is a different key: connecting three environments and "
     "then going to look at the tree should not have moved the active session three times on "
     "the way. <code>IN TREE</code> is a glyph and a word, never a colour alone, the same rule "
     "the TLS column follows. The active environment cannot be dropped: it is what the header "
     "names and what everything without a row of its own reads — issue&nbsp;190."),
    ("test_explorer_with_two_vcenters", "Explorer · two vCenters",
     "One root per connected environment. With a single vCenter the tree opens to the clusters "
     "as it always has; with several only the roots open, because three estates expanded at "
     "once is a thousand-line tree in which the second vCenter is off the bottom of the screen "
     "— the one thing a multi-vCenter tree exists to show. Every row is stamped with the "
     "session it came from, and the parenthood index is built per vCenter: morefs are unique "
     "within one and not across several. Only resource pools and vApps start closed — "
     "everything else is the shape of the estate, and collapsing the datacenters to make room "
     "for a second vCenter degraded the case almost everyone is in — issue&nbsp;192."),
    ("test_env_manager", "Environment manager · Ctrl+E",
     "Full CRUD: <kbd>a</kbd> add, <kbd>e</kbd> edit, <kbd>t</kbd> test, <kbd>d</kbd> delete, "
     "<kbd>s</kbd> set default, <kbd>Enter</kbd> connect. Columns are sized to their content, and two "
     "markers with a legend separate <em>connected now</em> from <em>saved default</em> — see issues 25 "
     "and 26."),
    ("test_detail_screen_vm", "Object detail &amp; actions · Enter",
     "The screen the footer had been promising. <kbd>Enter</kbd> on any object opens everything known about "
     "it beside everything you can do to it. Actions declare their own preconditions, so an action you cannot "
     "use says <em>needs on</em> instead of failing when pressed. Destructive ones state the consequence "
     "before running."),
    ("test_related_picker", "Related objects · v",
     "Every object a page mentions is somewhere you can go. From a VM: the host running it, the cluster "
     "that host belongs to, the datastores its disks sit on, the portgroups its NICs are in, its vApp and "
     "its folder. From a vApp, its members. Grouped by type, because <em>which datastore</em> and "
     "<em>which network</em> are different questions. The filter is always on — a host on a busy cluster has "
     "sixty-six related objects, and scrolling to one of them is not navigation — with the arrows, "
     "<kbd>Enter</kbd> and double-click on whatever is left. See issues 111, 112 and 114."),
    ("test_detail_screen_datastore", "Object detail · a read-only type",
     "A datastore has no actions of its own, and says so rather than showing an empty pane — its useful "
     "operations belong to the objects inside it."),
    ("test_log_viewer", "Logs · F12",
     "The same records that go to the file, shown where the operator already is — so "
     "<em>what just happened</em> does not mean leaving the app to find a path that differs on "
     "every platform. Levels carry loguru's own colours in this app's palette, and are bold as "
     "well as coloured, because state is never conveyed by colour alone here. It replaced an "
     "eight-row strip on <kbd>Ctrl+L</kbd> that toggled a box nothing ever filled: the buffer "
     "behind it had been written to since the first commit and read by nothing at all — "
     "issue&nbsp;186."),
    ("test_log_viewer_at_warning", "Logs · raised to ERROR",
     "<kbd>+</kbd> and <kbd>-</kbd> move the threshold, the same keys that adjust a value in "
     "Settings. It is a <em>display</em> threshold and the title says what it is hiding — "
     "<code>1 of 11 buffered</code> — because the file sink stays at DEBUG whatever this says, "
     "so turning it down can never cost you the line you would have wanted afterwards. An "
     "empty-looking viewer is never mistaken for a quiet application."),
    ("test_help_overlay", "Help · ?",
     "Added because both managers were unreachable in practice: <kbd>Ctrl+E</kbd> and <kbd>Ctrl+T</kbd> "
     "worked, but nothing on screen said so. Grouped by task rather than alphabetically."),
    ("test_explorer_hosts_and_clusters", "Explorer · Hosts &amp; Clusters",
     "The landing screen. VMs nest under their <em>host</em> — that edge comes from "
     "<code>runtime.host</code>, not from the inventory path, which is why the hierarchy "
     "has to be per-lens."),
    ("test_explorer_vms_and_folders", "Explorer · VMs &amp; Folders",
     "Same tree, different parentage: <kbd>Tab</kbd> cycles the four lenses. Folders come "
     "from the path here, and vSphere's four hidden root folders are skipped."),
    ("test_explorer_storage", "Explorer · Storage",
     "Datastores, with usage colour applied in the tree itself so a nearly-full one is "
     "visible before you select it."),
    ("test_explorer_networks", "Explorer · Networks",
     "Portgroups with their switch and VLAN. Type comes from the object class, never the "
     "name — your real environment has a DVPG literally called <code>VM Network</code>."),
    ("test_detail_screen_vapp", "vApp · its members, compared",
     "A vApp is a handful of VMs deployed together and read together, so each member "
     "carries a CPU and a memory bar rather than a pair of numbers. Active memory, not "
     "consumed: the question is which member is working, and consumed stays high long "
     "after a guest goes quiet. The bars are dropped, not squeezed, when the pane is too "
     "narrow for them."),
    ("test_search_pane", "Search · every object at once",
     "The other half of <kbd>Ctrl+K</kbd>: not <em>take me there</em> but <em>show me all of "
     "them, like this</em>. Filtering is always on, and one query reaches VMs, hosts and "
     "datastores at once."),
    ("test_search_view_options", "Search · view options",
     "<kbd>Ctrl+F</kbd>. Type, fields and sort in one pane — one key rather than three, because a "
     "pane whose filter is always on has no plain letters left and every mnemonic control key was "
     "already taken. The fields row states what it needs rather than doing nothing: fields belong "
     "to a type, so the choice appears once a type filter is applied."),
    ("test_network_list", "Flat list · Networks",
     "One widget, parameterised by object type. Two views use it now: the flat lists of "
     "VMs, hosts and vApps were removed once the explorer covered them, and these two "
     "stayed because their columns carry what a tree cannot."),
    ("test_datastore_list", "Flat list · Datastores",
     "Datastore clusters are listed with the datastores in them — the cluster first, its "
     "own shares under it, and the ones in no cluster last. Two types in one list because "
     "they are one question; the marker in the gutter and the TYPE column say which is "
     "which. Usage bars change colour at 75% and 90%."),
    ("test_detail_screen_datastore_cluster", "Datastore cluster",
     "What it holds, how full it is between them, and how Storage DRS treats it — the "
     "automation level, whether a VM's disks are kept together, and the thresholds it "
     "moves things at. `datastore cluster info` prints the same three sections."),
    ("test_palette_groups_every_type", "Ctrl+K · everything, grouped",
     "<code>zpod</code> hits seven kinds of object and shows all seven. Fixed group order, three rows per "
     "group, and a line naming what was hidden. <kbd>↑↓</kbd> move the cursor, <kbd>Enter</kbd> or a "
     "double-click opens it, <kbd>Ctrl+O</kbd> expands a group — see issues 107 to 110."),
    ("test_palette_prefix_scopes_to_one_group", "Ctrl+K · scoped by type",
     "<code>pg:mgmt</code> collapses to one group. Prefixes are <code>vm:</code> "
     "<code>h:</code> <code>cl:</code> <code>va:</code> <code>pg:</code> <code>ds:</code> "
     "<code>t:</code> — and the same shorthand works in the related-objects pane on <kbd>v</kbd>."),
    ("test_compute_picker", "Placement · choose compute",
     "Compute is the one placement answer with a shape — a pool inside a cluster — so it is a tree, and a "
     "modal one over the form that asked. Only the four types that are legal here: a cluster, its hosts, "
     "its resource pools and its vApps. The <em>Resources</em> pool is left out because it is the cluster; "
     "the vApps that hang under it are re-pointed so they stay reachable. What is picked here decides what "
     "the datastore and network fields may offer — issues 128 and 130."),
    ("test_sync_placement_question", "Sync · where should it go?",
     "On a vCenter with one datastore, sync just works. On one with twelve, it used to stop at "
     "<em>several datastores — choose one</em> and leave nothing to press. The refusal is right — "
     "guessing which datastore a template lands on is not a decision a tool should make — so it is now a "
     "question, carrying vCenter's own words for why it appeared. Asked once per batch, because five "
     "templates going to one vCenter is one decision — issue 127."),
    ("test_deploy_wizard", "Deploy from a template · D",
     "The Template Manager could sync a template onto a vCenter and then had nothing to say about using "
     "it. <kbd>D</kbd> lists the templates actually present on this environment — the catalog is a local "
     "file and says nothing about that — then asks for everything a clone needs on one page: name, "
     "cluster, datastore, folder, a target portgroup per NIC the template carries, and the OVF properties "
     "pre-answered from the catalog. Placement is picked from what this vCenter has, so a datastore name "
     "cannot be mistyped. A property whose name says <em>password</em> is masked: this screen gets read "
     "over shoulders — issue 125."),
    ("test_palette_finds_a_mac_address", "Ctrl+K · by MAC address",
     "The search a troubleshooting session actually starts from: a MAC off a switch port or a DHCP lease, "
     "and the VM that owns it. <code>00:50:56:d1:2d:fd</code> or <code>50:56:d1</code> or "
     "<code>005056d12dfd</code> all find it — separators are stripped from both sides. MACs are not on the "
     "collected row, so the index behind this is built on the first MAC-shaped query and cached: one call, "
     "0.22&nbsp;s for 77 VMs and 168 NICs on a production vCenter, then 1&nbsp;ms per search. A dot is "
     "deliberately not a separator, or <code>10.60.20.41</code> would look like a MAC — issue 117."),
    ("test_palette_finds_an_ip_address", "Ctrl+K · by IP address",
     "<code>10.60.20.4</code> from a firewall log or a ping that answered. The address comes from VMware "
     "Tools, so it is the guest's own answer rather than what the portgroup was supposed to hand out."),
    ("test_palette_finds_a_guest_hostname", "Ctrl+K · by guest hostname",
     "The guest's own name, which is not always the VM's — every workload here reports a "
     "<code>zpod.lab</code> domain that appears nowhere in its VM name, so this matches on "
     "<code>guest.hostName</code> alone. What none of these match is the inventory <em>path</em>: "
     "<code>vm</code> would otherwise select every object under a <code>/vm</code> folder, and the query "
     "would stop meaning what it says — issue 116."),
    ("test_palette_no_matches", "Ctrl+K · no matches",
     "An empty result says so and offers escape, rather than a blank pane with movement hints for a list "
     "that is not there."),
    ("test_alarm_pane", "Alarms · 8",
     "Every triggered alarm on the vCenter, worst first, with the same colour rule as the rest of the app. "
     "Acknowledged alarms are marked <code>✓</code> and dimmed rather than given a column of their own — "
     "&ldquo;someone is on it&rdquo; describes the whole row, and the column it used to occupy pushed the "
     "table past the width of a standard terminal (issue&nbsp;46)."),
    ("test_alarm_pane_hides_acknowledged", "Alarms · unacknowledged only",
     "<kbd>a</kbd> hides what has already been picked up, and the summary still counts it so the number "
     "never silently changes meaning."),
    ("test_task_pane", "Recent tasks · 9",
     "Driven by <code>WaitForUpdatesEx</code>, not a timer: vCenter pushes each state and progress change "
     "as it happens, measured at <strong>0.04&nbsp;s</strong> to the first update. The footer states which "
     "mode is active — this fixture session has no SOAP endpoint behind it, so it honestly reports "
     "<em>polling</em> rather than claiming a liveness it does not have."),
    ("test_template_manager", "Template manager",
     "The catalog above, the property sheet below — your value against the value the OVA "
     "ships with. Real <code>zbox-13.6</code> keys, read from the live URL."),
    ("test_template_manager_empty", "Template manager · empty",
     "First-run state. Says what to press rather than showing an empty box."),
    ("test_template_add_form", "Cataloguing an OVA · a",
     "A name and a URL. The name is fixed once set — it is both the key the catalog stores the entry "
     "under and the name the template takes on every vCenter, so renaming here would silently orphan a "
     "synced copy. Saving reads the descriptor immediately: a ranged GET of about 2 MB off the front of "
     "the archive, not the gigabyte behind it, which is where the property list, the networks and the "
     "disk sizes come from."),
    ("test_template_property_sheet", "OVF properties · p",
     "Every configurable property on one screen. One property per keystroke-and-dialog was the first "
     "design and it was miserable — eight properties meant eight round trips through a picker — and they "
     "are answered together in practice anyway: hostname, address, gateway and DNS are one decision. "
     "An empty field visibly means <em>ask at deploy</em>, because the OVA's own default is the "
     "placeholder. Secrets are masked here as well as on the sheet: the one page you open to type a root "
     "password is the one page that must not print it back."),
    ("test_template_catalog_pair", "Template catalog · two versions",
     "Two versions of the same appliance is the ordinary case and the one the <code>DEFAULTS</code> "
     "column exists for: <code>6/8</code> against <code>0/8</code> says which of the two can be deployed "
     "without answering eight questions first. <code>ON ENV</code> is asked live against the connected "
     "vCenter, so switching environment changes that column and nothing else — the catalog is a local "
     "file and knows nothing about where its templates have been pushed."),
    ("test_sync_confirm", "Sync · the last screen before a gigabyte moves",
     "Planning resolves everything first — folder, datastore, network, transfer method — and then states "
     "it, because the next thing that happens is a long transfer. <code>sync</code> only ever creates; "
     "replacing an existing template needs <kbd>F</kbd>, so a mistyped key costs nothing rather than a "
     "destroyed template and a gigabyte."),
    ("test_sync_in_progress", "Sync · in flight",
     "The bar draws on the row it belongs to rather than in a status line, because several transfers can "
     "run at once and one line can only ever describe one of them. The worker belongs to the app, not to "
     "this screen: a worker owned by a screen is cancelled when the screen unmounts, and cancelling "
     "mid-lease leaves a half-imported VM and a stranded <code>HttpNfcLease</code> — so leaving the "
     "Template Manager, which is entirely reasonable during a two-minute upload, does not stop it."),
    ("test_vcenter_detail", "The vCenter itself · Enter on the root",
     "The explorer used to start at the datacenter — which is a thing <em>inside</em> a "
     "vCenter, so the tree quietly asserted otherwise and the vCenter had no row to select and "
     "no page to open. It has both now. The row is <em>built</em> rather than collected, from "
     "the session's <code>about</code> and the environment it connected with, because vSphere "
     "has no managed object for &ldquo;the vCenter&rdquo; — so the page costs no round trip, "
     "and the inventory counts are <code>len()</code> on caches the tree already filled. "
     "<kbd>U</kbd> fetches the release data — issue&nbsp;189."),
    ("test_host_detail_update_block", "A host · the same block",
     "The same question, answered in the same shape, through one renderer shared by both "
     "pages: an operator should not have to notice which kind of thing they are looking at to "
     "read it. A build is only ever compared with builds on its own release line, so a 7.0 "
     "host is offered 7.0 U3w and never 8.0."),
    ("test_detail_says_when_no_release_data_was_fetched", "A host · nothing fetched yet",
     "<em>No newer build</em> and <em>we have never looked</em> are not the same claim. While "
     "a separate Updates pane existed, this page showed no row at all and left the pane to "
     "explain the absence; with the pane gone, a silent page <em>is</em> the page saying "
     "everything is current. So it says which it is, and names the key that fixes it."),
    ("test_host_list_marks_what_is_behind", "Host list · the arrow, where you already look",
     "The <code>VER</code> column answers the question without going anywhere. Display text only: "
     "<code>--json</code> still carries the bare version, because a script branching on an ESXi version "
     "must not have to know what an arrow means. The column descriptor already has a <code>raw</code> "
     "hook for exactly this, which is why it cost one line rather than a second code path."),
]


# A Nerd Font subset, embedded so the page carries its own glyphs.
#
# Textual writes `font-family: Fira Code, monospace` into every SVG it exports, and Fira
# Code has no icons — so the object-type glyphs render as boxes for everyone whose machine
# happens not to have a patched font, which is most people. A CDN is not an option either:
# the artifact CSP blocks external font requests. Subsetting to the ~157 glyphs these
# screenshots actually use turns a 2.2 MB font into 8 KB of base64 that travels with the
# page and needs nothing installed.
FONT = Path(__file__).resolve().parent.parent / "zcli_vsphere" / "assets" / "mono-nf.woff2"
FONT_FAMILY = "zcli-mono"


def font_face() -> str:
    if not FONT.exists():
        return ""
    encoded = base64.b64encode(FONT.read_bytes()).decode()
    return (
        "@font-face{font-family:'" + FONT_FAMILY + "';"
        "src:url(data:font/woff2;base64," + encoded + ") format('woff2');"
        "font-display:block;}"
    )


def namespaced(svg: str, prefix: str) -> str:
    """Rewrite every ``terminal-*`` class, id and url() reference with a unique prefix."""
    svg = re.sub(r"\bterminal-", f"{prefix}-terminal-", svg)
    # Point the export at the embedded face instead of whatever the viewer happens to have.
    svg = svg.replace('font-family: "Fira Code";', f"font-family: '{FONT_FAMILY}', monospace;")
    svg = svg.replace("font-family: Fira Code, monospace;",
                      f"font-family: '{FONT_FAMILY}', monospace;")
    # Strip the fixed width/height so CSS can scale it; keep the viewBox for aspect ratio.
    svg = re.sub(r'<svg([^>]*?)\swidth="[\d.]+"', r"<svg\1", svg, count=1)
    return re.sub(r'<svg([^>]*?)\sheight="[\d.]+"', r"<svg\1", svg, count=1)


def extract(path: Path, prefix: str) -> str:
    text = path.read_text()
    start = text.index("<svg")
    from zcli_vsphere.block_cells import paint

    return namespaced(paint(text[start:]), prefix)


def issues_html() -> str:
    from book_data import ISSUES

    rows = []
    for issue in ISSUES:
        rows.append(f"""
      <article class="issue" id="issue-{issue['n']}">
        <header>
          <span class="num">{issue['n']:02d}</span>
          <div>
            <h3>{issue['title']}</h3>
            <p class="area">{issue['area']} &middot; <span class="tag t-{issue['tag']}">{issue['tag'].replace('-', ' ')}</span></p>
          </div>
        </header>
        <dl>
          <dt>Symptom</dt><dd>{issue['symptom']}</dd>
          <dt>Cause</dt><dd>{issue['cause']}</dd>
          <dt>Fix</dt><dd>{issue['fix']}</dd>
          <dt>Why this way</dt><dd class="why">{issue['why']}</dd>
        </dl>
      </article>""")
    return "\n".join(rows)


def features_html() -> str:
    from book_data import FEATURES

    out = []
    for group, items in FEATURES:
        rows = "\n".join(
            f"          <div class=\"feat\"><h4>{name}</h4><p>{note}</p></div>"
            for name, note in items
        )
        out.append(f"""
        <section class="fgroup">
          <h3>{group}</h3>
          <div class="feats">
{rows}
          </div>
        </section>""")
    return "\n".join(out)


def tests_html() -> str:
    from book_data import GUARDS, TESTS

    tiers = "\n".join(
        f"            <tr><td>{name}</td><td class=\"n\">{count}</td><td>{needs}</td><td>{note}</td></tr>"
        for name, count, needs, note in TESTS
    )
    guards = "\n".join(
        f"          <div class=\"guard\"><h4>{n}. {title}</h4><p>{body}</p></div>"
        for n, (title, body) in enumerate(GUARDS, 1)
    )
    return f"""
      <div class="tbl">
        <table>
          <thead><tr><th>Tier</th><th>Tests</th><th>Needs</th><th>Notes</th></tr></thead>
          <tbody>
{tiers}
          </tbody>
        </table>
      </div>

      <h3>The four live-test guards</h3>
      <div class="guards">
{guards}
      </div>"""


def build() -> str:
    parts: list[str] = []
    missing: list[str] = []

    for index, (name, title, note) in enumerate(SCREENS):
        path = SNAPS / f"{name}.svg"
        if not path.exists():
            missing.append(name)
            continue
        svg = extract(path, f"s{index}")
        parts.append(
            f"""
      <figure class="shot" id="{name}">
        <figcaption>
          <h2>{title}</h2>
          <p>{note}</p>
        </figcaption>
        <div class="frame">{svg}</div>
      </figure>"""
        )

    if missing:
        print(f"warning: missing snapshots: {', '.join(missing)}", file=sys.stderr)

    nav = "\n".join(
        f'        <li><a href="#{name}">{re.sub("&amp;", "&", title)}</a></li>'
        for name, title, _ in SCREENS
        if (SNAPS / f"{name}.svg").exists()
    )

    from book_data import ISSUES, TESTS

    return (
        TEMPLATE.replace("{{NAV}}", nav)
        .replace("{{FONT}}", font_face())
        .replace("{{SHOTS}}", "\n".join(parts))
        .replace("{{COUNT}}", str(len(parts)))
        .replace("{{ISSUES}}", issues_html())
        .replace("{{FEATURES}}", features_html())
        .replace("{{TESTS}}", tests_html())
        .replace("{{NISSUES}}", str(len(ISSUES)))
        # The masthead used to carry "149 unit · 23 live", typed in once and true for about
        # a week — on a page whose argument is that everything here is tested. It now comes
        # from the same table the tests section renders and a parity test checks.
        .replace("{{NTESTS}}", " &middot; ".join(
            f"{count} {name}" for name, count, *_ in TESTS))
    )


TEMPLATE = """<title>zcli-vsphere — build book</title>

<style>
{{FONT}}
  :root {
    --ground:#F3F3F0; --surface:#FBFBF8; --surface-2:#EDEDE7;
    --ink:#1A1F27; --ink-2:#444C58; --muted:#767F8C; --line:#DBDBD3; --line-2:#C6C6BC;
    --accent:#8C5F04; --amber:#F0C24B;
    --ok:#2C7A50; --warn:#A9541B; --crit:#AE3428; --info:#2C6A9F;
    --mono: ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace;
    --text: Charter, "Iowan Old Style", Palatino, Georgia, serif;
    color-scheme: light;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --ground:#13171D; --surface:#191E26; --surface-2:#212831;
      --ink:#D9DFE7; --ink-2:#A8B2BF; --muted:#78828F; --line:#29303A; --line-2:#38414D;
      --accent:#F0C24B; --ok:#61BC8D; --warn:#E0904F; --crit:#E4695E; --info:#6EA9DC;
      color-scheme: dark;
    }
  }
  :root[data-theme="dark"] {
    --ground:#13171D; --surface:#191E26; --surface-2:#212831;
    --ink:#D9DFE7; --ink-2:#A8B2BF; --muted:#78828F; --line:#29303A; --line-2:#38414D;
    --accent:#F0C24B; --ok:#61BC8D; --warn:#E0904F; --crit:#E4695E; --info:#6EA9DC;
    color-scheme: dark;
  }
  :root[data-theme="light"] {
    --ground:#F3F3F0; --surface:#FBFBF8; --surface-2:#EDEDE7;
    --ink:#1A1F27; --ink-2:#444C58; --muted:#767F8C; --line:#DBDBD3; --line-2:#C6C6BC;
    --accent:#8C5F04; --ok:#2C7A50; --warn:#A9541B; --crit:#AE3428; --info:#2C6A9F;
    color-scheme: light;
  }

  * { box-sizing: border-box; }
  body { margin:0; background:var(--ground); color:var(--ink);
         font-family:var(--text); font-size:16.5px; line-height:1.62;
         -webkit-font-smoothing:antialiased; }
  .wrap { max-width:1140px; margin:0 auto; padding:0 clamp(1rem,4vw,2.5rem); }
  a { color:var(--accent); text-underline-offset:2px; }
  code { font-family:var(--mono); font-size:0.855em; background:var(--surface-2);
         border:1px solid var(--line); padding:0.06em 0.32em; border-radius:2px; }
  h3 code, h4 code, dd code, p code, td code, li code { border:none; background:none; padding:0; }
  kbd { font-family:var(--mono); font-size:0.78em; font-weight:600; background:var(--surface-2);
        border:1px solid var(--line-2); border-bottom-width:2px; border-radius:3px;
        padding:0.05em 0.32em; white-space:nowrap; }

  header.mast { border-bottom:1px solid var(--line); background:var(--surface);
                padding:clamp(2.25rem,5vw,3.5rem) 0 clamp(1.5rem,3vw,2rem);
                margin-bottom:clamp(1.75rem,4vw,2.5rem); }
  .eyebrow { font-family:var(--mono); font-size:0.7rem; font-weight:600; letter-spacing:0.15em;
             text-transform:uppercase; color:var(--accent); margin-bottom:0.9rem; }
  h1 { font-family:var(--mono); font-size:clamp(1.7rem,4.5vw,2.6rem); font-weight:600;
       letter-spacing:-0.025em; margin:0 0 0.7rem; line-height:1.08; text-wrap:balance; }
  h1 .dim { color:var(--muted); font-weight:400; }
  .lede { max-width:66ch; margin:0; color:var(--ink-2); font-size:1.08rem; }
  .meta { display:flex; flex-wrap:wrap; gap:0.4rem 1.6rem; margin-top:1.5rem; padding-top:1.2rem;
          border-top:1px solid var(--line); font-family:var(--mono); font-size:0.75rem;
          color:var(--muted); }
  .meta b { color:var(--ink-2); font-weight:500; }

  nav.toc { background:var(--surface); border:1px solid var(--line); border-radius:2px;
            padding:1rem 1.25rem; margin-bottom:2.5rem; font-family:var(--mono); font-size:0.78rem; }
  nav.toc p { margin:0 0 0.6rem; font-size:0.68rem; letter-spacing:0.14em; text-transform:uppercase;
              color:var(--muted); font-weight:600; }
  nav.toc ol { list-style:none; margin:0; padding:0; display:grid;
               grid-template-columns:repeat(auto-fit,minmax(14rem,1fr)); gap:0.15rem 1.5rem; }
  nav.toc a { color:var(--ink-2); text-decoration:none; display:block; padding:0.2rem 0; }
  nav.toc a:hover { color:var(--ink); text-decoration:underline; }
  nav.toc a:focus-visible { outline:2px solid var(--amber); outline-offset:1px; }

  section.part { margin:0 0 clamp(3rem,6vw,4.5rem); scroll-margin-top:1.5rem; }
  section.part > h2 { font-family:var(--mono); font-size:clamp(1.3rem,2.8vw,1.65rem); font-weight:600;
       letter-spacing:-0.015em; margin:0 0 0.4rem; padding-bottom:0.5rem;
       border-bottom:1px solid var(--line-2); }
  section.part > .sub { margin:0 0 2rem; color:var(--ink-2); max-width:70ch; }

  /* ── issues ──────────────────────────────────────────────────────── */
  .issue { background:var(--surface); border:1px solid var(--line); border-radius:2px;
           padding:1.1rem 1.3rem; margin-bottom:1.1rem; scroll-margin-top:1.5rem; }
  .issue header { display:flex; gap:1rem; align-items:baseline; margin-bottom:0.85rem; }
  .issue .num { font-family:var(--mono); font-size:1.5rem; font-weight:600; color:var(--line-2);
                line-height:1; flex:none; }
  .issue h3 { font-family:var(--mono); font-size:1rem; font-weight:600; margin:0 0 0.2rem;
              letter-spacing:-0.01em; text-wrap:balance; }
  .issue .area { margin:0; font-family:var(--mono); font-size:0.72rem; color:var(--muted);
                 letter-spacing:0.02em; }
  .tag { display:inline-block; padding:0.02em 0.4em; border-radius:2px; font-size:0.68rem;
         letter-spacing:0.04em; background:var(--surface-2); color:var(--ink-2);
         border:1px solid var(--line-2); }
  .t-worst { background:var(--crit); color:var(--surface); border-color:var(--crit); }
  .t-security { background:var(--warn); color:var(--surface); border-color:var(--warn); }
  .t-latent, .t-surprise, .t-api-drift { border-color:var(--warn); color:var(--warn); }
  .t-caught-by-test { border-color:var(--ok); color:var(--ok); }
  .t-spec-was-wrong, .t-deviation { border-color:var(--info); color:var(--info); }
  /* Found by the person using it rather than by a test or by me — worth marking as its
     own kind, because it is the kind that says which checks were missing. */
  .t-reported { border-color:var(--info); color:var(--info); }

  .issue dl { margin:0; display:grid; grid-template-columns:7.5rem minmax(0,1fr); gap:0.35rem 1rem; }
  @media (max-width:640px) { .issue dl { grid-template-columns:minmax(0,1fr); gap:0.1rem; }
                             .issue dt { margin-top:0.6rem; } }
  .issue dt { font-family:var(--mono); font-size:0.7rem; letter-spacing:0.1em; text-transform:uppercase;
              color:var(--muted); padding-top:0.28rem; }
  .issue dd { margin:0; color:var(--ink-2); }
  .issue dd.why { color:var(--ink); border-left:2px solid var(--amber); padding-left:0.8rem; }

  /* ── features ────────────────────────────────────────────────────── */
  .fgroup { margin-bottom:2rem; }
  .fgroup h3 { font-family:var(--mono); font-size:0.8rem; font-weight:600; letter-spacing:0.12em;
               text-transform:uppercase; color:var(--accent); margin:0 0 0.9rem; }
  .feats { display:grid; grid-template-columns:repeat(auto-fit,minmax(18rem,1fr)); gap:0.9rem; }
  .feat { background:var(--surface); border:1px solid var(--line); border-radius:2px;
          padding:0.85rem 1rem; }
  .feat h4 { font-family:var(--mono); font-size:0.86rem; font-weight:600; margin:0 0 0.35rem; }
  .feat p { margin:0; font-size:0.93rem; color:var(--ink-2); }

  /* A grid or flex item's automatic minimum size is its content, so the tests table and
     the wider terminal captures pushed their whole column past the viewport and the page
     scrolled sideways on a phone — even though each of those blocks already had its own
     overflow-x. The scroller only works once the track may be narrower than its contents. */
  main, section, .issue, .issue dd, .feats, .feat, .guards, .shot, .tbl { min-width:0; }
  /* Inline code is one long token by nature — a property path, a full command — and a
     token cannot wrap unless it is told it may. */
  code { overflow-wrap:anywhere; }

  /* ── tests ───────────────────────────────────────────────────────── */
  .tbl { overflow-x:auto; margin-bottom:2rem; }
  table { border-collapse:collapse; width:100%; min-width:34rem; font-family:var(--mono);
          font-size:0.8rem; font-variant-numeric:tabular-nums; }
  th { text-align:left; font-size:0.68rem; letter-spacing:0.11em; text-transform:uppercase;
       color:var(--muted); padding:0 0.9rem 0.45rem 0; border-bottom:1px solid var(--line-2); }
  td { padding:0.45rem 0.9rem 0.45rem 0; border-bottom:1px solid var(--line); color:var(--ink-2);
       vertical-align:top; }
  td:first-child { color:var(--ink); }
  td.n { text-align:right; color:var(--accent); font-weight:600; }
  .guards { display:grid; grid-template-columns:repeat(auto-fit,minmax(20rem,1fr)); gap:0.9rem; }
  .guard { background:var(--surface); border:1px solid var(--line); border-left:2px solid var(--ok);
           border-radius:2px; padding:0.85rem 1rem; }
  .guard h4 { font-family:var(--mono); font-size:0.84rem; font-weight:600; margin:0 0 0.3rem; }
  .guard p { margin:0; font-size:0.92rem; color:var(--ink-2); }

  /* ── screens ─────────────────────────────────────────────────────── */
  .shot { margin:0 0 clamp(2.25rem,5vw,3.25rem); scroll-margin-top:1.5rem; }
  .shot figcaption { margin-bottom:0.85rem; }
  .shot h3 { font-family:var(--mono); font-size:clamp(0.98rem,2.1vw,1.15rem); font-weight:600;
             margin:0 0 0.3rem; letter-spacing:-0.01em; }
  .shot p { margin:0; max-width:74ch; color:var(--ink-2); font-size:0.96rem; }
  .frame { background:#171C24; border:1px solid var(--line); border-radius:3px; padding:0.5rem;
           overflow-x:auto; }
  .frame svg { display:block; width:100%; height:auto; min-width:46rem; }

  footer.end { border-top:1px solid var(--line); margin-top:2rem; padding:1.75rem 0 4rem;
               font-family:var(--mono); font-size:0.74rem; color:var(--muted); }
  @media (prefers-reduced-motion:reduce) { * { transition:none !important; } }
</style>

<header class="mast">
  <div class="wrap">
    <div class="eyebrow">Build book &middot; written while building</div>
    <h1>zcli&#8209;vsphere <span class="dim">— what was built, what broke, and why it was fixed that way</span></h1>
    <p class="lede">A CLI and TUI for vSphere, built and verified against a live vCenter&nbsp;8.0.3. This
      records the {{NISSUES}} problems the build actually hit — including one where my own safety guard
      reported success while protecting nothing — and the reasoning behind each fix.</p>
    <div class="meta">
      <span><b>tests</b> {{NTESTS}}</span>
      <span><b>screens</b> {{COUNT}}, exported from the running app</span>
      <span><b>verified</b> 0.94&nbsp;GB OVA import in 68&nbsp;s</span>
      <span><b>lab</b> vcsa.cloud.zpod.io &middot; restored after every run</span>
    </div>
  </div>
</header>

<div class="wrap">
  <nav class="toc" aria-label="Contents">
    <p>Contents</p>
    <ol>
      <li><a href="#features">What was built</a></li>
      <li><a href="#issues">Issues &amp; fixes ({{NISSUES}})</a></li>
      <li><a href="#tests">How it is tested</a></li>
      <li><a href="#screens">The screens</a></li>
    </ol>
  </nav>

  <main>
    <section class="part" id="features">
      <h2>What was built</h2>
      <p class="sub">Everything below is implemented and exercised against a real vCenter, not a simulator.
        Where a claim is provable, the proof is named.</p>
{{FEATURES}}
    </section>

    <section class="part" id="issues">
      <h2>Issues &amp; fixes</h2>
      <p class="sub">In the order they were hit. Each records the symptom as it actually appeared — including
        the misleading ones — the real cause, the fix, and why that fix rather than an easier one.</p>
{{ISSUES}}
    </section>

    <section class="part" id="tests">
      <h2>How it is tested</h2>
      <p class="sub">The default run is hermetic. The live tier talks to a real vCenter and is therefore
        gated four separate ways — one of which had to be rewritten after it failed to gate anything.</p>
{{TESTS}}
    </section>

    <section class="part" id="screens">
      <h2>The screens</h2>
      <p class="sub">Exported straight out of Textual by the snapshot suite. Not mockups: this is the built
        application rendering the fixture inventory at 100&times;30.</p>
{{SHOTS}}
    </section>
  </main>

  <footer class="end">
    Regenerate with <code>uv run pytest -q --snapshot-update &amp;&amp; python tools/gallery.py</code>.<br>
    Narrative lives in <code>tools/book_data.py</code>, so prose and code ship in the same commit.
  </footer>
</div>
"""


if __name__ == "__main__":
    target = ROOT / "site/screens.html"
    target.write_text(build())
    size = target.stat().st_size
    print(f"wrote {target} ({size / 1024:.0f} KB)")
