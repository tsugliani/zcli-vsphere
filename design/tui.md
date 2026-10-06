# TUI elements

The named parts of the terminal UI, what each is for, and what breaks when one is built
differently. Read [`design/README.md`](README.md) first — it carries the palette, the glyph set,
the key rules and the guards that apply to both surfaces. The CLI's parts are in
[`design/cli.md`](cli.md).

**Use these names.** "The box at the top" and "the right-hand thing" cost a round trip
every time; `zcli_header` and `zcli_actions` do not.

Each element lists **Today** — the widget and id it is in the code right now. The names
below are the vocabulary; the code converges on them as each part is next touched, and
nothing is renamed for its own sake.

---

## The frame

```
┌─ zcli_app ─────────────────────────────────────────────────────────────────┐
│  zcli-vsphere   env cloud · vcsa.cloud.zpod.io · ● connected               │ zcli_header
├────────────────────────────────────────────────────────────────────────────┤
│   Explorer   Networks   Storage   Alarms   Tasks   Advanced Search         │ zcli_viewbar
├─ zcli_content ─────────────────────────────────────────────────────────────┤
│                                                                            │
│    « zcli_list, or zcli_page + zcli_actions, or a zcli_modal over either »  │
│                                                                            │
├────────────────────────────────────────────────────────────────────────────┤
│  vm-1042 · /DC/vm/prod/web-01                                              │ zcli_idline
│  enter open   x actions   ^F filter   tab next view   ? help               │ zcli_footer
└────────────────────────────────────────────────────────────────────────────┘
                                                    ┌──────────────────────┐
                                                    │ ▌ alarm cleared      │ zcli_toast
                                                    └──────────────────────┘
```

---

## `zcli_app`

**Structure** — The root screen. Owns the palette (`get_css_variables` turns `theme.py`
into `$zc-*`), the stylesheet, and the bindings that work anywhere.

**Displayed** — Always. Everything else is inside it.

**Constraints** — It never draws content of its own. A screen that needs something on every
other screen adds it to the frame, not to itself.

**Impact** — The palette reaches the stylesheet from here. A colour that does not come
through `get_css_variables` cannot switch theme, which is how a dark badge lands on a light
page.

**Today** — `ZcliApp` in `tui/app.py`.

## `zcli_header`

**Structure** — One line: product name, environment, vCenter host, connection state as a
glyph and a word.

**Displayed** — Every screen, top. Never scrolls.

**Constraints** — Identity only. It is not a status line and not a place to report what
just happened — that is `zcli_result` and `zcli_toast`. Fixed height 1.

**Impact** — It is the only thing saying *which vCenter you are about to change*. Anything
added here pushes that off the line.

**Today** — `HeaderBar`, `#header`.

## `zcli_viewbar`

**Structure** — The lenses, in order, with the current one marked. The digits that select
them are derived from the bar, never written twice.

**Displayed** — On screens you can switch view from. Absent on detail pages and panes.

**Constraints** — The order is the keyboard order: view *n* is the *n*th entry. A test
reads the bar rather than a list, so inserting a lens renumbers the keys correctly and
nothing has to be updated by hand.

**Impact** — Reordering it silently remaps every digit a user has in muscle memory.

**Today** — `ViewBar`, `#viewbar`.

## `zcli_content`

**Structure** — The region between `zcli_viewbar` and `zcli_idline`. Holds one of: a
`zcli_list`; a `zcli_page` beside a `zcli_actions`; or either with a `zcli_modal` over it.

**Displayed** — Always, and it is the only part that scrolls.

**Constraints** — Takes the slack. Everything around it is fixed height, so a terminal
resize changes this and nothing else. Nothing inside sets its own background — the pane
does.

**Impact** — A fixed height here is how a pane ends up four cells past the bottom of an
80×24 terminal.

**Today** — `Vertical`/`Horizontal`, `#body`.

## `zcli_idline`

**Structure** — One line: the moref and the inventory path of whatever the cursor is on.

**Displayed** — On list screens, above `zcli_footer`. Empty rather than absent when nothing
is selected, so the footer does not move.

**Constraints** — Never wraps; the path elides from the left, because the leaf is the part
you are reading.

**Impact** — It is the answer to "which of the four VMs called `web-01`". Losing it means
copying morefs out of `--json`.

**Today** — `IdLine`, `#idline`.

## `zcli_footer`

**Structure** — Every key the current screen binds, as `key what` pairs, built by
`pane_hints()` / `KeyHints`.

**Displayed** — Every screen, bottom, one line.

**Constraints** — It lists what the screen *actually* binds — a footer promising a key that
does nothing is worse than no footer. It says what the key will **do now**, not what the
action is called: `c disconnect` over a connected NIC, never `c toggle`.

**Impact** — This is the only discoverability the TUI has. A pane whose footer is out of
date has features nobody finds.

**Today** — `KeyHints`, `#hints`.

## `zcli_toast`

**Structure** — A badge, bottom right, with a coloured left edge by severity: green
information, amber warning, red error.

**Displayed** — Something finished and there is nothing to answer. Dismisses itself.

**Constraints** — Never for anything needing a decision — that is a `zcli_modal`. Colours
come from `$zc-*`, not from Textual's `$success`/`$warning`/`$error`, or it stays dark on a
light terminal.

**Impact** — The one element the framework styles by default and the app must override.

**Today** — `Toast`, styled in `style.tcss`.

---

## The three bodies

`zcli_content` holds one of these.

### A list screen

```
├─ zcli_content ─────────────────────────────────────────────────────────────┤
│ ┌─ Explorer · Hosts & Clusters ──────────────────────────┐                 │ zcli_panel
│ │  NAME              PWR    GUEST            CPU     MEM │ ← zcli_columns  │  └ zcli_panel_title
│ │  web-01            ● on   Debian 12          2   4 GB  │                 │
│ │  web-02            ○ off  Debian 12          2   4 GB  │ zcli_list       │
│ └────────────────────────────────────────────────────────┘                 │
│   15 virtual machines                                                      │ zcli_summary
```

### A detail screen

```
├─ zcli_content ─────────────────────────────────────────────────────────────┤
│ ┌─ web-01 · Virtual Machine ────────────┐┌─ Actions · x ──────┐            │
│ │                                       ││                    │            │
│ │  IDENTITY               ← zcli_section││  n  modify NIC     │ zcli_actions│
│ │    guest    Debian 12   ← zcli_row    ││  g  grow disk      │            │
│ │    tools    running                   ││  d  destroy        │            │
│ │                                       ││                    │            │
│ │  UTILISATION                          ││                    │            │
│ │    cpu      ███████░░░ 68%            ││                    │            │
│ │             ↑ zcli_bar                ││                    │            │
│ │    store    NFS-02 [dvpg] ← zcli_chip ││                    │            │
│ └───────────────────────────────────────┘└────────────────────┘            │
│                       ↑ zcli_page                                          │
│  deploying web-03 …                                                        │ zcli_result
```

Most sections are the object's own recorded properties. A few are **live-only and shared
with the CLI**: the cluster page's DRS, HIGH AVAILABILITY and VSAN sections are drawn from
the same `pageview` functions `cluster info` reads, so the two surfaces cannot disagree, and
each appears only when the live data behind it answers. VSAN carries the vSAN health rollup,
capacity, resync and disk count — a glance, with the detail behind it in the `vsan` command
group — and is absent on a cluster not running vSAN.

### A modal over either

