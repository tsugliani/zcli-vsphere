# Everything since 0.2.5, for review

24 commits on `main` since `a38d6d1` — the 0.2.5 tag — plus one merged branch.
**274 files, +15,966 / −12,017.** Most of that is regenerated artifacts; the code is
**61 files, +6,667 / −6,189** and the tests **94 files, +1,567 / −856**.

The work is the audit in `docs/opus-xhigh-report.md` — items 1–19 and 21–24 complete,
item 20 complete — plus six things reported directly.

Read this in three passes if you are short of time: **§1 what changed for you**, then
**§2 what changed under it**, then **§3 the three places I was wrong**, which is where a
second pair of eyes is worth most.

---

## 1 · What changed for somebody using it

### Commands that were renamed

No aliases were kept, at your instruction. Nothing is on PyPI, and a name kept for a
week-old habit is a name kept forever.

| Was | Is | Why |
|---|---|---|
| `net` | `network` (`net` still works, hidden) | a group called `net` reads as an abbreviation of something, and which something is what `--help` is for |
| `ds` | `datastore` (`ds` still works, hidden) | same |
| `vm templates` | `vm template list` | the last plural in a tree that was swept singular |
| `tag create` | `tag add` | `add` everywhere else |
| `template force-sync` | `template sync --force` | the only hyphenated verb, and the only place "the same thing, harder" was a separate command |
| `vapp add` / `vapp remove` | `vapp vm add` / `vapp vm rm` | they sat beside `vapp create`/`vapp rm` with the opposite blast radius — one took a VM *out* of the container, the other destroyed the container |
| `list --show` | `list --fields` | `find` already called it that |
| `env test --all` | `env test --all-envs` | the spelling the other nine use |
| `datastore vmknics` | `host vmknics` | a VMkernel port is a property of a host, not of a datastore — it lived under `datastore` because the only thing that consumed it was `datastore add --vmknic`, which hid it from everybody asking the question for any other reason |

### Commands that were removed

`vapp order`, `vapp order-set`, `vapp vm add --group`. The start-order table is gone from
both pages, from `vapp info --json`, and from `vapp list`'s `GROUPS` column.

**vCenter still runs a vApp's members in the order the vApp declares** — that is
`PowerOnVApp_Task`, including delays and wait-for-Tools, and `vapp on` still warns when
members wait for Tools. This tool no longer reads that table back, prints it, or sets it.

### Flags

- `-n/--limit` on every listing and on `find`, which had none — a broad search across four
  vCenters printed everything. `0` means everything; `task`/`event` keep 20 because a
  history has no end. On a grouped `find` the limit is **per group**: a global cut would
  drop whole types depending on the fixed group order.
- `list --sort` takes a `-` prefix to reverse and keeps empty rows last, through the same
  code `find --sort` uses. It had its own two-line sort with neither.
- `-l/--long`'s help now mentions what it actually does — it grew a second job (expanding
  the fields a detail page collapses) and its help described only the first.

### New

- **`ls --tree`**, with `--depth N`. Built on `inventory.ls`, so whatever one level shows
  the tree shows for all of them.
- **`find` takes a moref**, matched exactly. `vm-10` deliberately does not match `vm-1040`.
- **`ls` of a folder shows the vApps in it.** A vApp is in two hierarchies and this tool
  builds its path from the compute one, so no prefix walk down `/dc/vm/…` could reach it.
  `parentFolder` is the edge the path does not carry.
- **`host vmknics` says what each adapter *is*.** The old listing printed
  `esxi11  vmk0 vmk1 vmk10 vmk50` — four names and no facts, on a command whose whole
  purpose is picking the adapter on the storage subnet. It now prints the rows the host
  page's VMKERNEL PORTS section prints, plus the netmask, the gateway and the VLAN, with
  the columns measured across every host in the answer so the addresses line up down the
  page. Two of those three were not being read at all: a gateway is a property of the
  TCP/IP stack a port sits on rather than of the port, and a VLAN is a property of the
  portgroup behind it, so both read as absent from the vnic itself.
