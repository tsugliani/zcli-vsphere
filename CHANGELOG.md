# Changelog

Notable changes, newest first. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Entries say what changed for the person using the tool. The *reasoning* behind each — the
symptom, the wrong diagnosis, the fix that was rejected — lives in the build book, which is
generated from the same repository: [site/screens.html](site/screens.html).

**Cutting a release.** Every change lands under `[Unreleased]` as it is made. When enough
has accumulated to be worth a version, that heading becomes the new one — **bump the patch
digit** (`0.3.4` → `0.3.5`) — and `zcli_vsphere/__init__.py` moves with it.

The patch digit whatever the change is, decided 2026-08-27 and until somebody says
otherwise: this stays on `0.3.x` for the foreseeable future. Semantic versioning would put
a `Breaking` entry into a minor, and that is the rule this project is choosing not to
follow — a `0.x` line is pre-1.0 precisely so the shape can still move. What a break costs
a reader is that it is **named in the Breaking section** and declared in
`tests/test_json_contract.py`, which is the part that matters; the digit is not what warns
anybody. Then pick the two to five entries a reader would
want to *see* and add them as a `Release` in `tools/site_data.py`, each naming a TUI
snapshot and a CLI capture; they become the release's section on the website's **What's
new** page, above the full list read from this file. A test fails if a released version has
no section, and another if a highlight names a picture that does not exist — so the page
cannot fall behind the file, and the file is still the only place the changelog is written.

Two things then happen at the tag, and both are automatic rather than remembered.
**Before tagging**, the screenshot drift report — written by every test run, or by
`uv run python tools/svg_drift.py --open` — shows what the tool *looks* like next to the
last release; anything in it is something a reader will notice, and the two or three worth
showing are the highlights above. **At the tag**, pushing `vX.Y.Z` runs
`.github/workflows/release.yml`, which publishes this file's section for that version as
the body of the GitHub release, and then the package to PyPI — built, checked by
`tools/check_dist.py`, uploaded with trusted publishing and attached to the release — so
`uvx zcli-vsphere` gets the version the note describes. A version PyPI has taken can never
be uploaded again: a mistake found after the tag is the next patch, not a re-tag. Nothing
is written twice: the release note is this file, read. `tests/test_release.py` fails if a
tag exists that has no section here. The website needs no step of its own — pushing the
release commit to `main` redeploys it, release page included.

The version bump also invalidates two generated files, and both are regenerated before the
tag: `uv run python tools/agent_skill.py` rewrites the agent skill from the command tree —
it states the version it was read from, and an agent that reads a command this release
renamed does not get an error, it gets something else that runs — and `tools/build_site.py`
and `tools/gallery.py` rebuild the website and the build book. A test fails for each of them
if it is stale.

## [Unreleased]

### Fixed

- **A bar in an `--svg` picture is solid, as it is in a terminal.** Every usage bar came
  out stippled: Rich's SVG export leaves `░` and `█` to the font, which draws `░` as a grid
  of dots and leaves a hairline between two `█`. A terminal paints those cells itself, and
  so does the screencast's player, `░` as the bar's colour at a quarter. The colours were
  truecolor all along; the shapes were the font's. `--svg` now turns each run of block
  characters into one rectangle in the run's own class (`zcli_vsphere/block_cells.py`).
  The website does the same on the way in — every page that inlines a capture, every TUI
  capture opened on its own, every README picture, and the released changelog pages,
  whose only other rewrite is their repository links. The CLI captures recorded before
  this were painted in place, which is what re-recording them would have done; the drift
  report shows them as changed once, because a bar is a rectangle there now, not text.
- **A bar in the text beside a capture is solid too.** A chapter page shows each CLI
  capture twice, as a picture and as text you can copy, and only the picture had been
  painted: eleven pages — `datastore list` on "Finding things" among them — the one-file
  bundle and eight release pages still drew those bars with the font's dotted `░` and
  seamed `█`, and so did the sample output some pages write out by hand. Each run of block characters in that text is now wrapped in a span the
  stylesheet paints in the run's own colour, `░` at a quarter of it. The characters stay,
  so copying the text still gives `███░░░`.
- **An `--svg` picture draws its icons wherever it is opened.** Every object's icon is a Nerd
  Font character — a VM is U+F108 — that Fira Code, which Rich's export asks for, does not
  have, so anywhere without a Nerd Font installed each one was a box: ten of the fifteen
  README pictures on GitHub and PyPI, thirty-five CLI captures opened from their address,
  and anybody's own `--svg`. The website looked right only because its pages carry the
  font. `--svg` now embeds the same 9 KB subset (`zcli_vsphere/svg_font.py`) after Fira
  Code in the family list, so text keeps its typeface and the icons come from the subset;
  the README pictures carry it too, and the 111 recorded CLI captures were given it in
  place. A page strips the copy when it inlines a capture, because the page has its own.
  The font moved from `tools/assets/` into the package so the wheel ships it, with its
  licence beside it (`zcli_vsphere/assets/FONT-LICENSE.txt`: Maple Mono, SIL OFL 1.1; the
  icons are Font Awesome's, CC BY 4.0), and `tools/check_dist.py` refuses a wheel without
  either. One limit: GitHub serves a raw file with `font-src 'none'`, so a picture opened
  with "Raw" still shows boxes; shown as an image, as the README shows it, it draws them.
- **What zcli-vsphere uses but does not own is named, with its licence.** The project is
  MIT and stays MIT. The README's License section now lists the third-party pieces that
  keep their own licences — the 9 KB icon font, the one such file in the package (Maple
  Mono NF, SIL OFL 1.1; its icons are Font Awesome's, CC BY 4.0), and asciinema-player,
  which plays the website's recordings (Apache 2.0) — and the website's About page says
  the same. The font now carries its copyright and licence inside it as well, so a picture
  `--svg` writes names them wherever it goes; the subset used to have them stripped.

## [0.3.24] — 2026-12-09

### Added

- **A pushed tag publishes the package to PyPI.** The README has said `uvx zcli-vsphere`
  all along, and nothing was ever uploaded. A `pypi` job in `release.yml`, after the
  release note, builds the wheel and sdist, publishes them with trusted publishing — a
  GitHub publisher on pypi.org, so no token is stored — and attaches them to the GitHub
  release. A manual run of the workflow still only rewrites notes. The release procedure
  at the top of this file says so.
- **What goes to PyPI is checked first, because it stays there.** `tools/check_dist.py`
  runs between the build and the upload and refuses a version that is not the tag's, an
  sdist carrying a file that must stay home, and a README with a link that resolves only
  on GitHub. The first sdist ever built had `tests/lab.toml` and `tools/lab_setup.py` in
  it, with both labs' vCenter credentials, and `.claude/settings.local.json`, hidden from
  git by a global gitignore hatch does not read. The sdist is now a list of what goes in,
  with the two lab files left out; the tests that read them skip without them.
- **The README on PyPI has its pictures and links.** All twenty-five were relative, which
  PyPI cannot resolve. `hatch-fancy-pypi-readme` points pictures at the raw file on GitHub
  and links at the file's page there, at build time; `README.md` is unchanged.

### Fixed

- **The release-notes link of an ESXi 9.1 build opens the release notes.** It was a 404:
  every 9.x link was built the 9.0 way, and Broadcom's 9.1 pages are named after the
  four-part version, with each patch on a page of its own under its update's patch
  releases. Updates and patches each get their own shape now, 9.0.1's odd folder name
  included. A `.0` GA, which has no ESX page, falls back to the build history rather than
  linking to nothing.
- **An OVA exported from vCenter 8 names its network.** vCenter 8 writes a distributed
  portgroup into the descriptor as `dvportgroup-21`, so `template sync` and `vm deploy`
  stopped on "no network chosen" for a name no vCenter has. `vm export` and `vapp export`
  write the portgroup's name, as vCenter 9.1 already did. Two portgroups sharing a name
  are left as they were, rather than declared as one network twice.
- **`vapp on && vapp suspend` works on vCenter 8.** The power-on returned and vCenter
  refused the next call with "a vApp operation is in progress" for about two seconds
  after it. The vApp power verbs wait that out, for up to 30 seconds, and only that: any
  other refusal is reported at once, as before.
- **`alarm ack` names the entity once.** Its confirmation ended "… on esxi13 … on esxi13":
  the sentence already says where, and the command added it again as a note.

### Documentation

- **The website is in `site/`.** The generated pages, the one-file bundle, the build book,
  the rule ledger, the design guide and the README's images moved out of `docs/`, which is
  scratch again and is ignored. It is still committed: the CLI captures in it are recorded
  against a lab, and nothing else can make them. The drift report reads a release tagged
  before the move through the old path, so the comparison with 0.3.23 is unchanged.
- **The website has an address: <https://zcli-vsphere.tsugliani.fr/>.** A new workflow,
  `.github/workflows/pages.yml`, publishes `site/website/` as committed whenever a push to
  `main` changes it — branch publishing serves only the root or `docs/` — and skips while
  the repository is private, where Pages needs a paid plan. The package's `Documentation`
  link and the README point at it, and so do the 0.3.8 and 0.3.9 entries, which linked to
  the address the site had while Pages served `docs/`.
- **Every link from the website to itself opens something.** Twenty-one did not. The release
  pages' `open` on a highlight's TUI picture named a file the build never copied beside
  them — it copied the pictures of the other pages' cases only — and two changelog links
  to `design/tui.md` and `design/cli.md` resolve beside `CHANGELOG.md` but not on the
  site; they point at the files on GitHub now. The 0.3.8 and 0.3.9 pages linked to
  `uc-export.html` and `uc-snapshot.html` by the site's old address, under `website/`,
  which Pages no longer serves; those are relative now, and hold on any host. On the
  released pages that link is the one line rewritten. The ISO page's console picture
  was `../img/console-iso-mounted.png`, outside what Pages serves; the picture moves to
  `tools/assets/`, beside the font, and the build copies it into the site. A test checks
  every relative `href` and `src` on every page lands inside the site, and that none
  uses the site's own address.

### Testing

- **The lab is built from `zbox-13.8`.** `tools/lab_setup.py`, zcli-qa's template in
  `tests/lab.toml`, the machine the hardware-upgrade capture stages and the template the
  export captures plan an OVA of all name it now, and so do the pages that state those
  export commands. It deploys at vmx-14 like 13.6, so the upgrade the capture shows is
  still a real one, and it adds one property, `guestinfo.zboxtui`, which the OVA answers
  `false` for itself.
- **`lab_setup.py` powers its boxes on.** `vm on` asks before it starts anything, the tool
  runs it with no terminal to answer, and the question aborted without failing — so every
  rebuild left every box that is meant to be running powered off, and said nothing. It
  passes `-y` now.
- **`lab_setup.py` fills the resource pool on a fresh lab.** It made `zpod-workloads` and
  moved zbox-41 and zbox-42 into it before either existed, so a first run left the pool
  empty and its page with no configured memory; the pool is made after the boxes now. Its
  closing note prints the three commands that give a new lab NFS-02 … NFS-05 — zPodFactory
  creates the exports now, a small disk each.
- **A `--live-e2e` run removes the switch, portgroup, tags and category it made.** Teardown
  refuses anything it cannot name, and it named an object tracked as a pair — `(host,
  name)`, `(client, id)` — as nothing, so each run left a vSwitch, a portgroup, a category
  and two tags behind, and the stale sweep never looks at those. A host-side object is
  named by the name it was created under, a tag or category by reading it back.
- **The estate, the pictures and the `--json` recordings are of the rebuilt zcli-qa.** Every
  CLI capture was re-taken there and the TUI snapshots re-drawn from the new estate; the
  recordings moved in value only, no key and no type. The capture configuration names the
  two labs that answer, cloud and zcli-qa, and nothing else, so the five captures that
  list every environment — `env list`, `doctor`, `index refresh --all-envs` and the two
  `--all-envs find` — were re-taken with two. The TUI screencast keeps its previous
  recording: zcli-qa has two vSAN alarms whose host names the alarm pane cuts short, and
  the screencast test refuses a name it cannot tell is a lab's.
- **cloud runs the guest and the NFS cycling tests.** It has a second, empty NFS
  datastore — NFS-02, a 20 GiB zPodFactory export on both hosts — and names zbox-04 as its
  standing guest, so the six tests it skipped for want of either now run on vCenter 8
  too. A new live test fetches one ESXi release-notes page of every shape the link is
  built in, not only the newest three in the feed.
- **`tools/webcheck.py` reads the theme switch the right way round in any browser.** A
  page opens in the theme the browser prefers, and a headless Chromium prefers light: the
  check assumed every page opened dark, and reported "the light theme is darker than the
  dark one" on every page at every width, of a site that was right. Which side of the
  click is the light one now comes from the theme the switch landed on.
- **CI can start again.** `ci.yml` asked for `astral-sh/setup-uv@v10`, a tag that action
  never publishes — it tags releases only — so the next run would have failed before its
  first step. Pinned to `v10.4.2`, as the release job is.

## [0.3.23] — 2026-12-07

### Added
- **`vm hw set --nested-hv/--no-nested-hv`** turns "Expose hardware assisted virtualization
  to the guest OS" on or off, which a hypervisor in the guest needs (nested ESXi, KVM on
  Talos). vSphere changes it only with the VM off, so on a running VM it is reported as
  skipped, like a CPU change without hot-add.

### Fixed
- **`vm hw set` honours `--dry-run`.** It applied CPU and memory changes under the flag; it
  prints the plan now, and the dry-run sweep covers it.
- **`vm hw set` no longer says "applied live" for a change made to a VM that is off**, which
  every nested-HV change is. It says "applied".
- **`vm screenshot` (and anything else that needs a VM's datacenter) works for a VM inside a
  vApp.** Such a VM has no `parent`, only `parentVApp`, and the walk up to the datacenter
  stopped there with "could not find the datacenter".

## [0.3.22] — 2026-10-08

### Breaking
- **`--confirm NAME` is gone from `vm snapshot rm`, `vm snapshot revert`, `vapp rm`,
  `policy storage update` and `policy storage rm`.** It was a second way past the typed-name
  confirmation, and the rule is that `-y` is the only one — two ways to authorise a destroy
  is one too many. A script that passed `--confirm` passes `-y` now.
- **The command line asks before `vm on`, `vm shutdown`, `vm restart`, every `vapp` power
  verb, `host maintenance enter` and `vm xvmotion`.** The TUI confirmed each of these and the
  CLI ran them unasked. Each prompt says what the call does — the same sentence the pane
  shows — and `-y` skips it, which is what a script that meant it already passed on the
  verbs that asked. Without a terminal and without `-y`, these now exit rather than run.

### Changed
- **A `--svg` picture is the terminal the command ran in, not a crop of its output.** The
  export drew a console exactly as wide as what was printed, so a one-line answer came out
  as a sixty-column sliver and a wide table as a hundred-and-twenty-column sheet — and on
  the website, which draws every picture to one width, the sliver was zoomed to twice the
  size of the sheet beside it. The picture is the full terminal width now (`COLUMNS` when
  there is no terminal), and the website's captures are all taken between 120 and 160
  columns, so no two differ in zoom by more than a third. A table whose rows need more than
  160 is captured folded at 120 and the fold is reported, because at that width it is the
  command's output that wants narrowing. Every CLI capture was re-taken.
- **`vm net targets` marks the NIC's current portgroup the way the pane does.** The row ended
  in a green sentence, *a NIC is on this one*, while the NIC pane drew the amber `←` every
  chooser in the app uses. The command prints the arrow now, and the design names the mark.
- **A VM's consumed-memory line reads like the two above it.** `vm info` and the detail page
  printed `2.1 / 4.0 GB on the host` under `cpu` and `mem active`, which have no trailing
  words. The gloss is gone; the flat cyan bar is what says this figure is not on the usage
  gradient, as the design has it.
- **A pane that is waiting says so, inside itself.** The process pane and the file browser
  showed nothing while Tools answered — two round trips to a guest that may take seconds
  each — and nothing reads as broken. Every pane that asks vCenter, a guest or a feed now
  draws the app's spinner with what it is reading in its own body, and its footer says
  `reading…` (or `checking…`, `fetching…`), on open, on refresh and on the next page: the
  guest lists, the NIC pane, the inspector, the events pane, the release feed, and the
  vMotion and Storage vMotion pre-flights. The NIC pane no longer says *this VM has no
  network adapters* for the second vCenter takes to answer. The spinner is scoped to the
  pane that waits — never the screen: an early build of the guest lists set Textual's own
  `loading` flag and covered the whole terminal with the framework's indicator. The design
  guide carries this as `zcli_wait`, and a test fails any screen that sets that flag again.
- **The guest lists page, open on one Enter, and follow their cursor.** In the process
  pane and the file browser, `PgUp`/`PgDn` move by a screenful and `Home`/`End` to the
  ends — a guest has a hundred processes. `⏎` on a process opens its detail in one press,
  from the filter too, where the first press used to only move focus. And every
  hand-drawn chooser scrolls to keep its `▸` on screen — the process and file browsers,
  the NIC pane, storage vMotion, the mount and remove panes, the datastore wizard — where
  the mark used to walk off the bottom of the list. The NIC pane no longer focuses its
  hidden filter on open, which swallowed `c`, `d` and `r` as text.
- **Every pane that closes on `q` as well as `esc` says `q/esc`** — twenty said `esc`
  while `q` closed them too; a pane whose field is focused keeps `esc`, since `q` there is
  a letter typed. A test opens every pane and holds its footer to its bindings.
- **The guest process pane and `vm guest ps` read like `top`.** Heaviest first: the CPU
  and memory shares come from the guest's own `ps` through the same Tools channel, in one
  extra round trip, and wear the usage gradient the bars wear — green at nothing, red at
  everything. `P` orders by processor and `M` by memory in the pane, `--sort` on the
  command line, and the title says which. The command line is no longer on the row, where
  it pushed every column about and was cut anyway: `⏎` on a process opens it whole — every
  field Tools reports and `ps` adds, the full command line — with `K` to kill from there
  through the same red confirm. A Windows guest, a protected VM or a guest whose `ps` fails
  lists without the figures. The payload carries `cpu_percent`, `mem_percent` and `sort`.
- **The VMware Tools section carries the DNS name.** Tools reports the guest's own name,
  and the vSphere Client shows it on the Tools card as *DNS Name*; here it sat in the
  identity block as `hostname`, where a reader looking at the Tools section reported it
  missing. It is `dns name` in the Tools block on both surfaces now, once.
- **The guest process pane reads like `top`.** Its columns are `vm guest ps`'s — PID,
  USER, STARTED, NAME, COMMAND — where NAME came second and was measured to the longest
  name, so one `kworker/u8:3-events_unbound` pushed every other column right and the
  command off the pane. The name is capped against the pane with a marker, the command
  takes the rest, and the command line caps the name the same way against the terminal.
- **Ctrl+K draws its results in ink, and each cell in its column's colour.** Every row but
  the cursor's was muted, and every preview cell with it, so a list of hits read as a list
  of disabled entries and a datastore at 94% looked like one at 4%. The names are in ink,
  the power words, bars and versions wear the colour the list views give them, and the
  related-objects picker follows. A datastore hit shows its fullness bar beside the free
  figure — it fell to the default preview of TYPE, CAPACITY and FREE while the hosts beside
  it carried their bars only because theirs sit in the first three columns — and every bar
  in the palette takes its share of the pane under the F10 setting, where it was eleven
  cells on a laptop and a 230-column window alike.
- **Every footer tells the truth, and a pane goes quiet while it works.** The xvMotion wizard
  kept offering its phase keys, Enter and `r` through a migration and never left the busy
  state afterwards, so a second migration from the same pane was impossible; it says
  `migrating…` and nothing else while the copy runs, refuses `esc` until it is done, and
  comes back to idle on success or failure. The mount, remove and add-datastore panes do the
  same — `mounting…`, `removing…`, and no `esc` mid-task — and their bodies no longer take the
  arrows once the host list overflows. vMotion and storage vMotion refuse `esc` and `^Y`
  mid-move; the NIC pane refuses `esc` mid-reconfigure, offers `c connect` or `d disconnect`
  for the adapter under the cursor rather than both on every row, and refreshes on `r` like
  every other pane. The alarms footer says what `A` will do next; `r refresh` is listed on
  the list views and the template manager, where it was bound and unlisted; the forms show
  `^S save`; the copy pane says `1-9 a-z`; the console pane says `v open vmrc` and `b copy
  client url`; the environment manager's `c` says `connect` or `drop` for the row under the
  cursor. The way out is spelled one way — `q/esc` where both close, `esc` where only escape
  does, `n/esc` on a confirmation — and Enter is `⏎` in every pane footer and `enter` in
  every screen footer, as the design draws them; the settings pane's `←→` is `→←` like the
  wizards'. The filter pane binds `escape` rather than catching it in `on_key`, and the
  Ctrl+K palette and the related-objects picker draw their footers through the shared helper,
  so their keys wear the key colour. A test file holds the spellings and the busy states.
- **Widths are measured everywhere, and nothing is cut as if it ended there.** Every TUI
  list column is as wide as its longest value: the name column was capped at forty and the
  others at their declared width, so `dvportgroup-11738`, a distributed switch's full name
  and a guest with its version each lost their tail in the Storage, Networks, Hosts and VMs
  views and nowhere else — a `DataTable` scrolls sideways, which is what the design asks
  for. The NIC pane, the child picker and the Ctrl+K palette measure their columns against
  the pane they are drawn in and end a value longer than its column in `…` rather than
  cutting it silently at 34, 40, 25 or 51; the palette's path keeps its end, which is the
  part that names the thing. `vm net targets` is a grid with measured floors like `vm net
  list`; the `vm info` network rows always keep a gap after a long portgroup name; the
  identity line under every screen pads to its moref rather than to fifteen; the OVF
  property sheet, the xvMotion adapter list and the sync confirmation show keys, values and
  names whole. The task list's progress bar, the template list's transfer bar and the Search
  view's usage bars take the room the screen has, as the list views' bars do, instead of
  twelve, ten or the declared column. On the command line, `policy storage list` measures
  its name column and `datastore files list` caps the policy column against the terminal
  rather than at forty-four.
- **Every kind of value wears its role's colour, on both surfaces.** `theme.py` had a role
  for each thing this tool repeats — an environment, a moref, a VLAN, an age, an available
  update — and the places that drew them had kept picking hues. The update arrow `↑` is
  orange everywhere now (it was still green in `host list`, the environment pane, the host
  page and `lifecycle`, and cyan in the releases pane); a disconnected NIC is red on every
  surface instead of orange, grey or red depending on the command; `env list` marks the
  default with `▸` as the TUI's pane does — `●` there means *connected* — and its "last ok"
  is an age, not a verdict in green; the moref and uuid on every `info` page, the pid in a
  kill prompt and the identifiers in the copy pane are in the identifier colour the TUI's
  identity line already used; a VLAN goes through the one function that knows a trunk from
  `mixed` wherever it is drawn; a running task is one blue in the task pane and the CLI;
  snapshot age has one ramp instead of three; the Search option picker marks a single choice
  `(o)` rather than with a tick, a boolean in `config show` is a `[x]` box as the settings
  pane draws it, and the services pane marks a running service `●` and leaves a stopped one
  quiet, as `host service list` does. Some forty environment names and ages were spelled as
  amber or muted and now name the role, so a change to either in `theme.py` reaches them. A
  test file holds each of these to the role and sweeps the source for the patterns that
  drifted.
- **One sentence per operation, on both surfaces.** `power off` said *pulls the cord — the
  guest is not asked to shut down* in the TUI and *pulls the cord, the guest is not asked to
  shut down* on the command line; a template destroy had three wordings; `datastore rm` and
  its pane disagreed about the way back. Each sentence lives in the library now, read by the
  pane and the prompt alike, and a test holds both to it. `template unsync` and `env rm` and
  `template rm` say what they do before asking, and a declined `unsync` exits 6 where it
  used to return 0 — a "no" that looked like a success to the script that asked. Red is spent
  on the destroys only: `vm rm`, `template unsync` and a force-sync that replaces.
- **Every command that changes the estate rehearses with `--dry-run`, and every verb in the
  protected registry is refused before its plan — on both surfaces.** Fourteen commands
  reached a mutating call and never read the flag: `vm net add`, `connect` and
  `disconnect`, `vm disk add`, `vm hw upgrade`, `vm xvmotion`, `host maintenance enter` and
  `exit`, the five `host service` verbs, `vapp rm`, `vapp vm add` and `rm`, `alarm ack` and
  `clear`, `template unsync`. Each prints what it would do and stops now, as text or as a
  `dry_run: true` payload. And the guard that `protected add` arms reached only the VM verbs
  and `datastore rm`: a declared host could be put into maintenance, have SSH stopped or a
  setting changed; a declared vApp shut down or destroyed; a declared folder removed, a
  declared template deleted, a declared VM migrated — all without a word. Those are refused
  now, before the plan and before the prompt, with the same shield. The registry names the
  verbs the tool has — `off`, `suspend` and `restart` joined the vApp's, `disk add` the VM's,
  `service restart` the host's, and the host's `restart` and `stop`, which named commands
  that never existed, are gone. In the TUI the vMotion, svMotion, xvMotion, enter
  maintenance, remove-from-hosts, vApp power and delete-template entries are greyed on a
  protected row the way power off and destroy already were, and the services pane refuses
  stop and restart in place. Two tests now walk the code for both promises: one derives the
  list of commands that reach a mutating call and fails for any that never reads the flag;
  the other walks the registry to the commands and panes that carry each verb and fails for
  one that asks before it refuses.

### Fixed
- **Advanced search can open a vCenter found in another environment's index.** A hit on
  `vcsa.demo803.zpod.io` connected and then said `no object named "vcenter" on demo803`:
  the hit was the vCenter's own row, whose moref is the `vcenter` this tool mints for it,
  and the resolver only recognised morefs shaped like `vm-18` — so it looked the row up by
  *name* and found nothing. The same row opened once that environment was the connected
  one, which is what made it look intermittent. An exact moref is a hit whatever its
  shape, so the jump lands on the vCenter page as it does for a VM or a host.
- **The datastore page's vSAN note no longer denies what `vsan health` and `vsan capacity`
  read.** It said the health check catalogue and dedup savings "are reported only by the
  vSAN Management API, which this tool does not speak", a release after both commands
  started speaking it — sending an operator to the vSphere client for two things one
  command away. The note names the two commands now, on both surfaces, and still names
  what no command reads: per-object placement and compliance. The website's vSAN page said
  the same thing twice and says this instead.
- **`env report` never wraps a cluster's density onto a line of its own.** The three load
  bars were sized from what was left of the line and drawn at their six-cell floor when
  that was less — so at 120 columns, with a 22-character host name under the cluster, the
  row ran two cells long and `mem 0.5:1` landed alone on the next line. The bars give way
  now the way the vApp page's do: three where they fit, two where they do not, one, then
  none, and the cluster's ratios stay. At 120 columns that lab shows `cpu` and `mem`;
  `act` returns from 128.
- **`vapp info` no longer wraps each member's size onto a line of its own.** The two
  figures at the end of a member row were budgeted at fifteen cells and drawn at
  seventeen, so the three bars were sized two cells too wide, the row spilled past a
  120-column terminal with `GB` alone on the next line, and the `SIZE` heading sat two
  cells left of the figures under it. The figures are measured from the format that
  draws them now, on both surfaces, and a test holds every row and the heading to the
  width the builder was given.
- **`vm rm --dry-run` destroyed.** The command never read the flag: it listed the disk and
  the snapshots that would go, asked y/N, and a yes destroyed the VM under the one option
  that promises nothing happens. It prints the plan and stops now, like every other verb
  that changes something, and the sweep that proves each dry run covers it.
- **`vm disk list` crashed without `--json`.** The payload moved to `size_bytes` when the
  JSON convention settled on bytes, and the table kept asking for the old key — a
  `KeyError` on every run that was not scripted, for a release, because the only test of
  the command read the payload. The table draws the size in human units again, and is
  tested on both outputs.
- **`find --fields` and the Search view draw bars the way the list views do.** A CPU or MEM
  column chosen with `--fields` came out as a ten-cell bar in plain text however wide the
  terminal was, beside a `host list` drawing the same hosts with thirty-four cells in the
  usage gradient. The fielded tables read the bar from the terminal's room and the colour
  from the column now — the gradient on a bar, the state colour on a status — on both
  surfaces, through the one module both already read their fields from.

## [0.3.21] — 2026-10-02

### Added
- **Guest operations through VMware Tools: `vm guest ps`, `kill`, `run`, and a
  `vm guest files` group.** A VM with no network you can reach still has Tools, and Tools can
  list what runs inside it, stop one of them, run a command and bring its output back, and
  list, fetch, send, make, remove and rename files — `vm guest run zbox-35 "journalctl -b -p
  err"` prints what the guest printed and exits with the guest's own exit code (`--detach`
  returns the PID instead, `--timeout` bounds the wait). The writes ask first, `--dry-run`
  shows the plan without asking for a password, and they are refused outright on a protected
  VM — the management appliances can be looked at, not run against. `files rm` takes a file
  or an empty directory and never a root; there is no recursive delete. Transfers go through
  Tools at a few megabytes a second — fine for a script or a log, not a disk image — so the
  file pane says so while idle, both surfaces ask before moving anything above 64 MB, and a
  running transfer is aborted with `esc` in the pane or Ctrl+C on the command line, the
  partial file removed with it.
- **Guest logins are remembered per VM.** `vm guest login zbox-35 -U root` tests the account
  and stores it in the encrypted config — sealed under the passphrase when `config passphrase
  set` is in force, re-sealed when the passphrase changes, redacted by `config show`. Every
  guest command also takes `-U` with `ZCLI_VSPHERE_GUEST_PASSWORD` or a hidden prompt, so
  nothing needs saving for a one-off; `vm guest login --list` says which VMs have one and
  `vm guest logout` forgets it.

### Changed
- **Every chooser marks where the object already is the same way.** The storage vMotion pane
  said `the VM is here` after the free-space column, where it read as one more fact about
  the datastore; the NIC pane drew a green dot before the portgroup the adapter was on; the
  host vMotion pane drew `←` and the VM's icon at the end of the row. All three draw the
  bare arrow now — `←` in amber, nothing after it — and the rule is in `design/tui.md`.
- **The `k send keys` prompt is a wrapping text box, not a one-line field.** A keystroke
  sequence is a paragraph you paste, and the one-line box scrolled it sideways so that
  neither its start nor its end was on screen. The prompt is four lines tall now, wraps,
  takes a multi-line paste whole, and still confirms on Enter — the sequence is one line to
  the guest however it wraps on screen. Prompts for a number or a name stay one line.
- **`vm guest info` draws the Tools block the VM page draws.** It used to hand-draw its own:
  the raw API words (`guestToolsRunning`, `guestToolsUnmanaged`) and every address in the
  grey that means *context*, which on a guest with four networks left the one thing the
  command is run for unreadable. It prints the shared block now — `running` and `unmanaged
  (open-vm-tools)` in the state colours, the guest-ops line, and each address in the IP
  colour with its interface beside it — so the command and the page cannot disagree.
  `--json` is unchanged.
- **`config show` says whether the stored passwords are sealed.** The terminal summary gained
  a `passwords` line — sealed under a passphrase and how it unlocks (the variable, this
  process, or the question at connect time), or in the clear with the command that seals
  them — and a `GUEST LOGINS` count, since the store now holds those too. It used to list
  everything in the file except the one fact `config passphrase set` had just changed.
- **The TUI host field strips a pasted URL as you paste it, not only on save.** Pasting
  `https://vcsa.lab/websso` into the add-environment form now rewrites the field to the bare
  `vcsa.lab` the moment it lands — and moves a port into Port — rather than leaving the URL
  on screen until the environment is saved. 0.3.20 already stored the stripped value; this
  shows it in the field (and the field is tidied again when it loses focus).

### Fixed
- **With a passphrase set, the TUI's connection manager could not switch environments or
  add one to the tree.** `resolve_env` was the one place a stored password was unsealed, and
  the manager never went through it: Enter, `c`, `t` and following a search hit into another
  vCenter all handed `connect` the stored `zcli-enc:` token as the password, which vCenter
  refused as a wrong one. Every connection from the TUI now goes through `config.unsealed`,
  which opens the password when the passphrase is to hand — the variable, or the unlock the
  CLI did when it started the app — and otherwise says so in the pane, with the two ways
  round it, instead of trying the token. `connect` itself refuses a sealed token by name
  now, so the failure can never again read as a wrong password.
- **`config passphrase change` no longer fails when `ZCLI_VSPHERE_PASSPHRASE` is set.** With
  the variable holding the current passphrase — the unattended way to use the feature — the
  change read the passwords back correctly and then refused to re-seal them, because the
  sealing step consulted the variable again and found it no longer matched the passphrase
  it had just switched to. The new key is used directly now.

## [0.3.20] — 2026-10-02

### Added
- **Opt-in passphrase protection for stored vCenter passwords.** The store has always been
  encrypted, but the key sits beside it — enough against a leaked backup or a synced
  dotfiles repo, not against someone who already has your login. `config passphrase set`
  now derives a key from a passphrase of your own (scrypt) and seals every stored password
  with it; the passphrase is never written down, so a password can no longer be read from
  your files alone. It is asked for only when you connect — listing environments or printing
  paths never prompts — and `ZCLI_VSPHERE_PASSPHRASE` supplies it unattended (for SSH/CI).
  Off until you run the command: leave it alone and passwords are stored exactly as before,
  with nothing new to answer. `config passphrase change` and `config passphrase remove` move
  it or take it back off.

### Changed
- **A vCenter URL pasted into the host field is trimmed to the bare FQDN or IP.** Pasting
  `https://vcsa.lab/` — or `vcsa.lab:8443/ui` — into `env add` or the TUI add-environment
  form now stores `vcsa.lab`, with scheme, path and trailing slash dropped, and a port in the
  URL moved into the Port field (unless you chose one yourself). The host was taken verbatim
  before, so a pasted URL quietly broke the connection test.

### Fixed
- **A connected ISO on a shared datastore no longer flags a VM as un-migratable.** The
  maintenance-mode evacuation pre-flight (`host info`, entering maintenance) listed any VM
  with a connected CD/DVD as one that "cannot move" — but an ISO on a datastore the other
  hosts also mount travels with the VM, so vMotion and a maintenance evacuation are
  unaffected. It is flagged now only when it truly pins the VM to this host: an ISO on a
  datastore no other host mounts, or a client / host-passthrough device with no datastore to
  follow at all.
- **A grouped `--tree` listing no longer draws a stray `│` between its top-level rows.**
  `network vss list --tree`, `vds list --tree` and a multi-cluster `cluster list --tree` are
  grouped *lists* — each switch with its portgroups, each cluster with its hosts, one under
  the next — not one deep tree, so the vertical bar bridging the gap between groups
  (`│  └─`) read as a second tree laid over the first. Each top-level row is now its own
  root: its children hang under it with a clean `└─` / `├─`, and deeper nestings still
  branch as before.
- **Renaming an environment in the TUI manager no longer leaves a duplicate.** Editing an
  environment's name (`Ctrl+E`, then edit and save) stored it under the new name but kept the
  old one as well, and could leave the saved default pointing at the name that no longer
  existed. A rename now drops the previous entry and carries the default across with it, and
  renaming onto a name another environment already holds is refused rather than overwriting it.

## [0.3.19] — 2026-09-22

### Added
- **`cluster vsphere-ha` — read and reset vSphere HA on a cluster.** `info` reads the whole HA
  picture in one page: whether it is on, its admission-control and monitoring policy, the
  **heartbeat datastores HA actually chose** (a default cluster picks a couple automatically, so
  this is the runtime selection, not the empty manual list), the advanced `das.*` options an
  admin set by hand, and each host's elected role — `* primary` for the master, `- secondary`
  for the rest. `enable`, `disable` and `reset` flip the switch, changing **only** the switch —
  every other HA parameter is left exactly as it was — and draw a **live, redrawing table**: the
  exact `cluster list --tree` layout with only the HA column going live, the cluster spinning
  `enabling` / `disabling` and each host spinning `electing` then settling to its role as they
  re-elect a master. Each step waits for the reconfigure task *and* for the hosts to settle;
  `reset` is disable-then-enable, the way to re-run configuration without changing a setting.
  Disabling and resetting are impacting — they confirm, take `-y`, rehearse with `--dry-run`, and
  are refused for a cluster on the `protected` list. On a vSAN cluster the confirmation says what
  HA off costs, because vSAN — OSA or ESA — relies on HA to restart a failed host's VMs and
  heartbeats over the vSAN network.

## [0.3.18] — 2026-09-22

### Added
- **Protected objects — a guard you curate.** The refusal that has always shielded a
  management appliance now takes a list you keep. `protected add <ref>` declares any object
  off-limits — a jump host, the datastore a cluster leans on, the management portgroup — and
  the guard refuses every impacting verb against it (`vm rm`, `host maintenance`,
  `ds unmount`, …) *before* it draws a plan or asks you to type a name; no `-y` gets past it,
  and the way through is the deliberate `protected rm`. Protection is a moref held under the
  vCenter it belongs to, so it survives a rename and never leaks across environments;
  `--all-envs` protects the same name in each vCenter that has it, one honest entry apiece.
  `protected list` audits what is off-limits and why — what the tool recognises on its own
  beside what you declared. It wears one loud identity, the shield: a bordered `PROTECTED`
  panel on a refusal, an inverted chip on the row and the page in the TUI, and the guarded
  verbs greyed in the actions pane. One library check drives both surfaces, so they cannot
  disagree.
- **Gallery** — a top-level section of the website that shows every CLI capture and every
  TUI capture at full size, so the whole tool can be browsed as pictures without hunting
  through the reference. Each is the same SVG the reference embeds, so it stays sharp at any
  width and never falls behind the code.
- **Live Screencasts** — a top-level section of the website that plays real sessions
  rather than showing pictures of them: two asciinema recordings, the TUI in a minute
  and the CLI in a minute, taken against the lab by `tools/screencasts.py` and replayed in
  the page by a vendored asciinema-player. Nothing is a video — it is the text the
  terminal received, sharp at any width and selectable while it plays. The recorder
  scripts every keystroke, so a recording is re-taken with a command when the screen it
  shows has changed, and it refuses a configuration holding any vCenter outside the lab
  domains, for the same reason the captures do. Tests hold the rest: a page cannot name
  a recording nobody made, a recording no page shows is an orphan, every one is taken at
  the one declared capture size, and none may carry an estate that is not a lab.

### Fixed
- **Expanded disks read the same on every datastore.** Pressing space on a datastore's VMs
  drew an NFS share's disks in an unreadable structure colour while a vSAN datastore's were
  fine — the same view, two looks. Every device now draws identically — label, size,
  datastore, path — with the datastore column measured across all of them so a long vSAN
  name no longer runs into the object path, an off-datastore device dimmed to a quiet but
  legible grey, and the ISO on a CD/DVD listed too, because a share that holds only an ISO
  is on the page because of it.
- **A mounted ISO on a shared datastore no longer claims to pin the VM.** The page printed
  "pins this VM to its host" for every connected CD; but an ISO on a datastore every host
  mounts travels with a vMotion and pins nothing. The warning is now shown only where it is
  true — a local datastore's ISO, a client device (pinned to whichever workstation has the
  console open), or a host's own drive.
