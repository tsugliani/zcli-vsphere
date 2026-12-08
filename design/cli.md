# CLI elements

The named parts of the command line's output, what each is for, and what breaks when one is
built differently. Read [`design/README.md`](README.md) first — it carries the palette, the glyph
set and the guards that apply to both surfaces. The TUI's parts are in
[`design/tui.md`](tui.md).

The CLI is not a lesser surface with the TUI's ideas removed. It is the same inventory drawn
into a terminal instead of into panes, and four elements — `zcli_section`, `zcli_row`,
`zcli_bar`, `zcli_chip` — are **literally the same code**, from `pageview.py`. Where a name
appears in both files, it is one thing.

Every element also has to survive being piped, redirected, logged and read by something that
is not a person. That is the constraint the TUI does not have, and it is why half the rules
below exist.

---

## The shapes

```
                                              ← zcli_env_head   (only when several vCenters)
  cloud · vcsa.cloud.zpod.io

  NAME        PWR    GUEST            CPU     MEM        ← zcli_columns
  web-01      ● on   Debian 12          2    4 GB        ← zcli_table rows
  web-02      ○ off  Debian 12          2    4 GB

     15 virtual machines                                 ← zcli_count
```

```
  IDENTITY                                    ← zcli_section
    guest      Debian GNU/Linux 12            ← zcli_row
    tools      running
    state      ● poweredOn                    ← glyph and colour, never colour alone

  UTILISATION
    cpu        ███████░░░  68%                ← zcli_bar
    datastore  NFS-02  [dvpg]                 ← zcli_chip
```

```
  [                                           ← zcli_json  (--json: this, and nothing else)
    {"env": "cloud", "name": "web-01", "pwr": "poweredOn", "ip": "10.60.60.11"},
    {"env": "cloud", "name": "web-02", "pwr": "poweredOff", "ip": null}
  ]
```

```
  ⠋ reading 18 virtual machines…              ← zcli_progress   (stderr, disappears)

  would mount NFS-06 on 3 hosts               ← zcli_plan       (--dry-run)
    esxi11   vmk1  10.60.60.11
    esxi12   vmk1  10.60.60.12

  ✗ esxi13: no vmkernel adapter on that subnet    ← zcli_error  (stderr, exit 5)
```

```
  What vCenter has been doing lately.                 ← zcli_help  (-h, and the website)

      zcli-vsphere task --user root --since 2h        ← an indented block, as typed
      zcli-vsphere task --name snapshot --since 7d
```

```
  ⚠ DESTROY — Virtual Machine and related files will be DELETED !   ← zcli_prompt
    zbox-01     /mgmt-domain-dc01/vm/lab
  Continue with 1 object(s)? [y/N]:
```

```
  21:15:11.423 INFO  vsphere        connect cloud vcsa…   ← zcli_log  (stderr, -v only)
```

---

## `zcli_env_head`

**Structure** — One line naming the environment and its vCenter, blank line above.

**Displayed** — Only when a run spans more than one vCenter (`-e a,b`, `--all-envs`). A
single-environment run has no heading, because there is nothing to distinguish.

**Constraints** — Never printed for one environment; a heading over every run is noise that
teaches people to ignore headings. In `--json` it is not a heading at all — it is an `env`
field on every row.

**Impact** — A moref is unique inside one vCenter and not across four. This heading, and the
`env` field it becomes, are the only things making a multi-environment answer usable.

**Today** — `render.print_list`.

## `zcli_table`

**Structure** — `zcli_columns` — uppercase muted headers — then one row per object. The
first three columns are the same three on every listing of a type, so `vm list` and
`host vms` do not disagree about what a VM's first three facts are.

**Displayed** — Every listing command.

**Constraints** —

- Widths are **measured from the data**, never constants, and capped against the terminal's
  actual width rather than an assumed 80.
- `--fields` adds columns; `--fields ?` lists what is offered. Do not invent a second
  spelling for that.
- Sorting, filtering and limiting happen in the query, not by drawing everything.
- **Sorted by the name a person would look for**, not by the identifier underneath it. On a
  vSAN datastore a directory *is* a UUID and the name is a symlink beside it; sorting by
  hex is sorting by nothing.
- **An empty result keeps its header and says what was filtered out.** `0 of 19 virtual
  machines · filter: web-*` — the population, the filter echoed back, and the columns still
  drawn, because the usual cause is the filter and the columns are what you would fix it
  with. Under `--json` it is `[]`, which is the same answer a program can act on.
- `--json` replaces the whole table, not decorates it: `--svg` is refused alongside `--json`
  because machine output has no picture.
- **A listing may group under a parent, and then it is a tree.** Where one type contains
  another — a datastore cluster over its shares, a switch over its portgroups — the parent
  is a row of the same table and its children carry `├─` / `└─` in the *name* column, the
  stems `ls --tree` draws, from `render.tree_prefixes`. One header row, so what the parent
  does not have the column says it does not have. `--tree` turns it on and `--json` answers
  with the same rows in the same order, each carrying its `depth`.

**Impact** — A constant width truncates the strings people paste into tickets. A first
column that differs per command makes two listings of the same objects unmergeable. A
grouping that shows only in the *order* of the rows is a grouping nobody sees.

**Today** — `render.table`, `render.print_list`, `inv_cmds._print_grouped`.

## `zcli_count`

**Structure** — One line under the table: the number and what was counted, pluralised,
indented past the rows.

**Displayed** — Under every listing.

**Constraints** — Counts what is **shown**, so it reflects `--filter` and `--limit`. Says the
noun — `15 virtual machines`, not `15 rows`. Absent under `--json`, where the array's length
is the count.