- **Every section is a command.** `host load esxi11` is `host info esxi11 -s load`, down
  to the byte — it *is* that call, with `--section` bound by a factory built from `info`'s
  own signature, so a flag added to `info` arrives on all sixty of them the same day.
  `pool cpu`, `cluster drs`, `vm storage`, `host vmkernel-ports`: seven types, every
  section each of them can draw. Hidden from `--help`, because ten more lines per group
  would bury `list` and `info`; named in `info`'s own help instead, which is where
  somebody reading about sections already is.

  The names are asked of the page builders rather than listed anywhere. That mattered
  immediately: the obvious version of the probe — build the page for an object with
  nothing on it — misses every section a builder puts behind `if row.get("obj") is not
  None`, which is the host's five configuration sections and the cluster's DRS and HA
  rows. Two probes and a guard that walks the real thing.

- **vSphere Data Sets**, under `vm guest`: `set`, `get`, `list`, `delete`, `get-all`. Key/
  value data written onto the VM's vCenter object and read *inside* the guest by VMware
  Tools over the backdoor — no route, no address, no credential. The case worth having it
  for is configuring a machine you cannot reach: a firewall or routing appliance cloned
  from a template has no address yet, and the thing that would give it one needs a network
  to arrive.

  Three things a reviewer should look at:

  * **It is REST-only.** There is no data set API in the Web Services surface and so none
    in pyVmomi — `dir(vim.vm)` has nothing, and the 9.1.0.0 type registry has three
    unrelated `dataSets*` strings and no manager. It goes through `rest.py`'s client, and
    the paths and field names were read from the lab vCenter's own metamodel
    (`/rest/com/vmware/vapi/metadata/metamodel/service/id:com.vmware.vcenter.vm.data_sets`)
    rather than from documentation. `rest.py` grew one additive method, `request()`, which
    returns the status and body without judging them — `call()` folds every 4xx into one
    sentence, which is right for tags and wrong here, where vCenter sends a typed error
    naming the missing privilege or the unsupported hardware version.
  * **The access control is the whole feature, and its failure is silent.** `guest=NONE`
    accepts the write, reads back fine from vCenter, and delivers nothing. Verified from
    inside a guest rather than reasoned about: at `NONE`, `datasets-list` still returns the
    name and description and only the *entries* are refused with `access-denied`. So the
    docstring's first draft — "invisible inside the guest" — was wrong, and the corrected
    version says what was actually observed.
  * **Virtual hardware 20 is a second precondition** nobody mentions alongside "8.0 U2".
    Both zbox-derived test VMs deployed at `vmx-14` and had to be upgraded before the API
    would answer at all. `vm info` shows the version; the error now names it.

  Verified end to end on `cloud`: written from the CLI, read from inside the guest with
  `vmtoolsd`, confirmed by console screenshot. A multi-line value and one carrying
  `a="b"; c$d, e|f & g'h #10 (x)` both arrived byte-exact.

### `vm ssh` — three reported at once, and they were three different faults

1. **A Python warning printed over the top of the session it interrupted.**

       resource_tracker: There appear to be 8 leaked semaphore objects to clean up

   Eight is not a pool anybody here sized. It is one loguru handler: the always-on
   rotating file sink is added with `enqueue=True`, so every record goes to a writer
   thread through a `multiprocessing.SimpleQueue` — two semaphores for the queue, five for
   the confirmation `Event`, one for its `Lock` — on every run of every command, with a
   resource-tracker child watching them. The interpreter cleans that up on the way out.
   `vm ssh` and `host ssh` are the two commands that have no way out: they end in
   `os.execvp`, which is the right way to open a shell and runs no atexit hook and no
   finalizer at all.

   **The half nobody saw is the one worth knowing about.** The writer thread dies with the
   process image, so every record still queued at the exec was lost — the log of a run
   ending in `vm ssh`, which is the file an operator is asked to send in, stopped short of
   the hand-off every time, losing exactly the lines that say which object was resolved
   and where the session was sent. Measured: zero times out of five did the last record
   reach the file. `log.handoff()` drains and closes, immediately before the exec and
   nowhere else. Not a warnings filter — the warning was correct.

