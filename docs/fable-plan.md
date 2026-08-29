# The Fable plan — one reference, one ledger, fewer round trips

Hand-written, like the `wip-*.md` session notes and under the same rule: nothing generates
it, nothing reads it, and each section is deleted once the work it describes has landed.
Written 2026-08-29 against 0.3.10.

**The problem, as stated:** keeping the app consistent is a struggle, and the ask is a
reference an agent can actually follow — for the look and feel, for the shortcuts, for
every guardrail — plus proof that every feature is tested, documented and captured, and a
way to make performance work honest: measure, change, and show the output did not move
while the round trips did.

**The thesis this plan commits to:** consistency does not come from writing more prose at
the agent. This repository already knows its own answer — §3 of AGENTS.md: *a rule is a
tool, the tool is wired into something that always runs, and a test fails if the wiring is
removed.* Every workstream below is that pattern applied to a place it has not reached
yet. Where a document exists, a guard makes it unable to lie; where a guard exists, a
document says what right looks like; and the agent's instruction is always "run the tool",
never "remember the rule". `docs/shortcuts.md` is the cautionary tale throughout: it
opened with "checked against the code", drifted within weeks, and was deleted in this
session — because it was the one reference with no test underneath it.

---

> **Progress trace** (branch `fable-plan-implementation`, updated as workstreams land):
> - **A — landed** in `adf97bf2`. `design/keys.md` written; deriver at `tools/keymap.py`
>   (the conflict guard's gesture map and exception list moved there, one source);
>   `test_context_keys_are_written_down_in_both_places` holds doc and code together;
>   design guide numbers the file as K-nn. Decision: the guard keeps its screens-only
>   scope — the app's own bindings are toggles (`?`, `F10`, `F12` close what they open),
>   one idea wearing two action names.
> - **B — landed** in `460456c8`. `docs/website/keys.html` generated from the deriver;
>   parity test `test_the_keys_page_lists_exactly_what_the_app_binds`. Decision: the page
>   is in ONE_SURFACE_ONLY — the keyboard is the TUI's subject; no CLI help capture was
>   invented for symmetry.
> - **C — landed** in `3fc29bb5`. `tools/rules.py` → `docs/rules.html`;
>   `tests/test_rules.py` holds both directions; fifteen guards got `Holds:` lines.
>   Decision: design/README's table stays hand-written source with a parity check,
>   rather than becoming generated output.
> - **G1–G2 — landed** in `423c6ae3`. `tools/call_shots.py` → `tests/__calls__/`,
>   `tools/call_drift.py` reported on every run, rise fails via
>   `tests/test_call_budget.py`. Decision: the recorder counts the funnels both session
>   types share (`cached` / `collect` / `collect_for` / `prefetch`) — the demo serves
>   cached rows without a wire, so wire-level truth including direct attribute reads is
>   the live probe's half, and the docstrings say so. First finding: `ls --tree` asks
>   370 questions.
> - **E — landed** in `9bfd6ea8`. `tools/coverage_ledger.py` +
>   `tests/test_coverage_ledger.py`: 27 commands excused with reasons (two marked as
>   debt, not decision), four template-pane dispatches named as gaps. Decision: the
>   matcher errs toward false negatives and the ledger excludes itself from the source
>   it matches. E3 (sections on both surfaces) was already held by the pageview parity
>   suite — no duplicate guard invented.
> - **F — landed** in `6da551e6`. `test_every_command_appears_on_its_chapter_page`
>   (already true; now guarded) and `docs/wip-ds-rm-plan-capture.md` for the pinned
>   capture debt.
> - **G3–G5 — landed** in `92c8c126` (view cache), `24c7883f` (collect_many + primed
>   walks), `2970ad70` (shared prefetch table + one-trip logout), probe in
>   `tools/perf_probe.py`. Against the 0.3.10 baseline on `zcli-qa`: `find`/`related`/
>   `ls` **73 → 27 round trips** (wire 1314→610 / 1468→565 / 1305→612 ms), `vm info`
>   **38 → 16** (822→443 ms), `host info` 40 → 25, listings roughly halved — payloads,
>   pixels and budgets byte-identical at every step. Decisions: prime refuses sessions
>   that do not declare a wire (absent means no); G-b's remaining 27 are the per-type
>   `_finish` enrichments and the path index, left for a future pass with the budget
>   watching. Three commits are unsigned — the 1Password agent was locked; re-sign
>   before merging.

## A · The key model gets its catalogue — `design/keys.md`

The four-kinds model (navigation / global / catalog CRUD / operations behind `x`) survives
only as a summary in `design/README.md §Keys` and in the head of whoever wrote it. The
catalogue that named every binding was `docs/shortcuts.md`, and it died of being
hand-written in a folder nothing checks.

1. **Write `design/keys.md`** as the fourth design file, same shape as `tui.md` and
   `cli.md`: the four kinds, one section each, and for every *rule* a name — why `x` is
   the only door to operations, why nothing irreversible sits on a bare letter, why a
   footer says `c disconnect` and never `c toggle`. Rules and reasons only — **no binding
   tables.** The moment the file lists `F9 view options` it is claiming currency, and
   hand-written currency is the disease this plan exists to cure.
2. **Derive the binding table from the app.** A `tools/` function (next to what
   `test_no_key_means_two_different_things` already walks) that yields every surface's
   bindings — key, action, kind, shown-in-footer — from the running app. One deriver,
   three consumers (below), zero hand-written key lists anywhere.
3. **Guard the catalogue.** `test_keys_catalogue_matches_the_app` (in
   `test_tui_contract.py`, beside the existing key guards): every *kind* and *rule*
   `design/keys.md` names must hold against the derived table — a bare letter reaching an
   operation, a context pair missing its documented reason, a global key bound differently
   on one surface, each fails with the design section named in the message.
4. **`tools/design_guide.py` learns the fourth file**, so the numbered one-page view and
   `docs/design.html` carry it.

**Done when:** `design/keys.md` exists, the deriver has a test of its own, and deleting a
binding or adding a conflicting one fails the suite with a message that names the section
of `design/keys.md` it violates.

## B · The website explains the shortcuts — generated, never written

1. **A keys page in `tools/site_data.py`**, built from the same deriver: the four-kinds
   explanation (read from `design/keys.md`'s prose), then the derived table per surface,
   then the context-key exceptions with their reasons. `tools/build_site.py` renders it
   like every other page.
2. **Parity guard:** `test_parity.py` gains
   `test_the_keys_page_lists_exactly_what_the_app_binds` — the page is regenerated or the
   suite fails, the same contract the README command table lives under.
3. The help overlay (`?`), the footer hints and this page now have one upstream. A key
   renamed in code changes all three in one regeneration, or a test says which generator
   to run.

**Done when:** the website has a shortcuts page whose every row is derived, and a key
change that skips `tools/build_site.py` fails parity by name.

## C · The rule ledger — every guardrail written down *and* held by a test

The guardrails exist but the inventory of them lives in four places: `design/README.md`'s
"What holds this up" table (8 rows), AGENTS.md §4's release rules, §3b's config-write
guards, and a dozen guard tests nothing lists. An agent that wants "every rule this
application has" today has to grep for it — this workstream makes the index generated.

1. **`tools/rules.py`** walks the suite for guard tests — the `test_no_*`, `test_every_*`,
   `test_a_*_never_*` families — and pairs each with the document section that states its
   rule, read from a `Holds:` line in the test's docstring (add the line where missing;
   the docstrings already say this in prose). Output: a "rules" section of the build book
   or its own `docs/rules.html` — rule → where written → test that holds it → what
   happened the day it was missing (the build book already has the incident half).
2. **Two-directional guard**, `test_release.py` style: a rule named in `design/` or
   AGENTS.md §4/§3b with no `Holds:` test fails ("written but not held"); a guard test
   with no home in a document is listed as "held but unwritten" in the generated page —
   report, not failure, since a guard can precede its prose.
3. **`design/README.md`'s table becomes generated output** of the same tool (it is the
   one table in `design/` that restates what tests already know), or gains a parity check
   against it — whichever keeps `design/` hand-written source. Decide when writing;
   leaning: parity check, because `design/` files being source is a load-bearing property.

