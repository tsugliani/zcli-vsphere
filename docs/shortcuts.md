# Keyboard shortcuts — current state

Status: **implemented.** This describes what the application does today, checked against the
code. The previous version of this file was the proposal; it has been replaced by the
result. Add comments in [Review](#review) at the end for the next round.

Before the overhaul, 22 keys carried more than one meaning and sixteen of those were genuine
conflicts — `e` was *edit* and also *reset a VM*, `d` was *delete a catalog entry* and also
*destroy a VM*. Every operation now goes through one pane, and a test fails the build if any
key acquires a second meaning.

---

## 1. The model

**Four kinds of key, and nothing else.**

| Kind | Examples | Rule |
|---|---|---|
| Navigation | `↑↓` `→` `←` `Enter` `Space` `Tab` `Ctrl+F` | identical on every screen |
| Global | `Ctrl+K` `Ctrl+E` `Ctrl+T` `?` `F10` `F12` | work from anywhere |
| Catalog CRUD | `a` `e` `d` | only where a screen manages a catalog |
| Operations | `x` | one key, opens a pane listing everything |

**Nothing that changes a vSphere object has its own key.** Power on, reset, destroy,
maintenance mode, sync, deploy, service start — all of them live inside the `x` pane. Two
keystrokes instead of one, and none of them reachable by reflex.

---

## 2. Everywhere

| Key | Does |
|---|---|
| `↑` `↓` | move |
| `→` `←` | into / expand · back / collapse — and next / previous section in a pane that has them (Settings, the migration wizard) |
| `Enter` | open, run, confirm — commit the highlighted thing |
| `Space` | expand a tree node · select a template in the catalog |
| `Tab` `Shift+Tab` | next / previous view |
| `Ctrl+F` | filter this view — `/` is kept as an alias |
| `x` | actions for the focused object |
| `g` | go to a related object |
| `v` | events — what vCenter recorded about this object |
| `h` | ssh to this host, or to a running VM's address |
| `r` | refresh |
| `Ctrl+Y` | copy — paths, morefs, UUIDs, addresses, MACs, release notes. The only copy key |
| `u` | *in the actions pane, vCenter and hosts:* every published release, with notes · `o` opens · `^Y` copies |
| `V` | *in the actions pane:* vMotion — the hosts of this vCenter, the VM's own cluster first |
| `i` | *in the actions pane:* Object Inspector — the VMODL tree. `→` expand · `⏎` focus here · `←` collapse/out · `M` methods |
| `J` | *inside the copy pane:* the whole object as JSON, the shape `zcli-vsphere --json` prints |
| `Ctrl+K` | search everything |
| `Ctrl+E` / `Ctrl+T` | environments / templates |
| `F12` | log viewer |
| `?` | help |
| `F10` | settings |
| `Esc` / `q` | back — clears the filter first if there is one |
| `>` `<` | the same step as `→` `←`, for a terminal that claims the arrows |

The digits switch views and are numbered off the view bar itself, so the two cannot
disagree — `1` Explorer, `2` Networks, `3` Storage, `4` Alarms, `5` Tasks,
`6` Advanced Search. The bar across
the top of every screen names each view and lights the current one, and `Tab` walks it.

The flat lists of VMs, hosts and vApps were removed: the explorer reaches all three
through whichever of its four hierarchies matches the question, and a flat list was a
second, worse way to look at the same rows. Networks and Storage stayed because their
columns carry what a tree cannot — usage bars, VLANs, uplinks, port counts.

---

## 3. The actions pane — `x`

Opens on whatever object is focused, as a list you filter rather than a key you recall.
Availability is shown, not hidden: an action needing the VM powered off says so.

| Object | Actions inside the pane |
|---|---|
| VM | power on · shutdown guest · restart guest · power off · reset · send keys · screenshot · console links · grow disk · destroy |
| Template (on a vCenter) | deploy from this · delete template |
| Host | enter maintenance · exit maintenance · services |
| vApp | power on · shutdown · power off · suspend |
| Template catalog | sync · force sync · deploy · unsync · set property · refresh from URL |
| Host service | start · stop · restart · start with host · do not start with host |

Inside the pane each action keeps a letter, so `x` `p` powers on and `x` `d` destroys — the
accelerator survives, the reflex does not. `Enter` runs the highlighted one, a double click
runs it, `Esc` closes.

From a list or the explorer, `x` opens the object *and* its actions: running an operation
needs somewhere to report progress, and that is the object's own page.

---

## 4. Per screen

Everything each screen adds on top of §2.

| Screen | Keys |
|---|---|
| Explorer | `H` `V` `S` `N` lens · `x` actions · `Ctrl+Y` identifiers |
| List views | `Ctrl+F` filter · `Enter` open · `x` actions · `Ctrl+Y` identifiers |
| Detail | `x` actions · `v` events · `h` ssh · `g` related · `r` refresh · `Ctrl+Y` identifiers · `Esc`/`q`/`←` back |
| Environments | `a` add · `e` edit · `d` delete · `t` test · `s` set default · `Enter` connect |
| Templates | `a` add · `e` edit · `d` delete · `x` actions · `Space` select · `Ctrl+A` all |
| Host services | `x` actions · `r` refresh |
| Alarms | `A` show/hide acknowledged · `r` refresh |
| Tasks | `r` refresh — the pane is live, and pausing it was removed |
| Console links | `o` open in browser · `Ctrl+Y` identifiers |
| Settings | `Space` toggle · `+` `-` adjust · `↑↓` move |
| Ctrl+K palette | `↑↓` move · `Ctrl+O` expand a group · `Enter` open · `@` search the other environments |
| Advanced Search | type to filter · `F9` type · fields · sort · `Enter` open · click a heading to sort |
| Pickers | `↑↓` move · `Enter` choose · type to filter |
| Forms | `Ctrl+S` submit · `Esc` cancel · `Tab` next field · `Enter` open a list |
| Confirms | `y` yes · `n` / `Esc` no |

---

## 5. Constraints that shaped this

**Textual's widgets claim keys before a screen sees them.** A pane with a text field cannot
use `Ctrl+A` `Ctrl+E` `Ctrl+K` `Ctrl+U` `Ctrl+D` `Ctrl+W` `Ctrl+X` `Ctrl+C` `Ctrl+V`, nor the
arrows. That is why the palette expands groups with `Ctrl+O` rather than the obvious
`Ctrl+E`, and why `q` cannot mean back on a pane with a filter box.

It is also why Advanced Search has *one* control key rather than three. Its filter is
always on, so every letter is a search term; `Ctrl+T` (types), `Ctrl+S` (sort) and
`Ctrl+C` (columns) are all taken — by the template manager, by form submit, and by
Textual's own copy. `F9` opens a pane holding all three instead, which also gives the
rule between them somewhere to live: fields belong to a type, so that row states what it
needs until a type filter is applied.

**A character key is not a keystroke.** `/` was the filter key, and it does not exist as a
keystroke on every keyboard: on AZERTY it is Shift over the colon key, and a terminal
speaking the kitty keyboard protocol reports the physical key and the modifier rather than
the resulting character — so a binding on `slash` is never matched, silently, for the
operator whose layout is not the author's. `Ctrl+F` is the same physical keystroke
everywhere. `/` is kept as an alias where it does arrive. Not `Ctrl+S`, which is submit in
every form; and the flow-control worry about `Ctrl+S` does not apply, because Textual
clears `IXON` and `IXOFF` when it takes the terminal.

**`Tab` had to be claimed by every view screen individually.** Textual's `Screen` binds it to
focus-next and a screen binding beats an app one, so without that the view bar moved once
and stopped.

**`action_back` is Textual's own.** A screen method that shadows a framework method makes one
key do two things; the list view's escape handler is `action_leave` for that reason.

---

## 6. What enforces it

- `test_no_key_means_two_different_things` — every binding in the package, grouped by key.
  Screens may reuse a key for the same idea (`r` refresh, `Esc` back) and may not reuse one
  for different ideas. This is the check that would have caught all sixteen conflicts at the
  moment each was introduced.
- `test_no_operation_can_be_run_by_a_single_letter` — object actions stay behind `x`.
- `test_footers_do_not_advertise_keys_that_do_nothing` — a footer cannot promise a key that
  nothing binds. It has now caught this four times.
- `test_footers_do_not_advertise_keys_that_do_nothing` — every reachable screen, every key
  in its footer, resolved against the app's bindings, the screen's, and the widgets actually
  on it. It passed for a long time while wrong: it visited two screens and treated every
  object-action letter as bound everywhere, which is how the explorer advertised `g` that
  nothing bound.
- `test_the_identifier_line_offers_no_keys_of_its_own` — a key hint hardcoded into a widget's
  render is one no footer test will ever see. That line offered `y` and `Y` on every screen
  in the app long after `Ctrl+Y` replaced them.
- Every pane footer and the help overlay are written from the same key names as the
  bindings.

---

## Review

*Comments for the next round.*

| Topic | Note |
|---|---|
| | |
