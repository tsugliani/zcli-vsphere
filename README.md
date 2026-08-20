<h1 align="center">zcli-vsphere</h1>

<p align="center">
  <b>vSphere from the terminal, without the client.</b><br>
  A CLI <i>and</i> a TUI over one codebase, for people who already know vSphere
  and would rather it took two keystrokes.
</p>

<p align="center">
  <a href="https://github.com/tsugliani/zcli-vsphere/actions"><img alt="ci" src="https://img.shields.io/github/actions/workflow/status/tsugliani/zcli-vsphere/ci.yml?branch=main&label=ci&style=flat-square"></a>
  <img alt="python" src="https://img.shields.io/badge/python-3.13%20%7C%203.14-blue?style=flat-square">
  <img alt="platform" src="https://img.shields.io/badge/tested%20on-Linux%20%C2%B7%20macOS-lightgrey?style=flat-square">
  <img alt="licence" src="https://img.shields.io/badge/licence-MIT-green?style=flat-square">
  <img alt="tests" src="https://img.shields.io/badge/tests-870%20unit%20%C2%B7%2077%20screens-brightgreen?style=flat-square">
</p>

```sh
uvx zcli-vsphere tui      # the TUI, on your default vCenter
uvx zcli-vsphere vm list  # or any command, headless
```

<img src="docs/img/explorer.svg" alt="The explorer: one tree, four hierarchies, live detail beside it" width="100%">

**Nothing in the TUI that you cannot script.** Every action the TUI offers has a command behind it, and a test fails
the build if one appears without — so anything you learn to do interactively goes into a runbook unchanged.

**Nothing is fetched behind your back.** This tool holds vCenter administrator credentials, so it is worth being
precise about what it reaches for. It talks to the vCenter you point it at, and to nothing else, unless you ask:

| | |
| --- | --- |
| Other registered vCenters | Never contacted. `Ctrl+K` searches them from a **local index** you refresh with `zcli-vsphere index`. An unindexed environment is listed as unindexed, not connected to. |
| Release data for the update check | A file on disk, from [virten.net](https://www.virten.net). `U` in the TUI or `updates --refresh` is the only thing that fetches it, and its age is always shown next to what it claims. |
| Telemetry, analytics, crash reporting | None. There is no code that sends anything anywhere. |
| The log | Local file. Passwords, session tokens and NFC tickets are redacted **at the sink**, so it is safe to paste. |

---

## What it looks like

<table>
<tr>
<td width="50%"><img src="docs/img/palette.svg" alt="Ctrl+K searching every object type at once" width="100%"></td>
<td width="50%"><img src="docs/img/host-detail.svg" alt="A host page: state, hardware, load, evacuation" width="100%"></td>
</tr>
<tr>
<td><b>Ctrl+K — everything, grouped.</b> VMs, hosts, clusters, vApps, networks, datastores and templates, regrouped
on every keystroke. Matches names, IP and MAC addresses and guest hostnames. <code>@</code> widens it to every other
vCenter you have indexed.</td>
<td><b>Enter — everything known about an object, beside everything you can do to it.</b> Actions declare their own
preconditions, so one you cannot use says <i>needs on</i> rather than failing when pressed.</td>
</tr>
<tr>
<td><img src="docs/img/templates.svg" alt="The OVA catalogue with two versions of an appliance" width="100%"></td>
<td><img src="docs/img/vcenter.svg" alt="The vCenter page, with available updates on its own release line" width="100%"></td>
</tr>
<tr>
<td><b>An OVA catalogue that outlives your vCenters.</b> Properties are read from the descriptor over a ranged GET —
about 2 MB, not the gigabyte behind it — and pre-answered once, then reused on every vCenter you sync to.</td>
<td><b>Newer builds, on each thing's own release line.</b> A 7.0 host is offered 7.0 U3w and never 8.0; a 9.0 vCenter
is never offered 9.1. Information only — there is no <code>--apply</code>.</td>
</tr>
</table>

---

---

## Install

Nothing here needs a virtualenv, a `requirements.txt`, or a build step.

```sh
# Run it without installing anything — uv fetches deps into a throwaway env
uvx zcli-vsphere vm list

# Before it is on PyPI, or to run a branch
uvx --from git+https://github.com/tsugliani/zcli-vsphere zcli-vsphere

# Keep it on PATH
uv tool install zcli-vsphere
pipx install zcli-vsphere        # equivalent, if you prefer pipx

# From a clone, packaged
uvx --from . zcli-vsphere

# From a clone, zero packaging — PEP 723 inline dependencies
./zcli-vsphere.py vm list
```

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
OVF property values into it, mark it as a template. `sync` only ever creates; `force-sync` replaces, via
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

**vApps as first-class citizens.** `vim.VirtualApp` containers — the thing that makes a nested lab boot in the right
order — with the start/stop order table front and centre:

```sh
zcli-vsphere vapp list
zcli-vsphere vapp info zpod-vapp-01          # resources, order table, IP policy, properties
zcli-vsphere vapp order zpod-vapp-01         # members, grouped by start order
zcli-vsphere vapp on zpod-vapp-01            # ordered power-on, reported group by group
zcli-vsphere vapp shutdown zpod-vapp-01      # reverse order, honours per-VM stop actions
zcli-vsphere vapp order-set zpod-vapp-01 --vm zpod-vcsa --group 2 --wait-for-tools
```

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

---

## Command reference

`govc`'s noun-then-verb naming, so if you know govc you can guess the command.

| Group | Commands |
| --- | --- |
| `env` | `add` · `list` · `info` · `test` · `use` · `edit` · `rm` |
| `template` | `add` · `list` · `info` · `inspect` · `set` · `edit` · `refresh` · `cache` · `status` · `sync` · `force-sync` · `rm` |
| `vm` | `list` · `info` · `deploy` · `clone` · `on` · `off` · `shutdown` · `restart` · `reset` · `suspend` · `move` · `rm` |
| `vm net` | `list` · `set` · `connect` · `disconnect` · `add` |
| `vm disk` | `list` · `grow` · `add` |
| `vm` (other) | `hw set` · `iso mount|eject` · `props list|set` · `guest info` · `console` · `keys` · `screenshot` · `export` · `tag add|rm|list` · `tasks` · `events` |
| `snap` | `create` · `tree` · `revert` · `rm` · `rm-all` |
| `vapp` | `list` · `info` · `on` · `shutdown` · `off` · `suspend` · `restart` · `create` · `add` · `remove` · `order` · `order-set` · `props list|set` · `ip` · `clone` · `export` · `rm` |
| `host` | `list` · `info` · `vms` · `maint enter|exit` |
| `cluster` | `list` · `info` · `pools` |
| `net` | `list` · `info` · `vms` |
| `ds` | `list` · `info` · `ls` · `vms` |
| `tag` | `list` · `vms` |
| `find` | fuzzy search across everything — the CLI counterpart of `Ctrl+K` |
| `config` | `path` · `show` · `export` · `import` · `rekey` · `macro add|list|rm` |
| `doctor` | Everything a bug report needs, in one paste-able block |
| `updates` | Newer builds for the vCenter and its hosts, on their own release lines |
| `tui` | launch the TUI explicitly |

Full flags, output samples and TUI screens: **[docs/index.html](docs/index.html)**.

### Global options

| Option | Effect |
| --- | --- |
| `-e, --env NAME` | Which registered vCenter to talk to |
| `--json` | Machine-readable output on every list/info command |
| `-v` / `-vv` | DEBUG / full protocol payloads |
| `-q, --quiet` | Errors only |
| `-y, --yes` | Skip confirmations (required for destructive ops in scripts) |
| `--non-interactive` | Never prompt — fail instead of asking. Implies `-y`. For cron and CI, where a prompt is a hang |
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

  config    /Users/you/.config/zcli-vsphere/config.enc
  key       /Users/you/.config/zcli-vsphere/key
  cache     /Users/you/Library/Caches/zcli-vsphere/ova
  index     /Users/you/.config/zcli-vsphere/index
  log       /Users/you/Library/Application Support/zcli-vsphere/zcli-vsphere.log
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

It records at **DEBUG whatever the console flags say** — `-v`/`-vv` raise the *console* level and `-q` silences the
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
zcli-vsphere -e "cloud, timetest" updates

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
because call sites forget — so `-vv` output and the log file are both safe to paste into an issue.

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

Three tiers. The default run needs nothing and touches no network.

```sh
uv run pytest                                  # unit only — fast, hermetic
uv run pytest -m "unit or vcsim"               # + govmomi simulator
uv run pytest -m "live and not mutating"       # + your vCenter, reads only
uv run pytest -m live --live-mutating          # + create / change / delete
```

For the simulator: `docker run -d -p 8989:8989 vmware/vcsim`, or
`go run github.com/vmware/govmomi/vcsim`.

### Live tests are opt-in twice and cannot touch anything they did not create

1. **Double opt-in.** `ZCLI_VSPHERE_TEST_ENV` must name a registered environment, *and* that name must also appear
   in `tests/live-allow.toml`. A merely-registered environment is never a test target, and no flag skips this.
2. **Everything is prefixed.** Each run mints an id; every object it creates is named `zcli-vsphere-test-<runid>-*`. A
   fixture asserts the prefix immediately before any destroy, delete or power-off — a test that reaches for an
   object it did not create fails instead of proceeding.
3. **Teardown always runs.** A session finalizer plus an `atexit` hook sweep everything matching the run prefix, so
   Ctrl+C or a crashed test still cleans up. `--live-keep` leaves them and prints the cleanup command.
4. **Mutating tests are separately gated** behind `--live-mutating`.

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
[testing section of the docs](docs/index.html#testing) — every command group has a row, and no feature is done
until it has a test in at least the `vcsim` tier.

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
└── docs/index.html       # the specification / documentation site
```

`pyproject.toml` is authoritative for dependencies; the PEP 723 block in `zcli-vsphere.py` duplicates it out of
necessity, and `tests/test_packaging.py` fails if the two ever diverge.

### Releasing

```sh
uv build
uv publish
```

No `setup.py`, no twine.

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

Full rationale: **[docs/index.html#open](docs/index.html#open)**.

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

---

## License

MIT. See [LICENSE](LICENSE).
