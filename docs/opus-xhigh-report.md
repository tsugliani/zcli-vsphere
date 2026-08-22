# Code audit — zcli-vsphere at 0.2.5

> **Status, 2026-08-22.** Items 1–19 and 21–24 are done, one commit each, on `main`.
> Item 20 — merging the CLI and TUI page builders — is on the branch
> `item-20-page-builders`, so its effect on both surfaces can be compared before it lands.
> What each item turned into, including three places where the recommendation here was
> wrong, is recorded in §9.

An audit for bloat, dead code, over-abstraction and drift, commissioned after five releases
in a few days. Every claim below was checked against the source; where a search *suggested*
a finding, the finding was re-read before it was written down, and one plausible-looking
finding was disproved and is recorded as such (§3.1).

**The short version.** This is a disciplined codebase with a specific, treatable problem.
It is not over-abstracted — the shared layers (`objects.py`, `pageview.py`, `hostview.py`,
`render.py`) are the right ones, there are four forwarder functions in 39,000 lines, and no
god-object built out of interfaces. What it has instead is **size** and **the same idea
implemented two to five times**, concentrated in four places: the CLI/TUI page builders, the
step-line printer, the tree drawers, and the screen row-actions. The consistency rules the
project states about itself are enforced by tests that have blind spots exactly where the
drift is.

The most urgent items are not architectural. They are a README that tells the reader to run
a command that no longer exists, errors printed to stdout against the project's own written
rule, and a keymap conflict on `u`.

---

## 1 · Baseline

| | lines | note |
|---|---|---|
| `zcli_vsphere/` | 39,443 | 33,406 non-blank · 1,907 functions, median **9 lines** |
| `tests/` | 24,339 | 882 test functions (915 collected) · ~14% are guards |
| `tools/` | 11,323 | `book_data.py` alone 5,135 — 258 prose entries |

Reproduce with:

```sh
find zcli_vsphere -name '*.py' | xargs wc -l | tail -1
uv run pytest -q --collect-only | tail -1
```

Distribution facts that matter more than the totals:

- **66 functions exceed 60 lines**, against a median of 9. The tail is the problem, not the
  body of the code.
- The five *longest* things in the package are not functions but `register()` closures
  holding whole command groups: `cli/ops_cmds.py:162` (785 lines, 23 nested defs),
  `cli/vapp_cmds.py:17` (489), `cli/sync_cmds.py:129` (405), `cli/tag_cmds.py:18` (256),
  `cli/keys_cmds.py:15` (247) — **2,187 lines of command bodies indented inside a function**.
- Two modules are 3,700 lines: `tui/detail.py` (3,759) and `cli/inv_cmds.py` (3,708).
  Together they are 19% of the package.
- **44% of imports sit inside functions** (462 of 1,057), a deliberate choice against import
  cycles that also hides the dependency graph from every reader and every tool.
- **183 `except Exception`** handlers; 161 neither log nor re-raise. 180 carry a `noqa` with
  a written reason — the intent is documented, which is better than most codebases manage.
- **445 `getattr(…, default)`** calls. A sample shows many guard attributes that are
  declared with defaults on the other side (§5.3).
- Comment lines are 9% of the file; with docstrings the prose-to-code ratio is ~27%.

---

## 2 · Dead code

Everything here was confirmed by a repository-wide search including `tests/` and `tools/`.

### 2.1 Certainly dead — delete

| What | Where | Evidence | Effort |
|---|---|---|---|
| `_find_elsewhere()`, 29 lines | `cli/inv_cmds.py:3253` | **one** occurrence repo-wide — the `def` itself. Superseded by `_from_indexes()` (`:2019`) + `_find_grouped()` (`:2039`), which `find_cmd` actually calls | S |
| `clipboard.available()` | `clipboard.py:134`, exported at `:145` | zero callers; `copy()` does not use it | S |
| `VmStorage.oldest_snapshot` | `storage.py:229` | zero callers — every site computes it inline (`inv_cmds.py:2886`, `detail.py:1825`). The body is also wrong-looking: `min(key=age * -1)` is `max(age)` | S |
| `placement_summary(plan)` | `tui/xvmotion.py:155` | returns a constant string; `plan` never read | S |
| `telemetry.span(detail=…)` | `telemetry.py:66` | parameter never read in the body, never passed by any caller | S |
| `Registry.forget()` | `tui/jobs.py:58` | zero callers | S |

### 2.2 Alive only because a test holds it up

Both of these have **zero** references in `zcli_vsphere/` outside their own definition.

- **`theme.usage_style()`** (`theme.py:528`) — its docstring claims it colours the usage
  bars. It does not: 31 call sites use `theme.gradient()` instead. Its only reference is
  `tests/test_objects.py:119-121`, which asserts hard thresholds (90/75) that no longer
  match `gradient`'s continuous scale. **The test cannot fail in a useful way** — it pins a
  function nothing calls, against numbers nothing uses. Delete both.

- **`objects.ROOT_FOR`** (`objects.py:1134`) — superseded by `LENS_ROOT` (`objects.py:101`)
  and `HIERARCHIES` (`:1148`), which is what `tui/app.py` reads. The comment above it
  ("this is also the explorer's lens mapping") is now false. Referenced only by
  `tests/test_objects.py:17,59`. Delete both.

There is a third case worth a decision rather than a deletion: **`tui/app.py:60 VIEWS`** has
no production reader — `VIEW_BAR` (`tui/widgets.py:305`) drives the bar — but
`tests/test_parity.py:67` uses it as an allow-list. Either re-point the test at `VIEW_BAR`
or keep `VIEWS` with a comment saying it is a test contract, not runtime state.

### 2.3 Dead parameters

`ruff --select ARG` plus manual filtering. Two kinds:

