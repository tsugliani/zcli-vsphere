# The keys

What a keystroke may mean, and where. This file is the *rules* — deliberately without a
binding table. The bindings themselves are walked out of the code by `tools/keymap.py`
and printed by the website's shortcuts page; a table written here would be a second copy
with no test underneath it, which is exactly what the file this replaces died of — it
opened with "checked against the code" and did not mention the `Q` that quits the app.

The history that shaped these rules: before the overhaul, 22 keys carried more than one
meaning and sixteen were genuine conflicts — `e` was *edit* and also *reset a VM*, `d`
was *delete a catalog entry* and also *destroy a VM*. Every rule below exists because its
absence was pressed, at least once, on a real vCenter.

---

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
*and* to this file's list, with the reason — the guard fails until both agree. Then
regenerate the shortcuts page (`tools/build_site.py`); parity fails until it is current.

## What holds this up

| Guard | Fails when |
| --- | --- |
| `test_no_key_means_two_different_things` | a global or navigation key picks up a second meaning |
| `test_no_operation_can_be_run_by_a_single_letter` | an operation is reachable by a bare key |
| `test_context_keys_are_written_down_in_both_places` | this file and `tools/keymap.py` disagree about an exception |
| `test_the_keys_page_lists_exactly_what_the_app_binds` | the website's shortcuts page falls behind the code |
