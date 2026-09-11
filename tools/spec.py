"""The reference cards, the keymap, and the single page they used to be built into.

Running this writes nothing any more: `tools/build_site.py` produces the sectioned site to
the same path, and regenerating the old page over it would be a silent regression. What
this module is *for* now is content — `REFERENCE` and `keymap_html`, which `site_data.py`
imports — and the layout below, kept because it is the record of how the single page was
put together.

Original header follows.

Build docs/index.html — what zcli-vsphere is, section by section.

Every screenshot is a real SVG export of the real TUI running against the fixture
inventory in ``zcli_vsphere.demo``, which is shaped after a service-provider vCenter:
nested folders, a datastore cluster, distributed switches, vApps holding their VMs. No
mockups — if a screenshot here shows a feature, the feature runs.
"""

from __future__ import annotations

import base64
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_content import CAPABILITIES, SECTIONS  # noqa: E402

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


def _counts() -> tuple[int, int]:
    """(unit tests, screen snapshots).

    From the same table the build book quotes and a test checks, rather than from a number
    typed into a template — this row said "233 tests, including 25 snapshots" for long
    enough that both halves were wrong, on a page arguing that everything here is tested.
    """
    from book_data import TESTS

    unit = next((count for name, count, *_ in TESTS if name == "unit"), 0)
    return unit, len(list(SNAPS.glob("*.svg")))