```
    ┌─ Add an NFS datastore ─────────────────────────────┐  zcli_modal
    │  1 protocol › 2 share › 3 hosts › 4 adapters       │  └ zcli_panel_title
    ├────────────────────────────────────────────────────┤     zcli_wizard step bar
    │                                                    │
    │   Name                                             │
    │    NFS-03                                          │  zcli_field
    │   Server                                           │
    │    zcore.zcli-qa.zpod.io                           │
    │                                                    │
    │  ▸[x] Bind to a VMkernel adapter                   │  zcli_toggle, focused
    │   [ ] Mount NFS as read-only                       │  zcli_toggle
    │                                                    │  zcli_panel_body
    ├────────────────────────────────────────────────────┤
    │   →← step   ↑↓ field   space toggle   esc close    │  zcli_panel_hints
    └────────────────────────────────────────────────────┘

Five rows on that step, not three fields and two other things: `↑↓` walk all five, and
space answers the one the cursor is on.
```

And the same pane once a task is running — the bottom two lines are what gets confused:

```
    ┌─ Storage vMotion · web-01 ─────────────────────────┐
    │   NFS-02        12 TB free   20% → 25%             │  zcli_panel_body
    │   NFS-06         2 TB free   94% → 99%             │
    │                                                    │
    │   ███████████████░░░░░  68%                        │  zcli_result   ← blank line above
    │   moving web-01 to NFS-02 …                        │                   and below
    │                                                    │
    ├────────────────────────────────────────────────────┤
    │   moving…                                          │  zcli_panel_hints, busy
    └────────────────────────────────────────────────────┘
```

A modal's body may also be a list you *walk* — the guest file browser descends on `⏎` and
comes back up on `←` — and it is still this shape, with a path in its title; see
`zcli_files`. The login it asks for first is `zcli_login`, the command pane beside it, a
field over a body of text, is `zcli_run`, and the process list is `zcli_processes`: four
panes, one skeleton.

---

## Content elements

### `zcli_panel`

**Structure** — The generic bordered region. Border, background and the title's placement
come from the class, not from the pane using it. Three parts:
`zcli_panel_title` · `zcli_panel_body` · `zcli_panel_hints`.

**Displayed** — Wherever content needs a frame: the list, the page, the actions column,
every modal.

**Constraints** — **Never set border, background or padding on an individual panel.** If a
panel needs to differ, it differs in width or height. One border colour, one background,
one radius, everywhere.

**Impact** — Panels are what the app looks like. Two panels with different borders is the
single most visible inconsistency available.

**Today** — `.pane` / `.pane-modal` in `style.tcss`.

### `zcli_panel_title`

**Structure** — The panel's border title: what it is, and — when the panel has keys of its
own — the key that opens it, as `Actions · x`.

**Displayed** — Every panel. Left-aligned, inside the top border.

**Constraints** — Built by `pane_title()` so the leading space and the ink are the same
everywhere. A type icon goes before the name and is the same icon that type has in the
tree.

**It spans the pane**, always — including when the pane is `width: auto`. The background is
the bar, so a bar sized to its own text is a coloured strip that stops mid-pane. Never give
it a width; `.pane-title` already has one, and a percentage inside an auto-width parent
resolves correctly against the width the parent takes from its other children.

**Impact** — A panel titled with a name but not its key is a panel promising keys that
appear to do nothing.

**Today** — `border_title`, or `PaneBar` with `classes="pane-title"`.

### `zcli_panel_body`

**Structure** — The scrolling region between title and hints.

**Displayed** — Every panel.

**Constraints** — `can_focus=False`. A `VerticalScroll` binds space, the arrows and the page
keys, and a focused widget is asked before the screen — so a focusable body silently eats
the pane's own keys. This has been fixed twice.

**A body that is one `Static` drawing several columns manages its own widths.** Nothing
lays those columns out for it, so the block does: each column measured over the rows it is
about to draw, against the room the pane has (`self._room()`, read off the body's size with
a guess before the first layout), budgeted so a row never exceeds the pane — a wrapped row
breaks the line-to-row map the cursor and the mouse read — and a value longer than its
column ending in `…` through `theme.elide`, never cut as if it ended there. A constant is
not a measurement: 34, 40, 25 and 51 each cut a portgroup name, an environment or a path
silently in a pane that had the room. A `DataTable` needs none of this and scrolls instead.

**Impact** — Keys that do nothing, with no error and nothing in the log.

> **The log viewer** — `F12` — is a pane like any other, built from the same three parts,
> over the same records the CLI's `zcli_log` prints: one sink, drained into a list, with
> `+` / `-` moving the threshold and `^Y` copying the file's path. It is a *list of records*,
> which is why nothing may log a table as one record with newlines in it — see
> `zcli_log` in [`design/cli.md`](cli.md).

**Today** — `VerticalScroll` with `classes="pane-body"`.

### `zcli_panel_hints`

**Structure** — The panel's own footer, same shape as `zcli_footer`. **While the pane is
busy it stops listing keys and says what is happening** — `moving…`, `reconfiguring…` —
because none of those keys do anything until the task returns.

**Displayed** — Modal panels only. A panel inside a screen uses the screen's footer.

**Constraints** — Includes the way out (`q/esc close`, or `esc back` in a two-stage pane).
The busy sentence is built by the same `pane_hints()` with an empty key, so it sits on the
same line in the same ink rather than becoming a second kind of footer.

