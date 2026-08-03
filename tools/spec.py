"""Build docs/index.html — what zcli-vsphere is, section by section.

Every screenshot is a real SVG export of the real TUI running against the fixture
inventory in ``zcli_vsphere.demo``, which is shaped after a service-provider vCenter:
nested folders, a datastore cluster, distributed switches, vApps holding their VMs. No
mockups — if a screenshot here shows a feature, the feature runs.
"""

from __future__ import annotations

import base64
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAPS = ROOT / "tests" / "__snapshots__" / "test_tui_snapshot"
FONT = Path(__file__).with_name("assets") / "mono-nf.woff2"
OUT = ROOT / "docs" / "index.html"


def font_face() -> str:
    encoded = base64.b64encode(FONT.read_bytes()).decode()
    return ("@font-face{font-family:'zmono';"
            f"src:url(data:font/woff2;base64,{encoded}) format('woff2');font-display:block;}}")


def svg(name: str, prefix: str) -> str:
    """One exported screenshot, namespaced so several can share a page."""
    path = SNAPS / f"{name}.svg"
    if not path.exists():
        return ""
    text = path.read_text()
    body = text[text.index("<svg"):text.index("</svg>") + 6]
    body = re.sub(r"\bterminal-", f"{prefix}-terminal-", body)
    body = body.replace('font-family: "Fira Code";', "font-family: 'zmono', monospace;")
    body = body.replace("font-family: Fira Code, monospace;", "font-family: 'zmono', monospace;")
    body = re.sub(r'<svg([^>]*?)\swidth="[\d.]+"', r"<svg\1", body, count=1)
    return re.sub(r'<svg([^>]*?)\sheight="[\d.]+"', r"<svg\1", body, count=1)


# (id, eyebrow, title, prose, screenshots, extra html)
def keymap_html() -> str:
    """The key list, rendered from the application's own help overlay.

    Written out by hand here until it drifted: this panel still advertised `v` for related
    objects, `8` and `9` for the alarm and task panes, and a numbered view for every object
    type — none of which had been true since the keymap overhaul. There is one keymap and
    it lives in `zcli_vsphere.tui.help`, which a test holds to the real bindings.
    """
    import html as html_mod
    import sys
    from pathlib import Path as _Path

    sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))
    from zcli_vsphere.tui.help import SECTIONS as KEYS

    out = ['<div class="keys">']
    for heading, rows in KEYS:
        out.append(f'<div class="keys-head">{html_mod.escape(heading)}</div>')
        for key, what in rows:
            label = html_mod.escape(what).strip()
            if not key:
                # A continuation line: prose about the section, not a key.
                out.append(f'<div><span class="keys-note">{label}</span></div>')
                continue
            keys = " ".join(f"<kbd>{html_mod.escape(k)}</kbd>" for k in key.split("  "))
            out.append(f"<div>{keys}<span>{label}</span></div>")
    out.append("</div>")
    return "\n        ".join(out)


