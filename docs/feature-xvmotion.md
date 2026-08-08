# Cross-vCenter vMotion — workbook

Branch `feature-xvMotion`. Living notes: what was tried, what the API actually said, what
changed as a result. Newest findings at the bottom of each section.

Scope, from the request:

- Use `AcquireCloneTicket` rather than sending the destination password, if the API allows.
- Map everything about the source VM, then map it onto the destination.
- `xvMotion` in the VM's actions pane, opening a multi-phase wizard.
- Warn that a matching portgroup *name* is not a matching network.
- Prove it by deploying `xvtest-01` / `xvtest-02` from template `zbox-13.6` on `timetest`
  and migrating them to `cloud`, onto `VM Network`.

---

## Log

### Day 1 — what the API allows

**Environments.** `timetest` (source) and `cloud` (destination), both vCenter 8.0.3, both
zpods. `lab-a` stays out of this: it is read-only and its vMotion network cannot reach
either (see [TODO.md](../TODO.md) §3).

**Credentials.** `SessionManager.AcquireCloneTicket` exists on both and returns a
`cst-VCT-…` string, 108 characters. `ServiceLocator` accepts two credential kinds:
`NamePassword(username, password)` and `SAMLCredential(token)`. A clone ticket is neither —
it is the mechanism the vSphere client uses to hand a session to a console or a plugin, and
it authenticates to the vCenter that *issued* it.

Whether the destination accepts one in a `ServiceLocator` is the first thing to settle, and
it is settleable without migrating anything: `VirtualMachineProvisioningChecker.CheckRelocate_Task`
takes the same `RelocateSpec` and validates it. That call is also the pre-flight the feature
needs, so the probe is not throwaway work.

**Result: it does not work, and the request cannot be met as asked.** Measured with
`CheckRelocate_Task` between `timetest` and `cloud`, which validates a spec without moving
anything:

| credential offered | destination's answer |
|---|---|
| clone ticket as `SAMLCredential(token=…)` | `A general system error occurred: syntax error` — a clone ticket is not a SAML assertion |
| clone ticket as the password in `NamePassword` | `Cannot complete login due to an incorrect user name or password.` |
| `NamePassword(username, password)` | **accepted** — and returned real findings (see below) |

`AcquireCloneTicket` issues a ticket for cloning a session *to the vCenter that issued it*,
through `CloneSession`. `ServiceLocator` does not take one; the schema offers exactly two
credential kinds and neither is a ticket. The SAML route wants a Hold-of-Key assertion from
the destination's STS, which is a signed WS-Trust exchange — no library for it is present
here (`pyVim.sso`, `vmware.vapi` are all absent), and in any case that path exists for
vCenters inside one SSO domain. `timetest` and `cloud` are in different domains
(`timetest.zpod.io` and `cloud.zpod.io`), which is the case this feature is being built for.

So the password goes to the source vCenter, over TLS, exactly as the vSphere client does it
when it prompts for the destination credentials in the same flow. **That is a real
disclosure and the wizard must say so out loud** rather than doing it quietly — see the
mockup's phase 2.

**The pre-flight already earns its keep.** The accepted attempt came back with two genuine
faults for a VM picked at random:

    vim.fault.CannotAccessNetwork      network 'DVSwitch: 50 1d ac …' is not accessible
    vim.fault.FeatureRequirementsNotMet  target host does not support the VM's hardware requirements

Which is the whole argument for building `CheckRelocate_Task` into the wizard as its own
phase: vCenter will tell us what is wrong, in its own words, before anything moves.


### Day 1 — built

- `zcli_vsphere/xvmotion.py` — describe the source, build the spec against the
  *destination* session, ask `CheckRelocate_Task`, run the move.
- `zcli_vsphere/tui/xvmotion.py` — the five-phase wizard.
- `X` in the VM actions pane. `x` is the pane itself; a migration to another vCenter is not
  something a neighbouring keystroke should start by accident.
- `zcli-vsphere vm xvmotion REF --to ENV …`, with `--check` to stop after the pre-flight.
  Not optional extra work: the parity test requires every TUI action to have a CLI
  command, and it was right — this is also what drove the live test below.

Two things generalised on the way, both because a third case would have been worse than
the change: `Choice` gained a `Changed` message (a wizard whose later fields depend on an
earlier answer cannot wait for submit), and the detail screen's action runner stopped
special-casing letters for entries that open a screen — the table says `opens` now.