**Private, safe to delete now:** `_identity(session, …)` (`cli/inv_cmds.py:210`),
`_activity(…, kind)` (`:2645`), `_inspect_path(…, info, …)` (`:3640`),
`_warn_replace(plan, session, …)` (`cli/sync_cmds.py:547`),
`_print_order(session, row, …)` (`cli/vapp_cmds.py:521`),
`_moved(self, target, …)` (`tui/svmotion.py:133`),
`address_silence(vm, guest, …)` (`pageview.py:31`).

**Public and uniform, keep but annotate:** `ops.set_network`, `storage.vsan_status`,
`vapps.restore_power`, `importer.folder_for`, `importer.replace_template`,
`ops._datacenter_of` all take a leading `session` they never use. That is a deliberate
uniform API; a one-line note or `# noqa: ARG001` stops the next reader re-deriving it.

**A dead feature, not just a parameter:** `expanded=` on `update_rows()` (`detail.py:312`)
and `_update_row()` (`:367`) is never passed `True` anywhere in the package, the tests or
the tools. Which makes `lifecycle.history()` (`lifecycle.py:547`) unreachable in production —
it survives because `tests/test_lifecycle.py:313` calls it directly. The docstring at
`detail.py:317` explains why: release history "has a pane of its own now", `tui/releases.py`
replaced it, and the parameter was left behind along with three orphaned comments
(`detail.py:1219-1221`, `:1258`, `:1290`) describing a `U` binding that is no longer in the
list. Delete the feature, the parameter and the comments together.

### 2.4 Over-exported `__all__`

`clipboard.py:145` exports `HELPERS` and the dead `available`; `mounts.py:253` exports
`LANES` and `mounted_on`, both module-internal; `svmotion.py:218` exports `occupied`, used
once inside its own module. Harmless, but an `__all__` that lists internals stops describing
the module's surface.

---

## 3 · Duplication

This is where the bloat actually is. Ordered by what it costs.

### 3.1 The CLI and TUI page builders — 13 pairs, and they have already drifted

The same page is built twice, once per surface:

| Section | CLI | TUI |
|---|---|---|
| VM page | `cli/inv_cmds.py:258 _vm_blocks` (63 L) | `tui/detail.py:1697 _vm_blocks` (116 L) |
| Host page | `cli/inv_cmds.py:1086` (46 L) | `tui/detail.py:2120` (66 L) |
| Cluster page | `cli/inv_cmds.py:1417` (25 L) | `tui/detail.py:2984` (110 L) |
| vSAN rows | `cli/inv_cmds.py:1188` (53 L) | `tui/detail.py:2591` (49 L) |
| VM storage | `cli/inv_cmds.py:2393` (59 L) | `tui/detail.py:1919` (73 L) |
| Evacuation | `cli/inv_cmds.py:1057` (27 L) | `tui/detail.py:2187` (47 L) |
| + `_ds_blocks`, `_net_blocks`, `_pool_blocks`, `_vapp_blocks`, `_vm_flag_rows`, `_vm_cdrom_rows`, `_vm_utilisation_rows` | | |

**The drift is not hypothetical.** `cli/inv_cmds.py:1189` says *"the same four the pane
shows"*. It is not the same: the TUI page adds `_vsan_health_rows` (`detail.py:2641`) and
`_vsan_balance_rows` (`:2729`), backed by `storage.vsan_disk_balance` (`storage.py:681`) —
**none of which has any CLI caller**. `tests/test_parity.py` asserts that *commands* exist,
never that *sections* match, so this went unnoticed.

That these are copy-paste rather than convergent evolution is visible in the literals: the
same `"BLOCKED ON A QUESTION"` (`inv_cmds.py:2332` / `detail.py:1841`), the same
`"   pins this VM to its host"` (`:2354` / `:1861`), the same `oldest > 90 / > 7`
thresholds, the same three utilisation rows with the same `flat=True` opt-out and a
near-identical justifying comment. Only the colour token differs — `"accent"` vs
`theme.AMBER` — which is itself a divergence risk.

`pageview.py` exists for exactly this, and its own docstring says so: *"That selection is
data, not layout, and it was written twice — which is how the CLI came to show four
sections where the page showed nine."* `hostview.config_blocks` is the working proof: one
implementation, both surfaces, and `inv_cmds.py:1154-1160` already converts between the
two row shapes in three lines.

**Fix:** move the builders into `pageview.py` type by type, adopt the TUI's
`(label, Text, style)` triple everywhere, and add one parity test asserting the *section-name
sets* match per object type. **L, medium risk, highest long-term value.**

> **A finding I disproved.** It was put to me that `render.table` (`render.py:443`) builds a
> plain `Table` rather than the `_Grid` whose widths are floors, and that object listings
> therefore truncate. The first half is true; the conclusion is not. `vm list` at 220
> columns prints `Debian GNU/Linux 10 (64)` in full — the descriptor path grows columns
> through `_text_widths` instead. The real finding is milder and still worth fixing: **two
> independent mechanisms solve one problem**, and only the hand-built one is named after it.

### 3.2 The step-line printer — five copies, two with the bug the fifth documents

| Where | Name | Text column |
|---|---|---|
| `cli/sync_cmds.py:537` | `_ok` | `{text:<30}` |
| `cli/vapp_cmds.py:559` | `_ok` | `{text:<38.38}` — **truncates** |
| `cli/template_cmds.py:107` | `_step` | `{text:<38}` |
| `cli/ops_cmds.py:953` | `_step` | `{text:<34}` |
| `cli/keys_cmds.py:265` | `_step` | `{text:<44}` or `text + "  "` |