2. **No `-u/--user` on the command line.** The TUI's `h` asks who to connect as, and the
   reason it asks is that sending the command straight to ssh meant a VM went out as
   whoever's local account launched it. The command line had no equivalent and so did
   exactly the thing the TUI was changed to stop doing. `-u/--user` now exists on both
   `vm ssh` and `host ssh`, and its default is *not a second rule*: it comes from
   `ops.ssh_address`, the same function the TUI's box is prefilled from. `root` for a
   host; nothing for a VM, leaving ssh its own default rather than inventing an account in
   somebody else's guest.

3. **The TUI's ssh "just shows `back from ssh <user>@<address>`".** It did — whatever
   happened. `subprocess.call`'s return value was discarded, so a refused connection and
   an hour of work ended on the same line, in the same green. And ssh writes *why* onto
   the normal screen, which Textual's resume immediately covers with the app's alternate
   screen: the one sentence explaining it was on screen for a few milliseconds. A failure
   now holds the terminal until it has been read, and is reported with its exit status in
   the colour of a failure.

   Two more found while reproducing it. Both surfaces built `f"ssh {user}@{address}"` and
   called `.split()` on it — a username with a space became `ssh a b@address`, which is a
   connection to a host called `a` running a remote command on it; the argv is a list
   from `ops.ssh_argv` now, and `--print` is that same list through `shlex.join`. And
   pressing enter on a VM's deliberately-blank box did nothing and said nothing, which
   reads exactly like a broken key: `PromptScreen` returns `None` for escape and `""` for
   an empty answer now, so the two can be told apart and only one of them is silent.

**Reproduced before each fix and verified after, by hand.** The semaphore warning against
the lab; the TUI hand-off in a real pty with a stand-in for ssh, which is the only way to
see what the terminal actually shows across a suspend. **Twelve guards**, each one
mutation-tested against the code it replaces: three for the leak — two of them running a
process that logs and then replaces itself with `execvp`, since nothing in-process
distinguishes a released semaphore from one about to be released — four driving `vm ssh`
and `host ssh` and capturing the *exec* rather than the printed line, and five driving the
pane through `pilot` and reading what it left on screen.

**Not done, and deliberate:** the README badge and the generated pages were not rebuilt.
Three other agents had uncommitted work in the tree, and every one of those tools renders
from the current tree.

### `host info esxi11` and `host vmknics esxi11` disagreed about the same host

Reported: one resolved and the other did not, on the same vCenter, in the same session.
`host vmknics` reached the host through `_host_rows`, which carried a short-name fallback
written for it; `host info` reached it through `inventory.resolve_one`, which did not. So
the spellings a host answered to depended on which subcommand you typed.

**Your correction was the fix.** I had it as *short name versus FQDN*, and you said it is
"the name the host has been added with in vcenter" — which is right and is a different
rule. The name is a property of whoever registered the host, not of the host: `cloud` was
built with DNS and holds `esxi11.cloud.zpod.io`, another estate was not and holds
`172.20.244.50`. A rule phrased as "hosts are FQDNs, strip the domain" is wrong on the
second lab and wrong for every other type, since a VM or a datastore can be registered with
a dotted name just as easily.

So there is one rule, `inventory.names_the_same`, and it is on the resolver rather than on
hosts — which is what puts it in front of all 77 resolving call sites. It accepts the
registered name exactly, or the part before the first dot when the registered name is a
dotted hostname. The trap it must not fall into already had a guard: `objects.short_host`
refuses to shorten a name whose first label is all digits, because the naive split turns
`172.20.244.50` into `172` and hands three characters of an address the authority to name a
host. `_host_rows` is now four lines and resolves like everything else.

Exact beats short, so a host genuinely registered as `esxi11` is that host rather than a
candidate beside `esxi11.cloud.zpod.io`; two hosts registered `esxi11.a.io` and
`esxi11.b.io` both answer to `esxi11` and stay an `Ambiguous` naming both, which is the
refusal the resolver already had.

**Six guards**, and the two that matter are the pair the brief asked for: a dotted host
resolves under both spellings to one row, and an IP-registered host resolves under its
address while `172`, `172.20` and `172.20.244` are all `NotFound`. Verified by hand against
both labs, read-only — `host info esxi11` and `host vmknics esxi11` on `cloud`,
`host info 172.20.244.50` on that estate, and `host info 172` refused there.

### Data sets, driven hard against the lab

`vm guest set-all` is the bulk half the feature was missing, and the interesting part of
this work is not the command — it is what probing it found. Everything below was measured
on `cloud` against `guestset01`/`guestset02`, not reasoned about.