REFERENCE: list[tuple] = [
    (
        "install", "Installing it", "Python 3.13 or newer, and any of five ways in",
        """It is an ordinary Python package with a console script, published on PyPI, so
        whichever installer you already use will work. There is also a PEP 723 shim, which
        lets a clone run with nothing installed at all — a test parses both dependency lists
        and fails the build if they drift apart, which is the only thing keeping the two
        entry points honest.""",
        """<h4>With <a href="https://docs.astral.sh/uv/" rel="noopener">uv</a> — recommended</h4>
        <p class="prose"><a href="https://docs.astral.sh/uv/" rel="noopener">uv</a> is a
        fast Python package manager from Astral. It installs the right Python for you, so
        this works on a machine with no Python at all. One line to get it:</p>
        <pre class="term"><span class="g">$</span> curl -LsSf https://astral.sh/uv/install.sh | sh</pre>
        <p class="note">Or <code>brew install uv</code>. Other platforms and package
        managers are on <a href="https://docs.astral.sh/uv/getting-started/installation/"
        rel="noopener">uv&#x27;s installation page</a>.</p>
        <p class="prose">Then either run it without installing anything, or put it on your
        PATH:</p>
        <div class="cmds"><table><tbody>
        <tr><td>uvx zcli-vsphere tui</td><td><strong>Nothing installed.</strong> <code>uvx</code> fetches the package into a throwaway environment and runs it. Without a subcommand you get the help.</td></tr>
        <tr><td>uv tool install zcli-vsphere</td><td><strong>On the PATH permanently.</strong> Then just <code>zcli-vsphere</code>. Upgrade with <code>uv tool upgrade zcli-vsphere</code>.</td></tr>
        </tbody></table></div>

        <h4>With pipx or pip</h4>
        <p class="prose">If you already have Python 3.13 or newer, these do the same job.
        <a href="https://pipx.pypa.io/" rel="noopener">pipx</a> is the one to reach for: it
        keeps the tool in its own environment rather than in the Python you use for
        everything else.</p>
        <div class="cmds"><table><tbody>
        <tr><td>pipx install zcli-vsphere</td><td>Isolated, on the PATH. <code>pipx upgrade zcli-vsphere</code> later.</td></tr>
        <tr><td>pipx run zcli-vsphere tui</td><td>Nothing installed, the pipx way.</td></tr>
        <tr><td>pip install zcli-vsphere</td><td>Into the current environment — use a virtualenv rather than the system Python.</td></tr>
        </tbody></table></div>

        <h4>From a checkout</h4>
        <div class="cmds"><table><tbody>
        <tr><td>uvx --from git+https://github.com/tsugliani/zcli-vsphere zcli-vsphere</td><td>Straight from the repository, no clone.</td></tr>
        <tr><td>uvx --from . zcli-vsphere</td><td>From a clone you are editing.</td></tr>
        <tr><td>./zcli-vsphere.py</td><td>PEP 723 inline dependencies — a clone and uv, nothing else. No install step at all.</td></tr>
        </tbody></table></div>
        <p class="note">Python 3.13 is the floor, and 3.14 is tested on every commit. Only
        <code>uv</code> will fetch a Python for you; the pip and pipx routes need one
        already installed.</p>""",
    ),
    (
        "conventions", "Conventions", "Global options, precedence, and output modes",
        """Every command takes the same globals, and every value resolves the same way:
        <strong>flag &gt; environment variable &gt; config</strong>. <code>--json</code> is
        available everywhere and always carries both identifiers, because a name is not
        unique in vSphere and a script should store the moref.""",
        """<div class="cmds"><table><tbody>
        <tr><td>-e · --env <span class="df">NAME</span></td><td>Which environment. <code>ZCLI_VSPHERE_ENV</code> overrides the saved default. List views also take <code>-e a,b</code>; commands that act refuse it.</td></tr>
        <tr><td>updates <span class="df">--notes</span></td><td>Newer builds per host and vCenter, with where to read about each. <kbd>x</kbd> <kbd>u</kbd> in the TUI opens the full release line.</td></tr>
        <tr><td>vm move <span class="df">REF</span> --host <span class="df">NAME</span></td><td>vMotion within the vCenter. <code>--check</code> lists every candidate host, the VM's own cluster first, with vCenter's verdict. <kbd>V</kbd> in the TUI's actions pane.</td></tr>
        <tr><td>inspect <span class="df">REF</span></td><td>The raw managed object: VMODL type, properties with live values, <code>--methods</code> for signatures and privileges, <code>--path</code> to descend. <kbd>i</kbd> in the TUI's actions pane.</td></tr>
        <tr><td>--all-envs</td><td>On the list views: every registered environment, live, with an <code>ENV</code> column. Accepted on either side of the command. One that will not answer is a warning, not a failure.</td></tr>
        <tr><td>--json</td><td>Machine values, never display text: <code>poweredOn</code>, not a glyph.</td></tr>
        <tr><td>-v · -q</td><td>Console log level only, one level per <code>v</code> and nothing without one — the file sink records DEBUG either way.</td></tr>
        <tr><td>--log-file <span class="df">PATH</span></td><td>An <em>additional</em> copy of this run. The always-on log keeps its own.</td></tr>
        <tr><td>--svg <span class="df">PATH</span></td><td>This run's output as a picture, drawn at the width the output needs rather than the terminal's. Written whether it worked or failed; not with <code>--json</code>.</td></tr>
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
        "sections", "Reading one object", "Everything the page shows, one section at a time",
        """<code>… info</code> carries every section its detail page draws — a host's network
        topology, NICs, VMkernel ports and both storage sections; a cluster's utilisation,
        per-host table, VMs, DRS and HA; a VM's counters, Tools block, cards and OVF
        properties. The <em>selection</em> and the <em>decoding</em> are shared code, so the
        two surfaces cannot come to know different things. That is a page of output in a
        terminal, so every <code>info</code> takes <code>--section</code>: repeatable, in
        page order whatever order you type, comma- or space-separated inside one flag or
        spread across several, and <code>--section ?</code> lists what this object has. <code>--json</code> carries the same sections as data — the point is
        that it be queryable, not only printable.""",
        """<pre class="term">$ zcli-vsphere -e cloud host info esxi11.cloud.zpod.io <span class="y">--section ?</span>
  <span class="r">✗ usage</span>  sections on this object: state, hardware, load, evacuation,
           network-topology, physical-nics, vmkernel-ports,
           storage-adapters, storage-devices, ids

$ zcli-vsphere -e cloud host info esxi11.cloud.zpod.io <span class="y">-s "vmkernel-ports, storage-devices"</span>

  <span class="g">VMKERNEL PORTS</span>
    <span class="m">vmk0    </span>      10.60.60.11  VM Network  <span class="m">mtu 1500</span>   management   vmotion   vsan
    <span class="m">vmk10   </span>      172.16.20.2  <span class="m">—           mtu 1700</span>
    <span class="m">vmk50   </span>      169.254.1.1  <span class="m">—           mtu 1700</span>

  <span class="g">STORAGE DEVICES</span>
     8 GB  SSD  <span class="m">VMware Virtual disk        fw 2.0   vmhba0   local</span>    none
    <span class="m">naa.6000c290dcd6e1d37d4069d247427c90</span>
    16 GB  HDD  <span class="m">VMware Virtual disk        fw 2.0   vmhba0   local</span>    esx-osdata    <span class="m">(5 partitions)</span>
    <span class="m">naa.6000c2966aa5c0a37554ae6dbf258e7e</span>

$ zcli-vsphere -e vcf910400 ds info mgmt-domain-cl01-ds-vsan01 <span class="y">-s vsan</span>

  <span class="g">VSAN</span>
    <span class="m">architecture</span>  ESA (express storage)
    <span class="m">nodes       </span>  3   <span class="g">all healthy</span>
    <span class="m">partition   </span>  <span class="g">✓</span> every node sees all 3
    <span class="m">resyncing   </span>  <span class="g">✓</span> nothing — safe to take a host out
    <span class="m">raw capacity</span>  ███░░░░░░░ 873.6 GB of 2.5 TB  35%

$ zcli-vsphere <span class="y">--json</span> host info esxi11.cloud.zpod.io -s state | jq .sections.state
  <span class="m">{</span> "connection": "connected", "maintenance": "no",
    "version": "ESXi 8.0.3 build 24414501" <span class="m">}</span></pre>""",
    ),
    (
        "compare", "How it compares", "Honestly: what it is faster at, and what it is not",
        """The three tools an operator already has are PowerCLI, <code>govc</code> and a
        drawer of pyVmomi scripts, and none of them is going away. What this one is for is
        the first ten minutes of a problem — <em>find it, see everything about it, see what
        happened to it, change one thing safely</em> — across several vCenters at once.
        The timings below are measured against a real vCenter on a warm session; a cold
        login adds about a second.<br><br>
        <strong>It will feel familiar.</strong> The explorer carries vSphere's own four
        hierarchies, the object types are vSphere's own with vSphere's own icons and
        vocabulary, and the actions are named what the client names them. Nobody has to
        learn a model — a vSphere administrator opening this knows where things are, and
        the only new thing to learn is that <kbd>x</kbd> opens the actions.<br><br>
        <strong>And it draws.</strong> Load is a bar, not a number you compare by
        arithmetic; memory carries <em>consumed</em> and <em>active</em> side by side
        because the gap between them is the reclaimable memory; a host's switches are a
        topology with the uplinks joined to their portgroups; a datastore decomposes into
        where the space actually went; a migration is a progress bar with both ends named.
        <code>--svg</code> exports any run as a picture, drawn at the width the output
        needs, which is usually the fastest way to put a terminal into a ticket.""",
        """<div class="cmds"><table><tbody>
        <tr><td><strong>Task</strong></td><td><strong>Elsewhere → here</strong></td></tr>
        <tr><td>VM by IP or MAC</td><td><code>Get-VM * | Where-Object {$_.Guest.IPAddress -match …}</code> enumerates every VM client-side; <code>govc vm.info -vm.ip</code> is exact-match and single-target → <code>find 10.60.60.55</code>, <strong>0.9 s</strong>, name · address · guest hostname · MAC, whole or partial.</td></tr>
        <tr><td>The same across four vCenters</td><td>A loop with a <code>Connect-VIServer</code> in it → <code>-e "cloud, timetest"</code> or <code>--all-envs</code>, <strong>2.4 s live for three</strong>, every row labelled. One that will not answer falls back to its cached index with the age on the row.</td></tr>
        <tr><td>Host health at a glance</td><td>Three or four cmdlets joined by hand → one page: state, hardware, load, evacuation pre-flight, topology, NICs, VMkernel ports, adapters, devices.</td></tr>
        <tr><td>Which disks are vSAN, which are free</td><td><code>esxcli storage core device list</code> per host and cross-reference → tags per device, including a <em>detached</em> VMFS the mounted-volume list cannot see.</td></tr>
        <tr><td>What is behind on patches</td><td>Community scripts → <code>updates</code>, every vCenter and host on <em>its own</em> release line.</td></tr>
        <tr><td>Move a NIC to another portgroup</td><td>You supply the portgroup name and hope the host can reach it → the pane offers the portgroups that host actually sees, uplinks excluded.</td></tr>
        <tr><td>Feed a script</td><td><code>Export-Csv</code> · <code>-json</code> per command → <code>--json</code> on everything, sections included, both identifiers always.</td></tr>
        </tbody></table></div>
        <p class="aside"><strong>Where it is not better, plainly.</strong>
        <code>govc</code> has 400+ commands across ~35 namespaces — roles, permissions, SSO,
        KMS, licences, content library, storage policies, <code>host.esxcli</code>
        passthrough, datastore upload and download. This covers perhaps a third of that
        surface, deliberately. PowerCLI is twenty years of ecosystem, vendor support and
        object pipelines into a spreadsheet; for scheduled reporting it wins outright. A
        single static Go binary beats a Python application in a CI container. Snapshots
        can be read here and not changed, on purpose; there are no host or network
        configuration writes; commands that act refuse several environments at once. And
        this is one codebase built against one set of labs, Linux and macOS, with Windows
        untested — not a supported product. For bulk automation and the long tail of the
        vSphere API, reach for PowerCLI or <code>govc</code>, and that is the right
        call.</p>""",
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
        """No tracebacks unless <code>-vvv</code>. Every error names what failed, what it knows,
        and the command that would fix it — and passwords, session tokens and NFC tickets are
        redacted at every log sink.""",
        """<div class="cmds"><table><tbody>
        <tr><td>0</td><td>Success, or a dry run that resolved cleanly.</td></tr>
        <tr><td>1</td><td>An unexpected internal error — worth a bug report.</td></tr>
        <tr><td>2</td><td>Usage: a flag, a value or a precondition the command can see is wrong.</td></tr>
        <tr><td>3</td><td>Connection, TLS, authentication or privilege.</td></tr>
        <tr><td>4</td><td>Not found, or ambiguous: several objects match and nothing was done.</td></tr>
        <tr><td>5</td><td>The vCenter refused, or a task failed. Carries the fault message.</td></tr>
        <tr><td>6</td><td>Aborted: Ctrl+C, or a prompt with nobody to answer it.</td></tr>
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
        f"""<div class="cmds"><table><tbody>
        <tr><td>unit</td><td>{_counts()[0]} tests, including {_counts()[1]} SVG screen snapshots. No network, no config, no vCenter.</td></tr>
        <tr><td>live read-only</td><td>Inventory, batching bounds, descriptor parsing against real hardware.</td></tr>
        <tr><td>live end-to-end</td><td>Behind a second flag. Creates and destroys only its own prefixed objects.</td></tr>
        <tr><td>the pictures</td><td>Every TUI screenshot on this site is a test's own snapshot, so a screen cannot be shown unless something renders it. Every CLI capture is one live run exported twice — <code>--svg</code> for the picture, <code>--html</code> for the same output as selectable text — and a test fails if the two halves disagree about what was run.</td></tr>
        </tbody></table></div>""",
    ),
    (
        "colours", "Colours over SSH", "Why the palette can look flatter on a remote session",
        """The palette in <code>style.tcss</code> is fixed — a specific dark navy, not
        whatever theme the terminal happens to have. Rendering it exactly needs the terminal
        to tell Rich it can do 24-bit colour, and that signal is
        <code>COLORTERM=truecolor</code>, set automatically by the terminal emulator you are
        sitting in front of. SSH does not forward it: only a small allow-list of environment
        variables crosses the connection, usually just <code>LANG</code>/<code>LC_*</code>,
        so a remote shell is typically missing it. Without it, Rich falls back to 256-colour
        and quantises the navy down to the nearest grey in that palette — which reads as
        flat black next to the real thing.""",
        """<div class="cmds"><table><tbody>
        <tr><td>echo $COLORTERM</td><td><code>truecolor</code> locally, empty over SSH — confirms this is what is happening.</td></tr>
        <tr><td>export COLORTERM=truecolor</td><td>In the remote shell's <code>~/.bashrc</code> / <code>~/.zshrc</code>, once — the fix that does not depend on remembering it per session.</td></tr>
        <tr><td>SendEnv / AcceptEnv COLORTERM</td><td>Client <code>~/.ssh/config</code> and server <code>sshd_config</code> — forwards the real value instead of hardcoding one, but needs control of the server.</td></tr>
        </tbody></table></div>
        <p class="aside">Not a bug, and not specific to this tool: any terminal application
        that paints its own colours rather than leaving the background alone hits the same
        quantisation the moment <code>COLORTERM</code> goes missing.</p>""",
    ),
]