### Day 1 — the live test

Deployed from the catalog on `timetest`, `zbox-13.6`, hostname set, no address so the guest
takes DHCP:

    vm deploy --template zbox-13.6 --name xvtest-01 --cluster Cluster --datastore NFS-01 \
              --network "VM Network=VM Network" --props guestinfo.hostname=xvtest-01 …

Both VMs powered on. Then, both migrated `timetest → cloud`, live, onto `VM Network`:

    vm xvmotion xvtest-01 --to cloud --pool Cluster --folder /Datacenter/vm \
                          --datastore NFS-01 --network "VM Network=VM Network"

    ✓ nothing raised against this plan
    ✓ xvtest-01 is now on cloud          2m00s
    ✓ xvtest-02 is now on cloud          2m04s

Both arrived, powered on, running on `esxi13.cloud.zpod.io`. **It works.**

### Day 1 — what the live test proved, which is the point

`xvtest-01` arrived on `cloud` holding **10.60.208.50**. Every other VM on `cloud` is on
`10.60.60.x`; 10.60.208.x is a `timetest` address. The migration succeeded, vCenter raised
nothing at any point, and the guest came up on a network where its address meant nothing.

Exactly the trap this feature was asked to warn about, reproduced on the first run without
trying. Both sides call the network `VM Network`, both put it on a `DSwitch`, both on
VLAN 0 — and they are different networks.

So the warning stopped being prose and became evidence. `network_warnings` now reads the
destination portgroup's own member list, takes what those VMs answer on, and compares:

    network  nic0  the guest holds 10.60.208.50; VMs already on VM Network are on
                   10.60.60.x — expect it to arrive with an address that does not belong
                   there until it renews

Writing that found two bugs in it, both of which would have made it silently useless:

- The VM collector does not fetch `network`, so scanning VMs for their networks matched
  nothing and returned an empty list — indistinguishable from a quiet network. It reads the
  portgroup's `vm` list instead.
- `guest.net` is empty on precisely the VMs this is about: a guest whose networking has
  just broken often still reports a primary address while reporting no per-adapter detail.
  With a single NIC there is no ambiguity, so it falls back to `guest.ipAddress`.

**Footnote worth keeping:** checked again later, `xvtest-01` holds `10.60.60.50`. DHCP
renewed and the guest recovered on its own. With a static address it would not have — which
is the difference between a warning and a broken machine, and why the wording is "until it
renews" rather than "it will be fine".


### Day 1 — the return trip, and three more faults

Both VMs migrated back, `cloud → timetest`, live, onto `VM Network`:

    ✓ xvtest-01 is now on timetest       2m20s
    ✓ xvtest-02 is now on timetest       2m14s

Round trip complete, four migrations, no failures. Both arrived holding `10.60.60.x` — a
`cloud` address — on a `10.60.208.x` network, which is the same trap in the other
direction and the second half of the proof.

Testing the return trip found three things the first pass did not.

**1. The CLI never printed the network advice.** The library computed it; the command was
never wired to it, because an edit's anchor missed and nothing said so. Every pre-flight up
to this point had reported a clean bill on migrations that were about to strand a guest on
the wrong subnet. Fixed, and the printing is now `preflight_lines`, a module-level function
tested by what it prints — the first test written for it read the command's source for the
words `network_warnings`, which is the habit this suite has been audited for twice.

**2. vCenter reports the same fault once per candidate host.** `NoGuestHeartbeat` arrived
twice from a three-host cluster. The same sentence twice reads as two problems; on a large
cluster it would read as ten. Deduplicated on (severity, kind, message).

**3. The subnet warning silenced itself, exactly when it mattered.** `xvtest-02` got no
warning on the return trip. The reason is worth keeping: `xvtest-01` had landed on
`timetest` twenty minutes earlier and was *still holding its old `10.60.60.50`* — so the
destination network's evidence now contained the source's prefix, the guest's prefix was
"present among the residents", and the test passed. The first VM's unrenewed lease silenced
the warning for the second.

Membership in a set was the wrong test. It compares against the *prevailing* subnet now,
and shows the counts so the reasoning is visible:

    the guest holds 10.60.60.52; 4 of 5 VMs on VM Network are on 10.60.208.x and 1 on
    10.60.60.x — expect it to arrive with an address that does not belong there until it
    renews