All five are `"   " + tick + label + text + note`. The fifth carries a docstring recording
the fault the others still have: *"padding is a minimum and not a maximum: `{text:<44}`
alone put a 90-character path straight against its own size and printed `…/vcsa.png7 KB`"*.
The second truncates outright, which is the fault this project fixed twice this month
elsewhere. **One `render.step(...)`. S, no risk.**

### 3.3 Row actions copy-pasted across the three object screens

Found by AST comparison — nine groups of byte-identical bodies, docstrings included:

- `action_related` (24 lines) — `tui/app.py:421` **and** `tui/app.py:1180`
- `action_identifiers` (15 lines) — `tui/app.py:404`, `:1163`, `tui/search.py:631`
- `action_actions` (11 lines) — twice in `app.py`
- `_sync_id` / `_current` — `app.py:338,344` ≡ `search.py:581,587`
- `_say` — `detail.py:3586`, `services.py:206`, `templates.py:977`
- `action_leave` — `panes.py:272`, `:535`, `templates.py:989`

`ListScreen`, `ExplorerScreen` and `SearchScreen` all inherit `Screen` directly with no
shared base, so nothing prevents one drifting. Both classes' docstrings advertise the
opposite instinct — *"the object type is a parameter, not a subclass"*, *"a table lookup,
not four tree-builders"*.

All three also do this:

```python
items = DetailScreen(row)._copyables()      # app.py:415, app.py:1174, search.py:637
```

— constructing a 2,557-line `Screen` to compute a list of strings. `_copyables`
(`detail.py:3656`) reads only `self.row` and `self.app.session`.

**Fix:** `pageview.copyables(session, row)` — `pageview.py` is already the "shared, no
Textual import" module — plus a `RowActions` mixin in `tui/widgets.py` requiring only
`_current()`, which all three already define. **S, low risk, ~90 lines.**

### 3.4 Three tree drawers, one of which is general

| What | Where | Shape |
|---|---|---|
| `index list` | `cli/inv_cmds.py:3307 _index_tree` | one level |
| `vm snapshot tree` | `cli/inv_cmds.py:3103 _snapshot_shape` + `:3131` | arbitrary depth, correct ancestor bars |
| `env version` | `cli/lifecycle_cmds.py:151 _print_tree` + `:211 _branch` | two levels, hard-coded stems |

`_print_tree`'s docstring claims *"It is the same tree `index list` draws, for the same
reason"* — it is a third implementation. Only `_snapshot_shape` handles depth-N properly.
The identical alignment bug — a name column that must be widened by the stem width or every
column zig-zags between levels — was hit and fixed independently in two of them.

**Fix:** promote `_snapshot_shape` to `render.tree_prefixes(depths)` and have the other two
consume it. **M, low risk.**

### 3.5 The rest, in one table

| Idea | Copies | Where |
|---|---|---|
| `plural()` | 2 identical + **19 inline** | `storage.py:519`, `detail.py:385`; inline at `hostview.py:126,159`, `inv_cmds.py:1073,2083,…`, `ops_cmds.py:882,1092` (which even comments on the fault: *"`1 tasks` — the listing every other summary pluralises properly"*) |
| "how long ago" | 4 | `tui/envs.py:569`, `cli/env_cmds.py:194`, `index.py:60`, `lifecycle.py:208` |
| MB→GB formatting | 6 | `objects.py:215,280`, `detail.py:1735,2396,3151`, `inv_cmds.py:306` — only one explains why (*"A 128 MB appliance must not render as 0 GB"*) |
| lease wait/abort | 2 | `importer.py:356` ≡ `vapps.py:492`, differing in one message string |
| `_follow_cursor` | 3 | `inspector.py:256`, `releases.py:159`, `vmotion.py:202` |
| ad-hoc `class _Op` | 2 | `services.py:153`, `templates.py:816` — duck-typed stand-ins for `actions.Action` |
| `chip()` / `solid_chip()` | 1 + 4 inline | canonical at `hostview.py:16,40`; inlined at `inv_cmds.py:2340`, `widgets.py:31,343`, `settings.py:377`. `hostview.py:35` already records this exact failure: *"The two were written separately and diverged"* |
| `_sum` / `_summary_of` | 2 | `objects.py:655` vs `inv_cmds.py:764` |
| spinner | 2 | `widgets.py:437` says *"One spinner for the whole app, so every 'still working' mark turns at the same rate and in the same phase"* — `tui/mount.py:38` defines its own at 1/10 against the shared 1/12 |
| `_deploy_done` | 2 | `detail.py:3483` ≡ `templates.py:807`; the docstring **admits it** |

The spinner one is the sharpest example of the general pattern: a rule is written down, in a
docstring, in the module that owns it — and then a new pane written months later does not
find it.

---

## 4 · Consistency

The project's stated rules are one keymap, one modal skeleton, one output style. All three
are *mostly* held. The gaps cluster where the enforcing tests do not look.

### 4.1 Both keymap guards have blind spots exactly where the drift is

`tests/test_tui_contract.py:4270` walks nine modules:

```python
for module in (app_module, deploy, detail, envs, help_module, panes, services,
               settings, templates):
```

Unchecked: `inspector`, `logs`, `mount`, `nics`, `releases`, `search`, `svmotion`,
`vmotion`, `xvmotion`, `widgets` — **75 of 199 bindings**. Every conflict below lives in
that gap.

`tests/test_tui_contract.py:1168` — the footer-honesty guard — reads only `KeyHints`
widgets, which nine full screens use. **Every modal pane footer is built with `pane_hints()`
and is therefore never checked**, and the journeys list never opens a modal anyway.

**Fix:** derive the module list from `pkgutil.iter_modules(zcli_vsphere.tui.__path__)`, and
make `pane_hints` return a widget the footer test can find. **S, and it is the fix that
keeps the rest fixed.**

