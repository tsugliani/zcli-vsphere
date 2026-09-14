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
  `zcli_result`; `zcli_modal`, `zcli_wizard`, `zcli_field`, `zcli_filter`, `zcli_toggle`.
- **[`design/cli.md`](cli.md)** — `zcli_env_head`, `zcli_table`, `zcli_columns`,
  `zcli_count`, `zcli_progress`, `zcli_plan`, `zcli_help`, `zcli_prompt`, `zcli_error`,
  `zcli_json`, `zcli_log`.
- **[`design/keys.md`](keys.md)** — the four kinds of key and the rules each obeys. Rules
  only: the bindings are derived from the code by `tools/keymap.py` and printed on the
  website's shortcuts page, never written into a document by hand.

Four names appear in both, and they are one thing rather than two: `zcli_section`,
`zcli_row`, `zcli_bar` and `zcli_chip` are drawn from `pageview.py` for both surfaces. That
is the project's whole argument — the same question, either way — and a test compares them.

## The palette

`zcli_vsphere/theme.py` is the source. Twenty-four roles, two palettes, and everything reads
from them:

- **Structure** — `PANEL`, `RAISED`, `LINE`, `RULE`, `RULE_STRONG`, `SELECTED`, `ACTIVE`, `WARM`
- **Text** — `INK`, `MUTED`
- **State** — `GREEN` ok · `AMBER` attention · `ORANGE` warning · `RED` bad · `DEEP_RED` worse
- **Types** — `CYAN`, `BLUE`, `TEAL`, `VIOLET`, `ROSE`, `PEACH`, `MAC`, `IP`, `BAR`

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
   owns**, and a **folder with anything in it**.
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

## Keys

The rules live in [`design/keys.md`](keys.md) — the four kinds of key, the context-key
exceptions with their reasons, and what holds each rule up. The short form, for reading
in passing:

- **Global and navigation keys mean one thing everywhere.** `x` actions, `g` related, `r`
  refresh, `q`/`esc` back, `⏎`/`→` forward, `^K` search, `^F` filter, `?` help. A guard
  fails the build if one of them picks up a second meaning.
- **Context keys inside a pane may reuse a letter**, with the pair and its reason written
  in `keys.md` *and* `tools/keymap.py` — a test fails when the two disagree.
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
| the snapshot suite · `tools/svg_drift.py` | any of it changes without somebody looking |
