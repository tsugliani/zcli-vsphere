# TODO

Work that is wanted but not built. Anything finished moves to [CHANGELOG.md](CHANGELOG.md);
the reasoning behind what is already built lives in the build book,
[docs/screens.html](docs/screens.html).

Entries say what the feature is for and what is known to be hard about it. An entry with no
open questions is either trivial or has not been thought about yet.

---

## Cross-vCenter vMotion

Move a running VM from one vCenter to another — the operation the vSphere client calls
*Migrate → Cross vCenter Server export*, and the reason two vCenters are ever open side by
side in this tool.

**Why here.** The explorer already draws every connected environment in one tree, and every
row carries the session it came from (`row["_session"]`). Picking a VM under one vCenter and
a host under another is the one gesture this app can make that the client makes awkwardly,
and it is the natural payoff for the multi-environment work that is already done.

### What it involves

- `RelocateVM_Task` with a `VirtualMachineRelocateSpec.service` — a
  `ServiceLocator` carrying the destination's URL, instance UUID, and credentials or a
  session token. The existing `ops.relocate` handles the same-vCenter case and is the
  right place to grow from; the spec gains `service`, and everything else — host, pool,
  datastore, folder — is resolved against the *destination* session rather than the VM's own.
- Per-disk and per-NIC placement: a cross-vCenter move needs `RelocateSpec.disk` entries
  and a `deviceChange` mapping every NIC onto a network that exists on the far side. Names
  will not match between estates; this needs the same explicit mapping the OVA importer
  already asks for, and should reuse its picker rather than grow a second one.
- Compatibility is `QueryVMotionCompatibilityEx` / `CheckRelocate_Task`. Ask before
  offering, not after failing — the same rule the maintenance-mode pre-flight follows.

### Open questions

- **Credentials for the far side.** A `ServiceLocator` wants a username and password or a
  token for the destination vCenter. Both environments are already registered here, so the
  material is in hand — but it is currently only ever used to open a session, never handed
  to another vCenter. That is a real change in what this tool does with a stored secret and
  should be decided deliberately, not fallen into. A token from
  `SessionManager.AcquireCloneTicket` on the destination may avoid sending the password at
  all; worth checking what the API actually accepts.
- **Where it lives.** An action on the VM (`x`) is the obvious home, but every other action
  in that pane acts within one vCenter. This one needs a destination picker spanning
  environments — closer to the deploy wizard than to a one-key action.
- **Enhanced linked mode vs. detached.** Two vCenters in the same SSO domain behave
  differently from two that are not; the second case is the one this tool is most likely to
  meet (a lab and a provider), and is the harder one.
- **Failure midway.** A cross-vCenter move that fails after the copy has started leaves
  state on both sides. What this tool says about that matters more than the happy path.

### Not in scope

- Bulk migration. One VM, chosen deliberately, is the whole point; a loop over forty of them
  is a different tool with different confirmations.
- Anything that changes the VM as it moves — resizing, renaming, re-platforming. A move
  moves.