### 4.2 Actual conflicts

| Key | Meanings | Where |
|---|---|---|
| `u` | "Available Updates" on host/vCenter · **suspend** on a vApp | `actions.py:132` vs `:158` — and `docs/shortcuts.md:47` documents only the first |
| `x` | opens the actions pane everywhere · **exit maintenance** inside it | `app.py:198,508`, `detail.py:1211` vs `actions.py:142` — whose own comment eleven lines above explains why `X` was used instead of `x` for xvMotion |
| `r` | refresh on nine screens · **restart** in the services pane | `services.py:41` vs `:50` |
| `e` / `d` | edit/delete elsewhere · enable/disable in services | `services.py:48-50`, three lines under a comment claiming this was fixed |
| `a` | add (envs, templates) · **select all** (mount pane) | `envs.py:191` vs `mount.py:135` |

The services one is worth quoting, because the comment and the code disagree in the same
screenful:

```python
# ... and `e`/`d` stop meaning enable/disable here while meaning edit and
# delete two screens away.                                    # services.py:36-38
OPERATIONS = (
    ("e", "start with the host", "action_enable"),            # services.py:48
    ("d", "do not start with the host", "action_disable"),
```

Note `ServiceScreen.OPERATIONS` and the `actions.py` tables are invisible to *both* keymap
tests, which read `BINDINGS` only.

### 4.3 A footer that lies

```python
Binding("ctrl+r", "reload", "refresh", show=False),                      # nics.py:46
return pane_hints(("⏎", "change network"), ("↑↓", "move"), ("r", "refresh"), …)  # nics.py:238
```

The NIC pane advertises `r` and binds `Ctrl+R` — and is the only screen where refresh is not
bare `r`. **S.**

### 4.4 One concept, several spellings

- **vim motion**: `down,j`/`up,k` on four screens (`search.py:55,163`, `settings.py:229,299`),
  plain arrows on eleven others.
- **wizard step**: xvMotion binds `→←` *and* `>`/`<` (`xvmotion.py:290-295`) — the latter
  promised by `docs/shortcuts.md:57` for terminals that eat arrows — while the add-datastore
  wizard binds arrows only (`mount.py:306-307`), making it unusable on such a terminal.
- **commit**: `enter` labelled *"move"* on svMotion (`svmotion.py:41`) and *"migrate"* on
  vMotion (`vmotion.py:55`) — `actions.py:93` calls them "the two halves of 'move this VM'".
- **copy**: `^Y` labelled "identifiers" / "copy" / "copy path" across five screens.
- **missing keys**: `svmotion.py` has no `ctrl+y` while its twin `vmotion.py:56` does;
  `ExplorerScreen` and `SearchScreen` bind no `r` though `docs/shortcuts.md:45` lists it
  under *Everywhere*; `TaskScreen` binds no `x`.

### 4.5 The modal skeleton

30 modal panes; **20 use all four pieces** (`pane-modal`, `PaneBar`, `pane_title`,
`pane_hints`).

- **`pane_title()` bypassed 11 times.** The helper (`widgets.py:383`) is exactly
  `Text(f" {text}", style=f"bold {theme.INK}")`; eleven panes build that literal themselves
  (`deploy.py:160,322,444`, `detail.py:463,970`, `help.py:100`, `settings.py:242,326`, …).
  `deploy.py` and `settings.py` do not even import it. 31 sites use it, 11 do not.
- **Two footer widgets with different spacing.** `KeyHints.render` (`widgets.py:130`) puts
  two spaces between pairs; `pane_hints` (`widgets.py:417`) puts three. A full screen and a
  popup have visibly different footer rhythms.
- **Two footers that are not key/label pairs at all** — `detail.py:974` (CopyScreen) and
  `help.py:104` render their keys in the muted label colour, so on those two panes a key
  does not look like a key.
- **`style.tcss` re-declarations that fight the skeleton.** `#help` (`:420-445`) re-declares
  `border`, `background`, a `height: 1` the class already sets, a **different title-bar
  colour** (`$zc-bar` where every other pane gets `$zc-raised`) and a `border-top` on the
  footer that no other pane has — which is verbatim the fault the `#form` comment at
  `:322-325` says was removed. `#copy` (`:488-509`) does the same.
- **Padding overrides that remove the shared air**: `#computepick` (`:561`), `#computetree`
  (`:574`), `#picker` (`:613`).
- **Width is per-pane despite the rule.** `style.tcss:13` states *"Width in particular is
  **not** per-pane any more"*; ~20 modals declare one, and only five carry the "says why"
  comment the rule asks for. `#events` (`:762`) uses `width: 95%` against a class comment
  that explicitly rejects percentages.

### 4.6 CLI output

- **Four summary shapes plus `(s)`.** The canonical one is `render.print_list` → type marker
  + `_summary` (`inv_cmds.py:179`), which pluralises properly. Divergent: `N entry/entries`
  (`:1867`), `N object/objects` (`:2015`), `N host(s)` (`:1622`), `N object(s)`
  (`ops_cmds.py:978`), `N VM(s)` (`sync_cmds.py:470`), `good of N reachable`
  (`env_cmds.py:252`). Meanwhile `test_tui_contract.py:2064` enforces real plurals in the
  TUI — the CLI's four `(s)` sites contradict a rule the project already tests.
- **Seven phrasings of "nothing found"** — "the catalog is empty", "nothing related to this
  object", "nothing elsewhere", "nothing attached", "nothing to report", "no snapshots on
  this vCenter", "every host already has X".
- **`vm guest info`** (`ops_cmds.py:626`) is the only `info` command with no leading blank
  and no panel header; **`snapshot info`** (`inv_cmds.py:3245`) prints two trailing blanks
  because `render.sections` already ends with one.
