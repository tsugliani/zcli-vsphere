# The look and feel

**These are opinions, and that is the point.** zcli-vsphere is an opinionated tool: the
density, the palette, the glyph set, what confirms and what does not, how a pane is built
and what a table may never do are one person's taste, deliberately applied everywhere
rather than settled per screen. A consistent opinion beats a committee of defaults, and
"the framework's default" is not a neutral choice — it is somebody else's opinion,
arriving one widget at a time.

So these files are the design authority for this project. **They are not a menu.** If
something here reads as arbitrary, it probably is — it was chosen, it is applied
everywhere, and applying it everywhere is what makes the tool feel like one thing. Do not
adjust it to your own preference, do not split the difference, and do not introduce a shape
these files do not describe. Where you genuinely think a rule is wrong, say so and let it
be decided; a rule changed here changes everywhere, in one commit, which is exactly how it
should happen.

**This is the one document to read before drawing anything.** A CLI and a TUI over one
inventory only feel like one tool if every pane, every table and every footer is built from
the same parts. When they are not, the app does not read as "mostly consistent" — it reads
as unfinished, and the one pane in the framework's default theme is the one a user
remembers.

Two rules carry most of it:

1. **No framework widget wears the framework's theme.** Textual's defaults are a different
   palette, a different density and a different idea of chrome. A widget type this app uses
   is dressed on its *bare type* in `zcli_vsphere/tui/style.tcss`, once, and a per-pane rule
   only says where it genuinely differs.
2. **No colour is written down twice.** Every colour comes from `zcli_vsphere/theme.py`,
   reaches the stylesheet as `$zc-*`, and reaches Rich as `theme.INK` and friends. Two
   palettes, one table, and a literal hex anywhere is a bug.

Both have been broken already, three times each, and each time the same way: something was
styled per-pane, and the fourth pane written afterwards got the default. `Input` was
declared five times, so the NFS wizard's fields came up bordered and three lines tall. The
scrollbar was declared nine times, so the app had two kinds of scrollbar in it. Tests hold
both rules now (see the bottom of this file) — but a test says *that* something is wrong,
and this file says what right looks like.

---

## The three catalogues

Every part of the UI has a name, a wireframe, and a section saying what it is for, when it
is shown, what it must never do, and what breaks when it is built differently. **Use these
names** — "the box at the top" and "the right-hand thing" cost a round trip every time.

- **[`design/tui.md`](tui.md)** — `zcli_app`, `zcli_header`, `zcli_viewbar`,
  `zcli_content`, `zcli_idline`, `zcli_footer`, `zcli_toast`; `zcli_panel` and its
  `_title` / `_body` / `_hints`; `zcli_list`, `zcli_summary`, `zcli_page`, `zcli_actions`,
  `zcli_result`, `zcli_shield`; `zcli_modal`, `zcli_wizard`, `zcli_field`, `zcli_filter`,
  `zcli_toggle`; and **The keys** — the four kinds of key and the rules each obeys. Keys
  belong to the interface (the CLI is typed, not bound), so they live here; the bindings
  themselves are derived from the code by `tools/keymap.py` and printed on the website's
  shortcuts page, never written into a document by hand.
- **[`design/cli.md`](cli.md)** — `zcli_env_head`, `zcli_table`, `zcli_columns`,
  `zcli_count`, `zcli_progress`, `zcli_plan`, `zcli_help`, `zcli_prompt`, `zcli_error`,
  `zcli_shield`, `zcli_json`, `zcli_log`; and the `protected` command group. The model
  behind `zcli_shield` and `protected` — the two protection sources, the `IMPACTING`
  registry, per-vCenter identity — is [`AGENTS.md`](../AGENTS.md) §8b, not a `design/` file.

Five names appear in both, and they are one thing rather than two: `zcli_section`,
`zcli_row`, `zcli_bar` and `zcli_chip` are drawn from `pageview.py` for both surfaces, and
`zcli_shield` is one guard both surfaces read (`ops.protection_of`), each drawing the same
protected identity in its own idiom. That is the project's whole argument — the same
question, either way — and a test compares them.

