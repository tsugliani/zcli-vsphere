# Work in progress — the road to 0.2.3

Kept as the work happens rather than written up afterwards, like `wip-0.2.0.md` before it.
Everything here is on `main`; the changelog entry for each is under `[Unreleased]`.

0.2.3 was not planned as a release. It is a QA pass: the operator used the tool for two
days and reported what did not work, and this is that list, in the order it arrived.

## 1 · The incident — a vCenter shut down by its own client · **done**

`vm shutdown vcsa -y` against the environment `vcsa` serves. Tools is running on an
appliance, so the "no Tools" refusal did not apply, `ShutdownGuest()` went out, and the
session died mid-call. The vCenter stayed off for three days, and I reported it to its
owner twice as an unexplained outage while the cause was a log line I had written.

Fixed in two places: the power operations refuse when the target is the appliance serving
the session (matched on the endpoint pyVmomi's stub is talking to, against the guest
hostname and every address Tools reports), and the website capture tool refuses
state-changing verbs outright rather than judging each one. The `shutdown-refused`
screenshot — a picture of that outage, captioned as a feature — is deleted.

Build book entry 226.

## 2 · `--json` returns data, not pictures of it · **done**

Seven reports in a row: `"evc": "—"`, `"hosts": "3"`, `"cpu": "56 GHz"`, sections carrying
bar glyphs and box-drawing topology diagrams.

- Every list column on every type declares a machine value.
- Every type with sections — VM, host, cluster, network, pool, vApp, datastore — builds its
  `--json` payload from the sources the printed rows read, never from the rows.
- Two tests walk the descriptors and every payload and reject a string that carries a
  drawing or is a number in quotes.

Build book entry 227.

## 3 · Everything that should span environments, does · **done**

`alarm list`, `tag list`, `template list`, `events`, `tasks`, `env test` and
`doctor --connect` all accepted `--all-envs` and `-e "a, b"` and answered about one
vCenter. Tags and alarms list each environment's own with the environment named; the
template catalog is local, so it gained a synced column per environment instead.

## 4 · Listings stop truncating, and say what they are · **done**

- A column that needs more than it declared takes it from the terminal's spare width, and
  gives it back when the terminal is small.
- Type markers — the explorer's icons, or three coloured letters — wherever the command
  line names a type, and `--no-icons` for a terminal whose font has none.
- `index list` and `index refresh --all-envs`, with a tree per environment in inventory
  order and three lines saying what the index is for.

## 5 · Paths and environments · **done**

- A VM inside a vApp had a path of `/its-own-name`: vCenter reports no `parent` for a vApp
  member and puts the vApp in `parentVApp`. Build book entry 228.
- A not-found path now names the environment it searched, and points at the one that holds
  it, from the local index. Build book entry 229.
- A run that picks the default environment says which, once, before the first answer.

## 6 · The TUI · **done**

- Ctrl+K searches every vCenter open in the tree, not just the active one.
- The explorer stops dropping into the spinner to refresh: the spinner is for having
  nothing to show, not for being busy. Build book entry 231.
- Settings keys straightened out — Tab walks sections, arrows adjust, Enter offers the
  values worth having.
- The console pane's `y` and `v` do what the footer says, and fall back to the clipboard
  over ssh.

## 7 · Two hangs, both mine · **done**

A hidden spinner kept its 12 fps timer, so the app was never idle and `pilot.pause()`
waited forever; and a settings test walked tabs with a `while` on a key that no longer
walks tabs. Both took the whole suite down rather than failing. Build book entry 230.

## 8 · Snapshots, read-only · **done**

Asked for back: snapshots were implemented once and removed with the operations they came
with, and what went with them was the *reading* — which is the part asked for most and
answered worst by the client.

`vm snapshot list` sweeps an environment in one batched read and sorts by size; `tree`
draws the chain, because a branch is a shape and a date-sorted list hides it; `info` is one
snapshot in full. All three take a VM, a path, or nothing, and all of them take
`--all-envs` and `-e "cloud, vcf910400"`. No create, no revert, no delete — a test walks
the command tree and fails if one appears.

Two faults found while writing it, both old ones: the multi-environment run printed the
single-environment "which vCenter" header above a listing of four, and a snapshot name of
exactly the column width ran into `← current` — the third time in this codebase a column
has padded to the same width it truncates at.

## 9 · The console link, and the updates listing · **done**

Two reports on the same afternoon.

The HTML5 console link never worked. The first fix filled in the `thumbprint=` it was
built with — empty — from the certificate the vCenter presents, verified against the
twenty bytes the clone ticket carries after `--tp-`, and the two agreed byte for byte. It
still answered *Input is required*, from a browser already holding a vSphere session.
`webconsole.html` wants state a link cannot carry. So the link is gone, and what stands in
its place is the page an operator would have navigated to by hand:
`/ui/app/vm;nav=h/urn:vmomi:VirtualMachine:<moref>:<instance uuid>/summary`. A link that
does not work is worse than one that is not offered.

`updates` was five columns in one grey. Each end of the comparison is now one value —
`8.0 Update 3c(24414501)` — with the build number in the blue every build number in this
tool is written in, including the TUI's release pane. How far behind is a gradient from
amber to a red darker than "failed", right-aligned; one behind is said out loud; and an
up-to-date row says `✓ Up to date` where the others carry the arrow.

## 10 · The website, brought up to date · **done**

A full pass over `docs/website`, which had drifted in the way a hand-written example
always does: it showed `updates` in its old five-column form, an `index list` that no
longer looks like that, and — worst — a `--json` payload carrying `"capacity":
"1006.9 GB"`, which is the exact fault the QA pass had just spent a day removing from the
tool. Writing it down sent me looking, and `find --fields … --json` was indeed still
building its payload from the printed text.

Every CLI capture retaken (forty-two of them) from a config holding only the lab
environments, so nothing published names a provider. New captures for the snapshot
readings, the index tree and `--no-icons`; new pages for the local index; snapshots,
console links, icons, JSON, cross-environment reading and the lifecycle pages rewritten
against what the commands print today.

## 11 · Cut 0.2.3 — **waiting on the QA pass**

`zcli_vsphere/__init__.py`, the `[Unreleased]` heading, and a `Release` in
`tools/site_data.py` with two to five highlights, each naming a TUI snapshot and a CLI
capture. Not yet done: the operator is still testing.