- **Indentation is nine different `Padding` tuples** plus literal `Text("    ")` indents at
  `inv_cmds.py:1616`, `ops_cmds.py:974`, `sync_cmds.py:464` — while `sync_cmds.py:458`
  indents the same kind of row with `Padding(…, (0,0,0,4))`.

### 4.7 `--json` shapes

- **Identity dropped**, against `render.json_row`'s documented contract (`render.py:622`):
  `vm console --json` (`ops_cmds.py:699`) emits bare `{"ui": …, "vmrc": …}` with no
  `vm`/`moref`; `vm guest info --json` (`:640`) has no identity either.
- **Same key, two types**: `template list --json` emits `"properties": 3` (a count);
  `template info --json` emits `properties` as a list of objects.
- **Shape depends on outcome**: `ds mount` returns `{"datastore": …, "results": []}` when
  there is nothing to do (`inv_cmds.py:1689`) and `{**share.as_json(), "results": […]}`
  otherwise — a different key for the datastore's name depending on whether anything
  happened.
- **`--json` ignored**: `vm deploy --dry-run` (`sync_cmds.py:453`) has no JSON branch,
  though `ops_cmds.py:963` and `inv_cmds.py:1595` both have one.

### 4.8 Flags and names

- **`--limit` three ways**: `<type> list` has `--limit` with no `-n` and default 0
  (`inv_cmds.py:38`); `task`/`event` have `-n/--limit` default 20 (`:2695`); `vm task`/
  `vm event` have default **15** (`ops_cmds.py:927`); `find` has no limit at all.
- **`env test --all`** (`env_cmds.py:212`) against `--all-envs` on nine other commands.
- **`list --show` vs `find --fields`** — same idea, two names, both supporting `?`.
- **`list --sort`** does not accept a `-` prefix; **`find --sort`** does.
- **Verbs**: `add` everywhere except `tag create` and `vapp create`; `rm` everywhere except
  `vapp remove` (removes a VM *from* a vApp) sitting beside `vapp rm` (destroys the vApp) —
  two verbs, adjacent, opposite blast radius; `template force-sync` instead of
  `sync --force`; `vapp order` / `vapp order-set`.
- **`vm templates`** is the one plural left in a tree that was swept singular.
- **`vm task` is a second implementation** with a different default and none of the new
  filters — and `test_parity.py:885` asserts only that it *exists*, under a comment claiming
  it runs "the same code rather than a second implementation that agrees with it today".

---

## 5 · Reliability

### 5.1 Errors are printed to stdout, against the project's own rule

`render.py:204` defines `err_console()` and states the rule: *"Anything printed to stdout is
part of the command's answer — under `--json` it has to parse … so it goes where
diagnostics go."* `print_error` (`render.py:651`) uses `console()`.

Verified:

```console
$ zcli-vsphere -e cloud vm info doesnotexist 2>/dev/null
  ✗ not found  no object named "doesnotexist" on cloud
               exit 4
```

The error survives `2>/dev/null`, so it is on stdout. Under `--json` it corrupts the stream.
`across.report_unreachable` (`across.py:76`) gets this right, which is what makes it an
inconsistency rather than an oversight. **S, no risk.** Related: `forget_console()`
(`render.py:217`) resets `_console` but not `_err_console`, so after `--theme light` the
error console keeps the dark palette.

### 5.2 Twelve TUI workers do not reconnect

`resilient.py:13` states: *"every worker that talks to vCenter runs through `guarded`, which
reconnects and runs the work again once."* These twelve have `@work` without `@guarded`:
`envs.py:421,499,534`, `inspector.py:127,150`, `nics.py:86,109`, `releases.py:295`,
`svmotion.py:83,116`, `vmotion.py:100,121`.

Each has a local `try/except` that puts the fault on screen, so nothing crashes — but none
reconnects. In a TUI that holds one session for hours, `vmotion._move` and `svmotion._move`
surface `RemoteDisconnected` to the operator **mid-migration**, where every other worker
would have recovered silently. Twenty-three workers do it correctly, which again makes this
drift rather than design. **S, low risk.**

One is worse than the others: `inspector.py:127` calls `inspection.object_of(...)` *outside*
its own `try`, so a connection failure there becomes a Textual traceback over the screen —
the default `resilient.py:8` exists to prevent.

### 5.3 Silent failure with no trace

161 of 183 handlers neither log nor re-raise. Most are deliberate and documented, and many
do surface something to the user. The residue that matters is the ones where a *section
quietly disappears*:

```python
try:
    plan = hostinfo.evacuation(session, row)
except Exception:  # noqa: BLE001 - a section that cannot be read is absent
    plan = None                                          # cli/inv_cmds.py:694
```

A missing section on a host page is indistinguishable from a host that has nothing to say,
and there is no trace even at `DEBUG` — so the log viewer and `--log-file`, which exist for
exactly this, cannot answer it. **Fix:** `log.debug(fault_text(exc))` in the swallow paths.
Cheap, and it turns a mystery into a line.

The one that produces a **wrong answer** rather than a missing one is
`template_cmds.py:150-159`: an unreachable environment is recorded as `synced = set()`, so
`template list --all-envs` reports a template as *not synced* on a vCenter that merely did
not answer, and `--json` carries `"synced": false` to a script. `across.py:1-7` says the
helper was extracted to prevent precisely this. **Fix:** route through `across()`; emit
`null`, not `false`.

> *Fixed 2026-08-22 — but not that way.* `across()` is the wrong tool here: it raises for a
> single environment, and the catalog is meant to list with no vCenter reachable at all.
> The loop stayed and learned the distinction instead — `None` for unreachable, `?` in the
> column, `null` in the payload, the environment named on stderr through
> `report_unreachable`, which is the part of `across()` that *was* worth sharing.