## The palette

`zcli_vsphere/theme.py` is the source. Twenty-four roles, two palettes, and everything reads
from them:

- **Structure** — `PANEL`, `RAISED`, `LINE`, `RULE`, `RULE_STRONG`, `SELECTED`, `ACTIVE`, `WARM`
- **Text** — `INK`, `MUTED`. **A structure colour is never a text colour.** `LINE` is a
  hairline against the ground — as *text* it is a black smear you cannot read. A value that
  is present but secondary (a disk on another datastore, a field that is off) is drawn in
  `MUTED`, which is quiet *and* legible; dropping it to `LINE` to make it quieter is the bug
  that made an NFS datastore's straddling disks unreadable.
- **State** — `GREEN` ok · `AMBER` attention · `ORANGE` warning · `RED` bad · `DEEP_RED` worse
- **Types** — `CYAN`, `BLUE`, `TEAL`, `VIOLET`, `ROSE`, `PEACH`, `MAC`, `IP`, `BAR`
- **Roles** — `ENV`, `MOREF`, `VLAN`, `PROTOCOL`, `DEVICE`, `RATE`, `AGE`, `UPDATE`,
  `FREE_SPACE`, `TASK_RUNNING`, `DATASTORE_NAME`, `PORTGROUP`, `PORTGROUP_KIND`,
  `PORTGROUP_UPLINK`, and the three tables `SEVERITY`, `LOG_LEVEL`, `TASK_STATE`. **A kind
  of value is drawn in its role, never in the hue the role happens to be.** An environment
  name wears `ENV` whether it sits in a column, a heading or a fan-out line; a moref, a
  pid or a uuid wears `MOREF`; a timestamp or an age wears `AGE`; the `↑` of an available
  update wears `UPDATE`; a throughput `RATE`, an adapter `DEVICE`, a share of CPU or memory
  the usage gradient. `"accent"` where `ENV` is meant looks right until the role changes
  and forty sites stay amber — which is what an audit found, after the roles had been
  declared for six weeks. `tests/test_theme_roles.py` holds each role at its sites.

Reach them as `theme.INK` in Rich, `$zc-ink` in the stylesheet. `App.get_css_variables`
turns one into the other. **A literal hex in a `.py` or a `.tcss` file is a bug** — a test
fails the website for the same reason.

Colour is never the only carrier of meaning. Power state is a glyph *and* a colour; an
available update is `↑`, not a coloured dot.

**A status that is not nominal carries the finding that made it so.** Anything the app
highlights as not-green — a warning, a critical, a yellow health group, a datastore over
its threshold — is shown *with the specific reason*: the failing check and its description,
the alarm's name, the object and the number. A bare colour, a lone word like `WARNING`, or a
count with no detail (`3 warnings`) is worse than useless — it says something is wrong and
then makes the reader open the vSphere client to find out what, which is the work these
commands exist to save. `vsan health` lists the failing checks under a not-green group;
`env report` names every finding beside its reason; the rule is the same everywhere. When a
surface genuinely cannot hold the full reason (a narrow pane), it cuts the reason at the
width — it never drops it for the colour.

## Glyphs

Restricted, deliberately, to what renders at exactly one cell in a terminal monospace font:
`● ○ ◐ ✓ ✗ ⚠ ▸ ▾ — ↑ ▶ █ ░`. Anything wider breaks every box in the app. `--no-icons`
replaces the Nerd Font type markers with three coloured letters; colour is untouched.

**A box is `[x]` or `[ ]`, on both surfaces, from `theme.CHECK`** — a checkbox, a selected
row, a multi-pick, and the CLI's `expandable` beside a reservation. **`✓` never goes inside
one**: the tick means *this happened and it went well*, and a mark that means both a result
and an unanswered question means neither. Round brackets — `(o)` — are one-of-many, and the
difference between the two shapes is how a reader knows whether picking a second row clears
the first. The pool page spent a release printing `[x]` from the CLI and `[✓]` in the TUI
for one field, which is what a mark spelled at the point of use buys you.