SECTIONS: list[tuple] = [
    (
        "connect", "Connecting", "Environments, encrypted and tested before they are saved",
        """Every vCenter you work with lives in one encrypted store — Fernet, with a
        <code>0600</code> keyfile — so credentials never sit in shell history or a dotfile.
        An environment is only written after it has connected: there is no way to save one
        that has never worked. <kbd>Ctrl+E</kbd> switches between them without leaving the
        app.""",
        ["env_manager", "env_add_form"],
        """<div class="cmds"><table><tbody>
        <tr><td>env add <span class="df">NAME --host H --user U</span></td><td>Prompts for anything omitted, tests, then saves.</td></tr>
        <tr><td>env list · info · test</td><td>Round-trip the credentials and report API version and latency.</td></tr>
        <tr><td>env use <span class="df">NAME</span></td><td>Set the default. <code>-e</code> overrides per command.</td></tr>
        </tbody></table></div>""",
    ),
    (
        "explore", "Exploring", "One tree, four hierarchies — the way vCenter means them",
        """An object's parent depends on the question. A host lives under a cluster; the
        same VM lives under a folder. So the explorer carries four lenses and
        <kbd>Tab</kbd> cycles them, with the type table deciding parenthood per lens rather
        than the inventory path alone. Under a cluster you get the hosts, then pools,
        vApps and every VM in it — a VM hangs off the <em>cluster</em>, because DRS moves
        it between hosts and a tree that reshuffles while you read it is worse than one
        that tells you slightly less.""",
        ["explorer_hosts_and_clusters", "explorer_storage", "explorer_networks"],
        """<p class="aside">vCLS agents are hidden here and only here — recognised by
        <code>config.managedBy</code>, never by name — and a cluster's root resource pool is
        not drawn at all, because it <em>is</em> the cluster.</p>""",
    ),
    (
        "search", "Finding", "One keystroke to anything, grouped by what it is",
        """<kbd>Ctrl+K</kbd> searches every object type at once and groups the hits in a
        fixed order, so the shape of the result does not move under your fingers between
        keystrokes. Prefixes scope it — <code>vm:</code>, <code>h:</code>, <code>ds:</code>
        — and an empty result offers the nearest names rather than a blank pane.""",
        ["palette_groups_every_type", "palette_prefix_scopes_to_one_group"],
        "",
    ),
    (
        "objects", "Reading an object", "Everything known about it, beside everything you can do to it",
        """<kbd>Enter</kbd> opens the full view. Actions declare their own preconditions, so
        one you cannot use says <em>needs on</em> instead of failing when pressed, and
        destructive ones state the consequence before they run. Storage is reported as three
        named quantities rather than a ratio: what the guest is configured for, what the
        datastore has actually given up — with the multiplier its storage policy explains —
        and what a thin disk could still take. The only percentage is the one that is real:
        guest filesystem usage, as VMware Tools reports it.""",
        ["detail_screen_vm", "detail_screen_datastore"],
        """<p class="aside"><kbd>v</kbd> opens anything the page lists — a vApp's VMs, the VMs
        on a datastore, the datastores in a cluster. <kbd>Ctrl+Y</kbd> copies any address,
        MAC, hostname or UUID on it.</p>""",
    ),
    (
        "templates", "Templates", "A catalogue of OVAs, pushed into whichever vCenter you are pointed at",
        """Add an OVA by URL and its descriptor is read immediately — about 2 MB, not the
        whole archive — so its OVF properties can be pre-answered on one sheet. Sync imports
        it over an <code>HttpNfcLease</code>, sets those properties and marks it a template.
        Transfers run in the background with a bar on their own row: several at once, and
        leaving the screen does not cancel them.""",
        ["template_manager"],
        """<div class="cmds"><table><tbody>
        <tr><td>template add <span class="df">NAME --url URL</span></td><td>Catalogue it and read the descriptor.</td></tr>
        <tr><td>template sync <span class="df">NAME...</span></td><td>Import, set properties, mark as template. <code>--dry-run</code> prints the resolved plan.</td></tr>
        <tr><td>template force-sync <span class="df">NAME</span></td><td>Replace what is already there — rename, import, then destroy the old one.</td></tr>
        <tr><td>template unsync <span class="df">NAME</span></td><td>Delete the copy on this vCenter, keep the catalogue entry.</td></tr>
        </tbody></table></div>""",
    ),
    (
        "watch", "Watching", "Alarms worst-first, and tasks pushed as they happen",
        """<kbd>4</kbd> is every triggered alarm on the vCenter. <kbd>5</kbd> is the recent
        task list, and it does not poll: a dedicated property collector blocks in
        <code>WaitForUpdatesEx</code> and vCenter pushes each change. Measured against a
        real vCenter, the first update arrives 0.04 s after a task is fired — and an idle
        pane costs nothing at all, because the call blocks server-side instead of returning
        an unchanged list.""",
        ["task_pane", "alarm_pane"],
        "",
    ),
    (
        "settings", "Settings", "Icons, or three letters and a colour",
        """<kbd>F10</kbd>. Object types are drawn with Nerd Font glyphs from the Font Awesome
        block — the one range that has survived every Nerd Font release — and turning them
        off gives coloured three-letter tags instead. Both forms are exactly four cells
        wide, so nothing reflows when you change your mind.""",
        ["settings_screen", "explorer_without_icons"],
        "",
    ),
]