### 5.4 Defensive access with a second source of truth

`getattr(settings, "full_urls", False)` (`detail.py:1095`), `getattr(settings, "event_page", …)`
(`:851`), `getattr(self.app.settings, "task_columns", ())` (`panes.py:356`),
`getattr(settings, "auto_bars", True)` (`theme.py:604`), `getattr(session,
"supports_updates", False)` (`app.py:606,628`) — every one of these attributes is declared
with a default on the other side (`config.py:114-239`; `vsphere.py:104`, `demo.py:766`,
`tests/fixture_session.py:44`). Each `getattr` default is a **second, silent default** that
will disagree with the first the day one changes. Note `app.py:953` and `panes.py:373`
already read the same attributes directly.

### 5.5 Global display state and test-order coupling

`objects._ICONS`, `objects.set_bar_cells`, the `theme` palette globals, `render._console`.
Defensible for a one-shot CLI process, and the TUI resets them deliberately. The cost is
real and has been paid twice this month: a log-viewer snapshot that passed alone and failed
in the suite because another test had written to the shared log buffer, and a migration-bar
test that flaked once under random ordering. **No change recommended** — but the fixtures
that reset this state (`tests/conftest.py`'s `light_theme`) are load-bearing and should be
commented as such.

---

## 6 · Complexity — what is too big

### 6.1 `DetailScreen` is a rendering library wearing a Screen costume

`tui/detail.py:1203` — 2,557 lines, 94 methods. Measured:

| | lines | methods |
|---|---|---|
| stateless block/row renderers | 1,804 | 54 |
| screen plumbing | 352 | 20 |
| actions | 263 | 20 |

The 54 renderers touch a **closed 12-field surface**: `row`, `app.session`,
`content_width`/`bar_cells`, `live()`, `spec`, `app.settings`, three expansion flags, two
caches, two layout memos. Nothing reaches into the widget tree — which is why three other
screens construct a throwaway `DetailScreen(row)` just to call one of them.

`detail.py` is also the only large module in the package with **no `# ──` section headers**
at all, so 3,759 lines have no navigation aid.

**Fix:** move the 54 renderers to `tui/pages.py` as methods on a small `PageBuilder` holding
those 12 fields; `DetailScreen` keeps its dispatch table (`detail.py:1628`) and delegates.
Pure move, no logic change, drops `detail.py` to ~1,900. Optionally move the six modals
(`detail.py:226-1201`, 830 lines) to `tui/dialogs.py`. **L, medium risk, and it is the
prerequisite for §3.1.**

### 6.2 `cli/inv_cmds.py` is nine subjects in one file

3,708 lines, with registration interleaved through the implementation (`:197`, `:1546`,
`:1823`, `:2302`, `:3249`) so the command surface is not visible anywhere. Its own section
headers already mark the seams:

| lines | subject | suggested home |
|---|---|---|
| 1,476 | info pages (`_*_blocks`, `_*_data`, `SECTION_DATA`) | `cli/info_cmds.py` |
| 397 | list / browse / find / related | stays |
| 306 | alarms, events, tasks | `cli/history_cmds.py` |
| 351 | snapshots | `cli/history_cmds.py` |
| 255 | datastore mount/add | stays |
| 245 + 176 | index, inspect | `cli/index_cmds.py` |

**M, low risk** — mechanical, and it makes §3.1 a smaller target.

### 6.3 The `register()` closures

2,187 lines of command bodies nested one level inside a function, across five modules. The
docstring at `ops_cmds.py:163` says *"Called from the CLI package to keep imports flat"*;
the real driver is visible at `cli/__init__.py:346` — these modules attach to Typer apps
that `inv_cmds` owns, so a module-level decorator would need `inv_cmds` imported, which
cycles.

Cost: every command is indented an extra level, none is reachable from a test without going
through `register()`, and `grep '^def '` does not find them.

**Fix:** move the eight `typer.Typer()` constructions from `inv_cmds.py:19-26` into a 30-line
`cli/groups.py`; every command module imports `from .groups import vm_app` and decorates at
module scope; `register()` disappears. **M, mechanical, large diff.**

### 6.4 Other big functions worth splitting opportunistically

`hostinfo.gather` (`hostinfo.py:303`, 207 lines — six independent passes, linear data flow,
easy); `ExplorerScreen._index` (`app.py:885`, 98 lines — and a linear scan inside a loop at
`:963` where a `by_moref` dict is one line away); `PaletteScreen._repaint` (`app.py:1387`,
113 lines); `main_callback` (`cli/__init__.py:205`, 109 lines of twelve unrelated flags);
`template_list` (`template_cmds.py:128`, 121 lines of gather + json + three render modes).

### 6.5 State that travels invisibly

- `session._zcli_long` — written at `cli/__init__.py:115`, read at `inv_cmds.py:1158`. A
  display flag riding on a vSphere connection. **My own doing, this month**; the comment is
  honest about the trade, and it disappears for free once §6.1 gives page builders an
  explicit field set. Do not fix standalone.
- **The row dict's `_`-prefixed side channel** — 16 undeclared keys stamped onto cached
  inventory dicts by five modules: `_env` (19 sites), `_vlan`, `_uplink`, `_switch`,
  `_state`, `_kind`, `_session`, `_tags`, `_ports`, `_age`, … Note `tui/app.py:903` mutates
  **session-cached** rows to stash `row["_session"]`, which `DetailScreen.__init__` reads to
  switch the active vCenter. It works; nothing declares it and nothing clears it.
  **Recommendation: document, do not restructure** — one block in `objects.py` listing the
  16 keys, who writes each and who reads it.

---

## 7 · Tests

882 test functions, 915 collected, ~14% guards. That ratio is healthy and the guard style —
enumerate the tree rather than keep a hand-written list — is the right one. Two problems,
both concentrated in one file.

**`tests/test_tui_contract.py` is 9,860 lines with no section markers**, and its module
docstring describes only the first test in the file. Inside it:

| | count |
|---|---|
| `asyncio.run(...)` wrapping a hand-written async closure | 145 |
| `ZcliApp(DemoSession())` | 89 |
| `app.run_test(size=…)` | 113 |
| `for _ in range(N): await pilot.pause()` | 174, with **14 different values** of N |
| `inspect.getsource` assertions | 101 |

The 14 different pause counts are 14 separately-tuned flakiness budgets. **Fix:** a `tui`
fixture in `conftest.py` plus one `settle(pilot)` helper; conservatively 700–1,000 lines
removed and one budget instead of fourteen.

**101 source-text assertions** is the sharper risk, because they fail on exactly the
refactors this report recommends while passing through real regressions:

```python
assert 'f"   ▸ {hidden} hidden"' in source          # :3027 — breaks on one space
assert "thread=True" in inspect.getsource(DetailScreen._build)   # :2052
assert "is_root_pool(row)" in inspect.getsource(ExplorerScreen._index)  # :1663
```

A minority are legitimate static analyses that cannot be written another way
(`test_no_module_freezes_a_colour_at_import`, the self-method-exists guard at `:2239`).
**Fix:** convert the ~30 that assert on rendered strings to pilot assertions on
`query_one(...).render().plain` — the machinery is already there, 113 times over. Do this
**before** §6.1, or the split produces a wall of red that means nothing.

**One guard worth adding.** Build-book entry #2 records that Rich style *names*
(`style="ok"`) raise `MissingStyle` under Textual, whose console has no theme — and the same
bug was reintroduced this month in `tui/mount.py:42`. The TUI is clean today, so a test that
fails if any `tui` module passes a theme name to `style=` would pass now and keep passing.
A known-recurring bug class with a written lesson and no mechanism is the cheapest kind of
test to justify.

---

## 8 · Docs and `tools/` — judged on staleness only

### 8.1 The README documents a command that does not exist

```console
$ zcli-vsphere -e "cloud, timetest" updates
Error: No such command 'updates'.
```

That line is `README.md:386`, copy-pasteable and broken. Also `README.md:293` (the command
table still lists `updates`) and `README.md:33`. The same dead name is in `tools/spec.py:121`,
`tools/spec_content.py:946,1096,1108,1130` — including two rendered terminal transcripts —
and `tools/book_data.py:4979`.

The *screenshots* were retaken correctly (`tools/cli_shots.py:46` runs `env version`); only
the prose around them was missed. **This is the highest-value item in the audit: user-facing,
five files, no risk** — and it is a regression introduced by the rename an hour before this
audit began.

### 8.2 Prose that has outlived its code

- `cli/lifecycle_cmds.py:1` — module docstring still opens *"``zcli-vsphere updates``"*.
- `cli/lifecycle_cmds.py:305` — `register(parent, env_app)` whose docstring promises *"the
  old top-level spelling kept as a hidden alias"* and whose body is `env_app.command(...)`
  followed by `del parent`. Both the promise and the parameter are dead. *(Also mine.)*
- `telemetry.py:3` — documents a `--debug` flag that does not exist (it is `-v/--verbose`).
- `detail.py:1219-1221`, `:1258`, `:1290` — three comments explaining a `U` binding that was
  removed with the feature (§2.3).
- `cli/inv_cmds.py:1189` — *"the same four the pane shows"* (§3.1).
- Function names still plural after the command rename: `updates_cmd`, `events_cmd`,
  `tasks_cmd`, `vm_tasks`, `vm_events`.
- `TODO.md:22` — *"615 tests, and almost none of them runs a command"*. There are 915, and
  `test_cli_commands.py` has 128. `tools/testcount.py` exists to prevent exactly this and is
  not wired into `TODO.md`.
- **`docs/shortcuts.md` asserts its own currency** — *"This describes what the application
  does today, checked against the code"* — and predates `S` (svMotion), `m` (mount), `+`
  (add datastore), `b` (expand rows) and `Shift+Q`. The keymap is fully enumerable from
  `actions.py` and each screen's `BINDINGS`. **Generate it or delete it**; a document that
  claims to be checked and is not is worse than none.

### 8.3 `tools/` itself

Judged on the agreed lower bar, it is in reasonable shape: `ruff` is clean, the generators
are data-driven, and the browser check exists and works. Two notes:

- `tools/webcheck.py` is an orphan — not referenced by any other tool, by `pyproject.toml`,
  or by CI; `tools/subset_font.py:161` lists the rebuild chain and omits it. It is genuinely
  useful (it caught two real bugs this month). **Name it in the rebuild chain or a CI job,
  or it will rot.**
- `tools/book_data.py` at 5,135 lines is now the second-largest file in the repository. Its
  size is inherent — it is 258 prose entries — but it is worth knowing that the build book
  is a bigger artefact than any module in the package.

---

## 9 · Backlog, in the order I would do it

**Now — user-facing or actively misleading (half a day, no risk)** — ✅ all five done,
2026-08-22, plus item 6 which they depended on. What each turned into:

1. ✅ `README.md` — the dead `updates` command, and fifteen others the audit had not
   counted. The table is generated by `tools/readme_commands.py` now, with a guard in
   `test_parity.py`; the guard for documented command *lines* immediately caught two more
   wrong flags in the new prose, which is the argument for both.
2. ✅ `render.py` — errors to `err_console()`, and `forget_console` resets both. The error
   console had to become a `_Console` too: it was outside the recorder, so `--svg` of a
   failing run was a picture of everything except the reason it failed.
3. ✅ Four keymap conflicts: vApp suspend `u`→`z`, host exit-maintenance `x`→`M`, services
   `r`/`e`/`d`→`R`/`b`/`B`, mount select-all `a`→`^A`, and the `nics` footer.
4. ✅ `template_cmds.py` — `across()` was the wrong tool (it raises for a single
   environment, and the catalog must list with no vCenter at all), so the loop stayed and
   learned the difference: `None` for unreachable, `?` in the table, `null` in the payload,
   the environment named on stderr.
5. ✅ `cli/lifecycle_cmds.py` — `register(env_app)`, `version_cmd`, both docstrings. And
   `env version --json` now emits `env` rather than the internal `_env`.
6. ✅ (from *Next*) The keymap guard discovers its modules: 22 modules, 39 screens, 181
   bindings, against 9 modules and 20 screens before. Its synonym map is grouped by
   gesture — forward, back, move — rather than by verb, because every clash it reported
   after widening was one gesture under nine different action names.

**Next — stop the drift recurring (one day, low risk)**

6. Widen the keymap guard to every `tui` module; make `pane_hints` visible to the footer
   guard (§4.1). *Do this before 7–9, or they will drift back.*
7. Add the Rich-style-name guard (§7).
8. Delete the certainly-dead symbols and the two test-only ones with their tests (§2.1, §2.2),
   the dead private parameters and the `expanded` feature with its three orphaned comments
   (§2.3).
9. `pane_title()` at the 11 hand-built sites; delete the `#help`/`#copy` re-declarations and
   the three padding overrides in `style.tcss` (§4.5).
10. `@guarded` on the twelve workers; move `inspector.py:130` inside its `try` (§5.2).

**Then — the duplication that costs the most (a few days, low risk each)**

11. One `render.step(...)` for the five step-printers (§3.2).
12. `pageview.copyables()` + a `RowActions` mixin (§3.3).
13. `render.tree_prefixes()` from `_snapshot_shape` (§3.4).
14. `plural`, `_ago`, MB→GB, `chip`, `_sum`, the lease pair, the spinner (§3.5).
15. `log.debug` in the swallowing handlers (§5.3); replace the `getattr` defaults that
    duplicate declared ones (§5.4).

**Structural — sequence matters (a week, medium risk)**

16. Convert the ~30 brittle `getsource` assertions to pilot assertions (§7).
17. The `tui` fixture and `settle()` helper (§7).
18. Split `cli/inv_cmds.py` along its own section headers (§6.2).
19. Split `DetailScreen`'s 54 renderers into `tui/pages.py` (§6.1).
20. Merge the CLI/TUI page builders type by type, with a section-name parity test (§3.1).

**Breaking, if you want them before PyPI**

21. `-n/--limit` everywhere with one default, and add it to `find`; `env test --all-envs`;
    `list --show` → `--fields`; `>`/`<` on the add-datastore wizard; `ctrl+y` on svMotion.
22. `vm templates` → `vm template list`; `tag create`/`vapp create` → `add`;
    `template force-sync` → `sync --force`; rename `vapp remove` so it does not sit beside
    `vapp rm` with the opposite blast radius.
23. `vm task`/`vm event` registered as the same callables as `task`/`event` with the type
    pre-bound, so there is one implementation and one set of filters (§4.8).

**Process**

24. `pyproject.toml:112` — add `C901` (`max-complexity = 15`) and `PLR0915` at a threshold
    just above today's worst offender. Nothing existing breaks, and the next 200-line
    function is caught at review rather than at the next audit.

---

## 10 · What I recommend against

- **Do not split `tools/book_data.py`.** 5,135 lines of prose data is not a code smell; it is
  258 written entries. Splitting it makes it harder to search and gains nothing.
- **Do not remove the global display state** (`_ICONS`, palette, `_console`). Threading a
  display context through 1,900 functions to fix a test-ordering hazard that has bitten
  twice, and is already handled by fixtures, is a bad trade.
- **Do not "fix" the 44% lazy imports.** They exist because the CLI must start fast and the
  package has real cycles. The cost is readability; the fix is a dependency graph in the
  docs, not 462 moved imports.
- **Do not chase the 445 `getattr` calls wholesale.** Only the ones shadowing a declared
  default (§5.4) are worth touching; the rest guard genuinely optional vSphere attributes,
  where defensiveness is correct.
- **Do not restructure the row `_`-prefix side channel** (§6.5). Sixteen keys across five
  modules works and is fast; a `TypedDict` would be pleasant and would change no outcome.
  Document it instead.
- **Do not delete `tools/webcheck.py`** because it looks orphaned. It caught two real bugs
  this month. Wire it in.
- **Do not convert all 101 `getsource` assertions.** Perhaps 30 are behavioural claims
  tested through source text and should move; the rest are genuine static analyses that
  cannot be expressed any other way, and they are some of the most valuable tests here.

---

## Method

- AST index of every module-level `def`/`class`/constant and every method, cross-referenced
  against all `.py`, `.md` and `.tcss` in `zcli_vsphere/`, `tests/`, `tools/`, `docs/`,
  `README.md` and `CHANGELOG.md`.
- Pairwise `difflib` comparison of 1,138 function bodies for near-duplicates; AST-shape
  hashing (docstrings stripped) for exact ones.
- `ruff --select ARG,F401,F811,F841,ERA001` over all three trees — clean apart from the
  `ARG` findings in §2.3.
- Empirical checks for every claim that could be run rather than read: the truncation claim
  (disproved, §3.1), the stdout-error claim (confirmed, §5.1), the README command
  (confirmed broken, §8.1).
- Three parallel explorations produced the raw findings; each was re-read against the source
  before it was written down here, and one was rejected.