**`●` is a power or connection state and nothing else.** It marked the *default*
environment in `env list` while the TUI's pane used it for *connected*, and the first screen
a new user met disagreed with the TUI about what the dot meant. The default of a list is
`▸`, the cursor glyph, on both surfaces; a running service is `●`, as a running VM is.

**`←` in amber marks where the object is now.** In any list of places something could be
moved to — the portgroups a NIC could join, the hosts or datastores a VM could migrate to —
the row it is on today ends in `←`, amber, and nothing after it. The same mark on both
surfaces: the panes draw it past the last column; `vm net targets` and the host list of
`vm vmotion` print it in theirs. Never a sentence — the command line said *a NIC is on this one*, in green, while the
pane drew the arrow, and one fact had two shapes and two colours. Green is a result.

## Density and layout

The app has one left margin and one way of stepping in from it. It is small, and it is the
difference between output that reads as a document and output that reads as a dump.

- **Two cells in from the edge, for everything.** A heading, a table, an error, a
  confirmation — `Padding(…, (0, 0, 0, 2))`. Nothing is written against column zero, and
  nothing is centred.
- **Four for a value under its label**, and `4 + width` for a continuation of that value,
  so a wrapped line starts where the value started rather than under the label.
- **A blank line above a section, never below it.** The heading belongs to what follows.
- **Every column is measured from the data it will hold**, per section and per table, and
  capped against the terminal's real width — never a constant, and never an assumed 80. A
  label column is capped as well, because one long label should not indent every other row
  on the page.
- **A count goes under what it counted**, indented past the rows, and says the noun.
- **Nothing is elided that an operator would paste into a ticket.** A name is cut only when
  the terminal genuinely cannot hold it, and then from the middle, so both ends survive.
- **The screen is the only thing allowed to cut a value — the terminal for a CLI line, the
  pane for a TUI one — and only when the width genuinely will not hold it.** Never a constant
  in the code that prints it. `VALUE_MAX = 34` in the settings listing cut
  `/vmfs/volumes/6a04fffe-e1a57e61-df1c-000c298ebf63` on a terminal with eighty cells to
  spare; a `cap = 40` on the host page's advanced-settings values did the exact same thing
  in the pane, so a path or a login banner read as `…` on a wide screen — the same fault
  wearing the other surface. A path somebody was about to paste is exactly what must
  survive. So: measure every column from its own data, give what is left to the widest one,
  and pass each surface the **real width it has** so a value is cut *only where it does not
  fit* — on a wider terminal, or a wider pane, the same value shows more. A fixed cut that
  does not read the width is a bug on either surface. If truncation is ever what somebody
  wants, they will ask for it with a flag.

The TUI's equivalent is the pane: `zcli_panel_title`, a padded `zcli_panel_body`,
`zcli_panel_hints`, in that order, every time. See [`design/tui.md`](tui.md).

## Naming

**Objects are called what vSphere calls them.** A standard switch is a `vss`, a distributed
one a `vds`, a distributed portgroup a `dvpg` — not "switch (standard)" or a spelling this
tool invented. Somebody reading this output has read vCenter's, and a second vocabulary for
one estate is a second thing to learn for no gain. It cost a rename late in 0.3.3 to say
this out loud.

The corollary: a **type tag is one short lowercase word** — `vm`, `h`, `cl`, `ds`, `pg`,
`vds`, `vss`, `rp`, `va`, `f`, `dc`, `pod`, `tpl` — it is what `--type` takes, what a moref
prefix maps to, and what a chip prints. One spelling, everywhere, from `objects.py`.

## Guardrails

Every command that can destroy something is built the same way, and the API call is the
*last* part of it. The order matters: each step exists to make the next one unnecessary.