**Impact** — A count that ignores the active filter reads as a broken filter.

**Today** — `render.print_list`.

## `zcli_section`

**Structure** — An uppercase heading, blank line above, then its `zcli_row`s. Cyan.

**Displayed** — Every `info` command, and `--section` picks from them. `--section ?` lists
what there is.

**Constraints** — **The same function draws this and the TUI's `zcli_page` section**
(`pageview.py`). A section written for one surface is a section the other cannot answer
with, and a test compares them. Every section is also a command of its own — `host
vmkernel-ports` *is* `host info -s vmkernel-ports`, to the byte.

**Impact** — This is the whole "the same question, either way" argument the project makes.
Breaking it breaks the premise, not just a page.

**Today** — `pageview.py`, printed by the `info` commands.

## `zcli_row`

**Structure** — A muted label in a measured column, then the value. A blank label is a
continuation line and is not indented into the label column.

**Displayed** — Inside every `zcli_section`.

**Constraints** — The label column is measured **per section**. `null` in `--json` where a
value is genuinely unknown — never `false`, never the empty string, never `"-"`: they lead
to opposite next actions. On screen, unknown is `—`.

**Impact** — `null` versus `false` has already sent a script down the wrong branch; it is
one of the three `--json` fields 0.3.0 had to change.

**Today** — `pageview.py`.

## `zcli_bar`

**Structure** — A gradient bar and the percentage beside it, drawn to the width available.

**Displayed** — Wherever a proportion is the point: datastore usage, memory, CPU.

**Constraints** — Gradient, not three buckets — 79% and 81% are not meaningfully different
and a hard jump implies they are. The bar is drawn to the **terminal's** width, where the
TUI draws to the pane's; that is the one thing the two surfaces legitimately compute
differently. `--no-color` removes the colour and keeps the bar.

**Impact** — A column of bare percentages makes the reader do the noticing by arithmetic.

**A bar takes the room the terminal leaves after the fixed columns**, under the bar
setting — never a number picked where it is drawn. `host list` sizes its bars that way;
`find --fields` drew ten plain cells beside it for the same hosts until it read the same
arithmetic, and the rule is the same on every bar in the TUI (`tui.md` §`zcli_list`).

**Today** — `theme.bar`, `theme.gradient`, `render._size_bars`, `fields.bar_cells_for`.

## `zcli_chip`

**Structure** — A short bracketed marker after a value: `[dvpg]`, `[nfs]`, `[thin]`.

**Displayed** — Where a value has a kind that changes what you can do with it.

**Constraints** — One or two words, always the same word for the same kind, coloured by
type from the palette. Not a substitute for a column — if you are reaching for a third chip
on one row, it wanted a column.

**Impact** — Chips are how a row says "this one is different" without a column nobody needs
on the other ninety rows.

**Today** — `hostview.chip`.

## `zcli_progress`

**Structure** — A spinner and a sentence, on **stderr**, replaced in place and gone when the
work finishes.

**Displayed** — Anything with a wait long enough to look hung. Long vCenter tasks get a real
progress bar, because vCenter reports genuine progress for them.

**Constraints** — stderr, never stdout, so a pipe is unaffected. Suppressed by `--quiet` and
by a non-TTY stdout. Never printed under `--json`.

**Impact** — On stdout it corrupts every payload it precedes.

**Today** — `render.working`.

## `zcli_plan`

**Structure** — What would happen, in full, then nothing happening. Exit 0.

**Displayed** — `--dry-run`, on every mutating command.

**Constraints** — Resolves the **whole** plan — every name to an object, every placement
decision — so it fails on the things the real run would fail on. A dry run that skips
resolution is a dry run that passes and a real run that does not. It changes nothing, and
it says what it would change per target, not in aggregate.

**Impact** — This is the rehearsal an operator gets before touching production, and the
first thing an agent is told to run.

**Today** — the `--dry-run` paths in `cli/`.

## `zcli_help`

**Structure** — What the command is for, then how it behaves, then examples: indented
command lines under a sentence ending in a colon. `--help` on any command, and the same
text on the website's reference page and in the agent skill, because all three read the
docstring.

**Displayed** — `-h` / `--help`, and generated into `site/` and `SKILL.md`.

**Constraints** —

- **An indented block is printed as it was typed.** Click rewraps a docstring paragraph to
  the terminal's width, and a paragraph to it is anything between two blank lines — so four
  example command lines came out as one run-on that could not be copied. Applied once, on
  the classes Typer builds every command from, rather than by remembering Click's `\b`
  escape in forty docstrings.
- **Prose is still wrapped.** Only indentation opts out, because a paragraph written at 92
  columns and printed at 80 is a ragged edge in the middle of a sentence.
- **An example is a command line somebody can paste**, with the flags in the order they
  would type them, and no shell prompt in front of it.

**Impact** — The help is the first documentation anybody reads and the only one that is
always to hand. An example that arrives rewrapped is an example that has to be reassembled
before it can be run.

**Today** — `cli._format_help_text`, held by
`tests/test_cli_commands.py::test_an_example_in_a_help_text_is_printed_as_it_was_typed`.

## `zcli_prompt`

**Structure** — What is about to happen, what it will happen *to*, and one question with
`N` as its default.

```
  Files to be deleted:                        ← what, when it is a shape rather than a list

    NFS-05:/ISOS/
      └─ zcli-demo.iso  iso      900 KB       ← the same stems `ls --tree` draws

  1 file · 1 folder · 900 KB                  ← the count, in the noun that was counted

  ⚠ DESTROY — Virtual Machine and related files will be DELETED !

    zbox-01     /mgmt-domain-dc01/vm/lab      ← name in a measured column, path muted
    zbox-02     /mgmt-domain-dc01/vm/lab

  Continue with 2 object(s)? [y/N]:
```