# Kept out of PAGE because PAGE goes through `str.format`, where every brace in a
# stylesheet or a script has to be doubled — which is how the last hand-doubled block
# ended up with a `}}` that silently swallowed the rule after it.
SEARCH_CSS = """
.searchwrap { position:relative; width:100%; max-width:340px; }
#q {
  width:100%; font:inherit; font-size:.88rem; color:var(--ink);
  background:var(--surface); border:1px solid var(--line); border-radius:8px;
  padding:7px 11px; outline:none; -webkit-appearance:none; appearance:none;
}
#q::placeholder { color:var(--muted); }
#q:focus { border-color:var(--accent); }
.results {
  position:absolute; top:calc(100% + 6px); right:0; width:min(560px,calc(100vw - 56px));
  background:var(--surface); border:1px solid var(--line); border-radius:10px;
  box-shadow:0 12px 32px rgba(0,0,0,.18); overflow:hidden auto; max-height:min(62vh,520px);
}
.results a {
  display:block; padding:9px 14px; text-decoration:none; color:var(--ink);
  border-top:1px solid var(--line);
}
.results a:first-child { border-top:0; }
.results a.on, .results a:hover { background:var(--code); }
.results .crumb { font-size:.66rem; letter-spacing:.11em; text-transform:uppercase;
                  color:var(--accent); font-weight:660; }
.results .rt { font-size:.94rem; font-weight:600; margin:1px 0 2px; }
.results .snip { font-size:.82rem; color:var(--muted); line-height:1.45; }
.results mark { background:transparent; color:var(--amber); font-weight:640; }
.results .none { padding:12px 14px; font-size:.86rem; color:var(--muted); }
/* The sticky bar would otherwise sit on top of whatever a result jumps to. */
section[id], .sub[id] { scroll-margin-top:64px; }
.up { color:#61BC8D; font-weight:700; }
"""