And a guest that reports no address at all now says so, rather than producing silence that
reads as "checked and fine".

### Where it stands

Working, four live migrations both directions, 13 tests each verified to fail with its fix
reverted. Still open, and none of it discovered by guessing:

- The wizard has been exercised by its renderers and its model, not by a human driving all
  five phases against two live vCenters. That is the next test.
- `--check` is the only dry run. There is no way to ask "what would you map?" without
  naming every option.
- Nothing cleans up after a migration that fails midway; the workbook's original open
  question about half-moved state is still open, because nothing has failed midway yet.


### Day 2 — the wizard had never been opened

Reported after trying it in the TUI: `X` on `xvtest-01` →

    AttributeError: 'NoneType' object has no attribute 'render_strips'

Two faults, both invisible to everything written so far, because everything written so far
tested the wizard's *renderers* and its *model* and never opened the screen.

**1. `_render` is Textual's.** The phase renderer was called `_render()`. So is
`Widget._render` — the internal that turns a widget into its visual, called by
`_render_content`. Overriding it returned `None`, and `Visual.to_strips` then failed on the
screen itself. The message names nothing in this codebase and points at no line of it;
finding it took bisecting the compose (which passed), then `on_mount` (which passed), then
the screen object itself — where the traceback frame finally read `widget =
XvMotionWizard()`, `visual = None`.

Renamed to `_paint`. And the general form is now a test: nothing in `zcli_vsphere.tui` may
define a name that `Widget` or `Screen` defines privately. The public surface — `compose`,
`render`, `on_*`, `action_*` — is meant to be overridden and this app does so everywhere;
the machinery underneath is not, and a plausible-looking private helper is exactly what
collides with it. `docs/shortcuts.md` already carried the same lesson about `action_back`.

**2. The phase keys never arrived.** `→` and `←` were bound to walk the phases. A
`VerticalScroll` binds both for scrolling, so the wizard's own body swallowed them and the
phase never changed — and `←` is *back* on every other screen in this app, so the choice was
wrong twice over. `>` and `<` now, claimed by nothing: not the scroller, not an Input, not
the keymap.

Then driven properly, against `timetest` and `cloud`, for the first time:

    phase 1 SOURCE       'IDENTITY'                       fields=[]
    phase 2 DESTINATION  'choose an environment …'        fields=[xvm-env]
    phase 3 PLACEMENT    'every object below is resolved…' fields=[pool, folder, host, datastore]
    phase 4 NETWORKS                                      per-network: xvm-net-VM-Network
    phase 5 PRE-FLIGHT   'press r to ask the vCenter …'
    destination connected: cloud — 1 cluster, 8 folders, 1 datastore

The walk is a test now, run without a vCenter, and it fails if either fault returns.

**What this says about the earlier claim.** The commit that added the wizard said it was
built and tested. It was — its renderers were, its model was, its CLI twin was, and the
migrations it describes really happened. The screen itself had never been opened, and one
line in the workbook said exactly that under "still open". That line was right and should
have been read as a defect rather than as a plan.


### Day 2 — arrows, and testing both surfaces

**Arrows for the phases, as asked.** They were changed to `>` and `<` because a
`VerticalScroll` binds left and right for scrolling and was swallowing them. That was
solving the wrong half: `priority=True` on the screen's bindings makes it see them before
the focused widget does, which is exactly the relationship wanted — the pane still scrolls
vertically with PgUp/PgDn and Home/End, and has nothing horizontal to scroll. `>` and `<`
stay as aliases; they cost nothing.

The test for it needed a second look. It passed *without* the fix, because with narrow
fixture content there is nothing to scroll horizontally, so Textual leaves the container's
arrow bindings inactive and they bubble to the screen anyway. Against a real vCenter the
content is wider, the container can scroll, and it eats them. So the walk is kept — it
proves the phases advance — and the `priority` flag is asserted directly, with the reason
written down, rather than inferred from a walk that would pass either way.

**Tests on both surfaces, from now on.** The wizard had a driven walk; `vm xvmotion` had a
renderer test and nothing that ran the command. The command now has its own: it refuses a VM
with blockers before asking the destination anything, names the networks it could have used
when a mapping is wrong, falls back to a same-named network only as a convenience, stops at
`--check` without moving anything, and refuses when the destination reports an error.