**Displayed** — Before every operation that changes something. This is the CLI's answer to
the TUI's `zcli_confirm`, and a separate name because it is separate code — a prompt on a
stream, not a modal over a screen. It follows the same rule, including the gentle power actions, and it is the **same wording on
both surfaces** — two descriptions of one destroy are two levels of alarm for one thing.

**Constraints** —

- **It states the consequence; it does not just ask.** "Are you sure?" is a question with
  one useful answer and no information in it. And the consequence is what *happens*, not
  what is lost: `⚠ DESTROY — Virtual Machine and related files will be DELETED !`, not
  "disks and snapshots are lost".
- **Everything that will go is shown first**, in full, before the question — a list for
  objects, a tree for a path with things underneath it, and a count in the noun counted.
  A confirmation that says "3 objects" is a confirmation nobody can check.
- **The default is no.** `[y/N]`, and an empty answer is a decline.
- `-y` is the only thing that skips it — the operator saying "I mean it"; there is no
  second flag that also skips, because two ways to authorise a destroy is one too many.
  Reads never prompt, so automation needs `-y` only for the commands that change something.
  `--dry-run` prints the same list and stops with `nothing was deleted`.
- **Red is spent on the destructive one only.** A tool that shouts at every confirmation has
  no way left to say *this one is different*.

**Impact** — This is the last thing between a command line and an estate, and it is the
half of a destructive command that is not the API call. The other half is the refusals
above it — see **Guardrails** in [`design/README.md`](README.md), which is where a `rm`
that cannot be typed by accident actually comes from.

**Today** — `ops_cmds._confirm`, `files_cmds._doomed_tree` / `_doomed_summary`.

## `zcli_error`

**Structure** — `✗`, what failed, and where — the fault message from vCenter when there is
one. On **stderr**.

**Displayed** — Any failure. Exit code by family: `2` usage, `3` connection/auth/TLS, `4`
not found, `5` the vSphere task failed, `6` aborted, `7` partial.

**Constraints** —

- **stderr, always.** `2>/dev/null` used to hide nothing and a failure landed inside a
  payload being piped to `jq`. This is fixed and must stay fixed.
- The **exit code is the contract**, not the message text. `3` is the family worth
  retrying; nothing else is.
- **One deliberate exception: `vm guest run` exits with the guest's own code.** The command
  exists to run somebody else's program and report what it said, and a script wrapping it
  wants `grep`'s `1` and `systemctl`'s `3` back untouched — the twin of `host esxcli` being
  the one command whose *output* is another tool's. Its own failures keep the families above
  (`2` no Tools or a protected VM, `3` the guest refused the login, `5` it did not finish in
  time), and `--json` carries `exit_code` as the channel that cannot be mistaken for one of
  them.
- A bulk operation that partly succeeded exits `7` and says what landed — not `0`, and not
  `1` for the whole batch.
- Never `--verbose`-only. A failure explains itself at the default level.
- **The first line is red in full** — glyph, label and message. What is scanned for is the
  sentence, not the mark in front of it; a message in the colour of ordinary text reads as
  output. What follows it does not compete: the detail is quieter, the `fix:` line is the
  one thing lit in the accent, because that is what to do next.

**Impact** — Everything scripted against this tool branches on these. They are the most
load-bearing thing on this page.

**Today** — `render.print_error`, `zcli_vsphere/errors.py`.

## `zcli_shield`

**Structure** — The guardrail's signature: **one Rich `Panel`**, border and title in the
reserved `SHIELD` colour, the title a shield glyph and `PROTECTED`. It renders when you
`protected add` an object and, unchanged, when you hit the guard — the same box, so the mark
that grants protection is the mark that refuses.

```
$ zcli-vsphere vm rm critical-vm-01
╭─   PROTECTED ─────────────────────────────────────────────────╮
│                                                                │
│   critical-vm-01   ·   vm-812   ·   zcli-qa                    │
│                                                                │
│   ✗ Refused   destroy                                          │
│     Object was protected on 2026-09-22                         │
│                                                                │
│   Lift it     zcli-vsphere protected rm critical-vm-01         │
│                                                                │
╰────────────────────────────────────────────────────────────────╯
$ echo $?
2
```

**Displayed** — Wherever protection is granted or enforced: the `protected` command's output,
and every guardrail refusal — recognised or declared, on any object type. The refusal fires
**before the plan is drawn and before the confirmation** — the object is never queried for a
destroy, you are never asked to type its name, no task reaches vCenter.

**Constraints** —

- **A deliberate, documented exception to `zcli_error`.** The refusal goes to **stderr, exit
  `2`**, so the exit-code contract above is unchanged and a script still branches on `2`. What
  changes is only the *shape* for this one class: a guardrail block is a Panel where a runtime
  fault is the flat red line, because the guard is a different, louder thing worth interrupting
  for. Reserved for the protected / appliance guard and nothing else. On stderr it never touches
  a payload piped to `jq`.
- **The `✗ Refused <verb>` line is red** inside the panel, so the box says *protected* and the
  red says *blocked* — one glance gives both.
- **`-y` does not skip it.** The only way through a declared protection is the deliberate
  `protected rm` first; consent is not the problem a reflex has.