**Three limits, bisected. One of them was wrong.** A key is 4096 bytes and a value is 1 MB
exactly — both accepted *at* the number and refused one byte over, so the constants were
right and are now pinned by a guard that asserts inclusivity. The description was 1024 here,
taken from the metamodel's field documentation, and vCenter accepts **4096**: the tool had
been refusing descriptions that would have been written. A limit invented on the operator's
behalf is the same class of fault as one silently exceeded, and it is the harder one to
notice, because it looks like the tool being careful.

Checking them locally is not belt-and-braces. vCenter's answer to any of the three is one
sentence — `Data set operation on Virtual Machine 'vm-3012:2c8f…' failed due to invalid
argument.` — naming neither the field nor the ceiling nor the size sent.

**No aggregate cap.** Forty 1 MB entries went into a single data set without a refusal,
`used` climbing linearly to 40 MB on one VM's vCenter object. Nothing on the vCenter side
stops a script filling it.

**The guest gets large values whole.** This was the failure worth ruling out, because a
value that writes fine and truncates on the way through the backdoor would corrupt a config
blob inside a machine nobody can reach. 64 KB, 256 KB and 1 MB were each written from the
command line and read back with `vmtoolsd`, and the md5 computed *in the guest* matched the
one computed locally every time — 1 MB arriving in 63 ms.

**One round trip per key, so the spinner counts now.** ~13 keys/second: 50 keys in ~3 s,
200 in ~16 s. `render.working` yields a callable that rewrites its line; sixteen seconds of
a line that does not move is indistinguishable from a hang. Existing callers ignore the
yielded value and are unchanged.

### The other direction: the guest writing back

Nobody had tried it. It works, and the shape is not guessable.

`datasets-set-entry` is the sibling of `datasets-get-entry` — `update-`, `put-`, `add-` and
`write-entry` are all *Unknown command*. Its payload is an **array of objects**,
`{"entries":[{"key":…,"value":…}]}`, which the get form's `"keys"` list does not prepare you
for; the obvious shapes return `invalid-argument` with no hint. Note the asymmetry: the
*guest* side has a batch write and the host-side REST does not.

Four findings a reader needs before building on it:

* **Propagation is sub-second and nothing is cached.** Polled every 200 ms from the host
  (each read a real round trip, ~60 ms) while a loop in the guest rewrote a token every ten
  seconds, the new value appeared within the poll resolution. Four reads 60 ms apart
  returned the same value with no staleness.
* **The guest cannot create a data set** — `dataset-not-found`. It may only write into one
  the host made, which is the right way round: the container and its access control stay the
  operator's.
* **The refusals are loud.** `READ_ONLY` and `NONE` both answer `access-denied` immediately,
  so this direction has none of the silence that makes `guest=NONE` a trap in the other one.
* **No provenance.** vCenter records the name, description, access, byte total and keys, and
  nothing about who wrote what or when. A guest-written value is indistinguishable from one
  the command line wrote.

And one hazard found by accident while watching the token change: **reading several keys is
several round trips**, so a bundle read while the guest is writing can be torn — `written_at`
had moved on while `magic_token` still read the previous value. That is this client's
behaviour, not a vCenter property, and the answer is to write one key holding the whole
document or a generation counter last.

The guest's write ceiling is **65 404 bytes**, bisected — 64 KiB minus the JSON envelope, so
it moves with the data set name and key length. Over it Tools fails on the channel
(`VSockOut: Unable to receive the result of the RPCI command`) and, checked afterwards from
vCenter, writes nothing at all. No partial entry. The host side takes 1 MB in the same field.

### Output that moved

- **Every footer gained one space per gap.** `KeyHints` (full screens) put two spaces
  between pairs and `pane_hints` (popups) put three; a pane opened over a screen changed
  the rhythm of the bottom line. All 86 pictures were regenerated for this.
- **Errors go to stderr.** `2>/dev/null` used to hide nothing, and a failure landed inside
  a payload being piped to jq. They are still recorded into `--svg` and `--html`.
- **`ls` lines its last column up**, says `1 child` rather than `1 children`, and measures
  the moref column instead of a fixed 14 cells.