Those go through `main()` rather than the Typer app, because `main` is where a `ZcliError`
becomes the message and exit code an operator actually gets — a test that stops at `app()`
measures a traceback nobody ever sees. No test in this repo had invoked a command before;
the suite checked that commands *exist* and that every TUI action has a CLI twin, which is
parity of features and not of coverage.


### Day 2 — nothing could be chosen

Reported: Enter does nothing, in any phase. Two faults, and a third found by fixing them.

**1. The scroll container kept focus for the life of the wizard.** `Choice` opens its
picker on Enter and needs focus to see it, and nothing ever moved focus off the body — so
every phase looked answerable and answered nothing. Each phase now focuses its first
visible field, and a phase with no fields focuses the body so PgUp/PgDn still scroll it.

**2. The destination field had `options` but no `rows`.** `Choice.action_pick` returns
immediately without rows. So even once focused, that field would have taken the keystroke
and done nothing — a field that looks ready and is not.

**3. Found while driving it: the folder field offered every folder on the destination.**
Including the datastore, network and host trees. Driving the wizard picked
`/Datacenter/datastore`, which vCenter accepts into a plan and refuses at the end of the
copy. `deploy.vm_folders` already had the rule; the wizard was not asking it.

And then the reason the standing rule exists. The TUI got that fix; the CLI did not, and
`--folder /Datacenter/datastore` still migrated happily. The test written for the CLI half
failed the moment it was written, which is the whole argument for writing it. Both surfaces
refuse it now, and the refusal names the VM folders that would have worked.

Driven live afterwards, all the way through:

    focused on phase 2: Choice xvm-env      enter → ChildPicker → plan.env_name: cloud
    #xvm-pool       -> 'Cluster'
    #xvm-folder     -> '/Datacenter/vm/dfgdfgdfg'
    #xvm-datastore  -> 'NFS-01'
    focused on phase 4: xvm-net-VM-Network  networks mapped: {'VM Network': 'VM Network'}
    plan ready: True | missing: []


### Day 2 — the wizard commits on Enter, and the pre-flight runs itself

Asked for: a progress bar for the migration, Enter for the final commit rather than a
private letter, and the pre-flight as a phase you walk into rather than a key you have to
know about. All three, plus a fault the first of them exposed.

- **Enter migrates**, on the last phase. It is what commits the major action on every other
  screen here; a lone `m` made the biggest thing on this screen the only one with its own
  key. The footer now changes with the phase, because `enter` chooses a value on the phases
  with fields and commits on the one without, and a footer saying both would be wrong
  everywhere.
- **The pre-flight runs on entering its phase.** It copies nothing and it is the only thing
  that phase is for, so requiring a keystroke first was a step that could only be forgotten.
  `r` remains, for asking again after stepping back and changing something.
- **The migration is a bar**, not a percentage in a status line. A cross-vCenter move copies
  every disk over the network — two minutes for 16 GB on this pair — and a bar is the one
  thing on screen that says at a glance whether it is working or has gone wrong.

**And the fault.** `enter` was bound screen-wide, so on any phase where focus was not on a
field — phase 1 has no fields at all — it reached `action_migrate`. With a plan already
answered, that is a gigabyte moving because somebody pressed Enter to dismiss something.

It did not stay hypothetical: a probe script pressing Enter to work a picker migrated
`xvtest-01` to `cloud` at 03:23, unasked. The app log named the moment, which is the only
reason it was noticed at all rather than found later as a VM in the wrong place:

    03:22:52  pre-flight for xvtest-01 → cloud: 0 error(s), 0 warning(s)
    03:23:00  xvMotion xvtest-01: esxi11.timetest.zpod.io → cloud (1 disk(s), 50 GB)

`check_action` refuses `migrate` off the last phase now, so the binding is inert everywhere
else rather than merely guarded inside the handler. The VM was migrated back.


### Day 2 — the fault was carrying the answer all along

Reported from a migration to `vcf910400`:

    ✗ FeatureRequirementsNotMet
      The target host does not support the virtual machine's current hardware requirements.
    ⚠ MigrationFault
      A warning or error occurred when migrating the virtual machine.

Neither sentence names anything an operator can act on. Both were the fault's `msg`, which
is the generic summary — and the specific explanation was inside the same object, unread:

    faultMessage[0].message
      "The destination virtual switch version or type (VDS 9.1.0) is different than the
       minimum required version or type (VDS 8.0.3) necessary to migrate VM from source
       virtual switch."
    featureRequirement[0]
      key='switchversion' featureName='switchversion' value='Num:Match:0xc'

