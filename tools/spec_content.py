"""What the website says, separated from how it is drawn.

`spec.py` renders; this holds the words, the screenshots each part shows and the examples
under them. Same split as `book_data.py` and the gallery, and for the same reason: prose
and code ship in one commit, and a section can be rewritten without touching a template.

Every screenshot name here is a snapshot test in `tests/__snapshots__`, so nothing on the
page can show a screen the suite does not render. Every terminal example is copied from a
real run against a lab vCenter — never the provider one, which is read-only and whose
names do not leave it.

The audience is somebody who already administers vSphere. That decides the register: no
explanation of what a datastore is, and no apology for saying `RetrievePropertiesEx`.
"""

from __future__ import annotations

CAPABILITIES = [
    ("Inventory", "VMs, hosts, clusters, datastores, datastore clusters, networks, "
                  "distributed switches, resource pools, vApps, folders and templates — "
                  "one batched property read per type."),
    ("Lifecycle", "Deploy from a catalogued OVA with properties pre-answered, clone, "
                  "move, resize, mount, tag, export."),
    ("Hosts", "Maintenance mode with a pre-flight, and services over "
              "<code>ServiceSystem</code> — SSH, the shell, ntpd — with boot policy."),
    ("vApps", "Ordered power with the group sequence reported, membership, properties, "
              "and a members table with CPU and memory per VM."),
    ("Console", "Send keystrokes over <code>PutUsbScanCodes</code>, take a screenshot, or "
                "hand the terminal to <code>ssh</code> and take it back."),
    ("Lifecycle check", "Newer builds for the vCenter and every host, matched to the "
                        "release line each is already on — never a major version it would "
                        "be a migration to reach. Information only, nothing is changed."),
    ("Scripting", "<code>--json</code> on everything, exit codes that distinguish "
                  "not-found from ambiguous from refused, and a field picker that turns "
                  "<code>find</code> into a query tool."),
    ("Finding", "One palette over every object type, matching on names, IP and MAC "
                "addresses and guest hostnames — and, from a cached index, across every "
                "vCenter you have registered rather than only the one you are on."),
]


# ── one long page, in nine parts ─────────────────────────────────────────────
# (anchor, eyebrow, title, intro, [(sub anchor, sub title, prose, shots, extra)])