CAPABILITIES = [
    ("Inventory", "VMs, hosts, clusters, datastores, datastore clusters, networks, "
                  "switches, folders, resource pools, vApps and templates — one batched "
                  "collector call per type, shared by every surface."),
    ("Lifecycle", "Deploy from a catalogued OVA with properties pre-answered, clone, "
                  "power and guest operations, hardware and device edits, disk grow, "
                  "portgroup moves across both backing types."),
    ("Hosts", "Maintenance mode, and services over <code>ServiceSystem</code> — SSH, the "
              "shell, ntpd — with running state and boot policy reported separately."),
    ("vApps", "Ordered power with the group sequence reported, membership, properties, "
              "and export to OVA or an OVF directory."),
    ("Console", "Send keystrokes over <code>PutUsbScanCodes</code>, take a screenshot, or "
                "copy a web/VMRC console link."),
    ("Scripting", "<code>--json</code> on everything, exit codes that distinguish "
                  "not-found from ambiguous from partial failure, and a resolver that "
                  "refuses to guess between two VMs of the same name."),
]


REFERENCE: list[tuple] = [
    (
        "install", "Running it", "Five ways in, one codebase",
        """A real package with a console script, plus a PEP 723 shim so a clone runs with
        nothing installed at all. A test parses both dependency lists and fails the build
        if they drift apart — it is the only thing keeping the two entry points honest.""",
        """<div class="cmds"><table><tbody>
        <tr><td>uvx zcli-vsphere</td><td>From PyPI, nothing installed.</td></tr>
        <tr><td>uvx --from git+… zcli-vsphere</td><td>Straight from a checkout URL.</td></tr>
        <tr><td>uv tool install zcli-vsphere</td><td>On the PATH permanently. <code>pipx</code> works the same way.</td></tr>
        <tr><td>uvx --from . zcli-vsphere</td><td>From a clone you are editing.</td></tr>
        <tr><td>./zcli-vsphere.py</td><td>PEP 723 inline deps — a clone and uv, nothing else.</td></tr>
        </tbody></table></div>""",
    ),
    (
        "conventions", "Conventions", "Global options, precedence, and output modes",
        """Every command takes the same globals, and every value resolves the same way:
        <strong>flag &gt; environment variable &gt; config</strong>. <code>--json</code> is
        available everywhere and always carries both identifiers, because a name is not
        unique in vSphere and a script should store the moref.""",
        """<div class="cmds"><table><tbody>
        <tr><td>-e · --env <span class="df">NAME</span></td><td>Which environment. <code>ZCLI_VSPHERE_ENV</code> overrides the saved default.</td></tr>
        <tr><td>--json</td><td>Machine values, never display text: <code>poweredOn</code>, not a glyph.</td></tr>
        <tr><td>-v · -q</td><td>Console log level. A rotating file sink is always on.</td></tr>
        <tr><td>-y · --yes</td><td>Skip confirmations. Never skips the linked-clone refusal.</td></tr>
        <tr><td>--insecure</td><td>Accept a self-signed certificate for this invocation.</td></tr>
        <tr><td>--dry-run</td><td>On sync and deploy: print the fully resolved plan and stop.</td></tr>
        </tbody></table></div>""",
    ),
    (
        "identity", "Identity", "Names are not unique, so the resolver refuses to guess",
        """Two VMs can share a name across folders, certainly across datacenters. Anything
        that takes an object accepts a name, an inventory path, a glob or a moref — and on
        an ambiguous name it prints every candidate with its path and power state, does
        nothing, and exits 4. Silently taking the first match is how the wrong VM gets
        destroyed.""",
        """<pre class="term">$ zcli-vsphere vm info zpod-dns
  <span class="r">✗ ambiguous</span>  3 objects are called zpod-dns
      vm-2110  /zpod-dc01/vm/Infrastructure/zpod-dns   <span class="g">● on</span>
      vm-4471  /zpod-dc01/vm/Workloads/zpod-dns        <span class="m">○ off</span>
      vm-9902  /zpod-dc01/vm/Templates/zpod-dns        <span class="m">○ off</span>
  <span class="m">use a path or a moref · exit 4</span></pre>""",
    ),
    (
        "keymap", "Keymap", "What the TUI answers to",
        """Every footer names the keys that screen actually binds — checked by a test, after
        three separate occasions where a footer advertised something nothing had
        implemented.""",
        keymap_html(),
    ),
    (
        "errors", "When it goes wrong", "Exit codes a script can branch on",
        """No tracebacks unless <code>-v</code>. Every error names what failed, what it knows,
        and the command that would fix it — and passwords, session tokens and NFC tickets are
        redacted at every log sink.""",
        """<div class="cmds"><table><tbody>
        <tr><td>0</td><td>Success.</td></tr>
        <tr><td>2</td><td>Usage: a flag, a value or a precondition the command can see is wrong.</td></tr>
        <tr><td>3</td><td>Not found — with the nearest names offered.</td></tr>
        <tr><td>4</td><td>Ambiguous: several objects match, nothing was done.</td></tr>
        <tr><td>5</td><td>The vCenter refused, or a task failed. Carries the fault message.</td></tr>
        <tr><td>6</td><td>Cannot connect, or the certificate was rejected.</td></tr>
        <tr><td>7</td><td>Partial: some objects succeeded and some did not. Every one was attempted.</td></tr>
        </tbody></table></div>""",
    ),
    (
        "objects", "Object model", "One descriptor per type, everything else is data",
        """Twelve object types × six surfaces is seventy-two places to forget something, so
        each type is described <em>once</em> as a frozen dataclass: the properties the
        collector fetches, the columns, the search fields, the icon and its colour, and how
        the explorer nests it. The palette searches every type because it iterates the
        registry; the flat views and the advanced search are one widget parameterised by a
        type, not a screen each.""",
        """<p class="aside">The rule the descriptor exists to enforce: <strong>no surface may
        touch a managed object attribute directly.</strong> A bare <code>vm.name</code> is a
        SOAP round trip; five attributes over two hundred VMs is a thousand of them. Every
        read goes through one batched <code>RetrievePropertiesEx</code> — and a detail page
        that needs more asks for exactly the objects it is showing, which took one page from
        two seconds to one tenth.</p>""",
    ),
    (
        "testing", "Verification", "Three tiers, and four guards on the live one",
        """Unit tests need nothing. The live tier needs a real vCenter and opts in twice: the
        environment must be named in <code>ZCLI_VSPHERE_TEST_ENV</code> <em>and</em> appear in
        an allow-list file. Everything it creates is named <code>zcli-vsphere-test-&lt;runid&gt;-*</code>,
        and an assertion runs immediately before any destroy — a test reaching for something it
        did not create fails rather than proceeds.""",
        """<div class="cmds"><table><tbody>
        <tr><td>unit</td><td>233 tests, including 25 SVG screen snapshots. No network, no config, no vCenter.</td></tr>
        <tr><td>live read-only</td><td>Inventory, batching bounds, descriptor parsing against real hardware.</td></tr>
        <tr><td>live mutating</td><td>Behind a second flag. Creates and destroys only its own prefixed objects.</td></tr>
        </tbody></table></div>""",
    ),
]

