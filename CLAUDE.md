# CLAUDE.md

**Read [AGENTS.md](AGENTS.md) first.** It is the working guide for this repository — what
is generated and must be regenerated, why a failing parity test usually means "run a
generator" rather than "change the code", the testing tiers, the style, and the decisions
that are deliberate rather than unfinished. It applies here in full and is not repeated
below; a thing written twice disagrees with itself by the next release.

What follows is the Claude-specific part.

## Exploring this repository

Two checks are worth running before an edit lands, in a repository this generated: find
what imports a name in `tools/` before renaming it, and find every caller of a shared
helper before changing it, because the website, the build book and the README all read
from the same few modules.

Whatever you navigate with — ordinary search is fine — say which you used, rather than
implying an index that was not consulted.

## The five release-time rules are not yours to relax

They are described in [AGENTS.md §4](AGENTS.md). Restated here only because the pressure to
weaken one always arrives mid-task, framed as a small simplification:

- The drift check runs from `tests/conftest.py` on **every** session. Do not make it opt-in,
  do not make it fail the suite, and do not remove the plugin to quieten a run —
  `ZCLI_NO_SVG_DRIFT=1` exists for that and is honest about it.
- Release notes are **read from** `CHANGELOG.md`. Never write them a second time, and never
  let publishing create a tag.
- The agent skill is **generated**. Never hand-edit `SKILL.md` at the repository root;
  change `tools/agent_skill.py` and re-run it.
- The `--json` payloads in `tests/__json__/` are **recorded**, not written. Change what a
  command prints and `tools/json_shots.py` rewrites them; the diff is the review. A key
  that disappears or changes type fails the suite against the last release, and the fix is
  the change, not the recording.
- The call budget in `tests/__calls__/` is **recorded** the same way, by
  `tools/call_shots.py`. A command that asks more questions than at the last release
  fails the suite unless the rise is declared with a reason in
  `tests/test_call_budget.py` — never silence the failure by editing the recording.

`tests/test_release.py` fails if any of that wiring is removed. If a change of yours makes
one of those tests fail, fix the change.

## The look and feel is not yours to redesign

[`design/README.md`](design/README.md) is the spec, with [`design/tui.md`](design/tui.md)
and [`design/cli.md`](design/cli.md) naming every part of the UI — a wireframe each, and a
section on structure, when it is shown, its constraints and its impact. The key rules live
in [`design/tui.md` §The keys](design/tui.md), because the CLI is typed, not bound. Read
them before adding a pane, a widget, a CLI section, a key or a colour, and use those names
when you describe what you changed.

The failure mode is not somebody deciding to redesign the app. It is reaching for a
`Checkbox` mid-task, not styling it because the task was about something else, and shipping
one pane in Textual's theme. That has happened three times. **A widget type gets a rule on
its bare type in `style.tcss` before it goes on screen**, and colours come from
`theme.py` — never a literal hex.

**The design files are one person's taste, applied on purpose.** Read them as the
authority, not as suggestions: do not adjust a rule to your own preference and do not split
the difference. If a task seems to need a shape `design/` does not describe, say so and ask.
Do not invent a fourth kind of pane.

## Before saying something is done

`uv run pytest` and `uv run ruff check zcli_vsphere tests tools`, both green, with the
generated artifacts rebuilt. The suite takes about a minute: `-n auto` is in
`addopts`, so that is what a bare `uv run pytest` does — six workers on this machine.
`-n 0` puts it back on one core, which is worth it for a single file (2.2s against 0.6s)
and when two tracebacks interleave. Run it rather than reasoning about whether it would
pass. Report what actually happened — a
skipped step named is worth more than a summary that implies it ran.