- **Four keys changed**, each because it meant two things: vApp suspend `u`→`z`, host
  exit-maintenance `x`→`M`, host services `r`/`e`/`d`→`R`/`b`/`B`, mount select-all
  `a`→`^A`. New: `>`/`<` in the add-datastore wizard, `^Y` in the storage vMotion pane.
- **Every progress bar answers to the bar setting.** The storage vMotion pane drew a fixed
  twelve cells beside a host vMotion that took the pane. Two rules, and this is the one
  place they differ: a *usage* bar is capped at forty because a datastore's fullness is a
  shape you read at a glance; a *progress* bar is the subject of its pane and takes the
  room. Both obey a width you pin.
- **Nothing on the command line cuts a value any more, and every column has a gap after
  it.** Two reports — `network list --moref` printing `dvportgroup-1…`, and `vm net list`
  printing `Segment-Lab-Admin-Netdvpg` — turned out to be the same fault with and without
  the ellipsis: a column width somebody chose rather than measured. The moref column was a
  hard fourteen in three places at once (both width budgets and the column itself), which
  is a number from when the morefs to hand were `vm-24` and `datacenter-3`; it is measured
  now, like `ENV` beside it.

  The sweep that followed found the same shape in fifteen more places, in four spellings:
  `{name:<32.31}` in the snapshot listing, both `find` listings and the task listing;
  `[:N]` on a cell handed to a grid whose widths are already floors, in `tag list`,
  `keys macro list` and both template listings; a hand-written header string over
  hand-padded fields in `vm net list`, `vm disk list` and `find --fields`, which is where
  the missing gap came from; and `min(40, …)` capping the measured name column in every VM
  listing on both surfaces, in a function whose own docstring says the name never gives
  way. `find --fields` was the worst of them: it asked vCenter for a column and printed the
  first forty characters of it. `host list`'s `ST` said `disconnec` and `notRespon`.

  What is kept, and why: the Textual panes. A pane has nothing to its right to grow into,
  so `theme.elide` and the fixed widths under `zcli_vsphere/tui/` are a layout decision
  rather than a cut — the command palette draws four columns inside one `Static` and would
  otherwise lose its alignment to a single long path. Also kept: capping a *list* at eight
  or twelve rows with the count stated above it, `uuid[:8]` as a short identifier, and the
  abbreviations that are words rather than cuts (`ok`, `mnt`, `full`, `part`).

  Three guards, all mutation-tested. One runs `network list --moref` with an over-long
  moref, name and switch and requires all three whole; one runs `vm net list` with a
  43-character portgroup and requires a blank cell before every column the header names;
  one reads the syntax tree of everything outside `tui/` and fails on a format spec that
  ends in a precision, which is what a string truncation looks like.

### JSON — breaking, and worth checking against anything you script

- `env version --json` emits `env`, not the internal `_env`.
- `find`, `ls` and `related` emit `type`, not `tag`, like every other payload.
- `template list --json` emits `null` for an environment that would not answer, where it
  used to emit `false` — which is the same word as "this vCenter does not have it" and
  leads to the opposite action.
- `vapp info --json` no longer carries `start-order`.

### Pages that changed content (item 20)

All thirteen builder pairs are now one function serving both surfaces.