**One spelling for one key, everywhere.** `q/esc` where both close and nothing on the pane
takes typed letters; `esc` alone where only escape does — a form, the inner stage of a
two-stage pane, or any stage with a field focused, since `q` there is a letter typed, not a
key pressed (the palette, the pickers, `zcli_run`, the wizards' field steps); `n/esc` on a
confirmation; `⏎`
in a pane's footer and `enter` in a screen's, as the wireframes draw them; `→←` for the
arrows that step, `↑↓` for the arrows that move; `^Y`, `^F`, `^A` for the control keys;
`r refresh`, never `^R`. The footer said `esc/q`, `q/esc`, `esc/q/←` and `n / esc` for one
gesture across four panes, and `tests/test_footers.py` holds the spelling now.

**Busy means closed to keys.** A pane that says `migrating…` refuses `esc` and every
operation key until the task returns, and the flag it set comes back down when the task
ends — on success *and* on failure — so the pane is usable again. The xvMotion wizard set
its flag, never cleared it, and offered its phase keys through the copy: after one
migration Enter only ever said *already running*.

**It spans the pane**, on the same terms as `zcli_panel_title` and for the same reason. The
two are a matched pair at the top and bottom of every pane: when they stop at different
columns — 34 and 32 in a pane 60 wide, which is what `zcli_actions_modal` did — the pane
reads as three pieces that were built separately.
`test_every_skeleton_bar_fills_the_width_of_its_pane` measures both against the pane, not
against themselves; the first version of it measured each bar against its own width, and
that is how this shipped.

This is the one element that changes what it *is* rather than what it says, and it is worth
knowing when reading a bug report: a pane showing `moving…` at the bottom is still its
`zcli_panel_hints`, not a `zcli_result` and not the `zcli_idline`. The progress bar above it
is the `zcli_result`.

**Impact** — A modal with no stated exit is a modal people kill the terminal to leave. A
footer still offering keys during a task is a footer offering keys that do nothing.

**Today** — `PaneBar` with `classes="pane-hints"`, from `pane_hints()`.

### `zcli_list`

**Structure** — Uppercase muted column headers, then one row per object. Columns are
measured from the data; the first three are the same three on every listing of that type.

**Displayed** — Every list screen, filling `zcli_content`. A `zcli_summary` sits under it.

**Constraints** — Column widths are **never constants**. The **name column** is sized to the
longest value **plus the deepest indent** a grouped row adds (two cells per level), and
**uncapped** — a `DataTable` scrolls sideways where a fixed terminal would truncate, so a
name is never cut when a row is nested, which is the bug a `FIT_MAX` cap or an indent-blind
width reintroduces. State is a glyph *and* a colour. Sorting and filtering happen in the
tool, not by drawing everything and hiding rows.

**A list may hold several types, and then it is grouped.** Storage lists datastore clusters
with the shares in them — one level. Networks lists distributed switches with their
portgroups, and, because a standard switch is one host's own, each host with its standard
vSwitches and the portgroups on those — up to three levels, so a per-host portgroup sits
under the host it is on and not flat with a host count that reads as though it were on every
host at once. A parent is an ordinary row, drawn through the same columns — one header row —
with the type marker in the gutter saying which it is, and its children sit **under** it by
indentation in the name column: two cells per level, the way the explorer nests a child
under its parent. No `├─` / `│` guides — stems drawn between the containers, which are a
list and not a tree, read as a second tree laid on top (only `ls --tree`, a genuine tree of
any depth, draws them). The companion types are declared in `widgets.COMPANIONS`, what makes
a row a child in `widgets.GROUPED_BY`, and the networks nesting in `ListScreen._network_rows`;
a view that grouped only in the *order* of its rows is a grouping nobody can see.

**Impact** — A fixed width truncates exactly the strings people paste into tickets — LUN
device names, portgroup names.

**Today** — `DataTable`, `#rows`, `ListScreen._all_rows`.

### `zcli_summary`

**Structure** — One line under the list: the count, pluralised, indented past the rows.

**Displayed** — Under every list.

**Constraints** — Says what was counted, not just a number. Reflects the filter, not the
inventory.

**Impact** — A count that ignores the active filter reads as a bug in the filter.

**Today** — `Static`, `#summary`.

### `zcli_page`

**Structure** — An object's detail, as `zcli_section`s of `zcli_row`s. Painted in two
passes: everything needing no round trip immediately, the rest behind a spinner.

**Displayed** — On opening an object. Shares `zcli_content` with `zcli_actions`.

**Constraints** — **Sections come from `pageview.py`**, which is also what the CLI's `info`
prints. Writing a section here alone is how the two surfaces came to disagree, and a test
compares them. The two-pass paint is not optional: building a page reads from the vCenter,
and doing that before the first paint is what made the app look frozen.

**Impact** — A page section written only here is a section the CLI cannot answer with, and
a test failure naming both.

**Today** — `VerticalScroll.pane`, `#infopane`, holding `#info`.

### `zcli_section`

**Structure** — An uppercase heading in `$zc-cyan`, a blank line above it, then its rows.

**Displayed** — In `zcli_page` and in the CLI's `info` — the same function draws both.

**Constraints** — Uppercase, never bold-and-title-case. A section with no rows is omitted
entirely rather than drawn empty.

**Impact** — Shared with the CLI. Changing the shape here changes both surfaces, which is
the point.

**Today** — built in `pageview.py`, rendered by `detail._sections()`.

### `zcli_row`

**Structure** — A muted label in a measured column, then the value in `$zc-ink` or a state
colour. A blank label means a continuation line and is not indented into the label column.

**Displayed** — Inside every `zcli_section`.

**Constraints** — The label column is measured **per section**, not per page and never as a
constant. A value may arrive as pre-coloured `Text`; a plain string takes the row style.

A row that expands into a **device list** — the disks under a VM on a datastore page, the
disks under a datastore's VMs — draws every device the same way on every page: label, size,
datastore, path, in that order, with the datastore column **measured across all the devices
shown** (a vSAN name is 26 cells and a fixed 18 ran the store straight into the path). A
device that lives on *another* datastore than the one being viewed is dimmed to `$zc-muted`
— quiet but still legible — and **never** to a structure colour like the hairline `LINE`,
which is a black smear as text and made an NFS datastore's disks unreadable while the vSAN
one beside it was fine. The list is disks **and** ISO-backed CD/DVDs: a share holding only
somebody's ISO is on the page *because* of that ISO, so a disk list that hides it hides the
answer. Same columns, same colours, same dimming rule, whatever the datastore's type.

Where a device row carries a **name that has no natural bound** — a storage-policy name, a
datastore name — it is shown in full whenever the row has the cells, and gives way only
under real pressure, the path first (elided from the left, never below a floor). A fixed cap
that truncated a policy name on a terminal wide enough to hold it is the same bug as a
fixed-width label column, and forbidden for the same reason.

**Impact** — One fixed width truncated LUN device names for a release.

**Today** — `(label, value, style)` tuples from `pageview.py`; the expanded device lines from
`detail._device_line` (shared by `_disk_line` and `_cdrom_line`).

### `zcli_actions`

**Structure** — The list of `key  label  note` lines: everything that can be done to the
object in hand. The list is the element; it appears in two places and is the same list in
both.

**Displayed** — Two placements, one list:

- **Beside `zcli_page`**, as a column on a detail screen. Narrow, and narrower still on a
  small terminal. It *lists* — nothing is arrowed through and nothing runs from it.
- **Inside `zcli_actions_modal`**, on `x`. That is where a row is chosen and run, and on a
  list screen it is the only placement there is.

Naming the list rather than the box is deliberate: `zcli_actions` is what an operator reads
either way, and the modal is a `zcli_modal` like any other.

**Constraints** — **Every operation goes through here.** Nothing irreversible is on a bare
letter anywhere else — a guard fails the build. An entry either acts, or opens a
`zcli_modal` that acts.

- **Anything that changes the guest's power state confirms**, including the gentle ones. A
  guest shutdown is polite to the operating system and abrupt to whoever is using what it
  serves, and this is a list you arrow through — the row under the cursor is one Enter from
  running. Each confirmation says what *that* call does, not a generic warning.
- **Every row is one ink.** What cannot be undone is *not* marked here — the warning is on
  `zcli_confirm`, which is where the decision is made. A red row in a list you are arrowing
  through colours a choice nobody has made yet.
- **An action that cannot run is greyed out, and the grey is usually the whole message.**
  `needs off` beside a greyed row restates what the grey already said, in the column that
  is otherwise carrying what an action *does* — and a list where half the notes explain
  absence reads as a list of problems rather than a list of operations. **Silent whenever
  the reason is on the page behind the pane**, which every power state is: the header, the
  identity section and the tree all show it.
- **A reason the page does not show is named, and only while it is the one blocking.**
  Nothing on a VM's page says whether VMware Tools is answering, so a greyed
  `shutdown guest` with nothing beside it reads as a bug rather than as an unavailable
  operation. That row says `requires VMware Tools`, in the greyed ink — one unavailable
  row, not a warning. When the VM is *off*, the same row says nothing again: it is blocked
  by the state, and naming the second reason for a row blocked by the first is the list of
  problems all over again.
- **A prerequisite is enforced, not merely mentioned.** `needs Tools` used to be a standing
  note on every VM, including the ones where Tools was running, and the row was still
  offered as runnable — so Enter reached a call that refuses. A precondition either greys
  the row or is not written down.
- The note beside a label otherwise says **what running it means** (`portgroup per
  adapter`), and the confirmation only where there is none: the confirmation is shown in
  full one keystroke later, so repeating it here costs the note its place.

**Impact** — This is the whole safety model for mutations in the TUI.

**Today** — the column is `VerticalScroll.pane`, `#actionpane`, holding `#actionlist`; the
modal's copy is `#actions-list` inside `ActionScreen`. Both are painted from the entries in
`tui/actions.py`, which is why they cannot disagree.

### `zcli_result`

**Structure** — What the current work is doing, and what it did. **Two placements, one
element:**

- **Under `zcli_content`** on a detail screen — one line, panel background, green.
- **Inside a `zcli_modal`, above its `zcli_panel_hints`** — auto height, because it grows a
  `zcli_bar` and a sentence while a migration runs.

**Displayed** — Empty rather than absent, so nothing moves when it fills. In a modal it is
empty until something is happening, so the pane is a list until it is a migration.

**Constraints** — For work that belongs to the pane. A `zcli_toast` is for something that
is over; this is for something in progress and its outcome.

**Margin on both edges** in the modal placement. A margin above alone only moves the
crowding down: the bar stops touching the list and starts touching `zcli_panel_hints`. All
three migration panes share one rule for exactly this reason — it was written for vMotion,
copied to cross-vCenter vMotion, and not copied to storage vMotion, which shipped with its
progress bar flush against the footer.

**Impact** — Without it, a long reconfigure looks like nothing happened. Styled per-pane, it
looks like three panes from three programs.

**Today** — `Static`, `#result` on a screen; `#vmotion-result, #svmotion-result,
#xvm-result` in a modal, under one selector.

### `zcli_wait`

```
    ┌─ zbox-35 · guest processes ────────────────────────────────────────┐
    │ filter — name, owner or command                                    │
    │                                                                    │
    │   ⠋ reading processes in zbox-35 …                                 │  zcli_wait
    │                                                                    │
    ├────────────────────────────────────────────────────────────────────┤
    │   reading…                                                         │  zcli_panel_hints, busy
    └────────────────────────────────────────────────────────────────────┘
```

**Structure** — The app's spinner frame and a sentence naming what is being read, in the
muted ink, drawn inside the body of the pane that is waiting; the pane's own footer says
the one busy word. The frame turns because the pane repaints on the spinner's cadence
while it waits, and stops when the answer lands.

**Displayed** — Whenever a pane asks vCenter, a guest or a feed for what it shows and the
answer is not instant: on open, on refresh, on the next page. The process and file
browsers, the NIC pane, the inspector, the events pane, the release feed, and the two
migration panes' pre-flight (`⠋ checking…` on each candidate).

**Constraints** —

- **A spinner is scoped to the pane that is waiting.** Never the screen, never another
  pane, never the app. Textual's `loading` reactive exists on every widget, and setting it
  on a *screen* draws the framework's indicator over the whole terminal — which one pane
  did, for a day. No screen of ours sets `self.loading`; a pane names its own state
  (`reading`, `checking`, `busy`) and draws `widgets.waiting`. A `DataTable` may be told
  it is loading: that indicator is the table's own, inside the table.
- **It says what is being read**, not only that something is: `reading processes in
  zbox-35`, `reading /var/log`, `fetching from virten.net`, `checking`. A bare glyph is a
  spinner with no subject.
- **What is already in hand stays.** A refresh keeps the rows on screen and says
  `reading…` in the footer; a next page draws the wait under the history it adds to. Only
  a first read has the body to itself.
- **Nothing is read as absent while it is being read.** The NIC pane said *this VM has
  no network adapters* for the second it took vCenter to answer; an empty state is drawn
  only after the answer.
- **The same Spinner as the command line's `render.working`**, so both surfaces show the
  same animation for the same idea.

**Impact** — A pane that shows nothing for three seconds is read as broken, and the
operator presses the key again — which on a destructive pane is the worst thing a silence
can cause.

**Today** — `widgets.waiting`, `widgets.wait_begin`, `widgets.wait_end`,
`widgets.spinner_frame`, `SPIN_INTERVAL`.

### `zcli_shield`

**Structure** — The TUI half of the protected-object identity — the same shield, colour and
bordered notice the CLI draws (`zcli_shield` in [`cli.md`](cli.md)), rendered in Textual's own
widgets rather than a literal Rich `Panel`. Three places, one identity:

- **Marker.** A protected row leads its flags with the `PROTECTED` chip, drawn **inverted**
  (ground on the `SHIELD` colour) so it outweighs the tinted `SNAPSHOT` / `CDROM` flags beside
  it, and sits **first** among them because it changes what every other verb on the page will do.
  It carries its source — `PROTECTED · vCenter`, `PROTECTED · NSX`, `PROTECTED · Added: <date>`.
- **Greyed verbs.** Every guarded verb in `zcli_actions` is greyed with `protected` beside it,
  exactly as a power state greys a verb today — now for every object type, not only VMs.
- **Refusal.** The guard is the library check both surfaces call, so the TUI gets no shortcut
  past it: you meet the greyed verb *before* the wall, not at it.

**Displayed** — On the list marker while scanning, on the detail page and its right-hand
sidebar (so it is visible on selection, not only after opening the page), and in the actions
pane. Everything reads from `ops.protection_of`, so it costs no vCenter call and the CLI and
TUI cannot disagree about what is protected.

**Constraints** —

- **A glyph, a colour and a word** — never colour alone — the `SHIELD` redundancy rule of
  [`README.md`](README.md). Strip icons and the chip still reads `PROTECTED`.
- **`SHIELD` is its own reserved hue**, the saturated purple defined once in `theme.py`, never
  the categorical `VIOLET` and never a literal hex.
- **Protecting and destroying are not neighbours.** If a toggle to add/remove the current object
  lands in the `x` pane, its key is **not** adjacent to a destructive one — a rule of
  [**The keys**](#the-keys), below — it reads `protect` off the list and `unprotect` on it, and
  unprotecting a *recognised* object is not offered at all.

**Impact** — Protection is invisible until it refuses unless the page says so up front; this is
the page saying so, from data the listing already collected. The model behind it — the two
sources, the `IMPACTING` registry, per-vCenter identity — is [`AGENTS.md`](../AGENTS.md) §8b.

**Today** — the chip in `pageview.py` and `tui/app.py` (`_detail`), the greyed verbs in
`zcli_actions`, all from `ops.protection_of`; `theme.SHIELD` / `theme.SHIELD_GLYPH`.

---

## Modals and input

### `zcli_modal`

**Structure** — A `zcli_panel` over the screen: title, body, hints. Two-stage panes step
back with `escape` before closing.

**Displayed** — Anything needing a decision, a form, or a list to pick from.

**Constraints** — Binds `escape,q`. Built from the panel parts — **do not invent a fourth
pane shape.** Every modal needs a snapshot; `tests/panes.py` discovers them and a pane with
no picture fails the build.

**A chooser marks where the object already is with `←`, and nothing else.** At the end of
the row, in amber, the arrow pointing back at the row — no icon, no name, no sentence after
it, so the mark is the same on every chooser whatever is being moved. Never `the VM is here`
in the last column: the row is already three or four columns of facts, and a sentence after
the last of them reads as one more fact about the candidate rather than as a mark on it.
The storage vMotion pane said exactly that after the free-space column, the NIC pane drew a
green dot before the name, and the host vMotion pane drew the arrow with the VM's icon —
three panes, one fact, three marks.

**A menu greys what it cannot run; a chooser omits what cannot be chosen.** The two look
like the same rule and are not, and each has been changed to match the other at least once.
`zcli_actions` is a menu: the rows are an object's operations, the set is the same every
time it opens, and an operator learns where `d` sits — a list that changes shape with the
power state is a list nobody can learn, so an unavailable row is greyed and stays put. The
svMotion pane is a chooser over inventory: its rows are datastores, there is no shape to
learn, and it is read by looking for something to pick. A datastore the VM's host has not
mounted is not a candidate, so it is not in it. Ask which of the two a new pane is before
deciding how it treats what it cannot offer.

**Impact** — The pane shapes are the app's grammar. A one-off shape reads as a different
program.

**Today** — `ModalScreen` subclasses with `Vertical.pane-modal`.

### `zcli_actions_modal`

`zcli_actions` in a `zcli_modal`. **It has no shape of its own, and naming it is how that
stays true** — the name exists so a bug report can say which of the two action lists it
means, not so the pane can grow rules of its own.

```
    ┌─ web-01 · actions ─────────────────────────────────┐  zcli_panel_title
    │                                                    │
    │   ▸ p  power on                                    │  zcli_actions, in the
    │     s  shutdown guest         needs Tools          │  zcli_panel_body
    │     g  grow disk              asks first           │
    │     n  modify NIC connection  portgroup per adapter│
    │     d  destroy                confirms             │
    │                                                    │
    │   ⏎ run   ↑↓ move   q/esc close                    │  zcli_panel_hints
    └────────────────────────────────────────────────────┘
```

**Structure** — The three skeleton parts and nothing else: a `zcli_panel_title` of
`object · actions`, a `zcli_panel_body` holding `zcli_actions`, a `zcli_panel_hints` of
`⏎ run   ↑↓ move   q/esc close`.

**Displayed** — On `x`, wherever an object is under the cursor: a list screen, a detail
page — where the `zcli_actions` column beside `zcli_page` lists the same entries — the
host's service list, and the template catalogue.

**Constraints** —

- **It is a generic panel and stays one.** Border, background, padding and the title's
  placement come from `zcli_panel`; this pane declares none of them. A pane that needs to
  differ differs in **width or height only** — which is the one thing this pane does.
- **Auto width, from the list.** The pane is as wide as its longest `key  label  note`
  line, between `min-width: 44` and `max-width: 70%`: ten short labels stretched across a
  200-column terminal read as a screen rather than as a menu.
- **The bars still span the pane.** Auto width applies to the *body*, never to
  `zcli_panel_title` or `zcli_panel_hints`. Giving those `width: auto` sizes each to its
  own text, and a title bar ending at column 34 above a footer ending at column 32, in a
  pane 60 wide, is the single most visible way to make a pane look unfinished. Reported
  three times.
- **Keys are the modal keymap, unchanged.** `enter` runs, `↑↓` moves, `escape,q` closes.
  Nothing runs on a bare letter here: the letter shown beside a row is what that row *is
  bound to inside this pane*, and it is reached by arrowing to the row or by pressing it
  with the pane open — never from the screen behind it.
- Everything `zcli_actions` says about availability, ink and confirmation applies here,
  because it is the same list.

**Impact** — This is the pane an operator is looking at when they decide to change
something, so it is the one that has to look deliberate. It is also the shortest possible
example of the skeleton: if a new pane needs a shape, compare it with this one first.

**Today** — `ActionScreen` in `tui/detail.py`; `#actions` (`Vertical.pane-modal`),
`#actions-title`, `#actions-body`, `#actions-list`, `#actions-hint`. Opened from
`detail.py`, `panes.py`, `services.py` and `templates.py`.

### `zcli_wizard`

**Structure** — A `zcli_modal` with a step bar under the title: `1 protocol › 2 share ›
3 hosts`, current step marked.

**Displayed** — Anything taking more than one decision.

**Constraints** — `→`/`←` move between steps; the last step is a recap of every decision
while it is still cheap to notice a typo. Steps are numbered from the bar, not hard-coded.

- **A step is a list of rows, whatever the rows are made of.** `↑↓` walk them and space
  answers the one under the cursor — and on a step built from real widgets that means
  moving *focus*, because that is what space acts on. The NFS wizard's fields step had
  three text fields and two checkboxes and treated them as two different kinds of thing:
  the arrows moved a cursor it did not draw, tab moved focus, and the only way to reach a
  checkbox was the key nobody tries second.
- **A repaint never moves focus.** It is placed on *arriving* at a step. That step
  re-focused its first field on every paint, so the arrows appeared to do nothing and
  space typed a space into the name — a pane that looks broken while every widget in it
  works.
- **Each step's `zcli_panel_hints` says what that step's keys do**, since they differ:
  `↑↓ field` where rows are fields, `tab which tab` where the step has two tabs.

**Impact** — The recap step is where a wrong folder gets caught instead of mounted.

**Today** — `AddDatastoreWizard` in `tui/mount.py`.

### `zcli_confirm`

The yes/no dialog. Every operation that changes something passes through one.

```
    ┌─ ⚠  destroy · zbox-01 ─────────────────────────────┐  zcli_panel_title, .destructive
    ├────────────────────────────────────────────────────┤
    │   destroys the VM, its disks and all its snapshots │  the consequence, red
    │                                                    │  zcli_panel_body
    ├────────────────────────────────────────────────────┤
    │   y yes   n / esc no                               │  zcli_panel_hints
    └────────────────────────────────────────────────────┘
```

**Structure** — A `zcli_modal` with the action and the object in the title, the
*consequence* in the body, and `y` / `n` in the hints. Facts that are really key/value
pairs — a size, a folder, a datastore — go in an aligned column above the consequence, not
into a run-on sentence joined by middots.

**Displayed** — Before any action carrying a `confirm`. That is **every power action**
including the gentle ones, everything destructive, and anything whose blast radius is
larger than the object you are looking at.

**Constraints** —

- **It states the consequence, it does not just ask.** "Are you sure?" is a question with
  one useful answer and no information in it. What goes here is what *that* call does —
  `pulls the cord — the guest is not asked to shut down`, not `power off the VM?`.
- **It says what happens, not what is lost.** `the Virtual Machine and related files will be
  DELETED`, not `disks and snapshots are lost`. The second is a summary of the aftermath;
  the first is the operation, and the operation is what somebody is deciding about.
- **The same words as the CLI's `zcli_prompt`.** Both surfaces call the same operation and
  must describe it identically — two descriptions of one destroy are two levels of alarm
  for one thing, and the TUI's action had its own wording for a release.
- **`y` / `enter` yes, `n` / `escape` no.** The same two keys everywhere.
- **Every confirmation looks the same except the destructive one**, which is what makes
  that one different rather than merely loud: red title bar, `⚠` beside the action's name,
  and the consequence in red instead of amber.
- The warning lives **here**, not in `zcli_actions`. A red row in a list you are arrowing
  through colours a choice nobody has made yet; this is the screen where the decision is
  actually made and where there is room to say what will be lost.
- Destructive is a **flag on the action**, never inferred from its label.

**Impact** — This is the last thing between a keystroke and an estate. A confirmation that
looks like every other confirmation is one people learn to press `y` at.

**The sentence lives in the library, once.** `ops.CONSEQUENCE` for the VM verbs and
maintenance, `vapps.CONSEQUENCE`, `mounts.REMOVE_CONSEQUENCE`, `importer`'s three for a
template, `config.FORGET_ENV_CONSEQUENCE`, `xvmotion.consequence()` — and both the action
table and the command line's prompt read it. Written at the point of use, the two surfaces
drifted apart on eight verbs in a release; `tests/test_parity.py` maps every confirming
action and prompt to its sentence.

**Today** — `ConfirmActionScreen` in `tui/detail.py` for object actions, `ConfirmScreen` in
`tui/envs.py` for the environment manager; `#confirm`, `#confirm-title`,
`#confirm-title.destructive`.

### `zcli_field`

**Structure** — A one-line input with a muted label above or beside it. No border, no
margin, `$zc-raised` background, `$zc-selected` when focused.

**Displayed** — In forms and wizards.

**Constraints** —

- Styled on the **bare `Input` type**, not per form. It was declared five times and the
  sixth form came up in Textual's theme: bordered, three lines tall, in a palette this app
  does not use.
- **A value that is a paragraph wraps; it does not scroll sideways.** The keystroke
  sequence behind `k` is a line you paste — `root @enter "pw" @enter` and whatever follows
  — and in a one-line box it scrolled so that neither its start nor its end was on screen.
  That prompt is several lines tall, a `TextArea` dressed exactly as `Input` is on its bare
  type, and Enter still confirms: the sequence is one line to the guest however it wraps
  here. The height is the prompt's to ask for (`Action.prompt_lines`); the field is the same
  element either way.

**Impact** — The most visible default-theme leak available, and the one that has actually
shipped.

**Today** — `Input` and `TextArea`, base rules in `style.tcss`; `detail.PromptScreen`
chooses by `lines`, `detail.SequenceBox` is the tall one.

### `zcli_filter`

**Structure** — A `zcli_field` at the top of a list you type to narrow. Placeholder says
what it filters.

```
    ┌─ Choose a portgroup ───────────────────────────────┐
    │  filter portgroups                                 │  zcli_filter
    │                                                    │
    │   ▸ dvpg-vlan42                                    │
    │     dvpg-vlan43                                    │
    ├────────────────────────────────────────────────────┤
    │   ⏎ choose   ↑↓ move   q/esc cancel                │
    └────────────────────────────────────────────────────┘
```

**Displayed** — Palette, search, child picker, events pane, the NIC pane's portgroup list,
`zcli_processes` (focused on open: hundreds of rows is a list you type at), `zcli_palette`
(the field *is* the pane) and the guest file browser (hidden until `^F`, because that pane
spends letters). Focused the moment the list it filters appears.

**Constraints** — One line, no chrome, one shared rule for all five. The cursor lands on the
first match after typing, so `⏎` takes the row you meant. A focused filter consumes
printable keys, which is *why* a pane can still bind bare letters.

**Impact** — Five copies of one rule is how the sixth was forgotten.

**Today** — `Input`, `#palette-input, #picker-input, #events-filter, #searchbox,
#nics-filter, #gps-filter, #gfiles-filter`.

### `zcli_toggle`

**Structure** — A one-line checkbox: a cursor cell, `[x]` or `[ ]`, then the label. Amber
mark, because amber is "on" everywhere here.

**Displayed** — In forms and wizards, for a boolean.

**Constraints** —

- **The mark is `[x]` / `[ ]`, from `theme.CHECK`, and it is the box every list in the app
  draws** — the NFS wizard's host step, the template gutter, a multi-pick. Written once, in
  the theme, so the next one cannot be spelled differently.
- **`✓` never goes in a box.** The tick is this app's word for *something happened and it
  went well*: task rows, health lines, acknowledged alarms. A checkbox is a decision nobody
  has acted on yet, and a mark that means both is a mark that means neither.
- **Textual's `Checkbox` is not used, at all.** It draws `▐X▌` in both states and separates
  them by the X's colour, which shipped an environment with TLS verification *off* looking
  ticked. The answer the first time was to style it to match, and that left the NFS wizard
  drawing `[x]` on one step and `▐X▌` on the next — reported as "this weird Textual
  layout", correctly. A guard fails the build if it is imported.
- **The focused one carries the cursor**, the same `▸` every list uses. Space acts on what
  has focus; a text field on the same step shows a text cursor and a toggle showed nothing,
  so a form of boolean rows read as a form where space did nothing.
- **Space toggles; enter does not** — enter belongs to the form it sits in.

**Impact** — Two checkbox styles in one wizard, which is how this one was found.

**Today** — `Toggle` in `tui/widgets.py`, and the same box from `checkbox()`, `search.py`,
`templates.py` and `mount.py`.

### `zcli_radio`

```
    ┌─ Add an NFS datastore ─────────────────────────────┐
    │  1 protocol › 2 share › 3 hosts › 4 adapters       │
    ├────────────────────────────────────────────────────┤
    │   Which protocol does this share speak?            │
    │  ▸ (o) NFS 3                                       │  zcli_radio
    │    ( ) NFS 4.1     not implemented                 │
    ├────────────────────────────────────────────────────┤
    │   →← step   ↑↓ row   space select   esc close      │
    └────────────────────────────────────────────────────┘
```

**Structure** — One of several: the `▸` cursor, `(o)` or `( )`, then the label — one row
per option. Drawn into the pane's body, not a widget.

**Displayed** — On a step that takes exactly one answer: the NFS wizard's protocol step,
and its "the same adapter on every host" picker.

**Constraints** — **Round is one-of-many, square is a boolean**, and those are the only two
shapes. That is how a reader knows, without trying it, whether picking a second row clears
the first. `↑↓` move the cursor and space chooses the row under it; the chosen row keeps its
`(o)` after the cursor moves on, because the cursor is where you are and the mark is what
you picked.

**Impact** — A round box that behaves like a checkbox is a pane that has to be tested to be
understood.

**Today** — drawn in `mount.py` (`_paint`, `_picker`); there is no widget.

### `zcli_palette`

```
    ┌─ search ───────────────────────────────────────────────────────────┐  zcli_panel_title
    │ zbox                                                               │  zcli_filter
    │   VIRTUAL MACHINES   74   ▸ 71 hidden   [^O expand]                │
    │   ▸  zbox-35   zcli-qa  ● on  Debian GNU/Linux 12   10.60.108.35   │  zcli_panel_body
    │      zbox-04   zcli-qa  ● on  Debian GNU/Linux 12   10.60.108.51   │
    │   DATASTORES   13   ▸ 10 hidden                                    │
    │      NFS-01    NFS    2.9 TB   ███████░░░░░░░░  48%                │
    │ vm-44           /mgmt-domain-dc01/vm/zcli-templates/zbox-35        │  zcli_idline
    ├────────────────────────────────────────────────────────────────────┤
    │   3 in 2 groups   ↑↓ move   ⏎ open   esc close                     │  zcli_panel_hints
    └────────────────────────────────────────────────────────────────────┘
```

**Structure** — `^K` anywhere: a `zcli_filter` over every type's rows at once, grouped in
`PALETTE_ORDER` with a count and the rows hidden past the cap, each row the type marker,
the name, the environment when more than one is open, and the type's preview columns —
`palette_preview`, or the three after the name. The idline below the list is the cursor's
row, the footer is `pane_hints`.

**Displayed** — `^K` on any screen.

**Constraints** —

- **Results are in ink, and every cell in its column's colour.** The names, the power
  words, the bars, the versions wear exactly what the list views give them through
  `column.style(row)`. Every row but the cursor's was muted and every preview cell with
  it, so a list of hits read as a list of disabled entries and a datastore at 94% looked
  like one at 4%.
- **A type with a bar previews it.** The default of "the three after the name" gave hosts
  their bars by accident and left datastores with TYPE, CAPACITY and FREE; a type whose
  list has a usage bar names a `palette_preview` that carries it.
- **Widths are measured within a budget, and bars take their share.** One `Static` draws
  several columns (§`zcli_panel_body`): the name takes its longest value up to a third of
  the pane, the preview columns share what is left, a path keeps its end, and every bar
  takes its share of the pane under the bar setting — never the eleven cells it was.

**Impact** — It is the fastest way to anything, and it is drawn more often than any list.

**Today** — `PaletteScreen` in `tui/app.py`; `#palette`, `#palette-results`,
`#palette-preview`; `objects.ObjectType.preview_columns`.

### `zcli_files`

```
    ┌─ zbox-35 · /var/log ───────────────────────────────────────────────────┐
    │      KIND  NAME        SIZE     MODIFIED     OWNER  MODE               │  zcli_columns
    │  ▸   up    ..                                                          │
    │      dir   apt                  09-30 06:25  root   rwxr-xr-x          │  directories first
    │      dir   journal              09-28 11:02  root   rwxr-sr-x          │
    │      file  auth.log    48 KB    10-02 09:41  root   rw-r-----          │  then files
    │      file  syslog      2.1 MB   10-02 09:44  root   rw-r-----          │
    │      link  localtime   33 B     09-28 11:00  root   rwxrwxrwx          │
    │                                                                        │
    │   ███████████░░░░░░░░░░░░░░░░░░░░░░░░  27%                             │  zcli_result
    │   downloading syslog → ~/Downloads/syslog …                            │
    ├────────────────────────────────────────────────────────────────────────┤
    │   ⏎ enter   ← up   u upload   m mkdir   D delete   ^Y copy   ^F filter   r refresh   q/esc close │
    └────────────────────────────────────────────────────────────────────────┘
```

**Structure** — A `zcli_modal` whose body is a list you *walk*: the title carries the object
and the directory, the body lists what is in it, the hints change with the row under the
cursor — `⏎ enter` over a directory, `⏎ download` over a file. **It is not a fourth body.**
Title, body, hints, from `zcli_panel`; what is new is a path in the title and two more
meanings for the arrows. `zcli_result` grows the transfer bar, margin on both edges, by the
rule the migration panes keep.

**Displayed** — The guest file browser, from `f` on a VM's actions pane. The datastore file
commands have no pane yet; when they get one it is this shape.

**Constraints** —

- **Forward goes into the thing under the cursor**: `⏎`/`→` into a directory, and for a
  file, into getting it — the download prompt. One gesture here as everywhere.
- **Up is one directory, never out of the pane.** `←`/`⌫` climb; at the root they do
  nothing, because coming out of the top node is leaving, and leaving is `esc`. This is the
  inspector's reading of `←` — out of the tree node — declared the same gesture as `back`
  in `tools/keymap.py`, so it is no exception.
- **Directories first, then files**, each kind one lowercase word. Columns measured, never
  constants.
- **The filter is hidden until `^F`**, because the pane spends letters — `u`, `m`, `D` — and
  a focused filter would swallow them. `esc` steps back out of the filter before it closes
  the pane.
- **The letters, with their reasons.** `u upload` and `m mkdir` *open a prompt* and run
  nothing on the keystroke. `D delete` is uppercase because `d` already means disconnect
  (NIC pane), delete-a-catalog-entry and destroy (actions pane), and it reaches the red
  `zcli_confirm`, never the guest. No other screen binds any of the three, so none is a
  context key.
- **Every write is refused before it is asked.** A root, a directory with anything in it:
  the library's guard, the one the CLI makes, answers before the confirm is drawn
  (`design/README.md` §Guardrails). A protected VM lists; it does not offer the keys.
- **Transfers are slow, and the pane says so.** They go through VMware Tools at a few
  megabytes a second: fine for a script or a log, not for a disk image. The sentence sits in
  the result line while the pane is idle, and a transfer above 64 MB is asked about first,
  in the amber `zcli_confirm`, before a byte moves — said, never refused.
- **`esc` aborts a running transfer.** The worker sees the flag at the next chunk; the
  partial file goes with it, on whichever side it had landed. The same flag reads the
  worker's own cancellation, so quitting the app ends a transfer rather than waiting on it —
  a 900 MB download once held the app open to the last byte.

**Impact** — A file browser was the one pane this project refused to draw for a year
because it looked like a new shape. Drawn as a modal with a path in its title it is the same
shape, and the test that walks every pane's skeleton proves it.

**Today** — `GuestFilesScreen` in `tui/guest.py`: `#gfiles`, `#gfiles-filter`,
`#gfiles-body`, `#gfiles-result`, `#gfiles-hint`. `mv` has no key yet.

### `zcli_processes`

```
    ┌─ zbox-35 · guest processes   8 · by cpu ───────────────────────────┐  zcli_panel_title
    │ filter — name, owner or command                                    │  zcli_filter
    │                                                                    │
    │       PID  USER    CPU%   MEM%  STARTED      NAME                  │
    │   ▸  1204  zbox    93.7   41.2  07-03 11:06  zbox-tui              │  zcli_panel_body
    │       987  root     1.4    0.9  07-03 11:06  vmtoolsd              │
    │       655  root     0.2    0.6  07-03 11:06  rsyslogd              │
    │                                                                    │
    ├────────────────────────────────────────────────────────────────────┤
    │   ⏎ details   K kill   P by cpu   M by memory   ^Y copy   ^F filter│  zcli_panel_hints
    └────────────────────────────────────────────────────────────────────┘
```

**Structure** — `top`, over Tools: a `zcli_filter` on top, one row per process — PID,
USER, CPU%, MEM%, STARTED, NAME — heaviest first, and `⏎` on a row opens the process whole
in a pane of its own: every field Tools reports and `ps` adds, and the command line with a
body to wrap in. `K` kills from either, behind the red confirm, in the sentence
`vm guest kill` prints.

**Displayed** — `x` then `t` on a powered-on VM with Tools running.

**Constraints** —

- **The columns are `top`'s and `vm guest ps`'s, in that order, and no command line is on
  the row.** The command is as long as somebody made it: on the row it pushed every other
  column about and was cut anyway, and NAME measured to the longest kernel thread pushed
  the rest off the pane. The name is capped against the pane with a marker; the command
  belongs to the detail pane.
- **The two shares wear the usage gradient** — green at nothing, red at everything — the
  same `theme.gradient` the bars wear, on a number. They come from one `ps` in the guest
  through the run path, after the Tools listing, which carries no figures of its own: a
  Windows guest, a protected VM (the run guard holds for a read) or a guest whose `ps`
  fails lists without them, as `—`, and never fails the listing for want of a decoration.
- **`P` orders by processor and `M` by memory**, `top`'s own keys; the title says which,
  and the heaviest row is first. `M` is a context key (§Context keys).
- **The filter has focus on open** — a guest has a hundred of these — and `⏎` opens the
  row under the cursor in one press, handing focus to the list on the way so the letters
  work afterwards.
- **While the list is read, the body carries `zcli_wait` and the footer says `reading…`.**
  Two round trips to a guest that may take seconds each; the pane showed nothing in the
  meantime, and nothing reads as broken. The file browser does the same with the folder it
  is reading.

**Impact** — A process list nobody can sort by load is a directory of names; a row that
carried the command line was unreadable at any width.

**Today** — `GuestProcessScreen` and `GuestProcessDetail` in `tui/guest.py`; `#gps`,
`#gpdetail`; `guest.processes_with_usage`, `guest.sort_processes`, `guest.USAGE_COMMAND`.

### `zcli_login`

```
    ┌─ zbox-35 · guest login ────────────────────────────┐
    │   User       root                                  │  zcli_field
    │   Password   ••••••••                              │  zcli_field, masked
    │  ▸[x] remember for this VM                         │  zcli_toggle
    │   ✗ the guest refused these credentials            │  red, only after a refusal
    ├────────────────────────────────────────────────────┤
    │   ⏎ log in   tab field   space remember   esc cancel │
    └────────────────────────────────────────────────────┘
```

**Structure** — A `zcli_modal` of two `zcli_field`s and one `zcli_toggle`: who, the secret,
and whether to keep it.

**Displayed** — Before a guest pane opens, once per VM per session, when no login is saved
for it. The three guest panes share it.

**Constraints** —

- **A refusal is shown in the modal**, in red, with the user kept and the password cleared
  — never as a toast. The modal is where the answer is typed, and a toast dismisses itself.
- **Remembered only after the first successful read.** A wrong password is never written.
- **When the store is sealed and not unlocked, the toggle is not offered** and the modal says
  why, in the words the environment form uses: a full-screen app cannot ask for the
  passphrase, and storing a password in the clear beside sealed ones is worse than asking
  again next time.

**Impact** — The one place a password is typed into the TUI, so the one place its mistakes
have to be caught.

**Today** — `GuestLoginScreen` in `tui/guest.py`: `#glogin`, `#glogin-user`,
`#glogin-password`, `#glogin-remember`.

### `zcli_run`

```
    ┌─ zbox-35 · run in guest ───────────────────────────────────────────────┐
    │  command — e.g. uname -a                                               │  zcli_field, focused
    │  $ uname -a                                                   ✓ exit 0 │
    │  Linux zbox-35 6.1.0-18-amd64 #1 SMP … GNU/Linux                       │
    │  $ systemctl status sshd                                      ✗ exit 3 │
    │  ○ ssh.service - OpenBSD Secure Shell server                           │
    ├────────────────────────────────────────────────────────────────────────┤
    │   ⏎ run   ^Y copy output   PgUp/PgDn scroll   esc close                │
    └────────────────────────────────────────────────────────────────────────┘
```

**Structure** — A `zcli_field` over a `zcli_panel_body` of text: type a command, read its
answer, type the next.

**Displayed** — From `!` on a VM's actions pane.

**Constraints** —

- **The field keeps focus**, so the pane binds nothing on a bare letter; the body is read by
  `PgUp`/`PgDn`.
- **The exit code sits at the end of the echoed command, in the health colours**, because
  `✓ 0` and `✗ 3` are the answer most of the time. A timed-out command keeps its pid on the
  line, since it is still running.
- **No confirmation**: the typed line is the deliberate act, as `k send keys` is. Closing the
  pane while a command runs does not stop it — the toast says so, with the pid.

**Impact** — The second command after reading the first is the normal case; a prompt that
closed into a result pane would cost four keystrokes a command.

**Today** — `GuestRunScreen` in `tui/guest.py`: `#grun`, `#grun-command`, `#grun-output`.

---

## The keys

What a keystroke may mean, and where. This section is the *rules* — deliberately without a
binding table. The bindings themselves are walked out of the code by `tools/keymap.py`
and printed by the website's shortcuts page; a table written here would be a second copy
with no test underneath it, which is exactly what the file this replaces died of — it
opened with "checked against the code" and did not mention the `Q` that quits the app.

The history that shaped these rules: before the overhaul, 22 keys carried more than one
meaning and sixteen were genuine conflicts — `e` was *edit* and also *reset a VM*, `d`
was *delete a catalog entry* and also *destroy a VM*. Every rule below exists because its
absence was pressed, at least once, on a real vCenter.

Keys belong to the interface: the CLI is typed, not bound, so there is no companion set of
CLI keys — this is the whole of it, which is why it lives here rather than in a file of its
own.

## The four kinds

**Every key is one of four kinds, and nothing else.** A key that fits none of them is a
design change, not a binding.

1. **Navigation** — identical on every screen. The cursor moves, `⏎`/`→` go *into* the
   thing under it, `esc`/`q`/`←` come back out, Tab cycles views, `Space` toggles.
   Nineteen verbs live behind "forward" alone — open, connect, submit, choose, migrate —
   and they are one gesture, because the gesture is what a reader carries between panes.
2. **Global** — work from anywhere, bound on the app itself: search, environments,
   templates, help, settings, logs, quit. Everything else belongs to a screen.
3. **Catalog CRUD** — `a` add, `e` edit, `d` delete, only where a screen manages a
   catalog of this tool's own records (environments, templates). A vSphere object is
   never a catalog entry.
4. **Operations** — one key, `x`, opens the actions pane that lists everything that can
   be done to the object. **Nothing that changes a vSphere object has its own key.**
   Power on, reset, destroy, maintenance mode, sync, deploy — all of them live inside
   the pane: two keystrokes instead of one, and none of them reachable by reflex.

## One meaning everywhere

**A global or navigation key means one thing on every screen.** Screens may reuse a key
for the *same* idea — `r` refresh, `esc` back — and may not reuse one for different
ideas. The guard that holds this walks every module in the package rather than a list,
because the hand-written scope it replaced named nine modules of twenty-two and every
conflict it missed was in one it did not walk.

## Context keys

**A pane whose subject is narrow may spend a letter, with its reason written down.**
There are not enough letters otherwise. Every exception is named here *and* in
`tools/keymap.py`'s exception list, and a test fails when either names a pair the other
does not — an exception cannot arrive without a written reason:

- `left` on `settings` and `right` on `settings` — the arrows adjust the value under the
  cursor. Everywhere else `left` is back, but a control drawn `‹ 200 ›` is asking for
  the arrows, and the pane has Tab for its sections and `esc` for leaving.
- `v` on `detail` — opens the events pane from a detail page; the console pane uses the
  same letter for its VMRC link, has no events, and says `vmrc url` on its own footer.
- `c` on `nics` and `d` on `nics` — connect and disconnect. The pane's whole subject is
  one VM's legs and its footer names both. `d` is the one worth noting, since it is
  `destroy` on the actions pane: here it unplugs a virtual cable and leaves the
  portgroup recorded, so the worst outcome of a misfire is pressing `c`.
- `M` on `guest` — orders the process list by memory, as it does in `top`, beside `P`
  for the processor. The inspector spends the same letter on switching to a type's
  methods; neither pane opens from the other, and both footers say what the key does.

A letter no other screen binds is not a context key and is not listed here: `u`, `m` and
`D` in `zcli_files`, `K` in the guest process pane. Their reasons are written in their own
sections, and the conflict guard would name them the day another screen took one.
`zcli_run` binds no letter at all — its field keeps focus — and `zcli_login` binds only
`⏎` and `esc`.

## Nothing irreversible on a bare letter

**Outside the actions pane, no unshifted letter runs an operation.** A letter may *open*
something — `x` the actions pane, `g` related objects, `n` the NIC pane — because
reaching a pane by reflex costs an `esc`, and running a destroy by reflex costs a VM.
Inside the pane, the destructive rows are marked and confirmed; the pane is the guard.

## The footer tells the truth

**The footer says what the key will do now** — `c disconnect` over a connected NIC,
never `c toggle`. A footer that names a key the screen does not bind is a broken promise
with a test against it, and a bound key the footer hides is allowed only for the
navigation kind, which is the same everywhere and would be noise on every screen.

## Reachability

**Every keystroke must exist on every keyboard.** `?` for help is Shift over a key that
moves between layouts but exists on all of them; nothing is bound to a key that AZERTY,
QWERTZ or a laptop without a keypad does not have. Function keys are spent on panes that
configure what you are looking at — settings, logs — rather than on anything a hand
reaches for mid-task.

## Adding a key

Bind it on the screen that owns it, with a `description` the footer can print. Then say
which kind it is. If it is a context key, add the pair to `tools/keymap.py`'s exceptions
*and* to this section's list, with the reason — the guard fails until both agree. Then
regenerate the shortcuts page (`tools/build_site.py`); parity fails until it is current.

## What holds this up

| Guard | Fails when |
| --- | --- |
| `test_no_key_means_two_different_things` | a global or navigation key picks up a second meaning |
| `test_no_operation_can_be_run_by_a_single_letter` | an operation is reachable by a bare key |
| `test_context_keys_are_written_down_in_both_places` | this file and `tools/keymap.py` disagree about an exception |
| `test_the_keys_page_lists_exactly_what_the_app_binds` | the website's shortcuts page falls behind the code |
