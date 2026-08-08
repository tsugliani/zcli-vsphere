# TODO

Work that is wanted but not built. Anything finished moves to [CHANGELOG.md](CHANGELOG.md);
the reasoning behind what is already built lives in the build book,
[docs/screens.html](docs/screens.html).

Entries say what the feature is for and what is known to be hard about it. An entry with no
open questions is either trivial or has not been thought about yet.

---

## Test coverage: the CLI is barely executed

Measured, not estimated:

| | count | actually exercised |
|---|---|---|
| CLI commands | 114 | **9 and counting** — the destructive ones first |
| TUI screens | 31 | 14 pushed and driven with real keystrokes |

615 tests, and almost none of them runs a command. What *is* covered is the layer beneath —
`ops`, `inventory`, `xvmotion`, `metrics`, the renderers — plus structural parity: every TUI
action has a CLI command (`test_every_tui_action_has_a_cli_command`), every command exists
and has help, every footer key is bound. That catches a great deal. It does not catch a
command whose argument parsing is wrong, whose refusal never fires, or whose output shape
changed — which is exactly the class of fault `vm xvmotion` had twice in one afternoon: a
folder rule the TUI applied and the CLI did not, and network advice the library computed and
the command never printed. Both were found by the first test that ran the command.

**In progress.** `tests/test_cli_commands.py` carries the harness: invoke through `main()`,
because that is where a `ZcliError` becomes the message and exit code an operator actually
gets, and record at `_bulk`, the funnel every acting command passes through. Use a real
`config.Environment` rather than a stand-in — the fields a command reaches for are not
guessable, and a missing one surfaces as an unhandled `AttributeError` instead of the
behaviour under test.

Covered so far: `vm rm`, `vm off`, `template sync`, `template unsync`, `env rm`. Each pass
has found something — `vm rm --filter` was impossible, and the `--filter` shape is worth
checking on every command that offers it.

Still to do, roughly in order of what a missing test costs: `template force-sync`,
`env add` / `env edit`, `vapp rm` and `vapp off`, `alarm ack` / `alarm clear`, the `tag`
mutations, `vm disk grow`, `vm net add` / `disconnect`, `vm hw iso`. Then the listings.

The seventeen screens never pushed are the smaller half of the gap: `ConsoleScreen`,
`FilterScreen`, `OptionPicker`, `TemplateForm`, `ConfirmScreen` among them.

---

## Cross-vCenter vMotion

Move a running VM from one vCenter to another — the operation the vSphere client calls
*Migrate → Cross vCenter Server export*, and the reason two vCenters are ever open side by
side in this tool.

**Why here.** The explorer already draws every connected environment in one tree, and every
row carries the session it came from (`row["_session"]`). Picking a VM under one vCenter and
a host under another is the one gesture this app can make that the client makes awkwardly,
and it is the natural payoff for the multi-environment work that is already done.

**What makes it hard is not the call.** It is one `RelocateVM_Task`. Everything below is
about the twenty-odd things that have to be true between two estates before that call can
succeed — and about saying which of them is false, in advance, instead of letting vCenter
fail the migration halfway.

---

### 1. Parameters the call itself needs

`vm.RelocateVM_Task(spec, priority)` where `spec` is a `vim.vm.RelocateSpec`. Every field
below is optional in the schema; what makes the move *cross-vCenter* is `service` being set.
Field names verified against the pyVmomi in this repo, not from memory.