SECTIONS: list[tuple] = [
    (
        "connect", "Connecting", "Several vCenters, one keystroke apart",
        """<p>Credentials live in one Fernet-encrypted store with a <code>0600</code>
        keyfile, so they are never in shell history or a dotfile. An environment is written
        only after it has connected — there is no way to save one that has never
        worked.</p>""",
        [
            ("connect-manage", "The connection manager",
             """<kbd>Ctrl+E</kbd> anywhere. Add, edit, test, delete, set the default and
             connect, without leaving the app. The probe streams its steps — resolve,
             TCP, TLS, login, API version — so a failure names the stage it failed at
             rather than reporting <em>could not connect</em>.""",
             ["env_manager", "env_manager_shows_what_is_in_the_tree"],
             """<div class="cmds"><table><tbody>
             <tr><td>env add <span class="df">NAME --host H --user U</span></td><td>Prompts for anything omitted, tests, then saves.</td></tr>
             <tr><td>env list · info · test <span class="df">[--all]</span></td><td>Round-trip the credentials; report API version and latency.</td></tr>
             <tr><td>env use <span class="df">NAME</span></td><td>Set the default. <code>-e</code> overrides per command.</td></tr>
             <tr><td>env rm <span class="df">NAME</span></td><td>Forget it. The index for it goes too.</td></tr>
             </tbody></table></div>
             <p class="aside"><kbd>c</kbd> connects a vCenter <em>without</em> switching to
             it, and several can be connected at once — each becomes a root of the explorer
             tree, so one window shows every estate you are working across. <kbd>Enter</kbd>
             is the one that switches. The active environment cannot be dropped.</p>"""),

            ("connect-add", "Adding one, start to finish",
             """Six fields and a toggle. <strong>Name</strong> is what you will type after
             <code>-e</code> for the rest of the environment's life, so it wants to be short:
             <code>cloud</code>, not <code>vcsa-prod-fra1</code>. <strong>Host</strong> is the
             FQDN or the address — no scheme, no path; paste a whole URL like
             <code>https://vcsa.lab/</code> and it is trimmed to just that for you, a port in
             it moving into <strong>Port</strong>. <strong>User</strong> is whatever your
             vCenter calls it, SSO or domain. The password is masked as you type it and never
             reaches shell history, a dotfile or the log; it goes straight into the encrypted
             store — and <code>config passphrase set</code> locks it behind a passphrase of
             your own, so even that store cannot be read without it. <strong>Port</strong> is
             443 unless somebody moved it, and
             <strong>sync method</strong> can stay on <code>auto</code> until a transfer
             gives you a reason to pin it.<br><br>
             <kbd>Tab</kbd> moves, <kbd>Enter</kbd> tests and saves — in that order, and there
             is no way round it. An environment that has never connected is never written.""",
             ["env_add_form", "env_add_form_filled"],
             """<div class="cmds"><table><tbody>
             <tr><td>Tab · Shift+Tab</td><td>Next / previous field.</td></tr>
             <tr><td>Space</td><td>Flip a toggle — TLS verification, and whether this becomes the default.</td></tr>
             <tr><td>Enter</td><td>Test, then save if the test passed.</td></tr>
             <tr><td>Esc</td><td>Cancel. Nothing is written.</td></tr>
             </tbody></table></div>
             <p class="aside">The same thing on the CLI, which prompts for whatever you leave
             out: <code>zcli-vsphere env add cloud --host vcsa.cloud.zpod.io --user
             administrator@cloud.zpod.io</code>.</p>"""),

            ("connect-sync", "Sync method: where the bytes are staged",
             """The one field on the form whose answer is not obvious, and the help text
             — <em>auto, stream or cache</em> — says what the values are and nothing about
             what they do.<br><br>
             Start from the constraint: <strong>there is no vCenter-side pull outside the
             Content Library</strong>. Every sync is a client-side upload over an
             <code>HttpNfcLease</code>, so this setting cannot make vCenter fetch the OVA
             itself. It decides one thing only — whether the bytes pass <em>through</em>
             this process on their way from the URL to vCenter, or land on your disk
             first.""",
             [],
             """<div class="cmds"><table><tbody>
             <tr><td>stream</td><td>URL → this process → vCenter, one pass. Nothing is
             written locally, and the first byte reaches vCenter immediately. Requires the
             OVA&#x27;s members to appear in the order the descriptor asks for them.</td></tr>
             <tr><td>cache</td><td>Download the whole archive to
             <code>~/Library/Caches/zcli-vsphere/ova</code> first, then upload from it.
             Resumable, reusable, and indifferent to member order — at the cost of the
             full size on disk and a complete download before vCenter sees anything.</td></tr>
             <tr><td>auto</td><td>The default. Cached copy on disk → use it; otherwise
             stream, and fall back to cache if the stream cannot finish.</td></tr>
             </tbody></table></div>

             <p class="aside"><strong>Why member order matters.</strong> Streaming reads
             the tar forward only (<code>mode="r|"</code>), so a member vCenter asks for
             that the reader has already gone past cannot be reached — the archive would
             have to be fetched again from the start. Most OVAs are written descriptor-first
             and stream fine; the ones that are not are usually repacked ones. <code>cache</code>
             opens the staged file with random access, so the order stops mattering.</p>

             <p class="aside"><strong>What <code>auto</code> does, in order.</strong> The
             decision is made at upload time, not when the environment is added:</p>
             <div class="cmds"><table><tbody>
             <tr><td>1</td><td>Is there already a staged copy of this template? Then
             <code>cache</code>, and the transfer is annotated <em>cached locally</em>. This
             is why the second sync of a template is faster than the first even on
             <code>auto</code>.</td></tr>
             <tr><td>2</td><td>Otherwise <code>stream</code> — until the source produces no
             bytes for <strong>30 seconds</strong>, or the archive turns out not to be in
             descriptor order. Either one logs <em>stream failed … falling back to
             cache</em>, downloads the whole OVA, and restarts that file&#x27;s upload from
             zero. The progress note reads <em>auto fallback</em> and names which of the two
             it was.</td></tr>
             </tbody></table></div>
             <p class="aside">The fallback belongs to <code>auto</code> alone. Pin
             <code>--method stream</code> and a stalled source is an error, which is the
             point of pinning it.</p>

             <p class="aside"><strong>Choosing one.</strong></p>
             <pre class="term"><span class="m"># One vCenter on a fast link — nothing to tune</span>
$ zcli-vsphere env add cloud --host vcsa.cloud.zpod.io <span class="m">\\</span>
      --user administrator@cloud.zpod.io --method auto

<span class="m"># The same template onto three environments: download once, upload three times.</span>
<span class="m"># The catalog entry comes first — it is local, and it is what every later command</span>
<span class="m"># names. Adding it reads the OVA&#x27;s descriptor, which is where the property sheet</span>
<span class="m"># the deploy wizard draws comes from.</span>
$ zcli-vsphere template add zbox-13.6 --url https://cloud.tsugliani.fr/ova/zbox-13.6.ova
$ zcli-vsphere template cache zbox-13.6

<span class="m"># A command that *acts* takes one -e — several would be the wrong vCenter changed</span>
<span class="m"># quietly — so the fan-out is the shell&#x27;s job, and the cache is what makes it cheap.</span>
<span class="m"># Where a vCenter has more than one datastore or more than one network, sync will not</span>
<span class="m"># choose for you: it lists them and exits 2. Name them per environment, or let a</span>
<span class="m"># single-datastore vCenter answer for itself.</span>
$ for e in timetest vcf910400; do
      zcli-vsphere -e $e template sync zbox-13.6 -y
  done
$ zcli-vsphere -e zcli-qa template sync zbox-13.6 -y \
      --datastore mgmt-domain-cl01-ds-vsan01 \
      --network &quot;VM Network=mgmt-domain-cl01-vds01-pg-vm-mgmt&quot;

<span class="m"># A vCenter across the internet on a link that drops — never restart from zero</span>
$ zcli-vsphere env add cloud --host vcsa.cloud.zpod.io <span class="m">\\</span>
      --user admin --method cache

<span class="m"># A laptop with no room to stage a gigabyte</span>
$ zcli-vsphere env add zcli-qa --host vcsa.zcli-qa.zpod.io <span class="m">\\</span>
      --user administrator@zcli-qa.zpod.io --method stream</pre>

             <p class="aside">The setting is the environment&#x27;s default and
             <code>template sync --method</code> overrides it for one run, so pinning an
             environment costs nothing in flexibility. Two details that are not in the help
             text: a <code>file://</code> template is <strong>always</strong> treated as
             cached — no copy is made and <code>template cache --purge</code> will not
             delete your original — and purging frees both the staged <code>.ova</code> and
             any half-finished <code>.part</code> beside it.</p>"""),

            ("connect-probe", "What the test actually tests",
             """<kbd>Enter</kbd> on the form — or <kbd>t</kbd> on a row you already have —
             runs the probe, and every stage reports as it completes rather than at the end.
             That is the whole point: <em>could not connect</em> is useless, and knowing that
             TCP and TLS were fine and the login was refused is the difference between a fix
             and a guess.<br><br>
             The last two steps are not connectivity. <strong>scope</strong> counts what this
             account can actually see, which is how a read-only service account with a
             restricted role announces itself before you wonder why the inventory looks
             short. <strong>privs</strong> checks the four privileges the import and clone
             paths need — because discovering you cannot import an OVA <em>after</em>
             uploading a gigabyte of it is precisely the failure this tool exists to
             prevent.""",
             ["env_probe"],
             """<div class="cmds"><table><tbody>
             <tr><td>tcp</td><td>The socket opened, and how long it took.</td></tr>
             <tr><td>tls</td><td>Certificate verified, with the CN — or a warning that verification is off for this environment.</td></tr>
             <tr><td>login</td><td>Credentials accepted and a session acquired.</td></tr>
             <tr><td>api</td><td>What answered, and its build.</td></tr>
             <tr><td>scope</td><td>Datacenters, clusters, hosts and VMs this account can see.</td></tr>
             <tr><td>privs</td><td>Provisioning privileges — a warning naming each missing one, not a failure.</td></tr>
             </tbody></table></div>
             <p class="aside">A failed stage stops the probe and the environment is
             <em>not</em> saved. The line says which stage, and the note under it carries
             what the server said.</p>"""),

            ("connect-first", "First run",
             """With nothing configured the app opens on the manager rather than an error
             telling you to go and use the CLI. The first environment you add becomes the
             default.""",
             ["env_manager_first_run"],
             """<p class="aside">Certificates: <code>--insecure</code> is per invocation and
             per environment, never global. A saved environment records which choice was
             made, so a lab with a self-signed certificate does not quietly lower the bar
             for production.</p>"""),

            ("connect-session", "Staying connected",
             """A TUI holds one connection for hours. vCenter closes an idle session after
             thirty minutes, a load balancer recycles the socket sooner, and a NAT table
             has its own opinion. A keep-alive ping every ten minutes prevents the first;
             recovery handles the rest — the session is taken back <em>on the same stub</em>,
             so every managed object already handed out keeps working.""",
             [],
             """<pre class="term">$ zcli-vsphere vm list --limit 3
  <span class="y">cloud</span> <span class="m">· vcsa.cloud.zpod.io</span>

  <span class="m">NAME       PWR    GUEST                  CPU      MEM  IP ADDRESS       TOOLS</span>
  aaaa       <span class="g">● on</span>   Debian GNU/Linux 10…     2     4 GB  10.60.60.54      running</pre>
             <p class="aside">A run that picks its own vCenter says which one, once, before
             the first answer. With no <code>-e</code> and no <code>--all-envs</code> a
             command uses the default, and the default is invisible — which is how a path
             copied out of one environment comes to be run against another with nothing on
             screen to say so. It stays quiet where it would be noise: when you named an
             environment yourself, under <code>--all-envs</code> where every row says it
             already, under <code>-q</code>, and under <code>--json</code>, where a line of
             prose would be a parse error.</p>
             <p class="aside">Recovery is invisible on purpose: a dropped connection is
             reconnected and the work re-run once, with nothing on screen. Anything that
             survives that becomes one line, and the traceback goes to the log. What is
             never retried is a refusal — if vCenter answered, the connection is alive and
             the answer is real, including <em>wrong password</em>.</p>"""),
        ],
    ),

    (
        "find", "Finding", "Four hierarchies, one palette, and a search across every vCenter",
        """<p>Everything here reads from one cached inventory per type. Opening the palette
        after a list view costs nothing, because it is the same rows.</p>""",
        [
            ("find-explorer", "The explorer's four lenses",
             """An object's parent depends on the question. A host lives under a cluster;
             the same VM lives under a folder. <kbd>H</kbd> <kbd>V</kbd> <kbd>S</kbd>
             <kbd>N</kbd> switch lens, and parenthood comes from a per-lens table rather
             than the inventory path — which is why a VM hangs off the <em>cluster</em> in
             Hosts &amp; Clusters: DRS moves it between hosts, and a tree that reshuffles
             while you read it is worse than one that tells you slightly less.""",
             ["explorer_hosts_and_clusters", "explorer_vms_and_folders"],
             """<p class="aside">vCLS agents are hidden in Hosts &amp; Clusters and nowhere
             else, recognised by <code>config.managedBy</code> and never by name. A
             cluster's root resource pool is not drawn at all, because it <em>is</em> the
             cluster.</p>"""),

            ("find-lenses", "Storage and networks",
             """The same tree, rooted differently. Datastores carry their usage colour in
             the tree itself, so a nearly-full one is visible before you select it.
             Portgroups sit under the switch that owns them, and type comes from the
             object's class rather than its name — a real environment has a DVPG literally
             called <code>VM Network</code>.""",
             ["explorer_storage", "explorer_networks"],
             ""),

            ("find-lists", "The two flat lists",
             """Networks and Storage are the only types with a list view of their own, and
             they earn it: usage bars, VLANs, uplinks and port counts are columns a tree
             cannot carry. VMs, hosts and vApps had lists once and lost them — the explorer
             reaches all three through whichever hierarchy matches the question, and a flat
             list of the same rows with less context was a second way to do one thing.""",
             ["datastore_list"],
             """<p class="aside">Neither list has a selection gutter. Acting on several
             datastores or portgroups at once is not a convenience, it is a way to make one
             mistake many times — and a checkbox that leads nowhere is an invitation to
             try.</p>"""),

            ("find-palette", "Ctrl+K",
             """Every type at once, grouped in a fixed order so the shape of the result does
             not move under your fingers between keystrokes. Three rows per group with a
             line naming what was hidden, <kbd>Ctrl+O</kbd> to expand one, and the best
             overall match preselected so <kbd>Enter</kbd> straight after typing usually
             lands where you meant.""",
             ["palette_groups_every_type", "palette_prefix_scopes_to_one_group"],
             """<p class="aside">Prefixes scope it: <code>vm:</code> <code>h:</code>
             <code>cl:</code> <code>va:</code> <code>pg:</code> <code>ds:</code>
             <code>t:</code>. Matching is on names and addresses only — never paths, or
             <code>vm</code> would select every object in a datacenter with a /vm
             folder.</p>"""),

            ("find-address", "By address, MAC or guest hostname",
             """The three things you have when something is broken and none of them is the
             VM's name. A MAC search builds an index of every virtual NIC on first use —
             0.22 s for 77 VMs, then a millisecond — and a guest hostname is matched from
             VMware Tools, which is often not what vCenter calls the VM.""",
             ["palette_finds_an_ip_address", "palette_finds_a_mac_address",
              "palette_finds_a_guest_hostname"],
             ""),

            ("find-nothing", "When nothing matches",
             """The nearest names, not a blank pane. Everything in this tool that cannot
             find something offers what it does have — the CLI does the same, with exit
             code 3.""",
             ["palette_no_matches"],
             ""),

            ("find-advanced", "Advanced search",
             """The other question. Ctrl+K answers <em>take me to that thing</em>; this
             answers <em>show me all of them, like this</em>. Filter as you type, then
             <kbd>Ctrl+F</kbd> for scope, type, fields and sort. Fields are offered once a
             type is chosen, because objects of different types share no properties — a CPU
             column over datastores and VMs is blank for half its rows.""",
             ["search_pane", "search_view_options"],
             """<p class="aside">Clicking a column heading sorts by it and again reverses.
             Sorting is numeric where a cell is a number — a VMS column of 9 and 10 ordered
             as text puts ten first — and rows with no value in that field sort last in
             both directions.</p>"""),

            ("find-across", "Across every vCenter",
             """Advanced search spans all registered environments by default; the others are
             read from a small on-disk index rather than logged into. <kbd>Enter</kbd> on a
             result connects to that vCenter and opens the object, resolved live by moref.
             In Ctrl+K the same is available on demand with an <code>@</code> prefix,
             because that pane is about getting somewhere fast — and Ctrl+K searches every
             vCenter you have <em>open</em> in the tree without any prefix at all, since
             those are already connected and already cached.""",
             [],
             """<pre class="term">$ zcli-vsphere find esxi11 --all-envs
  <span class="c">󰒋</span>  esxi11.cloud.zpod.io    /Datacenter/host/Cluster/esxi11.cloud.zpod.io
  <span class="m">elsewhere</span>
  <span class="y">timetest</span>   <span class="c">󰒋</span>  esxi11.timetest.zpod.io   /Datacenter/host/Cluster/…   2h ago
  <span class="y">vcf910400</span>  <span class="c">󰒋</span>  esxi11.vcf910400.zpod.io  /mgmt-domain-dc01/host/…     2h ago</pre>
             <p class="aside">The environment you are connected to is never served from the
             index, an environment with no index is reported rather than quietly connected
             to, and every answer carries its age. What the index holds, and what it costs,
             is its own page below.</p>"""),

            ("find-index", "The local index, and what it costs",
             """<code>index list</code> is the answer to "what have I got cached, and how
             stale is it": one heading per environment with its object count and age, and
             underneath, a tree of what is in it — one line per type, in the inventory's own
             order, vCenter at the top and virtual machines at the bottom, each in the
             colour and marker that type wears everywhere else.<br><br>
             <code>index refresh --all-envs</code> writes every one of them in a single run
             and prints what went in, which is also how you find out that a type the account
             cannot see was skipped. Above the listing are three lines saying what the index
             is, what reads it and what it costs — because <kbd>F10</kbd> explains the
             staleness and <code>--help</code> explains the flags, and neither of them is on
             screen at the moment you run the command.""",
             [],
             """<p class="aside">Names, paths, morefs and the addresses a search matches on
             — nothing that is not already on your screen — written <code>0600</code> beside
             the config. No credential is in it, and <strong>nothing is fetched behind your
             back</strong>: it is written when you run <code>index refresh</code> and at no
             other time, which is the same rule the release feeds follow.</p>"""),

            ("find-cli", "From the CLI",
             """<code>find</code> is the same search. With <code>--type</code> it becomes a
             query tool: <code>--fields</code> chooses columns from the descriptor and from
             the raw properties, <code>--sort</code> orders them, <code>--json</code> takes
             the lot away.""",
             [],
             """<pre class="term">$ zcli-vsphere -e cloud find esxi --type h --fields name,STATUS,VER,summary.hardware.memorySize --sort -summary.hardware.memorySize
  <span class="m">NAME                  STATUS  VER      SUMMARY.HARDWARE.MEMORYSIZE</span>
  esxi11.cloud.zpod.io  ● ok    8.0.3 ↑  51534311424
  esxi12.cloud.zpod.io  ● ok    8.0.3 ↑  51534311424
  esxi13.cloud.zpod.io  ● ok    8.0.3 ↑  51534311424

  <span class="m">3 objects</span>

$ zcli-vsphere find --type ds --fields '?'      <span class="m"># what this type offers</span>
  ENV · NAME · PATH · MOREF · TYPE · CAPACITY · FREE · USED · VMS
  summary.type · summary.capacity · summary.freeSpace · summary.accessible …</pre>"""),
        ],
    ),

    (
        "read", "Reading an object", "Everything known about it, beside everything you can do to it",
        """<p><kbd>Enter</kbd> opens the full view: the object on the left, its operations
        on the right. Actions declare their own preconditions, so one you cannot use says
        <em>needs on</em> rather than failing when pressed.</p>""",
        [
            ("read-vm", "A virtual machine",
             """Identity, live utilisation against that VM's <em>own</em> allocation, the
             network cards with their backing type and MAC, storage, guest filesystems and
             OVF properties. The flags line at the top carries the three facts that are
             invisible in every list and each of which turns a routine operation into an
             incident: a snapshot nobody remembers, a connected CD device, and a VM blocked
             on a question.""",
             ["detail_screen_vm"],
             """<pre class="term">$ zcli-vsphere -e cloud vm info vcsa
  <span class="m">IDENTITY</span>
    guest os      Other 3.x or later Linux (64-bit)
    hostname      vcsa.cloud.zpod.io
    tools         <span class="g">running</span> · 13312
  <span class="m">RESOURCES</span>
    cpu           4 vCPU · 1 core/socket    █░░░░░░░░░    7%  525 MHz
    memory        21 GB                     █░░░░░░░░░   13%  2795 MB active
  <span class="m">STORAGE</span>
    allocated     741.8 GB
    written       █░░░░░░░░░░░░░░░░░░░ 62.9 GB of 741.8 GB  8%
    cdrom1        CD/DVD drive 0 (disconnected)</pre>"""),

            ("read-live", "Live counters, per VM",
             """CPU against what that VM could use, active memory against configured,
             consumed beside it, network and per-disk throughput with storage latency, and
             uptime. Percentages are of the VM's own allocation — 80% of two vCPUs and 80%
             of thirty-two are the same colour and the same problem. Consumed memory is
             drawn flat rather than in the usage gradient: a VM consuming all of its
             configured memory is the normal steady state, and a column that is always red
             stops meaning anything.""",
             [],
             """<p class="aside">Ballooning and swapping appear only when they are
             happening. They are the memory-pressure signals that matter, and printing
             <em>0 MB ballooned</em> next to a real swap figure reads as two problems where
             there is one.</p>"""),

            ("read-host", "A host",
             """ESXi build, hardware, load, and then the deep configuration: the network
             topology as a diagram, every physical NIC with MAC, speed, driver and the
             switch it serves, VMkernel ports with their services, storage adapters and
             every LUN. Fetched on open — the host <em>list</em> stays one batched
             call.""",
             [],
             """<pre class="term">$ zcli-vsphere -e cloud host info esxi11.cloud.zpod.io
  <span class="m">EVACUATION</span>
    vms to move   3 running
    memory        29 GB needed · 38 GB free on 2 other hosts
    blocked       <span class="g">✓ nothing stops these VMs moving</span></pre>
             <p class="aside">The evacuation block is the pre-flight for maintenance mode:
             how many VMs, whether the memory fits on the rest of the cluster, and which
             VMs cannot move — a CD device pinning one to this host, a disk on storage no
             other host mounts, a portgroup no other host has.</p>"""),

            ("read-cluster", "A cluster",
             """Aggregate CPU, and consumed against active memory as two separate bars —
             they routinely differ by three or four times, and a capacity decision needs
             both. Per host, all four metrics form a table with a gradient bar each, so the
             gap between consumed and active is something you see rather than calculate.
             DRS and HA are decoded into words, including the admission-control policy and
             any DRS fault with the VM it applies to.""",
             [],
             """<p class="aside">The per-host table folds onto two lines when the terminal
             is too narrow for it, and folds back on resize. Names are never truncated to
             make room — the columns give way from the right instead.</p>"""),

            ("read-datastore", "A datastore",
             """Capacity, what is attached, where the space went, the vSAN block when it is
             vSAN, and every VM with disks here — collapsed to one line each by default,
             <kbd>Space</kbd> to expand into the individual disks. A VM straddling two
             datastores says so.""",
             ["detail_screen_datastore"],
             """<p class="aside">Hosts in the same cluster that <em>cannot</em> see a shared
             datastore are named: three hosts of four is a placement trap that works until
             HA puts a VM on the fourth. Local disks are exempt, by
             <code>summary.multipleHostAccess</code> rather than by name.</p>"""),

            ("read-vapp", "A vApp",
             """A vApp is deployed as one thing and read as one thing, so its members carry
             a CPU and a memory bar each — three where the pane has room, two where it does
             not, none on a narrow one. The start order is vCenter's business: it honours
             what the vApp declares on power-on, and this page no longer restates it.""",
             ["detail_screen_vapp"],
             ""),

            ("read-related", "Going to what a page mentions",
             """<kbd>g</kbd> opens anything the page lists — a vApp's VMs, the VMs on a
             datastore, the datastores a cluster can reach, the portgroup a NIC is on.
             Grouped by type, filtered as you type, because <em>which datastore</em> and
             <em>which network</em> are different questions and a flat list of twenty rows
             answers neither quickly.""",
             ["related_picker"],
             ""),

            ("read-events", "What happened to it",
             """<kbd>v</kbd> on any object: what vCenter has recorded about it lately,
             newest first, errors in red. Scoped to the object itself rather than its
             children — a cluster's own events are about the cluster, and four hundred VM
             power-ons underneath would bury them.""",
             [],
             """<pre class="term">$ zcli-vsphere -e cloud event esxi11.cloud.zpod.io -n 4
  07-15 18:09  <span class="m">system</span>  DRS migrated zbox-01 from esxi12 to esxi11 in cluster Cluster
  07-15 18:09  <span class="m">system</span>  Migrating zbox-01 off host esxi12
  07-08 15:04  <span class="m">system</span>  Alarm 'Host memory usage' changed from Gray to Green
  07-08 15:02  <span class="m">system</span>  Task: Migrate virtual machine</pre>"""),
        ],
    ),

    (
        "storage", "Storage", "Three numbers that mean three different things",
        """<p>vSphere reports VM storage in ways that are easy to misread, and this tool
        was misreading them for a while. <code>summary.storage.committed</code> is space on
        the datastore with every replica in it; a disk's <code>capacityInKB</code> is what
        the guest sees. Dividing one by the other produces a percentage that means
        nothing.</p>""",
        [
            ("storage-vm", "What a VM occupies",
             """The bar is the disks and only the disks, against what they were allocated,
             in the guest's own units — so a VM whose thin disks are full reads 100% rather
             than 194%. Swap has its own line, because on anything with more memory than
             disk it is most of every other figure vSphere reports. And the maximum is
             spelled out, because <em>104 GB</em> on a VM with 28 GB of disk is
             unexplainable otherwise.""",
             [],
             """<pre class="term">  <span class="m">STORAGE</span>
    allocated       28.0 GB   <span class="m">across 3 disks, all thin</span>
    written         ███░░░░░░░░░░░░░░░░░ 4.7 GB of 28.0 GB  17%
    swap            48.1 GB   <span class="m">memory that is not reserved, while the VM runs</span>
    maximum         56.0 GB disks (28.0 GB × 2 copies)  +  48.1 GB swap  +  346 MB other  =  104.4 GB
    policy          vSAN Default Storage Policy
                     <span class="y">FTT=1</span>  RAID-1 · 2 copies  thin</pre>
             <p class="aside">The decomposition is measured from <code>layoutEx</code>, not
             modelled: vSphere files a vSAN disk under <code>diskDescriptor</code> and a
             VMFS or NFS one under <code>diskExtent</code>, and the host's userworld swap
             under <code>uwswap</code>. Checked against fourteen VMs on a production
             cluster before it was written into the page.</p>"""),

            ("storage-policy", "Storage policies, as facts rather than a sentence",
             """The policy's name is what it is called; the chips are what it does. FTT
             takes the accent, the RAID level it implies sits beside it, and anything that
             trades away a guarantee — force provisioning, disabled checksums — is in the
             warning hue. Stripe width, space reservation, cache reservation, an IOPS limit
             and a stretched cluster's site FTT appear when set and stay silent at their
             defaults.""",
             [],
             """<p class="aside">Replicas are FTT+1 only under mirroring.
             <code>replicaPreference</code> decides mirroring against erasure coding and
             FTT decides RAID-5 against RAID-6, so an erasure-coded FTT=1 reads
             <em>1.33× capacity</em> rather than <em>2 copies</em> — the difference between
             a correct capacity plan and one that is wrong by half.</p>"""),

            ("storage-snapshots", "Snapshots: the tree, and what it costs",
             """Three ways to read them — the commands that <em>change</em> a tree,
             <code>create</code>, <code>rm</code> and <code>revert</code>, sit with the
             other things you do to a VM, each guarded by what it costs. Here is the
             reading side. <code>vm snapshot list</code> sweeps an
             environment in one batched call and sorts by what they are costing;
             <code>tree</code> draws the chain, because on a branched tree the
             <em>shape</em> is the information and a list sorted by date hides it;
             <code>info</code> is one snapshot in full. Each takes a VM, a path, or nothing
             at all — and <code>--all-envs</code>, or <code>-e "cloud, vcf910400"</code>,
             because "where are my snapshots" is a question about an estate rather than
             about one vCenter.<br><br>
             Age carries the warning colour: one taken this morning is a backup, one from
             last year is a datastore leak nobody is watching. A VM's own page carries the
             same reading in its <strong>STORAGE</strong> section, so the question is
             answered wherever you already are.""",
             [],
             """<pre class="term">$ zcli-vsphere -e vcf910400 vm snapshot tree

     <span class="y">vcflicense</span>
  └─ first                                   <span class="c">1</span>  2026-08-20 13:38     <span class="g">9d</span>          —  disk only
     ├─ first-with-mem                       <span class="c">2</span>  2026-08-20 13:38     <span class="g">9d</span>          —  with memory
     │  └─ VM Snapshot 8/20/2026, 4:33:39 PM <span class="c">3</span>  2026-08-20 14:33     <span class="g">9d</span>          —  disk only
     │     └─ MOAR                           <span class="c">4</span>  2026-08-20 14:33     <span class="g">9d</span>          —  disk only
     │        └─ MOOOOOARRRR!                <span class="c">5</span>  2026-08-20 14:34     <span class="g">9d</span>          —  disk only  <span class="y">← current</span>
     └─ SECOND                               <span class="c">6</span>  2026-08-20 14:35     <span class="g">9d</span>          —  disk only
        └─ moar ?                            <span class="c">7</span>  2026-08-20 14:36     <span class="g">9d</span>          —  disk only
           └─ YES MOAR !                     <span class="c">8</span>  2026-08-20 14:36     <span class="g">9d</span>          —  disk only


  <span class="m">1 VM carrying 8 snapshots · 8 MB · oldest 9 days</span></pre>
             <p class="aside">This is the reading side; the commands that <em>change</em> a
             tree — <code>create</code>, <code>rm</code> and <code>revert</code> — live with
             the VM, each guarded by what it costs, and <code>revert</code> refuses a
             management appliance outright. What the storage page cares about is the cost:
             sizes are the redo logs the
             snapshots are pinning — on one real VM, 131 GB on top of a 52 GB base disk. On
             a <em>branched</em> tree they are left blank rather than guessed: the nth redo
             log belongs to the nth snapshot only on a straight chain, and attributing one
             to the wrong branch is worse than saying nothing.</p>"""),

            ("storage-mount", "Mounting an NFS datastore on more hosts",
             """A share exists and some of the hosts in the cluster can see it. The pane
             lists the ones that <em>cannot</em> — never every host with the mounted ones
             ticked, because a ticked box reads as something you could untick, and
             unticking a mount is not what removing a datastore is — that is its own pane,
             with its own guards, below.<br><br>
             Pick the hosts, press Enter, and each one gets a line: a spinner while it
             tries, then a tick, or the host's own words. They run in parallel, because one
             host with a firewall in the way should not hold up the other three, and they
             fail for reasons that have nothing to do with each other.<br><br>
             A new share is the same operation with the details typed rather than read —
             vSphere has no notion of a datastore that exists and is mounted nowhere, so
             adding one <em>is</em> mounting it on the first host. That one is a wizard:
             protocol, the share, the hosts, the VMkernel adapter — one for all of them or
             one per host — and a recap, because the last moment a typo is cheap is before
             four hosts report the same refusal.<br><br>
             Both surfaces do the same work, and the four shares on <code>zcli-qa</code>
             are how that was checked: <code>NFS-02</code> and <code>NFS-03</code> were
             mounted on all three hosts with the command above, <code>NFS-04</code> and
             <code>NFS-05</code> through the wizard on the right. Twelve mounts, two
             surfaces, one <code>mounts.mount</code> underneath — which is the point of
             having both rather than the reason to doubt one.""",
             # The first is the case's own picture, paired with the CLI capture; the rest
             # follow the flow: which hosts, which adapters, and the plan read back.
             ["mount_pane_shows_what_each_host_said",
              "mount_pane_lists_the_hosts_without_it",
              "add_datastore_wizard_picks_the_adapters",
              "add_datastore_wizard_reads_the_plan_back",
              "add_datastore_wizard_ends_with_a_result_per_host"],
             """<pre class="term">$ zcli-vsphere -e zcli-qa datastore add NFS-02 --server zcore.zcli-qa.zpod.io --folder /FILER/STORAGE01/NFS-02

  <span class="m">mounting</span> NFS-02  <span class="m">zcore.zcli-qa.zpod.io:/FILER/STORAGE01/NFS-02  NFS</span>

  esxi11.zcli-qa.zpod.io  <span class="g">✓ mounted</span>
  esxi12.zcli-qa.zpod.io  <span class="g">✓ mounted</span>
  esxi13.zcli-qa.zpod.io  <span class="g">✓ mounted</span>

  <span class="g">3 mounted</span>

$ zcli-vsphere -e zcli-qa datastore add NFS-99 --server zcore.zcli-qa.zpod.io --folder /FILER/STORAGE01/NFS-99

  esxi11.zcli-qa.zpod.io  <span class="r">✗ Mount failed: Unable to complete Sysinfo operation.  Please see the VMkernel log file for more details.: The NFS server denied the mount request</span>
  esxi12.zcli-qa.zpod.io  <span class="r">✗ Mount failed: … The NFS server denied the mount request</span>
  esxi13.zcli-qa.zpod.io  <span class="r">✗ Mount failed: … The NFS server denied the mount request</span>

  <span class="m">0 mounted · </span><span class="r">3 failed</span>          <span class="m">exit 7</span></pre>
             <p class="aside">The reason is the point. vCenter reports a failed mount as
             <code>An error occurred during host configuration: .</code> — a template with
             an empty slot — and puts what the host actually said in a field beside it.
             Every fault in this tool now reads that field, so a denied export, a wrong
             path and an adapter on the wrong subnet are three different sentences instead
             of one shrug.</p>
             <p class="aside">The last picture is the reason the adapter step exists at
             all: three hosts, one share, two adapters — the two mounting through the one
             that can reach the filer land, the third does not, and the only difference
             between the lines is which adapter it went out of. A mount is not a thing that
             succeeds or fails; it is a thing that succeeds or fails per host.</p>
             <p class="aside">Removing one is its own action — <code>d</code> on a
             datastore, <code>datastore rm</code> on the command line — and it is guarded
             rather than offered: it names the hosts it would take the share from, refuses
             while anything at all is registered on it, and asks before it starts. It is
             not the mount pane with the ticks reversed, because it is not the same
             operation and reading it as one is how a datastore with a running VM on it
             gets removed from underneath it.</p>"""),

            ("storage-datastore", "Where a datastore's space went",
             """vSphere reports usage as one number and the vSAN Management SDK breaks it
             down by vSAN's own object types. This does it from the VMs instead, in
             categories you can act on — a snapshot can be deleted, a swap file cannot —
             from one batched read of every VM's file layout.""",
             [],
             """<pre class="term">  <span class="m">WHERE THE SPACE WENT</span>
    virtual disks █████░░░░░ 418.5 GB  57%
    swap          ██░░░░░░░░ 155.9 GB  21%
    logs, config  █░░░░░░░░░ 29 MB  0%
    unattributed  ██░░░░░░░░ 161.3 GB  22%</pre>
             <p class="aside">The remainder is named rather than folded into another row:
             vSAN's own objects, templates, and anything the datastore does not list as a
             VM. Files are counted where they live, by the datastore in their path, so a VM
             spanning two datastores is not charged to both.</p>"""),

            ("storage-clusters", "Datastore clusters",
             """A datastore cluster is a set of datastores that Storage DRS places VMs
             across, and until this release the only surface that drew one was the tree.
             The Storage view lists them beside the datastores now — the cluster first, its
             own shares under it, the ones in no cluster last — because they are one
             question: where can this VM go, and how full is it. Two types in one list, so
             the marker in the gutter and the <code>TYPE</code> column say which a row is.
             <br><br>
             The page is the same three sections on both surfaces: what it holds, how full
             its members are between them, and the Storage DRS configuration that is the
             reason it is a cluster and not a folder.""",
             ["detail_screen_datastore_cluster"],
             """<pre class="term">$ zcli-vsphere datastore cluster list
  <span class="m">NAME              DATASTORES     CAPACITY         FREE    USED</span>
  sddc-ds-cluster            3       2.9 TB       2.9 TB      0%

$ zcli-vsphere datastore cluster info sddc-ds-cluster
  <span class="m">STORAGE DRS</span>
    enabled              <span class="g">yes</span>
    automation           <span class="y">manual</span>
    keep vmdks together  yes
    io load balancing    no</pre>
             <p class="aside">Membership is read from the datastores rather than from the
             cluster's own <code>childEntity</code>, which is what a datastore's page
             already needs to name the cluster it is in — one answer, asked from either
             end. It is not a column on the datastore listing: sixteen cells for a field
             most estates leave empty pushed the usage bar off an 80-column terminal, and
             the page is where there is room to say it.</p>"""),

            ("storage-vsan", "vSAN health, membership and resync",
             """The three questions asked before touching a vSAN cluster, and two of them
             turn out not to need the vSAN Management SDK at all.
             <code>QueryHostStatus</code> per host gives health, the master/backup/agent
             role and — the useful part — how many members <em>that host</em> can see.
             <code>QuerySyncingVsanObjects</code> gives the resync queue.""",
             [],
             """<pre class="term">$ zcli-vsphere -e vcf910400 datastore info mgmt-domain-cl01-ds-vsan01
  <span class="m">VSAN</span>
    architecture  ESA (express storage)
    nodes         3   <span class="g">all healthy</span>
    partition     <span class="g">✓ every node sees all 3</span>
    resyncing     <span class="g">✓ nothing — safe to take a host out</span>
    raw capacity  ██░░░░░░░░ 735.8 GB of 2.5 TB  29%</pre>
             <p class="aside">Membership is checked even when it passes: a partition halves
             your availability while every VM keeps running, and a silent check is one
             nobody knows is being made. Capacity here is <em>raw</em>, before replication —
             a VM's own figures already account for its policy, and adding the two together
             is how a cluster appears to have twice the room it has.</p>"""),

            ("storage-balance", "Disk balance",
             """Per host, and per device within the host. The host figure alone hides the
             thing that bites: a rebuild targets a <em>disk</em>, so one device at 90% while
             its neighbours sit at 30% refuses writes long before the host looks full. vSAN
             health calls the gap disk balance and flags it at 30%; the table shows the
             spread and the points between them.""",
             [],
             """<pre class="term">    <span class="m">HOST / STORAGE POOL     USED                       DISKS  SPREAD ACROSS DISKS</span>
      ▸ esxi11              █████▉                29%  2       27% →  72%   <span class="y">45 pts</span>
      ▸ esxi12              █████▉                29%  2       28% →  46%   18 pts
      ▸ esxi13              █████▉                29%  2       27% →  72%   <span class="y">45 pts</span></pre>
             <p class="aside">ESA claims every device into one pool per host and has no
             cache tier, so the column is headed <em>storage pool</em> there and
             <em>disk group</em> on OSA — and cache devices are excluded from capacity on
             OSA and included on ESA, which is the difference between a correct total and
             one inflated by every SSD in the cluster.</p>"""),
        ],
    ),

    (
        "network", "Networking", "What a portgroup is, not just what it is called",
        """<p>Type comes from the object's class, never its name. A real environment has a
        DVPG called <code>VM Network</code>, and any check keying off that name is wrong on
        the first vCenter it meets.</p>""",
        [
            ("net-list", "The networks view",
             """Grouped by switch, because what you look for is <em>the networks on this
             switch</em> and a name-sorted list interleaves two that have nothing to do with
             each other. An uplink says <code>uplink</code> in the warning hue — it is the
             one network you must not place a VM on, and vCenter lists it beside the real
             ones. VLAN 0 reads <code>untagged</code>.""",
             ["network_list"],
             """<pre class="term">$ zcli-vsphere -e cloud network list
  <span class="m">NAME                  TYPE    VLAN        SWITCH                 PORTS  HOSTS   VMS</span>
  DSwitch-DVUplinks-20  <span class="y">uplink</span>  0-4094      DSwitch                   12      3     0
  VM Network            dvpg    untagged    DSwitch                  128      3     7</pre>"""),

            ("net-standard", "Standard portgroups",
             """A standard portgroup is defined on each host separately, so nothing on the
             network object carries its VLAN — the column read <code>—</code> for every one
             of them. One batched call for the hosts' network configuration fills it in, and
             where hosts disagree the answer is <code>mixed</code>: the same portgroup name
             on two VLANs is a real misconfiguration you would otherwise meet as a VM that
             will not migrate.""",
             [],
             """<p class="aside">The HOSTS column exists for the same reason. A portgroup
             present on three hosts of five is a placement trap, and nothing else in the
             list would tell you.</p>"""),

            ("net-topology", "Host network topology",
             """On a host page: each switch drawn with the portgroups fanning into it and
             the uplinks out of it, then every physical NIC with its MAC, negotiated speed
             and driver, and every VMkernel port with its address, MTU and the services it
             carries — management, vMotion, vSAN.<br><br>
             The card's own name — <code>Ethernet Controller X710 for 10GbE SFP+</code>, the
             first thing a vendor asks for — is longer than the address, the link, the
             driver and both firmware versions together, so it is not on the row by default.
             A <span class="y">▸</span> on the row says there is more behind it:
             <kbd>b</kbd> shows them in the TUI, <code>--long</code> on the command line.
             It was never displayed anywhere before, because it is not on the NIC at all —
             it lives on the host's PCI device list, keyed by the NIC's PCI address.""",
             [],
             """<pre class="term"><span class="m"># -s picks which section; -l shows the longer form of what is in it</span>
$ zcli-vsphere -e cloud host info esxi11 -s physical-nics

  <span class="m">PHYSICAL NICS</span>
    vmnic0        <span class="y">▸</span> 00:50:56:91:f5:d9  10 Gb  nvmxnet3  <span class="v">2.0.0.31</span>  fw <span class="v">4</span>   uplink for DSwitch
    vmnic1        <span class="y">▸</span> 00:50:56:91:11:cf  10 Gb  nvmxnet3  <span class="v">2.0.0.31</span>  fw <span class="v">4</span>   uplink for DSwitch

$ zcli-vsphere -e cloud host info esxi11 -s physical-nics <span class="y">--long</span>

  <span class="m">PHYSICAL NICS</span>
    vmnic0        <span class="y">▾</span> 00:50:56:91:f5:d9  10 Gb  nvmxnet3  <span class="v">2.0.0.31</span>  fw <span class="v">4</span>   uplink for DSwitch
        <span class="v">VMware Inc vmxnet3 Virtual Ethernet Controller</span>
    vmnic1        <span class="y">▾</span> 00:50:56:91:11:cf  10 Gb  nvmxnet3  <span class="v">2.0.0.31</span>  fw <span class="v">4</span>   uplink for DSwitch
        <span class="v">VMware Inc vmxnet3 Virtual Ethernet Controller</span></pre>
             <p class="aside">Two flags that sound alike and are not.
             <code>--section</code>/<code>-s</code> chooses <em>which part of the page</em>
             you get. <code>--long</code>/<code>-l</code> is global and chooses <em>how much
             of each row</em> you get — the inventory path on a listing, the card name here.
             It goes on either side of the command, like every other global flag:
             <code>-l host info esxi11</code> and <code>host info esxi11 -l</code> are the
             same run. And <code>--json</code> needs neither: <code>model</code> and
             <code>vendor</code> are on every NIC in the payload, because a program has no
             key to press.</p>"""),
        ],
    ),

    (
        "operate", "Operating", "One key opens everything you can do; nothing runs by reflex",
        """<p>No operation has a key of its own. Power, maintenance mode, deploy, destroy —
        all of them live behind <kbd>x</kbd>, two keystrokes instead of one, and none of
        them reachable by accident.</p>""",
        [
            ("op-actions", "The actions pane",
             """Availability is shown rather than hidden: an action that needs the VM off
             says so instead of quietly doing nothing. Destructive ones state the
             consequence — a host's maintenance action reads <em>evacuates or refuses
             depending on DRS</em> rather than the word <em>confirms</em>. Inside the pane
             each action keeps its letter, so <kbd>x</kbd> <kbd>p</kbd> powers on.""",
             [],
             """<div class="cmds"><table><tbody>
             <tr><td>VM</td><td>power on · shutdown guest · restart guest · power off · reset · send keys · screenshot · console links · vMotion · xvMotion · modify NIC connection · grow disk · destroy</td></tr>
             <tr><td>Host</td><td>enter maintenance · exit maintenance · services</td></tr>
             <tr><td>vApp</td><td>power on · shutdown · power off · suspend</td></tr>
             <tr><td>Template</td><td>deploy from this · delete template</td></tr>
             <tr><td>Alarm</td><td>acknowledge · clear alarms of this kind</td></tr>
             </tbody></table></div>"""),

            ("op-nics", "Which network each leg is on",
             """<kbd>x</kbd> <kbd>w</kbd> on a VM: every adapter with its MAC, the portgroup
             it is on, its backing type and whether it is connected — then the portgroups
             that VM's <em>host</em> can see, as a list you type at rather than arrow
             through, with a green dot on the one it is on now.<br><br>
             The host's list, not the vCenter's: a portgroup on a switch this host is not
             attached to is accepted by <code>ReconfigVM_Task</code> and then leaves the
             guest on a network with no uplink. Uplink portgroups are excluded for a
             sharper version of the same reason. Choosing the portgroup a NIC is already on
             is a no-op with a note rather than a reconfigure.<br><br>
             Verified on a real vCenter: a NIC moved from a distributed portgroup to a
             standard one and back through this pane, read off vCenter after each step
             rather than out of the pane — which is the case the backing code exists for,
             since building the wrong backing object is accepted and then does nothing.""",
             [],
             """<pre class="term">$ zcli-vsphere -e timetest vm net targets vcsa

  VM Network   <span class="m">dvpg  vlan 0  DSwitch  </span><span class="g">a NIC is on this one</span>

  <span class="m">1 reachable from this VM\'s host</span>

$ zcli-vsphere -e timetest vm net set vcsa --nic nic0 --network VM Network</pre>"""),

            ("op-hardware", "Raising a VM's hardware version",
             """The gap that has teeth. vSphere Data Sets need virtual hardware 20 or
             newer; a VM cloned from a template built before that arrives at 14. The
             feature is on the vCenter, on the host, and refused on the VM — and the tool
             that reported the refusal could not fix it, so the four boxes these pages are
             captured on had to be upgraded through raw pyVmomi to make the data-set pages
             possible at all.<br><br>
             <code>vm hw upgrade</code> is that missing step, and <kbd>U</kbd> in the
             actions pane is the same operation. It takes the newest version the host
             supports unless you name one, and it upgrades the machine <strong>now</strong>
             rather than scheduling it: vCenter will accept a scheduled upgrade and change
             the VM hours later, which is a thing to ask for on purpose and never a thing
             to receive because a command was typed at the wrong moment.""",
             ["the_hardware_upgrade_is_offered_on_a_powered_off_vm"],
             """<div class="cmds"><table><tbody>
             <tr><td>vm hw upgrade <span class="df">NAME</span></td><td>To the newest the host supports. Confirms first.</td></tr>
             <tr><td>vm hw upgrade <span class="df">NAME --version vmx-21</span></td><td>To a named version, for a cluster you still have to vMotion across.</td></tr>
             <tr><td>U <span class="df">in the actions pane</span></td><td>The same operation, greyed while the VM is on.</td></tr>
             </tbody></table></div>
             <p class="aside"><strong>Powered off, and it says so rather than waiting.</strong>
             A running VM is refused with the command that stops it, because the alternative
             — accepting the request and applying it at some later reboot — is a machine
             that changes when nobody is watching.</p>
             <pre class="term">$ zcli-vsphere -e zcli-qa vm hw upgrade zbox-35 -y
  <span class="m">✗ usage  zbox-35 is powered on</span>
  <span class="m">         virtual hardware is upgraded while the machine is off</span>
  <span class="m">         fix: zcli-vsphere vm off zbox-35  (or shutdown, with Tools)</span></pre>
             <p class="aside">An upgraded VM will not run on an older host, and this tool
             cannot put the version back — which is why both surfaces confirm. The upgrade
             itself is additive: the guest sees the new devices at its next boot.</p>"""),

            ("op-power", "Power and guest operations",
             """Guest operations refuse without VMware Tools rather than silently falling
             back to a hard action — <em>shutdown guest</em> failing over to <em>power
             off</em> is how a database loses a write. Every task reports progress on the
             object's own page, so the result lands where it belongs.""",
             [],
             """<div class="cmds"><table><tbody>
             <tr><td>vm on · off · shutdown · restart · reset</td><td><code>--wait-for-ip</code> where it makes sense.</td></tr>
             <tr><td>vm rm <span class="df">REF</span></td><td>Names the disks and any snapshots first, and refuses a linked clone.</td></tr>
             <tr><td>vapp on · shutdown · off · suspend</td><td>vCenter drives the sequence; the group order is reported as it runs.</td></tr>
             </tbody></table></div>"""),

            ("op-maint", "Maintenance mode",
             """The pre-flight first — VMs, memory headroom, and what cannot move — then the
             mode itself. vCenter reports that a VM cannot be migrated at the moment it
             fails to migrate it, with the host half evacuated and DRS retrying; the three
             reasons that account for almost all of it are knowable before you start.""",
             [],
             """<div class="cmds"><table><tbody>
             <tr><td>host maintenance enter <span class="df">REF</span></td><td>Same <code>ops.maintenance</code> the TUI calls.</td></tr>
             <tr><td>host maintenance exit <span class="df">REF</span></td><td></td></tr>
             <tr><td>host service <span class="df">REF start|stop|policy</span></td><td>SSH, the shell, ntpd — with boot policy.</td></tr>
             </tbody></table></div>"""),

            ("op-alarms", "Alarms",
             """Every triggered alarm worst-first, with severity colouring, the object it is
             on carrying the same type marker the tree uses, and acknowledged ones dimmed
             rather than hidden. <kbd>A</kbd> hides them entirely.""",
             ["alarm_pane", "alarm_pane_hides_acknowledged"],
             """<p class="aside">Two operations, because two is what vSphere offers.
             <em>Acknowledge</em> takes one alarm and leaves it red, recording who accepted
             it. There is no per-alarm reset: <code>AlarmManager</code> clears by
             <em>filter</em> — status, entity type, trigger type, with no entity field at
             all — so the second action says <em>clear N of this kind</em>, lists exactly
             which alarms that is, and confirms. Event-triggered only: a metric alarm is
             re-evaluated within seconds and comes straight back.</p>"""),

            ("op-tasks", "Tasks, pushed",
             """The task pane does not poll. A dedicated property collector blocks in
             <code>WaitForUpdatesEx</code> and vCenter pushes each state and progress change
             — 0.04 s to the first update against up to two seconds before, and an idle pane
             costs nothing at all because the call blocks server-side. If the collector
             cannot be created it falls back to polling and says so.""",
             ["task_pane"],
             """<p class="aside">It survives a dropped connection by rebuilding the
             collector and going back to waiting, which is the one worker that needs more
             than a single retry: it is open for as long as the pane is on screen.</p>"""),

            ("op-svmotion", "Moving a VM's disks",
             """Storage vMotion, on the pane that already exists for the host move — same
             shape, different column. A host vMotion is chosen on load; this is chosen on
             <em>space</em>, so the row carries the number that actually decides it: what
             the target would be at once this VM lands on it. <code>20% → 25%</code> is a
             different decision from <code>94% → 99%</code>, and neither is visible from
             the two numbers it is computed from.<br><br>
             The candidates are the datastores the VM's <em>host</em> can see. One mounted
             on three hosts of a four-host cluster is not a candidate for a VM on the
             fourth — it is listed and greyed rather than hidden, because "why is NFS-09
             not in this list" is a question and the answer belongs on screen. What has to
             fit is what the disks <em>occupy</em>, not what they were provisioned as: a
             thin 200 GB disk with 8 GB written moves 8 GB.<br><br>
             vCenter is asked about each candidate before the list settles, the same
             pre-flight the host move runs, and the relocate is followed with a real
             progress bar — a storage vMotion is minutes, and vCenter reports genuine
             progress for it.""",
             ["svmotion_pane_shows_what_the_move_would_cost"],
             """<pre class="term">$ zcli-vsphere -e cloud vm move aaaa --datastore NFS-02

  <span class="m">relocate</span> aaaa  <span class="m">NFS-01 → NFS-02</span>
  <span class="g">✓ done in 2m 12s</span>

<span class="m"># and while it runs, from another terminal</span>
$ zcli-vsphere -e cloud task --name relocate

  <span class="b">▶</span> 08-21 18:14:47  relocate    aaaa    2m 12s  CLOUD.ZPOD.IO\\Administrator</pre>
             <p class="aside">The same command moves a VM between hosts:
             <code>vm move --host</code> is a vMotion, <code>--datastore</code> is a
             storage vMotion, and both together is one relocate that does each once.</p>"""),

            ("op-console", "Reaching the guest",
             """<code>vm keys</code> types into the virtual keyboard over
             <code>PutUsbScanCodes</code> — no console session, and your terminal, browser
             and keymap are all out of the path. One invocation is one login, so a whole
             interaction is one command. <code>vm screenshot</code> is the read-back half,
             and <kbd>h</kbd> hands the terminal to <code>ssh</code> and takes it back when
             the session ends.""",
             [],
             """<pre class="term"><span class="m"># log into a tty1 and restart a service you locked yourself out of</span>
$ zcli-vsphere vm keys zbox-01 "root" @enter @wait:1s "$ROOT_PW" @enter
$ zcli-vsphere vm keys zbox-01 "systemctl restart sshd" @enter
$ zcli-vsphere vm screenshot zbox-01 -o /tmp/after.png
$ zcli-vsphere host ssh esxi11.cloud.zpod.io      <span class="m"># execs ssh; your keys, your agent</span></pre>
             <p class="aside">The 40 ms default delay is not decoration: BIOS, GRUB and DCUI
             screens drop input sent at full speed. <code>@wait:2s</code>, <code>@f2</code>,
             <code>@ctrl-alt-del</code> and <code>@0x52</code> are all items in the same
             sequence.</p>
             <p class="aside">For a real console there are two links, and only two:
             <code>vmrc://</code> with a one-shot ticket, which the desktop routes to the
             VMware Remote Console app, and the VM's own page in the vSphere Client. The
             HTML5 console link was offered for a while and never worked — the client
             answers <em>Input is required</em> to it with every parameter present, the
             certificate thumbprint correct, and a browser already holding a vSphere
             session, because that page wants state a link cannot carry. A link that does
             not work is worse than one that is not offered: it looks like the feature.
             Over ssh there is no local browser and no local VMRC, so both keys copy
             instead — Textual writes OSC 52, which reaches the machine your terminal is
             on rather than the one the app is running on.</p>"""),
            ("op-guest-ps", "What the guest is running",
             """A VM you cannot reach over the network still has VMware Tools, and Tools
             can answer from inside. <kbd>t</kbd> on a VM lists its processes — pid, owner,
             when it started, the command line — and <kbd>K</kbd> ends one behind the red
             confirm. On the command line it is <code>vm guest ps</code> and
             <code>vm guest kill</code>; the guest login comes from
             <code>vm guest login</code>, <code>-U</code> with
             <code>ZCLI_VSPHERE_GUEST_PASSWORD</code>, or a prompt, and the TUI asks for it
             once per VM and offers to remember it.""",
             [],
             """<pre class="term">$ zcli-vsphere vm guest ps zbox-35 --filter sshd
  PID  USER  STARTED      NAME  COMMAND
  612  root  09-28 11:02  sshd  sshd: /usr/sbin/sshd -D [listener] 0 of 10-100 startups
  1 of 11 processes

$ zcli-vsphere vm guest kill zbox-35 612
  ⚠ KILL — pid 612 (sshd) in zbox-35
    the process is terminated — it is not asked to exit cleanly
  Kill pid 612? [y/N]:</pre>
             <p class="aside">A protected VM — the vCenter this session runs through, a
             management appliance, anything on the <code>protected</code> list — is listed
             and not acted on: the pane withholds <kbd>K</kbd> and the command is refused
             before it asks for a password.</p>"""),
            ("op-guest-run", "A command, and its answer",
             """Tools starts a program and hands back a pid, nothing more — there is no
             stdout in the API. So <kbd>!</kbd> on a VM, and <code>vm guest run</code>, run
             the line through the guest's shell with its output redirected into a temporary
             file in the guest, wait for the process record to carry an end time, read the
             file back and remove it. What the guest printed is printed here, as it was, and
             <strong>the exit code is the guest's</strong>: the one command in this tool
             whose code is not its own, the way <code>host esxcli</code> is the one whose
             output is not. The pane keeps a history, the exit code at the end of each
             echoed command in the health colours; the command asks first, and
             <code>--detach</code> returns the pid without waiting.""",
             [],
             """<pre class="term">$ zcli-vsphere vm guest run zbox-35 "journalctl -b -p err --no-pager" -y
-- No entries --
$ echo $?
0

$ zcli-vsphere vm guest run zbox-35 "systemctl is-active nginx" -y
inactive
$ echo $?
3</pre>
             <p class="aside">A timeout does not kill the command — it may be the long job
             you meant. The exit is 5, naming the pid and the file the output is still going
             into, and <code>vm guest ps</code> and <code>vm guest kill</code> are the
             hint.</p>"""),
            ("op-guest-files", "The guest's files, from the terminal",
             """<kbd>f</kbd> on a VM browses its filesystem: directories first, <kbd>⏎</kbd>
             into one, <kbd>←</kbd> back up, <kbd>⏎</kbd> on a file to fetch it with a
             progress bar in the pane, <kbd>u</kbd> to send one, <kbd>m</kbd> for a
             directory, <kbd>D</kbd> behind the red confirm to remove one. The command line
             has the same six as <code>vm guest files list|download|upload|mkdir|rm|mv</code>.
             Every write is refused before it is asked, by the same check on both surfaces:
             never a root, never a directory with anything in it — there is no recursive
             delete here, as there is none for a datastore.""",
             [],
             """<pre class="term">$ zcli-vsphere vm guest files list zbox-35 /var/log
  zbox-35:/var/log

  NAME      KIND       SIZE  MODIFIED
  apt/      directory        09-30 06:25
  journal/  directory        09-28 11:02
  auth.log  file      48 KB  10-02 09:41
  syslog    file       2 MB  10-02 09:44
  2 file(s) · 2 folder(s) · 2 MB

$ zcli-vsphere vm guest files download zbox-35 /var/log/syslog ./zbox-35-syslog
   download   ━━━━━━━━━━━━━━━━━━━━━━━━━━━━ 100% syslog  2 MB
   ✓ wrote     ./zbox-35-syslog   2 MB</pre>
             <p class="aside">Transfers go through VMware Tools at a few megabytes a
             second: fine for a script or a log, not for a disk image. The pane says so
             while it is idle, both surfaces ask before moving anything above 64 MB, and a
             running transfer is stopped with <kbd>esc</kbd> in the pane or Ctrl+C on the
             command line — the partial file goes with it.</p>
             <p class="aside">The file browser is the pane this project declined to draw
             for a year, because it looked like a fourth kind of pane. Drawn as a modal
             with a path in its title it is the same shape as every other — see
             <code>zcli_files</code> in the design guide — and the datastore commands get
             the same pane next.</p>"""),

            ("op-datasets", "Configuring a machine you cannot reach",
             """Everything above assumes you can get <em>to</em> the guest — a console, a
             keyboard, an address. <strong>Data sets</strong> are for the case where you
             cannot, which is the ordinary case for anything freshly cloned: an appliance has
             no address yet, and the thing that would give it one is the thing that needs a
             network to arrive.<br><br>
             A data set is a bag of key/value strings stored on the VM's <em>vCenter
             object</em>. VMware Tools inside the guest reads it over the hypervisor
             backdoor with <code>vmtoolsd</code>. No route, no port, no address, no
             credential, no listening service — the data is already inside the machine
             before it has a network at all. Write the address, the gateway and the
             resolvers from here; have a boot script in the appliance read them and
             configure itself.<br><br>
             <strong>The access control is the feature.</strong> Every data set declares who
             may read it from the host side and from the guest side, each <code>NONE</code>,
             <code>READ_ONLY</code> or <code>READ_WRITE</code>. One created with
             <code>guest=NONE</code> takes the write, reads back correctly from vCenter,
             prints a green tick — and the guest is refused every entry in it. That is why
             <strong>GUEST</strong> is a column rather than a detail, and why every reading
             command says so out loud when it is set to <code>NONE</code>.""",
             [],
             """<div class="cmds"><table><tbody>
             <tr><td>vm guest set <span class="df">VM KEY VALUE</span></td><td>Write a key. Creates the data set on first use, readable by the guest.</td></tr>
             <tr><td>vm guest get <span class="df">VM KEY</span></td><td>The value, byte-exact and nothing else, so it substitutes.</td></tr>
             <tr><td>vm guest list <span class="df">VM</span></td><td>The data sets, with the access control that decides who can read them.</td></tr>
             <tr><td>vm guest get-all <span class="df">VM</span></td><td>Every key and value on the VM.</td></tr>
             <tr><td>vm guest delete <span class="df">VM [KEY]</span></td><td>One entry, or the whole data set. Confirms; honours <code>--dry-run</code>.</td></tr>
             </tbody></table></div>
             <pre class="term">$ zcli-vsphere -e cloud vm guest set guestset01 address 10.60.60.57/24 <span class="m">\\</span>
      --dataset com.example.edge --description "edge appliance bootstrap"

   <span class="g">✓</span> <span class="m">dataset   </span>com.example.edge                      <span class="m">created</span>
   <span class="g">✓</span> <span class="m">key       </span>address                               <span class="m">14 bytes</span>
   <span class="g">✓</span> <span class="m">guest     </span>READ_ONLY                             <span class="m">the guest can read this</span>

<span class="m"># and inside the guest, over no network of any kind</span>
root@edge01:~# vmtoolsd --cmd &#x27;datasets-get-entry {"dataset":"com.example.edge","keys":["address"]}&#x27;
{ "result": true, "entries": [
{ "address" : "10.60.60.57/24" }]  }</pre>
             <p class="aside">The second half is the proof, and it was captured that way —
             typed into the console with <code>vm keys</code>, which drives the virtual
             keyboard and needs no network either, and read back with
             <code>vm screenshot</code>. A multi-line value and one carrying
             <code>a="b"; c$d, e|f &amp; g&#x27;h #10 (x)</code> both arrived byte-exact. Use
             <code>--from-file</code> (or <code>-</code> for stdin) for anything with
             newlines in it, and quote the rest.</p>
             <p class="aside"><strong>Two preconditions, and the second one catches people
             out.</strong> vCenter and ESXi must be 8.0 U2 or newer — <em>and the VM must be
             on virtual hardware version 20 or newer</em>. Anything cloned from an older
             template is not, and vCenter answers <code>The operation is not supported.</code>
             naming neither cause. Both VMs behind the picture above deployed at
             <code>vmx-14</code> and had to be upgraded before the API would answer at all,
             so this tool&#x27;s error says which of the two it is — and a vCenter without the
             feature is a third, different sentence again.</p>
             <p class="aside"><code>NONE</code> protects the contents and not the existence:
             a guest denied access can still list a data set&#x27;s <em>name and
             description</em>. Measured from inside a guest rather than assumed — so a
             description is a label, not somewhere to put a secret.</p>
             <p class="aside">This is the one API in the tool with no SOAP surface at all.
             There is no <code>DataSetsManager</code> in pyVmomi, in any build, so it goes
             over the vSphere Automation REST API through the client that already exists for
             tags. The paths and field names were read from the vCenter&#x27;s own metamodel
             rather than from documentation, and confirmed by calling them.</p>"""),

            ("op-datasets-bulk", "A firewall you cannot reach",
             """Configuring a machine you cannot reach is never <em>one</em> key. It is a
             VLAN id, two interface names, a management subnet and the packet filter — and
             they are only useful together, because an appliance holding an address with no
             gateway is worse off than one holding nothing: the first looks configured.
             <strong><code>vm guest set-all</code></strong> is that unit. One command, one
             bundle, one report saying what became of every key in it.<br><br>
             The example below is the case at its sharpest. The rule being delivered is the
             one that <em>opens management ssh</em> — so there is no path to the box until
             it has been applied, and no way to apply it except this one.<br><br>
             Three sources, applied in this order — <code>--from-json</code>, then
             <code>--from-env-file</code>, then <code>--set</code> — so the last wins and a
             bundle can be overridden on the command line without a second file. Values are
             strings and are never coerced: <code>{"vlan_id": 4093}</code> is refused by
             name, because writing <code>"4093"</code> on somebody's behalf would make the
             guest's comparison a coincidence rather than a contract.<br><br>
             <strong>This feature has no TUI pane, by decision.</strong> It exists to be
             driven by something that is not a person — a pipeline, a boot script, a
             Terraform output — and a form to fill in is the wrong shape for that.""",
             [],
             """<div class="cmds"><table><tbody>
             <tr><td>vm guest set-all <span class="df">VM --set k=v</span></td><td>Repeatable. One entry per flag, written in the order given.</td></tr>
             <tr><td>vm guest set-all <span class="df">VM --from-json f.json</span></td><td>A flat <code>{"key": "value"}</code> object. <code>-</code> reads stdin.</td></tr>
             <tr><td>vm guest set-all <span class="df">VM --from-env-file f.env</span></td><td><code>KEY=value</code> lines, comments skipped. One line, one value.</td></tr>
             <tr><td>vm guest set <span class="df">VM KEY --from-file f</span></td><td>Update one key. A file is how a multi-line value arrives whole.</td></tr>
             <tr><td>vm guest get-all <span class="df">VM -d SET</span></td><td>Read the bundle back. Nothing is ever truncated.</td></tr>
             <tr><td>vm guest delete <span class="df">VM [KEY] -d SET</span></td><td>One entry, or the whole data set. Confirms; honours <code>--dry-run</code>.</td></tr>
             </tbody></table></div>

             <p class="aside"><strong>Create.</strong> The whole filter arrives in one
             command, before the appliance has ever had a route.</p>
             <pre class="term">$ zcli-vsphere -e cloud vm guest set-all guestset02 --from-json fw.json <span class="m">\\</span>
      --dataset com.zpod.fw --description "edge firewall bootstrap"

   <span class="g">✓</span> <span class="m">dataset   </span>com.zpod.fw                           <span class="m">created</span>

  <span class="m">KEY              SIZE  RESULT</span>
  vlan_id           4 B  <span class="g">✓</span> written
  wan_if            4 B  <span class="g">✓</span> written
  lan_if            4 B  <span class="g">✓</span> written
  mgmt_cidr        13 B  <span class="g">✓</span> written
  nft_rules       230 B  <span class="g">✓</span> written

   <span class="g">✓</span> <span class="m">guest     </span>READ_ONLY                             <span class="m">the guest can read these</span>

<span class="m">  5 entries · 255 B</span></pre>

             <p class="aside"><strong>Read, from inside, with no network of any kind.</strong>
             Typed into the console with <code>vm keys</code> and read back with
             <code>vm screenshot</code>, which is the only honest way to show it: neither
             half of this involves an address.</p>
             <pre class="term">root@edge:~# vmtoolsd --cmd &#x27;datasets-get-entry {"dataset":"com.zpod.fw","keys":["vlan_id","wan_if","lan_if","mgmt_cidr"]}&#x27;
{ "result": true, "entries": [
{ "vlan_id" : "4093" },
{ "wan_if" : "eth0" },
{ "lan_if" : "eth1" },
{ "mgmt_cidr" : "10.60.60.0/24" }]  }

root@edge:~# vmtoolsd --cmd &#x27;…"keys":["nft_rules"]}&#x27; | sed &#x27;s/\\\\n/\\n/g&#x27;
table inet filter {
  chain input {
    type filter hook input priority 0; policy drop;
    ct state established,related accept
    iifname "lo" accept
    ip saddr 10.60.60.0/24 tcp dport 22 accept comment "management ssh"
  }
}</pre>

             <p class="aside"><strong>Update — the first question anybody automating this
             asks.</strong> Move management to another subnet from the command line, then
             read it again inside. No restart, no reboot, no Tools reload: the guest sees
             the new value on its next call.</p>
             <pre class="term">$ zcli-vsphere vm guest set-all guestset02 -d com.zpod.fw --set mgmt_cidr=10.60.71.0/24
$ zcli-vsphere vm guest set guestset02 nft_rules --from-file rule2.nft -d com.zpod.fw

   <span class="g">✓</span> <span class="m">key       </span>nft_rules                             <span class="m">230 bytes</span>

<span class="m"># and immediately, inside the guest</span>
root@edge:~# vmtoolsd --cmd &#x27;…"keys":["mgmt_cidr"]}&#x27;
{ "result": true, "entries": [
{ "mgmt_cidr" : "10.60.71.0/24" }]  }
    ip saddr <span class="g">10.60.71.0/24</span> tcp dport 22 accept comment "management ssh"</pre>

             <p class="aside"><strong>Delete.</strong> Both forms confirm and list what is
             about to go, because something inside a guest may be reading it at boot and
             there is no undo.</p>
             <pre class="term">$ zcli-vsphere vm guest delete guestset02 vlan_id -d com.zpod.fw -y

   <span class="g">✓</span> <span class="m">deleted   </span>com.zpod.fw/vlan_id</pre>

             <p class="aside"><strong>The CI shape.</strong> Whatever computed the addresses
             already holds them as an object, so it pipes them in rather than building a
             command line — and a partial write exits non-zero, so the pipeline stops rather
             than booting an appliance against half a configuration.</p>
             <pre class="term">$ terraform output -json net | zcli-vsphere vm guest set-all edge07 --from-json -
$ zcli-vsphere vm guest set-all edge07 --from-json base.json --set hostname=edge07
$ zcli-vsphere --json vm guest set-all edge07 --from-json base.json
{
  "vm": "edge07", "moref": "vm-3012", "dataset": "com.zpod.fw",
  "dataset_state": "created", "guest_readable": true, "written": 6,
  "results": [
    { "key": "address", "written": true, "bytes": 14, "lines": 1, "error": null },
    …
  ]
}</pre>
             <p class="aside">The run stops at the first refusal and every key after it is
             reported <em>not attempted</em>, by name — <code>4 of 6</code> does not say
             which four.</p>

             <p class="aside"><strong>What it costs.</strong> There is no batch call: the
             metamodel offers <code>entries.set(vm, data_set, key, value)</code> and nothing
             wider, so a bundle of <em>n</em> keys is <em>n</em> round trips. Measured
             against a lab vCenter that is about <strong>13 keys a second</strong> — 50 keys
             in ~3 s, 200 in ~16 s. The spinner counts and names the key it is on, because
             sixteen seconds of a line that does not move cannot be told from a hang.</p>

             <p class="aside"><strong>The ceilings, bisected rather than read.</strong> A key
             is <strong>4096 bytes</strong>, a value is <strong>1 MB exactly</strong>
             (1 048 576 accepted, 1 048 577 refused), a description is <strong>4096
             bytes</strong> — each accepted at the number and refused one byte over, against
             8.0.3 build 25413364. One of the three was wrong in this tool: the description
             had been 1024, from the metamodel's own field documentation, so it was refusing
             descriptions vCenter accepts — a limit invented on the operator's behalf, which
             is the same class of fault as one silently exceeded.</p>
             <p class="aside">Checking them here rather than sending them is not
             belt-and-braces. vCenter's answer to any of the three is the same sentence —
             <code>Data set operation on Virtual Machine &#x27;vm-3012:2c8f…&#x27; failed due to
             invalid argument.</code> — naming neither the field, nor the ceiling, nor the
             size that was sent. On a command holding three strings that is a guess.</p>
             <p class="aside"><strong>Nothing caps the total.</strong> Forty 1 MB entries
             went into one data set without a refusal — 40 MB on one VM's vCenter object,
             <code>used</code> climbing linearly the whole way. The per-entry ceilings are
             the only limits this API enforces; how much configuration belongs on a VM
             object is a judgement it will not make for you.</p>
             <p class="aside"><strong>And the guest gets it whole.</strong> This was the
             failure worth ruling out: a value that writes fine from vCenter and truncates
             on the way through the backdoor would corrupt a config blob inside a machine
             nobody can reach, silently. It does not. 64 KB, 256 KB and 1 MB values were
             each written from the command line and read back with <code>vmtoolsd</code>
             inside the guest, and the <strong>md5 computed in the guest matched the one
             computed locally</strong> every time — the 1 MB value arriving in 63 ms,
             byte-exact, end marker intact.</p>"""),

            ("op-datasets-guest", "The guest writing back",
             """The channel runs both ways, and the other direction is the one nobody
             tries. A data set created with <code>--guest-access READ_WRITE</code> can be
             written <em>by the guest</em>, with
             <code>vmtoolsd --cmd &#x27;datasets-set-entry …&#x27;</code> — so an appliance can
             report the address it chose, a build can say it finished, and a machine with no
             route to anything can still tell vCenter what happened to it.<br><br>
             It works, and this page is the measurement. Everything below was run against a
             lab: the guest wrote, the command line read, and the numbers are what came
             back.""",
             [],
             """<p class="aside"><strong>The command, and its shape.</strong>
             <code>datasets-set-entry</code> is the sibling of
             <code>datasets-get-entry</code> — the other four spellings anybody would guess
             (<code>update-</code>, <code>put-</code>, <code>add-</code>,
             <code>write-entry</code>) are all <em>Unknown command</em>. Its payload is an
             <em>array of objects</em>, which the get form's <code>"keys"</code> list does
             not prepare you for, and getting it wrong returns
             <code>invalid-argument</code> with no hint as to why.</p>
             <pre class="term"><span class="m"># set up from the host: the guest may write only if you say so</span>
$ zcli-vsphere vm guest set guestset01 magic_token 0 -d com.zpod.beacon <span class="m">\\</span>
      --guest-access READ_WRITE

<span class="m"># and then, inside the guest, over no network</span>
root@zbox:~# vmtoolsd --cmd &#x27;datasets-set-entry {"dataset":"com.zpod.beacon","entries":[{"key":"magic_token","value":"41"}]}&#x27;
{ "result": true}</pre>

             <p class="aside"><strong>Watching it change.</strong> A loop in the guest
             writes a fresh number every ten seconds; the command line reads it from vCenter.
             <code>age</code> is the gap between the guest's own clock at the moment it wrote
             and the host's when it read.</p>
             <pre class="term"><span class="m"># in the guest</span>
root@zbox:~# ( while true; do B; sleep 10; done ) &amp;
[1] 30569

<span class="m"># on the command line, once every four seconds</span>
21:16:54  magic_token= 49  written_at=1787512608  age=6s
21:16:58  magic_token= <span class="g">13</span>  written_at=1787512618  age=<span class="g">0s</span>
21:17:02  magic_token= 13  written_at=1787512618  age=4s
21:17:06  magic_token= 13  written_at=1787512618  age=8s
21:17:10  magic_token= <span class="g">96</span>  written_at=1787512628  age=2s
21:17:18  magic_token= <span class="g">86</span>  written_at=1787512638  age=<span class="g">0s</span>
21:17:30  magic_token= <span class="g">15</span>  written_at=1787512648  age=2s
21:17:42  magic_token= <span class="g">31</span>  written_at=1787512658  age=4s</pre>

             <p class="aside"><strong>How fast, and is anything cached?</strong> Polled hard
             from the host — every 200 ms, each read a real round trip of about 60 ms — a
             guest write shows up <strong>within the poll resolution</strong>. The lag
             column below is measured against the guest's own timestamp, which is truncated
             to whole seconds, so it is an upper bound: the true figure is smaller.
             <strong>Nothing is cached.</strong> Four reads 60 ms apart returned the same
             value while the guest was between writes, and the next distinct value appeared
             the moment it existed.</p>
             <pre class="term">  host clock      magic_token  written_at   lag
  21:18:28.853           19   1787512708   +0.85s
  21:18:38.900           66   1787512718   +0.90s

  two reads back to back, for staleness:
    read 1  21:18:47.143  66  (61 ms)
    read 2  21:18:47.204  66  (60 ms)
    read 3  21:18:47.264  66  (63 ms)
    read 4  21:18:47.328  66  (60 ms)</pre>

             <p class="aside"><strong>What the guest may not do.</strong> Three refusals,
             each clear and each immediate — this direction has none of the silence that
             makes <code>guest=NONE</code> such a trap:</p>
             <pre class="term"><span class="m"># guest=READ_ONLY — the ordinary default</span>
{ "result": false, "error-id": "access-denied", "error-message": "datasets-set-entry: Access denied…" }

<span class="m"># guest=NONE</span>
{ "result": false, "error-id": "access-denied", … }

<span class="m"># a data set the host never created</span>
{ "result": false, "error-id": "dataset-not-found", … }</pre>
             <p class="aside">So <strong>the guest cannot create a data set</strong> — only
             write into one the host has already made. That is the right way round: the
             container and its access control stay the operator's, and a compromised guest
             cannot invent a namespace on the VM object.</p>

             <p class="aside"><strong>Two things to design around.</strong> First,
             <strong>a guest-written value carries no provenance</strong>. vCenter records
             the name, description, access, byte total and keys — and nothing about who
             wrote what, or when. A value from the guest is indistinguishable from one the
             command line wrote, so if that distinction matters, put it in a separate data
             set or encode it in the value.</p>
             <p class="aside">Second, <strong>reading several keys is several round
             trips</strong>, so a bundle read while the guest is writing can be torn — this
             was caught happening: <code>written_at</code> had moved on while
             <code>magic_token</code> still read the previous value. If you need a
             consistent snapshot, write one key holding the whole document, or write a
             generation counter last and re-read when it changes.</p>

             <p class="aside"><strong>The guest's ceiling is far lower than the host's, and
             it is not a value limit.</strong> Bisected: <strong>65 404 bytes</strong>
             accepted, one more refused — and that number is 64 KiB minus the JSON envelope,
             so it moves with the length of your data set name and key. Over it, Tools fails
             on the channel rather than on the data — <code>VSockOut: Unable to receive the
             result of the RPCI command</code> — and, checked afterwards from vCenter,
             <strong>writes nothing at all</strong>: no partial entry, no truncated value.
             The host side takes 1 MB in the same field.</p>"""),
        ],
    ),

    (
        "deploy", "Templates and deployment", "A catalogue of OVAs, pushed into whichever vCenter you are pointed at",
        """<p>Add an OVA by URL and its descriptor is read immediately — a ranged GET of
        about 2 MB, not the whole archive — so its OVF properties can be pre-answered on one
        sheet and reused on every vCenter you sync it to.</p>""",
        [
            ("deploy-catalog", "The catalogue",
             """Your defaults against the OVA's own, side by side. The properties are read
             from the descriptor with the standard library — no SDK — and a property with no
             default is <em>ask at deploy</em> until the catalogue answers it.<br><br>
             Two versions of the same appliance is the ordinary case, and the
             <strong>DEFAULTS</strong> column is why this screen exists:
             <code>6/8</code> against <code>0/8</code> says which of the two you can deploy
             without being asked eight questions. <strong>ON ENV</strong> is the other half —
             whether that template exists on the vCenter you are currently pointed at, asked
             live, so switching environment changes the column and nothing else.""",
             ["template_catalog_pair", "template_manager_empty"],
             """<div class="cmds"><table><tbody>
             <tr><td>template add <span class="df">NAME --url URL</span></td><td>Catalogue it and read the descriptor.</td></tr>
             <tr><td>template set <span class="df">NAME k=v</span></td><td>Your default for an OVF property. Short keys accepted when unambiguous.</td></tr>
             <tr><td>template inspect <span class="df">URL</span></td><td>Properties, networks, disks and deployment options, without cataloguing it.</td></tr>
             <tr><td>template status</td><td>Which templates exist on this vCenter, and which have drifted.</td></tr>
             </tbody></table></div>"""),

            ("deploy-add", "Cataloguing an OVA, start to finish",
             """<kbd>a</kbd>. A <strong>name</strong> — which is both the key the catalogue
             stores it under and the name it will take on every vCenter, so it is fixed once
             set — and a <strong>URL</strong>, which can be <code>https://</code> or
             <code>file://</code>.<br><br>
             Saving reads the descriptor immediately: a ranged GET of roughly 2 MB off the
             front of the archive, not the gigabyte behind it. That is where the property
             list, the networks, the disk sizes and the deployment options come from, and it
             is why the next screen can show you the OVA's own defaults rather than an empty
             form. Then it goes straight to the property sheet, because cataloguing an
             appliance and answering its questions are one job.""",
             ["template_add_form", "template_property_sheet"],
             """<div class="cmds"><table><tbody>
             <tr><td>a</td><td>Add — name, URL, description.</td></tr>
             <tr><td>p</td><td>The property sheet. Empty means <em>ask at deploy</em>; the OVA's own default is the placeholder.</td></tr>
             <tr><td>e · d</td><td>Edit the URL · forget the entry.</td></tr>
             <tr><td>u</td><td>Re-read the descriptor, after the OVA behind the URL was rebuilt.</td></tr>
             </tbody></table></div>
             <p class="aside">Secrets are masked on both screens, not just on the sheet: the
             one page you open to type a root password is the one page that must not print
             it back at you.</p>"""),

            ("deploy-sync", "Pushing it to a vCenter",
             """<kbd>Space</kbd> selects, <kbd>s</kbd> syncs. Planning happens first and
             resolves everything — folder, datastore, network, transfer method — then the
             confirmation states what is about to happen, because the next thing that occurs
             is a gigabyte crossing a network. <code>sync</code> only ever creates;
             replacing a template that already exists needs <kbd>F</kbd>, so a mistyped key
             costs nothing rather than a destroyed template.<br><br>
             The transfer then draws on the row it belongs to, not in a status line —
             several can run at once, and a single line can only ever describe one of them.
             It runs on an app-level worker, so leaving the screen, or the manager
             altogether, does not cancel it: a cancelled import mid-lease is a half-created
             VM and a stranded <code>HttpNfcLease</code>.""",
             ["sync_confirm", "sync_in_progress"],
             """<div class="cmds"><table><tbody>
             <tr><td>space · ^A</td><td>Select one · select all.</td></tr>
             <tr><td>s · F</td><td>Sync to the connected environment · force-sync, replacing what is there.</td></tr>
             <tr><td>template sync <span class="df">NAME... -e ENV</span></td><td>The same thing, scriptable. <code>--dry-run</code> prints the resolved plan and stops.</td></tr>
             </tbody></table></div>
             <p class="aside">A stalled source falls back from streaming to a cached download
             rather than failing, and the method it ended up using is on the row.</p>"""),

            ("deploy-placement", "Placement, as a question rather than a refusal",
             """Where a plan needs a decision the tool asks for it. Compute is chosen from a
             tree — cluster, host, resource pool or vApp — and datastore and network are then
             filtered by what that target can actually reach. On the provider vCenter this was
             built against, each host reaches nine of the twelve datastores in its own
             cluster — offering all twelve is offering failure.""",
             ["compute_picker", "sync_placement_question"],
             """<p class="aside">Uplink portgroups are never offered — placing a VM on one
             fails, and they are recognised by <code>config.uplink</code> rather than by
             name, since one real switch's uplink group is called
             <code>dvUplink_dc4438</code>.</p>"""),

            ("deploy-wizard", "Deploying",
             """Placement, networks and the OVF properties on one page, with the catalogue's
             answers already filled in. <code>--dry-run</code> on either surface prints the
             fully resolved plan — every property, and where each value came from — and
             stops.""",
             ["deploy_wizard"],
             """<div class="cmds"><table><tbody>
             <tr><td>template sync <span class="df">NAME... -e ENV</span></td><td>Import over an <code>HttpNfcLease</code>, set properties, mark as template.</td></tr>
             <tr><td>vm deploy <span class="df">--template T --name N</span></td><td><code>--count 3 --name-pattern 'web{n:02}'</code> for a batch.</td></tr>
             <tr><td>vm deploy <span class="df">--power-on --wait-for-ip</span></td><td>Reports the address once Tools comes up.</td></tr>
             </tbody></table></div>
             <p class="aside">Transfers run in the background with a bar on their own row —
             several at once, and leaving the screen does not cancel them. A stalled source
             falls back from streaming to a cached download rather than failing.</p>"""),
        ],
    ),

    (
        "lifecycle", "Staying current", "Newer builds — on each thing's own release line",
        """<p>Purely informational. There is no <code>--apply</code> and there will not be
        one: this tool does not upgrade a vCenter or remediate a host, and a screen that
        offered to would be lying about what it can do.</p>""",
        [
            ("lifecycle-rule", "What it refuses to say",
             """A 7.0 host does not want to hear that ESXi 9.0 exists — that is a migration
             project, not an update — and a 9.0 vCenter does not want to hear about 9.1. So a
             build is only ever compared with builds carrying the same
             <code>minorRelease</code>: the release line the running version is already
             on.<br><br>
             Build numbers alone cannot decide this, and the trap is easy to fall into.
             vCenter 8.0 U3j is build <code>25413364</code>; 9.0.2 is <code>25148086</code>.
             Order by build and a 9.0 vCenter gets offered an 8.0 <em>downgrade</em>, labelled
             as an update. Matching the line exactly also keeps the ARM builds — which carry
             lines of their own, <code>8.0ARM</code> — out of an x86 answer, without the code
             needing to know that ARM exists.""",
             ["vcenter_detail", "host_detail_update_block"],
             """<p class="aside">It lives on the two pages it is about rather than in a view
             of its own — which is also why the explorer now roots on the vCenter. A
             datacenter is a thing <em>inside</em> a vCenter, and a tree starting there left
             the vCenter with nowhere to be selected and nowhere to have a page.</p>"""),

            ("lifecycle-arrow", "The arrow, where you already look",
             """The <span class="up">↑</span> sits in the <code>VER</code> column of the host
             list and on the host's own page, so it is answered without going anywhere.
             It is display text only — <code>--json</code> still carries the bare version,
             because a script branching on an ESXi version must not have to know what an
             arrow means.""",
             ["host_list_marks_what_is_behind"],
             """<div class="cmds"><table><tbody>
             <tr><td>Enter</td><td>On the tree's root, the vCenter's own page; on a host, that host's.</td></tr>
             <tr><td>U</td><td>Fetch the release data. The only thing on either page that goes to the network.</td></tr>
             <tr><td>updates <span class="df">--behind</span></td><td>Same answer on the CLI. <code>--refresh</code> fetches first, <code>--json</code> for a script.</td></tr>
             </tbody></table></div>"""),

            ("lifecycle-data", "Where the numbers come from",
             """The two release feeds from <a href="https://www.virten.net">virten.net</a>,
             which are the only machine-readable list of VMware build numbers there is —
             maintained as a community effort, for free, by Florian
             (<a href="https://x.com/virten">@virten</a>), and the reason this feature can
             exist at all. They are read from a file beside the
             config — <strong>nothing is fetched behind your back</strong>, the same rule the
             cross-environment index follows — and the age of what is on disk is printed
             beside what it claims.<br><br>
             The state worth being careful about is the third one. <em>No newer build</em>
             and <em>we have never fetched the feed</em> are not the same claim, and a column
             that drew nothing for both would silently report an unpatched estate as current.
             So it says <em>no release data</em>, on every row, until you fetch some.""",
             ["detail_says_when_no_release_data_was_fetched"],
             """<pre class="term">$ zcli-vsphere -e cloud env version --refresh
  vcsa.cloud.zpod.io    vCenter  8.0 Update 3j<span class="b">(25413364)</span>   <span class="g">✓ Up to date</span>
  esxi11.cloud.zpod.io  ESXi     8.0 Update 3c<span class="b">(24414501)</span>   <span class="g">↑ 8.0 Update 3j</span><span class="b">(25429389)</span>   <span class="r">13 behind</span>
  esxi12.cloud.zpod.io  ESXi     8.0 Update 3j<span class="b">(25429389)</span>   <span class="g">✓ Up to date</span>
  esxi13.cloud.zpod.io  ESXi     7.0 Update 3s<span class="b">(23794027)</span>   <span class="g">↑ 7.0 Update 3w</span><span class="b">(24784741)</span>    <span class="y">5 behind</span>

  <span class="y">2 behind</span>   <span class="m">·   release data 2m ago   ·   virten.net</span></pre>
             <p class="aside">Each end of the comparison is one value — the release name you
             say out loud and the build number you match against what vCenter reports — and
             how far behind is coloured by how far: amber at one or two, orange in the
             middle, a red darker than "failed" for a host thirteen releases back. A
             gradient rather than three buckets, because five and six are not different
             things.</p>
             <p class="aside">Both feeds are cached per file rather than per process, so a
             refresh from another terminal is picked up without restarting the TUI.</p>"""),
        ],
    ),

    (
        "appearance", "Making it yours", "Icons, bar widths, and what the app hides",
        """<p><kbd>F10</kbd>, in three sections — appearance, explorer, data. Each setting
        is stored the moment you change it and explained in the pane rather than in a
        manual, and <kbd>↑↓</kbd> walks them past the headings, so there is one way to move
        around in there however many there come to be.</p>""",
        [
            ("look-icons", "Icons, or three letters and a colour",
             """Object types are drawn with Nerd Font glyphs from the Font Awesome block —
             the one range that has survived every Nerd Font release, including the v2→v3
             renumbering that moved most Material Design icons. Turning them off gives
             coloured three-letter tags instead. Both forms are exactly four cells wide, so
             nothing reflows when you change your mind.""",
             ["settings_screen", "explorer_without_icons"],
             """<p class="aside">Type is never conveyed by colour alone, which is why the
             fallback is a tag rather than a coloured dot.</p>
             <p class="aside">The command line draws the same markers wherever it names a
             type — <code>ls</code>, <code>find</code>, <code>related</code>, the index
             tree and every listing — and <code>--no-icons</code> turns them into the three
             letters for a terminal whose font has none: an ssh session onto a stock box, a
             CI log, a terminal that draws boxes where the glyphs should be. It is a flag
             rather than a setting because it is about the terminal you are on today, and
             separate from <code>--no-color</code>, which is a different question. Neither
             form ever reaches <code>--json</code>.</p>"""),

            ("look-tree", "What the explorer opens by default",
             """One toggle per container type. The defaults leave <strong>resource pools and
             vApps</strong> closed and everything else open: a pool and a vApp are units you
             open when you mean to, and the cluster above them already lists every VM they
             hold — while a tree that hides the machines behind two more keystrokes is a
             tree you have to work to read. Anyone who organises by pool rather than by
             cluster wants the opposite, which is why it is a setting and not a rule.<br><br>
             The list of types is built from the same hierarchy table the tree walks, so a
             type that gains children cannot leave this pane behind.""",
             [],
             """<p class="aside">The vCenter itself is never offered: it is the root, and a
             root that starts closed is a tree that starts empty.</p>"""),

            ("look-bars", "Bars, and how wide they should be",
             """Usage bars size themselves to the pane they are drawn in, which is what makes
             one layout work on both an 80×24 serial console and a 240-column ultrawide.
             Anyone who wants the picture identical between terminals — comparing two side
             by side, pasting into a ticket — turns auto-size off and pins a width. The
             clamp lives on the settings model, so a hand-edited config file cannot draw a
             900-cell bar.""",
             [],
             ""),

            ("look-help", "The keys, from inside",
             """<kbd>?</kbd> is the overlay, grouped by task rather than alphabetically, and
             a test holds every key it names to a real binding — it had drifted before, and
             confidently wrong documentation is worse than none.""",
             ["help_overlay"],
             ""),
        ],
    ),

    (
        "automate", "Automating", "Everything the TUI does, scriptable",
        """<p>Every action in the TUI maps to a command, and a test fails the build if one
        appears without. The reverse is not a rule — the CLI goes deeper in places, because
        an operation that wants a form and a confirm is a different thing from a flag on a
        command you already run in a loop.</p>""",
        [
            ("auto-shape", "Shaping what comes back",
             """Three controls, and the same three wherever they appear. <code>--filter</code>
             matches a substring against the fields that type is searchable by — a VM's name,
             address, guest hostname and MAC, never its inventory path. <code>--show</code>
             adds an optional column and says what it costs. <code>--sort</code> and
             <code>--limit</code> do what they say. Every one of them takes
             <code>?</code> to list what it offers, and refuses what it does not know rather
             than quietly dropping the column — a table that succeeded with a column missing
             is read as an answer.""",
             [],
             """<pre class="term">$ zcli-vsphere -e cloud vm list --sort name --limit 4
  <span class="m">NAME     PWR    GUEST                  CPU      MEM  IP ADDRESS       TOOLS</span>
  aaaa     <span class="g">● on</span>   Debian GNU/Linux 10…     2     4 GB  10.60.60.54      running
  azerty   <span class="g">● on</span>   Debian GNU/Linux 10…     2     4 GB  10.10.10.42      running
  nsx      <span class="g">● on</span>   Ubuntu Linux (64)        6    24 GB  10.60.60.20      running
  ploooup  <span class="g">● on</span>   Debian GNU/Linux 10…     2     4 GB  192.168.42.42    running

$ zcli-vsphere -e cloud vm list --filter zbox
  <span class="m">…</span>
  <span class="m">5 of 14 virtual machines · filter: zbox</span>
  <span class="m"># matched on the guest hostname, which is `zbox` on all five — the path is
  # never searched, because a folder name is not the object you are looking for</span>

$ zcli-vsphere -e cloud vm list --fields ?
  <span class="y">tags</span>  <span class="m">vSphere tag labels attached to each object · one extra REST call</span></pre>"""),

            ("auto-fields", "A table you shape, from the search",
             """<code>find --type</code> turns the grouped listing into a table:
             <code>--fields</code> chooses the columns, <code>--sort</code> orders them, and
             a leading <code>-</code> reverses — which is the only way to ask for the
             busiest of something. <code>--fields ?</code> lists what that type offers,
             which is more than its list columns: any property the collector fetched can be
             a column.""",
             [],
             """<pre class="term">$ zcli-vsphere -e cloud find esxi --type h --fields "name,ver,cpu,mem" --sort -cpu

  <span class="m">NAME                  VER      CPU              MEM</span>
  esxi12.cloud.zpod.io  8.0.3 <span class="y">↑</span>  ███░░░░░░░  32%  █████░░░░░  56%
  esxi11.cloud.zpod.io  8.0.3 <span class="y">↑</span>  █░░░░░░░░░   8%  ███████░░░  76%
  esxi13.cloud.zpod.io  8.0.3 <span class="y">↑</span>  █░░░░░░░░░   8%  █████░░░░░  52%

  <span class="m">3 objects</span>

$ zcli-vsphere -e cloud find vcsa --type vm --fields name,nope
  <span class="r">✗ usage</span>  unknown field: nope
           <span class="m">available: ENV, NAME, PATH, MOREF, PWR, GUEST, CPU, MEM, IP ADDRESS, TOOLS,
           runtime.powerState, config.template, config.uuid, … 22 more</span></pre>"""),

            ("auto-envs", "Several vCenters in one answer",
             """<code>-e a,b</code> names a subset and <code>--all-envs</code> takes every
             registered one; both work before or after the command, and every reading
             command takes them — the listings, <code>find</code>, <code>updates</code>,
             <code>events</code> and <code>tasks</code>, <code>alarm list</code>,
             <code>tag list</code>, <code>template list</code>, <code>vm snapshot</code>,
             <code>index refresh</code>, <code>env test</code> and
             <code>doctor --connect</code>. A test enumerates the command tree and runs
             each one against two vCenters to make sure: seven of them accepted the flag
             and answered about one vCenter, which is worse than refusing it, because it
             looks like an answer. Rows carry the environment they came from,
             because three VMs called <code>vcsa</code> on three unlabelled lines is a
             riddle. A vCenter that will not answer is a warning beside the table, on
             stderr, never instead of it.""",
             [],
             """<pre class="term">$ zcli-vsphere -e "cloud,vcf910400" updates

  <span class="y">cloud</span>      vcsa.cloud.zpod.io        vCenter  8.0 Update 3j<span class="b">(25413364)</span>   <span class="g">✓ Up to date</span>
  <span class="y">cloud</span>      esxi11.cloud.zpod.io      ESXi     8.0 Update 3c<span class="b">(24414501)</span>   <span class="g">↑ 8.0 Update 3j</span><span class="b">(25429389)</span>   <span class="r">13 behind</span>
  <span class="y">vcf910400</span>  vcsa.vcf910400.zpod.io    vCenter  9.1.0<span class="b">(25573614)</span>           <span class="g">✓ Up to date</span>
  <span class="y">vcf910400</span>  esxi11.vcf910400.zpod.io  ESXi     9.1.0<span class="b">(25370933)</span>           <span class="g">✓ Up to date</span>

$ zcli-vsphere --all-envs find vcsa

  <span class="y">cloud</span>      vm   vcsa                    <span class="g">●</span> /Datacenter/vm/Discovered virtual machine/vcsa
  <span class="y">timetest</span>   vm   vcsa                    <span class="g">●</span> /Datacenter/vm/Discovered virtual machine/vcsa
  <span class="y">vcf910400</span>  vm   vcsa                    <span class="g">●</span> /mgmt-domain-dc01/vm/Discovered virtual machine/vcsa
  <span class="m">! vcf910400 unreachable — searched its index instead</span></pre>"""),

            ("auto-across", "Two vCenters, one question",
             """The shape most of these take in practice: name the environments once and
             ask the estate rather than a box. Every reading command takes the list —
             <code>-e "cloud, timetest"</code> with or without the space, or
             <code>--all-envs</code> for all of them — and every row says where it came
             from. A search matches what that type is searchable by, so the same command
             answers for a name, an address or a MAC without being told which you typed.""",
             [],
             """<pre class="term">$ zcli-vsphere -e "cloud, timetest" updates

  <span class="y">cloud</span>     vcsa.cloud.zpod.io        vCenter  8.0 Update 3j<span class="b">(25413364)</span>   <span class="g">✓ Up to date</span>
  <span class="y">cloud</span>     esxi11.cloud.zpod.io      ESXi     8.0 Update 3c<span class="b">(24414501)</span>   <span class="g">↑ 8.0 Update 3j</span><span class="b">(25429389)</span>   <span class="r">13 behind</span>
  <span class="y">cloud</span>     esxi12.cloud.zpod.io      ESXi     8.0 Update 3c<span class="b">(24414501)</span>   <span class="g">↑ 8.0 Update 3j</span><span class="b">(25429389)</span>   <span class="r">13 behind</span>
  <span class="y">timetest</span>  vcsa.timetest.zpod.io     vCenter  8.0 Update 3i<span class="b">(25197330)</span>   <span class="g">↑ 8.0 Update 3j</span><span class="b">(25413364)</span>    <span class="y">1 behind</span>
  <span class="y">timetest</span>  esxi11.timetest.zpod.io   ESXi     8.0 Update 3c<span class="b">(24414501)</span>   <span class="g">↑ 8.0 Update 3j</span><span class="b">(25429389)</span>   <span class="r">13 behind</span>

  <span class="y">6 behind</span>   <span class="m">·   release data 36m ago   ·   virten.net</span>

<span class="m"># the VM, wherever it lives</span>
$ zcli-vsphere -e "cloud, timetest" vm list --filter zbox

  <span class="m">ENV    NAME       PWR    GUEST                  CPU      MEM  IP ADDRESS       TOOLS</span>
  <span class="y">cloud</span>  aaaa       <span class="g">● on</span>   Debian GNU/Linux 10…     2     4 GB  10.60.60.54      running
  <span class="y">cloud</span>  azerty     <span class="g">● on</span>   Debian GNU/Linux 10…     2     4 GB  10.10.10.42      running
  <span class="y">cloud</span>  ploooup    <span class="g">● on</span>   Debian GNU/Linux 10…     2     4 GB  192.168.42.42    running

  <span class="m">5 of 20 virtual machines · filter: zbox · 2 environments: cloud, timetest</span>

<span class="m"># an address off a firewall log — the guest hostname and the address are both searched,
# the inventory path never is</span>
$ zcli-vsphere -e "cloud, timetest" find 10.60.60.54

  <span class="y">cloud</span>  vm   aaaa                        <span class="g">●</span> /Datacenter/vm/zcli-templates/aaaa

  <span class="m">1 match in 1 group</span>

<span class="m"># a MAC off a switch port, in full or the last three octets of it</span>
$ zcli-vsphere -e "cloud, timetest" find 00:50:56:98:0a:82
$ zcli-vsphere -e "cloud, timetest" find 98:0a:82

  <span class="y">cloud</span>  vm   aaaa                        <span class="g">●</span> /Datacenter/vm/zcli-templates/aaaa

  <span class="m">1 match in 1 group</span>

<span class="m"># and then the object itself, one section at a time</span>
$ zcli-vsphere -e cloud vm info aaaa -s "identity, vmware-tools"</pre>"""),

            ("auto-activity", "What happened to this object",
             """<code>event</code> and <code>task</code> take the same object references
             everything else does. Long messages wrap to the terminal rather than being cut
             — a login event names the account, the source address and the API it came in
             on, in that order, and a fixed cut loses exactly the part worth reading.
             <code>-n</code> takes more than vCenter will return in one read; that is a
             paged read, not an error. On the command line both listings print
             <em>oldest first</em>, so the newest row is the one left beside the prompt —
             where <code>tail</code> and <code>journalctl</code> put it. <code>--json</code>
             keeps the reader's own order, newest first, so a script reading the first
             element still gets the latest.<br><br>
             <code>task</code> filters, which is what turns a wall of history into an
             answer: <code>--user root</code>, <code>--name snapshot</code>,
             <code>--message NFS-05</code>, <code>--since 2h</code> and
             <code>--until</code>. Each is a case-insensitive substring, or a regular
             expression wrapped in slashes. They are applied after the read, so
             <code>-n</code> is how many tasks are <em>read</em> and the filters decide how
             many you see — raise it when a filter comes back thin.""",
             [],
             """<pre class="term">$ zcli-vsphere -e cloud event esxi11.cloud.zpod.io -n 4

  <span class="m">07-15 00:07:35</span>  User root@127.0.0.1 logged out (login time: Wednesday, 15 July, 2026 12:07:35 AM,
                  number of API invocations: 1, user agent: VMware-client/8.0.3)
  <span class="m">07-15 00:07:35</span>  User root@127.0.0.1 logged in as VMware-client/8.0.3

$ zcli-vsphere -e timetest task -n 4
  <span class="g">✓</span> <span class="m">08-18 12:38:53</span>  ExecuteVMotionLRO             xvtest-02                 <span class="m">5s  system</span>
  <span class="r">✗</span> <span class="m">08-18 19:56:01</span>  SigUpdateTask                 Datacenters               <span class="m">9s</span>  <span class="r">A general system error occurred:</span>
  <span class="g">✓</span> <span class="m">08-19 04:30:01</span>  ScheduledHclValidationTask    Datacenters               <span class="m">0s  system</span>
  <span class="g">✓</span> <span class="m">08-19 08:42:24</span>  powerOff                      xvtest-02                 <span class="m">0s  TIMETEST.ZPOD.IO&#92;Administrator</span></pre>"""),

            ("auto-inspect", "The raw object, when the shaped views are not enough",
             """<code>inspect</code> is <code>govc object.collect</code> with the VMODL type
             information kept: every property with its declared type and live value,
             <code>--methods</code> for signatures and the privilege each needs, and
             <code>--path</code> to descend into one. The TUI opens the same thing on
             <kbd>x</kbd> <kbd>i</kbd> as a tree you can re-root.""",
             [],
             """<pre class="term">$ zcli-vsphere -e cloud inspect esxi11.cloud.zpod.io

  ╭─ esxi11.cloud.zpod.io ──────────────────────────────────────────────────────╮
  │ vim.HostSystem  host-15   <span class="m">← ManagedEntity ← ExtensibleManagedObject ← ManagedObject</span> │
  ╰─────────────────────────────────────────────────────────────────────────────╯

  alarmActionsEnabled(bool?)                            true
  availableField(vim.CustomFieldsManager.FieldDef[]?)   <span class="m">[1] CustomFieldDef  ›</span>
  capability(HostCapability?)                           <span class="m">HostCapability · 145 set  ›</span>

$ zcli-vsphere -e cloud inspect esxi11.cloud.zpod.io --path config.storageDevice</pre>"""),

            ("auto-json", "--json, everywhere",
             """Machine values, never display text: <code>poweredOn</code>, not a glyph.
             Every payload carries both identifiers, because a name is not unique in vSphere
             and a script should store the moref. The TUI emits the same shape rather than
             one that resembles it: <kbd>Ctrl+Y</kbd> then <kbd>J</kbd> puts the object on
             the clipboard exactly as this prints it.""",
             [],
             """<pre class="term">$ zcli-vsphere -e cloud vm list -j | jq -r '.[] | select(.pwr=="poweredOff") | .moref'
vm-1039

$ zcli-vsphere -e cloud find --type ds --fields name,capacity,free -j | jq .
[
  { "name": "NFS-01", "capacity": 1081099079680, "free": 822401404928 }
]</pre>
             <p class="aside">Bytes, not <code>"1006.9 GB"</code>. Every column declares a
             machine value beside the one it prints, every <code>info</code> section is
             built from the sources its rows read rather than from the rows, and a set of
             fields you chose yourself goes through the same door — that last one was the
             hole. Two tests walk the descriptors and every payload and fail on a string
             carrying a bar, a box-drawing character or a number in quotes. <code>-j</code>
             is <code>--json</code>, because the flag typed most often was the longest one
             on the line.</p>"""),

            ("auto-logs", "The log, for when it went wrong on somebody else's machine",
             """Always on, always at <code>DEBUG</code>, whatever the console flags say —
             <code>-v</code> and <code>-q</code> change what <em>you</em> see, not what is
             recorded. Someone who has already hit a problem does not have to reproduce it
             under <code>-v</code> to have something to send. It rotates at 10 MB and keeps
             five.<br><br>
             The console shows <em>nothing</em> from that stream unless asked: one level per
             <code>v</code> — <code>-v</code> errors, <code>-vv</code> info,
             <code>-vvv</code> debug, <code>-vvvv</code> every call and its arguments — and
             <code>-v 3</code> names a rung instead of counting to it. Any of them may be
             written before or after the subcommand. Nothing by default is the rung that
             matters: a failure is already drawn by the command that failed, and a log line
             beside it was the same event printed twice. A verbose run opens with the
             instant it began, to the microsecond, and closes with what it cost —
             <code>total 1.148s · 73 round trips, 911ms on the wire</code> — as the last
             line written, after the sessions have been logged out.<br><br>
             Passwords, session tokens and NFC lease tickets are redacted <em>at the sink</em>
             rather than at the call site — call sites forget, a sink cannot — which is what
             makes both the file and verbose output safe to paste into an issue. The
             TUI has no sink of its own: <kbd>F12</kbd> opens a viewer over the same
             redacted stream, with <kbd>+</kbd> and <kbd>-</kbd> moving the display
             threshold and <kbd>y</kbd> copying the file's path.""",
             ["log_viewer"],
             """<pre class="term">$ zcli-vsphere config path
  <span class="m">config  </span> <span class="g">✓</span> ~/.config/zcli-vsphere/config.enc        <span class="m">8 KB</span>
  <span class="m">previous</span> <span class="g">✓</span> ~/.config/zcli-vsphere/config.enc.prev   <span class="m">8 KB</span>
  <span class="m">key     </span> <span class="g">✓</span> ~/.config/zcli-vsphere/key               <span class="m">44 B</span>
  <span class="m">cache   </span> <span class="g">✓</span> ~/Library/Caches/zcli-vsphere/ova        <span class="m">1003 MB</span>
  <span class="m">index   </span> <span class="g">✓</span> ~/.config/zcli-vsphere/index             <span class="m">102 KB</span>
  <span class="m">log     </span> <span class="g">✓</span> ~/Library/Application Support/zcli-vsphere/zcli-vsphere.log   <span class="m">1 MB</span></pre>
             <p class="aside">The log sits in the platform's <strong>state</strong> directory —
             <code>~/.local/state</code> on Linux, <code>Application Support</code> on macOS,
             <code>%LOCALAPPDATA%</code> on Windows — deliberately not beside the config, which
             people sync. Which is exactly why the answer to <em>where is it</em> is a command
             rather than a path.</p>"""),

            ("auto-exit", "Exit codes that mean something",
             """Not-found, ambiguous and refused are three different things, and a script
             should be able to branch on which. Nothing prints a traceback unless
             <code>-vvv</code>; passwords, session tokens and NFC tickets are redacted at
             every log sink.""",
             [],
             """<div class="cmds"><table><tbody>
             <tr><td>0</td><td>Success.</td></tr>
             <tr><td>2</td><td>Usage: a flag, a value or a precondition the command can see is wrong.</td></tr>
             <tr><td>3</td><td>Not found — with the nearest names offered.</td></tr>
             <tr><td>4</td><td>Ambiguous: several objects match, nothing was done.</td></tr>
             <tr><td>5</td><td>The vCenter refused, or a task failed. Carries the fault message.</td></tr>
             <tr><td>6</td><td>Cannot connect, or the certificate was rejected.</td></tr>
             <tr><td>7</td><td>Partial: some objects succeeded and some did not. Every one was attempted.</td></tr>
             </tbody></table></div>"""),

            ("auto-playbooks", "Two things worth stealing",
             """The point of the field picker and the index is that questions which used to
             mean four logins and a spreadsheet become one line.""",
             [],
             """<pre class="term"><span class="m"># every VM with a snapshot older than a week, across every vCenter you have indexed</span>
$ for e in $(zcli-vsphere env list --json | jq -r '.[].name'); do
    zcli-vsphere -e $e vm list --json | jq -r --arg e "$e" '.[] | "\\($e) \\(.name)"'
  done

<span class="m"># which hosts cannot see the datastore a VM is on, before you ask for maintenance mode</span>
$ zcli-vsphere -e cloud host info esxi11.cloud.zpod.io | sed -n '/EVACUATION/,/^$/p'</pre>"""),
        ],
    ),
]