- **A storage-policy name is shown in full when the row has the room.** A VM's disk policy
  was truncated at a fixed width even on a terminal wide enough to hold it; the policy and
  the datastore now show in full when there is room and give way only under pressure, the
  file path first.

## [0.3.17] — 2026-09-15

### Breaking

- **`--json` keys now track the vSphere API property and carry an explicit unit.** A payload
  is an automation input, so a developer who knows the API should recognise every field and
  never have to guess a unit. The keys are the source property, snake-cased, with the unit
  named where the property does not already carry it, and **no value is converted for
  readability** — there is no GB, GHz or `"7 days"` in a payload; that is the display's job,
  and the display is unchanged. About 100 keys across every `list` and `info` command moved:
  `capacity`→`capacity_bytes`, `free`→`free_bytes`, `used`→`used_percent`, `cpu`→`num_cpu`,
  `mem`→`memory_mb`, `uptime`→`uptime_seconds`, `memorySize`→`memory_size_bytes`,
  `guestMemoryUsage`→`guest_memory_usage_mb`, `overallCpuUsage`→`overall_cpu_usage_mhz`,
  the cluster memory rollups from GB to `_mb`, `runtime.powerState`→`power_state`,
  `guest`→`guest_full_name`, a snapshot's `age_days`→`create_time` (ISO 8601), and so on. A
  script reading an old key must move to the new one; the full mapping is the `BREAKING`
  list in `tests/test_json_contract.py`, the convention is written down in
  `design/cli.md §zcli_json`, and a guard test holds both surfaces to it.

### Added

- **`env report` — a whole-environment overview in one command.** One read-only pass over an
  environment — or several, with `-e a,b` or `--all-envs` — gathers what the per-object
  commands read and lays it out as one page: the counts, a **NEEDS ATTENTION** list, and a
  **CAPACITY & USAGE** roll-up. Attention is the point of it — triggered alarms, hosts not
  connected, non-green vSAN checks, datastores past 85%, snapshots older than a week, failed
  tasks — and every line carries *why*, not just a colour. `--json` returns the whole thing as
  a document (a single object for one environment, an array for several) in the API's units,
  for a dashboard or a cron; a spinner names the section it is reading, because the pass makes
  many round trips.
- **First-class vSAN: `vsan health`, `capacity`, `resync` and `disks`.** The Skyline health
  roll-up, the raw datastore capacity, what is still rebuilding, and every physical disk vSAN
  owns — OSA disk groups or ESA storage pools, from vSphere 7.0u3+ over the retroactive VMODL
  version. **`vsan health` names the failing checks under a not-green group, each with
  vCenter's reason**, rather than only a colour, and the cluster page and `cluster info` share
  the same summary so the two surfaces cannot disagree. `vsan capacity` breaks the usage down
  by object type and names what dedup and compression save against the physical figure;
  `vsan disks` draws the disk groups or pools as a tree, each disk with its operational
  status; and the cluster page's balance table expands (`b`) from the per-host summary to the
  individual disks. Read-only, and `--json` throughout.
- **`policy storage` — storage policies (SPBM), with CRUD.** The tool read a datastore
  file's policy in a column; it can now make and manage the policies themselves. Under
  `policy storage` rather than `policy`, leaving `policy compute` free for the compute
  policies vCenter also keeps. `policy storage list` and `policy storage get` show every
  requirement policy on the vCenter, its rules, and which are vCenter's own;
  `policy storage create NAME --vsan-ftt 0` makes a vSAN policy — the FTT=0 policy a
  single-node zPod's storage wants — with `--rule KEY=VALUE` reaching any other vSAN
  capability, each validated and typed against what vCenter declares rather than a
  hard-coded list. **`--tag CATEGORY:TAG`** makes a tag rule instead — which matches *any*
  datastore type (NFS, VMFS, vSAN), not only vSAN — creating the category and tag
  datastore-associable if they do not exist; a policy may carry vSAN rules and a tag rule
  together. Two guards are the point of it: a **system-created** policy (vCenter's
  own) is read but never written, so `update`/`rm` refuse it by name; and a policy **in
  use** is never deleted — `rm` refuses while any VM home or disk references it and names
  them, and `update`, which makes vCenter reapply the policy to everything on it, says how
  many that is and asks for the name typed back first. `policy storage vms NAME` answers the reverse
  of the policy column — which VMs a policy is on — deduplicated to the parent VM, with
  `--tree` expanding each to the home and the individual disks that sit on it, named by
  their file and the datastore they are on now, for reference. What references a policy is
  reported by VM everywhere now, as a bulleted list
  rather than a per-disk count, capped in the terminal and whole in `--json`. `--dry-run`
  and `--json` throughout.

### Changed

- **The detail sidebar is a fifth of the terminal, and sizes its own bar.** It was pinned at
  a fixed column count — too wide on a small terminal, too narrow on a large one — and is now
  `20%` between a sensible floor and ceiling. The usage bar it draws now measures itself
  against the pane rather than inheriting whatever view rendered last, which had left the bar
  huge and out of proportion after switching to another view and back to a host.
- **A detail-pane action names the whole chord.** The actions preview shows `x-u`, `x-i` and
  the rest — the full keystroke, not the trailing letter alone — and the `x` prefix is drawn
  in yellow, in the preview and in the pane's own title (`Actions · x`), so the chord that
  reaches an action is read rather than remembered.

### Fixed

- **A host vCenter cannot reach reads as down, not as merely parked.** `notResponding` and
  `disconnected` now win over the maintenance flag everywhere a host's state is drawn — the
  status column, the host page, and the explorer tree, which kept its own label path and drew
  only "(Maintenance Mode)" in orange for a host that was both notResponding *and* flagged for
  maintenance. The connection is the fact that matters: it is named, and drawn red.
- **The Tasks pane holds still under a storm of updates.** A host entering maintenance with
  many VMs fired many updates a second, and the pane repainted on each — flickering, and
  jumping the scrollbar up and down. Updates are coalesced to a steady repaint now, and the
  scroll position is held across one, so a long task list stays readable while it changes.
- **Detail `r` refreshes the figures, not just the object.** A reload re-read the object but
  from the same cache, so a host's LOAD stayed stale until the whole TUI was relaunched; the
  reload invalidates the cache first now, then re-reads.

- **The storage-policy side channel no longer breaks on its second use in one command.**
  The cached PBM manager was compared against a string sentinel with `!=`, which a warm
  cache answered by dereferencing the string's `_moId` — an `AttributeError`. It never
  showed because the datastore column asked for the manager once per command; the new
  `policy` verbs ask repeatedly. The sentinel is compared by identity now.

- **A VM's storage `maximum` no longer comes out smaller than the disks that make it up.**
  A thin disk's replica space is not reserved until it is written, so vCenter's ceiling
  counts a single copy — but the per-disk sum counts a thin FTT=1 disk at ×2. With a
  mirrored disk beside an un-mirrored one, the disks term (24&nbsp;GB) exceeded the ceiling
  (16.5&nbsp;GB), the remainder went negative, the swap and other-objects terms fell off it,
  and the line read `24 GB disks = 16.5 GB` — a total below its own first term. Where the
  replicated disks are the larger figure the ceiling is lifted to them plus the non-disk
  overhead, so nothing is dropped and the terms add up. Surfaced by the mixed-policy demo.

- **`vapp export` no longer drops a member's disk when two members number theirs the same.**
  A vApp leases every member's disks in one lease, and vCenter numbers them per VM — so two
  members each offer a `disk-0`. The export named both files the same, which is the same
  temp path: one download's cleanup deleted the file another was still packing, and the OVA
  came out a disk short or the run crashed on the missing file. Disk filenames are made
  unique per archive now, by lease position where a name would otherwise collide.

## [0.3.16] — 2026-09-04

### Added

- **`host settings set` sets several keys in one form.** `--set KEY=VALUE`, repeated,
  applies several advanced settings across a host or a whole cluster in one command:
  `--set Mem.ShareForceSalting=2 --set Mem.AllocGuestLargePage=1`. Each value is still
  typed and range-checked per key, each key is written and read back on its own (so a
  refusal names which one), the confirmation lists every change with the old values that
  put it back, and the dry run reads each key against every host first. The positional
  single-key form (`set REF KEY VALUE`) is unchanged; the two forms do not mix in one
  call. Pairs with the multi-term `--filter` above — set both, read both back.

- **`host settings list --filter` takes several comma-separated terms.** Auditing two
  specific keys across a cluster took two runs; now
  `-f "Mem.ShareForceSalting, Mem.AllocGuestLargePage"` lists both — a union of the terms,
  each still a substring or a glob, in the host's own order. A comma is safe because a
  setting key never contains one.

- **`vm export` transfers several disks at once, the way the vSphere Client does.**
  `--max-concurrent` (default 4) overlaps the disks of a multi-disk VM — where a
  per-connection QoS cap makes one stream slower than several, that is a real win; it is
  bounded by the disk count, so a single-disk VM is unaffected. The progress display is
  now a global bar with a child bar per file when there is more than one, each showing the
  same percentage / size / speed. There is **no resume**, and cannot be: the NFC export
  endpoint ignores HTTP Range and streams each disk whole from the start, the lease that
  names the URLs is single-use, and a live VM has no immutable point to resume against —
  an interrupted export starts over. On the OVA form, `--max-concurrent` disks are staged
  to temp at once, so the extra local space scales with it; the OVF-directory form still
  needs none.

- **`vm import` and `vm import-spec` — the direct counterpart of `vm export`.**
  `vm import <ova>` takes a path or an `http(s)://` URL straight and leaves a VM (not a
  template, the way `template sync` does), auto-selecting placement where there is one
  candidate; `--spec`, `--network SRC=DST`, `--props k=v`, `--disk-mode`, `--as-template`
  and `--power-on` steer it. `vm import-spec <ova>` prints a JSON placement skeleton — the
  entity name, the disk provisioning, a slot per declared network and every configurable
  property with its default — the shape govc's `import.spec` prints, edited and fed back
  with `--spec`. It reads the OVA and touches no vCenter, so it runs against a URL with
  nothing registered.

- **`vm export` gained vCenter's three advanced checkboxes**, all off by default as they
  are in the vSphere Client: `--include-bios-uuid`, `--include-mac` and
  `--include-extra-config`. Without them an OVA is a clean machine to copy — copies
  sharing a BIOS UUID or a MAC is the classic way two of them fight.

### Fixed

- **Ctrl+C during an export stops cleanly.** Interrupting a parallel export left the
  command hung — the download workers were parked in socket reads that never returned, and
  the thread pool's own shutdown waited on them, so a second Ctrl+C escaped as a
  `KeyboardInterrupt` traceback out of the interpreter's thread shutdown. The workers are
  daemon threads now, so a stuck read can never hold the process open; the main thread
  waits on them interruptibly, and on Ctrl+C the lease is aborted (which drops the
  connections and frees the reads) and the cancel flag stops any worker between chunks. The
  interrupt is reported as the tool's own `aborted` (exit 6) with the lease released and
  the partial archive removed, rather than the shell's bare 130. Everything the run wrote
  is cleaned up now, not just the archive — the per-disk temp files beside an OVA (which an
  abandoned worker left behind) and, for an OVF directory export, the descriptor, manifest,
  disk files and the directory itself when the run created it — so an interrupted export
  leaves nothing useless on disk. A pre-existing archive or directory is never touched.

- **A long export no longer loses its lease.** The keepalive that stops vCenter dropping
  the transfer was tied to the data: it ticked once per megabyte and went silent exactly
  when the transfer stalled — a slow stream, or the minutes spent packing a large disk
  into the archive — which is when the 300-second idle timeout fires on a big VM. It is
  now the importer's own daemon thread, ticking every 10 seconds whatever the transfer is
  doing, and the download loop no longer pays a round trip per megabyte.

- **The export progress display reads right on a multi-disk VM.** Some hosts stream a disk
  with no `Content-Length`, so a byte-based bar sat at 0 the whole export and a *finished*
  disk still showed 0% — worse, the global bar could read a false 100% while gigabytes were
  still moving. The global bar is now weighted by files: it climbs as disks finish and
  reaches 100 only when the last does. A finished disk reads 100% and turns green whether
  or not its size was known; one still streaming with no declared size pulses in blue
  rather than sitting at a false 0; and one not yet started reads `in queue` on a static
  bar, the wave reserved for a disk that is actually moving. The child bars are drawn in
  the lease's disk order — disk-0, disk-1, …, nvram — however the concurrent transfers
  race, inset under the global one, with the percent / size / speed columns right-aligned
  at a fixed width so they no longer jitter as the numbers change; the global row carries
  the elapsed clock (`hh:mm:ss`) in blue. A compact line above the bars states the run —
  the form, the parallelism, whether mounted media travels, and any advanced option that
  is on — and the summary below reads the size, the elapsed time and the `~MB/s` average
  over the whole export.

- **`vm snapshot tree <vm>` on a VM with no snapshots says so again.** The named form of
  the empty answer printed "`zbox-36 has snapshots`" — it had dropped its "no", inverting
  the answer exactly for the VM somebody asked about, while the estate-wide form said the
  opposite. Reported from the lab; a test now pins the sentence.

## [0.3.15] — 2026-08-31

### Added

- **Protection is visible before it refuses.** A protected VM — this session's own
  vCenter, a Broadcom/VMware management appliance recognised from its OVF stamp, or any
  VM whose guest OS is Photon (the appliance OS the unstamped VCF services runtime VMs
  run on; nobody deploys bare Photon as a workload) — now
  says so everywhere, not only in `vm protected` and in the refusal after the fact. Its
  page leads the flags row with `PROTECTED · <product>`, on the TUI detail page and in
  `vm info` alike; the actions pane greys the guarded verbs with `protected` beside them,
  and they run nothing — not on Enter, not on their accelerator; and the CLI refuses
  before the ceremony: `vm rm`, `vm off`, `vm reset` and `vm upgrade-hw` on a protected
  target are blocked before the plan is drawn or a confirmation asked, the way the
  snapshot writes already were. The guard also covers the reconfigures that reach the
  same place with a smaller keystroke — `vm disk grow` and the `vm net` edits (move,
  connect, disconnect), with `grow disk` and `modify NIC connection` greyed on the pane.
  The chip and the pane read the OVF stamp the listing already collects, so saying
  "protected" costs no extra call.

### Fixed

- **The CLI's vmrc link logs you in now, like the TUI's always did.** The link
  authenticates by cloning the session that issued it, and the CLI's orderly logout at
  process exit killed the ticket before it could be pasted — so VMware Remote Console
  fell back to prompting for credentials. A session that issued a console ticket is now
  left for vCenter's idle timeout instead of being logged out. `vm console` also grew
  `--open-vmrc`, which hands the link straight to VMware Remote Console the way the
  TUI's console pane does on `v`, and `--open-vcenter` (the old `--open`, kept as an
  alias) for the vSphere Client page; without `--open-vmrc` the command states the
  caveat — the link is single use, paste it promptly.

- **The explorer's Networks lens draws a standard portgroup under every host that runs
  it.** vCenter folds the per-host copies of a same-named standard portgroup into one
  network object with a single switch back-reference, and the lens placed the portgroup by
  that reference — under the first host's copy of the switch only, while `ls --tree`,
  `network list --tree` and the TUI's network view all showed it on every host it is on.
  The lens now places portgroups through the same matcher those three share, so all four
  surfaces agree.

## [0.3.14] — 2026-08-30

### Added

- **`vm protected` — the audit of what the tool refuses to touch, and a website page for
  it.** The guard that refuses impacting actions on management appliances is only
  trustworthy if you can see what it covers, so this lists them: the vCenter this session
  connects through, and every Broadcom/VMware management appliance in the inventory — a
  second vCenter, an NSX or SDDC manager, a VCF Operations or Aria node — each with the
  product it was recognised from. It reads the estate the same way the guard decides one
  VM (`serves_this_session` and the OVF product stamp), so the list cannot promise a
  protection the guard does not keep. `--json`, and `-e "a, b"` / `--all-envs` to ask it of
  several vCenters at once. The new **Protected** page on the website states the two-tier
  rule, what is refused versus what stays open, and shows the command against a real estate.

- **`vm snapshot revert` — the verb that was deliberately left out, added deliberately, and
  guarded hardest of the three.** `create` and `rm` were survivable; reverting is not — it
  rolls a VM back to a snapshot and discards everything written since, with no undo. So it
  is the most guarded command in the tool: it resolves the node by id, path, or a unique
  name (the same `find_snapshot` `rm` uses); `--dry-run` names the target and the power
  state it would land in and changes nothing; and it makes you type the snapshot's name, not
  a `y`, before it runs. A whole snapshot lifecycle — create, revert by id and by name,
  verify where `current` lands, remove — is exercised live against a VM the suite builds for
  it and tears down, so nothing carrying a workload is touched.

- **A `Dockerfile`.** A two-stage build installs the tool into a venv and copies it onto a
  small, non-root Alpine runtime — a ~93 MB image whose entrypoint is the CLI. It reads the
  one mount that matters, the configuration: `ZCLI_VSPHERE_CONFIG_DIR` points at `/config`,
  so `-v <your config dir>:/config` brings every registered vCenter with it. `config path`
  prints where the store actually is — `XDG_CONFIG_HOME` moves it off the platform default,
  macOS included — and the encrypted store and its key travel
  together. Mount it read-only to browse, writable to let `env add` persist. Kept small on
  purpose: a musl base rather than Debian, build tools confined to the builder stage, and
  the venv built with `uv` — the tool the project uses everywhere else — which leaves no
  pip in it and no cached bytecode. It declares `COLORTERM=truecolor` so the theme renders
  in full colour rather than the sixteen an unset one under `docker -t` quantises it to. A
  `.dockerignore` keeps the history and the generated site out of the build context.

### Changed

- **The snapshot id is on the VM's own page and in `vm info -s snapshots`, not only in
  `snapshot tree`.** The detail page and the `-s snapshots` section drew the tree — names,
  ages, sizes — but not the id `rm` and `revert` take, so reading a snapshot where you look
  at the VM still meant a second command to find the id. It sits beside each node now, the
  same bare number in the same identifier colour the tree uses; one shared renderer draws
  all three, so they cannot drift.

- **`vm snapshot tree` prints each node's id, so a snapshot is one copy-paste from `rm`.**
  The tree drew the names and the shape but not the id that `rm` and `info` actually take,
  so pinning down a node meant knowing an id the tree never showed — or trusting a name that
  vSphere does not guarantee is unique. Every row now carries its id in a column of its own,
  in the cyan the tool draws identifiers in: read `first-with-mem` off the tree as `2` and
  `vm snapshot rm <vm> 2` removes exactly that one. The id is printed **bare**, not `#2`, so
  it pastes straight into a shell — `#` opens a comment, and `rm <vm> #2` would lose its
  argument — though `#2` is still accepted if you quote it. A unique name still works too;
  the id is the answer where it does not.

- **`vm snapshot info` shows the whole tree with ids, and its `--json` carries `id`, `path`
  and `parent_id`.** The page was a single node's facts; it now draws the same tree `tree`
  does, marks where the node sits in it, and names the parent by id — so the reads all speak
  the same identifier. The three new `--json` keys are now under the recorded contract: the
  demo fixture carries one snapshot tree (on `zbox-03`), and `tools/json_shots.py` freezes
  the clock to the fixture's own `_NOW` while capturing so `age_days`, the one field measured
  from now, records a fixed number instead of gaining one a night. `snapshot list`, `tree`
  and `info` are recorded in `tests/__json__`, and the `rm`/`revert` dry-run plans, which
  had no fixture to run against, now sweep against that tree.

- **The flat Networks view nests a standard portgroup under every host it is on.** A
  standard portgroup listed flat, with only vCenter's aggregate host count to say where it
  was — a `vSwitch0` that exists once on each of three hosts read as a single row saying
  `HOSTS 3`, and which three it was you could not tell. The view groups three deep now:
  distributed switches with their portgroups, then each host with its standard vSwitches
  and the portgroups on those, by the same indentation the explorer uses. A portgroup that
  really is on three hosts is drawn under each of them — placed by each switch's own
  portgroup list, not the one back-reference vCenter folds the copies onto — so the count
  and the placement finally agree and name the hosts instead of just counting them.

- **The Ctrl+K palette lists Virtual Machines last, not first.** The order runs from the
  infrastructure down to the workload — clusters, hosts, datastores, networks, vApps,
  templates, then VMs — because a VM-heavy estate put a wall of virtual machines at the top
  of the pane and pushed the handful of clusters and hosts an operator is usually reaching
  for off the first screen. The same order is shared with the Advanced Search grouping and
  the related-objects list, so all three read the same way; one consequence is that a VM's
  first related object is now the cluster it sits in rather than the host it runs on.

- **Standard vSwitches moved out of the Hosts & Clusters lens and under their host in the
  Networks lens.** A host in the explorer's Hosts & Clusters lens was expandable, and what
  it opened onto was its standard vSwitches — which read as though a switch were something a
  host contains the way a cluster contains hosts. A host is a leaf there now. The per-host
  switches are a networking concern, so the Networks lens grows the compute path to reach
  them — cluster, host, then the host's vSwitches and their portgroups — and the three
  `vSwitch0`s of a three-host cluster read as one under each host rather than as three
  identical rows under nothing. Distributed switches, which are the datacenter's, stay where
  they were, listed with their portgroups under them; the flat Networks view's handling of a
  per-host standard portgroup — drawn under every host it is on — is the entry above.

- **The agent skill moved to `SKILL.md` at the repository root**, out of
  `.claude/skills/zcli-vsphere/`. A skill whose whole job is to tell an agent how to drive
  the CLI does not belong in one vendor's folder; it now sits beside `AGENTS.md` — that file
  for an agent working *on* the repository, this one for an agent *using* it. Still
  generated by `tools/agent_skill.py` from the command tree, still held current by the
  release test.

- **The Ctrl+K palette gives each match column its own width, and drops the vCPU count.**
  Every column was drawn at one shared width, which truncated a VM's guest OS: "Debian
  GNU/Linux 12" lost its "12" and the vCPU count in the next column read as the version —
  "Debian GNU/Linux 2". Columns now render at their declared width, and the pane shows the
  fields that say *which* object a match is: a VM lists power, guest OS and IP address — the
  IP being the very thing a search off a firewall log matched — and a template lists guest,
  memory and size. The vCPU count, which identifies nothing in a find pane, is gone from it.

### Removed

- **`--non-interactive` is gone; `-y` is the only thing that skips a confirmation.** The
  flag was a second way to authorise a destructive command — it implied `-y`, so
  `--non-interactive vm rm <vm>` destroyed unattended, which is exactly the reflex a
  confirmation exists to catch, and the flag the agent skill told you to pass on every
  command. Two ways to skip a confirmation is one too many. Now: reads never prompt (so
  automation needs nothing for them), and a command that changes something asks first
  unless you pass `-y` — the single, explicit "I mean it". A script that used
  `--non-interactive` fails loudly on the unknown option rather than silently doing the
  thing; add `-y` to the command that writes.

### Fixed

- **A malformed esxcli option name is refused, not serialized into broken request XML.** An
  option's value was XML-escaped, but its *name* was interpolated raw into the tag around it
  — `<name>value</name>` — so a flag like `--a><b` produced malformed XML rather than a clear
  error. The name is now validated: letters and digits, as a real esxcli option is, else a
  usage error. Hardening rather than a hole — the caller already has esxcli, so it buys no
  access; a clear "that is not an option name" just beats a confusing fault.

- **A host in the Networks lens reads `—` for HOSTS and VMS, not `0` and its own VM count.**
  The lens draws host → switch → portgroup, so a host is a parent row rendered through the
  network columns — and those columns count a *network's* hosts and VMs. On a host neither
  applies: `esxi11` read `HOSTS 0` (it is not "on" any host) and a VM count that means "VMs
  on this network" everywhere else on the page. Both now read `—`, the way the CLI already
  normalises its parent rows, and the way the tool draws every other not-applicable cell.

- **A password passed as a flag is redacted from the log, space form included.** The command
  line is logged verbatim as the first record of every run, and the redaction — written for
  `key=value` protocol dumps — caught `--password=secret` but not `--password secret`, the
  form an operator actually types, nor esxcli's own `-p secret` in a passthrough. Those went
  to the always-on log in clear, in the one file the tool tells people is safe to paste. The
  flag forms are now scrubbed too; `--password-stdin`, which carries no value, and a token
  that merely contains `-p` are left intact.

- **`host esxcli --dry-run` over a cluster refuses a change instead of printing a plan for
  it.** A change verb may name only one host, and the real command refuses a cluster with
  exit 2 — but the dry run returned its plan *before* that refusal, so `--dry-run host esxcli
  <cluster> -- system syslog reload` printed a tidy plan and exited 0 for an operation the
  tool will not run: the exact contradiction the dry-run sweep exists to catch. The refusal
  now comes first, decided on the host count alone so it needs no round trip to a fixture
  that has no esxcli; a single host still prints its plan. In the same pass, `--dry-run` on a
  **read** (`get`/`list`) stops before the host too — it named the call and then fanned out
  and ran it live, the one exception to the flag's promise that it does not touch what it is
  pointed at.