- **Redundant, never colour alone.** Strip colour (`--no-color`) and the glyph, the border and
  the word `PROTECTED` remain; strip icons (`--no-icons`) and the colour, border and word remain;
  strip both and the word still says it — the `SHIELD` rule of [`README.md`](README.md).
- **Its own reserved hue.** `SHIELD` is a saturated purple, **not** the categorical `VIOLET`: a
  strong identity cannot share a colour with a version number. Purple reads *locked / hands-off*,
  deliberately neither red (failure) nor orange (degraded-but-usable, like maintenance).

**Impact** — A protected object is a different *class* of thing, not another attribute of one, so
it gets its own unmistakable mark in a scrollback of flat output. The model behind it — the two
sources, the `IMPACTING` registry, per-vCenter identity — is [`AGENTS.md`](../AGENTS.md) §8b.

**Today** — `render.shield_panel`, raised as `errors.Protected` and drawn by `render.print_error`;
`theme.SHIELD` / `theme.SHIELD_GLYPH`. Its TUI twin is `zcli_shield` in [`tui.md`](tui.md).

## `zcli_json`

**Structure** — The same answer as a payload: an array for a listing, an object for an
`info`, `sections` keyed by name.

**Displayed** — `--json` on any listing or `info`.

**Constraints** — Stable field names. `null` for genuinely unknown. An `env` field on every
row whenever a run spans more than one vCenter. **Nothing else on stdout** — no heading, no
count, no spinner, no warning. Renaming a field is a breaking change and belongs in the
changelog's Breaking section.

**A payload is built from values, never from what was printed.** This is the rule the
others follow from, and every one of them has been broken at least once:

- **No drawing.** No bar (`█░`), no glyph (`● ○ ✓ ✗ ↑`), no box-drawing, no `—` standing in
  for nothing — `null` is what a program reads. A percentage is a number, not a bar with a
  number after it.
- **One fact per field.** `"ports": "6400   6380 free"` is two numbers in a sentence;
  `{"ports": 6400, "ports_free": 6380}` is the same answer. Two spaces in a value means a
  column gap, which means a row that was drawn rather than built.
- **No `lines`.** A section whose rows carry their own identifier on screen becomes an
  *array of objects* in the payload — a portgroup, an uplink, a member datastore each with
  their fields — not a list of the strings that were about to be printed.
- **One type per field.** A build number that is `12448` from one object and `"12448"` from
  another is a field a script has to guess about; the payload picks one.
- **Units are named, in the official unit, and never converted — the payload tracks the
  vSphere API.** A `--json` payload is an automation input, so its job is to be *exactly*
  what vCenter returned and to be recognisable to anyone who knows the API. Three rules,
  together:
  1. **The value is vCenter's, in vCenter's unit** — bytes, MB, MHz, a count — never
     converted for readability. `memory_size_bytes` is `137433645056`, not `128`;
     `total_cpu_mhz` is `148464`, not `148`. There is **no GB, no GHz, no `"7 days"`** in a
     payload; a converted `size_gb` or a clock string is a value that was formatted for a
     human in the one place a human never reads.
  2. **The key is the source property, snake-cased, with the unit made explicit** where the
     property name does not already carry it — so a developer maps the field back to
     pyVmomi at a glance: `numCPU`→`num_cpu`, `memorySize`→`memory_size_bytes`,
     `guestMemoryUsage`→`guest_memory_usage_mb`, `configuredMemoryMB`→`configured_memory_mb`,
     `runtime.powerState`→`power_state`. A tool-invented name (`capacity`, `cpu`, `vcpu`) or
     a bare unit-less number is the failure this replaces.
  3. **A percentage or a duration a program should filter on is named and numeric** —
     `used_percent` is `40.9`, `uptime_seconds` is `617364` — and any conversion to `5d 3h`,
     `41%` bar, or `128 GB` happens **only in the display**, which is where a person is
     served and the one that rounds. The two surfaces diverge in units on purpose: the JSON
     is source-true, the screen is human.
- **A value is never truncated.** A payload is read by a program, so it carries the whole
  string every time — a full ISO name, every stranded datastore, a config blob to its last
  character. Truncation belongs to the display, which cuts a value only when the screen
  cannot hold it; the JSON has no width to run out of. The helpers that shorten a value for
  a column (`elide`, `preview`, `_one_line`) never touch a payload — the machine value is
  the raw one (`inspection.preview(value, width=0)` where a preview would otherwise apply).
- **Every page has a builder.** `pages.SECTION_DATA` maps a type to the function that
  builds its `sections` from collected values. A type missing from it falls back to the
  drawn rows — which scrapes the *display* text, truncation and all, into the payload — and
  is how three pages shipped with pictures in their payloads. Every registered type has a
  builder today; a new page type needs one before it has a `--json`.

**A command whose whole answer is the payload still reads its audience.** `config show`
printed three hundred lines of JSON at whoever ran it, on the reasoning that the
configuration is what it was asked for. It is — to `jq`. To a person the questions are
*which vCenters are registered*, *which is the default* and *has anything been changed*,
and they are four lines. So: **a summary in `zcli_section` on a terminal, the payload
unchanged when stdout is not one or when `--json` asks.** The pipe is the test, not a flag
somebody has to remember, and `config show | jq` reads exactly what it always read.

**Impact** — This is the API. Three fields changed in 0.3.0 and each needed a migration
note. A payload with a bar in it is a payload somebody parses with a regular expression.

**Today** — `render.print_list`, `pages.SECTION_DATA`, the `--json` paths in `cli/`; held by
`tests/test_json_contract.py` and `tests/test_parity.py::test_no_info_section_carries_a_drawing`.

## `zcli_log`

