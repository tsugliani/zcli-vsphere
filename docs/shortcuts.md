# Keyboard shortcuts — current state, and a proposal

Status: **proposal, nothing implemented.** Written for review; add comments inline or in
[Decisions](#decisions) at the end.

The keymap grew a binding at a time, one screen at a time, and it shows. Counting every key
bound anywhere in the TUI, **22 keys carry more than one meaning**; sixteen of those are
genuine conflicts rather than the same idea spelled two ways. Three destructive VM actions
sit on unshifted letters that mean something harmless on the screen next door. This is the
plan to make it a system.

The tables below are generated from the code, not from memory — an earlier draft of this
document said "fourteen" and was wrong, which is its own argument for the single keymap
table proposed in §5.

---

## 1. Constraints we do not get to choose

**Textual's own widgets claim keys first.** A screen containing a text field cannot use
these, because the focused `Input` wins before the screen ever sees them:

| Reserved by `Input` | For |
|---|---|
| `Ctrl+A` / `Ctrl+E` | start / end of line |
| `Ctrl+K` / `Ctrl+U` | delete to end / start |
| `Ctrl+D` / `Ctrl+W` | delete char / word |
| `Ctrl+X` `Ctrl+C` `Ctrl+V` | cut / copy / paste |
| `←` `→` `Home` `End` | cursor movement |

This is not theoretical — `Ctrl+E` was the obvious key for "expand" in the Ctrl+K pane and
silently did nothing, because the search field ate it. Same reason `q` and `←` cannot mean
"back" on any pane with a filter box.

`DataTable` and `Tree` similarly claim `↑↓←→`, `Space`, `Enter`, `PageUp/Down`, `Home/End`.

**Keys the user has fixed** and which this proposal does not touch:

`a` add · `e` edit · `d` delete · `q` / `Esc` / `←` back · `→` next · `Ctrl+T` templates ·
`Ctrl+E` environments

---

## 2. What is wrong today

### 2.1 Collisions

| Key | Means here… | …and here | Why it matters |
|---|---|---|---|
| `e` | edit (envs, templates) | **reset a VM** | destructive, under the "edit" key |
| `d` | delete a catalog entry | **destroy a VM** | one is a config line, one is a running machine |
| `o` | open in browser (console) | **power off a VM** | |
| `r` | refresh (every screen) | **restart guest** | |
| `s` | set default · start service | shutdown guest · host services | four meanings |
| `p` | power on | pause tasks · set property | |
| `a` | add | toggle acknowledged (alarms) | collides with a key the user fixed |
| `x` | stop service | exit maintenance | |
| `u` | unsync template | suspend vApp | |
| `t` | test environment | restart service | |
| `v` | open related object | copy vmrc URL | |
| `S` | sync template | storage lens | |
| `D` / `d` | deploy / delete | — | case-sensitive pair, one slip apart |
| `y` | **yes** on a confirm | yank path (detail, list, explorer) · copy web URL (console) | a habit built on one is a wrong press on the other |
| `←` | back (detail) | narrower (settings) | |
| `Space` | select a row | toggle a setting | same idea, different enough to notice |
| `Tab` | cycle lens (explorer) | focus next (everywhere else) | |

### 2.1.1 Not conflicts, for the record

`Esc` (leave / close / cancel / no), `q` (back everywhere), `r` (refresh — except on a VM,
where it restarts the guest), `Enter` (open / connect / confirm). These are the same idea
under different method names, and they should stay as they are.

### 2.2 The shape of the problem

Three destructive VM actions — `d` destroy, `o` power off, `e` reset — are single unshifted
letters that mean something harmless on the screen next door. Nothing about the current
scheme distinguishes "this refreshes a table" from "this destroys a virtual machine".

### 2.3 Everything that exists now

App-level, work anywhere:

```
Ctrl+K search   Ctrl+E envs   Ctrl+T templates   Ctrl+L log
?  help         F10 settings  q back             1-6, 8, 9 views
```

Per screen (ours only — framework defaults omitted):

| Screen | Keys |
|---|---|
| Explorer | `Tab` cycle lens · `H` `V` `S` `N` lenses · `y` `Y` yank |
| List views | `/` filter · `Space` select · `Enter` open · `r` refresh · `Esc` clear · `y` `Y` |
| Detail | `Esc` `q` `←` back · `r` refresh · `v` related · `y` `Y` · `Ctrl+Y` copy |
| Environments | `a` `e` `d` · `t` test · `s` default · `Enter` connect · `Esc` `q` |
| Templates | `a` `e` `d` · `u` unsync · `p` property · `S` sync · `F` force · `D` deploy · `R` refresh url · `A` select all · `Space` select · `r` refresh |
| Services | `s` start · `x` stop · `t` restart · `e` enable · `d` disable · `r` refresh |
| Alarms | `a` acknowledged · `r` refresh |
| Confirms | `y` yes · `n` / `Esc` no · `Enter` yes |
| Tasks | `p` pause · `r` refresh |
| Console | `y` web url · `v` vmrc · `o` open · `Ctrl+Y` copy |
| Settings | `Space` toggle · `←→` adjust · `↑↓` move |
| Ctrl+K palette | `↑↓` move · `Ctrl+O` expand group · `Enter` open |
| Pickers / forms | `Enter` choose · `Ctrl+S` submit · `Esc` cancel |

Object actions, reached today by pressing the letter directly on a detail page:

| Type | Actions |
|---|---|
| VM | `p` on · `s` shutdown · `r` restart · `o` off · `e` reset · `k` send keys · `c` screenshot · `l` console · `g` grow disk · `d` destroy |
| Template | `D` deploy · `d` delete |
| Host | `m` enter maintenance · `x` exit · `s` services |
| vApp | `p` on · `s` shutdown · `o` off · `u` suspend |

---

## 3. Proposal

### 3.1 One action key

**`x` opens an actions pane** for whatever object is focused. Everything that *does
something to a vSphere object* lives there: power on/off/shutdown/restart/reset, send keys,
screenshot, console links, grow disk, destroy, maintenance mode, sync, force-sync, deploy,
unsync, service start/stop/enable/disable.

The pane is the one we already have — filter as you type, arrows, `Enter`, mouse — so it
costs nothing new to learn. Inside it, each action keeps a stable letter, so `x` `p` becomes
muscle memory the same way `d d` does in vim.

**No destructive action keeps a direct binding.** That is the point: you cannot reset a VM
by reaching for "edit".

Why `x`: free once service-stop and exit-maintenance move into the pane, mnemonic for
*execute*, one key from the home row. Alternatives are `.` and `Ctrl+Space` — see
[open questions](#4-open-questions).

### 3.2 Universal keys, identical on every screen

```
↑ ↓   move                    Enter  open / confirm
→     into / expand           Space  select / toggle
←     back / collapse         /      filter this view
x     actions for this object g      go to a related object
r     refresh                 y      yank path      Y  yank moref
?     help                    Ctrl+Y copy menu
Esc q back                    Ctrl+K search anything
```

`g` for *go to related* frees `v`, which currently means two things.

### 3.3 CRUD, exactly as fixed

`a` add · `e` edit · `d` delete — on the screens that manage a catalog: environments and
templates. Nowhere else, and never on a vSphere object.

### 3.4 Screen-local keys that survive

Only where they cannot collide once the above lands:

| Screen | Keeps | Why |
|---|---|---|
| Explorer | `Tab`, `H` `V` `S` `N` | lens switching is explorer-only and mnemonic |
| Environments | `t` test, `s` set default | catalog-level, not object actions |
| Templates | `Space` select, `Ctrl+A` select all | selection, not an operation |
| Tasks | `p` pause | a view toggle, no `a`/`e`/`d` on that screen |
| Console | `o` open in browser | the pane exists to do exactly that |
| Settings | `Space`, `←→`, `↑↓` | a form, not an object |

### 3.5 What each screen looks like after

| Screen | Before | After |
|---|---|---|
| VM detail | 10 direct letters, 3 destructive | `x` → pane · `g` related · `r` `y` `Y` `Ctrl+Y` |
| Host detail | `m` `x` `s` | `x` → pane (maintenance, services) |
| Templates | 11 keys | `a` `e` `d` `Space` `Ctrl+A` · `x` → pane (sync, force, deploy, unsync, property, refresh url) |
| Services | 6 keys | `x` → pane (start, stop, restart, enable, disable) |
| Alarms | `a` acknowledged | `A`, or a filter — [Q2](#4-open-questions) |
| Everything else | unchanged | unchanged |

---

## 4. Open questions

1. **Which key opens the actions pane?** `x` (proposed) · `.` · `Ctrl+Space`.
2. **Alarms `a` (show/hide acknowledged)** collides with `a` add. Move to `A`, or fold it
   into `/` as a filter term?
3. **Do common power actions keep a direct binding?** Proposal says no — `x` then one letter
   is two keystrokes and removes the whole class of mis-hits. If VMs get powered on all day,
   the cheapest concession is `Space` also opening the actions pane on a focused object, so
   it is reachable without moving your hand.
4. **`g` for related objects** — or keep `v`, or use `→` on a detail page?
4b. **`y` means both "yes" and "yank"**. Confirms are modal so it works today, but it is the
   kind of thing that bites when a confirm appears where you did not expect one. Leave, or
   move yank to `c` (copy) and keep `y` for yes only?
5. **Digits `1`–`9` for views** — keep as is? They are unusual but fast, and nothing else
   wants those keys.

---

## 5. If this is agreed, what it takes

One commit, roughly:

- The keymap becomes **one table** — a data structure like `objects.py`, listing key, scope,
  action and description — rather than `BINDINGS` scattered across sixteen classes.
- Screen `BINDINGS` are generated from that table, so a key cannot be claimed twice without
  the table showing it.
- The actions pane reuses the existing picker; `actions.py` already has the per-type action
  lists it needs.
- Every pane footer is generated from the table, so the footer cannot drift from the binding
  (it has, twice).
- The `?` help overlay is generated from the same table.
- A test asserts no key is bound to two different actions within one scope, which is the
  check that would have caught all sixteen conflicts above — and would have caught them at
  the moment each was introduced, rather than a hundred and thirty issues later.
- All 32 UI snapshots re-taken.

---

## Decisions

*Space for review comments — answers to §4, changes to §3, anything else.*

| # | Question | Decision |
|---|---|---|
| 1 | Action pane key | |
| 2 | Alarms acknowledged | |
| 3 | Direct power binds | |
| 4 | Related objects key | |
| 4b | `y` = yes and yank | |
| 5 | Digit view switching | |

---

## User recommendations to take into account

*Fill this in — it takes precedence over everything above. Anything written here is the
decision; §3 is only a starting point, and I will not implement until you say the file is
ready to read.*

<!-- Notes, corrections, extra actions worth binding, keys you want reserved, screens that
     should behave differently, anything the analysis got wrong. -->