1. **Refuse by identity, before anything is asked of vCenter.** Not "ask and see what it
   says" — a refusal that arrives as a vSphere fault has already spent a round trip and
   arrives in vCenter's words. What gets refused is the class of thing, named in the
   message: a datastore's **root**, the **dotted directories vSphere keeps** on one
   (`.vSphere-HA`, `.dvsData`, `.vsan.stats`), a **registered VM's home** — refused *by the
   VM's name*, which is the fact the operator needs — the **four folders a datacenter
   owns**, a **folder with anything in it** — and inside a guest, over Tools, **its root and
   any directory with anything in it**; there is no recursive delete there either.
2. **Resolve the whole plan and show it.** Every name to an object, every path to what is
   under it. `--dry-run` prints exactly this and stops.
3. **Ask, defaulting to no** — `zcli_confirm` on both surfaces, in the same words.
4. **Then one task.**

Two rules hold the shape:

- **There is no `--force`, no `--recursive`, no `--all`.** The way to empty a folder is to
  move or remove what is in it, one decision per object. A flag that does all of them at
  once is the command these deliberately are not, and a test asserts the flags are absent.
- **A refusal is the same on both surfaces.** The TUI does not get a shortcut past a check
  the CLI makes, because the check is in the library both of them call.

**Impact** — this is why a destructive command in this tool is long to type and hard to
regret. The confirmation is the visible half; these refusals are the half that means the
confirmation is rarely the only thing standing there.

## One inventory, two surfaces

**Anything added to one surface ships to the other in the same change.** A section written
for a TUI page is written in `pageview.py` so the CLI prints it; a listing that gains a
column gains it in both; a new page section becomes `info -s <name>` and a command of its
own. Tests compare them byte for byte, and the website shows both pictures of the *same
object answering the same question* — a page whose two captures are different objects is a
page that proves nothing.

This is the project's whole argument. A feature that lands on one surface is not finished.

## Screencasts

The website's third kind of capture, after the TUI snapshot and the CLI picture: a real
session, recorded with asciinema against the lab and replayed in the page by a vendored
player. Not a video — the text the terminal received, sharp at any width, selectable while
it plays. A picture shows what a screen looks like; a screencast shows the *rhythm* of using
the tool: the key, the pane that answers, the next key. That rhythm is the whole content,
and every rule below exists to keep it.

**A picture is the terminal the command ran in, 120 to 160 columns wide whatever it
printed.** The export draws the whole terminal, not the content's width, and the capture
tool keeps the terminal between the TUI's 120 columns and a bound of 160 — so a one-line
answer sits in a 120-column window with room to spare, a wide table gets up to 160, and no
two pictures on the site differ in zoom by more than a third. The page never rescales a
picture: the window is the frame a reader compares pictures by, and shrinking it to keep
the characters one size was tried for a day and was the wrong trade. **A capture never
shows a folded row — up to that bound.** Both halves of a CLI capture, the picture and the
text, come from one run at one width: the standard 120 when the command fits there, which
almost every one does; otherwise the narrowest width under 160 that holds its rows. No
command is ever given a wider terminal than 160, to measure it or to picture it. The width
is *checked*, never assumed, by counting lines at the floor and at each candidate, because
a grid asked for exactly its content folds rather than fits; the test is the line count,
never the measured width, since a panel paints to the edge of any terminal and folds
nothing; and a candidate whose rows reach the last column is a squeezed table, not a fit. A
table whose rows need more than the bound is captured at 120, folded, with the fold said in
the capture report — and is a command whose output wants narrowing, not a wider picture.
**Prose is not a row.** An event stream or a log is sentences, and so are a page's notes
and a policy's list of rules; a sentence wraps at 120 the way it would in a terminal.
Those commands are named in the tool and captured at the standard width unmeasured — that
width is the life of a log, and a 160-column picture of one is a picture of nothing. A
panel's frame is not a row either: it paints to the edge of any terminal, and the
measurement leaves it out by its shape. A spinner's redraws are not lines: a captured stream keeps
every frame, one per tick, and two runs of the same command never agree on a count that
includes them. `tools/cli_shots.py` is the one place this is decided; a command that cannot
be captured keeps its previous picture rather than publishing a picture of a connection
error.