| Field | Holds | Notes |
|---|---|---|
| `service` | `vim.ServiceLocator` | The destination vCenter. Presence of this field is what turns a local relocate into a cross-vCenter one. |
| `service.instanceUuid` | destination `about.instanceUuid` | Identifies the target vCenter. Readable today from the second session. |
| `service.url` | `https://host:443/sdk` | From the registered environment. |
| `service.credential` | `ServiceLocator.NamePassword(username, password)` | **The open question — see §4.** |
| `service.sslThumbprint` | SHA-1 of the destination certificate | Or `sslCertificate` with the PEM. Obtainable without a session. |
| `folder` | destination `vim.Folder` | Resolved in the *destination* session. Required when crossing vCenters — the VM needs somewhere to be registered. |
| `pool` | destination `vim.ResourcePool` | |
| `host` | destination `vim.HostSystem` | Optional if DRS places it, but naming one avoids surprises. |
| `datastore` | destination `vim.Datastore` | Default for anything `disk[]` does not name. |
| `disk[]` | `RelocateSpec.DiskLocator(diskId, datastore, diskBackingInfo, profile)` | Per-disk placement. Needed whenever the VM's disks should not all land on one datastore. |
| `deviceChange[]` | `VirtualDeviceConfigSpec` per NIC | Re-backs every NIC onto a destination network. **Not optional in practice** — see §3. |
| `profile[]` | storage policy | Destination policies, not source ones. |
| `cryptoSpec` | encryption | Only for encrypted VMs; needs a key provider the destination trusts. |
| `diskMoveType` | move vs. clone semantics | Leave unset for a plain move unless there is a reason. |

Every managed object in that table is a reference **in the destination vCenter**. The
existing `ops.relocate` resolves them in the VM's own session, which is exactly the thing
that has to change.

---

### 2. Prerequisites to validate — and how

The point of writing these down is that each is checkable before offering the migration.
The maintenance-mode pre-flight already sets the precedent: work out what will fail while
there is still time to say so.

#### Identity and trust

| Check | How | Fails when |
|---|---|---|
| Both vCenters ≥ 7.0 U1c | `content.about.apiVersion` | Older pairs need a shared SSO domain and the classic path. |
| Destination ≥ source version | `about.apiVersion` both sides | Newer → older is not supported. |
| Same or different SSO domain | `content.setting` STS URL | Same domain (Enhanced Linked Mode) can skip credentials; different domains must supply them. |
| Destination certificate | TLS handshake, SHA-1 digest | Needed for `sslThumbprint`. Cheap, no session required. |
| Privileges on both sides | `AuthorizationManager.HasPrivilegeOnEntity` | Source needs `Resource.HotMigrate`; destination needs `Resource.AssignVMToPool`, `Datastore.AllocateSpace`, `Network.Assign`, `VirtualMachine.Inventory.Create`. Worth checking explicitly — this app has already been bitten by a limited account failing an operation only at the moment it ran it. |

#### Network — the one that actually stops people

| Check | How | Fails when |
|---|---|---|
| A vMotion-enabled vmknic on both sides | `host.config.virtualNicManagerInfo.netConfig` where `nicType == "vmotion"` | Already collected by `hostinfo.gather`. |
| Those vmknics can reach each other | Their addresses and masks; ultimately `vmkping` | Two private ranges on different sites with no tunnel. |
| MTU agreement end to end | `vnic.spec.mtu` on both sides | 9000 one side, 1500 the other: jumbo frames dropped mid-transfer. |
| Ports open | documented, not checkable from here | vMotion TCP 8000 host↔host, NFC 902, 443 between vCenters. |
| Latency ≤ 150 ms RTT | documented; measurable if it matters | Long-distance vMotion; Enterprise Plus. |

#### Compute

| Check | How | Fails when |
|---|---|---|
| CPU compatibility | `summary.hardware.cpuModel` both sides, cluster `configurationEx.evcMode`, per-VM EVC on `config.cpuFeatureMask` | Different CPU generations with no EVC baseline covering both. |
| VM hardware version supported | `config.version` vs destination host `config.product` | A vmx-21 VM cannot land on a 7.0 host. |
| Destination capacity | cluster/host `summary.quickStats` | Admission control refuses. |
| No passthrough | device list: vGPU, DirectPath I/O, SR-IOV | These block vMotion entirely. |
| Not FT-protected, not MSCS/shared-bus | `config.hardware.device` bus sharing, FT state | Not migratable. |

#### Storage