**Done when:** one generated page lists every rule with its test, and un-wiring either
side is a suite failure.

## D · Agent alignment — the wiring, not more prose

What CLAUDE.md and AGENTS.md already do is right; this adds the missing mechanics rather
than paragraphs:

1. **Failure messages name the reference.** Sweep the guard tests so every failure states
   the design file and section the way `test_parity.py` failures name the generator to
   run. "The box at the top costs a round trip every time" applies to test output too —
   an agent that reads `violates design/keys.md §Operations` fixes the right thing on the
   first try.
2. **AGENTS.md §1's table gains the new generators** (`design_guide` already there;
   `rules.py`, the keys deriver, the calls recorder from F) so "if you change X, run Y"
   stays the one lookup an agent needs.
3. **The definition of done stays in one place** — `design/README.md §Adding something` —
   and C's ledger makes it checkable. No second checklist file: a thing written twice
   disagrees with itself by the next release.

## E · Coverage ledgers — every feature provably exercised, or its skip says why

The pattern is built (`tests/commands.py` derives the tree, `SKIP` entries carry reasons,
`NOT_RUN` in `test_documented_commands.py` the same, and 0.3.9/0.3.10 drove "fifteen
commands nothing ran" down to six). What remains is finishing the sweep and giving the
TUI the same ledger the CLI has.

1. **CLI:** shrink the live-tier remainder — each of the six either gets a run or a
   ledger entry saying why not, in the file, with the reason. Zero silent gaps.
2. **TUI actions:** the panes have snapshots (guarded) but *actions* have no ledger. Add
   one: derive every action the actions pane offers (the `x` pane is a registry already)
   plus every bound key action; a pytest plugin (shape of `tools/count_plugin.py`)
   records which are invoked during the suite; a guard fails on an action nothing drove,
   with a `SKIP`-with-reason escape. This is `tests/commands.py` for the other surface.
3. **Sections:** every `info -s <section>` on every type is swept
   (`test_every_type_can_be_asked_for_each_of_its_sections` exists) — extend the same
   sweep to assert each section also renders on the TUI page via the shared `pageview`
   builders, which is the two-surfaces argument made mechanical.
4. **Mutating tier:** the lab sweep from 0e4b1e5f is the ledger; keep it closed under the
   same rule — a new mutating command with no live test and no reasoned skip fails.

**Done when:** both surfaces have a derived inventory of things-a-person-can-do, and every
entry is either exercised by the suite or carries a reason in a ledger a test reads.

## F · Docs, captures, website — the generation loop closed

Mostly built: parity walks every documented line, `test_documented_commands.py` runs
them, every command group sits on exactly one reference page, README pictures must match
their sources, release highlights must name real pictures. Remaining:

1. **Per-command presence:** a guard that every visible leaf command appears on its
   group's reference page with at least one runnable example (parity checks lines that
   exist; this checks existence).