`zcli_cast` on the website: the same frame as a use case — panel, one surface tab drawn
selected, the widen button — with the recording where the pictures would be, and a
`cast file` link that saves the `.cast` for `asciinema play`. It carries `data-surface` on
the article the way a case does, so the both-surfaces guard reads it the same way. They
live under **Live Screencasts**, a section of their own, until a recording earns a place on
the page whose question it answers.

**Every screencast is a script, and nobody types.** `tools/screencasts.py` holds one
`Cast` per recording — for the CLI a list of commands typed a character at a time behind a
pretend prompt, for the TUI a list of keys with a *pace* between them — and records it
headless. A recording that depends on somebody's hands cannot be taken again when the
screen it shows has changed, and every one of these will be, because the tool moves.

**The pace is the point.** Keys go to the app one at a time at the step's pace, and what
the app draws is forwarded between every one of them, so a search term is seen narrowing
letter by letter and a cursor is seen walking a list. The first take pressed a step's keys
in a row and forwarded output between steps; `zbox-35` appeared in the palette fully typed
and the explorer jumped between screens with nothing in between. Text types at about
`0.15 s` a character; a cursor walks at about `0.5 s` a row, the speed of somebody reading
what it lands on; a screen is held for `3–6 s` after it settles, longer for a page with
sections on it. Pauses longer than `2.5 s` are shortened at playback (`idle_time_limit`),
so a slow vCenter costs the recording nothing.

**A screencast tells one story and stops.** The shape is the one the site is written in —
*connect, look, find one thing, read it, and leave* — about a minute long, and read-only
throughout: every command typed is one `tools/cli_shots.py` would allow in a picture, and
the TUI script opens actions panes without pressing anything in them. A recording that
changes the estate changes it on every re-take. The CLI narrates itself: a dimmed `#`
comment above each prompt says what the next command answers, one line, no jokes. The TUI
does not narrate; the footer and the pane titles are the narration.

**The same estate, the same size, the same discipline as the pictures.** Recorded against
the capture-only configuration from the lab `tests/lab.toml` marks `default`, at the one
geometry in `tools/capture_size.py`, in the dark theme — a pty has nobody to answer the
background-colour query, and the site's default is dark. The recorder refuses a
configuration holding any vCenter outside the lab domains before its first frame, for the
reason the captures do: `env list` prints every registered estate, and a recording is a
file nobody reads by eye. The header is rewritten to drop the recording machine's shell
and the absolute path of the driver, so a re-take differs only in what was on screen.

**Adding one.** A `Cast` in `tools/screencasts.py` — name, title, surface, steps — and a
`Cast` on the page in `tools/site_data.py` naming the same file, with the words that say
what to watch for. Record it: `uv run python tools/screencasts.py <name>`. Check it frame
by frame before building — replay the `.cast` through a terminal emulator at the moments
each step should have landed, and read the frames; a key that arrived before the pane it
was meant for shows up there and nowhere else. Then `tools/build_site.py`. One recording
per page may start on its own (`autoplay`); the rest wait for play, on a poster frame past
the connect. A recording no page names is an orphan and fails the build.

**What the player is allowed to be.** Vendored, never fetched — the published bundle is one
file behind a policy that loads nothing — and drawn in the site's own variables: its
palettes are stripped at build time, the `zcli` theme supplies the frame, and a hex that
survives stops the build. The recording's own colours are the app's, baked in at capture
like the pixels of a video, so the terminal stays dark on the light site. That is the
trade for one recording rather than two; a light take is a second `Cast`, not a rule change.

## Keys

