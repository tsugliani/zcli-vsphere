# WIP · design guards, release automation, TUI theming

**Session of 2026-08-23 → 24.** Written to reload context in another session. Delete it
when the work has landed and the next release is cut.

Hand-written, unlike everything else under `docs/` — see the note in `AGENTS.md §1`.

---

## Where things stand

Branch `design-and-release-guards`, 7 commits, merged to `main`; this note is the 8th, so
`git describe` reads `v0.3.0-8-g…`. At HEAD: **1037 unit tests pass**, `ruff` clean, every
generated artifact rebuilt.

`v0.3.0` is tagged and pushed, and all seven GitHub releases (v0.2.0 → v0.3.0) now carry
their `CHANGELOG.md` section as the release body, titled with the bare version.

`CHANGELOG.md` `[Unreleased]` is substantial — this is most of a 0.4.0.

## What was built

**Three release-time rules**, each a tool wired into something that always runs, with a
test that fails if the wiring is removed (`tests/test_release.py`):

1. `tools/svg_drift.py` — compares every committed capture against the last `v*` tag and
   writes `svg_drift_report.html` (before/after side by side, CLI and TUI sections, text
   diff per capture). Runs from `tests/svg_drift_plugin.py` after **every** pytest session.
   Never fails a run. `ZCLI_NO_SVG_DRIFT=1` silences it.
2. `tools/release_notes.py` — publishes a version's changelog section as the GitHub release
   body with `gh`. Fires from `.github/workflows/release.yml` on a `v*` tag push. Passes
   `--verify-tag`, so it can never create a tag.
3. `tools/agent_skill.py` — generates `.claude/skills/zcli-vsphere/SKILL.md` from the
   command tree. Regenerate as part of cutting a release; the file states the version.

**The design spec** — `design/README.md` (rules, palette, glyphs, keys), `design/tui.md`
and `design/cli.md` (every UI element named `zcli_*`, with wireframes and a
structure/displayed/constraints/impact section each).

**Guides** — `AGENTS.md` is the working guide; `CLAUDE.md` keeps only Claude-specific
material and points at it.

**Website** — `What's new` is an index; every version has its own page, plus **Current main
branch** at the top. Galleries are generated from the drift between consecutive tags.

**TUI** — every framework widget dressed on its bare type; toasts follow the theme;
expanders redraw instead of reloading; NIC labels measured; NIC pane gained `c`/`d`/`n`/`q`;
svMotion's progress layout matched to vMotion's; every power action confirms; destructive
actions marked on `zcli_confirm`; unavailable actions greyed out and silent.

**CLI** — `-vv` (TRACE) now logs call arguments and property paths, and names any property
read the prefetch missed. VM pages gained a read-only `DATA SETS` section.

## Decisions worth not relitigating

- **`design/`, not `docs/`.** `docs/` is generated output, excluded from the sdist, and
  `AGENTS.md` tells agents never to hand-edit it.
- **`zcli_*` names are vocabulary, not a rename.** The code was deliberately *not* renamed;
  each element's **Today** line in the design files maps the name to today's widget and id.
  Converge as parts are next touched.
- **Context shortcuts may reuse a letter.** The app-wide one-key-one-meaning rule is for
  global and navigation keys. `c`/`d` in the NIC pane are listed in that guard's exception
  set with the reason.
- **Destructive warning lives on `zcli_confirm`**, not in `zcli_actions` — a red row
  colours a choice nobody has made yet.
- **Data sets get no pane.** Listing them on the page is a different question from driving
  them, which stays a CLI job.
- **Six of the eight commits are not green alone** — generated artifacts are rebuilt in the
  seventh, which is this repo's existing pattern. The eighth is this note, and touches no
  code.

## Known gaps

- **No TUI snapshot for object-gated sections.** The demo fixture carries no managed
  objects at all, so `DATA SETS`, `OVF PROPERTIES` and the storage detail rows are invisible
  to every screen picture the suite takes. Unit tests cover the row logic; the live suite is
  where they are seen drawn. Fixing this properly means giving the demo fixture stand-in
  objects — a real piece of work, not a line.
- **56 captures changed and 5 added since `v0.3.0`.** Mostly the `Static` restyle
  (Textual's `#121212` → this app's panel colour). Review the drift report before tagging.
- **`n` still means "no" on confirmation dialogs** as well as opening the NIC pane. Allowed
  in the guard with a reason: the dialog is modal, so the two can never be on screen at
  once.

## Next, when picking this up

1. `uv run python tools/svg_drift.py --open` and read what moved since `v0.3.0`.
2. Decide whether `[Unreleased]` is a 0.4.0. If so: bump `zcli_vsphere/__init__.py`, cut the
   heading, add a `Release` with highlights to `tools/site_data.py`, then
   `tools/agent_skill.py`, `tools/build_site.py`, `tools/gallery.py`, and the README badge.
3. Tag and push — the workflow publishes the notes.

## Environment trap

An invalid `GITHUB_TOKEN` is exported on this machine and `gh` prefers it over the stored
login, so every call returns `401 Bad credentials` while `gh auth status` reports a
logged-in account underneath it. Use `env -u GITHUB_TOKEN gh …`. `tools/release_notes.py`
already detects this and says when it works around it.

## Commands

```sh
uv run pytest                                  # ~6 min, 1037 unit tests
uv run ruff check zcli_vsphere tests tools
uv run python tools/svg_drift.py --open        # what moved since the last release
uv run python tools/release_notes.py --check   # every tag has a changelog section
uv run python tools/agent_skill.py --check     # the skill matches the command tree
```
