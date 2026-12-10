<h1 align="center">zcli-vsphere</h1>

<p align="center">
  <b>The Swiss army knife for vSphere — walk it in a TUI, script it from the CLI.</b><br>
  One codebase, two surfaces, <code>--json</code> on everything: find anything across every
  vCenter, read everything about it, change one thing safely — from a pane you can walk or
  a command your pipeline runs.<br>
  <sub>Opinionated on purpose — the whole design is <a href="design/README.md">written
  down</a>, so you can disagree with it precisely.</sub>
</p>

<p align="center">
  <b><a href="https://zcli-vsphere.tsugliani.fr/">zcli-vsphere.tsugliani.fr</a></b> — the
  website: what it does, task by task, with every screen
</p>

<p align="center">
  <a href="https://github.com/tsugliani/zcli-vsphere/actions"><img alt="ci" src="https://img.shields.io/github/actions/workflow/status/tsugliani/zcli-vsphere/ci.yml?branch=main&label=ci&style=flat-square"></a>
  <img alt="python" src="https://img.shields.io/badge/python-3.13%20%7C%203.14-blue?style=flat-square">
  <img alt="platform" src="https://img.shields.io/badge/tested%20on-Linux%20%C2%B7%20macOS-lightgrey?style=flat-square">
  <img alt="licence" src="https://img.shields.io/badge/licence-MIT-green?style=flat-square">
  <img alt="tests" src="https://img.shields.io/badge/tests-2379%20unit%20%C2%B7%20114%20screens-brightgreen?style=flat-square">
</p>

```sh
uvx zcli-vsphere tui      # the TUI, on your default vCenter
uvx zcli-vsphere vm list  # or any command, headless
```

<img src="site/img/explorer.svg" alt="The explorer: one tree, four hierarchies, live detail beside it" width="100%">

**Nothing in the TUI that you cannot script.** Every action the TUI offers has a command behind it, and a test fails
the build if one appears without — so anything you learn to do interactively goes into a runbook unchanged.

**Nothing is fetched behind your back.** This tool holds vCenter administrator credentials, so it is worth being
precise about what it reaches for. It talks to the vCenter you point it at, and to nothing else, unless you ask:

| | |
| --- | --- |
| Other registered vCenters | Never contacted. `Ctrl+K` searches them from a **local index** you refresh with `zcli-vsphere index`. An unindexed environment is listed as unindexed, not connected to. |
| Release data for the update check | A file on disk, from [virten.net](https://www.virten.net). `U` in the TUI or `env version --refresh` is the only thing that fetches it, and its age is always shown next to what it claims. |
| Telemetry, analytics, crash reporting | None. There is no code that sends anything anywhere. |
| The log | Local file. Passwords, session tokens and NFC tickets are redacted **at the sink**, so it is safe to paste. |

**Read first, write deliberately.** This began as a read-only tool. The operations that change state arrived one at a
time, each for a task somebody actually had, and there are now more of them than that original scope implied — enough
that the line is worth stating rather than left to move quietly. It will not be extended towards completeness: a write
path keeps its value while its edges are known, and the update check having no `--apply` — it says what is behind and
stops there — is the shape of that decision rather than an unfinished corner. Where a write path is unavoidably
dangerous the guard grows to match it: `vm snapshot revert` throws away everything written since the snapshot, so it
draws what it would do, warns that there is no undo, and makes you type the name.

A confirmation prevents a slip, not a misunderstanding. What this shortens is the distance to the API call, never its
consequences on the other side — before running something destructive you should be able to say what it will do to the
objects underneath. And the provenance is worth stating plainly: a large part of this codebase was written by an AI
agent under human review, with tests, generated documentation and screenshot comparison standing where years of
production wear would normally stand. Both are reasons to read what a mutating command is about to do, and to try it
somewhere that does not matter first.

---

## The same question, either way

One codebase, two front ends, and the pairing is the whole argument: the pane on the left and
the command on the right are the same code answering the same question. Learn it in the TUI,
put it in a runbook as a command — and a test fails the build if a TUI action ever appears
without a command behind it.

<table>
<tr>
<th width="50%">TUI — <code>zcli-vsphere tui</code></th>
<th width="50%">CLI — headless, pipeable, scriptable</th>
</tr>
<tr>
<td><img src="site/img/explorer-vms.svg" alt="The explorer on VMs and Folders" width="100%"></td>
<td><img src="site/img/cli-ls.svg" alt="ls / — the inventory root, one level at a time" width="100%"></td>
</tr>
<tr>
<td colspan="2"><b>Walking the inventory.</b> <code>1</code> opens the explorer — vSphere's own four hierarchies, because
a VM lives under a host <i>and</i> under a folder, with <code>Tab</code> between them and children loaded on expand so
it opens instantly on a large vCenter. <code>ls</code> walks the same tree by path, one level at a time, with the same
type markers.</td>
</tr>
<tr>
<td><img src="site/img/vm-detail.svg" alt="A VM's detail page, beside what can be done to it" width="100%"></td>
<td><img src="site/img/cli-vm-info.svg" alt="vm info — three sections of the same page" width="100%"></td>
</tr>
<tr>
<td colspan="2"><b>Everything about one object.</b> <code>Enter</code> opens the page, <code>x</code> lists what can be
done to it; <code>info</code> prints the same sections. That is a page of output in a terminal, so every <code>info</code>
takes <code>-s "identity, utilisation"</code> — and <code>--section ?</code> says what a given object has. A test
compares each page against its <code>info</code> command and fails when the page knows something the CLI does not.</td>
</tr>
<tr>
<td><img src="site/img/palette.svg" alt="Ctrl+K searching every object type at once" width="100%"></td>
<td><img src="site/img/cli-find.svg" alt="find — grouped by type" width="100%"></td>
</tr>
<tr>
<td colspan="2"><b>Finding it.</b> <code>Ctrl+K</code> searches VMs, hosts, clusters, vApps, networks, datastores and
templates at once, regrouped on every keystroke; <code>find</code> is the same search, and takes an IP address or the
last three octets of a MAC as readily as a name. Both search names, addresses and guest hostnames — never the inventory
path, which would match everything under a folder.</td>
</tr>
<tr>
<td><img src="site/img/vcenter.svg" alt="The vCenter page, with newer builds on its own release line" width="100%"></td>
<td><img src="site/img/cli-env-version.svg" alt="env version — a tree per environment" width="100%"></td>
</tr>
<tr>
<td colspan="2"><b>What is behind.</b> Every host and vCenter against <em>its own</em> release line — a 7.0 host is
offered 7.0 U3w and never 8.0. <code>env version</code> draws it as a tree per environment, and <code>-e "a, b"</code>
draws two. Information only: there is no <code>--apply</code>, and there will not be one.</td>
</tr>
<tr>
<td><img src="site/img/mount.svg" alt="The mount pane, with what each host answered" width="100%"></td>
<td><img src="site/img/cli-ds-mount-plan.svg" alt="ds add --dry-run — the whole plan, nothing done" width="100%"></td>
</tr>
<tr>
<td colspan="2"><b>Mounting NFS on the hosts that lack it.</b> <code>x</code> then <code>m</code> lists the hosts that
<em>cannot</em> see
the share — never every host with the mounted ones ticked, because a ticked box reads as something you could untick,
and unticking means unmount. They run in parallel and each reports in its own words. On the command line the same
thing has <code>--dry-run</code>, which resolves the whole plan and does nothing.</td>
</tr>
</table>

---

## Unattended

`--json` on any listing or `info` command, and the payload is the point: stable field names,
`null` where a thing is genuinely unknown, and an `env` field whenever a run spans more than
one vCenter — a moref is unique inside one vCenter and not across four. Warnings go to
**stderr**, so a partial answer stays parseable.

```sh
# every powered-on VM whose tools are not running, across two labs
zcli-vsphere -e "cloud, timetest" --json vm list \
  | jq -r '.[] | select(.pwr=="poweredOn" and .tools!="guestToolsRunning") | "\(.env) \(.name)"'

# datastores past 80%, worst first
zcli-vsphere --json --all-envs datastore list \
  | jq -r 'sort_by(-.used)[] | select(.used > 80) | "\(.env)\t\(.name)\t\(.used)%"'

# what is behind, as a work list for a maintenance window
zcli-vsphere --json -e "cloud, timetest" env version \
  | jq -r '.[] | select(.behind > 0) | "\(.env)\t\(.name)\t\(.running) → \(.available)"'

# one section of one object, straight into a check
zcli-vsphere --json host info esxi11 | jq '.sections.evacuation'

# an address off a firewall log, in one call against every registered vCenter
zcli-vsphere --all-envs --json find 10.60.60.54 | jq -r '.[] | "\(.env) \(.type) \(.name)"'
```

For cron and CI, `-y` is the only thing that skips a confirmation — pass it on a command
that changes something; reads never prompt, so a listing needs nothing. `--dry-run` resolves
the whole plan, prints it and exits 0 without touching anything. Exit codes are stable and
documented [below](#exit-codes) — `3` is the connection family, so a wrapper can retry that
and not a `2`.

```sh
# a plan, in full, that changed nothing
zcli-vsphere --dry-run datastore add NFS-06 --server filer.lab --folder /export/NFS-06 --vmknic vmk1

# safe in cron: a read never prompts, and exits non-zero if it could not run
zcli-vsphere --json vm list > /var/lib/inventory/vms.json
```

Credentials come from the encrypted store, or from `ZCLI_VSPHERE_HOST` / `_USER` /
`_PASSWORD` with nothing registered at all — which is what you want in CI. Precedence is one
rule with no exceptions: **flag → environment variable → stored config**.

---

## More of both

<table>
<tr>
<td width="50%"><img src="site/img/templates.svg" alt="The OVA catalogue with two versions of an appliance" width="100%"></td>
<td width="50%"><img src="site/img/logs.svg" alt="The log viewer over the same redacted stream the file gets" width="100%"></td>
</tr>
<tr>
<td><b>An OVA catalogue that outlives your vCenters.</b> Properties are read from the descriptor over a ranged GET —
about 2 MB, not the gigabyte behind it — and pre-answered once, then reused on every vCenter you sync to.
<code>template list</code> shows the same catalogue with a synced column per environment.</td>
<td><b><kbd>F12</kbd> — the log, from inside.</b> The same redacted stream the file gets, last 500 records, with
<kbd>+</kbd>/<kbd>-</kbd> moving the display threshold. The file stays at DEBUG whatever you set here, so a problem
you have already hit does not need reproducing under <code>-v</code>.</td>
</tr>
<tr>
<td><img src="site/img/cli-vm-list.svg" alt="vm list" width="100%"></td>
<td><img src="site/img/cli-ds-list.svg" alt="ds list — usage as bars" width="100%"></td>
</tr>
<tr>
<td><b>Lists that draw.</b> Power state as a mark rather than a word, memory as consumed <i>and</i> active because the
gap is the reclaimable part. <code>--filter</code>, <code>--sort</code> and <code>--limit</code> on every listing;
<code>--json</code> turns the same rows into a payload.</td>
<td><b>Usage as a shape.</b> A datastore at 94% is a different thing to notice than one at 41%, and a column of
percentages makes you do the noticing by arithmetic. Bars are drawn to the width your terminal has, and
<code>--no-icons</code> / <code>--no-color</code> take them off for a log.</td>
</tr>
</table>

---

## Install

An ordinary Python package with a console script, so whichever installer you already use
will work. Nothing here needs a virtualenv, a `requirements.txt`, or a build step.

**With [uv](https://docs.astral.sh/uv/)** — a fast Python package manager from Astral, and
the only route that will fetch a Python for you if you have none:

```sh
curl -LsSf https://astral.sh/uv/install.sh | sh   # or: brew install uv

uvx zcli-vsphere vm list         # run it with nothing installed
uv tool install zcli-vsphere     # or keep it on PATH; upgrade with `uv tool upgrade`
```

**With [pipx](https://pipx.pypa.io/) or pip**, if you already have Python 3.13 or newer:

```sh
pipx install zcli-vsphere        # isolated, on PATH — the one to prefer
pipx run zcli-vsphere vm list    # or nothing installed, the pipx way
pip install zcli-vsphere         # into the current environment — use a virtualenv
```

**From a checkout:**

```sh
# A branch, or before it is on PyPI
uvx --from git+https://github.com/tsugliani/zcli-vsphere zcli-vsphere

uvx --from . zcli-vsphere        # from a clone, packaged
./zcli-vsphere.py vm list        # from a clone, zero packaging — PEP 723 inline deps
```

**In Docker** — the [`Dockerfile`](Dockerfile) builds a small (~93 MB, Alpine) image that
runs as a non-root user. The one mount that matters is your **configuration directory**:
the image points `ZCLI_VSPHERE_CONFIG_DIR` at `/config`, so bind-mount your own there and
every vCenter you have registered comes with it (the encrypted store and its key live side
by side in that directory).

Mount the directory that actually holds `config.enc` and `key`. **If you already run
zcli-vsphere on this host**, ask it — `zcli-vsphere config path` prints exactly where that
is, and you mount the folder shown on its `config` line. **If Docker is your only copy of
the tool** — the likely case, since you just built the image — there is nothing to find
yet: mount any directory (writable) and `env add` *in the container* creates the store
there. The platform default is `~/.config/zcli-vsphere` on Linux and `~/Library/Application
Support/zcli-vsphere` on macOS — or `$XDG_CONFIG_HOME/zcli-vsphere` on either, when that is
set.

```sh
docker build -t zcli-vsphere .

# Point Docker at the folder that holds config.enc + key:
#   • already have zcli-vsphere on this host?  `zcli-vsphere config path` prints it.
#   • Docker is your only copy?  pick any dir — `env add` in the container creates it there.
CFG="$HOME/.config/zcli-vsphere"                          # Linux default
# CFG="$HOME/Library/Application Support/zcli-vsphere"    # macOS default
# CFG="$XDG_CONFIG_HOME/zcli-vsphere"                     # either, when XDG_CONFIG_HOME is set

# mount it; :ro to browse, drop :ro to let `env add` persist back to the host
docker run --rm -it -v "$CFG:/config" zcli-vsphere ls /
docker run --rm -it -v "$CFG:/config" zcli-vsphere vm list
# the TUI needs a TTY — that is what -it gives it
docker run --rm -it -v "$CFG:/config" zcli-vsphere tui
```

No config yet? Run `env add` once with a **writable** mount to create the store, and later
runs reuse it. The container must be able to reach your vCenter over the network — the
default bridge usually can; use `--network host` if it is only routable from the host.

Colours work out of the box: the image declares `COLORTERM=truecolor`, because otherwise
`docker -t` leaves it unset and the theme is quantised to sixteen colours that look nothing
like it. Override with `-e COLORTERM=` or `NO_COLOR=1` if your terminal is not true-colour.

Requires Python ≥ 3.13 — and `uv` will fetch a suitable interpreter itself if you do not have one.

**Python 3.13 and 3.14** are each run in CI on Linux on every push, and on macOS weekly (a macOS runner is billed at ten times a Linux one, and what it catches does not change push to push). The whole suite needs no
vCenter and no network, so there is nothing gated behind a lab.

**Platforms.** Developed and tested on **Linux and macOS**. **Windows is untested** — not unsupported by design,
simply never run there. The parts most likely to differ are the `ssh` hand-off, which suspends the TUI and hands the
terminal over, and the console flows. If you try it, a report either way is welcome.

### Shell completion

Typer builds it in, so it is one command per shell and it completes commands, sub-commands and options:

```sh
zcli-vsphere --install-completion     # detects your shell and writes the hook
zcli-vsphere --show-completion        # print it instead, to review or place yourself
```

Restart the shell afterwards. `bash`, `zsh`, `fish` and PowerShell are supported by the generator.

### Which one should you use?

| You are… | Use |
| --- | --- |
| trying it out | `uvx zcli-vsphere tui` |
| using it daily | `uv tool install zcli-vsphere` |
| on a locked-down jump host with a git clone | `./zcli-vsphere.py` |
| hacking on it | `uv run ./zcli-vsphere.py` or `uv sync` then `uv run zcli-vsphere` |

---

## Quickstart

Four commands from nothing to a running VM.

```sh
# 1 · register a vCenter (tested before it is saved)
zcli-vsphere env add cloud \
    --host vcsa.cloud.zpod.io \
    --user administrator@cloud.zpod.io \
    --insecure

# 2 · put an OVA in your local catalog
zcli-vsphere template add zBox-13.6 \
    --url https://cloud.tsugliani.fr/ova/zbox-13.6.ova \
    --description "Amazing Linux Template"

# 3 · push it to the vCenter as a template
zcli-vsphere template sync zBox-13.6

# 4 · clone from it, with OVF properties pre-answered
zcli-vsphere vm deploy --template zBox-13.6 --name zbox-07 \
    --props ipaddress=10.0.0.17 --power-on --wait-for-ip
```

`zcli-vsphere tui` opens the TUI on your default environment; any other subcommand runs headless and exits. With
**no arguments at all** you get this help, because a bare name typed by somebody meeting the tool should answer
"here is what I can do" rather than taking over the terminal with a full-screen application.

Every flag above is optional — omit them and you are prompted (CLI) or walked through a wizard (TUI). Both paths
run the same resolution logic.

---

## What it actually does

**Connection manager.** Register the vCenters you use by name, once. Credentials live in an encrypted file, not in
your shell history. `-e lab` switches target per command; `Ctrl+E` switches it in the TUI.

**Template catalog.** Your own list of OVA URLs — name, description, URL, and your preferred default values for
that OVA's OVF properties. It is local and vCenter-independent, so it survives environments being rebuilt. OVF
properties are read straight from the OVA descriptor over HTTP, which is the equivalent of `govc import.spec`.

**Sync.** Push a catalogued template into whichever vCenter you are pointed at: import the OVA, bake your default
OVF property values into it, mark it as a template. `sync` only ever creates; `sync --force` replaces, via
rename → import → delete so a failed transfer never leaves you with neither.

**Deploy.** Clone from a synced template with the OVF properties already filled in from your catalog, overriding
only what changes — hostname, address. `--count 3 --name-pattern 'zbox-{n:02}'` for a batch.

**Three ways to navigate, all in the TUI.** An **explorer tree** (`1`) with the same four hierarchies the vSphere
client gives you — Hosts&Clusters, VMs&Folders, Storage, Networks — because a VM lives under a host *and* under a
folder. `Tab` cycles them, the right pane follows the selection, and children load only when a node is expanded, so it
opens instantly on a large vCenter. Two **flat lists** — Networks (`2`) and Storage (`3`) — where the columns say what
a tree cannot: usage bars, VLANs, uplinks, port counts. And **Advanced Search** (`6`), which is every object in the
vCenter at once: filter as you type, then choose on `Ctrl+F` which types are in the table, which fields are columns
and what it is sorted by.

**`Ctrl+K` searches everything, grouped.** Not just VMs — virtual machines, hosts, clusters, vApps, networks,
datastores, templates and commands, regrouped by type on every keystroke, so a query hitting seven kinds of object
shows all seven instead of burying the network you wanted under six VMs. Fixed group order, only groups with hits
drawn, three rows each with a line naming what was hidden, and the best overall match preselected so `Enter` right
after typing usually lands where you meant. `vm:` `h:` `cl:` `va:` `net:` `ds:` `t:` `>` scope to one group. Picking a
result expands the explorer tree to it.

**Walking the tree from the command line.** `ls` answers "what is in here" one level at a time;
`ls --tree` answers "what is the shape of this", with `--depth N` to stop it going all the way:

```sh
zcli-vsphere ls /Datacenter/vm                    # one level, as govc does it
zcli-vsphere ls --tree /Datacenter/vm --depth 2   # folders, vApps and what they hold
zcli-vsphere --json ls --tree /Datacenter/vm      # the same walk, with a depth per row
```

A vApp is in two hierarchies at once — the folder you see it in, and the resource pool it
draws against — so both listings show it under the folder as well, which no walk of the
inventory *path* can reach.

**Everything else you do daily.** A VM detail view with live CPU/memory/network sparklines; power and guest
operations; snapshot trees; portgroup switching; disk growth; CPU/RAM changes; tags. Operations live behind `x`, one
pane listing everything that can be done to the object in front of you, with the unavailable ones saying what they
need.

**One object, in as much detail as the screen shows.** `info` carries every section its detail page draws — and
because that is a page of output in a terminal, every `info` takes `--section`:

```sh
zcli-vsphere host info esxi11 --section ?          # what sections this object has
zcli-vsphere host info esxi11 -s storage-devices   # just the disks, with their claims and partition counts
zcli-vsphere host info esxi11 -s "state, load"     # a list in one flag, or -s state -s load
zcli-vsphere --json host info esxi11 | jq .sections.vmkernel-ports
```

An ambiguous prefix is refused rather than guessed — a host has both `storage-adapters` and `storage-devices`. A
test compares each detail page against its `info` command and fails when the page knows something the CLI does not.

Every section is also a command of its own, for the ones you reach for often enough to want a name — `host load
esxi11` is `host info esxi11 -s load`, down to the byte, and `pool cpu`, `cluster drs` and `vm storage` are the same
bargain. They are hidden from `--help` rather than absent from it: ten more lines per group would bury `list` and
`info`, which are what somebody reading `--help` came for. The names come from the pages themselves, so a section
added tomorrow is a command the same day.

**How it compares, honestly.** PowerCLI, `govc` and a drawer of pyVmomi scripts are not going away, and this does not
replace them: `govc` has 400+ commands across ~35 namespaces (roles, SSO, KMS, content library, `host.esxcli`
passthrough) where this covers perhaps a third of that surface deliberately, and PowerCLI is twenty years of ecosystem,
vendor support and pipelines into a spreadsheet. What this is for is the first ten minutes of a problem — *find it, see
everything about it, see what happened to it, change one thing safely* — across several vCenters at once: `find` by
name, address or MAC answers in about a second, `-e "cloud, timetest"` asks the estate rather than a box, and a host's
nine sections are one page rather than four cmdlets joined by hand. It also draws: load as bars rather than numbers you
compare by arithmetic, memory as consumed *and* active because the gap is the reclaimable part, a host's switches as a
topology, a migration as a progress bar. And it should feel familiar — the explorer carries vSphere's own four
hierarchies, with vSphere's own object types, icons and vocabulary, so the only new thing to learn is that `x` opens the
actions.

**Keystroke injection.** `vm keys` types directly into a VM's virtual keyboard via `PutUsbScanCodes` — no console
session, and your own terminal, browser and keymap are all out of the path. What you write is what the guest gets.
Items are an ordered sequence of literal strings and `@key` tokens, so a whole interaction is one command and one
login:

```sh
# log into a default Linux tty1
zcli-vsphere vm keys zbox-01 "root" @enter @wait:1s "verysecurepassword" @enter

# restart sshd on a box you just locked yourself out of
zcli-vsphere vm keys zbox-01 "systemctl restart sshd" @enter

# nested ESXi: restart the management network from the DCUI
zcli-vsphere vm keys esx-nested-01 @f2 @wait:1s "root" @tab "VMware1!" @enter @wait:2s \
                                  @down @down @down @down @enter @f11

# same fix across every lab box
zcli-vsphere vm keys --filter zbox "systemctl restart sshd" @enter -y
```

`@wait:2s` pauses, `@0x52` sends a raw HID code, `@@` is a literal `@`. Reusable flows go in a `--script` file or a
saved `--macro`. Since the keyboard API is send-only, `vm screenshot` closes the loop.

**A shell on the object, from wherever you already are.** `host ssh` and `vm ssh` take the address off the object —
the host's name, or what VMware Tools reports for a guest — and `exec` into `ssh`, replacing this process rather than
wrapping it, so the session is exactly the one you would have typed: your keys, your agent, your escape sequences,
your exit code.

```sh
# root@, because ESXi has no other interactive account worth guessing at
zcli-vsphere host ssh esxi11.cloud.zpod.io

# a guest is somebody else's machine, so nothing is assumed — this is ssh's own default user
zcli-vsphere vm ssh zbox-01

# unless you say
zcli-vsphere vm ssh zbox-01 -u root

# what it would run, without running it
zcli-vsphere vm ssh zbox-01 -u root --print
```

`-u/--user` is the same choice the TUI's <kbd>h</kbd> puts in a box before it connects, and the default is the same
value that box is prefilled with: `root` for a host, and for a VM nothing at all — an invented username in somebody
else's guest is a failed login and, often enough, a locked account. A VM that is powered off, or whose Tools report no
address, says which of those it is instead of running `ssh` against an empty string.

**vApps as first-class citizens.** `vim.VirtualApp` containers — the thing that makes a nested lab boot in the right
order:

```sh
zcli-vsphere vapp list
zcli-vsphere vapp info zpod-vapp-01          # resources, members, IP policy, properties
zcli-vsphere vapp on zpod-vapp-01            # vCenter starts the members in the vApp's own order
zcli-vsphere vapp shutdown zpod-vapp-01      # and stops them in reverse, per-VM stop actions honoured
zcli-vsphere vapp vm add zpod-vapp-01 zbox-07
```

The order itself is vCenter's: `PowerOnVApp_Task` honours what the vApp declares, including
the delays and the wait-for-Tools flags. This tool does not read that table back or offer to
set it — `--dry-run` names the members it would act on, which is the part worth confirming.

Note that `vapp` (the container) and `vm props` (vApp *properties* on a VM) are different things wearing the same
name — VMware's overloading, not ours. A vApp container has its own inherited property set at `vapp props`.

**Export to OVF/OVA**, for VMs and vApps alike:

```sh
zcli-vsphere vm export zbox-01 -o /srv/ova/zbox-01.ova --shutdown --restore-power
zcli-vsphere vapp export zpod-vapp-01 -o /srv/ova/zpod-lab.ova --shutdown
zcli-vsphere vm export zbox-01 -o /srv/ovf/zbox-01/ --format ovf
```

vSphere refuses OVF export for anything powered on, so both commands **check power state before creating the lease**
and refuse with the fix rather than dying halfway through 40 GB. `--shutdown` handles it for you. A `.mf` manifest
with SHA-256 is always written.

This closes a useful loop: build a nested lab by hand once → `vapp export` → `template add --url file:///…` →
`template sync` to any other vCenter. Catalog URLs accept `file://`, and a local file counts as already cached.

**Storage that a lab actually needs.** A share exists and only some hosts can see it: `x` then `m` on a datastore
lists the ones that **cannot** — never every host with the mounted ones ticked, because a ticked box reads as something you
could untick, and unticking means unmount. Adding one is a five-step wizard (`x` then `+`), including which VMkernel adapter
each host mounts it through — one for all of them, or one each:

```sh
zcli-vsphere host vmknics                            # which adapter is on which subnet, per host
zcli-vsphere datastore mount NFS-02 esxi12           # or no host: every one missing it
zcli-vsphere --dry-run datastore add NFS-06 --server filer.lab \
    --folder /export/NFS-06 --vmknic vmk1     # the whole plan, nothing done
```

The vmknic binding is real and was checked on a live host: the same share bound to an adapter on the storage subnet
mounts, and bound to one on the wrong subnet answers *unable to connect to NFS server*. **There is no unmount, and a
test enforces it** — a datastore with a running VM on it is not recoverable from this side of the API.

**And what is *on* a datastore.** `vm hw iso` could mount an ISO from a datastore and nothing here could put one
there, which is the kind of gap a coverage sweep finds and a report does not:

```sh
zcli-vsphere datastore files list NFS-05             # what is on it — the kind read off the browser
zcli-vsphere datastore files list NFS-02 --tree      # the whole share, stems and all
zcli-vsphere datastore files mkdir NFS-05:/ISOS      # parents included, twice is not an error
zcli-vsphere datastore files upload ./debian.iso NFS-05:/ISOS
zcli-vsphere vm hw iso web-01 --iso NFS-05:/ISOS/debian.iso
```

A path may be written `NFS-05:/ISOS`, `NFS-05/ISOS` or vSphere's own `[NFS-05] ISOS`, and every one of those
commands takes all three. Uploading over an existing file is refused without `--force`; a VM with no CD drive gets
one; and an ISO on a datastore the VM's host cannot see is refused by name, with the `datastore mount` that fixes
it, rather than by vCenter's *Provided backing file is not accessible from host*. **There is no command that
deletes a file** — a datastore holds the disks of running VMs, and the safe version of that command looks exactly
like the one that is not.

**Moving things.** A host vMotion (`x` then `V`) with vCenter's own pre-flight per candidate, a storage vMotion
(`x` then `S`) that
shows what each datastore would be at *once this VM lands on it* rather than leaving you to work it out from two
numbers already on the row, and a cross-vCenter migration (`vm xvmotion`) for moving between environments. All three
run the same `CheckRelocate`/`CheckMigrate` pre-flight first, so a refusal arrives before the copy rather than four
minutes into it.

**Failures say what the host said.** vCenter reports a failed mount as `An error occurred during host configuration:
.` — a template with an empty slot where the reason should be — and puts the reason in a field beside it, wrapped in
"Operation failed, diagnostics report:" and finished with a VSI node reference. Every fault in this tool reads that
field and prints the sentence between the two, so a denied export, a wrong path and an adapter on the wrong subnet
are three different problems instead of one shrug.

**History, filtered.** `task` and `event` take the whole environment or one object, and the filters are what turn a
wall of history into an answer:

```sh
zcli-vsphere task -n 60 --name nas --since 7d      # by task name, in a time window
zcli-vsphere task --user administrator --message error   # who did it, and what broke
zcli-vsphere event esxi11 -n 8                     # one object's own history
```

**`-l` / `--long`, for the detail a row cannot hold.** A terminal is finite, so a detail page keeps its longest
fields behind a `▸` and a listing leaves out the inventory path. `--long` is a *global* flag — before the command,
like `-e` — and it opens both: the path column on every listing, and the collapsed fields on every `info`. A physical
NIC's model name is the usual reason to reach for it:

```sh
zcli-vsphere host info esxi11 -s physical-nics
#   vmnic0  ▸ 00:50:56:91:f5:d9  10 Gb  nvmxnet3  2.0.0.31  fw 4   uplink for DSwitch

zcli-vsphere --long host info esxi11 -s physical-nics
#   vmnic0  ▾ 00:50:56:91:f5:d9  10 Gb  nvmxnet3  2.0.0.31  fw 4   uplink for DSwitch
#       VMware Inc vmxnet3 Virtual Ethernet Controller
```

`--json` always carries the expanded values, whatever `--long` says: a payload that hid a field to save width would
be hiding it from a program that has no width.

**It follows your terminal.** `--theme dark|light|auto`, and `auto` asks the terminal what colour it is actually
painted, which is the one method that survives ssh. The same three are in `F10`, which also holds icons on or off,
bar width, whether console URLs are shown in full, and whether the TUI grabs the mouse at all — `--no-mouse` is the
same setting for one run, for a terminal whose own selection you would rather keep.

---

## Command reference

`govc`'s noun-then-verb naming, so if you know govc you can guess the command. **Generated
from the command tree** by `tools/readme_commands.py`, and a test fails the build when this
table and the CLI disagree — an earlier hand-written version had drifted to sixteen
commands that did not exist.

`ls` is accepted everywhere `list` is, and `net` and `ds` are accepted as shortcuts for
`network` and `datastore`. They are hidden rather than listed here: a reference that shows
both spellings invites you to wonder how they differ.

<!-- commands: generated by tools/readme_commands.py — do not edit by hand -->

| Group | Commands | |
| --- | --- | --- |
| *(top level)* | `ls` · `find` · `related` · `inspect` · `event` · `task` · `doctor` · `tui` | browse a path, find anything, see what is related, read the history |
| `env` | `add` · `list` · `test` · `use` · `rm` · `info` · `report` · `version` | the vCenters you have registered, and what each is running |
| `vm` | `list` · `protected` · `info` · `on` · `shutdown` · `restart` · `off` · `reset` · `console` · `move` · `xvmotion` · `rm` · `clone` · `task` · `event` · `keys` · `screenshot` · `deploy` · `import-spec` · `import` · `export` · `ssh` | the object most of this tool exists for |
| `vm snapshot` | `list` · `tree` · `info` · `create` · `rm` · `revert` | read the tree; create, rm and revert, each guarded by its cost |
| `vm template` | `list` |  |
| `vm net` | `targets` · `list` · `set` · `connect` · `disconnect` · `add` | a VM's NICs, and what they can be moved onto |
| `vm disk` | `list` · `grow` · `add` | virtual disks — growing one is refused if it would shrink |
| `vm hw` | `upgrade` · `set` · `iso` | CPU, memory and the CD drive |
| `vm props` | `list` · `set` | vApp properties *on a VM* — vCenter's overloading, not ours |
| `vm guest` | `info` · `ps` · `kill` · `run` · `login` · `logout` · `list` · `get` · `get-all` · `set` · `set-all` · `delete` | what VMware Tools reports from inside, and what it can do there — processes, a command, a saved login |
| `vm guest files` | `list` · `download` · `upload` · `mkdir` · `rm` · `mv` | the guest's filesystem over Tools, no network to the VM needed |
| `vm tag` | `list` · `add` · `rm` | categories and tags, over the REST API |
| `host` | `list` · `info` · `vmknics` · `esxcli` · `ssh` | ESXi hosts — nine sections of detail, and a shell on one |
| `host service` | `list` · `start` · `stop` · `restart` · `enable` · `disable` | SSH, NTP, the lot — start, stop and boot policy |
| `host maintenance` | `enter` · `exit` | enter with an evacuation plan, exit when it is done |
| `host settings` | `list` · `get` · `set` |  |
| `cluster` | `list` · `info` | DRS, HA and what the cluster is actually carrying |
| `cluster vsphere-ha` | `info` · `enable` · `disable` · `reset` |  |
| `network` | `list` · `info` |  |
| `network vds` | `list` · `info` |  |
| `network vss` | `list` · `info` |  |
| `datastore` | `list` · `info` · `mount` · `rm` · `add` |  |
| `datastore cluster` | `list` · `info` |  |
| `datastore files` | `list` · `mkdir` · `upload` · `rm` |  |
| `vapp` | `list` · `info` · `on` · `shutdown` · `suspend` · `restart` · `off` · `ip` · `create` · `clone` · `rm` · `export` | start order first, because that is what a vApp is for |
| `vapp vm` | `add` · `rm` |  |
| `vapp props` | `list` · `set` | the container's own inherited property set |
| `pool` | `list` · `info` | resource pools |
| `policy storage` | `list` · `get` · `vms` · `create` · `update` · `rm` |  |
| `protected` | `add` · `rm` · `list` |  |
| `vsan` | `health` · `capacity` · `resync` · `disks` |  |
| `folder` | `list` · `create` · `rm` |  |
| `alarm` | `list` · `ack` · `clear` | what is red, and acknowledging it |
| `tag` | `list` · `vms` · `add` · `rm` | the tag catalogue itself |
| `template` | `add` · `list` · `info` · `inspect` · `set` · `edit` · `refresh` · `rm` · `unsync` · `sync` · `cache` · `status` | your OVA catalogue, and syncing it into a vCenter |
| `config` | `path` · `set` · `settings` · `show` | where things live, what is set, and saved keystroke macros |
| `config passphrase` | `set` · `change` · `remove` |  |
| `config macro` | `add` · `list` · `rm` | reusable `vm keys` sequences |
| `index` | `list` · `refresh` | the local cross-environment search index |

<!-- /commands -->

Full flags, output samples and TUI screens: **[site/index.html](site/index.html)**.

### Global options

| Option | Effect |
| --- | --- |
| `-e, --env NAME` | Which registered vCenter to talk to |
| `--json` | Machine-readable output on every list/info command |
| `-v` … `-vvvv` | Log to the screen, one level per `v`: errors, info, debug, every call and its arguments. Off with none. Also `-v 3`, and it works before or after the subcommand |
| `-q, --quiet` | Errors only |
| `-y, --yes` | Skip confirmations — the only thing that does (required for destructive ops in scripts; reads never prompt) |
| `--dry-run` | Print the fully resolved plan and exit 0 |
| `--insecure` | Skip TLS verification for this invocation |
| `--no-color` | Also implied by a non-TTY stdout or `NO_COLOR` |

### Environment variables

`ZCLI_VSPHERE_ENV`, `_HOST`, `_USER`, `_PASSWORD`, `_PORT`, `_INSECURE`, `_CONFIG_DIR`, `_LOG_LEVEL`.

Precedence is one rule with no exceptions: **flag → environment variable → stored config**. Setting `_HOST` and
`_USER` with nothing registered works, which is what you want in CI.

### Exit codes

| Code | Meaning |
| --- | --- |
| 0 | Success, or a dry run that resolved cleanly |
| 1 | Unexpected internal error — worth a bug report |
| 2 | Usage or validation (bad flags, missing required property, refused disk shrink) |
| 3 | Connection, TLS, authentication, or privilege |
| 4 | Object not found |
| 5 | A vSphere task failed (the fault message is printed) |
| 6 | Aborted by the operator |
| 7 | Partial success in a bulk operation |

---

## Files on disk

Locations follow the platform's own conventions, so rather than guess, ask:

```console
$ zcli-vsphere config path

  config    ✓ /Users/you/.config/zcli-vsphere/config.enc        8 KB
              environments, templates and settings, encrypted
  previous  ✓ /Users/you/.config/zcli-vsphere/config.enc.prev   8 KB
              the generation before the last save
  key       ✓ /Users/you/.config/zcli-vsphere/key               44 B
              what decrypts the two above — back this up
  cache     ✓ /Users/you/Library/Caches/zcli-vsphere/ova        1003 MB
              staged OVAs, from `template cache`
  index     ✓ /Users/you/.config/zcli-vsphere/index             102 KB
              the cross-environment search index
  log       ✓ /Users/you/Library/Application Support/zcli-vsphere/zcli-vsphere.log   1 MB
              always on, always DEBUG, rotated at 10 MB
```

| Path | Contents |
| --- | --- |
| `~/.config/zcli-vsphere/config.enc` | Environments + template catalog, Fernet-encrypted |
| `~/.config/zcli-vsphere/key` | Encryption key, mode `0600`, generated on first run |
| `~/.config/zcli-vsphere/index/` | Per-environment search index. Names and paths only, no secrets |
| `~/.cache/zcli-vsphere/ova/` | Cached OVAs. Safe to delete |
| the log — see below | Rotating log, 10 MB × 5 |

**On the encryption:** the key sits next to the ciphertext. That protects you from a leaked backup, a synced
dotfiles repo, or someone reading over your shoulder — not from an attacker who already has your UID. It is the
deliberate trade for working unattended over SSH with no passphrase prompt.

### The log

`zcli-vsphere.log` lives in the platform's **state** directory — machine-local, disposable, and deliberately not
beside the config, which people sync:

| Platform | Path |
| --- | --- |
| Linux | `~/.local/state/zcli-vsphere/zcli-vsphere.log` |
| macOS | `~/Library/Application Support/zcli-vsphere/zcli-vsphere.log` |
| Windows | `%LOCALAPPDATA%\zcli-vsphere\zcli-vsphere.log` |

It records at **DEBUG whatever the console flags say** — `-v` raises the *console* level and `-q` silences the
console entirely, but neither touches the file. Someone who has already hit a problem does not have to reproduce it
under `-v` to have something to send. It rotates at 10 MB and keeps 5.

`zcli-vsphere inspect REF` is the escape hatch from every curated view: the object's VMODL type, each property with its
declared type and current value, `--methods` for the signatures and the privilege each one needs, `--path
config.hardware` to descend. The TUI has the same thing on `i` inside the actions pane. The whole object arrives in one
batched read, so descending costs nothing more, and a property vCenter refuses is shown as refused rather than blank.

**Ask the estate, not a box.** `-e "cloud, timetest"` runs *any* reading command against several environments at
once, and `--all-envs` (accepted either before or after the command) against every registered one — live, with an `ENV`
column first and an `env` field in `--json`, because a moref is unique within one vCenter and not across four:

```sh
# what is behind, on every vCenter and every host of two labs
zcli-vsphere -e "cloud, timetest" env version

# the VM, wherever it lives
zcli-vsphere -e "cloud, timetest" vm list --filter zbox

# an address off a firewall log — the name, the address and the guest hostname are searched,
# the inventory path never is
zcli-vsphere -e "cloud, timetest" find 10.60.60.54

# a MAC off a switch port, in full or by the last three octets
zcli-vsphere -e "cloud, timetest" find 00:50:56:98:0a:82
zcli-vsphere -e "cloud, timetest" find 98:0a:82

# then the object itself, one section at a time
zcli-vsphere -e cloud vm info aaaa -s "identity, vmware-tools"
```

An environment that will not answer is a warning beside the table rather than a failed command — and a search falls
back to that environment's cached index, with the age on the row so nobody reads it as live. A test enumerates the
command tree and runs every reading command against two vCenters in both spellings, so a command added later cannot
quietly accept the flag and answer for one. Commands that *act* refuse a comma list: `vm rm -e cloud,timetest` has no
sensible meaning.

`--log-file PATH` writes an *additional* copy of one run to a path you choose; the always-on log keeps its own.

`--svg PATH` writes what the run *showed* — colour, tables and all — as an SVG, on success and on failure alike, which
is usually the fastest way to put a terminal into a ticket. It is drawn at the width the output needs rather than the
width of your window, so a wide terminal does not export a mostly-empty picture. It is refused alongside `--json`: machine output goes
straight to stdout and never reaches the recorder, so the picture would be blank.

`--html PATH` writes the same capture as an HTML `<pre>` block instead of a drawing — one fragment, colours inline,
ready to drop into a page that already has a stylesheet. Both flags can be given at once, and then the picture and the
text are two renderings of one run rather than two runs that agree. Which you want depends on what the reader has to do
with it: a picture is exact at any zoom, and text can be selected, copied, searched by the browser's own find, read
aloud by a screen reader, and re-wrapped on a phone. It is a quarter of the bytes, too. The website shows both, over
one tab.

Passwords, session tokens and NFC lease tickets are redacted in **every** log sink — at the sink, not the call site,
because call sites forget — so verbose output and the log file are both safe to paste into an issue.

### Reporting something

```console
$ zcli-vsphere doctor

  VERSION
    zcli-vsphere  0.2.1
    python        3.13.14 (CPython)
    platform      Darwin 25.5.0 · arm64
    tested on     Linux and macOS · Windows is untested
    pyvmomi       9.1.0.0
    …
  PATHS
    log       ~/Library/Application Support/zcli-vsphere/zcli-vsphere.log
  CONFIG
    env cloud vcsa.demo.local:443 · administrator@vsphere.local · tls skipped · credential stored
```

Safe to paste: no password, session token or NFC ticket is read, let alone printed — only whether a credential is
stored at all. It needs no network, which matters because it is most wanted exactly when something cannot be
reached; `--connect` adds the connection probe. Send that block and the log below, and a report needs no further
questions.

The TUI has no sink of its own: <kbd>F12</kbd> opens a viewer over the same redacted stream — the last 500 records,
with the level coloured, <kbd>+</kbd>/<kbd>-</kbd> moving the display threshold and <kbd>y</kbd> copying the file's
path. That threshold is display only; the file stays at DEBUG whatever it is set to. <kbd>F10</kbd> holds the same
setting, so it survives a restart.

---

## Testing

Three tiers, all of them against something real. The default run needs nothing and
touches no network.

```sh
uv run pytest                                  # unit only — fast, hermetic
uv run pytest -m "live and not e2e"            # + a lab from tests/lab.toml, reads only
uv run pytest -m live --live-e2e               # + create / change / delete
```

### Every run also says what the screenshots look like now

The suite guards each of the 135 committed captures against the last *committed* one, which
goes green again the moment an update is accepted. So every run also compares them with the
ones the last release shipped, and writes `svg_drift_report.html` when anything moved —
before and after side by side, CLI and TUI in their own sections, with each capture's text
diff underneath. It reports and never fails: a changed picture is ordinary work.

```sh
uv run python tools/svg_drift.py --open          # the report, in a browser
uv run python tools/svg_drift.py --since v0.2.4  # against an older release
ZCLI_NO_SVG_DRIFT=1 uv run pytest                # for the run that wants quiet
```

### Live tests are opt-in twice and cannot touch anything they did not create

1. **One list of targets.** [`tests/lab.toml`](tests/lab.toml) describes the two nested labs the suite may touch —
   host, credentials, cluster, datastore, network, template — and `ZCLI_VSPHERE_TEST_ENV` must name one of them. A
   registered environment the file does not describe is never a test target, and no flag adds one. The credentials
   in it are committed on purpose: throwaway labs, rebuilt when they break. Yours go in the gitignored
   `tests/live.local.toml`, which is read first.
2. **Everything is prefixed.** Each run mints an id; every object it creates is named `zcli-vsphere-test-<runid>-*`. A
   fixture asserts the prefix immediately before any destroy, delete or power-off — a test that reaches for an
   object it did not create fails instead of proceeding.
3. **Teardown always runs.** A session finalizer plus an `atexit` hook sweep everything matching the run prefix, so
   Ctrl+C or a crashed test still cleans up. `--live-keep` leaves them and prints the cleanup command.
4. **End-to-end tests are separately gated** behind `--live-e2e`.

### What a live test environment needs

- A vCenter and credentials, registered and allow-listed. Ideally not production.
- A named cluster or resource pool, and a datastore with ~10 GB free.
- **Two portgroups — one standard, one distributed.** The only way to test that the NIC backing-type branch is
  correct.
- A writable VM folder (created if missing, removed at teardown).
- A small OVA URL — something like Photon (~310 MB) rather than a 2 GB appliance, so the import suite takes minutes
  instead of hours.
- One tag category, for REST attach/detach.

Coverage is tracked as a per-feature CRUD matrix in the
[testing section of the docs](site/index.html#testing) — every command group has a row, and no feature is done
until a test drives its command line — against the recorded estate at the unit tier, or
against a lab at the live one.

---

## Development

```sh
git clone https://github.com/tsugliani/zcli-vsphere
cd zcli-vsphere
uv sync                      # dev environment from pyproject.toml
uv run pytest
uv run ruff check .
uv run zcli-vsphere --help
```

The look and feel is written down: [`design/`](design/README.md) — the rules and the
palette, then [`tui.md`](design/tui.md) and [`cli.md`](design/cli.md) naming every part of
both surfaces, with wireframes and the constraints each one carries. Read them
before drawing anything — a consistent surface is what makes two programs feel like one
tool.

Most of this repository is generated — the website, the build book, the command table
below, the test-count badge and the agent skill all come out of the code, and each has a
test that fails when it falls behind. [`AGENTS.md`](AGENTS.md) is the working guide: what to
regenerate after what, why a failing parity test usually means "run a generator", and which
decisions here are deliberate rather than unfinished. It is written for coding agents and is
the fastest way in for a person too.

### Layout

```
zcli-vsphere/
├── pyproject.toml        # hatchling · [project.scripts] · source of truth for deps
├── zcli-vsphere.py       # PEP 723 shim — ~10 lines, bootstrap and delegate
├── zcli_vsphere/
│   ├── cli/              # Typer app + command groups
│   ├── tui/              # Textual screens
│   ├── config.py         # Pydantic models · encrypted store
│   ├── log.py            # loguru sinks + redaction
│   ├── vsphere.py        # pyvmomi session · batched property collector
│   ├── rest.py           # httpx client for tags, created lazily
│   ├── ovf.py            # OVA descriptor parsing
│   ├── importer.py       # CreateImportSpec → HttpNfcLease → MarkAsTemplate
│   └── render.py         # rows → Rich table or --json
├── tests/
└── site/index.html       # the specification / documentation site
```

`pyproject.toml` is authoritative for dependencies; the PEP 723 block in `zcli-vsphere.py` duplicates it out of
necessity, and `tests/test_packaging.py` fails if the two ever diverge.

### Releasing

The changelog is cut first — `[Unreleased]` becomes the version, `zcli_vsphere/__init__.py`
moves with it, and the entries worth a picture become a `Release` in `tools/site_data.py`.
The full procedure is at the top of [`CHANGELOG.md`](CHANGELOG.md).

```sh
uv run python tools/svg_drift.py --open      # what changed on screen since the last release
uv run python tools/agent_skill.py           # the agent skill, from the command tree
uv run python tools/build_site.py && uv run python tools/gallery.py
uv run pytest && uv run ruff check .
git tag -a v0.3.0 -m "0.3.0 — …" && git push --tags   # publishes the note and the package
```

Pushing the tag runs [`.github/workflows/release.yml`](.github/workflows/release.yml), which
publishes that version's `CHANGELOG.md` section as the body of the GitHub release — the
Releases tab used to list tags with nothing under them — and then the package to PyPI,
with trusted publishing, so no token is stored anywhere. Before the upload,
`tools/check_dist.py` refuses an sdist carrying the labs' credentials and a README with a
link that only resolves on GitHub; PyPI never takes the same version twice. To do the note
by hand, or to fix one after the fact:

```sh
uv run python tools/release_notes.py 0.3.0            # print what would be published
uv run python tools/release_notes.py 0.3.0 --publish  # create it, or update it in place
```

It can never create a tag it cannot find. No `setup.py`, no twine.

### Code style

Guard clauses and early returns. No abstraction that does not pay for itself. Comments explain *why* where the
logic is non-obvious, and are absent where the code already says it. Readability over cleverness — this is a tool
you reach for while something is broken.

---

## Design notes worth knowing

- **Templates are inventory VMs marked as template**, not Content Library items.
- **Therefore there is no vCenter-side URL pull.** vCenter can only fetch a URL itself through the Content Library
  API. The SOAP import path is always a client-side upload, so the two transfer methods are `stream` (URL →
  zcli-vsphere → vCenter, no local disk) and `cache` (stage locally, resumable). `auto` streams and falls back to caching when the
  source stalls.
- **No IP-collision checking.** The same address on two portgroups in different L2 domains is legitimate, and
  vCenter cannot tell you which fabric a portgroup reaches. Property values are validated against their declared
  OVF type and nothing more.
- **Guest identity comes from OVF properties only** in v1. `--cloud-init` and `--customize` are reserved flag names
  that appear in `--help` marked TBD and exit 2 if used.
- **Tags need the REST API** — they do not exist in SOAP. A lazily-created `httpx` client handles them, and the tag
  map is fetched in one batch call per session so `vm list --tag` costs one extra call regardless of inventory size.
- **All list views go through one batched property collector.** Every plain attribute access on a pyvmomi managed
  object is a SOAP round trip, so nothing reads attributes directly.

Full rationale: **[site/index.html#open](site/index.html#open)**.

---

## Credits

**[virten.net](https://www.virten.net)** — the update check would not exist without it.

VMware publishes build numbers across release notes, KB articles and a dozen product pages, and nowhere in a form a
program can read. Florian ([@virten](https://x.com/virten), [about](https://www.virten.net/about/)) has maintained a
machine-readable index of them for years, as a community effort, for free:

| Feed | Used for |
| --- | --- |
| [`vcenterReleasesV2.json`](https://www.virten.net/repo/vcenterReleasesV2.json) | vCenter builds, keyed by build number and split by installer OS |
| [`esxiReleasesV2.json`](https://www.virten.net/repo/esxiReleasesV2.json) | ESXi builds, keyed by build number |

Both carry `minorRelease`, which is the field the whole feature turns on: it is what lets a 7.0 host be offered
7.0 U3w and never 8.0. Without it, comparing build numbers alone would offer a 9.0 vCenter an 8.0 "upgrade", because
8.0 U3j (`25413364`) is a higher build than 9.0.2 (`25148086`).

zcli-vsphere reads these files and nothing else from virten.net — [only when you ask](#what-it-looks-like), caching
the result and showing its age beside anything it claims. If you find the update check useful, the thanks belong
there. Consider [supporting the site](https://www.virten.net).

Also standing on: [pyVmomi](https://github.com/vmware/pyvmomi), [Textual](https://textual.textualize.io) and
[Rich](https://rich.readthedocs.io), [Typer](https://typer.tiangolo.com), and `govc`'s noun-then-verb naming, which
this borrows deliberately so anyone who knows [govmomi](https://github.com/vmware/govmomi) can guess the command.

The pictures draw with [Maple Mono](https://github.com/subframe7536/maple-font), every object's icon is a
[Font Awesome](https://fontawesome.com) icon by way of [Nerd Fonts](https://www.nerdfonts.com), and the website's
recordings play in [asciinema-player](https://github.com/asciinema/asciinema-player) — each under its own licence, see
[License](#license).

---

## Disclaimer

zcli-vsphere is a personal, **vibe-coded** tool — nearly every line was written by an AI
assistant under human direction, review and lab. It is provided **as is**, under the MIT
licence, **without warranty of any kind**, express or implied. It talks to live vCenters and
can change and destroy real infrastructure: **you use it entirely at your own risk, and you
alone are responsible and liable for whatever it does to the systems you point it at.** Run
it somewhere that does not matter before anything that does.

## License

zcli-vsphere is MIT: see [LICENSE](LICENSE). That covers the project's own code. The third-party pieces it carries
keep their own licences:

| What | Where | Licence |
| --- | --- | --- |
| **The icon font**, a 9 KB subset of [Maple Mono NF](https://github.com/subframe7536/maple-font). The one third-party file in the package: `--svg` writes it into every picture it makes, so the icons draw without a Nerd Font installed. The README's and the website's pictures carry it too. | `zcli_vsphere/assets/mono-nf.woff2` | SIL Open Font License 1.1, in [FONT-LICENSE.txt](zcli_vsphere/assets/FONT-LICENSE.txt) |
| **The object icons inside that font**: [Font Awesome](https://fontawesome.com) Free icons, by way of [Nerd Fonts](https://www.nerdfonts.com). | the same file | CC BY 4.0, see [fontawesome.com/license/free](https://fontawesome.com/license/free) |
| **[asciinema-player](https://github.com/asciinema/asciinema-player)**, which replays the website's recordings. In the repository and the source archive, not in the package. | `tools/assets/asciinema-player/` | Apache 2.0, in [its LICENSE](tools/assets/asciinema-player/LICENSE) |

None of these licences reaches the rest of the project. The font's allows it to be bundled "with any software",
and "does not apply to any document created using the Font Software": a picture `--svg` makes is yours. The font
also carries its copyright and licence inside it, so a picture that travels on its own still names them.

The libraries pip installs alongside — [pyVmomi](https://github.com/vmware/pyvmomi), Textual, Rich, Typer and the rest
of the dependencies in `pyproject.toml` — are separate packages under their own licences. None is copied into this one.