The rules live in [`design/tui.md` §The keys](tui.md#the-keys) — the four kinds of key, the
context-key exceptions with their reasons, and what holds each rule up. The short form, for
reading in passing:

- **Global and navigation keys mean one thing everywhere.** `x` actions, `g` related, `r`
  refresh, `q`/`esc` back, `⏎`/`→` forward, `^K` search, `^F` filter, `?` help. A guard
  fails the build if one of them picks up a second meaning.
- **Context keys inside a pane may reuse a letter**, with the pair and its reason written
  in `tui.md` *and* `tools/keymap.py` — a test fails when the two disagree.
- **Nothing irreversible is on a bare letter** outside the actions pane.
- **The footer says what the key will do now** — `c disconnect` over a connected NIC, not
  `c toggle`.

## Adding something

**A new widget type.** Style it on the bare type in `style.tcss` first, in the "framework's
own widgets" block. Then use it.

**A new pane.** Copy the modal pane's three parts: `PaneBar.pane-title`,
`VerticalScroll.pane-body` with `can_focus=False`, `PaneBar.pane-hints`. Bind `escape,q`.
Every pane needs a snapshot — `tests/panes.py` discovers them, and a pane with no picture
fails the build.

**A new page section.** Write it in `pageview.py` so both surfaces draw it. The CLI printing
the same section is not a nice-to-have here; a test compares them.

**A new colour.** There isn't one. Use a role — and the role you want is almost always a
*semantic* one, `theme.MOREF` rather than `theme.MUTED`: name the thing being drawn, not
the hue you want it in. If no semantic role fits, add one to the block in `theme._derive`,
pointing at a palette role. If no *palette* role fits either, the palette gains one — in
both palettes, in one commit.

**A feature — anything a person can now type or press.** It is not finished when the tests
pass. In the *same* request it also gets: the entry in `CHANGELOG.md`, the examples in the
namespace's help where the namespace has them, and **a page on the website** — a section on
the chapter page it belongs to, or a `uc-` page of its own when it is a workflow rather than
a verb. A feature nobody can find is a feature nobody has. This line exists because it kept
being asked for after the fact, one feature at a time, and asking is the part that should
not be necessary.

The website page needs a picture, and the picture has to be takeable: if a real run of the
command would move a gigabyte or change an estate, capture the `--dry-run` and add the verb
to `DRY_RUN_SAFE` in `tools/cli_shots.py` — after reading the command to confirm it prints
its plan above the call that acts. If the feature has a TUI half, the page shows both, and
they answer the same question about the same object.

**A value another surface already draws.** Find where it is drawn and read that table.
`cluster list --tree` and the cluster page both mark the HA primary; there is one
`HA_ROLES` and one `HA_INK` in `objects.py`, and the listing reading its own copy for an
afternoon is why this line is here.

## What holds this up

| Guard | Fails when |
| --- | --- |
| `test_no_framework_widget_is_left_in_the_framework_s_theme` | a widget type has no bare-type rule |
| `test_the_website_carries_no_colour_of_its_own` | a page carries a literal colour |
| `test_no_key_means_two_different_things` | a global key picks up a second meaning |
| `test_no_operation_can_be_run_by_a_single_letter` | an operation is reachable by a bare key |
| `test_every_pane_has_a_picture` | a pane has no snapshot |
| `test_every_page_of_the_website_shows_both_surfaces` | a page shows one surface |
| `test_every_readme_picture_is_the_picture_its_source_shows_today` | the README shows a picture the app no longer draws |
| `test_every_screencast_a_page_names_was_recorded_and_none_is_an_orphan` | a page names a recording nobody made, or a recording sits there that no page shows |
| `test_every_screencast_is_taken_at_the_one_declared_size` | a recording was taken at a geometry the pictures were not |
| `test_no_screencast_shows_an_estate_outside_the_lab` | a recording carries a vCenter that is not a lab |
| `test_the_screencasts_show_both_surfaces_in_motion` | the recordings show one surface, or two start on their own on one page |
| `test_every_command_a_screencast_types_is_read_only` | a screencast types a verb that would change the estate |
| the snapshot suite · `tools/svg_drift.py` | any of it changes without somebody looking |