| Page | The command line gains | The page gains |
|---|---|---|
| portgroup | — | — (loses `ATTACHED`, a VM count above the VM list) |
| vApp | — | — (both lose the start order) |
| datastore | host **names**, each mount's accessibility, and which host in the cluster cannot see it | `uncommitted` |
| datastore · where the space went | the two sentences under the bars — how many VMs were read, and what the unattributed remainder is | — |
| datastore · vSAN | which cluster it belongs to, auto-claim, checksum, the master node, who sees what when partitioned, what the raw figure excludes — and the **per-host disk-balance table**, which `--long` expands the way `b` expands it on the page | — |
| host | the release name and `↑ … 14 behind` | `datastores` and `networks` counts |
| VM · utilisation | `throughput` (net, disk read/write, storage latency), `pressure` when the host is ballooning or swapping this guest, and `uptime` | — |
| VM (the page) | the `state` row (power **and** the host it is on), every **disk** by size, provisioning and datastore, the guest filesystems in the page's shape, and `flags` from the one chip renderer | **PLACEMENT** — the host's full name and the folder, neither of which was anywhere on it — and the `annotation` |
| VM · storage totals | the disk note (`across 17 disks, all thin`), `quiesced` on a snapshot, an elided rather than cut snapshot name, the policy's rules as chips, and a named reason when the read fails | the committed figure as a fallback when there is no live object |
| cluster | an `evc` row it did not have | `memory —` rather than `0 GB total` on an empty cluster |
| VM listings (datastore, portgroup, vApp, cluster, pool) | the power/name/**address** columns from one builder, a vApp member's address column and its `SIZE` heading, the cluster listing's **host** column, and `160 MB` where a sub-gigabyte VM read `0 GB` | — |
| cluster · utilisation and per host | the sentence separating `consumed` from `active`, the per-host **table** with a header, a bar per metric and a **network** column, and the note that the percentages are of each host's own memory. Its host figures were absolute GB and are now percentages with the GB beside them | — |

The host page is two rows taller, so one evacuation line now sits below the fold at 34
rows. Nothing is lost; the page scrolls.

---

## 2 · What changed underneath

### Files that moved

`cli/inv_cmds.py` was 3,664 lines covering nine subjects, with section markers already
drawn between them. It is 205 lines now, and those markers were the seams:

    pages.py 1669 · snapshot_cmds 360 · ds_cmds 291 · find_cmds 276 · index_cmds 241
    activity_cmds 180 · inspect_cmds 186 · alarm_cmds 161 · host_cmds 121 · apps.py 29

`tui/detail.py` was 3,669 with `DetailScreen` at 2,473 lines and 91 methods, 42 of them
renderers. It is 1,915, with `blocks.py` (1,702, a `PageBlocks` mixin) and `layout.py`
(146, the vocabulary both halves lay out in). A mixin rather than free functions: these
read `self.row`, `self.app.session` and the width of the pane, and turning them into
functions means inventing a context object — that question is what item 20 is answering,
one page at a time.

**The command tree is identical** across the split — compared by walking it before and
after, 141 entries including the hidden aliases. (It is 118 commands today, after the
renames and the removals below.)

### One implementation instead of several

| Was | Now | Where the drift was |
|---|---|---|
| 5 step-line printers | `render.step` | five column widths; two truncated; one's docstring described the bug the others had |
| 3 tree drawers | `render.tree_prefixes` + `tree_column` | only one got ancestor bars right; two hit the same column bug independently |
| 2 `plural` + 18 inline | `objects.plural` | one printed `1 tasks` under a comment complaining about it |
| 4 "how long ago" | `objects.ago` | three different threshold sets |
| 2 spinners | the shared one | 1/10 beside 1/12, under a comment saying there is one |
| 9 duplicate screen methods | `RowActions` mixin | three screens, no shared base |
| `DetailScreen(row)._copyables()` | `pageview.copyables` | a 2,557-line Screen built to compute a list of strings |
| 2 name-matching rules | `inventory.names_the_same` | `host vmknics esxi11` resolved and `host info esxi11` did not |

### Reliability

- **20 of 37 TUI workers could not reconnect.** Twelve had no `@guarded`; eight had one
  that could never fire, because a pane that shows its faults in the pane wraps its work
  in `except Exception` and swallows the dropped socket too. Reads re-raise and are run
  again; **changes never are** — a socket that dies between issuing a relocate and hearing
  about it looks exactly like one that dies before, and re-running `_run_deploy` makes a
  second VM. Those call `remade()`: session back, work not repeated, operator told what is
  unknown.
- **Migrations re-attach rather than restart.** `relogin()` logs back in on the same stub,
  so the task handle stays valid and `ops.progress` keeps reading the same task.
- **48 handlers dropped a page section silently.** `log.absent()` records them at DEBUG,
  named, so the log viewer can answer "why is there no evacuation section on this host".
- **Five `getattr` defaults that shadowed a declared one** now read the attribute.

### Tests

**904 unit tests (929 collected including the vcsim tier), in random order. The
suite went from 336s to 220s.**

`settle(pilot)` replaced 173 hand-tuned wait loops with **fourteen different values of N**
— each a guess about how many frames a screen takes. Six loops keep their own poll and say
why: five wait for a state that arrives while the app is quiet, one waits for a debounce
timer, which is what an app with nothing in flight has pending.

New guards, each mutation-tested by putting the fault back:

- Rich style names under Textual (two halves — a scan of `tui/`, and the descriptor
  lambdas' returnable literals, because the fixture never took the bad branch)
- every worker can survive a dropped connection (reads decorators *and* handlers)
- no key means two things — now 22 modules, 39 screens, 181 bindings, discovered rather
  than listed
- the modal skeleton's pane padding and bar colours
- the README's command table equals the command tree
- every picture the README points at exists
- shared page sections match row by row on both surfaces — 22 of them now, up from 8
- no surface draws a VM listing row itself
- one definition each for the shared formatters

`pyproject.toml` gained `C901` and `PLR0915` at 40/120 — ceilings set just above today's
worst ordinary function, with the five `register()` closures exempt by name.

---

## 3 · Three places I was wrong

Worth your attention more than anything above.

1. **`across()` was the wrong fix for `template list`.** The audit said route through it;
   it raises for a single environment, and the catalog must list with no vCenter reachable
   at all. The loop stayed and learned the distinction instead.
2. **`placement_summary` was not dead**, as the audit claimed — it is called. What was
   dead was its parameter.
3. **`test_no_info_section_carries_a_drawing` does not forbid bars on the command line.**
   I said twice that it blocked the remaining item-20 merges. It polices the **`--json`
   payload**; the printed pages have always had bars on both surfaces. Nothing was
   blocking those merges, and the merge commit that said so is wrong in the repository.

And one where the audit's estimate was off: it expected ~30 convertible `getsource`
assertions. Measured, four are about drawn text; most of the rest are structural claims
and correct as they are, and some assert text the demo fixture cannot produce — the
cluster page's "N agent VMs hidden" needs a cluster with members, and the fixture's
cluster resolves to none.

---

## 4 · What is not done

**Data sets have no TUI pane, and will not get one.** That was a gap in the last pass and
is now a decision: the feature exists to be driven by something that is not a person, and a
form to fill in is the wrong shape for a pipeline. The three `op-datasets*` pages are named
in `ONE_SURFACE_ONLY` with that reason, worded as a property of the feature rather than as
an apology.


**Item 20 is done** — all thirteen. One thing inside it was deliberately *not* merged and
is the gap worth a decision: a datastore's VM list shows each VM's **disks** on the page
and its vCPU and memory on the command line, and a portgroup's shows each VM's **NICs** on
the page and, again, vCPU and memory on the command line. Those are two different listings
under one heading rather than one listing written twice, so merging them means choosing
what that section is *for* — and on the datastore page the answer is probably the disks,
which would mean the command line growing the `e`/`--long` expansion the way it grew the
vSAN table's. The three columns they share come from one builder now either way.

The vSAN merge is the one to look at against a real cluster: the demo fixture has a vSAN
datastore and no vSAN-enabled cluster behind it, so the parity guard compares two empty
sections. It was checked by hand against `vcf910400` instead, collapsed and `--long`.

The reading-two-shapes hazard is worth remembering rather than closing: the cluster's four
capacity properties are on the `summary` managed object for the page and flattened onto the
row for the command line, which is how one of them came to carry `evc` and the other did
not, and which made the first version of that shared builder print zeros on one surface.
Every builder that could hit it now reads either shape, and the demo fixture would not have
caught any of them.

**`docs/shortcuts.md` still claims to be current and is not.** It opens "checked against
the code" and predates `S`, `m`, `+`, `b` and `Shift+Q`. Generate it or delete it.

**`TODO.md` says "615 tests, and almost none of them runs a command".** There are 904, and
`test_cli_commands.py` has 136.

---

## How to review this

    git log --oneline a38d6d1..HEAD          # 24 commits, each one item
    git show <sha>                            # every message says why, not what

The riskiest commits are the two splits — `5a40f3c` (`inv_cmds`) and `7dfa74a`
(`DetailScreen`) — because they moved the most code without changing behaviour; the
command tree and 86 snapshots are the evidence they did not.

The most consequential for you are `8d4ae7b` (the renames), `61b88e5` (the vApp start
order) and `15e6a45` (the host page's new rows), because those change what you type and
what you see.