That is the answer: a VM on a VDS 8.0.3 cannot be moved onto a VDS 9.1.0 portgroup. And
the warning that said nothing turns out to be the MTU mismatch this workbook had written
down as a prerequisite worth checking — vCenter checks it, and was telling us.

`Finding` carries `detail` and `hosts` now. The per-host answers are *grouped* rather than
deduplicated: one fault about the VM arrives once per candidate host, and collapsing them
loses which hosts it applies to while keeping them all reads as ten problems. Both surfaces
render it:

    error   FeatureRequirementsNotMet  The target host does not support …
            The destination virtual switch version or type (VDS 9.1.0) is different than
            the minimum required version or type (VDS 8.0.3) …
            requires switchversion = Num:Match:0xc
            on esxi11.vcf910400.zpod.io, esxi12.vcf910400.zpod.io, esxi13.vcf910400.zpod.io
    warning MigrationFault  A warning or error occurred …
            The source and destination hosts have different vMotion vNIC MTU configurations.

**Which adds a prerequisite to [TODO.md](../TODO.md) §2 that was missed:** the distributed
switch version has to be compatible between the two estates, and a newer destination VDS is
not backwards compatible for an incoming VM. Checkable in advance — both sides' switch
versions are already collected — and worth doing, because this is the fault an operator
meets when the two vCenters are on different releases, which is the normal case for a lab
and a provider.


### Day 2 — the tree stops being a photograph

Reported: with `cloud` and `timetest` both in the tree, migrating `xvtest-01` between them
left it drawn under the source. The explorer read the inventory once and drew it;
everything after that was a lie of omission.

`WaitForUpdatesEx`, not a timer — the same mechanism the Tasks view already uses, pointed
at the inventory. A poll would have cost nine batched queries per environment per tick
whether or not anything moved, and still missed everything between two ticks.

One watcher per connected environment, on its own property collector (the mechanism is
stateful per collector, and sharing the session's would corrupt the batched reads
everything else depends on). It watches six types and only the properties the tree is
drawn from: `summary.quickStats` moves constantly, the explorer shows none of it, and
waking the app for it is a poll with extra steps.

Two decisions that are not obvious from the mechanism:

- **The watcher does not decide what a change means.** It reports which tags are now stale
  and whether anything appeared or vanished; the screen decides whether that is worth a
  rebuild. Working out that "parent changed" means "redraw this branch" belongs where the
  branches are.
- **Rebuilds are coalesced.** A migration emits a burst — the VM leaves one vCenter,
  arrives at the other, changes host, changes power state — and rebuilding on each would
  redraw the tree four times and move the cursor under the reader's hands. One timer,
  0.4 s, restarted by each update.

Armed on both vCenters and a real migration run underneath it:

    armed; migrating xvtest-01 cloud → timetest …
    migration done at 137.3s
      136.9s  timetest  tags=['tpl', 'vm'] structural=False
      137.0s  cloud     tags=['tpl', 'vm'] structural=True

The source saw it leave, the destination saw it settle, both within a tenth of a second of
the task completing.


### Day 2 — the last phase says what changes

Asked for: a recap above the progress bar — source on the left, destination on the right —
with the bar full width beneath, so it reads as the VM crossing between them.

Two columns, because the question on the last phase is not *what did I choose* but *what
changes*. A single list of answers makes the reader hold the source in their head while
reading the destination; side by side, the differences are the lines that do not match and
they are found by looking rather than by remembering. A value that does not move says
`unchanged` rather than repeating itself, so a column of identical text does not bury the
two or three lines that matter:

                  timetest                        cloud

       host       esxi11.timetest.zpod.io       → chosen by DRS
       folder     /Datacenter/vm                → workloads
       datastore  NFS-01                        → NFS-02
       nic0       VM Network                    → Prod-10

Only what a migration can change. The first version listed the name, the CPU, the memory
and the disks too, all of them reading `unchanged` — four rows that can never differ,
against three that can, in a table whose whole job is showing the differences. A VM keeps
its name and its hardware when it moves; phase 1 still lists all of it for anyone checking
what is being sent.

The label column is measured rather than fixed. `cpu · memory` was twelve characters
against an eleven-cell column and pushed its value out of line with every row above it —
the third time in this app a guessed column width has done exactly that, so the test
asserts the rows start in one column rather than asserting a number.