SEARCH_FIELD = """<div class="searchwrap">
      <input id="q" type="search" autocomplete="off" spellcheck="false"
             placeholder="Search this page — press /" aria-label="Search this page"
             aria-controls="results" aria-expanded="false">
      <div class="results" id="results" role="listbox" hidden></div>
    </div>"""



# ── navigation ───────────────────────────────────────────────────────────────
# A sticky left rail was wrong in a way that is obvious the moment you scroll: taller than
# the viewport, so its bottom half could never be reached — the only way to the last few
# links was to scroll the article past them. It was also hidden outright below 1080px,
# which is to say a phone had no navigation at all. Three replacements were built and
# compared in a browser; this is the one that won. See issue 184.

# Which part you are currently reading — it lights the section in the top row and chooses
# which set of subsections the second row shows.
SPY_JS = """
(function () {
  var marks = [].slice.call(document.querySelectorAll('section[id]'));
  var links = {};
  [].forEach.call(document.querySelectorAll('[data-nav]'), function (a) {
    (links[a.getAttribute('data-nav')] = links[a.getAttribute('data-nav')] || []).push(a);
  });
  var groups = {};
  [].forEach.call(document.querySelectorAll('[data-subs]'), function (g) {
    groups[g.getAttribute('data-subs')] = g;
  });
  var current = null;

  function here() {
    // The last heading that has passed the bar, rather than the first one still visible:
    // those differ for the whole height of a section, and only the first is "where am I".
    var found = marks.length ? marks[0].id : null;
    for (var i = 0; i < marks.length; i++) {
      if (marks[i].getBoundingClientRect().top <= 140) found = marks[i].id;
    }
    // At the very bottom nothing more can pass the line, so the last section wins however
    // short it is — otherwise the final entry is never reachable by scrolling.
    if (innerHeight + scrollY >= document.body.scrollHeight - 4 && marks.length) {
      found = marks[marks.length - 1].id;
    }
    return found;
  }

  // Scrolls the container itself rather than calling scrollIntoView, which walks *every*
  // scrollable ancestor including the document — and did, dragging the whole page 32px
  // sideways every time the top bar caught up with where you were reading.
  function keepVisible(box, el) {
    if (!box || !el) return;
    var offset = el.getBoundingClientRect().left - box.getBoundingClientRect().left;
    var span = el.getBoundingClientRect().width;
    var want = box.scrollLeft;
    if (offset < 0) want = box.scrollLeft + offset - 12;
    else if (offset + span > box.clientWidth) {
      want = box.scrollLeft + (offset + span - box.clientWidth) + 12;
    }
    if (want !== box.scrollLeft) box.scrollLeft = want;
  }

  function paint() {
    var id = here();
    if (id === current) return;
    current = id;
    for (var key in links) {
      links[key].forEach(function (a) { a.classList.toggle('on', key === id); });
    }
    for (var key2 in groups) { groups[key2].hidden = key2 !== id; }

    var parts = document.querySelector('.parts');
    if (parts) keepVisible(parts, parts.querySelector('a.on'));
  }

  addEventListener('scroll', paint, { passive: true });
  addEventListener('resize', paint);
  paint();
})();
"""