2. **The `ds-rm-plan` debt** gets its `docs/wip-*.md` note (the lab needs an empty NFS
   datastore before the capture can be retaken — owner's call, currently recorded only in
   a commit message).
3. **Capture pipeline stays two-tier and honest:** `json_shots` (hermetic, every run) and
   `cli_shots`/`readme_shots` (lab, release-time), with the keys page from B entering the
   same parity net. No new mechanism needed — B and E feed this one.

## G · Performance — instrument, baseline, optimize, prove

The suspicion: some features make many small SOAP calls where one wider
`RetrievePropertiesEx` would do. The instruments to test that suspicion mostly exist —
`telemetry.py` spans nest and aggregate count/total/worst per name,
`instrument_stub` times every SOAP method on the live stub, pages log their span summary
on every open, and `soap.RetrievePropertiesEx` TRACE lines carry the arguments. What is
missing is a *recorded baseline* to diff against, which is exactly what `json_shots` and
`svg_drift` already are for payloads and pixels. So: a third drift report.

1. **The calls recorder — `tools/call_shots.py`.** Runs every read-only command (the
   `json_shots` walk) against the recorded estate and writes
   `tests/__calls__/calls.json`: per command, the count of `session.collect` /
   `collect_for` calls, objects touched, and properties requested. The demo estate is
   deterministic, so the numbers are exact. Note from a probe run while planning: the
   funnel needs care — `vm list` primes through cached views and showed zero `collect`
   calls at the session surface, so the recorder must count at the funnels
   `vsphere.Session` actually owns (`collect`, `collect_for`, the container-view
   trio) *and* assert the demo estate exercises them the way a live session does. That
   assertion is itself a guard worth having: a code path the demo cannot count is a code
   path the suite cannot see.
2. **`tools/call_drift.py`**, reported beside the screenshot and JSON drift on every run
   (the plugin already prints three sections; this is the fourth). A count that *rose*
   since the last release fails — a regression in round trips is a break the way a
   vanished JSON key is — and a count that fell is ordinary work whose diff is the
   review.
3. **The live probe — `tools/perf_probe.py <env>`.** A scripted pass over the expensive
   surfaces against the lab: prime, the heavy pages (host, cluster, VM with snapshots,
   datastore with files), the heavy commands. Dumps the span registry — including
   per-SOAP-method `soap.*` counts and worst-cases — as JSON with the estate name and
   version stamped. Two files diff into a before/after table. This is the instrument for
   *time*; the calls recorder is the instrument for *count*; both exist so an
   optimization argues from numbers on both sides.