PAGE = """<style>
{font}
:root {{
  --paper:#FBFBFA; --ink:#0E1116; --muted:#5C6672; --line:#E3E5E4;
  --surface:#FFFFFF; --accent:#2F8F8F; --amber:#9A6B12; --code:#F3F5F6;
}}
@media (prefers-color-scheme: dark) {{
  :root {{
    --paper:#0E1116; --ink:#D9DEE4; --muted:#8B95A1; --line:#232A33;
    --surface:#141A21; --accent:#5FB6B6; --amber:#F0C24B; --code:#171D24;
  }}
}}
:root[data-theme="dark"] {{
  --paper:#0E1116; --ink:#D9DEE4; --muted:#8B95A1; --line:#232A33;
  --surface:#141A21; --accent:#5FB6B6; --amber:#F0C24B; --code:#171D24;
}}
:root[data-theme="light"] {{
  --paper:#FBFBFA; --ink:#0E1116; --muted:#5C6672; --line:#E3E5E4;
  --surface:#FFFFFF; --accent:#2F8F8F; --amber:#9A6B12; --code:#F3F5F6;
}}
* {{ box-sizing:border-box; }}
body {{
  margin:0; background:var(--paper); color:var(--ink);
  font:16px/1.65 ui-sans-serif,-apple-system,"Segoe UI",Inter,system-ui,sans-serif;
  -webkit-font-smoothing:antialiased;
}}
.wrap {{ max-width:1180px; margin:0 auto; padding:0 28px 96px; }}
.layout {{ display:grid; grid-template-columns:1fr; gap:0; }}
@media (min-width:1080px) {{
  .layout {{ grid-template-columns:190px 1fr; gap:56px; align-items:start; }}
  nav.rail {{ position:sticky; top:32px; }}
}}
nav.rail {{ font-size:.86rem; padding-top:80px; }}
@media (max-width:1079px) {{ nav.rail {{ display:none; }} }}
nav.rail p {{ margin:22px 0 8px; font-size:.68rem; letter-spacing:.13em;
              text-transform:uppercase; color:var(--muted); font-weight:660; }}
nav.rail a {{ display:block; padding:3px 0; color:var(--muted); text-decoration:none;
              border-left:2px solid transparent; padding-left:12px; margin-left:-14px; }}
nav.rail a:hover {{ color:var(--accent); border-left-color:var(--accent); }}
pre.term {{
  background:#12161C; color:#CED6E0; border:1px solid var(--line); border-radius:10px;
  padding:16px 18px; overflow-x:auto; font-size:.86rem; line-height:1.5; margin:28px 0 0;
}}
pre.term .g {{ color:#61BC8D; }} pre.term .r {{ color:#E4695E; }}
pre.term .m {{ color:#737E8C; }} pre.term .y {{ color:#F0C24B; }}
.keys {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(310px,1fr));
         gap:2px 26px; margin:26px 0 0; font-size:.92rem; }}
.keys div {{ display:flex; gap:12px; padding:4px 0; border-top:1px solid var(--line); }}
.keys span {{ color:var(--muted); }}
.keys kbd {{ flex:0 0 auto; min-width:44px; text-align:center; }}
/* The overlay's own section headings, and the prose lines that belong to a section
   rather than to a key. */
.keys .keys-head {{ grid-column:1/-1; border-top:0; padding:14px 0 2px;
  font-size:.72rem; letter-spacing:.09em; text-transform:uppercase; color:var(--accent); }}
.keys .keys-note {{ color:var(--muted); font-style:italic; }}
.col {{ max-width:66ch; }}
code, kbd, pre {{ font-family:'zmono',ui-monospace,SFMono-Regular,Menlo,monospace; }}
code {{ background:var(--code); padding:.1em .35em; border-radius:4px; font-size:.9em; }}
kbd {{
  background:var(--code); border:1px solid var(--line); border-bottom-width:2px;
  border-radius:5px; padding:.05em .4em; font-size:.85em; color:var(--amber);
}}
header {{ padding:88px 0 56px; }}
h1 {{
  font-size:clamp(2.4rem,5vw,3.6rem); line-height:1.04; letter-spacing:-.03em;
  margin:0 0 20px; text-wrap:balance; font-weight:680;
}}
h1 .dim {{ color:var(--muted); font-weight:420; }}
.lede {{ font-size:1.2rem; color:var(--muted); max-width:60ch; margin:0 0 28px; }}
.install {{
  background:var(--surface); border:1px solid var(--line); border-radius:10px;
  padding:14px 18px; font-family:'zmono',monospace; font-size:.92rem; display:inline-block;
}}
.install .p {{ color:var(--accent); }}
.grid {{
  display:grid; grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); gap:1px;
  background:var(--line); border:1px solid var(--line); border-radius:12px;
  overflow:hidden; margin:56px 0 24px;
}}
.cap {{ background:var(--surface); padding:20px 22px; }}
.cap h3 {{ margin:0 0 8px; font-size:.78rem; letter-spacing:.09em; text-transform:uppercase;
           color:var(--accent); font-weight:640; }}
.cap p {{ margin:0; font-size:.94rem; color:var(--muted); }}
section {{ padding-top:80px; }}
.eyebrow {{ font-size:.72rem; letter-spacing:.14em; text-transform:uppercase;
            color:var(--accent); font-weight:660; margin-bottom:10px; }}
h2 {{ font-size:clamp(1.5rem,2.6vw,2rem); line-height:1.15; letter-spacing:-.02em;
      margin:0 0 18px; text-wrap:balance; font-weight:640; }}
section p {{ color:var(--muted); }}
section p strong, section p em {{ color:var(--ink); }}
.shots {{ margin:32px 0 0; display:grid; gap:22px; }}
.frame {{
  background:#12161C; border:1px solid var(--line); border-radius:12px; padding:10px;
  overflow-x:auto;
}}
.frame svg {{ width:100%; height:auto; display:block; }}
.aside {{
  border-left:2px solid var(--accent); padding:2px 0 2px 16px; margin:26px 0 0;
  font-size:.94rem;
}}
.cmds {{ margin:28px 0 0; overflow-x:auto; }}
.cmds table {{ border-collapse:collapse; width:100%; font-size:.9rem; }}
.cmds td {{ border-top:1px solid var(--line); padding:9px 12px; vertical-align:top; }}
.cmds td:first-child {{ font-family:'zmono',monospace; white-space:nowrap; color:var(--ink); }}
.cmds td:last-child {{ color:var(--muted); }}
.df {{ color:var(--muted); }}
footer {{ margin-top:96px; padding-top:28px; border-top:1px solid var(--line);
          color:var(--muted); font-size:.9rem; }}
</style>

<div class="wrap">
<header>
  <h1>zcli-vsphere<br><span class="dim">vSphere from the terminal, without the client</span></h1>
  <p class="lede">A CLI and a TUI over the same code, for people who already know vSphere and
  want it to take two keystrokes. Nothing in the TUI that you cannot script — that rule is
  enforced by a test, not by intention.</p>
  <div class="install"><span class="p">$</span> uvx zcli-vsphere &nbsp;<span class="df"># or ./zcli-vsphere.py — PEP 723, no install</span></div>

  <div class="grid">{capabilities}</div>
</header>

<div class="layout">
<nav class="rail">{rail}</nav>
<main>{sections}</main>
</div>

<footer>
  Every screenshot on this page is an SVG export of the real TUI, rendered against a
  fixture inventory shaped after a service-provider vCenter — nested folders, a datastore
  cluster, distributed switches, vApps holding their VMs. 233 unit tests including 25
  screen snapshots, plus a live tier run against real hardware.
</footer>
</div>
"""