TOPBAR_CSS = """
/* Sections across the top, subsections underneath — and the second row is whichever part
   you are reading, so it costs no clicks and is never longer than one part's worth. */
.topnav {
  position:sticky; top:0; z-index:40; background:var(--paper);
  border-bottom:1px solid transparent; transition:border-color .15s;
}
.topnav.stuck { border-bottom-color:var(--line); box-shadow:0 1px 12px rgba(0,0,0,.06); }
.topnav .inner { max-width:1180px; margin:0 auto; padding:9px 28px;
                 display:flex; align-items:center; gap:20px; }
.topnav .brand { font-weight:680; letter-spacing:-.01em; color:var(--ink);
                 text-decoration:none; font-size:.92rem; flex:0 0 auto; }
.topnav .searchwrap { margin-left:auto; max-width:260px; flex:1 1 200px; }
/* Both rows scroll sideways rather than wrapping: eleven parts do not fit on a phone, and
   a nav that reflows to three lines moves the article every time you scroll past a
   boundary. */
.parts { display:flex; gap:2px; overflow-x:auto; scrollbar-width:none;
         -webkit-overflow-scrolling:touch; min-width:0;
         /* A row that scrolls and does not say so is a row that looks truncated. The
            fade is the only affordance a scrollbar-less horizontal list gets. */
         -webkit-mask-image:linear-gradient(90deg,#000 0,#000 calc(100% - 24px),transparent);
         mask-image:linear-gradient(90deg,#000 0,#000 calc(100% - 24px),transparent); }
.parts::-webkit-scrollbar { display:none; }
.parts a {
  white-space:nowrap; text-decoration:none; color:var(--muted); font-size:.72rem;
  letter-spacing:.1em; text-transform:uppercase; font-weight:660; padding:6px 9px;
  border-radius:6px; border-bottom:2px solid transparent;
}
.parts a:hover { color:var(--ink); background:var(--code); }
.parts a.on { color:var(--accent); border-bottom-color:var(--accent); }
.subrow { border-top:1px solid var(--line); background:var(--surface); }
.subrow .inner { max-width:1180px; margin:0 auto; padding:0 28px; display:block; }
.subs { display:flex; gap:0; overflow-x:auto; scrollbar-width:none; }
/* `display:flex` beats the `hidden` attribute's own `display:none`, so without this every
   part's row is stacked at once and the bar is seven hundred pixels tall. */
.subs[hidden] { display:none; }
.subs::-webkit-scrollbar { display:none; }
.subs a {
  white-space:nowrap; text-decoration:none; color:var(--muted); font-size:.83rem;
  padding:8px 13px; border-bottom:2px solid transparent;
}
.subs a:hover { color:var(--ink); }
.subs a.on { color:var(--accent); border-bottom-color:var(--accent); }
/* Two sticky rows, so anything jumped to has to clear both. */
section[id], .sub[id] { scroll-margin-top:104px; }
/* On a phone the three things cannot share one line — the search field was squeezed to a
   30px sliver. The parts drop to a line of their own, and the subsection row goes: on a
   screen this size two rows of chrome is already most of what you can see at once, and
   the parts are the half you cannot get anywhere without. */
@media (max-width:760px) {
  .topnav .inner { flex-wrap:wrap; gap:10px 14px; padding:8px 20px; }
  .topnav .searchwrap { flex:0 1 220px; max-width:220px; }
  .parts { flex:1 0 100%; order:3; }
  .subrow { display:none; }
  section[id], .sub[id] { scroll-margin-top:92px; }
}
/* `justify-self`, not `margin:0 auto`. An auto inline margin on a grid item makes it
   shrink-to-fit its max-content instead of filling the track, so on a phone `main` sized
   itself to the 66ch measure — 665px inside a 334px column — and the page scrolled
   sideways for a completely different reason than the overflow above. */
"""


