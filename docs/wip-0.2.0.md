# Work in progress — the road to 0.2.0

A journal of the quality run started from the eight-item plan, kept as the work happens
rather than written up afterwards. Marker commit: `2b3326d before 0.2.0 refactor`.

Status legend: **done** · *in progress* · pending

---

## 1. Delete every hand-maintained list inside a guard — **done** (`ced6ccb`)

**Why:** the attribute-shadowing guard missed `nics.py` because it read a hand-written
module list — the third time `self.query = ""` reached this codebase. A guard that has to
be remembered is not enforcing anything.

**Done:**
- `tests/panes.py` — walks `zcli_vsphere.tui` for every screen class and holds only the
  one thing nothing can infer: how to construct each. A class with no entry fails
  `missing_factories()` rather than being silently skipped.
- The skeleton guard, the shadowing guard and the snapshot suite all read it.
- `tests/commands.py` — the same for the CLI: walks the command tree, with a `SKIP` map
  whose every entry states a reason.
- The multi-environment test now derives its list from "which commands offer
  `--all-envs`" instead of a constant somebody had to update.

**Found by doing it:** three panes had never used the shared skeleton — `ConsoleScreen`,
`envs.ConfirmScreen`, `envs.EnvFormScreen` — each drawing its own border, title bar and
footer. Fixed. The palette and filter panes were also declaring their own copies of the
border, background and padding that `.pane-modal` already gives them.

## 2. A fault sweep: no command may end in an unhandled exception — **done** (`ced6ccb`)

**Why:** `events -n 4000` produced `unhandled AttributeError:
__typer_developer_exception__` where the real answer was a vCenter fault.

**Done:** every one of the 113 commands is driven against a session that raises a
`vmodl.fault` on every access, and must exit with a code from our own family and print no
traceback.

**Found by doing it:**
- 87 of 113 commands printed a traceback and named the wrong exception. The unwrap added
  when this was first reported matched *one* spelling of Typer's tagging failure; pyVmomi
  raises another (`type object 'object' has no attribute '_propInfo'`) on the way. It now
  searches the `__context__` chain for the link carrying a vSphere fault message.
- The traceback was going to the console, contradicting "no tracebacks unless `-v`". It
  goes to the log file now, which always records DEBUG.
- Click exits 1 on an aborted prompt where our own interrupt exits 6. Both are caught now.
- **The published exit-code table was wrong**: the website said 3 was *not found* and 6 was
  *cannot connect*; the code says 3 is the connection family and 6 is aborted. A script
  branching on the published table would have retried the wrong failures. Fixed, and a
  test now checks the tables against the classes.

## 3. A snapshot for every pane — **done** (`ced6ccb`)

One parameterised snapshot over the pane registry: 22 pictures, including the NIC pane
that had none. The log viewer's is seeded with fixed lines — it drew whatever the suite
had logged, so it passed alone and failed in a full run.

## 4. Layout: measure, never guess — **done** (`ced6ccb`…)

Every host row builder is rendered against the worst values a real estate produces — a
74-character LUN identifier, a trunk VLAN, a fully-qualified switch name, four VMkernel
services — and each value has to be present, whole, and with whitespace on both sides.

**Found by doing it:** the first version of the check skipped a value it could not find,
which let a truncating column through by treating the cut value as "a field this row does
not have". Absence is a failure now. Four mutations tried, four caught.

## 5. Live tests that provision what they need — **done**

Audited the skips: every one is the deliberate `--live-mutating` gate, not a lab shape
quietly hiding a test. Added live coverage for three things that had only ever been
verified by hand: storage device claims, the update check's release-line logic, and event
paging.

**Found by doing it — the biggest defect of the run.** The events feature was reading from
the *wrong end of the history*. `RewindCollector` positions at the start of an object's
events and `ReadNextEvents` walks forward, so `events -n 40` on a host with 26,000 events
was answering "what happened to this last July". It looks exactly like a working events
pane unless somebody reads the dates — and nothing did, on either surface, for months. It
uses `ResetCollector` + `ReadPreviousEvents` now, and sorts rather than assuming either
ordering. The demo fixture had made this invisible twice over: it could only read forwards,
and before that it returned its first page on every call.

## 6. Round-trip budgets per detail page — **done**

A budget per object type, measured and then rounded up: a datastore page is the dearest
(it decomposes the space per VM and asks vSAN about the disk groups), a VM page costs
nothing at all.

**Found by doing it:** counting only `collect` made the test vacuous — the fixture answers
almost everything from its own cache, so every page scored zero against a budget nothing
could exceed. It counts every way into the session now, and a mutation that reads a type
per row fails it.

## 7. Stop hand-editing the test count — **done** (`ced6ccb`)

`tools/testcount.py` counts the suite the way pytest selects it; the book computes its
numbers from that. The test now checks the *published pages* are not stale, which is the
defect that actually matters — the suite used to fail on a number rather than on the code.

## 8. Cut 0.2.0 — **done**

`__version__` is 0.2.0; the changelog's single accumulated `Unreleased` block became one
`0.2.0` section with the repeated Added / Changed / Fixed groups merged, a summary at the
top saying what the release is *about*, and a fresh empty `Unreleased` above it.

---

## What this run cost and found

Seven guards and 26 tests added; 795 unit tests, 12 live read-only, 18 live mutating.

The three findings worth remembering, all of them invisible to review and found by
mechanising something that had been done by eye:

1. **Events were read from the wrong end of history** — months old, on both surfaces.
2. **87 of 113 commands reported the wrong exception** on a vCenter fault, and printed a
   traceback while doing it.
3. **The published exit-code table contradicted the code**, so a script branching on it
   would have retried the wrong failures.

And two guards that were not guarding: the pane-skeleton check and the attribute-shadowing
check both read hand-written lists, and three panes had never been on either list.


---

## After 0.2.0 — the website rebuild

The single scrolling page became a set of pages under `docs/website/`, one per topic, with
every use case carrying **both** surfaces as two tabs over the same question — TUI first,
because that is what somebody opens.

- `tools/cli_shots.py` captures the CLI's own `--svg` output against a real vCenter, so the
  CLI tab shows the command's real output rather than an example somebody typed.
- `tools/site_data.py` is the structure: pages, and the use cases on them, each naming one
  snapshot and one capture.
- `tools/build_site.py` writes both builds — the multi-page site, and a single-file bundle
  with hash routing for publishing, since an artifact is one document and a link to a
  sibling page would not resolve.
- `tools/webcheck.py` drives every page in headless Chrome at 1440, 1024 and 390 px and
  fails on a script error, a case showing two screenshots or none, a tab that does not
  switch, or a page that scrolls sideways.
- Width is the reader's: a control on each case steps comfortable → wide → full-bleed.

**Found by doing it:** the option hoisting added earlier had a bug — a global's *value*
(`cloud` in `-e cloud`) was read as a subcommand, so the walk never found the real command
and treated every global as local. `zcli-vsphere -e cloud find vcsa --svg out.svg` failed
with "No such option", which is exactly what the hoisting exists to prevent. Found while
capturing the screenshots.