**Structure** — Time, level, module, message, on **stderr**, in the level's colour.

**Displayed** — Only when `-v` asks for it. One rung per `v`: `-v` errors, `-vv` info,
`-vvv` debug, `-vvvv` every call and its arguments; `-v 3` names a rung instead of counting
to it, and every spelling works before or after the subcommand. `-q` silences all of them.

**Constraints** —

- **Nothing without a `-v`.** The console sink started at `WARNING`, which let `ERROR`
  through, so a failed command printed itself twice: `ERROR cli exit 4 · not found: …` and
  then the `zcli_error` the renderer draws. The second one is the answer. The log is a
  diagnostic channel, and a channel that speaks when nobody opened it is noise sitting in
  the middle of the output somebody did ask for.
- **A default-level failure is `zcli_error`'s job, never this one's.** Anything an operator
  must act on is already drawn by the command — a host that did not mount is a red line in
  the mount report before it is a `WARNING`. That is what lets this default to silence, and
  it is the rule to check before adding a `log.warning` that is somebody's only clue.
- **The file sink is unaffected.** It always records `DEBUG`, so the run that has already
  failed does not have to be reproduced under `-v` to be reportable.
- The traceback belongs to `-vvv` and above. `-v` is a level, not a debugger.
- **A run says when it started and what it cost.** `started 2026-08-26 21:39:29.831742` to
  the microsecond among the opening lines, and `total 1.148s · 73 round trips, 911ms on the
  wire · slowest RetrievePropertiesEx 60ms` as the **last** line written — after the
  sessions have been logged out, so it measures a run that has finished. Both halves or
  neither: a wall-clock figure on its own sends people to profile the tool when most of it
  was vCenter answering. `-vvvv` adds the whole span table under it, because thirty rows is
  a report and not a log line — and it goes one record per row, because the prefix belongs
  to a record and a table that starts in column zero under a stream that does not is a
  table nobody reads.

**Impact** — This is the difference between output and exhaust. The ladder is also the
only thing that makes `-v` predictable enough to type without thinking: two spellings of
one flag that disagree about where they may be written — `ls -v` worked, `ls -vv` was
"No such option" — is a flag nobody trusts.

**Today** — `log.LEVELS`, `log.console_level`, `cli.strip_verbosity`,
`telemetry.start_run` / `finish_run`.

---

## `host esxcli` — the one passthrough

**Structure** — Four forms, and none of them is a `zcli_*` shape, because the output is
esxcli's own and not the tool's:

- a **browse heading** — the top-level namespaces, or what one namespace holds — printed
  when the command stops short of a verb, the way the host's own `esxcli` lists them;
- a **passthrough table** — a `get`/`list` result laid out to fit the terminal, esxcli's
  own mixed-case field names as the header, with a block per record where a row would not fit;
- a **dry-run plan** — `would run esxcli …` and the host(s) it would run on, and nothing sent;
- a **refusal** — the ordinary `zcli_error`, for a change named against more than one host,
  or an option name that is not one.

**Displayed** — Whenever a `host esxcli` command runs. `--json` replaces the whole of it with
the parsed result, as everywhere else.

**Constraints** —

- **The output is esxcli's, deliberately.** This is the one command whose answer is another
  tool's, reached over the SOAP API instead of an ssh session — so it mirrors what the
  host's own shell prints rather than restyling it into `zcli_section`/`zcli_table`. It does
  not go through `pageview` and it is not a section of `host info`: making it one would be
  pretending the tool owns an output it is only relaying.
- **Read versus change is an allow-list, the same one the capture tool uses.** `get` and
  `list` read and may fan out over a cluster; every other verb changes the host, is confirmed
  first, and may name only one — `esxcli.is_read`. An unknown verb is the one to be careful
  with, which is why it is an allow-list of the safe pair and not a block-list of the rest.
- **`--dry-run` stops before the host** for a read as much as a change, and a cluster change
  is refused before the plan, not after — the guard runs first.
- **Widths are measured, never guessed.** A table that does not fit falls back to a block per
  record rather than truncating a value — the fault this project has fixed in its own columns
  more than once.

**Impact** — A shell on the host without opening one, and the audit that goes with it. The
line held is that a passthrough looks like a passthrough: an operator reading it should see
what `esxcli` said, not a paraphrase that might have dropped the field that mattered.

**Today** — `host_cmds.host_esxcli`, `esxcli.run` / `is_read` / `command_tree`,
`host_cmds._esxcli_table` / `_esxcli_browse` / `_esxcli_dry_run`.

---

## `vsan` — the cluster's storage, from a second endpoint

**Structure** — Four read verbs, each a `zcli_section`/`zcli_table` over one cluster:
`health` (the Skyline rollup — overall, then a colour per check group, and a **NEEDS
ATTENTION** block naming every non-green check under its group with vCenter's reason, because
a colour with no finding is not something an operator can act on), `capacity` (a fullness
bar, what is **physically on disk** after dedup and compression and what those two **saved**,
and the **breakdown by object type** — vdisk, namespace, swap, overheads — biggest first, the
reading a bare "used" hides), `resync` (objects and bytes still rebuilding, or "none"),
`disks` (a **tree**, host to disk group or storage pool to disk, each disk with a coloured
status mark, its tier and size, and a footer naming the architecture — the shape a flat list
could not show: which cache disk fronts which capacity disks, and which group a failure takes
down).
Health colours come from `theme.state_colour`; the full-datastore percentage is coloured by
the same thresholds a datastore uses. `--json` throughout.

