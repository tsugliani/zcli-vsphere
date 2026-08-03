# zcli-vsphere

A CLI **and** a TUI for everyday vSphere operations, over one codebase. Built for an operator who already knows
vSphere and would rather not click through four screens and a spinner to change a portgroup.

Nothing in the TUI that you cannot script. Every action the TUI offers has a command behind it, and a test fails the
build if one appears without — so anything you learn to do interactively can go into a runbook unchanged.

The reverse is not a rule. The CLI goes deeper in places, and deliberately: some operations want a form, a confirm and
a page to report on, and some are a flag on a command you already run in a loop. Where a verb is worth having on both,
it is on both.

> **Status: pre-implementation.** The full UX is specified and signed off; the code is not written yet.
> Read the spec first — it is the contract this implementation is being built against:
> **[docs/index.html](docs/index.html)** (open locally, or serve `docs/` with GitHub Pages).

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

Requires Python ≥ 3.11 — and `uv` will fetch a suitable interpreter itself if you do not have one.

### Which one should you use?

| You are… | Use |
| --- | --- |
| trying it out | `uvx zcli-vsphere` |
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

Run `zcli-vsphere` with **no arguments** and you get the TUI on your default environment. Any subcommand runs
headless and exits. That is the whole mode selection.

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
zcli-vsphere vapp vm list zpod-vapp-01       # members, grouped by start order
zcli-vsphere vapp on zpod-vapp-01            # ordered power-on, reported group by group
zcli-vsphere vapp shutdown zpod-vapp-01      # reverse order, honours per-VM stop actions
zcli-vsphere vapp order set zpod-vapp-01 --vm zpod-vcsa --group 2 --wait-for-tools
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
| `vapp` | `list` · `info` · `vm list` · `on` · `shutdown` · `off` · `suspend` · `restart` · `create` · `add` · `remove` · `order [set]` · `props list|set` · `ip` · `clone` · `export` · `move` · `rm` |
| `host` | `list` · `info` · `vms` · `maint enter|exit` |
| `cluster` | `list` · `info` · `pools` |
| `net` | `list` · `info` · `vms` |
| `ds` | `list` · `info` · `ls` · `vms` |
| `tag` | `list` · `vms` |
| `find` | fuzzy search across everything — the CLI counterpart of `Ctrl+K` |
| `config` | `path` · `show` · `export` · `import` · `rekey` · `macro add|list|rm` |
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

`--log-file PATH` writes an *additional* copy of one run to a path you choose; the always-on log keeps its own.

Passwords, session tokens and NFC lease tickets are redacted in **every** log sink — at the sink, not the call site,
because call sites forget — so `-vv` output and the log file are both safe to paste into an issue.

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

## License

MIT.