- **Every tree draws a standard portgroup under every host it is on, not just the first —
  `network list --tree`, `ls --tree` and the explorer.** A standard switch exists per host,
  and vSphere folds the per-host copies of a portgroup into one network object; the trees
  matched that object to a switch by the single back-reference `objects` had picked — one
  host's — so `lab-isolated`, present on three hosts and counted `HOSTS 3`, appeared under
  only `esxi11`'s `vSwitch-lab`. The three trees now share one matcher
  (`switches.portgroup_children`), which matches a standard portgroup by switch name and
  host, so it appears under all three and the placement agrees with the count and with the
  TUI's network lens. `ls --tree` also stops listing a portgroup a second time flat in the
  network folder once it is drawn under its switch.

- **Impacting actions on a management appliance are refused outright — including
  `snapshot revert` and `rm`, which had no such guard.** The refusal that already stopped a
  power-off or destroy of the vCenter this session connects through — the one refusal `-y`
  cannot skip, because the request and the appliance carrying it out are the same one — now
  covers `snapshot revert` and `snapshot rm` too (a revert of the running vCenter's own VM
  discards its disks mid-session, worse than the reset that was already guarded), and
  extends to **any** Broadcom/VMware management appliance in the inventory: a second
  vCenter, an NSX or SDDC manager, an Aria node. They are recognised from the OVF product
  they were deployed with — vendor and product name together, not the VM's display name —
  so a reflex `revert`, `off`, `reset`, `destroy` or hardware upgrade on the control plane
  is stopped rather than left to a confirmation a script skips. Reads are untouched, and
  `snapshot create` is deliberately allowed — a snapshot before you touch an appliance is
  the safety net, not the hazard. The way through, when it is deliberate, is the vSphere
  Client or the appliance's own lifecycle tooling.

- **A snapshot whose name contains a slash resolves, and confirms by its real name.** `rm`
  and `revert` recovered the name to type by splitting the path on `/` — but vCenter's own
  default name is `VM Snapshot 8/20/2026, 4:33:39 PM`, so the split handed back
  `2026, 4:33:39 PM`, which is not the name and which nothing would ever confirm; the same
  split kept `find_snapshot` from matching such a name at all. Both now read the node's own
  name. `find_snapshot`'s ambiguity and not-found messages print ids bare too, so the fix
  they suggest is one you can paste, and `info` gained the id and path forms `rm` and
  `revert` already took — an id read off its own tree resolves there now.

- **A host's advanced settings show every non-default value, not the first dozen.** The
  page capped the list at twelve and named the command for the rest, which on a host with
  fifteen changed settings read as a host with twelve. It shows all of them now — every
  setting that differs from what ESXi ships, each beside the default it moved from — and the
  section heading says as much, `non default values` muted beside it. The whole catalogue,
  with ranges and summaries, is still `host settings list`.

- **The object inspector opens a standard vSwitch through its host, instead of failing to
  load.** A standard vSwitch has no managed object — vSphere keeps it as a data object
  inside its host's configuration — so the inspector, which reads VMODL managed objects,
  had nothing to open and showed a bare "no object on this row" that read as a defect. It
  now inspects the host and lands the cursor on `config.network.vswitch`, where the switch
  and its siblings actually live: the header names the host, the path names what you came
  to see. Where the host cannot be read (an account without the privilege) it falls back to
  explaining what a standard vSwitch is and where to find it.

### Testing

- **The snapshot lifecycle tests assert ownership before they destroy, and the esxcli
  cluster-refusal is behind the mutating gate.** The snapshot create/rm/revert tests built a
  run-prefixed VM but leaned on that prefix rather than calling `assert_ours` before the
  removals, which is the guard the rest of the live tier runs immediately before anything
  destructive; they call it now. And the test that fires a change verb at a whole cluster to
  prove it is refused — which rests entirely on that refusal holding — is marked `@mutating`,
  so it runs behind the same gate as the tests that actually write.
- **Revert's power-state promise is tested for the one case that could disagree.** A snapshot
  taken of a *running* VM without `--memory` is the case where "comes back running" and
  "comes back powered off" could part ways; a live test now takes exactly that snapshot and
  asserts the VM lands where the dry run said it would.
- **The performance probe refuses a command that is not read-only.** `tools/perf_probe.py`
  runs its pass against a real lab, one process per command, so a mutating entry would change
  it; it is gated by the same allow-list the capture tool uses, and the committed pass is
  checked to pass it.

## [0.3.13] — 2026-08-29

### Fixed