**Displayed** — On demand, named or on the one vSAN cluster a lab has. The same summary —
health, capacity, resync, disk count — is also a **VSAN section on the cluster page and in
`cluster info`**, drawn from one `pageview.vsan_cluster_rows` so the two surfaces cannot
drift. That section appears only when the vSAN service answers: a cluster not running vSAN,
or a page read from a fixture with no live service, grows no section rather than an error
row — `vsan health` is where a genuinely unreachable service is reported in full.

**Constraints** —

- **The VMODL version is negotiated, never defaulted.** `GetVsanVcMos` binds a fixed
  version and a method added in a later release then reads as `MethodNotFound`; `vsan._mos`
  asks the endpoint what it speaks, so the same code reaches vSAN 7.0u3 through 9.x, on OSA
  and ESA alike — the point of a retroactive API.
- **A managed object is unwrapped before it is sent.** The detail pages hold a `Cached`
  proxy and pyVmomi refuses one as a call argument, so `vsan._require_vsan` unwraps at the
  edge, once.
- **Architecture is read from the disks, not a container.** An OSA host answers with an
  empty `storagePools` list beside its real disk groups; keying off that container's
  presence read a pure-OSA cluster as `mixed`, so the architecture is set from where disks
  actually came — caught only because it was validated against a real OSA cluster.

**Impact** — The storage half of a cluster's health at a glance and as a scriptable read:
the one first-class window on vSAN, where `host esxcli` could only relay it raw.

**Today** — `vsan_cmds`, `zcli_vsphere.vsan` (`health`/`capacity`/`resync`/`disks`),
`pageview.vsan_cluster_rows`, tested offline against anonymised OSA and ESA captures.

---

## `env report` — the whole environment at a glance

**Structure** — A `zcli_env_head` and a counts line, then four named sections, and
**NEEDS ATTENTION** last so the reader ends on what to act on:

- **COMPUTE** — a tree rooted at the **vCenter** (a *label*, not a load: its clusters are
  separate resource pools and summing them is not a reading that means anything), with
  clusters and their **hosts** below it (the shared `render.tree_prefixes` stems), each row
  carrying its **object-type icon** (`objects.marker`, for a person; a script reads `--json`).
  Each cluster and host draws three bars — **cpu, memory consumed and memory active**, the gap
  between the last two being the reclaimable memory — then a host's **TPS-shared memory**
  (`shr`, from `mem.shared`, shown once it reaches a gigabyte) and a cluster's **VM count and
  cpu/memory consolidation ratios** (vCPU:pCPU and allocated:physical memory). The absolute
  GHz and GB are not on the line — each bar's percentage carries its number, and the totals
  are one `host`/`cluster info` away.
- **STORAGE** — datastores **grouped by kind** (vSAN, NFS, shared VMFS for the iSCSI/FC LUNs,
  local VMFS), fullest first within each, with the **storage consolidation** beside each — an
  `overcommit` ratio of provisioned (used + thin-provisioning headroom) over capacity,
  coloured once the thin disks could outgrow the datastore, which is the catastrophic case.
- **NETWORKS** — the busiest **portgroups**, ranked by the **VMs connected** to each, a bar
  for the relative count; the tail past `NETWORK_LIMIT` is one "and N more" line.
- **NEEDS ATTENTION** — a `zcli_table`,
  severity, kind, subject, reason — of everything not nominal. The
bars are `zcli_bar` lines sized to the terminal and to the F10 bar-width setting through
`theme.bar_cells`, the same as every detail page — not a constant. It reads
what the per-object commands read — `metrics.all_alarms`, host connection state, `vsan.health`
attention, datastore and `metrics.cluster_metrics` load, `storage.snapshots_across`,
`metrics.recent_tasks` — and composes them; it is not a second source of truth. `--json`
returns the whole overview as a document — a single object for one environment, an array for
several — with counts, `attention[]`, and `usage` in the API's units (bytes, MHz, MB).

**Displayed** — On demand under `env`. The current environment by default; `-e a,b` or the
global `--all-envs` widen it, each environment gathered in turn behind a `render.working`
spinner that names the section it is reading, because the pass makes many round trips and a
still cursor reads as a hang. Silent under `--json`, like every spinner.

**Constraints** —

- **Every finding carries its reason.** A `report.Finding` is never a bare colour — it names
  the subject and the reason, the estate-wide application of the not-nominal rule in
  `design/README.md`. A datastore over 85% is a warning and over 95% a critical; a snapshot
  past **15 days** is named individually **with its age and size** (critical past 30), and in
  the display those two figures are **coloured by how bad they are** — a year-old 300 GB redo
  log reads worse than the fortnight-old one beside it — while the 7–15 day ones are one line
  so a lab of stale snapshots does not bury the year-old one.
- **One environment down is a line, not the end.** A vCenter that refuses is an unreachable
  row with the reason beside it; the others still report.
- **A section the vCenter will not answer is missing, not fatal.** Each read is guarded, so a
  counter a cluster cannot serve drops its section rather than the report.

**Impact** — The one command that answers "how is everything?" — a morning glance, or the
`--json` a dashboard or a cron consumes — without opening the client per object.

**Today** — `report_cmds`, `zcli_vsphere.report` (`overview`), tested offline against the
demo estate.

## `protected` — the list you curate

**Structure** — A top-level group, because a protected object is no longer only a VM. It reads
and edits the **declared** half of the guard; the recognised half is automatic and appears in
`list` but cannot be added or removed.

```
protected list [--type T] [--all-envs]
protected add <ref> [--verbs "off, rm"] [--note "..."] [--all-envs]
protected rm  <ref> [--all-envs]
```