def topbar_html(sections, reference) -> str:
    parts = "\n".join(
        f'<a data-nav="{a}" href="#{a}">{e}</a>' for a, e, *_ in sections)
    parts += "\n" + "\n".join(
        f'<a data-nav="{a}" href="#{a}">{t}</a>' for a, t, *_ in reference)

    rows = []
    for anchor, _eyebrow, _title, _intro, subs in sections:
        links = "\n".join(f'<a href="#{s[0]}">{s[1]}</a>' for s in subs)
        rows.append(f'<nav class="subs" data-subs="{anchor}" hidden>{links}</nav>')
    # A reference entry has no subsections, so its row is the other reference entries —
    # an empty second row that appears and disappears as you scroll is worse than none.
    ref_links = "\n".join(f'<a href="#{a}">{t}</a>' for a, t, *_ in reference)
    for anchor, *_ in reference:
        rows.append(f'<nav class="subs" data-subs="{anchor}" hidden>{ref_links}</nav>')

    return (
        '<div class="topnav" id="topnav">\n'
        '  <div class="inner">\n'
        '    <a class="brand" href="#top">zcli-vsphere</a>\n'
        f'    <nav class="parts">{parts}</nav>\n'
        f'    {SEARCH_FIELD}\n'
        "  </div>\n"
        f'  <div class="subrow"><div class="inner">{chr(10).join(rows)}</div></div>\n'
        "</div>\n"
    )