| Check | How | Fails when |
|---|---|---|
| Free space at the destination | `summary.freeSpace` vs `summary.storage.committed` + `uncommitted` | Obvious and still worth saying before the copy starts. |
| No physical-mode RDM, no multi-writer disk | `VirtualDisk.backing` type, `sharing` | Cannot be relocated to another datastore. |
| Nothing attached that only exists on the source | CD-ROM backing, content-library ISO | The same "connected CD-ROM pins this VM" the maintenance pre-flight already reports — reuse it. |
| Snapshots | `vm.snapshot` | Supported, but worth stating what will happen to the tree rather than discovering it. |
| Encryption / vTPM | `config.keyId`, vTPM device | The destination needs the same key provider. This is a hard stop, not a warning. |

#### Networks the VM is on

Every NIC needs a destination network chosen explicitly. Names will not match between
estates — that is the normal case, not the exception — and the tool already has the picker
for exactly this shape of problem in the OVA importer. Reuse it rather than growing a second.

---

### 3. What this means for the two registered environments

Measured, read-only, on the environments configured here — as an example of what the
pre-flight would report, and because it turned out to answer the question.

| | `lab-a` | `cloud` | |
|---|---|---|---|
| vCenter | 8.0.3 build 24674346 | 8.0.3 build 25413364 | ok |
| SSO domain | `vsphere.local` | `cloud.zpod.io` | different → credentials required |
| instanceUuid | `af9de5b3-…` | `2c8f1b07-…` | both readable |
| certificate | SHA-1 obtainable | SHA-1 obtainable | ok |
| ESXi | 8.0.3 build 24859861 | 8.0.3 build 24414501 | ok |
| CPU | Xeon Gold 6242R | Xeon Gold 6242R | identical — no EVC needed |
| EVC baseline | none | none | fine here; nothing protects it if the hardware ever diverges |
| vMotion vmknic | `vmk1` 172.20.244.x, **MTU 9000** | `vmk0` 10.60.60.x, **MTU 1500** | **blocked** |
| portgroups | 38 across 4 switches | 2 on one switch | mapping required |
| datastores | 12 (NFS, VMFS, vSAN) | 1 (NFS) | capacity check required |

**Verdict for this pair: it would not work today**, and not for any reason a UI could
paper over. The two vMotion networks are unroutable private ranges at different sites, and
the MTUs disagree. Everything else — versions, CPUs, certificates, identity — passes.

That is a good argument for building the pre-flight *first* and the migration second: the
check is useful on its own, and on this pair it is the entire answer.

---

### 4. Open questions

- **Credentials for the far side.** `ServiceLocator.NamePassword` wants the destination
  vCenter's username and password. Both environments are registered here, so the material is
  in hand — but this tool has never handed a stored secret to anything except the vCenter it
  belongs to, and doing so would mean the source vCenter receives the destination's
  password. Worth checking whether `SessionManager.AcquireCloneTicket` on the destination is
  accepted in `ServiceLocator.credential` instead; a one-shot ticket would avoid it entirely.
  **This is a decision about what the tool does with a secret, not an implementation detail.**
- **Where it lives.** An action behind `x` is the obvious home, but every other action there
  acts within one vCenter. This one needs a destination picker spanning environments, which
  makes it closer to the deploy wizard than to a one-key action.
- **Enhanced linked mode vs. detached.** The two registered environments are detached, which
  is both the harder case and the likely one — a lab and a provider. Build for that.
- **Failure midway.** A move that fails after the copy has started leaves state on both
  sides. What the tool says then matters more than the happy path.
- **Licensing.** Cross-vCenter vMotion is an Enterprise Plus feature. Whether that is
  checkable through the API before attempting, or only discoverable by being refused, is
  unknown.

### 5. Not in scope

- Bulk migration. One VM, chosen deliberately, is the point; a loop over forty is a
  different tool with different confirmations.
- Anything that changes the VM as it moves — resizing, renaming, re-platforming. A move
  moves.
- Cold migration of powered-off VMs as a separate feature. It is the same call with fewer
  prerequisites, and falls out for free.