def build() -> None:
    caps = "\n".join(
        f'<div class="cap"><h3>{title}</h3><p>{text}</p></div>' for title, text in CAPABILITIES
    )

    blocks = []
    for index, (anchor, eyebrow, title, prose, shots, extra) in enumerate(SECTIONS):
        images = "\n".join(
            f'<div class="frame">{svg(f"test_{name}", f"s{index}{n}")}</div>'
            for n, name in enumerate(shots)
        )
        blocks.append(
            f'<section id="{anchor}">'
            f'<div class="col"><div class="eyebrow">{eyebrow}</div>'
            f"<h2>{title}</h2><p>{prose}</p>{extra}</div>"
            f'<div class="shots">{images}</div></section>'
        )
    for anchor, eyebrow, title, prose, extra in REFERENCE:
        blocks.append(
            f'<section id="{anchor}">'
            f'<div class="col"><div class="eyebrow">{eyebrow}</div>'
            f"<h2>{title}</h2><p>{prose}</p>{extra}</div></section>"
        )

    def links(items):
        return "\n".join(f'<a href="#{a}">{t}</a>' for a, t in items)

    rail = (
        "<p>Using it</p>"
        + links([(s[0], s[1]) for s in SECTIONS])
        + "<p>Reference</p>"
        + links([(r[0], r[1]) for r in REFERENCE])
    )

    OUT.write_text(PAGE.format(font=font_face(), capabilities=caps, rail=rail,
                               sections="\n".join(blocks)))
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    build()