# Indexed from the rendered page rather than from SECTIONS, so the search cannot fall out
# of step with what is actually on screen — including the keymap, which is generated from
# the application's own bindings and exists nowhere in this file.
SEARCH_JS = """
(function () {
  var input = document.getElementById('q');
  var panel = document.getElementById('results');
  var bar = document.getElementById('topnav');
  var entries = [];
  var hits = [];
  var cursor = -1;

  function clean(node) {
    return (node ? node.textContent : '').replace(/\\s+/g, ' ').trim();
  }

  // The heading is scored as the title and must not also be the first words of the body:
  // `textContent` runs them together, so every snippet began "Tasks, pushedThe task pane
  // does not poll…". Taken off a clone, because the page itself is not ours to edit.
  function body(node) {
    var copy = node.cloneNode(true);
    copy.querySelectorAll('h2, h3').forEach(function (heading) { heading.remove(); });
    return clean(copy);
  }

  // A part and its subsections are separate entries: landing on the chapter heading when
  // the match was four screens down inside it is the failure mode of a page this long.
  document.querySelectorAll('section[id]').forEach(function (section) {
    var subs = section.querySelectorAll('.sub[id]');
    var own = '';
    section.querySelectorAll(':scope > .col').forEach(function (col) { own += ' ' + body(col); });
    var crumb = clean(section.querySelector('.eyebrow'));
    entries.push({
      id: section.id,
      crumb: crumb || 'Reference',
      title: clean(section.querySelector('h2')) || section.id,
      text: own
    });
    subs.forEach(function (sub) {
      entries.push({
        id: sub.id,
        crumb: crumb,
        title: clean(sub.querySelector('h3')) || sub.id,
        text: body(sub)
      });
    });
  });

  function occurrences(haystack, needle) {
    var count = 0;
    var at = haystack.indexOf(needle);
    while (at >= 0 && count < 20) {
      count++;
      at = haystack.indexOf(needle, at + needle.length);
    }
    return count;
  }

  // How often a word appears matters, and so does whether it appears as a word. Counting
  // a hit once meant every body match tied at one point and the order fell back to
  // document order, so searching "template" led with the explorer rather than with the
  // template catalogue — and "ambiguous" led with a section that says "unambiguous" once.
  function score(entry, words, query) {
    var title = entry.title.toLowerCase();
    var text = entry.text.toLowerCase();
    var total = 0;
    for (var i = 0; i < words.length; i++) {
      var word = words[i];
      var inTitle = title.indexOf(word) >= 0;
      var found = occurrences(text, word);
      if (!inTitle && !found) return 0;       // every word has to appear somewhere
      if (inTitle) total += 12;
      total += Math.min(found, 6);
      if (new RegExp('\\\\b' + word.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&') + '\\\\b').test(text)) {
        total += 3;                            // a whole word, not the tail of another
      }
    }
    if (title.indexOf(query) >= 0) total += 20;
    if (title.indexOf(query) === 0) total += 10;
    return total;
  }

  function snippet(entry, word) {
    var text = entry.text;
    var at = text.toLowerCase().indexOf(word);
    if (at < 0) return text.slice(0, 130) + (text.length > 130 ? '…' : '');
    var from = Math.max(0, at - 55);
    var to = Math.min(text.length, at + word.length + 85);
    return (from ? '…' : '') + text.slice(from, to) + (to < text.length ? '…' : '');
  }

  // Built with textContent rather than innerHTML: the snippet is page text, and the one
  // place it is marked up is a <mark> this code creates itself.
  function highlighted(text, word) {
    var wrap = document.createElement('div');
    wrap.className = 'snip';
    var rest = text;
    var guard = 0;
    while (word && guard++ < 12) {
      var at = rest.toLowerCase().indexOf(word);
      if (at < 0) break;
      wrap.appendChild(document.createTextNode(rest.slice(0, at)));
      var mark = document.createElement('mark');
      mark.textContent = rest.slice(at, at + word.length);
      wrap.appendChild(mark);
      rest = rest.slice(at + word.length);
    }
    wrap.appendChild(document.createTextNode(rest));
    return wrap;
  }

  function draw() {
    panel.textContent = '';
    if (!hits.length) {
      var none = document.createElement('div');
      none.className = 'none';
      none.textContent = 'nothing on this page matches';
      panel.appendChild(none);
      return;
    }
    hits.forEach(function (hit, index) {
      var link = document.createElement('a');
      link.href = '#' + hit.entry.id;
      link.setAttribute('role', 'option');
      if (index === cursor) link.className = 'on';
      var crumb = document.createElement('div');
      crumb.className = 'crumb';
      crumb.textContent = hit.entry.crumb;
      var title = document.createElement('div');
      title.className = 'rt';
      title.textContent = hit.entry.title;
      link.appendChild(crumb);
      link.appendChild(title);
      link.appendChild(highlighted(snippet(hit.entry, hit.word), hit.word));
      link.addEventListener('click', function () { close(); });
      panel.appendChild(link);
    });
  }

  function open() { panel.hidden = false; input.setAttribute('aria-expanded', 'true'); }
  function close() { panel.hidden = true; input.setAttribute('aria-expanded', 'false'); }

  function run() {
    var query = input.value.trim().toLowerCase();
    if (query.length < 2) { close(); hits = []; return; }
    var words = query.split(/\\s+/);
    hits = [];
    entries.forEach(function (entry) {
      var points = score(entry, words, query);
      if (points) hits.push({ entry: entry, points: points, word: words[0] });
    });
    hits.sort(function (a, b) { return b.points - a.points; });
    hits = hits.slice(0, 8);
    cursor = hits.length ? 0 : -1;
    draw();
    open();
  }

  function move(by) {
    if (panel.hidden || !hits.length) return;
    cursor = (cursor + by + hits.length) % hits.length;
    draw();
    var on = panel.querySelector('a.on');
    if (on) on.scrollIntoView({ block: 'nearest' });
  }

  input.addEventListener('input', run);
  input.addEventListener('focus', function () { if (hits.length) open(); });
  input.addEventListener('keydown', function (event) {
    if (event.key === 'ArrowDown') { event.preventDefault(); move(1); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); move(-1); }
    else if (event.key === 'Enter') {
      if (cursor >= 0 && hits[cursor]) {
        event.preventDefault();
        location.hash = hits[cursor].entry.id;
        close();
        input.blur();
      }
    } else if (event.key === 'Escape') {
      if (panel.hidden) { input.value = ''; input.blur(); } else { close(); }
    }
  });

  document.addEventListener('click', function (event) {
    if (!event.target.closest('.searchwrap')) close();
  });

  // `/` is what every reader of a long technical page already tries, and Ctrl+K is what
  // the application itself binds — so the page answers to both.
  document.addEventListener('keydown', function (event) {
    var typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
    if (event.key === '/' && !typing) { event.preventDefault(); input.focus(); input.select(); }
    if ((event.ctrlKey || event.metaKey) && event.key === 'k') {
      event.preventDefault(); input.focus(); input.select();
    }
  });

  addEventListener('scroll', function () {
    if (bar) bar.classList.toggle('stuck', scrollY > 8);
  }, { passive: true });
})();
"""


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
/* One column, and the article centred in it with a measure of its own. `justify-self`
   rather than an auto margin — see the note in the top-bar stylesheet. */
.layout {{ display:grid; grid-template-columns:minmax(0,1fr); }}
main {{ width:100%; max-width:900px; justify-self:center; }}
/* A grid item's automatic minimum size is its *content*, so one wide table or terminal
   capture pushed the whole column past the viewport and the page scrolled sideways on a
   phone — despite every one of those blocks already having its own overflow-x. The
   scroller only works once the track is allowed to be narrower than what is inside it. */
.layout > main, .sub, .col, .shots, .frame {{ min-width:0; }}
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
/* A part is a chapter and its subsections are the entries: the chapter heading gets air
   above it and a rule, so scrolling past one is unmistakable on a page this long. */