`add` renders the `zcli_shield` panel confirming what is now off-limits; `list` is an audit table
with recognised and declared rows side by side, each carrying its **source**, the verbs it
refuses, and a note or the date it was added.

```sh
# The bastion nobody should power off or delete by reflex — off-limits, whole.
zcli-vsphere protected add jump-01

# The host that runs this vCenter: never enter maintenance or reboot it from here.
zcli-vsphere protected add esxi11.zcli-qa.zpod.io --note "runs the mgmt vCenter"

# A production DB under change control: reconfigure it, but never power off or destroy. (v2)
zcli-vsphere protected add db-prod-01 --verbs "off, rm" --note "PCI scope — CAB only"

# Protect a whole set at setup time — a glob, because adding endangers nothing.
zcli-vsphere protected add 'infra-*'

# The mgmt portgroup exists in every VCF env — one command, one honest entry per vCenter.
zcli-vsphere protected add mgmt-vds01-pg-vm-mgmt --all-envs

zcli-vsphere protected list                 # what will be refused, and why
zcli-vsphere protected rm jump-01           # the deliberate way to lift protection
```

**Displayed** — On demand under `protected`. `vm protected` stays as a thin alias for
`protected list --type vm`, so nothing a script types breaks.

**Constraints** —

- **`<ref>` resolves the way every command's does** (`inventory.resolve` — name, path, moref or a
  glob). A glob is allowed here, and `add` reports each object it protected, because adding
  endangers nothing — the destructive-verb rule against `--all` does not apply to a verb that
  destroys nothing.
- **`add` on something already recognised is refused as redundant, by name** — you cannot
  "protect" the vCenter the tool already protects, and the message says so rather than storing a
  duplicate. `rm` touches only the declared list; it can never lift a recognised protection.
- **Identity is per vCenter.** `--all-envs` writes one entry per vCenter a ref matched, each keyed
  by that vCenter's `instanceUuid`; the audit groups by vCenter and names the alias each is reached
  through, so a shared name reads as the several distinct objects it is.

**Impact** — Protection stops being a fixed list of vendor appliances and becomes something an
operator curates for their own estate — the jump host, the DB under change control, the datastore
the cluster leans on — in the same identity-first, both-surfaces, hard-to-regret shape as every
other guard here. The full model is [`AGENTS.md`](../AGENTS.md) §8b.

**Today** — `cli/protected_cmds.py`; the guard in `ops.py` (`IMPACTING`, `protection_of`,
`refuse_if_protected` / `refuse_protected_rows`).

---

## `cluster vsphere-ha` — the one live view

**Structure** — Four verbs on a cluster's HA: `info` reads it — the switch, its policy, the
advanced `das.*` options an admin set, the heartbeat datastores HA actually chose (from
`RetrieveDasAdvancedRuntimeInfo`, because a default cluster picks a couple automatically and
the manual list is empty), and each host's elected role — while `enable`/`disable` flip the
switch and `reset` is disable-then-enable. `enable`, `disable` and `reset` draw the one thing
the rest of the CLI does not — a **redrawing table**, updated in place as the reconfigure runs
and the hosts re-elect a master. It **is** `cluster list --tree`: the exact same columns, drawn
through the same `render.table` and the cluster's `objects.CLUSTER` type, with only the HA cell
going live. The cluster cell spins `enabling` / `disabling` then settles to `on` / `off`; a
host cell spins `electing` (or `clearing` on a disable) then settles to `* primary` /
`- secondary` — the same marks the listing draws, from the same `dasHostState`.

```
  NAME                           HOSTS       CPU        MEM  DRS   HA           EVC   VMS  UPTIME
  mgmt-domain-cl01                   3   148 GHz   384.0 GB  full  ⠹ enabling   —      18
     ├─ esxi11.zcli-qa.zpod.io            49 GHz   128.0 GB        ⠹ electing               7  13 days
     ├─ esxi12.zcli-qa.zpod.io            49 GHz   128.0 GB        ⠹ electing               4  13 days
     └─ esxi13.zcli-qa.zpod.io            49 GHz   128.0 GB        * primary                7  13 days
```

**Displayed** — On a real terminal, for the mutating verbs. Off a terminal — a pipe,
`--json`, `--quiet` — the redrawing table would be a corrupted payload or a screenful of
repeated frames, so the steps run headless and the settled state is stated once: the JSON
document, one final table, or nothing under `--quiet`, the same rule `zcli_progress` follows.

**Constraints** —

- **Only the switch changes.** `enable`/`disable` reconfigure with `modify=True` setting one
  field, so every other HA parameter — admission control, host and VM monitoring, the
  failover policy — is left as it was. `reset` re-runs configuration without changing any of
  them, which is the whole reason it exists rather than the operator toggling by hand.
- **Each step waits for the task and the election.** "Done" is the reconfigure task
  finished and the hosts settled — a master elected and the rest reporting to it on enable,
  no agent left on disable — polled off `dasHostState`, disconnected and in-maintenance hosts
  excepted, with a timeout so a partitioned host cannot hang it forever. A reset that returned
  mid-election would be the lie this avoids.
- **Disable and reset are guarded like every impacting verb.** They confirm (with `-y` to
  skip and `--dry-run` to rehearse), and they are refused for a cluster on the `protected`
  list — `cluster` is in the `IMPACTING` registry. `enable` is additive and `info` a read, so
  neither confirms.
- **The confirmation states the vSAN case.** vSAN — OSA or ESA — relies on HA to restart a
  failed host's VMs, and on a vSAN cluster HA heartbeats over the vSAN network. Disabling HA
  is supported for a scoped maintenance step, but the storage's failure response is HA's, so
  the confirmation (and `info`, when HA is already off) says so rather than letting an
  operator drop it unaware.

