"""Build docs/index.html — what zcli-vsphere is, section by section.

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
        f"""<div class="cmds"><table><tbody>
        <tr><td>unit</td><td>{_counts()[0]} tests, including {_counts()[1]} SVG screen snapshots. No network, no config, no vCenter.</td></tr>
        <tr><td>live read-only</td><td>Inventory, batching bounds, descriptor parsing against real hardware.</td></tr>
        <tr><td>live mutating</td><td>Behind a second flag. Creates and destroys only its own prefixed objects.</td></tr>
        </tbody></table></div>""",
    ),
]

# Kept out of PAGE because PAGE goes through `str.format`, where every brace in a
# stylesheet or a script has to be doubled — which is how the last hand-doubled block
# ended up with a `}}` that silently swallowed the rule after it.
SEARCH_CSS = """
.searchbar {
  position:sticky; top:0; z-index:40; background:var(--paper);
  border-bottom:1px solid transparent; transition:border-color .15s;
}
.searchbar.stuck { border-bottom-color:var(--line); }
.searchbar .inner { max-width:1180px; margin:0 auto; padding:10px 28px;
                    display:flex; justify-content:flex-end; }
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

SEARCH_HTML = """
<div class="searchbar" id="searchbar">
  <div class="inner">
    <div class="searchwrap">
      <input id="q" type="search" autocomplete="off" spellcheck="false"
             placeholder="Search this page — press /" aria-label="Search this page"
             aria-controls="results" aria-expanded="false">
      <div class="results" id="results" role="listbox" hidden></div>
    </div>
  </div>
</div>
"""

# Indexed from the rendered page rather than from SECTIONS, so the search cannot fall out
# of step with what is actually on screen — including the keymap, which is generated from
# the application's own bindings and exists nowhere in this file.
SEARCH_JS = """
(function () {
  var input = document.getElementById('q');
  var panel = document.getElementById('results');
  var bar = document.getElementById('searchbar');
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
    bar.classList.toggle('stuck', scrollY > 8);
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
.layout {{ display:grid; grid-template-columns:1fr; gap:0; }}
/* A grid item's automatic minimum size is its *content*, so one wide table or terminal
   capture pushed the whole column past the viewport and the page scrolled sideways on a
   phone — despite every one of those blocks already having its own overflow-x. The
   scroller only works once the track is allowed to be narrower than what is inside it. */
.layout > main, .layout > nav, .sub, .col, .shots, .frame {{ min-width:0; }}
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
nav.rail p {{ margin-top:20px; }}
nav.rail a.head {{ color:var(--accent); font-size:.68rem; letter-spacing:.13em;
                   text-transform:uppercase; font-weight:660; border-left:0;
                   padding-left:0; margin-left:0; }}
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
.cmds {{ margin:28px 0 0; overflow-x:auto; }}
.cmds table {{ border-collapse:collapse; width:100%; font-size:.9rem; }}
.cmds td {{ border-top:1px solid var(--line); padding:9px 12px; vertical-align:top; }}
.cmds td:first-child {{ font-family:'zmono',monospace; white-space:nowrap; color:var(--ink); }}
.cmds td:last-child {{ color:var(--muted); }}
.df {{ color:var(--muted); }}
footer {{ margin-top:96px; padding-top:28px; border-top:1px solid var(--line);
          color:var(--muted); font-size:.9rem; }}
{search_css}
</style>

{search_html}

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
  cluster, distributed switches, vApps holding their VMs. Every terminal example is copied
  from a real run against a lab vCenter. {tests} unit tests including {snaps} screen
  snapshots, plus a live tier run against real hardware.
</footer>
</div>

<script>{search_js}</script>
"""


def build() -> None:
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

    def links(items):
        return "\n".join(f'<a href="#{a}">{t}</a>' for a, t in items)

    # The rail carries every subsection under its part: this page is long enough that a
    # list of nine headings is a table of contents for a book you cannot navigate.
    rail_parts = []
    for anchor, eyebrow, _title, _intro, subs in SECTIONS:
        rail_parts.append(f'<p><a class="head" href="#{anchor}">{eyebrow}</a></p>')
        rail_parts.append(links([(sub[0], sub[1]) for sub in subs]))
    rail_parts.append("<p>Reference</p>")
    rail_parts.append(links([(r[0], r[1]) for r in REFERENCE]))
    rail = "\n".join(rail_parts)

    unit, snaps = _counts()
    OUT.write_text(PAGE.format(font=font_face(), capabilities=caps, rail=rail,
                               sections="\n".join(blocks), tests=unit, snaps=snaps,
                               search_css=SEARCH_CSS, search_html=SEARCH_HTML,
                               search_js=SEARCH_JS))
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    build()