4. **Baseline, then analyze — and the first pass is already run.** Twelve read-only
   commands were probed against `zcli-qa` on 2026-08-29 (a throwaway runner in the job's
   tmp dir; productizing it *is* `perf_probe.py`), spans from the instrumented stub:

   | command | round trips | wire |
   | --- | --- | --- |
   | `find cloud` | **73** | 1237 ms |
   | `datastore info <vsan>` | 42 | 1152 ms |
   | `host info <esxi>` | 40 | 1123 ms |
   | `vm info <vm>` | 38 | 794 ms |
   | `network list` | 24 | 396 ms |
   | `datastore list` / `cluster list` | 15 | ~230 ms |
   | `vm list` / `host list` | 12 | ~200 ms |

   Four findings, each a named optimization rather than a hypothesis:

   - **G-a · The container-view trio taxes every collect.** Each `Session.collect` spends
     three round trips — `CreateContainerView` + `RetrievePropertiesEx` + `Destroy` —
     where one would do if the view were kept for the session (or the connection) instead
     of built and torn down per call. `find cloud` is 23 collects, so 69 of its 73 round
     trips are this trio. Cache the view per (session, vim type), destroy at logout: the
     biggest single win, and it touches one method.
   - **G-b · `find` collects once per type.** Twenty-three collects for one query.
     `RetrievePropertiesEx` takes multiple filter specs in one call — one recursive view
     plus one spec per type is a single round trip, so `find` lands somewhere near five
     calls total, from seventy-three.
   - **G-c · The VM page reads `VirtualMachine.config` eight times.** Plus `summary`
     twice and `guest` twice — spans named `soap.VirtualMachine.<property>`, which are
     property reads going through the stub: **direct attribute reads, the thing §8 says
     never to do**, one per page block instead of one `collect_for` carrying the union
     of the blocks' properties. `host info` has the same shape (`config`, `hardware`,
     `configManager` beside its 11 collects). The recorder should also pin down the
     span naming here — accessor reads were expected as `soap.fetch:*` and are not
     appearing that way, and an instrument that mislabels the smell it exists to find
     is the first bug to fix.
   - **G-d · `ServiceInstance.RetrieveContent` runs twice on every command.** Small,
     constant, and free to cache on the session.

   The demo-estate recorder (1) turns each of these into a budget the suite holds; the
   lab probe (3) is what says the milliseconds followed the counts.
5. **The proof protocol, per optimization — one commit each:**
   - probe before, on the lab;
   - make the change;
   - `uv run pytest` green — snapshots byte-identical says the *pixels* did not move,
     `json_shots` diff empty says the *payload* did not move;
   - `call_shots` diff shows counts down — the diff is the review;
   - probe after; the changelog entry states both numbers in the project's voice
     ("the host page asked 31 questions to draw six rows; it now asks 4").
6. **What this deliberately does not do:** no optimization lands in the same commit as an
   instrument; nothing tunes for the demo estate (the probe runs on the lab); and the
   collector rule stays absolute — the fix for chatty code is a wider batched query,
   never a cache with an invalidation story.

**Done when:** every test run reports call drift beside screenshot and JSON drift, a
round-trip regression fails the suite, and at least the first ranked optimization has
landed under the proof protocol.

---

## Sequencing

Instruments before opinions; references before enforcement sweeps.

| Phase | Lands | Why first |
| --- | --- | --- |
| 1 | G1–G2 calls recorder + drift · A1–A4 keys catalogue | both are pure additions; every later phase argues from them |
| 2 | B website keys page · C rule ledger | consume A's deriver and C's `Holds:` lines while they are fresh |
| 3 | E coverage ledgers · F doc guards | enforcement sweeps, now with references for failure messages to name |
| 4 | G3–G5 probe, baseline, first optimizations | the payoff, provable because 1–3 exist |

Each phase is releasable on its own; nothing in 4 blocks on 3.

## Acceptance, in one paragraph

An agent asked to add a key, a pane, a command or a column can find the rule (design/,
now including keys), the current state (generated: website, design guide, rules page),
and the enforcement (a named test) — and cannot finish without the changelog line, the
page, the capture and the ledger entries, because finishing without them is a suite
failure with the fix named. A performance change cannot claim improvement without the
before/after span numbers, and cannot hide a behavior change behind one, because the
pixels, the payload and now the round-trip counts are all recorded and diffed on every
run.