**Impact** — The tool grew a live, redrawing view for the one operation whose *point* is
watching it happen: HA off, the hosts scrambling, a master re-elected. The reads underneath
it are the same the cluster page and `cluster list` draw, so what the live table settles to is
what the listing shows next.

**Today** — `cli/ha_cmds.py` (`_LIVE_SPEC` and `_paint`, which redraw `cluster list`'s own
`render.table`; the `_settled` predicate); the reconfigure in `ops.py` (`start_cluster_ha`,
`set_cluster_ha`, `cluster_ha_enabled`); the model for the guard is [`AGENTS.md`](../AGENTS.md)
§8b.

---

## Colour, and when there is none

`--no-color` strips colour and keeps everything else — glyphs, bars, alignment. `--no-icons`
replaces Nerd Font type markers with three coloured letters, and leaves colour alone. The
two are separate flags because they answer different questions: what your terminal's palette
can do, and what its font has.

**Colour is never the only carrier of meaning.** Power state is a glyph and a colour. An
available update is `↑`, not a coloured dot. Everything above still reads correctly through
`| cat`.

**A value's colour belongs to the value, not to the command that prints it.** The palette
carries a role per kind of thing and every surface reads it from there:

| value | role | where it is decided |
|---|---|---|
| MAC address | `MAC` | `hostview` |
| IP address | `IP` | `hostview` |
| MTU | `AMBER`, with the word `mtu` muted beside it | `hostview.mtu_text` |
| VLAN id | `VIOLET` — a trunk range `BLUE`, none muted, `mixed` orange | `objects.pg_vlan_style` |
| version / build | `VERSION` | `lifecycle`, `objects` |
| power, health, connection state | `theme.state_colour` | `theme` |
| HA role — `*` primary, `-` secondary, `!` neither | `AMBER` · `VIOLET` · `ORANGE` | `objects.HA_ROLES`, `objects.HA_INK` |
| an environment's name — anywhere it appears | `theme.ENV` | `render.table`'s ENV column, `env_cmds`, `across` |
| a moref | `theme.MOREF` | `render`, `find`, `inspect`, the TUI's identity bar |
| a device or adapter — `vmk1`, `vmhba64` | `theme.DEVICE` | `hostview`, `ds_cmds`, `mount` |
| a throughput figure | `theme.RATE` | `pageview` |
| a storage protocol | `theme.PROTOCOL` | `ds_cmds`, `mount`, `hostview` |
| a datastore's name, written out | `theme.DATASTORE_NAME` | `pageview`, `detail`, `xvmotion` |
| a portgroup, and what kind it is | `theme.PORTGROUP`, `theme.PORTGROUP_KIND` | `objects.pg_kind_style` |
| an available update — the `↑` | `theme.UPDATE` | `objects`, `lifecycle_cmds`, `envs` |
| free space on a datastore | `theme.FREE_SPACE` | `pageview`, `svmotion`, `blocks` |
| a timestamp or an age | `theme.AGE` | everywhere one is drawn |
| an alarm's severity | `theme.SEVERITY` | `panes.severity_colour`, `alarm_cmds` |
| a log level | `theme.LOG_LEVEL` | `logs.level_colour`, the file sink |
| a task's state | `theme.TASK_STATE` | `panes.task_colour`, `ops_cmds` |

A new page that prints one of these calls the same function. Two of them — the switch pages
— printed an MTU and a VLAN as ordinary text, which is how the rule came to be written down
rather than merely followed.

**An environment is amber, everywhere.** The ENV column of a listing, the name in
`env list`, the heading over each table in `cluster list --tree`, the name in a fan-out's
"nothing matched" line. It had been `info` in the column and amber in `env list`, which is
two answers to *what colour is a vCenter*, noticed by a reader rather than by a test. Amber
is right rather than arbitrary: the palette's word for it is **values you set**, and `-e`
is the flag that sets this one. Bold, not a second colour, is what says *default*.

**Name the thing, not the hue.** `theme.py` holds two kinds of name: a *palette* role —
what a colour is, `AMBER`, `CYAN` — and a *semantic* role — what a thing is, `theme.MOREF`,
`theme.FREE_SPACE`. **A call site names the thing.** `style=theme.CYAN` on a moref is a
decision made in a render function, which is a decision the next render function makes
differently; `style=theme.MOREF` is the same decision made once, in the one file that can
be read end to end. Both palettes derive from the same table, so a light-theme answer comes
for free, and re-tuning the whole app is editing one block.

A role exists even where the answer is "ordinary text": `theme.PORTGROUP` is `INK` today,
and giving it a hue later is one line rather than an archaeology exercise. An audit found
the same value drawn two ways in fifteen places before this block existed — a warning
orange on one surface and amber on the other, a moref muted here and cyan there, an
available update green in three files and orange in two.

**And a value that is already drawn somewhere is drawn the same way in the second place.**
The HA role is the worked example. The cluster page's per-host table has always marked the
master `*` in amber and the rest `-` in violet, with `!` in orange for a host HA cannot
account for — a colour that reads as a category rather than a warning for the ordinary
case, and a warning colour for the one row worth stopping at. When `cluster list --tree`
grew the same fact it started with its own table and its own greens, which is two answers
to *what does `*` mean* one release apart. There is one `HA_ROLES`, one `HA_INK`, in
`objects.py` beside the marks they colour, and both surfaces read them. Before adding a
value to a listing, look for it on a page — and before adding it to a page, look for it in
a listing.