- **A VM's storage maximum counted every disk at the home policy's replica factor.** A VM
  whose home policy mirrors (FTT=1, ×2) but that carries a disk on FTT=0 had that
  un-mirrored disk charged for a second copy it does not keep — the projected maximum read
  `16 GB × 2 copies` where it should have been `8 GB × 2 + 8 GB × 1`. The maximum is summed
  per disk now, from each disk's own SPBM policy, and reads `mixed policies` where they
  differ; the measured figures were always right, it was only the projection that was not.
  The disk list on the same page names each disk's policy in its own column, so `mixed
  policies` points at something a reader can see — which disk is on which.

### Added

- **`datastore files list` shows the storage policy behind each file.** On vSAN the
  policy is the whole point of a folder — two disks of one VM can be mirrored and left
  with no redundancy, and a file browser shows them identically. The SPBM policy is joined
  on as the last column: one read of the datastore, one call to SPBM, and every disk (and,
  at the root, every VM home) carries the policy behind it. It is a field in `--json`
  (`storage_policy`, `null` where none is known), so "every disk on a policy it should not
  be" is a `jq` filter. Best-effort by design — a vCenter without SPBM, or an account
  without the privilege, leaves the column off rather than failing the listing.

## [0.3.12] — 2026-08-29

### Added

- **`host esxcli` — a host's esxcli, over the SOAP API, without an ssh session.** Every
  esxcli command is a method on the host, dispatched through the same connection the rest
  of the tool uses, so it answers on a host with ssh disabled and reads every host in a
  cluster in one line: `host esxcli mgmt-domain-cl01 -- network ip interface ipv4 get`.
  The command after `--` is handed to esxcli verbatim, its own `--options` included. A
  `get`/`list` fans out over a host, a cluster, a glob or a comma-list; any other verb may
  change the host, so it names exactly one, is confirmed first, and takes `--dry-run`.
  Stopping short of a command — `host esxcli esxi11`, or `… -- network` — lists the
  namespaces and commands under it the way the shell's own esxcli does, read from the
  host's command tree, so a command can be found without knowing it in advance. Output
  follows what fits: a narrow `list` is a table, but a wide one — `storage core device
  list` is forty-four fields — is laid out as a block per record, each led by its id, so
  nothing is truncated, which is the choice esxcli itself makes. When a command fails, the
  reason shown is the one the host's own esxcli prints — "No BMC Device found", "must be
  specified by --volume-label" — read from the fault detail rather than the unlocalised
  `EsxCLI.CLIFault.summary` key vCenter puts in its place. The
  reflection types this pyVmomi wheel does not ship are registered at first use and pinned
  by a live test, and the call is absent from the `--json` and call-budget recordings for
  the reason `host ssh` is — it is a live round trip the recorded estate cannot replay.

### Fixed

- **`--dry-run vm move` moved.** The one mutating command whose body never read the
  flag: it resolved its targets, waited on the task and reported "moved" — found against
  a real lab, where it storage-migrated a powered-off VM the dry run was only meant to
  plan. It prints the plan and stops now, and the sweep that proves every dry run covers
  it — the sweep derives its list from exactly the read that was missing, which is why
  nothing could have caught the absence until the read existed.

### Breaking

- **`vm info --json`: five `guestinfo.*` keys left `sections.ovf-properties`.** The
  section is keyed by the VM's own OVF property names, and the re-recorded estate's
  zbox-35 no longer carries them. Declared in `tests/test_json_contract.py`; a script
  reading one of these keys was reading estate data, not schema — but it breaks all the
  same, so it is named here.

### Changed

- **The recorded estate follows the lab, and `ds-rm-plan` is a live picture again.**
  `zbox-42` moved off NFS-02 (the one move that empties a share without touching a
  running VM or the template), the estate was re-recorded, every snapshot retaken
  against it, and the removal-plan capture — pinned to a previous take since 0.3.10 —
  now shows a plan the lab can actually offer, with NFS-02 as its subject everywhere
  the documentation names one.

## [0.3.11] — 2026-08-29

### Changed

- **Every batched read stops paying the container-view tax.** A `collect` spent three
  round trips where one carried the answer — create a view, retrieve, destroy it — and
  against the lab that trio was 69 of `find`'s 73 round trips. Views are now created
  once per scope and kept for the session (they track membership on the server, so a
  reused view answers with today's objects), cleared on relogin because they die with
  the login that made them. Measured on `zcli-qa`: `find` 73 → 40 round trips and
  1314 → 758 ms on the wire, `ls /` and `related` the same, `host info` 40 → 27,
  every listing down a third — with the payloads, the pictures and the call budget
  byte-identical.

- **The `info` pages read each property once, on both surfaces.** The detail pane has
  seeded a read-once wrapper since it was built; `vm info` never did, and fetched
  `VirtualMachine.config` eight separate times over the wire for one render. The
  prefetch table moved to `pageview.py` — one table, both surfaces — and every CLI
  `info` command now seeds it. Measured: `vm info` 30 → 16 round trips, 696 → 443 ms.
- **A run's goodbye stopped re-asking who it was saying goodbye to.** pyVim's
  `Disconnect` fetches the vCenter's content in order to find the session manager — a
  round trip spent retrieving a pointer the process had held since connect. A session
  now logs out through the content in hand: one round trip less on every single command.
- **The whole-inventory walks ask once, not once per type.** `find`, `ls` and `related`
  each walked the types one collector call at a time — `related` paid its whole bill
  inside name resolution before its own code ran. One multi-type view and one
  `RetrievePropertiesEx` now carry the prime. Against the lab, with everything above:
  `find` 73 → 27 round trips and 1314 → 610 ms on the wire, `related` 73 → 27 and
  1468 → 565 ms, `vm info` 38 → 16 and 822 → 443 ms, every listing roughly halved —
  payloads, pictures and recorded budgets identical throughout.

### Added

- **The key rules have a design file, and the bindings stopped being writable by hand.**
  `design/keys.md` is the fourth design file: the four kinds of key, the context
  exceptions each with its reason, and no binding tables — `tools/keymap.py` walks every
  binding out of the code, and a guard fails when the exceptions in the doc and the code
  disagree. The hand-written shortcuts document it replaces claimed to be checked against
  the code and did not mention the `Q` that quits the app.
- **The website has a keyboard page, and it cannot fall behind the app.** Every binding
  on it is walked out of the code by `tools/keymap.py` at build time — the global keys,
  the navigation gestures, the context exceptions and everything behind `x` — and a
  parity test fails when the page stops matching what the app binds. The rules the
  tables obey live in `design/keys.md`.
- **What every command costs is now recorded, and asking more fails the build.**
  `tools/call_shots.py` counts the questions each read-only command asks of the inventory
  layer against the recorded estate, committed to `tests/__calls__/` the way the `--json`
  payloads are; `tools/call_drift.py` reports beside the pictures and payloads on every
  run, and an undeclared rise since the last release fails the suite. The first recording
  already named a finding: `ls --tree` asks 370 questions for one tree.
- **The rules the project holds itself to are a generated ledger, checked both ways.**
  `tools/rules.py` walks every guard test and the rule it enforces into `docs/rules.html`,
  and a test fails when the page falls behind the tests — so a rule cannot be quietly
  dropped, nor a page claim one the code no longer keeps.
- **The coverage claim is a ledger that can only shrink.** `tests/test_coverage_ledger.py`
  lists every command the live tier does not run, each with its reason; a command that
  stops being run live fails the suite unless it is excused here, and the list is written
  so an entry can be removed but not silently added.

## [0.3.10] — 2026-08-28

### Changed

- **A release changes four files on the website, not ninety.** The version was written into
  every page's masthead and the navigation rail into every page's markup, so cutting a
  release rewrote all ninety files by a line or two each — and a diff that touches
  everything hides the change actually made. Both are chrome, identical on every page, and
  both now live in the one asset every page already loads: the version in
  `assets/site.css` (as the test counts beside it already did) and the rail in
  `assets/nav.js`, with the browser marking the active entry from `<body data-page>`.
  Measured by bumping the version, adding a changelog section, rebuilding and comparing
  hashes: `site.css`, `nav.js` when a page is added, `search-index.js`, the changelog page
  itself, and the one-file bundle — which carries everything inline because a published
  artifact cannot ask for a second file.

## [0.3.9] — 2026-08-28

### Added

- **`vm snapshot create` and `vm snapshot rm`.** This namespace read snapshots and would not
  touch them, and the line has moved rather than disappeared: a snapshot taken by mistake
  costs disk, one removed by mistake costs the ability to go back, and one *reverted* by
  mistake costs everything written since it was taken. So `create` is an ordinary command,
  `rm` is a guarded one, and **there is still no `revert`**.
  - `create` takes `--memory` (writes the guest's RAM beside its disks, and needs the VM
    running) and `--quiesce` (asks Tools to still the filesystems, and needs Tools). Both
    are **refused** rather than quietly downgraded when their precondition is missing — a
    crash-consistent copy wearing the name `quiesced` is worse than an error.
  - **A name is not an identifier.** vSphere allows two snapshots of one VM to share a name,
    including two children of the same parent, so `rm` resolves by **id** (`#7`, unique and
    stable), by **path** (`/before the upgrade/after the upgrade`, which is what the tree
    prints), or by name — and a name matching more than one node is refused with every
    candidate's id rather than resolved by taking the first. That is the difference between
    a command and an accident.
  - Before anything goes, `rm` draws what would go and says the two things a `y/N` cannot
    carry: that snapshots below the target survive and are re-parented, and whether the node
    named is the one the VM would otherwise revert to. The name is then typed, as `vapp rm`
    asks. `--children` is a separate instruction and lists every node in the subtree;
    `--dry-run` prints the plan and stops.
  - The website has a page for it: [A snapshot before you change
    something](https://zcli-vsphere.tsugliani.fr/uc-snapshot.html).

### Fixed

- **`vapp ip` had never worked.** It sent the word a person types — `fixed`, `dhcp` — where
  vSphere's enum wants `fixedPolicy`, `dhcpPolicy`, so every invocation came back *A
  specified parameter was not correct: ipAssignment.ipAllocationPolicy* and no policy was
  ever set. The typed spelling stays short, because `--policy fixedPolicy` is vSphere's
  noise rather than yours, and the API's own spelling is accepted too — a value copied out
  of the documentation should not be a usage error.
- **`vapp clone` had never worked either.** `vim.vApp.CloneSpec` is not
  `VirtualMachineCloneSpec`: its `location` **is** the datastore rather than a
  `RelocateSpec`, so the command raised `TypeError: For "location" expected type
  vim.Datastore` before a single call left the machine. It clones to the source's own
  datastore now, and an *empty* vApp — which is on no datastore, and for which vCenter
  requires one — is told which flag answers that rather than raising about a field nobody
  named.

### Testing

- **The cheap half of the coverage gap is closed: 15 commands nothing ran, down to 6.**
  `vapp props list · set`, `vapp ip`, `vapp clone`, `vm props list · set` and `vm guest
  info` are all live now, against objects the run already builds — and two of them were
  broken, which is the argument for running a command rather than reading it. `config macro
  add · list · rm` are unit tests, including the one that proves a macro that cannot be
  typed is refused when it is *saved* rather than at 3am. `template unsync` runs as a
  command at the end of the export round trip, where the teardown used to destroy the
  object directly.
- **`vm net set` is driven as the command, not only as the library call.** The live test
  moved a NIC through `ops.set_network`, and that is a different claim: the argument
  parsing, the name resolution and the backing chosen from the target's type all sit
  between what somebody types and what the library does. It runs `vm net add`, `vm net
  list` and `vm net set` now, and checks that a portgroup this vCenter does not have is a
  refusal rather than a reconfigure.
- **Every command that changes an estate is now run against one.** The band that had only
  unit tests — five `vapp` power verbs, `vm reset · restart · shutdown`, `vm hw upgrade`,
  `vm disk grow`, `vm keys`, `vm guest set · set-all · delete` — is empty. Each test builds
  its own VM or vApp rather than borrowing a fixture, because power state is the thing under
  test and a machine handed on suspended is a machine the next test cannot trust. The
  refusals are asserted beside the successes: a guest shutdown without Tools, a hardware
  upgrade on a running VM, a disk asked to shrink, a keystroke sequence that cannot be
  encoded. **106 of 142 commands are now proven against a real vCenter**, and the 30 that
  remain unit-only are all reads.
- The six that remain are named and reasoned: five `host service`/`maintenance` verbs that
  act on a machine the suite does not own, and `vm snapshot info`, which needs a snapshot
  this tool deliberately cannot take.

## [0.3.8] — 2026-08-28

### Added

- **The website has a page for the export loop**: [A VM out to an OVA, and back
  again](https://zcli-vsphere.tsugliani.fr/uc-export.html) — what an export
  carries, what `--no-images` leaves behind and why emptying the drive is the half that is
  not obvious, and the catalogue on the other side. Both plans are captured from the lab.
- **`vm export --no-images` leaves out what is mounted in a drive, and nothing else** —
  the ISO in a CD-ROM, the image in a floppy. ovftool spells it
  `--noImageFiles` and govc spells it `-i=false`, which is its default; here the default is
  ovftool's — what the machine had is what the archive carries — and this is the opt-out.
  A golden image with an installer still in the drive was packing that installer into every
  export, and then into every VM deployed from it: one template in the lab was carrying a
  918 MB appliance OVA in its CD-ROM, materialised beside it as `_deviceImage-0.iso` on
  each import and packed back in on each export.
  - It is more than skipping the download. A drive whose image is missing from the archive
    is exactly what the descriptor calls `vmware.cdrom.iso` with nothing to point at, and
    vCenter resolves that on import to the *source&#x27;s* datastore path — the
    `_deviceImage-0.iso was not found` this release opens with. So the drive is emptied in
    the descriptor too, and the OVA comes out the shape an appliance one is: disk, `.ovf`,
    `.mf`, and a client-device drive.
  - **NVRAM is never dropped, by this flag or any other.** On a UEFI machine that file is
    the firmware state — boot entries, boot order, Secure Boot keys — and a VM that arrives
    without it does not boot. The rule is written the safe way round: the flag names the
    two suffixes it may leave out, so a disk, an NVRAM, or a file kind the code has never
    seen ends up in the archive rather than missing from it.

- **`vm export` takes a template as well as a VM.** A template on a vCenter is a
  `VirtualMachine` with a flag set — `ExportVm` works on one, and a golden image is what
  most people actually want an OVA *of*. `vm export latest` answered *no object named
  "latest"*, and offered the nearest VM name, while the template sat in the same folder.
  - Which turned up a third kind of file the export had been dropping: a VM's **NVRAM**.
    It arrives on the lease beside the disks and the ISO, and the descriptor references it
    as `<vmw:ExtraConfig vmw:key="nvram" vmw:value="ovf:/file/file3"/>` — so an EFI VM
    exported before this release named a file the archive did not contain. Every device
    file the lease offers is transferred now, whatever kind it is.

### Fixed

- **A vApp export wrote `capacity="0"` for every disk but one.** The single-VM fix did not
  cover the vApp case, because the lease names its files differently:
  `/vm-320/ParaVirtualSCSIController0:0` for a VM and
  `/resgroup-v368/vm-370/VirtualLsiLogicController0:0` for a member of a vApp. Reading the
  first segment gave `resgroup-v368` for every member, matched nothing, and fell back to the
  first member's disks — so the second one, which that member does not have, went out as
  zero. The moref is now looked for **among the members**, last segment first, which is
  right for either shape and for a vApp inside a vApp; a key that matches nothing falls back
  to position *and says so in the log* rather than quietly sizing a disk wrongly.
  - Found by the new live test on its first run — a two-member vApp built with **different**
    disk sizes, so a mapping that is off by one shows up as a swapped pair rather than as
    nothing at all.
- **Mounting a share a host already has, under its own name, was reported as a failure.**
  vCenter has two faults for it and only one was handled: `AlreadyExists` for *this share
  under another name*, which was answered with `already mounted`, and `DuplicateName` for
  *this name*, which fell through to the generic handler and came out as *The name 'NFS-05'
  already exists* on a host where nothing was wrong. Both now answer `already mounted` when
  the name belongs to the same server and path — and a name taken by a **different** share
  stays a failure, naming the share that has it, because being told your mount is fine when
  another one is there is worse than being told nothing.
- **A failed export no longer leaves a finished-looking OVA.** The archive is opened before
  the first disk is read, so a transfer that died half way left `x.ova` on disk with a
  truncated archive inside — and `template add` on one says *this archive contains no .ovf
  descriptor*, which sends you looking at the wrong thing. What this run created is removed
  on the way out; an OVF *directory* is left alone, because it can hold files that were
  there first.

### Testing

- **`vapp export` is proven against a real vCenter**, which nothing had ever done: the live
  tier builds a vApp, puts two VMs with different-sized thin disks in it, exports it and
  reads the capacities back out of the descriptor.
- **`vm net set` is proven against a real vCenter.** `ops.set_network` carries a comment
  saying a backing object of the wrong *kind* is accepted by vCenter and then does nothing —
  the definition of a silent failure, and one no recorded estate can show. The live test
  moves a NIC between two portgroups and asserts what came back: the backing class, the
  portgroup key or device name inside it, and the network name read through the tool's own
  reader, which is what a listing would print.
- **`datastore mount` and `datastore rm` run against real hosts** for everything this lab
  can prove: the share read off an existing datastore, a share already mounted answered as
  such, the guard that refuses to remove a datastore with VMs on it and names them, and a
  path the NFS server denies — which fails per host, carries the server's own sentence and
  leaves no datastore behind. The one half not covered is a genuinely new mount: it needs an
  export the filer serves and vSphere has not mounted, and this lab has none. The test says
  so in its own docstring rather than implying coverage it does not have.
- **`tests/test_transfer_faults.py`** — twelve cases for what the export and the import do
  when the transfer goes *wrong*, which a recorded estate cannot express: a lease that
  errors before a byte moves, a disk that fails mid-transfer, a descriptor vCenter will not
  write, an import spec it rejects, an upload the host answers 405 to, a source that stalls
  (with and without `--method auto`), a keepalive that has to stop, an abort that must not
  mask the failure that caused it, and a `file://` template that must never reach an HTTP
  client. What they assert is the part that decides whether an operator is left with a mess:
  the lease goes back, the fault text survives, and nothing half-written keeps a finished
  name.

## [0.3.7] — 2026-08-28

### Added

- **`network vds list --tree` and `network vss list --tree` show the portgroups on each
  switch.** A switch listing is looked at to find out what a switch carries, and that was
  the one thing it could not say. `network list --tree` is the same tree read from the
  other end — every portgroup, grouped under its switch — and both exist because both
  questions get asked: *what is on this switch* and *where does this portgroup live*.
  - Matched through the function both switch pages already use, not by inventory path: a
    portgroup lives under `/dc/network/` wherever its switch is, and what ties them
    together is `_switch_ref` for a distributed switch and the switch's own name for a
    standard one — which is also why a standard switch, being one host's, carries only that
    host's portgroups.
  - Both listings gain a **VLAN** column that only the children fill, the way a cluster
    listing's UPTIME is only filled by its hosts. A version, an MTU, an uplink and a count
    of portgroups are facts about a switch, so those columns are blank on a portgroup
    rather than showing `—`, which would say *unknown*, or `0`, which would say *none*.
- **The `template` namespace shows the whole loop, not three reads.** Cataloguing is only
  half of what that group does: it now shows `list --all-envs` (a synced column per
  vCenter, which is the fleet answer to *where is this*), `cache` before a sync so an OVA
  is downloaded once rather than once per vCenter, `sync` both bare and with a cluster,
  datastore and network named, `refresh` for what changed upstream, and the three ways to
  take something away — `unsync` deletes from the vCenter and keeps the catalog entry, `rm`
  is the other way round, and `cache --purge` only frees disk. Plus `template inspect
  <url>`, which reads any OVA's descriptor and OVF properties without cataloguing it: a
  ranged read of the archive rather than a download.
- **The `config` namespace answers rather than dumps.** Four commands that printed what
  they held and left the reading to you:
  - `config settings` is a table — name, value, default, what it will take, what it is —
    grouped under the same headings F10 uses, with the ones you have changed marked and a
    count under the table. `config settings <name>` prints one of them in full: the
    paragraph explaining why anybody would change it, the range or the choices, and the
    line to run with a value that is not the one already set.
  - `config set` takes all four kinds of setting. `theme` and `log-level` are words and it
    asked for a number; the two lists had no spelling at all — so F10 could change three
    settings the command line could only print. Lists take a comma list or `none`, a value
    outside the range is refused *with* the range rather than silently clamped, and the
    line it prints back is `before → after`.
  - `config path` marks which of the paths are actually there and how big each has got —
    the OVA cache is usually the answer to *what is using my disk* — and lists the **log
    file**, the one path a bug report needs and the one this command did not print. Each
    line says what lives there.
  - `config show` prints a summary on a terminal: the vCenters registered and which is the
    default, the catalog and what is cached, which settings are off their defaults, and
    where the file is. Piped or under `--json` it is the same redacted JSON it always was,
    so `config show | jq` is unchanged.

- **`vm keys` shows what typing at a console actually looks like.** It had one example
  and no context; it now shows logging in, running a command with the wait that lets the
  prompt come back, mounting an ISO and listing it, and the `vm screenshot` that reads the
  answer back — because the console does not print to your terminal. With the two things
  that bite: a password typed on the command line is a password in your shell history
  (`--script` and `--macro` keep it out of both), and every run asks first unless `-y`,
  since a keystroke sent to the wrong VM cannot be taken back.

### Fixed

- **`template add NAME --url thing.ova` — the line `vm export` prints — could not then be
  synced.** A catalog entry only counted as local when its URL began `file://`, and
  `ovf.fetch` reads a plain path happily, so `template add` accepted one, catalogued it,
  and every command after that treated it as a web address: *Request URL is missing an
  'http://' or 'https://' protocol*, at 0%, for an OVA sitting on the disk. The catalog
  now stores an absolute `file://` URI whatever was typed — a relative path is only right
  from the directory it was typed in, and a catalog is read from anywhere — and an entry
  written the old way is recognised as local when it is read.

- **The rest of that round trip: an exported OVA now syncs.** Three faults in a row, each
  hidden behind the one in front of it, found by running the whole loop — deploy, export,
  `template add`, `template sync` — against the lab.
  - **A CD-ROM holding an ISO exported as a drive pointing at nothing.** The export sent
    the disks and skipped every other file the lease offered, so `CreateDescriptor` wrote
    `vmware.cdrom.iso` with no file beside it — and vCenter resolved that on import to the
    *source's* backing path: *the import lease failed · File
    ds:///vmfs/volumes/…/_deviceImage-0.iso was not found*. Every device file is fetched
    and declared now, with the capacity going only to the disks, and the drive comes back
    as `ovf:/file/file1` against a file inside the archive.
  - **`--method cache` was ignored, and a local OVA could not be synced at all.** The
    upload picked its HTTP verb into the variable holding the transfer method, then handed
    that verb to the reader: nothing matched `cache`, so every upload streamed from the
    source URL — a cached OVA downloaded again for each vCenter while the line said
    `cached locally`, and a `file://` template died on *Request URL is missing an
    'http://' or 'https://' protocol* before a byte moved.
  - **`HTTP 405 · Cannot POST to non-disk files`.** The verb came from `fileItem.create`
    the wrong way round, which nothing noticed while every file sent was a disk that
    `ImportVApp` creates itself. Every file is PUT with `Overwrite` now, which is what the
    host takes for both kinds.

- **An OVA exported by `vm export` could not be imported anywhere.** `template sync` on
  one refused with *Line 9: Invalid value '0' for attribute 'capacity' on element 'Disk'*,
  and so would vCenter's own deploy wizard: the export passed `capacity=0` in every
  `OvfFile`, and `CreateDescriptor` writes what the caller hands it straight into
  `<Disk ovf:capacity="…">`. Every OVA this tool has ever written has that zero in it. The
  capacity is now read from the VM's own `VirtualDisk` devices — matched to the lease's
  disks by the moref in each device URL, so a vApp export gives each member its own — and
  `populatedSize` is the bytes actually written. Proven against a real lease rather than
  reasoned about: the same export, descriptor generated both ways, `CreateImportSpec` run
  on each — the old one carries that error, the new one none.
  - An OVA exported by an earlier version is fixable without re-exporting: the `capacity`
    attribute is in the `.ovf` inside the archive, and it is the disk's size in bytes.

- **`env version --all-envs` lines up across environments.** Each block was sized to its
  own rows, so five vCenters produced five alignments and a reader comparing a version down
  the page had to find the column again in each one. Measured across every row now: the
  block that happens to hold the longest hostname sets the column for all of them, which is
  what makes them one table with gaps between the groups rather than five tables that
  happen to be stacked. The same fix the cluster tree had, in the other place it was wrong.
- The examples written inside a command's own docstring are now checked against the command
  tree, like the ones in the namespace tables and the documentation. Not *run*: one of them
  writes a screenshot to a path, and a sweep that leaves a file on somebody's machine is
  worse than one that checks a shape.

## [0.3.6] — 2026-08-27

### Added

- **Every top-level namespace's help ends with examples.** `zcli-vsphere host -h` said
  `Hosts.` and then listed nine commands — a table of contents, named for people who
  already know. Each namespace now shows three to six lines: a `#` comment saying what the
  example answers, then the line to type, with the comment drawn a shade back from the
  command so the two read as what they are. A namespace that can change something ends with
  the line that protects you from it — the `--dry-run`, the confirmation, the flag that
  keeps the VMs — because the place to learn that a command asks first is before running
  it. The examples are real command lines: the sweep that runs every line the documentation
  prints now runs these too, so a renamed flag is a failing test rather than a help text
  that lies.

### Fixed

- **`host settings list` cut values a terminal had room for.** There was a `VALUE_MAX = 34`
  in it, so `/vmfs/volumes/6a04fffe-e1a57e61-df1c-000c298ebf63` came out as
  `/vmfs/volumes/6a04fffe-e1a57e61-d…` with eighty cells to spare — a path an operator was
  about to paste. The value column takes a **ceiling computed from what the other four
  columns leave**, which is a number from the terminal and the data rather than one written
  in the command: on a wide terminal nothing is cut at all, and when something must give it
  is the value rather than the key, which is the row's identity. `design/README.md` gains
  the rule: the terminal is the only thing allowed to cut a value, and if truncation is
  ever wanted it will be asked for with a flag.
- **A `--no-`style option read as a typo.** The guard that checks every documented command
  line against the CLI read only a parameter's `opts` — so `alarm list --unacknowledged`,
  whose negative spelling lives in `secondary_opts`, was reported as an option that does
  not exist.

## [0.3.5] — 2026-08-27

### Breaking

- **`uptime` in `--json` is a number of seconds again, not a `"151:06:24"` string.**
  `host list` and `host info` are affected; a script reading it as text needs to read it as
  a number. It is the field's own history rather than a new idea — seconds is what it was
  before 0.3.1 and what vCenter reports — and the reason it went back is in `design/cli.md`
  now: a duration is a number of seconds and a size is a number of bytes, because the unit
  belongs to the field's name rather than to its value. A host reporting no uptime is
  `null` rather than `0`; never booted and no answer are different facts.
  `tests/test_json_contract.py` gained a way to declare a break like this — named, with the
  release and the reason — because the guard that catches an accidental one has to keep
  catching them, and a deliberate one is a decision somebody made rather than something
  that happened. It lands in a **patch** release, not a minor: see *Cutting a release*
  above, which is where that was decided rather than left to be argued at the tag.

### Added

- **`host settings` — a host's advanced settings, read and written.** `esxcli system
  settings advanced list` without an ssh session, and the audit it exists for: whether the
  page-sharing tunables are the same on every host in a cluster, and which of the thirteen
  hundred somebody has moved.
  - `host settings list HOST` draws every setting **beside the default the host declares
    for it**, which is the only way a thousand rows answer anything. `--filter Mem.Share`
    takes a substring or a glob; `--changed` is the fifteen that are not what ESXi ships
    with. Per-logger `Syslog.loggers.*` settings are never counted as changed — their
    declared default of 0 means *take the global one*, so all two hundred of them would
    read as modified and bury the ones that are.
  - `host settings get HOST KEY` adds the range or the permitted values and vSphere's own
    sentence about what the setting does. The key is matched without regard to case, and a
    miss answers with what was close — nobody types `Mem.ShareForceSalting` from memory.
  - `host settings set HOST KEY VALUE` converts the value to the type the host declares
    before sending it: a `long` option handed the string `"60"` is refused by vCenter with
    a fault that names nothing. A number outside the declared range is refused here, with
    the range. Setting a value the host already has is said rather than sent. The
    confirmation carries the old value, because that is what you type to put it back.
  - **No `add`, no `rm`**, and neither is an omission: the catalogue is fixed by the ESXi
    build — `UpdateOptions` against a key the host does not declare is refused — and
    nothing removes one.
  - The host page and `host info -s advanced-settings` show the same answer as
    `--changed`, each setting beside what it was. Both surfaces read one list: it is inside
    the `host.config` the page already fetches, so it costs no round trip.
- **`cluster list --tree` — the hosts under each cluster, and which one HA elected.**
  Asked for as "the cluster, and the host tree, with the primary and secondary": a question
  about a cluster that nothing here answered in one line, since `cluster info` counts hosts
  without naming the master and `host list` does not say which cluster a host is in. `*`
  amber for the primary, `-` violet for the secondaries and `!` orange for a host HA cannot
  account for — the marks and the inks the cluster page's per-host table has always drawn,
  now read by both from one `HA_ROLES` and one `HA_INK`.
  - `--tree` on this listing is the *children* form: `network list --tree` puts each
    portgroup under its parent switch, and this puts each host under the cluster that holds
    it. Same stems, same one header row, same rule that what a row does not have the column
    says it does not have — HOSTS, DRS and EVC are blank on a host rather than borrowing
    the cluster's or inventing a zero.
  - The listing gains **VMS** and **UPTIME**. A cluster's VM total is summed from its hosts
    because vCenter's cluster summary does not carry one; a host's is its own count, and
    uptime is a host fact that is blank on the cluster row.
  - Across several environments it is **one table with an ENV column**, the shape every
    other listing already uses — a heading over a table per vCenter cost three lines each
    to say one word, and lined up only if every table was measured together. The
    environment is on the cluster row and blank under its hosts, because repeating it on
    every child is a column of the same word. A **blank line before each cluster**: two
    clusters of the same name in one vCenter is a real arrangement, and without a gap the
    two trees run together into one block. Six clusters from four vCenters in one table with a tree under
    some of them is a shape nobody can read, and the count line was the only thing saying
    which was which.
  - `--tree --json` answers with each row through its *own* type — a host under a cluster
    is a host — plus `depth`, and `ha_role` carrying the state vSphere reports (`master`,
    `connectedToMaster`) rather than the mark drawn beside it.
- **`host list --cluster NAME`, and every listing a cluster can answer.** Asked for as
  "something to fetch all hosts of a cluster easily": `host list '/dc/host/<cluster>/*'`
  already worked and is not an answer, because it needs the datacenter and the folder typed
  out. `--cluster` is the spelling this CLI already uses for *in this cluster* on `vm
  deploy`, `template sync` and `vapp create`, and it composes with everything the listing
  already has — `--fields`, `--sort`, `--json`, `--filter`.
  - Two rules, because vCenter files things in two places: a host, a pool and a vApp live
    *under* `/dc/host/<cluster>/` and are matched by path; a VM lives under `/dc/vm/`
    wherever it runs, so it is matched by the host it is on — a property already collected
    for every VM, so neither rule costs a round trip.
  - Offered only on the five listings a cluster can answer — `host`, `vm`, `vm template`,
    `pool`, `vapp`. `datastore list --cluster` is not offered at all: a datastore is
    mounted by hosts rather than held by a cluster, and an option that always answers
    nothing is worse than one that is not there. Same rule and same mechanism as `--tree`.
  - The count says what it was scoped to — `3 hosts · cluster: mgmt-domain-cl01` — and a
    cluster that does not exist exits 4 rather than drawing an empty table, because the
    thing that is missing is an object.
- **`host settings` takes a cluster, a glob or a list, not just one host.** The question
  is almost never about one host: a memory tunable applied to two hosts of three is a
  cluster whose hosts behave differently under pressure, which is worse than not having
  applied it at all. So `list` and `set` accept a **cluster** — every host in it, matched
  on the inventory path — a glob against the short name and the full one both, or a
  comma-separated list of any of those, the spelling `-e cloud,timetest` already uses.
  Every row of a multi-host listing carries a `host` field in `--json`, the rule the `env`
  field follows across vCenters and for the same reason. A cluster listing ends with the
  thing you came to find out: `✓ every host agrees on all of these`, or the settings they
  do not agree on with each host's value beside it. A cluster-wide `set` reads every host
  first, so the confirmation is the whole plan rather than a surprise per host; hosts that
  already hold the value are said and not written; one host at a time on the wire, and the
  exit code is 7 when only some of them took it.
- A write that lands but cannot be **read back** is reported as written rather than as
  failed. The read-back exists to catch a value the host quietly clamped, and treating its
  failure as the write's failure told an operator to redo something that had already
  happened. `confirmed` in the payload says which.
- **A use case for the nested lab: two settings, every host, and the RAM they give back.**
  `Mem.AllocGuestLargePage 0` stops guest memory being backed by 2 MB pages, which is what
  page sharing needs — sharing works on 4 KB pages, so a host backing everything large has
  almost nothing to share until it is already under pressure. `Mem.ShareForceSalting 0`
  removes the per-VM hash salt that has made sharing *between* VMs off-by-default since
  5.5 U2, which on eleven clones of one image is where nearly all of the saving is. The
  page says what each does, why the default is the right one on a multi-tenant host and the
  wrong one on a lab, and that both are worth applying at **both layers** — the physical
  hosts, whose near-identical guests are the nested ESXi VMs, and the nested hosts
  themselves.
- **The design guide as one page, with a number on every rule.** `design/` is three files
  and fourteen hundred lines: the right shape to read beside the code, the wrong one to
  *point at*. `tools/design_guide.py` builds `docs/design.html` from those three files,
  numbering each rule as it goes — `G-nn` for the foundations, `C-nn` for the CLI
  catalogue, `T-nn` for the TUI's, 301 of them — with a sidebar, a filter and an identifier
  you click to copy. A change can be proposed as "`C-14`, make that a floor rather than a
  cap" instead of "the bit about widths in the table section". A rule is a thing you could
  disagree with — a bullet, or a paragraph that opens in bold; the prose that explains
  *why* stays unnumbered, because numbering everything is the same as numbering nothing.
  Generated, so the markdown files stay the source.
  - It also carries the two halves a markdown file cannot: **both palettes in the colours
    they actually are** — every role, on the ground it is drawn on, dark beside light,
    because `PEACH` means nothing until it is next to `ORANGE` — and the **semantic roles**
    with what each resolves to on each ground and the sentence from `theme.py` saying what
    it is for.
  - And **ten of the committed captures, inlined**: the same SVGs the website and the build
    book show, from both surfaces, not mock-ups of the colours but the colours. Textual's
    exports name their ids the same in every file, so each embed is given a prefix of its
    own — two on one page would otherwise fight over them and the second would be drawn in
    the first's palette.

### Changed

- **CI no longer runs on every push** — this account is over its Actions minutes. The four
  automatic triggers in `.github/workflows/ci.yml` are commented out rather than deleted,
  so turning it back on is uncommenting them; `workflow_dispatch` stays, so the suite can
  still be run from the Actions tab. `release.yml` is left armed: it is thirty-four seconds
  on a tag against five to six minutes per job on every push, and a tag has to keep
  publishing its notes from this file. The suite runs locally in forty seconds either way,
  which is where it was being run anyway.
- **One name per kind of thing, and both surfaces read it.** An audit of every `style=` in
  the tool found the same value drawn two ways in fifteen places — a warning **orange in
  the CLI and amber in the TUI**, a moref muted in one and cyan in the other, an available
  update green in three files and orange in two, three alarm-severity tables in three files
  disagreeing about two of their four values. Each was a call site picking a hue instead of
  naming a thing. `theme.py` now holds *semantic* roles beside the palette ones —
  `theme.ENV`, `theme.MOREF`, `theme.VLAN`, `theme.PROTOCOL`, `theme.DEVICE`, `theme.RATE`,
  `theme.AGE`, `theme.UPDATE`, `theme.FREE_SPACE`, `theme.TASK_RUNNING`,
  `theme.DATASTORE_NAME`, `theme.PORTGROUP`, plus one table each for a severity, a log
  level and a task state — derived from the palette, so they follow a light/dark switch and
  re-tuning the whole app is one block in one file. A role exists even where the answer is
  ordinary text, so giving it a hue later is one line.
- **Free space is coloured by how much of it there is.** A ramp on the *free* figure
  rather than a flat colour: green at the top, amber around half, orange from a quarter
  down, red at the last twentieth, interpolated rather than bucketed. It reaches the FREE
  column of `datastore list` and `datastore cluster list` — where it does most work, since
  that is the column a page of shares is scanned with — the datastore and datastore-cluster
  pages, and the storage-vMotion target list. The flat green it had before said *good*
  about a share with two gigabytes on it; the muted grey that replaced it said nothing.
  The used bar beside it keeps the usage ramp, and the two are the same metric read from
  opposite ends: they must never disagree about which end of the ramp a datastore is at,
  and a test holds that. The free ramp is a shade more cautious on purpose — free space is
  the number somebody acts on, and the usage ramp is shared with CPU and memory, where 75%
  is a Tuesday. A datastore with no capacity reported is one vCenter has not measured, not
  one that is full: it stays muted.
- **The ten that were taste rather than fault were chosen, and four changed.** An available
  update is **orange** rather than green — not a fault, but the one thing in a version
  column somebody has to act on. A moref is **cyan**, the hue this app gives an identity,
  rather than the muted grey every CLI surface drew. A datastore's name takes the datastore
  type's own **blue**, since a name in a different hue from its own type marker is the same
  object twice. And a protocol is **violet**, the hue a version already has: both are what
  something *is* rather than something chosen for it. Free space stays muted, a running
  task stays blue, a portgroup's kind stays one hue, a device keeps the blue-grey, a
  warning is orange and an unrecognised severity is blue.

### Fixed

- **`zcli-vsphere --version` printed a log line under the version.** loguru installs a
  stderr sink at DEBUG when it is imported and `log.setup` removes it as its first act —
  which covers every run that reaches `setup` and no others. `--version` answers from the
  callback and exits before it, so the entry point's closing timing line arrived on the
  terminal in loguru's own format, with no `-v` anywhere on the command. The entry point
  silences loguru before anything can log now: nothing reaches a console this app did not
  put there.
- **`--version` reported the version that was installed, not the one in the tree.** It
  asked the installed distribution first, and in a checkout the dist-info is whatever the
  venv was last built at — so it said 0.3.3 for the whole of 0.3.4's development, from a
  tree with 0.3.4 written in it. `__version__` is the answer now, with the distribution as
  the fallback; a wheel has the two in step and an editable install is exactly where they
  drift.
- **`doctor`'s environment block did not line up.** Six environments, each one string with
  `·` between parts of different lengths, so nothing lined up down the block and the two
  longest wrapped. The fields are columns now, measured across the environments there are —
  what every table in this tool does — and the TLS verdict says `skip` / `verify`, the words
  `env list` already uses for it, rather than a longer sentence saying the same thing.
- **`doctor` was one colour.** Six kinds of fact drawn in the same ink, which reads as one
  kind of thing: it now names each of them — a version in the version violet, an
  environment in the amber an environment has everywhere, a TLS mode in the same orange and
  green `env list` draws it in, a missing credential in red, and how old a release feed's
  copy is in the muted grey every age in this app wears. Section headings take the section
  colour the `info` pages use rather than a plain cyan. The `--json` payload is untouched:
  the value is what a bug report quotes, and the colour is for the person reading it.
- **`theme.WARN_C` is `theme.WARNING`.** The `_C` was there because `WARN` is the `⚠`
  glyph — a reason for a suffix, not a reason for that one. The four health colours read as
  a set now: `GOOD`, `WARNING`, `BAD`, `UNKNOWN`.
- **`task` said `no recent tasks` when a filter had emptied the listing.** Against four
  hundred tasks that were read and filtered away, which sends somebody to go and look at
  their vCenter. The filters are applied *after* the history is read, so an empty answer is
  almost always the window rather than the estate: it says `0 of 20 tasks read · name
  poweroff · since 1w` now, and that raising `-n` is the fix. A listing that did match says
  what it was filtered from — `4 of 500 tasks read · name /(?i)clone|destroy/` — which is
  the rule every other listing in the tool already follows.
- **`task`'s documented examples returned nothing on a real vCenter.** They filtered on a
  `root` user and a `poweroff` task against the default window of twenty, and a vCenter's
  own housekeeping — `get`, `list`, a CNS query every five minutes — is most of what it
  does, so the last twenty tasks are almost never the twenty anybody means. The four are
  now examples that answer on any estate, and each carries the `-n 500` that makes a filter
  worth setting.
- **Examples in `--help` were rewrapped into one run-on paragraph.** `zcli-vsphere task -h`
  printed its four example command lines as a single block reflowed to the terminal's
  width, and so did every other command with an example — none of them could be copied.
  Click rewraps a docstring paragraph by paragraph and a paragraph to it is anything
  between two blank lines, which an indented block under a line ending in a colon is. Its
  own escape is a line holding `\b`, which would mean remembering it in forty docstrings;
  the rule is applied once instead, on the classes Typer builds every command from: **an
  indented block is written as it was typed**, and prose is still wrapped. A test walks
  every command that documents an example and asserts each line survives whole.
- **Nine colours that were bugs rather than choices.** An IP address and a MAC address were
  drawn with no role at all in two listings; a VLAN was muted in three places against the
  rule that says violet; an environment was ordinary text on four surfaces including the
  TUI's own Environments screen; a storage protocol was violet where `theme.py` says a
  protocol is cyan; `theme.MAC` — the colour of a MAC address — had drifted into an ad-hoc
  "network-ish" hue on nine values that are not MAC addresses; a distributed switch drew
  *update available* orange where every other surface draws it green; and `render.py` held
  the only two literal hexes outside the palette, both dark-theme, so `--svg --theme light`
  kept a dark prompt on a light picture.
- **Three places where colour was the only carrier of meaning.** An *informational* toast
  was green — the colour of success — while blue is what informational means everywhere
  else. A portgroup nothing can reach was signalled by red and nothing else, so `--no-color`
  and a pipe through `cat` lost the fact entirely; its TYPE column says `gone` now. And an
  environment's last-seen age was coloured as a verdict, where every other age in the app
  is muted and the TLS column two cells away is what carries a colour.
- **A tree across environments drew one lab's hosts under another lab's cluster.**
  `cluster list --tree --all-envs` read the children from the *default* session and matched
  them to parents by inventory path — and a path is not unique across vCenters:
  `/Datacenter/host/Cluster/` exists in more than one. So cloud's three hosts appeared under
  timetest's cluster as well as their own, and the two `mgmt-domain-cl01` clusters showed
  none at all. Each environment's children now come from that environment's own session,
  and each child carries the `env` its parent came from in `--json`.
- **An environment was two colours.** The ENV column of a listing drew it in blue and
  `env list` drew it in amber, which is two answers to *what colour is a vCenter* — noticed
  by a reader rather than by a test. Amber everywhere now: the column, `env list`, the
  heading over each table in `cluster list --tree`, and the name in a fan-out's line. The
  palette's word for amber is *values you set* and `-e` is the flag that sets this one;
  bold, not a second colour, is what says *default*. Written into `design/cli.md` beside
  the other value colours.
- **A vCenter that answered was being called unreachable.** `host list --cluster Cluster
  --all-envs` ended with `! zcli-qa unreachable · no object named "Cluster" on zcli-qa` for
  four environments that were up, had answered, and simply have no cluster by that name —
  which sends an operator to check four vCenters that are fine. The fan-out sorted every
  exception into one bucket; it classifies by the **exit-code family** now, which is the
  contract this tool already keeps: 3 is connection, auth and TLS, 4 is an object that is
  not there. An environment that answered and matched nothing reads
  `· zcli-qa answered, nothing matched · no object named "Cluster"` — the environment keeps
  its colour, because it is the identifier being scanned for, and what separates the two
  kinds is the mark and the words rather than the absence of one — and the environment is no longer named twice on its own line. When *no*
  environment holds it, the run exits **4** rather than 3 — "no environment answered" was
  the wrong sentence as well as the wrong code. `find`'s fallback to a cached index now
  applies only to the environments that could not answer: searching a two-day-old index
  behind a live vCenter that has just said it has nothing produces rows it does not have.
- **The test count differed between a laptop and CI, and the README badge went red on a
  number.** The sweep that runs every command line printed in the documentation drops a
  line whose file argument the reader supplies — `datastore files upload ./debian.iso …` —
  and it decided that with `Path.exists()`, at *collection* time. A gitignored
  `zbox-13.6.ova` left in the root after a template run made two more lines collectable on
  that machine than in a fresh clone, so `tools/testcount.py` answered 1634 where CI
  answered 1632 and the badge generated on one failed on the other. "Not here" now means
  *the repository does not carry it*, which is the same answer everywhere, and a test holds
  it: a file on disk that git does not track must not change what is collected.

## [0.3.4] — 2026-08-26

### Added

- **`datastore files rm` — a file, or a directory and everything in it.** It was
  deliberately absent, and the reasoning that kept it out is what shapes it: a datastore
  holds the disks of running VMs and `DeleteDatastoreFile_Task` takes a path and asks
  nothing. So it is guarded the way `datastore rm` is, before anything is asked of vCenter:
  never a datastore's **root**; never one of the **dotted directories vSphere keeps there**
  — HA's heartbeats, the distributed switch's port state, vSAN's statistics; and never a
  **registered VM's home directory**, refused *by the VM's name*, because deleting it
  destroys the disks and leaves the inventory entry pointing at nothing. Everything that
  would go is drawn as a tree with its count and size, then a red confirmation that says
  what cannot be undone. A single file is one line rather than a tree of one thing;
  `--dry-run` prints the same tree and stops.

### Changed

- **`vapp rm` destroys the VMs in the vApp, which is what it said it did.** It printed
  `⚠ DESTRUCTIVE`, listed every member as `relocate`, moved them out and removed an empty
  container. vCenter's `destroyWithParent` flag is what `Destroy_Task` reads, and it is
  *false* for a VM moved into a vApp after the fact — which is how every vApp this tool
  builds is built, so the command and the outcome disagreed. `rm` now sets the flag on
  every member and destroys the container whole; `--keep-vms` moves them out and keeps
  them, which is what it is for. The confirmation names every VM that is going.
- The destroy confirmation says what happens rather than what is lost: **`⚠ DESTROY —
  Virtual Machine and related files will be DELETED !`**, on both surfaces. The TUI's
  action had its own wording; two surfaces describing one destroy in two ways is two
  levels of alarm for one operation.
- **`-v` is a ladder now, and it starts at silence.** One level per `v` — `-v` errors,
  `-vv` info, `-vvv` debug, `-vvvv` every call and its arguments — and `-v 3` names a rung
  instead of counting to it. The console showed `WARNING` and above with no flag at all, so
  every failed command printed itself twice: `ERROR cli exit 4 · not found: no object
  named "yasdfsdf"` and then the `✗ not found` the renderer draws. The second one is the
  answer, and the first was a log record standing in the middle of it. Nothing from that
  stream reaches the screen unless asked for; the file sink still records `DEBUG` on every
  run, so a failure is still reportable without reproducing it. The traceback moved with
  it: `-v` is a level, not a debugger, and `-vvv` is where the frames start.
- **A verbose run says when it started and what it cost.** Every line already carried a
  timestamp and none of them said how long the command took, which left the reader
  subtracting the first from the last — over a log whose last line was a `Logout` two round
  trips *after* the answer. There is now a `started` line among the opening ones, to the
  microsecond, and a closing `total 1.148s · 73 round trips, 911ms on the wire · slowest
  RetrievePropertiesEx 60ms`. Both halves, because a wall-clock figure on its own sends
  people to profile the tool when two thirds of it was vCenter answering, and the
  round-trip count is what separates *one slow call* from *many that were not*. `-vvvv`
  prints the full span table under it — **one record per row**, because a sink writes its
  time, level and module in front of a record and not in front of a line, so a table sent
  as one record arrived with a single prefix and every row after the first starting in
  column zero. The TUI's log viewer had the same table as one entry fourteen lines tall.

### Fixed

- **A run logged out twice, after it had finished.** Sessions were closed by an `atexit`
  hook, so the two teardown round trips landed after everything the command printed — and
  `Disconnect` reads `si.content`, which is a *call*, so the reconnect wrapper answered the
  resulting `NotAuthenticated` by logging back in and the second teardown opened a session
  in order to close it. The command line closes what it opened, in its own `finally`, and
  the hook is the backstop it always claimed to be. Two round trips saved per run, and the
  shutdown reads in the order it happened.
- **`ls -vv` answered *No such option: -vv* while `ls -v` worked.** One flag, two
  spellings, disagreeing about where on the line they were allowed to be written: the table
  that moves a global option in front of the subcommand matched exact tokens, so `-v` was
  moved and `-vv` was left for `ls` to refuse. The count is read out of the arguments before
  Click sees them now — any position, any spelling, `-vv` and `-v -v` and `-v3` and
  `--verbose=3` and `-v 3` all the same request.

- **`datastore files upload` to the root of a vSAN datastore transferred the file and then
  failed.** `upload x.ova vsan01:/plop` and `…:/test.iso` both answered *HTTP 500 Internal
  Server Error* with an empty body — a minute of upload for a message that says nothing.
  vSAN's root holds *objects*, one folder per VM, and a file written beside them belongs to
  none of them. The datastore's type is on its row, so it is refused before the first byte
  now — *"vSAN does not allow uploading to the root directory"*, with the `mkdir` that
  makes a place for it under it and nothing else in red. The dry run refuses it too, rather
  than printing a plan for a transfer that cannot work, and the website's vSAN reference
  gained a section on why, with Broadcom's own page linked.
- **An upload into a directory that does not exist yet said nothing about creating it, and
  printed three errors on the way.** vCenter's file endpoint makes missing directories
  itself, silently, so `upload x.ova NFS-02:/nonexistent/file.ova` worked — while three red
  *File [NFS-02] nonexistent was not found* lines from the probes ran through the middle of
  the progress bar. The directory is created deliberately now, with a line saying so before
  the transfer (`✓ created  NFS-02:/nonexistent  it was not there`), the dry run names it
  as `creating` and the payload as `creates`, and a datastore search that finds nothing logs
  at DEBUG rather than ERROR — it is the question `browse` is asking, not an incident.
- **`datastore files upload` into a directory failed on vSAN.** `upload x.ova
  vsan01:/SPECIAL/` answered *HTTP 405 Method Not Allowed* while the same command against
  NFS worked, and naming the file explicitly worked on both. On vSAN a directory *is* an
  object UUID and the name anybody uses is a symlink beside it, so asking "is there an
  entry called SPECIAL" matched nothing and the upload decided `SPECIAL` was the filename —
  and PUT a file over a directory. Both names are matched now, which also fixes the
  overwrite guard, which could not see a vSAN file either. A trailing slash says *into this
  directory* on its own, without a round trip, and the dry run and the upload now ask one
  function where the bytes land instead of guessing separately.

## [0.3.3] — 2026-08-26

### Breaking

- **Two object-type tags were renamed to the names the products have.** A distributed
  switch is `vds` (was `dvs`) and a standard vSwitch — new in this release — is `vss`. The
  tags appear in `--type`, in `find --type`, in the `type` field of every `--json` row and
  in the tree's own vocabulary, so a script filtering on `dvs` filters on nothing now.
  `network vds` and `network vss` are the command groups; there is no `network switch`.

### Added

- **Switches are objects, and they are the parent of a portgroup.** A portgroup used to
  hang off a *string* in a column. Now `network list --tree` draws every portgroup under
  the switch it is on, both kinds of switch are types the explorer and the palette know,
  and each has a page:
  - **`network vds list | info`** — distributed switches. Version first, with an `↑` and
    the version number when vCenter offers a newer one; then MTU, ports, uplink names,
    discovery protocol, Network I/O Control and its version, the health checks, every host
    with the physical NICs it contributes, and the portgroups. *Is an upgrade available* is
    answered by `QueryAvailableDvsSpec` — the list the client's own wizard offers — rather
    than by a table of versions written into this tool.
  - **`network vss list | info`** — standard switches, one row per host, because that is
    what a standard vSwitch is: vCenter has no managed object for one, it is a stanza in
    each host's network config, and two hosts running `vSwitch0` are running two switches.
    Its page is deliberately not the distributed page with rows removed: no version and no
    upgrade, and instead the security policy, the teaming policy and the uplinks — which is
    where two hosts that were meant to match stop matching. A switch with no physical
    uplinks says so in words.

- **`folder list`, `folder create`, `folder rm`.** The tool created inventory folders — `vm
  deploy` and `template sync` both make one when the path does not exist — and could not
  remove them, so a lab collected twenty orphans and the only way to clear them was the
  client. `rm` is guarded rather than absent: an **empty** folder only, never one of the
  four a datacenter owns, every match of a glob checked before anything is asked of
  vCenter, and a confirmation that lists them. There is no `--force` and no `--recursive`,
  and a test asserts neither has appeared — vCenter's own destroy on a folder takes
  everything underneath it, disks included, and asks nothing.
- The live suite sweeps what an earlier run left behind, before it starts, and prints what
  it swept. `sweep_stale()` existed and nothing called it; it now covers vApps and folders
  as well as VMs and templates, and removes folders through the same guard the command
  uses — an orphan folder with somebody's workload in it is reported, not destroyed.
- **`datastore files` — list a datastore, make a directory, upload a file.** The gap was
  found by a coverage sweep rather than a report: `vm hw iso` could mount an ISO from a
  datastore and nothing in the tool could put one there. `datastore files list NFS-05`
  reads the datastore browser, so the kind of each file — `iso`, `disk`, `vmx` — is what
  vCenter says it is rather than a guess from the extension; `--tree` walks the whole
  share. `datastore files mkdir` creates parents and is idempotent. `datastore files
  upload` streams a local file to vCenter's file endpoint with a progress bar, and refuses
  to overwrite without `--force`. **There is no delete, deliberately** — a datastore holds
  the disks of running VMs, and the safe version of that command looks exactly like the one
  that is not. A path may be written `NFS-05:/ISOS`, `NFS-05/ISOS` or `[NFS-05] ISOS`, and
  `vm hw iso --iso` takes all three too.
- **`vm hw iso` adds a CD drive when the VM has none.** Its docstring said it did; the code
  said *add one in the vSphere client first*, which is the sentence this tool exists not to
  print. It also refuses, by name, when the ISO's datastore is not mounted on the host the
  VM runs on — vCenter's own answer to that is *Provided backing file is not accessible
  from host*, which names neither the datastore nor the host nor the way out.
- `vm info --json` carries `identity.iso`: the datastore path of the ISO in the drive, or
  null. The page has drawn it as a chip for a year and the payload said nothing, so a
  script that had just attached one could not read it back.
- `--dry-run` on `vm hw iso`, and on both new writing commands.

### Fixed

- **`--json` never answers with a drawing, and now there is a rule saying so.** Three pages
  built their payload from the rows they print: `datastore cluster info --json` reported
  `"used": "█░░░ 1%"` and its members as a list of drawn lines, and both new switch pages
  did the same — `"ports": "6400   6380 free"`, an uplink section of sentences, an em dash
  where `null` belongs. All four types (`pod`, `tpl`, `vds`, `vss`) build from values now,
  and three tests hold the line: no payload may contain a bar, a glyph, an em dash or two
  spaces in a value; no page may fall back to its printed rows; and every type with an
  `info` must have a builder. The rule itself is written down in
  [`design/cli.md`](design/cli.md) under `zcli_json`.
- **VLAN and MTU are drawn in the colours this tool has always drawn them in.** The new
  switch listings and pages printed both as ordinary text: an MTU is amber wherever one
  appears (`hostview.mtu_text` has said so since the host page), and a VLAN is violet for
  an id, blue for a trunk and muted for none, spelled by the same `pg_vlan` that spells it
  in the network listing — which also fixes a standard portgroup reporting `"untagged"` in
  `--json` where a distributed one in the same state reported `null`.
- `ls` on either kind of switch listed nothing: a portgroup's inventory path is the network
  folder's, and a standard vSwitch has no path at all. Both now list the portgroups on
  them, the same way `ls` of a resource pool lists the VMs it holds.
- `inspect` on a standard vSwitch said only *no managed object to inspect*, which reads as
  a defect. It says why — vCenter has none for a vSwitch — and points at
  `network vss info`.
- `network list --tree --json` answered with the flat listing. It carries the tree now:
  every row, in the order it is drawn, with the `depth` that says what it hangs off.
- `3 standard switchs` — every listing's summary added an `s`. Nouns ending in a sibilant
  get `es` now, wherever a count is printed.

- **`datastore files list` on vSAN showed twenty-one rows of hex.** A vSAN datastore is not
  a filesystem pretending to be one: every VM's directory is named after an object UUID and
  the name you know exists only as a symlink beside it. The browser API returns that as a
  friendly name and this was not asking for it. Both are shown now — the name first, sorted
  by it, with the UUID in its own `OBJECT` column, and both in `--json` as `name` and
  `friendly_name`.
- **`--tree` looked like it had hung**, because it asked vCenter for the whole subtree in
  one `SearchDatastoreSubFolders_Task` — 4.6 s for a single VM's folder against the lab, so
  minutes for a vSAN datastore, with nothing on screen. It walks a level at a time now,
  eight folders at once, behind a spinner that counts them: the same datastore takes 6
  seconds. `--depth` bounds it (2 by default, `0` for everything) and the folders it did
  not open are counted at the bottom rather than silently dropped.

- **`vm deploy --props key=false` on a boolean OVF property** was refused by vCenter with
  *Invalid value 'false'*. The import path has spelled booleans `True`/`False` since that
  was found; the deploy path had the same bug one command along, and now reads the declared
  type off the template the way the importer reads it off the descriptor.
- Nine `list` commands had no help text at all — every one of them came out of the same
  factory, which had nothing type-specific to say and therefore said nothing. `zcli-vsphere
  vm list --help` says what it lists now, and a test fails for any command that does not.
- A datastore search that finds nothing now says *no such directory* rather than exiting 5
  with a failed task: `SearchDatastore_Task` reports a missing folder as a task error, not
  as a raised fault, which made `mkdir` on a new path die while checking whether it existed.

### Changed

- **The reference is one page per part of the command tree** — Finding things, Virtual
  machines, Hosts, Storage, Networking, Folders and vApps, Templates, Activity,
  Environments, Scripting, the TUI — instead of eleven pages named after themes. Each one
  carries the writing that was already there and, underneath it, **every command in its
  namespace generated from the tree**: arguments, options, defaults and help, so a renamed
  flag renames itself on the website. A test fails if a command group is documented on no
  page or on two.
- The recorded estate carries each datastore's files (capped per datastore, and the cap is
  printed when it bites), so the fixture can draw a datastore's contents and the file
  commands have unit tests rather than only live ones.

## [0.3.2] — 2026-08-25

### Added

- **An NFS datastore can be removed from hosts, and the removal is guarded rather than
  refused.** `datastore rm` on the command line, `d` in the actions pane. It used to be
  refused outright and the reasons were good ones — a share with a running VM on it is not
  recoverable from this side of the API — but all three of them are answerable, so they are
  answered before anything is asked of a host: NFS only, nothing *registered* on it (a
  powered-off VM and a template are as unrecoverable as a running one, and the check names
  what it found), and both surfaces confirm with the datastore and the hosts named. The
  check runs against the datastore rather than the host, because a share that holds a VM is
  unsafe to remove from *any* of the four hosts that have it.

- **Datastore clusters are a type this tool lists and reads.** The Storage view puts them
  with the datastores in them — the cluster first, its own shares under it, the ones in no
  cluster last — and `datastore cluster list` and `datastore cluster info` are the same
  question on the command line, with the filters, `--fields` and the JSON shape every other
  listing has. A datastore's own page names the cluster it is in. The type had a descriptor,
  a place in the tree and a detail page in the TUI, and neither surface could list one.

- **A cluster's per-host table says which host HA elected, and how long each has been up.**
  `esxi13(*)` is the primary and `esxi11(-)` a secondary, in amber and violet with a legend
  under the table; anything else HA reports is `!` in orange, because a host that is
  isolated or partitioned is not a secondary. vCenter reports the role per *host*, so the
  cluster's own HA block cannot say who the master is — this table is the only place the
  answer fits.

- **A host says how long it has been up**, on its page, in `host list`, and in the cluster's
  per-host table: `43m`, `22h`, `3 days`. `--json` gives `126:13:45`, which is exact and
  still readable. `runtime.bootTime` had been collected for years and drawn nowhere.

- **A VMkernel port says which VLAN it is on** on the host page, not only in `host vmknics`.
  Which VLAN a port is on is exactly what you check about a port you already know.

### Security

- **Two vCenters that are not labs are no longer named anywhere in this repository.** They
  were in 42 files, and they did not arrive by anybody typing them: `env list`, `doctor`
  and `--all-envs find` print every environment the operator has registered, three of the
  CLI captures run exactly those commands, and the website, the build book and the search
  index copy the captured text. Nobody wrote a hostname down — a picture did.

  `tools/cli_shots.py` now captures against a configuration of its own — set with
  `ZCLI_VSPHERE_CAPTURE_CONFIG`, `~/.config/zcli-vsphere-captures` by default — and
  refuses to start if anything in it sits outside `*.zpod.io`, `*.zpod.lab` or
  `*.cloud.lab`. An estate that is not in that config cannot appear in a picture, whatever
  command a future shot runs. `tests/test_estates.py` is the backstop over everything
  else: every hostname in every tracked file must be a lab, a documentation placeholder or
  one of a short reviewed list of reference links; every routable IPv4 is refused; and the
  names that leaked are denied by exact string, because a portgroup or a folder named
  after an estate is not a hostname and the sweep cannot see it.

  Nothing credential-shaped was involved — no keys, no tokens, and every `password=`
  literal in the tree is a redaction-test fixture. This was disclosure of infrastructure
  names, and the captures that carried them have been retaken.

### Fixed

- **Quitting the TUI left the process running.** The window closed and `^C` landed in
  `threading._shutdown`. `@work(thread=True)` runs on asyncio's default executor, whose
  threads are not daemons — Python joins them at exit — and one of them was blocked in
  `WaitForUpdatesEx` with a loop that waits again when the wait times out. Not a pause of
  sixty seconds: the process stayed up for as long as the vCenter kept answering. The
  teardown existed and nothing called it; the watchers stop when the app unmounts, and the
  loop also ends when the app does.

- **Every view that draws inventory is live, not only the explorer.** The watcher started
  when the tree mounted and stopped when it unmounted, so the moment a reader moved to the
  Networks lens, the storage list or Advanced Search, nothing was watching: two portgroups
  created in the client reached none of them, and a share removed from a host left the pane
  behind it saying it was still mounted. The watcher belongs to the app now and every screen
  in the stack hears about a change — including the page *underneath* a pane, which is
  usually the page the pane is changing.

- **A detail page follows the object it is about.** If the object is still there the page
  rebuilds from the new row; if it is gone the page closes and says which object went.
  Leaving a reader holding a picture of something deleted is the one answer that is
  certainly wrong.

- **The NFS wizard's two checkboxes could not be answered with space.** Space *was* reaching
  the widget — it was the framework's `Checkbox`, whose two states differ only in the colour
  of the X, and both of this app's rules for it set that colour to the same amber, so
  checked and unchecked were the same pixels. The arrows made it worse: they moved a cursor
  that step does not draw, and every move repainted and put focus back in the first field.
  The framework's checkbox is imported nowhere now, the arrows walk all five rows as one
  list, and the focused toggle carries the cursor.

- **Storage vMotion refused a powered-off VM.** A relocate moves disks whether the guest is
  running or not — cold is the easier of the two and needs no vMotion licence — and
  `vm move --datastore` has never asked. The pane greyed out the one case that always works.

- **A host vCenter cannot reach was green in the explorer.** The tree drew every host's
  `runtime.powerState`, which stays `poweredOn` on a host that has been lost — the machine
  is on, vCenter simply cannot reach it — so a disconnected or unresponsive host wore the
  same green dot as a healthy one, in the view where a whole cluster is read at a glance.

- **`HIGH AVAILABILITY` reported a failover level for a policy that reserves a percentage.**
  It read `vim.cluster.FailoverResources  tolerate 1 host failure(s)`: a pyVmomi class name
  leaked through a replace that only stripped the suffix, and the resources policy also
  carries a `failoverLevel`, so the branch testing for that attribute first hid the
  percentages the policy actually reserves. It says what it reserves and what that was
  computed from, and the section gained what HA does when a *datastore* goes away — APD and
  PDL — which it had never mentioned.

- **VMkernel ports are listed the way the host names them.** ESXi answered `vmk2, vmk0,
  vmk1, vmk10` on a lab host, and sorting the names as text is no better — it puts `vmk10`
  between `vmk1` and `vmk2`.

- **Two VMs with the same name no longer share one spinner in the explorer.** Reported from
  zcli-qa: two VMs deployed from `zbox-13.6` into different folders, both called
  `zbox-duplicate` — which vSphere allows, because a VM's name is unique within its folder
  and nowhere else — and storage vMotioning one of them drew `⠙ relocate 42%` on both rows
  for the whole migration. The tree matched a task to a row on the name vCenter reports in
  `info.entityName`, which was the only identifier a task row carried: `info.entity` had
  been kept out of the task read on purpose, because a Content Library sync puts a
  `ContentLibrary` reference there, pyVmomi's vim25 map has no class for that type, and the
  failure happens while *deserialising the reply* — so asking for it beside the rendered
  fields loses every task in the same response. It is now asked for on its own, once per
  task and cached, and a batch that comes back poisoned is retried one task at a time: the
  task nobody can name answers nothing and costs the others no row. A task that does name
  its object marks that object and no other; one that cannot still marks by name, since a
  marker in two places is wrong and no marker at all is worse.

- **A task on one vCenter no longer marks — or erases — objects on another.** The same map
  held every environment's running tasks, and each watcher replaced it wholesale, so the
  last vCenter to report anything cleared every other one's markers. Two estates also
  number their objects identically, so one vCenter's `vm-51` would have marked the other's.
  The markers are kept per environment, and the drawn nodes are keyed by environment and
  moref rather than by moref alone — keyed on the moref alone the second vCenter's node
  replaced the first's, so one of the two was never repainted and its spinner never turned.

- **`vm task` on one of two same-named VMs answers for that one.** The same identity fault
  on the CLI: the history fallback — the path taken when vCenter hands back a page pyVmomi
  cannot deserialise — scoped itself on the entity name, so asking one VM for its tasks
  listed its twin's beside them. The main path was never affected; it scopes with
  `TaskFilterSpec.ByEntity` and a real managed object.

- **One template syncing to two vCenters is two transfers.** The job registry was keyed by
  template name, so starting the second replaced the first: its worker went on copying
  into a job the Template Manager could no longer find, the bar vanished from the row
  while a gigabyte was still moving, and the "a job just finished" reload fired early. It
  also drew one environment's progress on another's column, and refused a sync to a second
  vCenter with "one of those is already syncing".

- **Closing a branch on one vCenter no longer closes it on another.** What the operator has
  opened and closed by hand was remembered by moref alone, and two estates number their
  folders alike; the cursor, restored the same way, could land in the other estate after a
  rebuild.

### Changed

- **A cluster page reads capacity, utilisation, DRS, HA, per host, virtual machines.** How a
  cluster is *set up* belongs beside what it is doing; both were underneath everything, so
  on a cluster of eighteen guests a reader scrolled past every one of them to find out
  whether HA was even on. The `SERVICES` block is gone with it: it said `drs:
  fullyAutomated` and `ha: on`, which is the first row of each of the two sections a few
  lines below it.

- **A host's status is a glyph, a word and a colour.** `● ok`, `◐ mnt`, `○ disconnected` —
  the same three marks a VM's power cell uses, meaning the same three things. The column is
  headed `STATUS` rather than `ST`, and `--json` calls the field `status` and carries
  vCenter's own state text.

- **The cluster's per-host table compares percentages; the gigabytes are on the host's
  page.** `75%  96G` twice per row is two questions in one column, and only one of them is
  what a table of hosts is read to answer. The host's own `LOAD` block gained `mem consumed`
  and `mem active` with their totals, and a `10.4 / 49 GHz` beside the CPU bar.

- **An MTU is amber and a VLAN is violet, wherever either is drawn.** An MTU is a number you
  check against another number — a port at 1500 on a switch at 9000 is the fault behind half
  of "vMotion is slow" — and both were the same grey as the words around them.

- **One checkbox, `[x]`, in the whole app.** It was four spellings: `[✓]` from the toggle,
  the settings screen, the template gutter and a multi-pick, and `[x]` written by hand in
  the NFS wizard's host list and, separately, in the CLI's pool page — so `expandable`
  printed `[x]` from the command line and `[✓]` on the page for one field, for a release. A
  guard fails the build on a box spelled at the point of use. `✓` keeps its own job: it
  means *this happened and it went well*, which is not what an unanswered checkbox means.

- **The website shows the CLI as text and the TUI as pictures.** A capture opened on its own
  brings its own font, so the glyphs are the ones the terminal drew rather than whatever the
  reader's browser fell back to.

- **The website states its test count in one place instead of eighty-eight.** The nav rail
  carries it on every page of a static site, so adding a single test rewrote all 88 files
  — one number, and a diff nobody can read past. It is a rule in the stylesheet now, which
  is already one shared asset; a count that moves touches `assets/site.css` and nothing
  else. The build book still states the same figures as text, in one file, for anyone who
  wants to select or search them.

- **The test count is asked of pytest instead of read off the files.** `tools/testcount.py`
  parsed every test module and counted `def test_` functions, resolving what it could of
  `parametrize` from the source. That works until a parameter list is not in the source —
  `parametrize("path,command", leaf_commands())` is one function to a reader and 125 tests
  to pytest, and no amount of reading the file will say which. The badge had drifted 195
  short, and the guard that checks it was comparing a generated number against the same
  wrong number, so it caught nothing. One `--collect-only` pass with a plugin that tallies
  by marker answers exactly, for every tier at once, in under a second.

- **The test suite runs in forty seconds instead of six minutes.** Almost none of that
  time was work. `pilot.pause()` sleeps for however finely Textual samples wall clock
  against process time to decide an app has gone idle — 20 ms by default, whether the app
  is busy or has been finished for a while — and the suite makes about three thousand of
  those, 107 of the 247 seconds the three TUI files took. `settle()` now pays that toll
  only while a worker is actually on a thread; the sampler is set to 5 ms for the suite,
  with `@pytest.mark.idle_granularity()` to restore the coarse one for any test that
  genuinely needs it; and the 49 surviving `for _ in range(N): await pilot.pause()` loops
  in the snapshot file became `settle(pilot)`, which is what `tests/pilot.py` was written
  for. That is four minutes. `pytest-xdist` is now a dev dependency and CI passes
  `-n auto`, which is most of the rest, and which *is* in `addopts` — so a bare
  `uv run pytest` uses every core. A single-file run pays about 1.6 s of worker startup
  for that, and `-n 0` declines it.

  The last of it was not the suite at all. `hoist_globals` runs before every command to
  move a global flag in front of its subcommand, and asked Typer for the command tree to
  do it — and `typer.main.get_command` does not look anything up, it rebuilds every
  command's parameters from its function signature, fifty-four thousand objects and
  0.15 s a time. Once per process is nothing; the guard that walks 254 documented command
  lines paid it 254 times, which was 17 of its 17.5 seconds. Cached, it is 0.18 s. And the
  three sweeps that drive the whole command tree are parametrized, so a failure names the
  command that failed instead of listing up to twenty of them in one message, and the six
  cores have something to divide.

- **Three tests stopped depending on what ran before them.** The log viewer draws
  `log.TAIL`, a process-global buffer that `log.setup()` fills at DEBUG for the life of
  the process — so the picture depended on whether anything had configured logging yet.
  They passed alone, passed in a serial run, and failed the moment the suite was split
  across workers. `_seed_log()` removes the sinks before seeding, so nothing can reach the
  buffer while the picture is taken. Two more were waiting in the wrong unit: a count of
  pauses standing in for a wall-clock budget, which quietly shrank by four when the sampler
  did. Both wait on a deadline now.

- **The website is built with one copy of its search index instead of eighty-eight.** Every
  page carried the full text of every other page so that search worked without a second
  request — which meant editing one sentence rewrote all 88 files, and the change actually
  made was invisible in the diff. The multi-page site links `assets/search-index.js`; a
  one-sentence edit now touches that file and the page it was made on. The single-file
  bundle still inlines it, because a published artifact is one file and cannot ask for a
  second.

- **Refreshing the CLI captures takes 16 seconds instead of 69.** Each of the 52 shots is
  its own `uv run zcli-vsphere … --svg`, which is the point — they are captured the way an
  operator would run them — but most of what that costs is starting Python: one invocation
  measures 1.0 s against zcli-qa, of which 0.8 s is uv, the interpreter and the imports.
  They are all reads, and none of them touches another's files, so six now run at once.
  `--jobs` lowers that for an estate that would rather not answer six at a time, and the
  report still prints in the order the shots are declared rather than the order they
  finish.

- **A site build takes 3.4 seconds instead of 27.4.** Twenty of those seconds were
  `testcount.counts()`, which parses every test file to count what is marked what, called
  once per page — 89 times, for an answer that cannot change inside one process. It is
  cached now, as are the changelog's markdown render and each page's body, which the search
  index, the bundle and the standalone files were each building separately. `svg_drift`'s
  own read of a release's pictures is cached too: the release galleries ask for nine
  releases in one process and consecutive ones share a ref. Every one of the 89 output
  files is byte-identical to what the uncached build produced — checked with `diff -rq`,
  because a cache that changes the output is not a cache.

## [0.3.1] — 2026-08-24

### Added

- **The screenshots are compared with the last release, on every test run.** The snapshot
  suite guards each picture against the last *committed* one, which is the right question
  while editing and the wrong one across a release: every accepted update makes it green
  again, and the accumulated difference between what 0.2.5 showed a reader and what 0.3.0
  shows them was 85 of 86 TUI pictures with nothing saying so. `tools/svg_drift.py` asks
  the other question and answers it with the two pictures side by side —
  `svg_drift_report.html`, CLI and TUI in their own sections, each capture's text diff
  underneath, and *restyled* (same text, drawn differently) told apart from *changed* (the
  screen now says something else). It runs from `tests/svg_drift_plugin.py` after every
  session and never fails one: a changed picture is ordinary work, and a check that blocks
  on one is a check everybody turns off. `ZCLI_NO_SVG_DRIFT=1` silences it.

- **Every tag now carries its changelog section on GitHub.** The Releases tab listed six
  versions with nothing under any of them, while the notes for all six sat in this file.
  `tools/release_notes.py` reads the section and publishes it with `gh`; pushing a `v*` tag
  runs it from `.github/workflows/release.yml`. The changelog is not written twice — a
  second copy disagrees with the first by the next release — and publishing can never
  create a tag it cannot find, because naming a commit is a deliberate act and a mistyped
  version should fail rather than succeed at the wrong thing. The release is titled with the
  version and nothing else — a headline was tried and dropped, because the page then said
  the same thing twice in two voices, once as a heading written for a commit and once as the
  changelog section directly below it, which is the copy that is actually maintained.

- **An agent skill, generated from the command tree.** `.claude/skills/zcli-vsphere/` tells
  a coding agent how to drive the CLI: use `--json` and `--non-interactive`, branch on the
  exit code rather than the message, `3` is the family worth retrying, resolve a change with
  `--dry-run` and show the plan before running it, and never start the TUI — it waits for a
  person. Every command is listed as *reads* or *changes something*, with anything not
  explicitly a read presented as a change, because being wrong in that direction costs a
  dry run and being wrong the other way costs an estate. Generated rather than written for
  the reason the README's command table is: by 0.2.5 sixteen commands in that hand-written
  table did not exist, and a person who types a renamed command gets an error and moves on
  while an agent picks something else that runs. `tools/agent_skill.py` rewrites it, a test
  fails when it is stale, and it is regenerated as part of cutting a release.

- **`AGENTS.md`, the working guide for anyone changing this repository.** Written for a
  coding agent and useful to a person: what is generated and what to regenerate after what,
  why a failing parity test usually means "run a generator" rather than "change the code",
  the four testing tiers and the two opt-ins live tests need, the style — including the
  point that the prose has a voice and it is load-bearing — and the decisions that are
  deliberate rather than unfinished, so nobody spends an afternoon "fixing" the absence of
  `snapshot create`. `CLAUDE.md` shrank to what is actually Claude-specific and points at
  it, for the same reason the release notes are read from this file rather than written
  twice.

- **A page per release on the website, with a gallery of what it changed on screen.**
  <b>What's new</b> was one scroll through every version — the shape the whole site was
  rebuilt out of, arrived at again. Each version has its own page now, reached from a list
  that starts with **Current main branch**: what has landed since the last tag, written the
  same way as a release so that cutting one is a rename rather than a new page. Under each
  version's highlights is the gallery, and it is not curated — it is the drift between that
  tag and the one before it, read out of git, so it cannot show a picture that did not move
  or miss one that did. Three captures per surface, newest first and then whatever moved
  most, because a caption change and a redesigned pane are not equally worth a reader's
  attention; the whole set is what `tools/svg_drift.py` writes. The first release has no
  gallery rather than an empty one, there being nothing before it to compare against.

- **The look and feel is written down.** `design/README.md` carries the two rules and the
  palette; `design/tui.md` and `design/cli.md` name every part of both surfaces —
  `zcli_app`, `zcli_header`, `zcli_content`, `zcli_panel` with its title, body and hints,
  `zcli_list`, `zcli_page`, `zcli_actions`, `zcli_modal`, `zcli_field`, `zcli_filter`,
  `zcli_env_head`, `zcli_table`, `zcli_count`, `zcli_plan`, `zcli_error`, `zcli_json` and
  the rest — each with a wireframe it is drawn in and a section on what it is for, when it
  is shown, what it must never do, and what breaks when it is built differently.

  Four names are in both files on purpose: `zcli_section`, `zcli_row`, `zcli_bar` and
  `zcli_chip` are one function in `pageview.py` drawing both surfaces, which is the
  argument the whole project makes. Tests hold the files together — every name defined
  once, every name drawn in a picture, every guide pointing at the spec — because a
  vocabulary nobody can rely on is worse than none.

  In `design/` rather than `docs/`, which in this repository means generated output — an
  agent is told never to hand-edit anything under it, and the spec is the one file it most
  needs to edit. `docs/` is also excluded from the sdist, so the guide would not have
  shipped beside the tests it describes.

  `ISSUES.MD` and `TODO.md` are gone from the repository.

### Added

- **The demo fixture mirrors the environment the captures are taken in.** The TUI pictures
  came from an invented estate — `zpod-dc01`, `zpod-cl01`, `esxi11.cloud.zpod.io`,
  `vsanDatastore` — and the CLI pictures beside them from a real one. Same *kind* of object
  after the last release, never the same object, and a reader invited to compare two
  vCenters. The fixture now carries zcli-qa's datacenter, cluster, three hosts, the two
  datastores under their real names, the five portgroups on `mgmt-domain-cl01-vds01`, and
  the four boxes the captures are about: `zbox-35` and `zbox-36` on their static addresses,
  `zbox-03` and `zbox-04` on the ones DHCP gave them. `vm info zbox-35` on a page now sits
  beside a picture of `zbox-35`.

  What the lab cannot illustrate stays: a datastore cluster, local datastores, standard
  portgroups, a second switch, a host mid-evacuation. Those are the subjects of pages the
  lab has nothing to show for, and a *state* like maintenance mode has to be reproducible
  rather than borrowed from whatever the estate was doing that afternoon.

  Three fixture bugs came out of it, all mine and all found by guards: VMs were spread over
  four hosts when three remained, so a VM whose host had gone lost its cluster with it; two
  new morefs collided with existing ones; and the host rows hard-coded the cluster name
  instead of reading the constant, which broke every VM's path to its cluster.

- **The demo fixture never reaches the network.** `rest.client_for` builds a client from
  `session.env`, and this fixture carries a real `Environment` — so the moment its VMs
  gained a managed object, the data-set section stopped being skipped and started calling a
  live vCenter from inside the test suite. The answer varied with the network, which made
  two screenshots flaky: a picture that sometimes had a section in it and sometimes did
  not. The fixture refuses instantly now, the way a vCenter too old for data sets does.

- **`vm hw upgrade` — raising a VM's virtual hardware version, on both surfaces.** The gap
  had teeth: vSphere Data Sets need hardware 20 or newer, a VM cloned from a template built
  before that arrives at 14, and the feature is present on the vCenter, present on the
  host, and refused on the VM. The tool reported that refusal and could not fix it — the
  four boxes the website's captures are taken on had to be upgraded through raw pyVmomi
  before the data-set pages could exist at all.

  It takes the newest version the host supports unless `--version` names one, and it
  refuses a running VM with the command that stops it. Deliberately *not* scheduled:
  vCenter accepts `ScheduledHardwareUpgradeInfo` and changes the machine at some later
  reboot, which is a thing to ask for on purpose and never a thing to receive because a
  command was typed at the wrong moment. `U` in the actions pane is the same operation,
  uppercase with the others that move or rebuild a machine — not `u`, which is *Available
  Updates* on a host and opens a pane that runs nothing.

  Both surfaces confirm, because an upgraded VM will not run on an older host and this tool
  cannot put the version back. The website gains *Raising a VM's hardware version* under
  Operating, with the upgrade and its refusal both captured live: `vmx-14 → vmx-22`.

- **Every CLI capture is taken against one named environment, on objects that exist for
  the purpose.** They were taken against whatever was connected: a `vm info` of `vcsa` —
  the appliance *serving* the environment, which every power command refuses and which is a
  poor subject for a page about reading a VM — a cluster called `Cluster`, a `find vcsa`,
  data sets on a VM called `guestset01`, and three shots naming a different lab. `zcli-qa`
  is the environment now, and `cloud` appears only where a command is showing off working
  across two vCenters at once: `-e "zcli-qa, cloud"`.

  Four VMs were built for it from the `zbox-13.6` template — `zbox-35` and `zbox-36` on
  static addresses, `zbox-03` and `zbox-04` on DHCP — and the two static ones carry the
  data sets the guest pages read, including one at `guest-access NONE` so the warning about
  a set the guest cannot see is *in* the picture rather than described beside it. A `vApp`
  had to be created for `vapp info` to be a picture of anything: no lab had one, which is
  why the capture named `vapp-info` had contained `vapp list` for releases — a listing
  under a name the website used on a page about reading one.

  Two things surfaced while doing it, both worth knowing: data sets need virtual hardware
  20 or newer and the template deploys at `vmx-14`, so the two static VMs had to be
  upgraded — and `zcli-vsphere` has no command for that. And the OVA on the target carries
  a property the catalog's cached descriptor does not (`guestinfo.zboxtui`, and no
  `ssh_enabled`), so `--props` refused a key the catalog had shown as valid.

- **Seven object types gained a detail-page picture, and two pages stopped showing the
  wrong object.** `test_detail_screen_vm` opened its page by pressing `down` four times
  from the tree root and screenshotting whatever it landed on; the tree's contents changed
  and it landed on a *host*, so the picture called `detail_screen_vm` showed `esxi12 ·
  Host` and the six website pages reusing it illustrated `vm info` with a host page.
  `detail_screen_datastore` had drifted the same way onto a *datacenter*, taking three more
  pages with it. Both passed for two releases, because a snapshot test asserts that a
  picture has not changed and never that it is the right picture.

  Pages are opened by name now, through a helper that raises when the fixture stops
  carrying the object rather than quietly photographing its neighbour. Templates, resource
  pools, distributed switches, datastore clusters, folders and the vSAN datastore gained
  their first pictures, and `related` gained one with the key actually pressed — the
  website's *related* page had paired that command with an untouched explorer.

- **A guard that a page's two captures are about the same thing.**
  `test_a_page_shows_the_same_kind_of_thing_on_both_surfaces` reads the object type out of
  the CLI command and the pane title out of the TUI picture, and fails when they disagree.
  The pairing is the argument this project makes — one codebase answering one question on
  two surfaces — so a page whose halves show different objects does not merely look untidy,
  it disproves the claim the page exists to make. It caught two mistakes in the very change
  that introduced it.

- **The demo fixture's VMs carry a managed object, so the pages gated on one are visible.**
  Ten sections of a VM's detail page read `row["obj"]` — disks, NICs, the CD drive, OVF
  properties, guest filesystems, utilisation — and every fixture row carried `None` there.
  The demo VM page drew three sections; the guards over the other seven were unit tests
  whose result nobody could see, and `OVF PROPERTIES` shipped invisible to every screenshot
  the suite takes for exactly that reason. `_ManagedVM` holds a real `vim.vm.ConfigInfo`
  with the hardware the fixture already built — the `isinstance` checks that matter are
  against the devices, which have always been real `vim` classes — plus guest info,
  `quickStats` and a storage summary taken from the row's own figures, so a page and a list
  cannot disagree about a VM. Templates carry OVF properties because a template is what a
  deploy reads its questions from.

  Three real defects surfaced the moment the fixture stopped being shallow, and each had
  been passing its guard by accident:

  * **The datastore page's first paint went to the vCenter.** `datastore_breakdown` asks
    every VM on the store for its `layoutEx` in one `collect_for`, and returned early only
    when no VM had an object — which was never true against a real vCenter.
    `inventory.cache_only()` now covers `collect_for` as well as `rows_for`, and the
    breakdown waits for the second pass.
  * **The VM page reflows on its second paint.** `UTILISATION` and `NETWORK` are inserted
    *above* sections the fast pass already drew, so everything the reader started reading
    moves down — the exact failure `_fast_sections` documents as "worse than the spinner it
    replaced". Recorded rather than fixed: the fix is a design choice between a fast pass
    that stops at the first section it cannot draw and one that reserves each slot with a
    placeholder. The test asserts the reflow *still happens*, so the entry cannot outlive
    the bug.
  * **The object inspector rendered an `AttributeError` into its pane** when handed
    anything that is not a pyVmomi type. It says what it cannot introspect now.

- **Every capture is taken at one size, declared in one file.** `tools/capture_size.py`
  holds `TUI = (120, 36)` and a CLI width that is the same number, and both the snapshot
  suite and `tools/cli_shots.py` read it. It was nine sizes: a snapshot default plus eight
  per-test overrides, and seven CLI widths — 100, 104, 110, 118, 120, 124, 130 — each
  chosen by whoever hit a truncation that day. The cost is invisible where a capture is
  taken and plain where it is read: the website scales each one to its column, so a
  150-wide shot rendered in smaller text than the 100-wide one beside it, and the two
  surfaces shown side by side were being compared at two zoom levels.

  120x36 comes from what the captures say rather than from a guess about terminals.
  `NARROW_TERMINAL` is 90, so anything from 100 up is drawn in the app's full layout; the
  CLI captures' content has a median width of 95 columns and only four of forty-eight
  exceed 120; and scaled into a page column of about 800px, 120 columns is 6.7px per
  character against 5.7px at 140. `ZCLI_CAPTURE_TUI=100x30` re-takes the set at another
  size — it does not keep two, and the file says so.
  `test_every_capture_is_taken_at_the_one_declared_size` fails on a literal size in the
  snapshot file or a width back in a shot tuple.

### Fixed

- **The website's *wider view* button broke the page on the second click.** It cycled three
  widths — comfortable, wide, and a third that hid the navigation rail — and the third one
  was broken: the rail is the first column of a grid that declares its width in the grid,
  so hiding the rail left the content beside a 280px hole. Nobody reported a missing third
  state; it was reported as a second click that breaks the layout, which is the same thing
  said from outside. It is a two-state toggle now, and it says which state it is in —
  `aria-pressed` and a title that changes, because a toggle that looks identical in both
  states is a button people press twice to find out where they are.

  `tools/webcheck.py` drives it twice at every width it checks and fails on a page that
  scrolls sideways after either click, or on a second click that does not come back to
  where it started. It was already clicking the theme toggle and the picture swap; nothing
  was clicking this one at all.

- **The toggle said the state twice.** `[✓] use as default environment` carried a green
  `yes` after it, and `[ ]` a grey `no` — a second answer to a question the box on the left
  had already answered, in a colour that made the redundant half the loudest thing on the
  row. The word was there so the state did not depend on colour, which is a real rule and
  one the mark already satisfies: `[✓]` and `[ ]` differ in shape, not in hue. It is a mark
  and a label now, which is what `zcli_toggle` is specified as and what the framework's
  own `Checkbox` draws beside it.

- **A test helper could replace the operator's own config, and did.** `config.save()` takes
  a whole `Config`, so a caller that mentions only templates writes every environment, its
  credentials and the default out of existence — and the save is atomic, which makes it
  atomically unrecoverable. A helper that seeds a template catalog was imported out of the
  test suite and run as a plain script, outside the fixture that points
  `ZCLI_VSPHERE_CONFIG_DIR` at a temporary directory. Six registered vCenters had to be
  reconstructed from log lines; the passwords could not be, because they are redacted at
  the sink by design.

  `save()` now refuses when pytest is loaded and `ZCLI_VSPHERE_CONFIG_DIR` is unset — the
  suite is hermetic and conftest isolates every run, so that pair is not a state any
  correct run is in, and refusing is cheaper than being right about which helper was
  careless. `ZCLI_VSPHERE_ALLOW_REAL_CONFIG=1` is the deliberate way out.

  And it keeps the generation it replaced, as `config.enc.prev`, which `config path` now
  prints beside the config itself: a backup nobody can find is not a backup, and the day it
  is wanted is not a day anybody is reading source. `cp` it over the line above and the
  environments are back.

- **`x` then `d` on a template asked which template.** Every other operation on the catalog
  screen applies to `_targets()` — the selection, or the row under the cursor — and
  `deploy a VM from it` alone ignored both and opened a picker over the whole catalog. A
  pane opened on a row and then asking which row reads as a pane that lost the row, and the
  answer was on screen behind it. It deploys from the template in hand now. The picker is
  kept for the case where the question is real — several templates selected — and it then
  offers the selection rather than the catalog. A template that is catalogued but not
  synced to this environment is named, with the key that syncs it, rather than quietly
  replaced by a different one.

  The actions pane's title said `templates` too, which is the screen's name and reads as
  *all of them*. It now names what the operations will apply to: the template under the
  cursor, or `3 templates` where a selection is what they will run on.

- **The deploy form put each OVF property's key on one line and its box on the next.**
  Eight properties filled sixteen lines, and a form that is one decision — hostname,
  address, gateway, DNS — read as a list of unrelated boxes. They share a line now, in the
  `.field` row every other form in this app uses:

      guestinfo.hostname   :  zcli-vsphere-test
      guestinfo.ipaddress  :  10.60.60.21

  The key column is measured from the keys and capped, so a long
  `guestinfo.network.interface.0.address` cannot leave a field two cells wide to type an
  address into. The colon is what makes a column of keys read as a column of *questions*
  rather than two lists side by side, and the catalog's own property sheet takes the same
  shape, because it is the same content one screen earlier. `Toggle` and `Choice` there
  carry no left padding where a text field does: both render a leading space of their own,
  so equal padding put their first visible cell one column right of every input's — a
  column of answers that did not start in a column.

- **Every icon in the screenshot drift report was a box.** `tools/svg_drift.py` inlines
  each capture and strips its `@font-face` rules — they point at a CDN, and a report about
  what changed locally should not reach the network to render. What it did not do was
  replace them: the captures kept `font-family: Fira Code`, Fira Code has no icons, and so
  every type marker in the report was drawn in whatever monospace the reader happened to
  have. A report whose whole subject is how things look could not show how they look, on
  both sides of every comparison. It now embeds the same subset Nerd Font the website and
  the build book carry — 9 KB of base64 in the page, no network — and points the captures
  at it, exactly as `tools/shots.py` does for the site. Colours are still left alone: the
  website rewrites them to CSS variables so a capture can be drawn in either theme, and a
  before/after report has to show what the file actually says.

- **Four glyphs the app draws had never been in the embedded font.** `⏎` in every pane
  footer, `▐` on the toggle, and `‹ ›` between wizard steps: the subset was derived from
  the object registry and from `theme`, and all four are literals where they are drawn, so
  no registry knew about them. They fell back to the reader's own monospace — a footer's
  return symbol in a different face from the words beside it, which is the invisible cost
  that tool exists to prevent. The glyph set is now also derived from the committed
  captures, which is the one source that cannot be behind the app: a picture is what the
  app drew. `test_every_glyph_the_app_draws_is_in_the_embedded_font` walks them.

  Two of those — `⏎` and `◐` — are not in MapleMono NF, or in any Nerd Font tried here.
  They are ordinary Unicode with a fallback everywhere, including the terminal this app
  runs in, and they are named in `NOT_IN_ANY_NERD_FONT` with the reason rather than left
  as a check nobody can make pass.

- **A VM's data sets showed everything about themselves except what was in them.** The
  section drew a name, a key *count*, a size and the guest's access — `com.zpod.beacon
  2 keys · 0 MB · guest read write` — while the keys themselves were already in hand:
  `datasets.sets` asks for them, so the page had them and printed a number instead. Each
  key now gets a row with its value beside it. Values are the part that costs — the API has
  no batch read, so one GET per key — so the page spends a fixed number of them and says
  where it stopped: keys past the eighth in a set become `N more` with the
  `vm guest get-all` that prints them, and a key whose value was not read still draws,
  because knowing `magic_token` is set is most of what the section is for. A value is
  flattened to one line and cut with a marker, which is what stops a PEM block from
  becoming a certificate down the middle of a detail page. Both surfaces, from the one
  function: the section and `vm info -s "data sets"` cannot disagree.

- **The storage vMotion pane listed datastores the VM's host has not mounted.** They were
  greyed, with `not mounted on this host` beside them, on the argument that "why is NFS-09
  not in this list" is a question worth answering on screen. It is a question somebody asks
  once. The cost was a chooser where the rows that could not be chosen outnumbered the ones
  that could on any estate with more than one cluster, and a chooser is read by looking for
  something to pick — every unpickable row in it is read first and discarded. They are not
  candidates, so they are no longer in the list of candidates. A host that reports no
  datastores at all still shows everything: that is *nothing known*, not *nothing mounted*.

- **`shutdown guest` and `restart guest` no longer explain themselves twice.** Their
  confirmations read `asks the guest to shut down — services stop` and `asks the guest to
  reboot — services restart`. The clause after the dash is what any guest shutdown means,
  said at somebody who reached this screen by choosing to shut down a guest.

- **`needs Tools` was printed at people whose Tools was running, and not enforced where it
  was not.** It was a standing note on `shutdown guest` and `restart guest` — on every VM,
  met or not, in the column that otherwise says what an action *does* — and it was only a
  note: both rows were offered as runnable, so Enter reached `ops.shutdown`, which refuses
  without Tools and always did. A prerequisite stated where it does not apply, and not
  enforced where it does.

  It is a precondition now, on the same footing as power state. With Tools answering the
  rows carry no note at all and run. Without it they are greyed, say `requires VMware
  Tools` in the greyed ink, and do nothing on Enter, the accelerator or a double click —
  the same silence `power on` gives on a VM that is already on.

  The rule the design files carried was *a greyed row says nothing*, and it stays that way
  for every reason the page already shows: a VM's power state is in the header, the
  identity section and the tree, so a third copy beside the row is noise. Tools is not
  anywhere on the page, and a greyed row with no reason reads as a bug. So a reason is
  named when the page cannot show it, and only while it is the one blocking — a VM that is
  *off* greys `shutdown guest` for its state and says nothing, rather than volunteering a
  second reason. `zcli-vsphere vm shutdown` has refused without Tools since it was written,
  and names the hard power off in the hint; the pane now agrees with it before the
  keystroke instead of after.

- **The actions pane's title bar and footer stopped mid-pane.** `zcli_actions_modal` — the
  pane `x` opens — is as wide as the actions in it, and its two bars had been given
  `width: auto` to match, on the theory that a child claiming 100% of an auto-width parent
  has nothing to resolve against. It has: the parent takes its width from the children that
  are not percentages, and the percentages resolve against that. What auto bought instead
  was a title bar sized to the title and a footer sized to the footer — 34 cells and 32
  cells inside a pane 60 wide, two coloured strips ending at different columns, which is
  the single most visible way to make a pane look unfinished. They span the pane now, from
  `.pane-title` and `.pane-hints` like every other pane's.

  This was reported three times, and the third one got past the test written for the first
  two. `test_every_skeleton_bar_fills_the_width_of_its_pane` checked that a bar's text
  reaches the bar's own edge — which it did, because `PaneBar` pads to its own width. A bar
  narrower than its pane fills itself and passes. It measures the bar against the pane as
  well now.

  The pane also had no name. `zcli_actions` is the *list* of `key label note` lines, and it
  has two placements: the column beside `zcli_page` on a detail screen, which lists, and
  this modal, which is where a row is chosen and run. [`design/tui.md`](design/tui.md)
  names the modal `zcli_actions_modal` and says what it is — a `zcli_modal` with no shape
  of its own, which is why it is named: so it stays that way.

- **The README was showing three screenshots the app no longer draws, and the drift report
  was built not to notice.** `docs/img/` holds fifteen copies — eight snapshots, seven CLI
  captures — because GitHub renders markdown and a screenshot there has to be a file an
  `<img>` can point at. `tools/svg_drift.py` left that directory out on the argument that a
  copy only ever echoes its source, so listing it twice would teach a reader to skim; and
  the one test on those files asked whether they *existed*, which they do, permanently,
  from the moment they are first written. Neither half asked whether a copy still matched
  what the tests render, and `palette`, `mount` and `logs` had missed a regeneration:
  three pictures of this app on the page most people read first, still in Textual's old
  panel colour while every other picture had moved to this one's. The echo argument is
  sound only while somebody recopies, and nothing was checking that somebody had. So
  `docs/img/` is a third surface of the drift report, with its own section and its own
  line in the summary — the copies are compared with the last release exactly like their
  sources — and `test_every_readme_picture_is_the_picture_its_source_shows_today` fails
  when a copy and its source disagree, naming each one and the command that fixes it. A
  picture that ships is a picture the tool reads.

- **A VM's data sets are on its page.** A `DATA SETS` section, read-only: one row per set
  with its key count, its size and — on every row — what the *guest* is allowed to do with
  it, plus a line naming any the guest cannot read at all. That last one is the trap the
  feature has: a set written at `NONE` accepts the write, reads back correctly from
  vCenter, prints a tick, and is refused every entry inside the machine it was written for.

  Still no pane and no editing — `vm guest` is where they are written, and that decision
  stands: the feature exists to be driven by something that is not a person, and a form to
  fill in is the wrong shape for it. *Listing* them is the other question, and it is the one
  a detail page is for. A VM carrying a data set is configured by something invisible from
  anywhere else on that page.

  In `pageview.py` like every other section, so `vm info -s data-sets` prints the same
  thing. Absent rather than broken where there is nothing to say: no data sets, no session,
  or a vCenter old enough never to have heard of them.

- **The design files say whose opinions they are.** `design/README.md` opens by saying that
  the density, the palette, the glyph set and what confirms are one person's taste applied
  everywhere rather than settled per screen — that they are the design authority and not a
  menu, and that "the framework's default" is not a neutral choice either but somebody
  else's opinion arriving one widget at a time. The website, the README and `--help` now
  say **opinionated** in the first sentence, because a reader deciding whether to use this
  is better served by knowing that than by discovering it.

- **`zcli_confirm` is a named element.** The yes/no dialog had no name in the design files,
  which is exactly the gap the vocabulary exists to close. It has a section and a wireframe
  now: what goes in the title, what goes in the body, the two keys, and the rule that it
  states the consequence rather than just asking.

- **Every power action asks first, and what cannot be undone is marked.** `power on`,
  `shutdown guest` and `restart guest` ran on one Enter in a list you arrow through;
  `power off` and `reset` already confirmed. All five do now, and so do the vApp's three,
  which reach every member at once. Each confirmation says what *that* call does rather
  than carrying a generic warning — a guest shutdown is polite to the operating system and
  abrupt to whoever is using what it serves.

  **What cannot be undone is marked on the confirmation, not in the list.** `destroy` and
  `delete template` get a red title bar, a `⚠` beside the action's name and the consequence
  in red instead of amber — on `zcli_confirm`, which is where the decision is actually made
  and where there is room to say what will be lost. A red row in a list you are arrowing
  through colours a choice nobody has made yet. Every other confirmation looks identical,
  which is what makes this one different rather than merely loud. Destructive is a flag on
  the action, never inferred from its label: "delete template" removes a catalog entry and
  "destroy" removes disks, and a check that greps for a word misses the next verb somebody
  uses.

  **An action that cannot run is greyed out and says nothing.** It used to print `needs on`
  beside the greyed row, which restates what the grey already said, in the column otherwise
  carrying what an action *does* — and a list where half the notes explain absence reads as
  a list of problems rather than a list of operations.

  Adding the confirmations hid something on the way: the note beside `shutdown guest` said
  `needs Tools`, and a confirmation took its place. A prerequisite is what you need while
  *choosing*, and the confirmation is shown in full one keystroke later — so the note wins
  where an action has both.

- **The storage vMotion pane's progress no longer touches its own footer.** `zcli_result`
  had a rule for the vMotion pane, a copy of it for cross-vCenter vMotion, and nothing at
  all for storage vMotion — which came up with no margin, its progress bar flush against
  `zcli_panel_hints` while the two panes beside it had a blank line either side. The bar
  also shared a line with the sentence naming the target, so the sentence wrapped and took
  the balance of the pane with it; it is on its own line above the bar now, which is what
  the vMotion pane worked out and this one never got. One rule for all three result lines,
  and a test that fails if a fourth pane is written without one.

  It survived because all four migration snapshots were of the chooser, where the result
  line is empty. There is a picture of a move in progress now.

- **Expanding a row no longer reloads the page it is on.** `b` on a host shows each NIC's
  card name, and `e` and `b` on a datastore open its disk lists and its disk groups. Every
  one of those strings was already in the data the page read when it opened — the toggle
  only decides whether the row prints it — but each keystroke went back through the full
  build: the prefetch was dropped, the host's whole configuration was read out of the
  vCenter again, and the loading spinner went up over a pane that was already correct. It
  looked like a reload because it was one. The three toggles redraw from what the page
  already has, and the host's configuration is read once per page rather than once per
  keystroke.

- **The network page stopped cutting a NIC's label to eight characters.** `Network adapter
  1` read as `Network…` on a 200-column terminal with half the pane empty beside it — a cut
  made to fit a width nobody had measured. Both variable columns ask for what their longest
  value needs and are only cut when the two together do not fit the pane; the portgroup name
  gives way first, since it is repeated on every row of a VM and the page is titled with it,
  while the label is the only thing saying *which* NIC this is.

- **The notification badge follows the theme.** Textual styles its own `Toast` from its own
  design tokens, and this app pins those to the dark set because its colours come from a
  table of its own — so the badge stayed dark whatever `--theme` said. On a light terminal
  that is dark-theme ink on a dark card over a light page, which is the one thing on screen
  a reader cannot read. Reported after clearing an alarm. It reads the same palette as
  everything else now, severity colours included, so a warning is the same amber wherever it
  appears.

- **`-v`'s own help said something that does not run.** It read `-v debug, -vv protocol`,
  which is a legend and looks exactly like a command line — so `-v debug` gets typed, and
  `debug` is parsed as the command rather than as a value, because `-v` counts rather than
  takes one. It says `Repeatable: once for debug, twice for protocol traffic` now. `-vv`
  always worked; nothing about it was visible at the point where somebody was reading how
  to use it.

- **The NIC pane can connect and disconnect a leg, and it is `n` that opens it.** `c` and
  `d` on the highlighted adapter. The pane could already move a NIC between portgroups and
  could not do the simpler thing beside it — and pulling a leg out is how you take a VM off
  a segment without editing anything you then have to remember to put back: the portgroup
  is still recorded, so reconnecting is one key rather than finding the network again. Only
  on the NIC list; the portgroup stage has a filter box focused, where a bare letter is a
  letter being typed.

  These are **context** shortcuts, and the app-wide rule that a key means one thing does
  not reach inside a pane. That rule is for the keys pressed without looking — the global
  and navigation ones — and there are not enough letters to hold every pane to it as well.
  The guard now says so, naming the two exceptions and why: `d` is `destroy` on the actions
  pane, and what it does here is unplug a virtual cable, so the worst outcome of a misfire
  is pressing `c`.

  The action that opens the pane moved from `w` to `n`, which is the letter anybody guesses
  for a network. It had been `w` for wiring because `n` was once "new snapshot" — and the
  guard keeping snapshots read-only was asserting that by *letter*, so it reserved `n`
  against a feature that has not existed for years. It asserts it by label now, which is
  what it always meant.

- **`q` closes the NIC pane.** Every other pane takes `escape,q`; this one took `escape`
  alone, on the reasoning that its filter box would swallow the letter. That is Textual's
  rule already — a focused `Input` consumes printable keys before a screen binding sees
  them — and the events pane has bound both beside its own filter the whole time.

- **Every framework widget is dressed in this app's theme, on its bare type.** The NFS
  wizard's step with the text fields on it came up in Textual's own theme — bordered, three
  lines tall, in a palette this app does not use — and it had survived because all three
  snapshots of that wizard were of steps the app draws itself. `Input`, `Checkbox` and
  `Static` have base rules now, and the per-pane rules only say where they genuinely
  differ. `Static` was the quiet one: unstyled text was painting Textual's `#121212` in
  twenty places rather than this app's panel colour.

  This is the third time the same shape of bug has shipped — the scrollbar was declared
  nine times, `Input` five, and each time the thing written next got the default. A test
  fails now if a widget type has no rule on its bare type, and the wizard's field step has
  the picture it never had.

- **Every filter box looks like every other one.** The six declarations that make a filter
  a single line with no chrome were copied per id — palette, picker, events, search — and
  the NIC pane's box was left out of the copying, so it came up in Textual's own `Input`
  styling: bordered, padded and three lines tall, in a pane where every other filter is one
  line. It is one rule now, naming all five. A style written once cannot be forgotten the
  fifth time.

- **`-vv` says what was asked for, not just how long it took.** The second `v` was already
  the TRACE tier and nothing was logged at it, so it behaved exactly like `-v`. Now every
  batched read names its arguments before it makes the call — the type, the root, whether
  it recurses, and the property paths in full — so `soap.PropertyCollector
  .RetrievePropertiesEx 34ms` comes with the thirty-one paths that made it 34 ms. Paged
  answers say how far they had got when they asked for more.

  The one worth having is the third: **a property read the prefetch missed is logged where
  it happens**, with the type and the name. `PREFETCH` seeds what a page is known to want
  and everything else is fetched one at a time on whatever thread the renderer is on, which
  is the shape of every "why is this page slow" so far — and finding which property caused
  it used to be a bisect. It is a line now, and the fix is one entry in a tuple.

  No `-vvv`: the ladder is two rungs and the top one now carries something. A third would
  be a level nobody could describe.

## [0.3.0] — 2026-08-23

A minor bump rather than a patch, and deliberately: **this release renames commands, removes
two, and changes three `--json` fields.** Anything scripted against 0.2.5 should be read
against the table below before upgrading. Nothing is on PyPI yet, which is why these are
being made now rather than frozen by a version number — and why no aliases were kept for the
renames, except the two group spellings noted.

### Breaking

**Commands renamed.**

| Was | Is | Why |
|---|---|---|
| `net …` | `network …` (`net` still works, hidden) | a group called `net` reads as an abbreviation of something, and which something is what `--help` is for |
| `ds …` | `datastore …` (`ds` still works, hidden) | same |
| `vm templates` | `vm template list` | the last plural in a tree that had been swept singular |
| `tasks` / `events` | `task` / `event` | as above, including `vm task` and `vm event` |
| `updates` | `env version` | a command called `update` that has never applied one; it belongs to the group whose subject it already was |
| `tag create` | `tag add` | `add` everywhere else |
| `template force-sync` | `template sync --force` | the only hyphenated verb, and the only place "the same thing, harder" was a separate command |
| `vapp add` / `vapp remove` | `vapp vm add` / `vapp vm rm` | they sat beside `vapp create` / `vapp rm` with the opposite blast radius — one takes a VM *out* of the container, the other destroys the container |
| `datastore vmknics` | `host vmknics` | a VMkernel port is a property of a host; it lived under `datastore` because the one thing consuming it was `datastore add --vmknic` |
| `list --show` | `list --fields` | `find` already called it that |
| `env test --all` | `env test --all-envs` | the spelling the other nine use |

**Commands removed.** `vapp order`, `vapp order-set` and `vapp vm add --group`. The
start-order table is gone from both surfaces, from `vapp info --json` and from `vapp list`'s
`GROUPS` column. **vCenter still runs a vApp's members in the order the vApp declares** —
that is `PowerOnVApp_Task`, delays and wait-for-Tools included, and `vapp on` still warns
when a member waits for Tools. This tool no longer reads that table back, prints it, or sets
it.

**`--json` payloads.** Three fields changed, each because it disagreed with every other
command:

- `env version --json` emits `env`, not the internal `_env`.
- `find`, `ls` and `related` emit `type`, not `tag`.
- `template list --json` emits `null` for an environment that would not answer, where it
  emitted `false` — the same word as "this vCenter does not have it", which leads to the
  opposite action.
- `vapp info --json` no longer carries `start-order`.

**Four TUI keys moved**, each because it meant two things: vApp suspend `u` → `z`; host
exit-maintenance `x` → `M` (`x` is the actions pane everywhere); host services `r`/`e`/`d` →
`R`/`b`/`B`; mount select-all `a` → `^A`.

**Errors now go to stderr.** `2>/dev/null` used to hide nothing, and a failure landed inside
a payload being piped to `jq`.

### Added

- **vSphere Data Sets — configuring a machine you cannot reach.** `vm guest set`, `get`,
  `list`, `delete` and `get-all` write key/value data onto a VM's vCenter object, and
  VMware Tools inside the guest reads it over the hypervisor backdoor with
  `vmtoolsd --cmd 'datasets-get-entry …'`. No route, no port, no address, no credential.
  The case it answers is the one with no other good answer: an appliance cloned from a
  template has no address yet, and the thing that would give it one is the thing that needs
  a network to arrive.

  Two details are worth knowing before the first use, because both fail in the direction
  that looks like success:

  * **Every data set declares who may read it, from the host side and from the guest side**,
    each `NONE` / `READ_ONLY` / `READ_WRITE`. A data set created with `guest=NONE` accepts
    the write, reads back correctly from vCenter and prints a green tick, and the guest is
    refused every entry in it. `vm guest set` defaults it to `READ_ONLY` and every reading
    command says so out loud when it is not. Measured, not assumed: at `NONE` the guest can
    still *list* the data set's name and description — `NONE` protects the contents, not the
    existence, so a description is not a place for a secret.
  * **The VM needs virtual hardware version 20 or newer**, on top of vCenter and ESXi 8.0
    U2. A VM cloned from an older template answers `The operation is not supported.` and
    names neither cause; this says which, and that a vCenter without the feature is a
    different error again.

  `--json` on every reading command, `--from-file` (and `-` for stdin) for values with
  newlines in them, `--dry-run` and a confirmation on `delete`, and `get` writes the value
  byte-exact with nothing added so `ADDR=$(zcli-vsphere vm guest get edge01 address)` works.

  This is a **REST-only** API — there is no `DataSetsManager` anywhere in pyVmomi, in any
  build — so it goes over the vSphere Automation API through the client that already exists
  for tags.

- **`vm guest set-all` — a whole configuration in one command.** Configuring a machine you
  cannot reach is never one key: it is a VLAN id, two interface names, a management subnet
  and the packet filter, and an appliance holding an address with no gateway is worse off
  than one holding nothing, because the first looks configured. Three sources, applied in
  that order so the last wins: repeated `--set key=value`, `--from-json` (a flat
  `{"key": "value"}` object, `-` for stdin — the shape a CI job already emits), and
  `--from-env-file`. `--dry-run` prints the plan with each value's size and line count;
  `--json` reports per key.

  Values are strings and are never coerced — a JSON number or a nested object is refused by
  name, because writing `"4093"` on somebody's behalf makes the guest's comparison a
  coincidence rather than a contract. There is no batch call in the API, so this is one
  round trip per key: everything checkable is checked before the first one goes out, the run
  stops at the first refusal, every key after it is reported *not attempted* by name, and a
  partial write exits non-zero so a pipeline does not go on to boot the appliance.

- **The guest can write back, and now it is documented.** A data set created with
  `--guest-access READ_WRITE` accepts writes from inside the VM with
  `vmtoolsd --cmd 'datasets-set-entry …'`, so an appliance can report the address it chose
  or a build can say it finished — with no route to anything. Measured rather than assumed:
  a guest write is visible to the command line **within the poll resolution** (~250 ms) and
  **nothing is cached**; the guest **cannot create** a data set, only write into one the
  host made; `READ_ONLY` and `NONE` both refuse it loudly with `access-denied`, so this
  direction has none of the silence that makes `guest=NONE` a trap; and a guest-written
  value carries **no provenance** — vCenter records nothing about who wrote it.

- **Every section of every detail page is also a command.** `host load esxi11` is
  `host info esxi11 -s load` down to the byte — it *is* that call, with `--section` bound by
  a factory built from `info`'s own signature, so a flag added to `info` arrives on all sixty
  of them the same day. `pool cpu`, `cluster drs`, `vm storage`, `host vmkernel-ports`:
  seven types, every section each of them can draw. Hidden from `--help`, because ten more
  lines per group would bury `list` and `info`, and named in `info`'s own help instead.

- **`ls --tree`, with `--depth N`.** Built on the same `inventory.ls` the flat listing uses,
  so whatever one level shows, the tree shows for all of them.

- **`ls` of a folder shows the vApps in it.** A vApp lives in two hierarchies and this tool
  builds its path from the compute one, so no prefix walk down `/dc/vm/…` could ever reach
  it: a folder holding six vApps listed the one sub-folder and stopped.

- **`find` takes a moref**, matched exactly — `vm-10` deliberately does not match `vm-1040`.
  A moref is the identifier most often *in hand*, since every task, alarm, log line and
  `--json` payload carries one, and "which object is `vm-1040`, and where does it live" was
  the question this search could not answer.

- **`host vmknics` says what each adapter *is*.** The old listing printed
  `esxi11  vmk0 vmk1 vmk10 vmk50` — four names and no facts, on a command whose whole
  purpose is picking the adapter on the storage subnet. It now prints the address, netmask,
  gateway, VLAN and services, with columns measured across every host in the answer so the
  rows line up down the page. Two of those were not being read at all: a gateway belongs to
  the TCP/IP stack a port sits on, and a VLAN to the portgroup behind it, so both read as
  absent from the vnic itself.

- **`-n/--limit` on every listing, and on `find`, which had none** — a broad search across
  four vCenters printed everything. `0` means everything; `task` and `event` keep 20, because
  a history has no end. On a grouped `find` the limit is *per group*, since a global cut
  would drop whole types depending on the fixed group order.

- **`list --sort` takes a `-` prefix to reverse**, and keeps empty rows last, through the
  same code `find --sort` uses. It had its own two-line sort with neither.

### Changed

- **The spinner counts.** `render.working` now yields a callable that rewrites its line, and
  `vm guest set-all` uses it. At about 13 keys a second a two-hundred-key bundle is sixteen
  seconds, and a status line that never changes cannot be told from a hung command.

- **The README's command table is generated from the command tree.** It had been typed by
  hand and sixteen of its commands did not exist — `snap create`, `snap revert`,
  `snap rm-all` (snapshot *mutations*, in a tool whose tests forbid them), `vm suspend`,
  `host vms`, `ds ls`, `cluster pools`, `env edit`, and an `updates` that had become
  `env version`. Nothing caught it: the existing guard reads `zcli-vsphere …` lines, and a
  table cell holding `` `add` · `list` `` is not one. `tools/readme_commands.py` writes the
  table now and a test fails when the file disagrees with the CLI.

- **Four keys that meant two things each.** `u` was both *available updates* and *suspend a
  vApp* — suspend is `z` now. `x` opened the actions pane everywhere and *exited maintenance
  mode* on a host — that is `M`. On the host services screen `r` was both *refresh* and
  *restart the service*, and `e`/`d` were the boot policy where they are edit and delete two
  screens away — those are `R`, `b` and `B`. In the mount pane `a` selected every host where
  `a` *adds* on two other screens — select-all is `^A`, the spelling the template manager
  already used. The guard that should have caught all four walked nine of the twenty-two TUI
  modules, named in a hand-written list; it discovers them now, and covers 39 screens instead
  of 20.

- **Errors go to stderr.** `print_error` wrote to stdout, so `2>/dev/null` hid nothing and a
  failure landed in the middle of a payload someone was piping into jq. They are recorded
  into `--svg` and `--html` exports either way — a picture of a failing run without the
  reason it failed is a picture of nothing.

- **`env version --json` says `env`, like every other command.** It emitted the internal
  `_env` marker, so a script reading `.env` across two commands got a field from one and
  nothing from the other.

- **`find`, `ls` and `related` say `type` in `--json`, like every other command.** They
  built their payloads by hand and used `tag`, this codebase's internal name for the same
  thing — so the first command a script reaches for disagreed with every listing about what
  the type of an object is called. Both of these are breaking changes for anything already
  parsing that output; they are made now, before the tool is on PyPI, rather than being
  frozen by a version number.

- **`--long` says what it does.** Its help described only the inventory-path column; it has
  also expanded the fields a detail page keeps behind a `▸` — a NIC's model name, the usual
  reason to reach for it — since 0.2.5.

### Fixed

- **A data set description may be 4096 bytes, not 1024.** The limit was taken from the
  metamodel's own field documentation and it is wrong: bisected against a live vCenter,
  4096 is accepted and 4097 refused. This tool had been refusing descriptions vCenter would
  have written — a limit invented on the operator's behalf, which is the same class of fault
  as one silently exceeded. The other two were right and are now pinned by a guard that
  asserts each is *inclusive*: a key is 4096 bytes and a value is 1 MB exactly.

  Measured at the same time, and worth knowing before you automate against it: **nothing
  caps the total** — forty 1 MB entries went into one data set without a refusal — and the
  **guest's** ceiling is far lower and is not a value limit at all. 65 404 bytes is accepted
  and one more is refused, which is 64 KiB minus the JSON envelope, so it moves with the
  length of your data set name and key. Over it, Tools fails on the channel rather than the
  data and writes nothing at all.

- **One rule for naming an object, wherever you type it.** `host vmknics esxi11` resolved
  and `host info esxi11` answered `no object named "esxi11"` — on the same vCenter, for the
  same host, in the same session. `host vmknics` carried a short-name fallback of its own
  and the shared resolver did not, so which spellings a host answered to depended on which
  subcommand you reached for.

  The frame that fixes it is that a name in vCenter is whatever the host was *registered*
  as, and that is a property of whoever added it rather than of the host: one lab holds
  `esxi11.cloud.zpod.io` and another holds `192.0.2.50`. So the rule is now
  `inventory.names_the_same`, it is the only one in the tool, and it accepts the registered
  name exactly or — when that name is a dotted hostname — the part before the first dot.
  An address is never shortened, so an IP-registered host answers to `192.0.2.50` and
  `192` is still not found; two hosts registered `esxi11.a.io` and `esxi11.b.io` both answer
  to `esxi11` and stay an error naming both, which is the resolver's existing refusal to
  guess. Exact beats short: a host really registered as `esxi11` is that host.

  It is on the resolver rather than on hosts, so `vm`, `datastore`, `network`, `cluster`,
  `pool` and the rest get it too — all 77 call sites — and an appliance registered as
  `appliance.corp.example` answers to `appliance` for the same reason a host does.

- **A template on an unreachable vCenter is unknown, not *not synced*.** `template list`
  turned an environment that would not answer into an empty set, so its column showed the
  same `-` as a vCenter that genuinely does not have the template, and `--json` reported
  `false`. The two facts lead to opposite next actions. It is `?` in the table and `null` in
  the payload now, with the environment named on stderr.

## [0.2.5] — 2026-08-21

### Added

- **Storage vMotion, on both surfaces.** `x` then `S` on a VM: the datastores its host can
  see, each with the one number that decides a storage move — what the target would be at
  *once this VM lands on it*. `20% → 25%` and `94% → 99%` are different decisions and
  neither is visible from the two numbers it is computed from. The candidates are what the
  VM's **host** can see, since a datastore mounted on three hosts of a four-host cluster is
  not a candidate for a VM on the fourth; one that is not mounted is listed and greyed
  rather than hidden, because *why is NFS-09 not in this list* is a question and the answer
  belongs on screen. What has to fit is what the disks **occupy** rather than what they
  were provisioned as — a thin 200 GB disk with 8 GB written moves 8 GB. vCenter is asked
  about every candidate before the list settles, and the relocate is followed with a real
  progress bar: it is minutes, and vCenter reports genuine progress for it. On the command
  line it is `vm move --datastore`, which already existed and is the same relocate.

- **A setting for console links in full.** F10, beside the other two settings that are
  about what your terminal can cope with. Off — the default — shortens the middle of a
  ~250-character URL, which is an opaque one-shot ticket; on shows the whole thing for a
  terminal whose selection copes with a wrapped line, or for reading the ticket itself.
  `^Y` copies the whole link either way.

### Changed

- **The command names are singular.** `tasks` and `events` were plurals in a tree of a
  hundred and twenty singular names — `vm`, `host`, `alarm`, `snapshot` — so they are
  `task` and `event` now, along with `vm task` and `vm event`. The plurals were kept as
  hidden aliases for a day and then removed: nothing outside this repository had run one,
  and a name that works and is not documented is a name somebody finds and depends on.

- **`updates` is `env version`, and it draws a tree.** Renaming it singular made it worse:
  a command called `update` that has never applied an update and never will. It moved
  instead, to the group whose subject it already was — `env list`, `env info`, `env test`,
  `env version` — and stopped being a flat table. The environment is the root, its vCenter
  hangs off that, and its hosts hang off the vCenter, because three hosts thirteen releases
  behind in one cluster is *one* problem and a flat listing left the reader to work that
  out. Each environment says how far behind it is, coloured by its worst member; one that
  is current says nothing rather than `0 behind`. The same shape whether you name one
  environment or ask for all of them, and the run-wide "which vCenter am I on" line stays
  quiet here, because the tree's own root already says it.

- **`ls` works wherever `list` does.** Sixteen listings, and `ls` is muscle memory from
  every shell anybody has used. Registered by walking the command tree rather than typed
  out sixteen times, so a listing added tomorrow answers to both. Hidden from the help,
  because a help page that shows every command twice is a worse help page.

- **A running task is a play mark, in blue.** It was the same grey dot as *queued* and
  *unknown*, which reads as nothing to report on the one row whose answer has not arrived
  yet.

- **Shift+Q quits from anywhere.** `q` goes back one screen, which is right until you are
  four panes deep and want out. Not on the footer or in the help: it is a convention, like
  Ctrl+C, and a keymap that advertises two ways to quit spends a line saying so.

### Added

- **`task` filters: `--user`, `--name`, `--message`, `--since`, `--until`.** A hundred rows
  of the same six verbs is not an answer. Each filter is a case-insensitive substring — or
  a regular expression wrapped in slashes — and the timeframe takes `30m`, `2h`, `7d`, `1w`
  or a date. `zcli-vsphere task --user root --since 2h`, `task --name snapshot --all-envs`,
  `task --message NFS-05`. They are applied after the history is read, so `-n` is how many
  tasks are read and the filters decide how many you see.

- **Each physical NIC's card name, behind an expand.** `Ethernet Controller X710 for 10GbE
  SFP+` is the first thing a vendor asks for and it is longer than the address, the link,
  the driver and both firmware versions together — so the row carries a triangle and `b`
  shows them, the same key and the same gesture the datastore page uses for its disk
  groups. `--long` is the command line's spelling of the same thing, and `--json` carries
  `model` and `vendor` on every NIC whether anybody asked or not. The name was never shown
  anywhere: it lives on the host's PCI device list rather than on the NIC, which is why.

- **A failed task says why in the listing.** The error on a task in `task`'s own output was
  vCenter's `msg`, which for a failed mount is the empty template; it reads the same field
  the rest of the tool now reads.

## [0.2.4] — 2026-08-21

### Added

- **Mount an NFS datastore on more hosts, and add new ones.** Asked for: pick a datastore
  in the Storage lens and put it on the hosts that are missing it. `m` in its actions pane
  lists exactly those hosts — never every host with the mounted ones ticked, because a
  ticked box reads as something you could untick — and Enter mounts on the ones you pick,
  one line each: a spinner while it tries, then a tick, or the host's own words. They run
  in parallel, because one host with a firewall in the way should not hold up the other
  three.

  `+` adds a new share, in five steps: NFS 3 or 4.1 (4.1 says *not implemented* rather
  than pretending), the name, server and folder with read-only and adapter-binding flags,
  the hosts, the VMkernel adapter — one for all of them, or one per host on the second tab
  — and a recap, because the last moment a typo is cheap is before four hosts report the
  same refusal. `ds mount`, `ds add` and `ds vmknics` are the same operations on the
  command line, with `--json` carrying a result per host and exit 7 when some of them
  failed.

  The adapter binding is real and was checked against a live host: bound to an adapter on
  the wrong subnet the mount answers *unable to connect to NFS server*, and bound to the
  right one it mounts. ESXi does not report the binding back afterwards on NFS 3, so
  nothing here claims it does.

  `--dry-run` reads a mount back before it runs — the share, the hosts and the adapter each
  one would use — which is worth having on exactly these two commands, since a folder with
  a typo and an adapter on the wrong subnet look identical until every host has answered.
  It is also the only form of them the website may photograph: the capture tool refuses
  both verbs outright and lets a dry run through only when the flag is present *and* the
  verb is on a checked list, because "it would not have changed anything" on its own is the
  reasoning that shut a vCenter down once already.

  **There is no unmount**, and a test enforces it — the same rule the snapshot commands
  follow. A datastore with a running VM on it is not recoverable from this side of the
  API, the consequences land on machines nobody was looking at, and the operation reads
  identically to the safe one right up until it does not.

### Fixed

- **The source distribution stopped shipping the website.** `docs/` is a generated site and
  a generated build book — ten megabytes of inlined SVG that nobody installing this needs
  and that is one click away on GitHub. The sdist is 1.4 MB rather than 5.7 MB; the wheel
  was always source-only. Both pass `twine check`, and nothing here depends on `uv`: the
  project is plain hatchling, `pip install` into a venv works and is tested.

- **`--dry-run` works after the command, not only before it.** It has been a global option
  since the first destructive command and was never in the table that hoists global flags
  past a subcommand, so `vm rm zbox-01 --dry-run` — the way anybody would actually type it
  — answered *no such option*.

- **A failed operation says what the host actually said.** vCenter reports a failed NFS
  mount as `An error occurred during host configuration: .` — a template with an empty
  slot where the reason should be — and puts the reason in a `faultMessage` beside it,
  wrapped in "Operation failed, diagnostics report:" and finished with a VSI node
  reference that means something to VMware support and nothing to anybody else. Every
  fault in this tool now reads that field and prints the sentence between the two: *the
  NFS server denied the mount request*, *cannot open volume*, *unable to connect to NFS
  server* — three different problems that were one shrug.

- **Ctrl+C quits.** Textual 8 took the key for copy-selection and left a notification in
  its place — *press Ctrl+Q to quit* — which is an answer to a question nobody asked: the
  muscle memory for "get me out of this" predates both this app and the framework. It
  quits, unless there is text selected, in which case it copies that: the one case where
  the other meaning is the one that was wanted, and quitting on a keystroke somebody
  pressed to copy is the more expensive of the two mistakes.

- **The clipboard reaches the machine you are sitting at, over ssh.** `pbcopy` and
  `xclip` write to the clipboard of the machine the *process* is on, and the failure that
  matters is not the remote box with no helper — it is the remote box that has `xclip` and
  an X display, copies the path successfully, and leaves you pasting whatever was on your
  own clipboard before. Over ssh the terminal is now asked first, with OSC 52, which the
  terminal emulator turns into a clipboard write on its own machine; locally the helpers
  are still preferred and OSC 52 is the fallback for a machine that has none. Wrapped for
  tmux and screen, which swallow escape sequences they are not asked to pass through, and
  refused rather than truncated past what a terminal will take — pasting something that
  looks complete is the worse outcome. Both surfaces share one definition of "over ssh".

### Added

- **The mouse can be handed back to the terminal.** A new **INPUT** section in F10 with one
  switch. Off does not mean the app ignores mouse events — it means the app never asks for
  them: Textual's driver is started with mouse support off and the tracking sequences are
  never written, so the terminal keeps its own selection, its own scrollback and its own
  middle-click paste. An app that captured the mouse and then dropped the events would have
  taken all three away first, which is the state anybody turning this off is trying to
  escape. Every key still works; nothing else changes. Toggling it reaches the running
  driver rather than waiting for a restart, and where it cannot — a driver with no such
  thing — the pane says the setting takes effect next launch instead of pretending.
  `zcli-vsphere tui --no-mouse` does the same for one run without saving it: the flag
  decides when it is given and the setting decides when it is not, which is the precedence
  every other flag here follows.

- **The website has both themes too, from one set of captures.** A light site could have
  meant capturing all 162 screenshots a second time, against a lab, forever after. It does
  not: every capture is inlined into the page rather than loaded as an image, so a `fill:`
  inside one can read a CSS variable from the document. Each is rewritten at build time —
  `#61bc8d` becomes `var(--c-61bc8d)` — and the variable is defined twice. One capture, one
  switch, and the pictures follow the page.

  The 21 palette roles map exactly; the hundred-odd composites a terminal paints when a
  translucent overlay lands on a background are converted by *where they sit* between the
  ground and the text, in OKLab, keeping hue and chroma — so a hovered row stays a hovered
  row rather than becoming a dark stripe on a white page. The toggle is in the rail, it
  remembers what you chose, and it follows `prefers-color-scheme` until you do.

  One trap worth writing down: `fill="#171c24"` on an element is a presentation attribute,
  and those cannot read a variable — `fill="var(--x)"` is not ignored, it is invalid, and
  the element renders **black**. Those keep their hex and gain a `style` attribute beside
  it, which is a declaration, can read the variable, and wins. The browser check drives the
  switch on every page at three widths and fails on a black one; a test fails on a page
  that paints with a colour of its own.

- **A light theme, and a switch for it.** Asked for: the palette was built for a dark
  terminal and there was nothing else. There are two now, on both surfaces, because a
  light-terminal user reading `vm list` has the same problem as one reading the TUI.
  `--theme dark|light|auto` on the command line, the same three in **F10**, and `auto` is
  the default: it asks the terminal what colour it is painted with an OSC 11 query, which
  is the one method that works over ssh, since the reply comes from the terminal you are
  sitting at rather than the host the tool is running on. A terminal that will not answer,
  no tty at all, a platform without termios — every path ends in dark rather than in a
  delay or a traceback.

  The light palette is *this* theme for a light terminal rather than somebody else's
  borrowed for the occasion. Catppuccin Latte was tried first and dropped: it is a fine
  palette, it is not this one, and a light theme that disagrees with the dark theme about
  what green means is two themes. Every role keeps its dark counterpart's exact hue and as
  much of its chroma as sRGB will hold — a test measures the drift and fails past 12° — so
  amber is the same amber and the categorical hues stay as far apart as they were.

  Two things could not be mirrored literally. The ground is the dark ground's own hue at a
  lightness a page can be looked at all day: cool blue-grey, off-white rather than white,
  because white is a lamp. And the spread is compressed — the dark theme runs from 4.1:1 to
  11.7:1 against its ground, which on a light background is the difference between reading
  and being shouted at. Every signal colour lands in one band near 5:1, and the text at
  9:1 rather than 11.7, since black on near-white is the pairing that actually hurts. A
  ground keeps its *distance from the text* whichever side of it the text is on, so the
  status bar is darker than the body in one theme and lighter than it in the other.

  Two structural changes came with it. The TUI's stylesheet held 179 colours, thirty-four
  of them the same background and two of them `#1E242E` and `#1E242D`; it reads `$zc-`
  variables now, fed from the palette in force, so both themes are one file. And nineteen
  tables around the app had frozen a colour at import — the log viewer's levels, an alarm's
  severities, a task's states, every type descriptor — which under two palettes means the
  light theme drawn in the dark one's colours. They name a role and resolve it where they
  draw; a test walks every module in the package and fails on the next one.

## [0.2.3] — 2026-08-20

### Fixed

- **`find --fields … --json` returns values.** `"capacity": "1006.9 GB"` — the last path
  still building its payload out of the printed text, on the one command whose whole point
  is choosing what a script gets. It reads each column's declared machine value now, the
  same one `vm list --json` reads; a raw vSphere property comes back as vCenter reports it,
  and one the object does not have is `null` rather than an em dash.

- **The console pane offers the two links that work.** The HTML5 console link never opened
  one: the vSphere Client answered *Input is required* to it, and went on answering that
  with every parameter present, with the certificate thumbprint filled in correctly, and
  from a browser already holding a vSphere session. `webconsole.html` expects state a link
  cannot carry, so building the URL more carefully was never going to be the fix, and a
  link that does not work is worse than one that is not offered — it looks like the
  feature. In its place: the VM's own page in the vSphere Client,
  `/ui/app/vm;nav=h/urn:vmomi:VirtualMachine:…/summary`, which is what an operator would
  have navigated to by hand, works from any browser that can log in, and has the console
  one click away. `b` copies it, `o` opens it, `v` is still VMRC.

- **`env list` and the other hand-built listings use the terminal they have.** Reported:
  `administrator@timetest.zpod…` and a hostname cut mid-domain, on a wide terminal with
  sixty cells of empty space to the right of them. The object listings were fixed for this
  once; the eleven tables written by hand — environments, tags, templates, macros, key
  sequences, sync, services — were not, and each carried column widths chosen against a
  100-column terminal, which Rich treats as a ceiling as well as a floor. They are built
  through one helper now, where a declared width is a floor: the layout it was designed
  with, and more when the terminal has it. Below that width the floors are released widest
  first, since taking two cells from `verify` to buy two of a hostname helps nobody, and if
  the row still cannot fit, every column is squeezed rather than the last two being cut off
  the edge. A test fails on the next table built by hand.

- **The guest filesystem bars are the size of every other bar, and coloured.** Reported: a
  bar much smaller than the rest of the page and in no colour at all — on GUEST
  FILESYSTEMS, which carries the one storage percentage on a VM's page that is a real
  measurement rather than an allocation. It was drawn at ten hard-coded cells and answered
  to nothing, least of all the width set on F10. The root of the colour half was one line
  in the row helper every detail page shares: it stringified its value, so a `Text` built
  with the usage gradient arrived as its characters and nothing else. A `Text` now passes
  through intact. The datastore page's *used* bar had both faults plus a third — three
  buckets instead of the gradient, so 79% and 81% were different colours and 81% and 89%
  were not — while its TUI twin had been drawing it correctly all along.

- **`vm info -s resources` stopped drawing the utilisation bars a second time.** The same
  reading appeared in UTILISATION from live counters and again in RESOURCES two sections
  below — and the second telling was the rougher one, measuring CPU against a nominal 2 GHz
  per vCPU rather than the host's real clock, so one VM was 5% in one section and 7% in the
  other. RESOURCES is the shape of the machine: vCPU, cores per socket, memory, hot-add. The
  page gained the cores and the hot-add flags, which the command line had and it did not.

- **The explorer stops taking itself off the screen to refresh.** A clone finishing or a
  vMotion landing dropped the whole pane into the spinner and brought it back, which reads
  as the app losing its place — on an operation whose point was to watch it happen. The
  spinner is for having nothing to show: the first load, before any branch exists. Every
  rebuild after that keeps the tree on screen and swaps the new one in when the rows
  arrive, cursor and expansion included.

- **A path that is not on this vCenter says so, and says which one it is on.** Reported: a
  path copied out of one environment, run against the default, answered `no object at
  /provider-dc/vm/Discovered virtual machine/duplicate-name` — without ever saying where it
  had looked. It reads as "your path is wrong" when the path is right and the vCenter is
  not; the name-based error beside it has always said `on <env>`. The message now names the
  environment, and when the local index holds that path under another one it says which:
  *that path is on `provider` — add -e provider*. No connection is made to work it out.

- **A VM inside a vApp has its whole inventory path again.** Every one of them came out as
  `/its-own-name` — in `ls`, in `find -l` and in `--json`. vCenter reports **no** `parent`
  at all for a vApp member and puts the vApp in `parentVApp` instead, so the path walk
  stopped at the first step. A path that is not a path is worse than none: it looks usable
  and resolves to nothing. One extra batched read, over virtual machines, and only when
  something parentless exists — which outside a vApp is nothing.

- **`info --json` returns values on every type.** VM, host, cluster, network, resource pool,
  vApp and datastore sections are built from the sources the printed rows read — the
  collected properties, the batched reads, the shared helpers — instead of being the printed
  rows. Bars, box-drawing topology diagrams and joined strings are gone: bytes are bytes,
  percentages are numbers, `guestToolsNeedUpgrade` is vCenter's own enum rather than the
  English the page decodes it into, a switch carries its uplinks and portgroups as lists,
  and the VMs attached to something are records with name, moref, path, power, address,
  vCPU and memory. `--section` still selects, on both forms.

- **A wide terminal no longer truncates a listing.** `Debian GNU/Linux 10…` on a 200-column
  terminal with half the row empty: a column declared a width chosen for a narrow terminal
  and everything longer was cut — on a listing, where the cut falls on exactly the values
  that tell one row from another. A column that needs more than it declared now takes it
  from whatever the terminal has spare, and gives it back when the terminal is small.

- **`events` and `tasks` answer for every environment named.** They refused `-e "cloud,
  timetest"` outright and ignored `--all-envs` — on the two commands whose whole subject is
  what has been happening, which is a question about an estate. Rows from several vCenters
  are merged newest-first with the environment in its own column, a named object is resolved
  per environment, and one that does not have it is skipped rather than ending the run.

- **`alarm list`, `tag list` and `template list` honour `--all-envs` and `-e "a, b"`.** All
  three accepted the flags and ignored them. Alarms and tags belong to a vCenter, so each
  environment's own are listed with the environment named; the template catalog is local, so
  what changes there is a synced column per environment — the answer to "where is this
  template" that the flag was being asked for.

- **`cluster info` reported a cluster with no hosts and no CPU.** The capacity block read
  dotted property paths that vCenter will not serve for a cluster summary; it reads the
  summary object the rest of the code already collects.

- **`--json` list output carries values, not drawings.** `"evc": "—"`, `"hosts": "3"`,
  `"cpu": "56 GHz"`, `"vlan": "10"`: a program cannot use any of those. Every column on
  every type now declares a machine value beside its display one — counts as numbers,
  quantities in the unit vCenter reports (MHz, bytes), an unset EVC mode or resource limit
  as `null` rather than an em dash or the word "unlimited", a pool's shares as
  `{"level": "normal"}`, and a VLAN as a number where it is one and the trunk range where
  it is not. A test walks the descriptors, so a column added without a machine value is
  caught here rather than in somebody's pipeline.

- **`host maint` is `host maintenance`.** The abbreviation saved five characters in the one
  place where what you are about to do is worth spelling out.

- **The console pane's link keys do what the footer says.** Two keys were advertised and
  bound to nothing. `b` copies the browser link; `v` hands `vmrc://` to the platform opener,
  which is what holds the handler registration — `webbrowser` knows http and nothing else.
  Not `y`, which is *yes* on every confirmation in this app and cannot also mean "copy a
  URL". Over ssh there is no local browser and no local VMRC, so both copy instead, through
  Textual's clipboard: OSC 52 reaches the machine the terminal is on, which is the one that
  can open the link.

- **`ls` of a resource pool shows the VMs it holds.** A VM has one inventory path and it is
  the folder's, so a walk down the compute side reached the child pools and vApps and
  stopped — on a pool holding seventy VMs, ten entries and no machines. The pool row already
  carried the list; the VMs keep their real paths, because that is where they live.

- **`env test` and `doctor --connect` probe every environment named.** Both accepted
  `--all-envs` and `-e "cloud, timetest"` and probed one anyway — whichever was the default,
  which is rarely the one being asked about. A flag accepted and ignored is worse than one
  refused. `doctor --json` now carries a probe per environment, keyed by name.

- **`updates` names the build you are on.** It named the release it was *offering* and left
  the one you have as a bare number, so the two ends of the comparison were written in
  different languages. Both carry the name now, both drop the product word the row's own
  column already gives, and `--json` keeps the feed's full names. A hostname of exactly the
  column width no longer collides with the column beside it — a provider's vCenter, named
  after the host it runs on, printed with the next column welded to it on a real row.

### Added

- **`vm snapshot list`, `tree` and `info` — reading, and only reading.** Snapshots were
  implemented once and taken out with the operations they came with; what was missed was the
  reading. It is the question asked most often and answered least well by the client: which
  machines are carrying snapshots, how old, and how much disk. `list` sweeps an environment
  in one batched read and sorts by what they cost; `tree` draws the chain, because on a
  branched tree the *shape* is the information and a list sorted by date hides it; `info`
  is one snapshot in full. Any of them takes a VM, a path, or nothing at all — and
  `--all-envs`, or `-e "cloud, vcf910400"`, because "where are my snapshots" is a question
  about an estate rather than about one vCenter. Sizes on a branched tree are left blank
  rather than attributed to a branch they may not belong to. There is no create, no revert,
  no delete, and a test walks the command tree and fails if one appears.

- **Ctrl+K searches every vCenter open in the tree.** Open two and only one answered. The
  sessions are already connected and their inventories already cached — the tree drew them
  — so searching all of them is local filtering rather than a handshake per keystroke. Each
  row says which environment it came from, and carries the session that found it, so
  opening one makes that vCenter active exactly as opening from the tree does. `@` still
  reaches the vCenters you are *not* connected to, from their indexes on disk.

- **A run that picks its own vCenter says which one.** With no `-e` and no `--all-envs` a
  command uses the default, and the default is invisible — which is how a path from one
  environment comes to be run against another with nothing on screen to say so. One muted
  line before the first answer: the environment and its host, and nothing else. Silent
  whenever the caller named an environment — which is the test rather than the global
  `--all-envs` flag, because a command that declares its own keeps it, and
  `vm snapshot list --all-envs` announced one vCenter above a listing of four. Silent too
  where it would be noise: when you named an environment yourself, under
  `--all-envs` where every row says it already, under `-q`, and under `--json`.

- **`--no-icons`.** Three coloured letters instead of Nerd Font glyphs, for a terminal
  whose font has none — an ssh session onto a stock box, a CI log, a terminal that draws
  boxes where the icons should be. A flag rather than a setting, because it is about the
  terminal you are on rather than a preference worth saving, and separate from `--no-color`,
  which is a different question. Type icons now appear wherever the command line names a
  type — `ls`, `find`, `related`, `template list`, the index tree, and every `… list` — in
  the same colours the explorer uses, and in none of them under `--json`. A mixed listing
  marks each row, because each row is a different thing; a single-type listing marks the
  line that says what they are, because a column of fifteen identical glyphs is not
  information.

- **`index list` and `index refresh`, and the index says what it holds.** Each environment
  is a heading — objects and age — with a tree of what is in it underneath, one line per
  type, biggest first, each in the colour that type wears everywhere else, and the counts
  in a column of their own. A run of eleven counts separated by dots was a paragraph you
  had to read; this is a shape you can look at. Above it, three lines saying what the index
  is, what reads it and what it costs — the F10 setting explains the staleness and `--help`
  explains the flags, and neither is on screen at the moment you run the command. Each row
  carries the same type marker the explorer draws, icon or three coloured letters depending
  on what you set; the marker moved to the shared descriptors so both surfaces read one
  implementation of "what colour is a datastore". A length of trunk sits between an
  environment and its types, so the tree has room to breathe without being cut adrift from
  the name above it. The types run in the inventory's own order — vCenter at the top,
  virtual machines at the bottom — derived from the hierarchy table rather than written
  beside it, so an edge added there cannot leave the order behind. Sorting by count put a
  datacenter under a folder because a vCenter happened to have more folders, which reads as
  an ordering that means something and does not. `index --show` was
  a flag on a command whose job was writing. `index list` gives each environment's object
  count, its age and a breakdown by type; `index refresh --all-envs` writes them all in one
  run and prints what went in — `37 objects · 15 virtual machines · 8 folders · 3 hosts …`,
  which is also how you find out that a type the account cannot see was skipped.

- **`-j` is `--json`.** The flag typed most often was the longest one on the line.

### Changed

- **`updates` reads as one comparison per row.** It was five columns — a version, a build
  number, a codename, then the same three again for what is on offer — all written in the
  same grey, and answering "what am I on, what could I be on" meant reading across all of
  them. Each end is now one value, `8.0 Update 3c(24414501)`: the name you say out loud and
  the number you match against what vCenter reports, together. The bare `8.0.3` column
  between them is gone, since the name carries the line, and the two feeds' spellings are
  reconciled — `8.0 U3j` and `8.0 Update 3j` in one column read as two different kinds of
  release. Build numbers are blue on both ends, and in the TUI's release pane, because one
  kind of value should look the same everywhere. *How far behind* is coloured by how far:
  amber at one or two, orange in the middle, a red darker than "failed" for a host thirteen
  releases back — a gradient, because five and six are not different things — and
  right-aligned, so a column of them can be compared without reading each one. One behind
  is now said out loud instead of being the one count left blank. An up-to-date row says
  `✓ Up to date` in the column where the others carry the arrow, rather than "newest on its
  line" beside every single one. A build no feed knows keeps the version vCenter reports.

- **`config macro` explains itself.** It said "Saved key sequences" and left you to work out
  why the tool has them: console work with no API behind it — a nested ESXi with no network
  yet, an appliance whose first boot asks for a password before ssh exists, a guest with no
  VMware Tools — and the same twelve keystrokes across twenty machines. The help now says
  that, with the commands to do it.

- **A bare `zcli-vsphere` prints the help.** It launched the TUI, from when that was the
  only way in. `zcli-vsphere tui` opens it now, and a bare name typed by somebody meeting
  the tool answers "here is what I can do" rather than taking over the terminal with a
  full-screen application they then have to work out how to leave.

### Added

- **`vm screenshot` puts the path on the clipboard.** What you do with a console capture is
  put it somewhere else — a ticket, a chat, an image viewer — and that needs the path, which
  meant selecting it out of a terminal by hand. It is copied on both surfaces now, absolute
  rather than `vcsa.png`, and the line saying so appears only when a clipboard was actually
  reached: a headless jump host with no `pbcopy` and no X11 still takes the screenshot and
  simply does not claim a copy. `--json` never touches it — that output is read by a
  program, and a program does not paste. In the TUI it goes through Textual's own clipboard,
  which writes OSC 52 and so reaches the machine the *terminal* is on rather than the one
  the app is running on.

### Fixed

- **Usage bars in the list views use the terminal, and obey F10.** Storage, Networks, Hosts
  and VMs sized their bars from the column's declared width and nothing else — fifteen or
  sixteen cells, chosen against an 80-column terminal — so a 230-column window drew the same
  eleven-cell bar as a laptop with the rest of the row empty beside it, and the bar-width
  setting did nothing in the four views where a usage bar *is* the column. Auto now means
  what it already meant on the command line: as much of the terminal as there is to spend,
  capped at forty cells, past which a bar is a ruler and the figure beside it was the answer
  anyway. A width you set is honoured exactly, and stays put as the terminal grows. Advanced
  Search follows the setting too, within the column it has.

### Changed

- **The settings pane (F10) got its keys straightened out.** Tab walks the sections, as it
  walks the views on the bar behind it — the arrows used to, which cost the pane the one
  gesture a control drawn `‹ 200 ›` is asking for. The arrows now adjust the value under the
  cursor, `+`/`-` still do the same, and Enter offers the values worth having as a list:
  stepping a page size of 100 two events at a time is arithmetic, not a control. It walks
  those values too, so the events pane goes 100 → 200 → 500 → 1000 rather than 102. Enter no
  longer means "apply and close", which was only ever a second name for `esc` — everything
  in here is saved the moment it changes.

- **The appearance preview only appears under the appearance settings.** A row of type icons
  and a usage bar were drawn under every tab, including the Tasks column list, where they
  illustrate nothing on screen.

- **The cross-environment index setting says what the index is.** It said when an answer
  goes stale without ever saying where the answer comes from: Ctrl+K searching the vCenters
  you are not connected to, from a file on disk written by `zcli-vsphere index`, never
  fetched behind your back. Long descriptions wrap to the pane now instead of running off
  the side of it.

- **The events-pane setting no longer advertises `[v]`.** That key opens the events pane
  from a detail page and does nothing in the settings pane, so it read as a broken shortcut
  rather than as one belonging somewhere else.

### Added

- **The view bar switches on a click.** Explorer, Networks, Storage, Alarms, Tasks and
  Advanced Search respond to the mouse now. Rows are clickable everywhere in this app, so a
  bar of names that was not made a row of things that look like buttons and are not — which
  teaches an operator that the mouse does nothing here. The keys are unchanged.

### Changed

- **Ctrl+K takes 85% of the terminal.** It was 86 fixed columns, under the 96-column
  ceiling every popup shares — a rule that is right for a form over a page you are still
  reading, and wrong for the one pane that *is* the page. It lists inventory paths, as long
  as somebody's folder structure, so on a wide terminal it truncated the one column worth
  looking at while leaving half the screen empty. It grows with the terminal now; the
  ceiling still holds for every other popup, and the exception is named in the test that
  enforces it.

- **A page still waiting on the vCenter spins, instead of saying so in prose.** A host page
  paints what it knows without a round trip and fills the rest from a worker; the gap was
  announced with `reading the rest from the vCenter…` in grey — a sentence, in the one place
  where every other pane in the app shows the same spinner. It is that spinner now, inline,
  where the next block will appear, and it goes when the answer lands.

### Fixed

- **A long path no longer collides with the column beside it.** `vm screenshot`'s download
  line printed `…/vcsa.png7 KB`: the middle column was padded to 44 characters and a path is
  exactly the value most likely to be longer than that. The padding is a minimum now.

## [0.2.2] — 2026-08-19

### Fixed

- **Powering off the vCenter you are connected through is refused.** `vm shutdown vcsa`
  against the environment `vcsa` serves is a well-formed request to end the session
  carrying it out: Tools is running on an appliance, so the guest-shutdown refusal does not
  apply, `ShutdownGuest()` goes out, and the reply never comes because the thing that would
  have sent it is shutting down. What you see is `unhandled RemoteDisconnected` and a
  vCenter that is off — with no way to start it from the tool that stopped it. `shutdown`,
  `off`, `restart`, `reset` and `destroy` now refuse when the target is the appliance
  answering the calls, matched on the endpoint the session is talking to against the guest
  hostname and every address Tools reports — never on the name, so another vCenter is still
  somebody else's business. `-y` does not skip it: consent was never the missing part. The
  refusal names the ESXi host as the place to do it from.

- **No website capture can change an estate.** The picture for the power section was a real
  `vm shutdown vcsa -y` run against a live vCenter, in the list because its expected exit
  code was read as proof that it refuses. It was proof of a disconnect. The capture tool
  refuses mutating verbs outright now, a test in the suite holds the shot list to it, and
  that page shows the VMware Tools block instead — which is the read that actually answers
  whether a guest operation can reach a VM.

- **`tasks` was answering with the oldest tasks vCenter still remembers, not the newest.**
  It called `RewindCollector` and read *forward* — the same defect the events reader was
  fixed for months earlier, sitting beside it and untested because the TUI's pane reads
  `recentTask` instead and had always been right. On a vCenter whose history is mostly its
  own scheduled work, `tasks -n 8` answered with four days of nightly HCL validations and
  signature updates.

- **The ten newest tasks — and the ten newest events — were skipped entirely.** A history
  collector holds its most recent items in `latestPage`, and the scroll position
  `ResetCollector` sets is *below* that page, so `ReadPrevious…` returns what came before
  it and never the page itself. For events that gap is a few seconds and went unnoticed;
  for tasks it is however long ten tasks take, which is why a VM powered on minutes ago was
  not in the list. Both readers take the latest page first now, then walk backwards.

- **`vm tasks <ref>` said "no recent tasks" about objects that had them.** Every task the VM
  had was inside the page being skipped. Worse on a VM that had been vMotioned: pyVmomi
  deserialises a page whole and has no class for `HostVMotionManagerVMotionResult`, which
  vCenter writes into a vMotion's task result, so the page raised `KeyError` — on the newest
  pyVmomi there is. A page that cannot be read now costs only that page, and the listing
  falls back to `taskManager.recentTask` read field by field, which is how the TUI's pane
  has always avoided this.

- **A task row says which day it happened.** It printed `19:56` and nothing else, so four
  days of the same nightly job read as one job printed four times. Both surfaces use one
  format now — `08-19 04:30:01`, the same the events pane has always used. In the TUI the
  ENDED column stays time-only beside a dated STARTED, because repeating the date there
  pushed the column off a hundred-column terminal.

- **`tasks` and `events` print oldest first, so the newest is beside the prompt.** They
  came out newest-first, which meant `tasks -n 20` scrolled the twenty most recent *off*
  the top of the terminal and left last week where you were looking. `-n` still means the
  N most recent; this is which end of them you are left with, and it is where `tail`,
  `journalctl` and `git log --reverse` put it. `--json` keeps the reader's order, newest
  first, so a script reading the first element still gets the latest.

- **`1 tasks`.** Every other summary in the tool pluralises; this one did not, and a
  per-object listing is exactly where the count is one.

## [0.2.1] — 2026-08-19

### Changed

- **Switching panels is instant now; the data behind it loads under a spinner.** Explorer,
  network, storage, alarms, tasks, advanced search, and Ctrl+K's palette all fetched from
  vCenter before showing anything, so every switch paused on a round trip the explorer view
  had already stopped needing. Each now mounts empty, shows the loading state, and paints
  once its worker lands — typing or moving the cursor before that just waits, rather than
  triggering the same blocking fetch a keystroke early.

- **VM and host actions drop their description until the `x` pane opens.** The one-line
  list beside the tree named the shortcut and the action; a darker-grey note sat under each
  one whether or not the pane was open, and some ran long enough to wrap or crowd the
  column. The note still shows in full once `x` opens it.

- **The Detail pane sizes to what it's actually showing.** A two-line vCenter row and a
  ten-field VM both claimed the same fixed 54 cells, most of it empty next to a tree that
  could have used it. It now fits its longest label/value pair, capped at the original 54
  so one long path can't push the tree off a narrow terminal.

### Fixed

- **Ctrl+K no longer crashes on a bare first run.** With nothing configured yet,
  `session` is legitimately still empty, and the palette opened anyway — its first
  search then had no session to hand `inventory.search` and crashed. It now refuses to
  open until something is connected, the same rule the view bar's number keys already
  follow.

- **`h` (ssh) asks who to connect as, instead of assuming.** It sent the command straight
  to `ssh` as whoever launched this app — never who the operator actually meant, since the
  guest or the host is somebody else's machine. It now prompts first, prefilled with `root`
  for a host and left blank for a VM, and only runs once that's confirmed.

- **`--svg` draws in this tool's own colours.** An export came out on Rich's grey with
  Rich's reds and greens, so a picture of a command beside a picture of the TUI read as two
  different programs. The window carries no title now either — the command is inside the
  terminal, and a title repeating it is the same line twice in one picture.

- **`--svg` puts the command in the picture, and keeps its own flag out of it.** The title
  bar carried `--svg /Users/somebody/…/out.svg` — the one part of the line that is about
  taking the screenshot rather than about the command — and the command itself was nowhere
  in the image. It now reads `$ zcli-vsphere -e cloud find vcsa` on the line above its own
  output, as a terminal does.

### Added

- **`--html PATH`: the same capture as text.** `--svg` draws the run; `--html` writes it as
  one `<pre>` block with the colours inline, ready to drop into a page that has a
  stylesheet. Give both and the picture and the text come from a single invocation, which
  is what lets a page show them over one tab without the two disagreeing about a percentage
  or an age. A picture is exact at any zoom; text can be selected, copied, found with the
  browser's own search, read aloud, and re-wrapped on a phone — and is a quarter of the
  bytes. Refused alongside `--json`, for the same reason `--svg` is.

## [0.2.0] — 2026-08-15

The release where the two surfaces became one tool. `info` now carries every section its
detail page draws, on every type, and `--section` picks from them; every reading command
answers for several vCenters at once; and the parity is held by tests that compare the two
rather than by anybody remembering.

It closes with a quality pass whose findings are the best argument for it: the events
feature had been reading from the *wrong end* of vCenter's history on both surfaces, and
87 of 113 commands reported the wrong exception when a vCenter failed. Both are fixed, and
both now have a test that would have caught them on the day.

### Added

- **`info` carries everything the detail page shows, on every type** — a host's network
  topology, physical NICs, VMkernel ports, storage adapters and storage devices; a
  cluster's utilisation, per-host table, VMs, DRS and HA; a VM's utilisation, VMware Tools
  block, network cards and OVF properties; the VMs on a datastore, a network and a pool.
  The selection and the decoding are shared with the TUI now, so the two cannot drift.

- **`--section` on every `info` command** — repeatable, comma- or space-separated inside one
  flag, with `--section ?` listing what an object has and an ambiguous prefix refused rather
  than guessed. `--json` carries the same sections as data.


- **A host's storage devices say what has claimed them** — `vsan`, `vsan cache`, `vmfs6`,
  or `none` — as chips, in the column before the device identifier. Both answers
  come from the host config the page already fetches, and the colours sit in one table
  beside the VMkernel service colours: vSAN wears the same amber in both.

- **Available updates, on `x` then `u`.** For a vCenter or a host: every release newer
  than the one it runs, newest first, with the running build as the last row for scale —
  and every field the feed carried for the one under the cursor — so a field virten adds shows up without a release of this tool. `Enter`
  opens the release notes, `Ctrl+Y` copies them, `r` refetches. It replaces the `space`
  toggle and the `U` key on the detail page, which keeps its one-line answer.
  `updates --notes` prints the same links, and `updates --json` always carries them.

  vCenter's feed publishes a per-release notes URL. ESXi's publishes none, so the address
  is worked out from Broadcom's own structure — the same shape the vCenter links use — and
  what that does not cover falls back to virten's build-number history rather than
  inventing an address. The pane says which of the three a link is. ESXi also offers what
  it does carry: the image profile, the patch identifier, and the full
  `esxcli software profile update` command.

- **vMotion, from the actions pane.** `V` on a VM lists every host in the vCenter with the
  VM's own cluster first — the move that shares its storage and networks — and everything
  else underneath. vCenter is asked about each candidate with `CheckMigrate_Task` before
  the list settles, so a host that cannot take the VM says so in vCenter's own words
  rather than by failing four minutes into the task, and Enter on it is refused. The move
  itself runs behind a progress bar driven by vCenter's own task progress, naming both
  ends of the move. Every candidate carries a CPU and a memory bar, because choosing a
  destination is choosing where the load goes — CPU, memory consumed, and memory *active*,
  which is the pair that says whether the host has room. A host that cannot take the VM
  reads `✗ rejected` with vCenter's sentence under the list. The pane stays usable after a
  move: it re-checks against the VM's new placement so it can be migrated again. The CLI
  has had the move as `vm move --host` all along; `vm move --check` now prints the same
  pre-flight.

- **An object inspector, on both surfaces.** `zcli-vsphere inspect REF` shows a managed
  object's VMODL type, every property with its declared type and current value, and
  `--methods` gives the signatures with the privilege each needs; `--path config.hardware`
  descends, `--schema` asks the vCenter for nothing. In the TUI, `i` in the actions pane
  opens the same thing on any object, as a tree: `→` expands a row in place, `Enter`
  re-roots the tree on it so a deep branch starts at the left margin instead of indenting
  off the screen, `←` collapses, steps out, and then walks back up the roots you came
  through. The view follows the cursor, `M` shows the
  methods of whatever is under it and `Ctrl+Y` copies the property path. Opening a
  `parent`, a `host` or a `datastore` reads that object and grafts it in, so the graph is
  walkable without leaving the pane. Everything already in memory opens for nothing — the
  object arrives in one batched read — and a property vCenter refuses is shown as refused
  rather than blank. The vCenter itself opens too — it has no managed object of its own,
  so it resolves to the `ServiceInstance` and its `content`, the entry point to every
  manager in the system. Each row reads `rootFolder(Folder)` — the declared type beside the
  name rather than in a column of its own, so the values get the width.


- **List views run across several environments.** `-e cloud,timetest vm list` names a
  subset, `--all-envs` takes every registered one, both live. `--all-envs` is accepted on either
  side of the command, since `-e` is global. An `ENV` column comes first
  and `--json` payloads carry `env`, because a moref is unique within one vCenter and not
  across four. An environment that will not answer is a warning beside the table (on
  stderr, so it cannot corrupt a payload); all of them failing is an error rather than an
  empty table. Commands that *act* refuse a comma list outright.

- **`--show ?` lists the extra columns a list view offers**, and an unknown value is now
  a usage error naming the alternatives rather than a column that silently never appears.

- **`J` in the Ctrl+Y pane copies the whole object as JSON.** The same shape
  `zcli-vsphere --json` prints — both identifiers, one field per column, raw machine
  values — so what you paste is what a script already expects. Uppercase because
  lowercase `j` means *down* in every list in the app.

- **`--svg PATH` exports a run as a picture.** What the terminal showed — colour, tables,
  bars — written on every exit path, including the failures, which are the runs most worth
  attaching to a ticket. The picture is as wide as the *output*, not as wide as the
  terminal: the same command exports the same image from any window. Refused together with
  `--json`, which bypasses the renderer and would produce a blank one.

- **Cross-vCenter vMotion.** Move a running VM to another vCenter — `X` in a VM's actions
  pane opens a five-phase wizard (source · destination · placement · networks · pre-flight),
  and `vm xvmotion REF --to ENV` is the scriptable form with `--check` to stop after the
  pre-flight. Everything is resolved on the destination, `CheckRelocate` is asked before a
  byte moves, and its answer carries vCenter's own specific sentence rather than the generic
  summary: *the destination virtual switch version (VDS 9.1.0) is different than the minimum
  required (VDS 8.0.3)* instead of *the target host does not support the VM's hardware
  requirements*.
- **A matching network name is called out as a coincidence.** Two estates routinely both
  have a `VM Network` on a `DSwitch` on VLAN 0 carrying entirely different subnets — the
  migration succeeds and the guest arrives unreachable. The wizard says so, and compares the
  guest's address against what the destination network's residents answer on: *the guest
  holds 10.60.60.52; 4 of 5 VMs on VM Network are on 10.60.208.x*.
- **The explorer tree updates itself.** Inventory changes arrive by `WaitForUpdatesEx`, not
  a timer — migrate a VM between two connected vCenters and it leaves one root and appears
  under the other without a refresh. One watcher per environment, watching only the
  properties the tree draws, with rebuilds coalesced so a burst costs one redraw.
- **`ENDED` and `TOOK` in the Tasks view.** vCenter reports two timestamps and no duration;
  a task still running counts up. The CLI's `vm tasks` shows the same.
- **The Tasks view's columns are yours to choose**, remembered in settings.
- **Settings has a section per view**, walked with `→` `←`.

- **The version row names the release that is running** — `8.0.3   build 24674346
  (vCenter Server 8.0 U3e)` — on the vCenter's page and every host's. Nobody says "build 24674346"; they
  say U3e. Shown whenever the release feed names that build, including on a fully patched
  machine that has no update to report.
- **`space` expands the release history** on the vCenter's page and a host's: every release
  published on that line since the one running, newest first, with its date. "Four behind"
  says how many and not how long.
- **`Ctrl+Y` copies what the release feed publishes** — the build and release name for both
  products, the release-notes URL for vCenter, and the image profile and patch identifier for
  ESXi, which is what its feed carries instead of a notes link and what you actually type.
- **Update check.** Newer builds for the vCenter and every ESXi host, matched to the release
  line each is already on — a 7.0 host is offered 7.0 U3w and never 8.0, and a 9.0 vCenter is
  never offered 9.1. On the vCenter's page, on each host's page, and in the `VER` column of
  the host list. `U` fetches the data; `zcli-vsphere updates` is the scriptable form. Purely
  informational: there is no `--apply` and there will not be one.
- **The vCenter is an object.** The explorer tree roots on it rather than on the datacenters,
  and it has a detail page: product, version and build, available updates, the connection, and
  inventory counts.
- **Several vCenters in one tree.** `c` in the environment manager connects a vCenter without
  switching to it, an `IN TREE` column shows which are connected, and the explorer draws one
  root per connected environment.
- **Log viewer on `F12`**, with the level coloured as loguru colours it. `+`/`-` move the
  display threshold, `y` copies the log's path. The threshold is display only — the file
  always records `DEBUG`.
- **`zcli-vsphere doctor`** — one paste-able block for a bug report: versions, dependency
  versions, every path, and what is configured. Never prints a credential, and needs no
  network unless given `--connect`.
- **`--non-interactive`** — never prompt, fail instead. Implies `--yes`.
- **The vCenter has an icon** — a globe, the one thing that contains all the others. The
  font the published pages embed is rebuilt by `tools/subset_font.py`, which derives its
  glyph list from the object registry rather than from memory; a test fails the build if a
  type's icon is missing from it.
- **The events pane filters.** `Ctrl+F` opens a box that matches the message, the account and the
  event type, with `n of m` in the title so a filtered pane is never mistaken for an object
  with very little history. What matched is marked, wherever it lands — reversed onto the
  accent rather than recoloured, so an error event that matched is still visibly red.
- **Settings sections on `F10`**, and a new setting: which container types the explorer
  expands by default. Changes apply to the view behind the pane as you make them.

### Changed

- **The events pane takes the screen and gives the width to the messages.** 95% wide, 90%
  tall, and no account column: a service account named `vpxd-extension-3f2b1c9a-…` was
  taking a third of the pane from every message in the set, to repeat what vCenter already
  writes into the message. The filter still matches on the account.

- **vSAN ESA hosts tag their disks `vsan`.** The tag came from the disk-group config, and
  ESA has no disk groups — the field is empty on every ESA host — so those disks showed no
  vSAN tag at all. vSAN's partition types are recognised now. The `partitioned` tag, which
  had been standing in for the missing answer, is gone: it named nothing, since every disk
  in the section has partitions.

- **Each storage device says how many partitions it carries** — `(5 partitions)`, after
  the tags. A disk with none says nothing, since the `none` tag is already that answer.
  The count comes from the host's partition table, which is now read for every device
  rather than only the unexplained ones: one call, in the page's slow pass, about 0.8 s
  more on a 26-drive host.

- **ESXi's own system partition is tagged `esx-osdata`**, not `vmfs-l`, and wears a light
  orange — a shade from the dark orange `unmounted`, since both are facts about a partition
  you did not put there, one harmless and one a warning.

- **A storage device with an unmounted VMFS partition no longer reads as free.** It said
  `none`, which is what somebody reads before reformatting a disk; a detached datastore is
  invisible to the mounted-volume list and to vCenter alike, so the host's partition table
  is consulted — only for devices nothing else accounted for — and the device is tagged
  `vmfs` `unmounted` in orange.

- **A host's storage devices are listed in adapter order**, like the adapters above them —
  `vmhba2` before `vmhba11`, ties broken by the device identifier. vCenter returns them in
  the order the LUN list came back in, which on a 26-drive host is no order at all.

- **Firmware and driver versions are lit rather than muted.** A NIC's driver version and
  firmware, and a storage device's firmware, were printed in the same grey as the word
  `fw` beside them; the label stays quiet and the value now carries its own colour, named
  once in the theme.

- **The storage claim chips are drawn in the shape the VMkernel tags use** — the colour as
  the background, the label knocked out of it — rather than in the quieter chip, which
  read as grey whatever hue it was given. One definition, called by both.


- **Every popup is built from one skeleton.** Title, body and footer share the same padding
  and the same border; a pane sizes itself between a floor and a ceiling rather than filling
  the terminal; the header and footer bars span the pane rather than stopping where their
  text does; a pane that fixes its height keeps its shortcut bar on the bottom border. The
  confirmation, the prompt and the settings pane each drew their own shape before this and
  the differences were visible side by side.
- **`→` `←` step through the parts of a pane**, wherever a pane has parts — the wizard's
  phases and the settings sections. `>` `<` do the same, for a terminal that claims the
  arrows.
- **The migration wizard keeps the size it opened at**, so stepping between phases does not
  move the content that did not change.

- **`Ctrl+Y` is the only way to copy anything.** The identifier line advertised `y` and `Y`
  on every screen and nothing had bound them since the copy pane replaced them — on Advanced
  Search, whose filter is always focused, pressing either simply typed a letter. The line
  shows the moref and path now; the footer already named `^Y identifiers`. The log viewer's
  `y` moved to `Ctrl+Y` too, so no bare letter copies anything anywhere.
- **`g` works on the explorer**, which had advertised it since it had a footer — through the
  same related-objects rule the detail page uses.
- **A refused operation reads as a sentence.** vSphere faults were printed with `str()`,
  which dumps the wire structure — `stop TSM-SSH failed: (vim.fault.NoPermission) {` and ten
  more lines in a one-line bar. They now use the message vCenter wrote, and a permission
  refusal names the privilege the account is missing: *permission denied — this account is
  missing Host.Config.Settings*. Anything that is not a vSphere fault is left exactly as it
  was.
- **The host's storage sections say something.** Each device now leads with size, media,
  vendor and model, its firmware, the adapter it hangs off and whether it is local — with the
  identifier last and in full, since that is the part you paste. Each adapter carries its
  driver, protocol and how many devices are behind it, which is the join between the two
  sections. The display name is gone: it repeated the row's own identifier in brackets.
- **Adapter status is shown only when the adapter has one.** Every adapter on every host of
  two production estates reports `unknown`, because vSphere fills that field in for Fibre
  Channel and iSCSI and nothing else.
- **Physical NICs report their driver and firmware versions**, which is what a firmware
  advisory is written against and otherwise needs an ssh session to read.
- **`Ctrl+F` is the filter key**, on the list views and in the events pane. `/` was neither —
  on layouts where it needs a modifier the terminal reports the physical key, so the binding
  never matched and the filter was quietly unavailable. `/` still works where it arrives.
  Advanced Search's *type · fields · sort* pane moves to `F9`, alongside `F10` settings and
  `F12` logs.
- **Every page logs what it cost** — round trips and wire time at `INFO`, a per-span table at
  `DEBUG` — so "this screen is slow" arrives with the evidence attached. Timing is taken at
  the SOAP stub, which is the only place that sees pyVmomi's lazy property fetches.
- **A key that reaches the app unbound is recorded at `DEBUG`**, with the name the app
  actually received — so a keyboard-layout mismatch is answerable from an `F12` paste instead
  of being silence. Single-character keys are never logged, because that is what a password
  being typed looks like.
- **OVF properties are drawn as what they are.** A boolean is a toggle, an enumerated
  property is a picker, everything else is a text field — and the `type` column is gone,
  because the widget now says what it was saying. Label beside field rather than above it,
  in the property sheet and in *Add a template*, which doubles how many rows fit in a pane.
  Enumerations are read from the descriptor's `ValueMap` qualifier, which was previously
  parsed and discarded.
- **Nothing is truncated that does not have to be.** Error messages, exception text and table
  cells are no longer cut — a `DataTable` clips to its own column width, and every hand-written
  cut was tighter than the column. Event messages wrap to the pane instead of being cut at
  ninety characters. What remains goes through one helper that marks the cut with an ellipsis.
- **`--log-file` adds a sink rather than moving the one that is always on.** Its help text said
  "extra" while the code made it "only", so anyone told to re-run with it silently stopped
  writing to the place they had just been told to look.
- **`config path` prints the log and index directories**, which a bug report actually needs.
- The explorer expands everything except resource pools and vApps, in every lens and however
  many vCenters are connected.
- Logging where a report needs it: the collector records type, count and elapsed;
  `resolve_env` names which of `--env`, the environment variable and the saved default won;
  the CLI records its invocation and its exit code; every vSphere task logs through the one
  function they all wait in.

- **The app appears at once instead of after the inventory.** The explorer read every type
  in its mount handler, so the header, view bar, key hints and pane borders — none of which
  need the vCenter — waited on nine serial queries. The frame paints immediately, the tree
  pane shows it is loading, and the inventory arrives behind it: 1173 ms to first layout
  became about 40.
- **The explorer's queries overlap.** Nine independent collections were made one after
  another; they now go through a pool of five, with the per-type finishing still serial
  because it writes the shared path index.
- **Detail pages paint before they ask the vCenter anything.** State, hardware, capacity and
  utilisation come from properties the list query already collected, so they appear at once
  and the rest of the page fills in behind them. The first paint touches nothing — no round
  trip, and no cold cache built on the interface thread.
- **Every detail page reads each property once.** pyVmomi has none of its own cache, so a page
  whose blocks each reached for `config` paid for each one: a VM page fetched
  `VirtualMachine.config` eight separate times for a single render. VM 24 round trips to 10,
  template 27 to 15, vApp 17 to 3, cluster 10 to 6, datacenter 5 to 2.
- **Fixed-width columns on the host page are measured.** A driver named `nvmxnet3_ens` and a
  portgroup named `mgmt-domain-cl01-vds01-pg-vsan` both overran their guessed widths and ran
  into the next column with no space at all.

### Fixed

- **`events -n 4000` no longer fails.** vCenter refuses a `ReadNextEvents` larger than a
  thousand rather than clamping it, so more than that is a paged read. A pyVmomi fault that
  Typer cannot annotate is reported as itself now, instead of as
  `unhandled AttributeError: __typer_developer_exception__`.

- **Global options work on either side of the command** — `vm list --json` as well as
  `--json vm list`. A flag the command declares itself stays where it was typed:
  `env add --insecure` is a property of the environment being saved, not a request to skip
  verification once.

- **Modify a VM's NIC connections, on `x` then `w`.** Every adapter with its MAC, current
  portgroup, backing kind and connected state; then the portgroups that VM's *host* can
  see — typed at rather than arrowed through, with a green dot on the one it is on now.
  `vm net targets` prints the same list on the command line. Uplink portgroups and
  portgroups the host cannot reach are left out of both: vCenter accepts them and the
  guest ends up on a network with no uplink.

- **The events pane pages.** It read a fixed forty and said nothing about it. It reads 100
  now — the default and the floor, with a saved 40 raised on load — scrolling to the bottom
  loads the next page, `+` and `-` step a ladder of round numbers, and the starting size is
  a setting on `F10`. The title says `100 read · + for more`, or `all 20` when that is the
  whole history.

- **A search summary counts in English** — `1 match in 1 group`, not `1 matches in 1
  groups`.

- **`--show` takes a list like its neighbours** — `--show a,b`, `--show "a b"` and
  `--show a --show b` are one request, the same as `--fields` and `--section`.

- **`updates` answers for several environments.** It took `--all-envs`, ignored it and
  printed a confident table for one vCenter; `-e a,b` was refused outright. Both work, with
  the environment column the other multi-environment listings have.

- **Events and task errors wrap instead of being cut.** The events listing cut each message
  at 88 characters — a number with no relation to the terminal — and a failed task's fault
  message at 40. Both surfaces share the pane's renderer now.

- **`find` searches several environments.** `-e a,b,c find vcsa` was refused outright and
  `--all-envs find vcsa` searched one; both work, results carry an environment column, and
  an environment that will not answer falls back to its cached index with the age shown.

- **Documented commands are tested.** Every `zcli-vsphere …` line in the README and both
  generated pages is checked against the real command tree, and every documented `jq`
  filter against the real payload — which found `.power` (the field is `pwr`) and two vApp
  commands that had been renamed.


- **`Ctrl+E`, `Ctrl+T` and `Ctrl+K` work from every screen.** They were bound on the app,
  which is only reached when nothing above wants the key — so every modal swallowed them,
  and the Search view's filter box took `Ctrl+E` for itself.

- **A VM being cloned appears in the explorer, marked.** It was in the inventory within
  seconds but had no host yet, and the Hosts lens drops a VM it cannot place — so it only
  turned up when the clone finished. Unplaceable rows are carried up to the datacenter,
  the tree re-reads while any task is running, and a VM vCenter has registered but not
  finished shows a turning spinner and *creating*, drawn in the cluster it is being made
  in rather than beside the datacenter. Anything with a task running on it is marked
  too, with the operation and its progress.

- **The deploy form opens on the template's own placement** — its host, its datastore, its
  folder and its networks — rather than a dash in every field. And "N to choose from" no
  longer counts the blank *leave it alone* entry, which made a vCenter with one datastore
  claim two.

- **The explorer no longer collapses itself when the inventory changes.** The push-based
  refresh was working — a new VM did arrive within a second — but every rebuild reset the
  branches to their defaults and the cursor to the first row, so the object that caused
  the rebuild was hidden inside a branch that had just closed. What you opened and closed
  is kept, and the cursor stays on the object it was on.

- **Every address VMware Tools reports is shown**, each with the interface it is on. Only
  `ipConfig` was read, so a guest reporting the flat `ipAddress` list showed nothing — and
  where there are genuinely none, the page says which of the reasons applies rather than
  leaving a blank that reads as a fault.

- **`D` on a template opens the deploy wizard.** It asked for a VM name and nothing else,
  then failed with `VirtualMachine.clone parameter invalid` — a clone needs a folder, a
  pool, a datastore, its NIC map and its OVF answers. It is the same form the Template
  Manager uses — and that form keeps its footer, which is where `Ctrl+S` lives: it was an
  auto-height pane whose body grew until the shortcut bar was pushed off the bottom.

- **One scrollbar width everywhere.** The thin scrollbar was declared per widget, so every
  pane added since got Textual's two-cell default. It is one rule now.

- **A cluster's related view reaches its datastores and its portgroups.** They were never
  collected on the cluster row, so `g` on a cluster listed hosts and VMs and no storage —
  on the production cluster, 12 datastores and 39 networks that were reachable from every
  host in it and from the cluster itself not at all.

- **Actions the current state forbids are greyed out *and* inert.** Enter, the accelerator
  letter and a double click all refuse them; the key is still swallowed so it does not
  fall through. A host already in maintenance is
  not offered maintenance mode again, and one that is not in it is not offered the exit;
  each says which. The same widening fixed the reverse case on VMs — a *suspended* VM can
  now be resumed and powered off from the pane, which `needs: poweredOn` had refused.

- **A host in maintenance carries one mark, not two.** It was drawing the green power
  circle *and* the orange half circle; it now shows the half circle and the words
  `(Maintenance Mode)`.

- **`st mnt` and `ver 8.0.3` in the explorer's preview** read as `state · Maintenance Mode`
  and `version · ESXi 8.0 Update 3c` — the name people actually use, not the version and
  the build and the name. A four-cell heading belongs above a four-cell column, not beside
  a value.

- **A patch to an older update train is no longer offered as an upgrade.** Build numbers
  rise with time, not with version: ESXi 8.0 U2e carries a higher build than 8.0 U3c and
  shipped months later, and going from U3c to U2e is a downgrade. Releases are ordered by
  update train first and build second — which also corrects the *behind* count on the host
  and vCenter pages.

- **The Tasks view's `TOOK` column is now `DURATION`** — it holds running time on a task
  still going and total time on one that has finished, and the past tense described only
  half of that. A saved column choice is carried across the rename.

- **The spinner beside a running task turns.** It was a fixed braille glyph; it is now
  Rich's `Spinner`, shared across the app, and the template catalogue uses it for
  *planning* — the transfer state with nothing to measure.

- **Every popup title and footer now fills the width of its pane.** Twenty-two of the
  thirty-five bars in the app were still plain `Static`s whose background stopped where
  the text did — the actions pane among them.


- **`Ctrl+E`, `Ctrl+T` and `Ctrl+K` work from every screen.** They were bound on the app,
  which is only reached when nothing above wants the key — so every modal swallowed them,
  and the Search view's filter box took `Ctrl+E` for itself.

- **A VM being cloned appears in the explorer, marked.** It was in the inventory within
  seconds but had no host yet, and the Hosts lens drops a VM it cannot place — so it only
  turned up when the clone finished. Unplaceable rows are carried up to the datacenter,
  the tree re-reads while any task is running, and a VM vCenter has registered but not
  finished shows a turning spinner and *creating*, drawn in the cluster it is being made
  in rather than beside the datacenter. Anything with a task running on it is marked
  too, with the operation and its progress.

- **The deploy form opens on the template's own placement** — its host, its datastore, its
  folder and its networks — rather than a dash in every field. And "N to choose from" no
  longer counts the blank *leave it alone* entry, which made a vCenter with one datastore
  claim two.

- **The explorer no longer collapses itself when the inventory changes.** The push-based
  refresh was working — a new VM did arrive within a second — but every rebuild reset the
  branches to their defaults and the cursor to the first row, so the object that caused
  the rebuild was hidden inside a branch that had just closed. What you opened and closed
  is kept, and the cursor stays on the object it was on.

- **Every address VMware Tools reports is shown**, each with the interface it is on. Only
  `ipConfig` was read, so a guest reporting the flat `ipAddress` list showed nothing — and
  where there are genuinely none, the page says which of the reasons applies rather than
  leaving a blank that reads as a fault.

- **`D` on a template opens the deploy wizard.** It asked for a VM name and nothing else,
  then failed with `VirtualMachine.clone parameter invalid` — a clone needs a folder, a
  pool, a datastore, its NIC map and its OVF answers. It is the same form the Template
  Manager uses — and that form keeps its footer, which is where `Ctrl+S` lives: it was an
  auto-height pane whose body grew until the shortcut bar was pushed off the bottom.

- **One scrollbar width everywhere.** The thin scrollbar was declared per widget, so every
  pane added since got Textual's two-cell default. It is one rule now.

- **A cluster's related view reaches its datastores and its portgroups.** They were never
  collected on the cluster row, so `g` on a cluster listed hosts and VMs and no storage —
  on the production cluster, 12 datastores and 39 networks that were reachable from every
  host in it and from the cluster itself not at all.

- **Actions the current state forbids are greyed out *and* inert.** Enter, the accelerator
  letter and a double click all refuse them; the key is still swallowed so it does not
  fall through. A host already in maintenance is
  not offered maintenance mode again, and one that is not in it is not offered the exit;
  each says which. The same widening fixed the reverse case on VMs — a *suspended* VM can
  now be resumed and powered off from the pane, which `needs: poweredOn` had refused.

- **A host in maintenance carries one mark, not two.** It was drawing the green power
  circle *and* the orange half circle; it now shows the half circle and the words
  `(Maintenance Mode)`.

- **`st mnt` and `ver 8.0.3` in the explorer's preview** read as `state · Maintenance Mode`
  and `version · ESXi 8.0 Update 3c` — the name people actually use, not the version and
  the build and the name. A four-cell heading belongs above a four-cell column, not beside
  a value.

- **A patch to an older update train is no longer offered as an upgrade.** Build numbers
  rise with time, not with version: ESXi 8.0 U2e carries a higher build than 8.0 U3c and
  shipped months later, and going from U3c to U2e is a downgrade. Releases are ordered by
  update train first and build second — which also corrects the *behind* count on the host
  and vCenter pages.

- **The Tasks view's `TOOK` column is now `DURATION`** — it holds running time on a task
  still going and total time on one that has finished, and the past tense described only
  half of that. A saved column choice is carried across the rename.

- **The spinner beside a running task turns.** It was a fixed braille glyph; it is now
  Rich's `Spinner`, shared across the app, and the template catalogue uses it for
  *planning* — the transfer state with nothing to measure.

- **`vm rm --filter` works.** The argument was required, so the option was advertised on the
  one destructive command where matching a pattern matters most and could not be used on its
  own. Every other command taking `--filter` already allowed it.

- **Tasks whose entity is a Content Library are listed.** Reading one raised
  `KeyError: 'ContentLibrary'` — a vAPI type pyVmomi cannot map — while deserialising a field
  this app never reads, and the task was dropped whole and silently. The first read now asks
  the property collector for the same fields the live watcher asks for, from one shared list,
  in one round trip for all of them rather than one each.
- **A template is only "synced" if it is in this environment's template folder.** The check
  compared names across the whole inventory, so an unrelated template built by something else
  was reported as the catalog's own — and `d` in the manager would have deleted it. The
  manager now says *elsewhere*, with the path, when a same-named template exists outside the
  folder. The deploy picker had the same fault and would have deployed it, and sync itself
  refused as "already on this environment" over a folder that was empty — accepting that
  offer would have force-synced onto the other team's copy. A same-named template elsewhere
  is a note on the sync confirmation now, not a refusal.
- **Counters read through the property cache again.** The read-once wrapper was being sent as
  the entity to query, which pyVmomi rejects — so a VM's utilisation block said
  `counters unavailable` instead of drawing bars.
- **A host page opens in a third of a second rather than five and a half.** Its network
  section asked the vCenter about each portgroup one at a time — three round trips each,
  serial — and the maintenance pre-flight asked about each running VM the same way. Both now
  read the batch that was already being fetched: 116 round trips became 3 on a warm cache.
- **PageUp and PageDown work in the events pane.** Its scroll container could not take focus,
  so the pane most likely to run past a screenful was the one pane that scrolled only by
  mouse. Home and End work there too, and the account column is sized to the accounts present
  rather than cut at eighteen characters.
- **A bar no longer touches its figure at 100%.** Three cells fit the digits and nothing else,
  so the gap disappeared at exactly the reading someone is most likely to be looking at.
  Percentages over 100 are kept as they are: consumed memory includes virtualisation overhead
  and genuinely exceeds the configured size.
- **The vCenter's own alarms were never collected.** Certificate expiry, database health
  and the like hang off the root of the inventory, and a container view does not contain
  its own container — so they appeared in this tool nowhere at all while sitting in red in
  the vSphere client. Now read explicitly, shown on the vCenter's page, and labelled with
  the vCenter's hostname rather than the `Datacenters` the API answers.
- The second vCenter's tree was empty below the cluster level: parenthood was looked up in the
  first environment's index, and morefs are unique within a vCenter and not across several.
- `v` on the vCenter refused to show events. An unscoped event filter is every event on the
  vCenter, which is exactly what the root should show.
- Applying a setting changed nothing on screen until the view was rebuilt by something else.
- Warnings and errors were recorded twice in the log viewer's buffer and `DEBUG` lines once.

### Documentation

- **[virten.net](https://www.virten.net) is credited.** The update check reads two release
  feeds maintained there as a community effort — the only machine-readable index of VMware
  build numbers there is, and the reason the feature can exist at all.
- **Windows is untested.** Development and testing are on Linux and macOS. Nothing is known to
  be broken on Windows and nothing has been run there — the ssh hand-off and the console flows
  are the parts most likely to differ.
- The website and the build book are regenerated from the repository on every change; both are
  rebuilt as part of the same commit as the code they describe.