section.part {{ padding-top:104px; }}
section.part > .col {{ border-top:2px solid var(--accent); padding-top:26px; }}
.sub {{ padding-top:52px; }}
.sub h3 {{
  font-size:1.16rem; line-height:1.25; letter-spacing:-.01em; margin:0 0 12px;
  font-weight:640; color:var(--ink); text-wrap:balance;
}}
.sub .col {{ max-width:66ch; }}
@media (min-width:1080px) {{
  /* Screens sit beside their prose where there is room for both, and under it where
     there is not — a 100-column terminal capture at half width is unreadable. */
  .sub {{ display:grid; grid-template-columns:minmax(0,1fr); gap:0; }}
}}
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
/* The prose carried no links at all until the release feeds needed crediting. */
section a {{ color:var(--accent); text-decoration:none;
             border-bottom:1px solid color-mix(in srgb, var(--accent) 40%, transparent); }}
section a:hover {{ border-bottom-color:var(--accent); }}
.cmds {{ margin:28px 0 0; overflow-x:auto; }}
.cmds table {{ border-collapse:collapse; width:100%; font-size:.9rem; }}
.cmds td {{ border-top:1px solid var(--line); padding:9px 12px; vertical-align:top; }}
.cmds td:first-child {{ font-family:'zmono',monospace; white-space:nowrap; color:var(--ink); }}
.cmds td:last-child {{ color:var(--muted); }}
.df {{ color:var(--muted); }}
footer {{ margin-top:96px; padding-top:28px; border-top:1px solid var(--line);
          color:var(--muted); font-size:.9rem; }}
{search_css}
{nav_css}
</style>

{nav_html}

<div class="wrap" id="top">
<header>
  <h1>zcli-vsphere<br><span class="dim">vSphere from the terminal, without the client</span></h1>
  <p class="lede">A CLI and a TUI over the same code, for people who already know vSphere and
  want it to take two keystrokes. Nothing in the TUI that you cannot script — that rule is
  enforced by a test, not by intention.</p>
  <div class="install"><span class="p">$</span> uvx zcli-vsphere &nbsp;<span class="df"># or ./zcli-vsphere.py — PEP 723, no install</span></div>

  <div class="grid">{capabilities}</div>
</header>

<div class="layout">
<main>{sections}</main>
</div>

<footer>
  Every screenshot on this page is an SVG export of the real TUI, rendered against a
  fixture inventory shaped after a service-provider vCenter — nested folders, a datastore
  cluster, distributed switches, vApps holding their VMs. Every terminal example is copied
  from a real run against a lab vCenter. {tests} unit tests including {snaps} screen
  snapshots, plus a live tier run against real hardware.
</footer>
</div>

<script>{search_js}</script>
<script>{spy_js}</script>
"""


def build(out: Path | None = None) -> None:
    caps = "\n".join(
        f'<div class="cap"><h3>{title}</h3><p>{text}</p></div>' for title, text in CAPABILITIES
    )

    blocks = []
    for index, (anchor, eyebrow, title, intro, subs) in enumerate(SECTIONS):
        parts = [
            f'<section id="{anchor}" class="part">'
            f'<div class="col"><div class="eyebrow">{eyebrow}</div>'
            f"<h2>{title}</h2>{intro}</div>"
        ]
        for number, (sub_id, sub_title, prose, shots, extra) in enumerate(subs):
            images = "\n".join(
                f'<div class="frame">{svg(f"test_{name}", f"s{index}{number}{n}")}</div>'
                for n, name in enumerate(shots)
            )
            parts.append(
                f'<div class="sub" id="{sub_id}">'
                f'<div class="col"><h3>{sub_title}</h3><p>{prose}</p>{extra}</div>'
                + (f'<div class="shots">{images}</div>' if images else "")
                + "</div>"
            )
        parts.append("</section>")
        blocks.append("".join(parts))
    for anchor, eyebrow, title, prose, extra in REFERENCE:
        blocks.append(
            f'<section id="{anchor}">'
            f'<div class="col"><div class="eyebrow">{eyebrow}</div>'
            f"<h2>{title}</h2><p>{prose}</p>{extra}</div></section>"
        )

    unit, snaps = _counts()
    target = out or OUT
    target.write_text(PAGE.format(
        font=font_face(), capabilities=caps,
        nav_html=topbar_html(SECTIONS, REFERENCE), nav_css=TOPBAR_CSS,
        sections="\n".join(blocks), tests=unit, snaps=snaps,
        search_css=SEARCH_CSS, search_js=SEARCH_JS, spy_js=SPY_JS,
    ))
    print(f"wrote {target} ({target.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    import sys as _sys

    # The single-page site this used to write is gone: `tools/build_site.py` produces the
    # sectioned one now, and it writes to the same path. Running this by muscle memory
    # would replace the new site with the old one, which is worse than an error message.
    # What is left in this module is content — the reference cards, the keymap — which
    # `site_data.py` imports.
    print("tools/spec.py is content now — build the site with tools/build_site.py",
          file=_sys.stderr)
    _sys.exit(2)
