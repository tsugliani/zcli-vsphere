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
