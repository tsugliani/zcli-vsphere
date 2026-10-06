"""What you can *do* to an object, as data.

One table per object type, in the same spirit as the column descriptors: the detail screen
renders whatever is listed here, so adding an action is one record rather than a new
screen. Each entry knows whether it needs confirming and whether it needs the object
powered on or off, which is what lets the screen grey out an action instead of letting you
press it and read a failure.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .. import importer, ops, vapps


@dataclass(frozen=True)
class Action:
    key: str  # the keystroke that runs it
    label: str  # what it says on screen
    run: Callable  # (session, row) -> str
    # What state the object has to be in. A single state, or several when more than one
    # is legitimate — a suspended VM is powered on by the same call a powered-off one is,
    # and greying that out is refusing the operation somebody opened the pane for. Hosts
    # use `inMaintenance` / `notInMaintenance`, which are not power states at all.
    needs: str | tuple[str, ...] | None = None
    confirm: str | None = None  # a warning to show before running
    prompt: str | None = None  # ask for one value first
    # How tall the prompt's field is. One line for a number or a name; several for a value
    # that is a paragraph — the keystroke sequence — which a one-line box scrolled sideways
    # so that neither its start nor its end was on screen.
    prompt_lines: int = 1
    note: str = ""
    # Some entries are not operations at all: they open a screen and let the operator work
    # there. Services, the console links and cross-vCenter vMotion were each a special case
    # in the runner before this field existed, which is two too many for one idea.
    opens: str | None = None
    # What the key is *called* on screen, when Textual's name for it is not what is on the
    # keycap: `plus_sign` is a fine binding and a poor label.
    key_label: str = ""
    # A precondition the page behind the pane does *not* already show. `needs` covers
    # power state, which is on the page in three places — so a greyed `power on` needs no
    # explanation. Nothing on the page says whether VMware Tools is answering, so a greyed
    # `shutdown guest` with nothing beside it is a row that looks broken rather than
    # unavailable. Named here, explained by `REQUIREMENTS`, shown only when it is the thing
    # blocking the action.
    requires: str = ""
    # This one does not come back. Marked rather than inferred from the label, because
    # "delete template" removes a catalog entry and "destroy" removes disks, and a list
    # that greps for a word is a list that misses the next verb somebody uses. Drawn in
    # red with a `⚠`, so the row that cannot be undone does not look like the four above
    # it — the actions pane is a list you arrow through, and every row in one colour is a
    # list where nothing stands out.
    destructive: bool = False
    # One of the verbs `ops.refuse_if_protected` stops on a management appliance. Marked
    # for the same reason `destructive` is: the pane greys these on a protected VM and
    # says why, instead of letting the row run and the operator read the refusal — the
    # same rule Tools already gets, applied to the guard.
    guarded: bool = False


@dataclass
class ScreenAction:
    """An entry in the shared actions pane that a *screen* runs, not the session.

    The services pane and the template manager both offer operations on something that is
    not an inventory object — a host service, a catalog entry — so they dispatch to one of
    their own methods rather than to `Action.run(session, row)`. Both defined this class
    inside the method that used it, identically, which is where the "three places, only
    one of them is the dataclass" note below comes from.

    The fields the pane reads are here with the defaults it expects, so an entry cannot
    reach `ActionScreen` missing one.
    """

    key: str
    label: str
    method: str  # the name of the method on the screen that opened the pane
    needs: str | tuple[str, ...] | None = None
    confirm: str | None = None
    prompt: str | None = None
    note: str = ""
    requires: str = ""
    destructive: bool = False
    guarded: bool = False
    opens: str | None = None
    key_label: str = ""


def shown_key(action) -> str:
    """The key as it appears on a keycap.

    A function rather than a property because the actions pane draws records from three
    places — this table, the services screen's own operations and the template manager's —
    and only one of them is this dataclass. A field added here would be an AttributeError
    raised from a screen that has nothing to do with it, which is how it was found.
    """
    return getattr(action, "key_label", "") or action.key


def _vm(fn):
    """Adapt an ops function that takes the managed object."""
    return lambda session, row, value=None: fn(row["obj"])


VM_ACTIONS = (
    # Suspended counts: resuming is `PowerOnVM_Task`, the same call, and it is exactly
    # what somebody opens this pane for on a suspended VM.
    # Every power action asks first, including the gentle ones. A guest shutdown is polite
    # to the operating system and abrupt to whoever is using what it serves, and the pane
    # is arrowed through — the row under the cursor is one Enter from running. The
    # confirmations differ because the risks do: what each one says is what that particular
    # call actually does to the guest.
    # The sentences are `ops.CONSEQUENCE`, shared with the command line: the design asks
    # for the same words on both surfaces, and this table had its own for a release.
    Action("p", "power on", _vm(ops.power_on), needs=("poweredOff", "suspended"),
           confirm=ops.CONSEQUENCE["power on"]),
    # `requires` rather than a note: `ops.shutdown` refuses without Tools and says so, so
    # offering the row as runnable is offering a keystroke whose only outcome is an error.
    # The note used to read `needs Tools` on every VM, including the ones where Tools was
    # answering — a prerequisite stated at somebody it does not apply to.
    Action(
        "s", "shutdown guest", _vm(ops.shutdown), needs="poweredOn", requires="tools",
        confirm=ops.CONSEQUENCE["shutdown"], guarded=True,
    ),
    Action("r", "restart guest", _vm(ops.restart), needs="poweredOn", requires="tools",
           confirm=ops.CONSEQUENCE["restart"], guarded=True),
    Action(
        "o", "power off", _vm(ops.power_off), needs=("poweredOn", "suspended"),
        confirm=ops.CONSEQUENCE["power off"], guarded=True,
    ),
    Action(
        "e", "reset", _vm(ops.reset), needs="poweredOn",
        confirm=ops.CONSEQUENCE["reset"], guarded=True,
    ),
    Action(
        "k", "send keys",
        lambda session, row, value: _send_keys(row["obj"], value),
        needs="poweredOn",
        prompt='Sequence, e.g. root @enter "pw" @enter',
        prompt_lines=4,
    ),
    Action(
        "c", "screenshot", lambda session, row, value=None: _screenshot(session, row),
        needs="poweredOn",
    ),
    # Opens a pane rather than reporting a 200-character URL into a one-line status bar.
    Action("l", "console links", lambda session, row, value=None: _console(session, row),
           note="web + vmrc", opens="console"),
    # The three doors into the guest, over Tools, beside the other ways of talking to it
    # (`k`, `c`, `l`) and nowhere near `d`/`o`/`e`. All three open a pane and run nothing on
    # the keystroke: the operations inside them — kill, upload, delete — are confirmed
    # there, where the row they act on is under the cursor. `t` for the process list, as
    # `top`; `f` for the files. `!` is what "run a shell command" is called in vim, less,
    # mutt and ranger, and it is nobody's reflex for anything else — the same grounds `+`
    # was chosen on for the NFS datastore; shifted on QWERTY and QWERTZ, unshifted on
    # AZERTY, present on all of them. It is the one of the three that is guarded: a command
    # inside a management appliance is an outage by another route, and `ops.IMPACTING`
    # lists it so a declared or recognised VM greys the row.
    Action("t", "guest processes", lambda session, row, value=None: "",
           needs="poweredOn", requires="tools", note="list · kill", opens="guest-ps"),
    Action("exclamation_mark", "run in guest", lambda session, row, value=None: "",
           needs="poweredOn", requires="tools", note="a command, and its output",
           opens="guest-run", key_label="!", guarded=True),
    Action("f", "guest files", lambda session, row, value=None: "",
           needs="poweredOn", requires="tools", note="browse · download · upload",
           opens="guest-files"),
    # `V` beside `X`, so the pair reads as what it is: vMotion within this vCenter,
    # cross-vCenter vMotion out of it. Uppercase for the same reason `X` is — a migration
    # is not something a neighbouring keystroke should start by accident.
    # The three migrations are guarded like the command they share: `move` and `xvmotion`
    # are in the registry, and a vMotion of the vCenter's own appliance is the call that
    # ends the session carrying it out. Greyed here, so the pane is never opened on a row
    # the command would refuse.
    Action("V", "vMotion", lambda session, row, value=None: "",
           note="another host here", opens="vmotion", guarded=True),
    # `X`, not `x`: `x` is the actions pane itself, and a migration to another vCenter is
    # not something a neighbouring keystroke should ever start by accident.
    # `S` for storage, beside `V` for the host move: the two halves of "move this VM",
    # one key apart, both opening a pane rather than acting on the keystroke.
    # No power gate. A relocate moves a VM's disks whether it is running or not — cold is
    # the *easier* of the two, it needs no vMotion licence and vCenter is happier about it
    # — and `vm move --datastore` has never asked. So the pane greyed out the one case that
    # always works, on the argument that the pane is "about the live case" because that is
    # the one with a progress bar worth watching. Reported from the app.
    Action("S", "svMotion", lambda session, row, value=None: "",
           note="to another datastore", opens="svmotion", guarded=True),
    Action("X", "xvMotion", lambda session, row, value=None: "",
           note="move to another vCenter", opens="xvmotion", guarded=True),
    Action(
        "g", "grow disk", lambda session, row, value: _grow(row["obj"], value),
        prompt="disk1=80G", guarded=True,
    ),
    # Off only, like the command: the alternative vCenter offers is to schedule the change
    # for the next power cycle, which alters a machine hours after anybody asked.
    Action(
        # Uppercase, with the other operations that move or rebuild a machine — `V`, `S`,
        # `X`, `D`. Not `u`: that is *Available Updates* on a host, which opens a pane and
        # runs nothing, and an entry that acts has no business borrowing a letter another
        # screen already binds to something harmless.
        "U", "upgrade hardware", _vm(ops.upgrade_hardware), needs="poweredOff",
        note="newest the host supports",
        confirm=ops.CONSEQUENCE["hardware upgrade"], guarded=True,
    ),
    # `n` for network. It was `w` for wiring, because `n` had been "new snapshot" before
    # snapshots came off this surface — but that association is years dead, the guard that
    # keeps snapshots read-only asserts it by *label* rather than by letter now, and `w`
    # was a letter nobody guesses for a NIC. Beside the other things you change about a VM
    # rather than beside the power keys: moving a leg to another portgroup is a
    # reconfigure, not an operation on the running guest.
    Action("n", "modify NIC connection", lambda session, row, value=None: "",
           note="portgroup per adapter", opens="nics", guarded=True),
    Action(
        "d", "destroy", _vm(ops.destroy),
        # The same sentence the command line's confirmation uses, because it is the same
        # decision: two surfaces describing one destroy in two ways is two levels of
        # alarm for one operation.
        confirm="the Virtual Machine and related files will be DELETED",
        destructive=True, guarded=True,
    ),
)

TEMPLATE_ACTIONS = (
    # Opens the deploy form rather than prompting for a name. A clone needs a folder, a
    # pool, a datastore, its NIC map and its OVF answers; asking only for the name left
    # vCenter to refuse the rest with `VirtualMachine.clone parameter invalid`, which is
    # not a sentence anybody can act on.
    Action("D", "deploy from this", lambda session, row, value=None: "",
           note="name · placement · networks", opens="deploy"),
    Action(
        "d", "delete template", lambda session, row, value=None: _destroy_template(row),
        confirm=importer.DESTROY_TEMPLATE_CONSEQUENCE,
        destructive=True, guarded=True,
    ),
)

# Offered on the two things that have a release line. Not appended to every type the way
# the inspector is: a datastore has no build number, and an entry that opens an empty pane
# is worse than no entry.
RELEASES = Action("u", "Available Updates", lambda session, row, value=None: "",
                  note="release notes", opens="releases")


HOST_ACTIONS = (
    # Guarded, as the command is: entering is what evacuates a host, and a declared host
    # is one the operator said not to. Leaving is the direction the estate wants.
    Action(
        "m", "enter maintenance", lambda session, row, value=None: _maintenance(row, True),
        confirm=ops.CONSEQUENCE["maintenance"],
        needs="notInMaintenance", guarded=True,
    ),
    # `M`, not `x`: `x` is what opened this pane, on every screen in the app, and a key
    # that opens a pane everywhere and performs an operation once you are in it is exactly
    # the reflex this design removed. Paired with `m` — lower case enters maintenance,
    # upper case leaves it.
    Action("M", "exit maintenance", lambda session, row, value=None: _maintenance(row, False),
           needs="inMaintenance"),
    # Start/stop and enable/disable are four different decisions, so they get a screen
    # rather than four keys on this pane.
    Action("s", "services", lambda session, row, value=None: "", note="ssh · shell · ntp",
           opens="services"),
)

VAPP_ACTIONS = (
    # The same rule as the VM pane, and more so: a vApp's power actions reach every member
    # at once, in the order the vApp declares.
    Action("p", "power on", lambda session, row, value=None: vapps.power_on(row["obj"]),
           confirm=vapps.CONSEQUENCE["power on"]),
    # Every way the members go down at once is guarded; `power on` is the one that is not.
    Action("s", "shutdown", lambda session, row, value=None: vapps.shutdown(row["obj"]),
           note="ordered, honours stop actions",
           confirm=vapps.CONSEQUENCE["shutdown"], guarded=True),
    Action(
        "o", "power off", lambda session, row, value=None: vapps.power_off(row["obj"]),
        confirm=vapps.CONSEQUENCE["power off"], guarded=True,
    ),
    # `z`, not `u`: `u` opens the release list on a host and on the vCenter, and a key
    # that means "what updates are available" on two object types and "suspend this one"
    # on a third is the drift the keymap rules exist to stop. `z` is nobody's reflex and
    # reads as sleep, which is what a suspend is.
    Action("z", "suspend", lambda session, row, value=None: vapps.suspend(row["obj"]),
           confirm=vapps.CONSEQUENCE["suspend"], guarded=True),
)

DATASTORE_ACTIONS = (
    # NFS only, and the condition says so rather than the action failing when pressed: a
    # VMFS datastore is a LUN, and "mounting it elsewhere" is a rescan on the other host,
    # which is a different operation with a different failure mode.
    Action("m", "mount on other hosts", lambda session, row, value=None: "",
           note="NFS · adds, never removes", needs="nas", opens="mount"),
    # Not `n` or `N`: the first is the next-match key where panes search, the second opens
    # the Networks lens in the explorer, and a key that means one thing in one place and
    # something else here is the drift the keymap rules exist to stop. `+` is what adding
    # is called, and it is nobody's reflex for anything else.
    Action("plus_sign", "add an NFS datastore", lambda session, row, value=None: "",
           note="new share, on the hosts you pick", opens="add-datastore",
           key_label="+"),
    # `d` is what taking a thing away is called on every other type here — destroy a VM,
    # delete a template — and a key that means "remove" in two places and something else
    # in a third is the drift the keymap rules exist to stop. NFS only, like `m`: removing
    # a VMFS datastore is an operation on a LUN and this is not it.
    # Guarded as `ds rm` is — the TUI gets no shortcut past a check the CLI makes.
    Action("d", "remove from hosts", lambda session, row, value=None: "",
           note="NFS · refuses while anything is registered on it", needs="nas",
           opens="remove", guarded=True),
)

ACTIONS: dict[str, tuple[Action, ...]] = {
    "ds": DATASTORE_ACTIONS,
    "vm": VM_ACTIONS,
    "tpl": TEMPLATE_ACTIONS,
    "h": (*HOST_ACTIONS, RELEASES),
    "va": VAPP_ACTIONS,
    # The vCenter has no operations of its own here — but it has a release line, and that
    # is the pane an operator opens it for.
    "vc": (RELEASES,),
    # Networks, clusters and folders are read-only here on purpose: their useful
    # operations belong to the objects inside them. A datastore has two of its own —
    # mounting an existing share on more hosts, and adding a new one — and neither
    # subtracts anything.
}


# Offered on every type, appended rather than repeated in each table — and the reason the
# pane opens at all for a datastore or a network, which have no operations of their own.
# Reading an object is not an operation on it, so it sits apart from the ones that act.
INSPECT = Action("i", "Object Inspector",
                 lambda session, row, value=None: "",
                 note="raw VMODL", opens="inspector")


def for_row(row: dict) -> tuple[Action, ...]:
    """Every action for this object, with the inspector last.

    Last on purpose: the list is ordered by what an operator reaches for, and this is the
    one you open when the ordinary views have not answered the question.
    """
    return (*ACTIONS.get(row.get("tag", ""), ()), INSPECT)


# The states that are not power states. Kept beside `available` rather than inside it so
# that adding one is adding a row, which is the same rule the rest of this file follows.
CONDITIONS = {
    "inMaintenance": lambda row: _in_maintenance(row) is True,
    "notInMaintenance": lambda row: _in_maintenance(row) is False,
    # A datastore backed by an NFS share. Read from the row's own type where the listing
    # already carries it, and off the object otherwise — a VMFS datastore greys the entry
    # out rather than offering an operation that cannot work on it.
    "nas": lambda row: _is_nas(row),
}


def _is_nas(row: dict) -> bool:
    kind = (row.get("summary.type") or "").upper()
    if kind:
        return kind.startswith("NFS")
    info = getattr(row.get("obj"), "info", None)
    return getattr(info, "nas", None) is not None


def _in_maintenance(row: dict) -> bool | None:
    """Whether a host is in maintenance mode. `None` when the row cannot say."""
    if "runtime.inMaintenanceMode" in row:
        return bool(row["runtime.inMaintenanceMode"])
    runtime = getattr(row.get("obj"), "runtime", None)
    flag = getattr(runtime, "inMaintenanceMode", None)
    return bool(flag) if flag is not None else None


@dataclass(frozen=True)
class Requirement:
    """A precondition that is not visible on the page, and what to say when it fails.

    Separate from `needs` because the two want different things on screen. `needs` is a
    power state, which the page shows in the header, the identity section and the tree —
    so a greyed `power on` explains itself and a note beside it would be the third copy.
    A requirement is something the operator cannot see from the pane: greying the row is
    then only half a message, and the missing half is which condition to go and fix.
    """

    holds: Callable[[dict], bool | None]  # None: the row cannot say
    reason: str


def _tools_running(row: dict) -> bool | None:
    """Whether the guest's VMware Tools is answering. `None` when the row cannot say."""
    status = row.get("guest.toolsRunningStatus")
    if status is None:
        guest = getattr(row.get("obj"), "guest", None)
        status = getattr(guest, "toolsRunningStatus", None)
    return status == "guestToolsRunning" if status else None


# One row per requirement, the same rule the rest of this file follows. The reason is
# written as the pane will show it: lower case, present tense, naming the condition rather
# than the failure — `requires VMware Tools`, not `no Tools`.
REQUIREMENTS = {
    "tools": Requirement(holds=_tools_running, reason="requires VMware Tools"),
}


def _state_ok(action: Action, row: dict) -> bool:
    """Whether `needs` holds. The power half of the question."""
    if action.needs is None:
        return True
    wanted = (action.needs,) if isinstance(action.needs, str) else action.needs
    for name in wanted:
        condition = CONDITIONS.get(name)
        if condition is not None:
            # A row that cannot say is not a row to grey out: the object may simply have
            # been collected without that property.
            if condition(row) or _in_maintenance(row) is None:
                return True
            continue
        state = row.get("runtime.powerState") or row.get("_state")
        if not state and row.get("obj") is not None:
            state = getattr(getattr(row["obj"], "runtime", None), "powerState", None)
        if state == name:
            return True
    return False


def _requirement_ok(action, row: dict) -> bool:
    """Whether the named requirement holds. A row that cannot say is not greyed out —
    the same rule `_state_ok` follows for a property the collector did not fetch."""
    requirement = REQUIREMENTS.get(getattr(action, "requires", "") or "")
    return True if requirement is None else requirement.holds(row) is not False


def _guard_reason(action, row: dict) -> str | None:
    """Why the guard would refuse this action on this row, or ``None``.

    Asked only of `guarded` entries, and answered from the row the way `protection_of`
    does everywhere: the pane must grey exactly what `refuse_if_protected` will refuse,
    or the grey is a promise the guard does not keep.
    """
    return ops.protection_of(row) if getattr(action, "guarded", False) else None


def available(action: Action, row: dict) -> bool:
    """Whether the preconditions hold, so the screen can grey it out rather than fail.

    An action offered from a state it cannot run in is an action that fails when pressed,
    which teaches an operator to distrust the whole pane — so the answer to "can this run"
    is one function, and everything that draws the list asks it.
    """
    return (_state_ok(action, row) and _requirement_ok(action, row)
            and _guard_reason(action, row) is None)


def blocked_by(action, row: dict) -> str:
    """Why a greyed row is greyed, where the reason is not already on the page.

    Empty for a state precondition: `power on` on a running VM is greyed and says nothing,
    because the power state is the first thing on the page behind the pane. Empty, too,
    when the state is what fails — a VM that is off does not need to be told its Tools is
    not answering, and naming the second reason for a row blocked by the first is how a
    list of operations turns into a list of problems.

    A guarded row on a protected VM says `protected`, and no more: the PROTECTED chip at
    the top of the page carries the product, and six rows each repeating it would be the
    third copy the Tools note was written to avoid.
    """
    if not _state_ok(action, row):
        return ""
    if not _requirement_ok(action, row):
        return REQUIREMENTS[action.requires].reason
    return "protected" if _guard_reason(action, row) else ""


# ── the few actions that need more than a single ops call ────────────────────


def _send_keys(vm, sequence: str) -> str:
    import shlex

    from .. import keystrokes

    items = shlex.split(sequence)
    encoded = keystrokes.encode(items)
    sent = keystrokes.send(vm, encoded)
    return f"{sent} key events sent"


def _screenshot(session, row) -> str:
    """Capture the console, and leave the path where it can be pasted.

    The message says where the file went, which is the one thing you then need somewhere
    else — a ticket, a chat, an image viewer — and selecting it out of a terminal by hand
    is the sort of small friction that makes a feature not worth using. Absolute, because
    a bare `vcsa.png` pasted into another application means nothing.
    """
    from pathlib import Path

    _ds_path, png = ops.screenshot(session, row["obj"])
    target = (Path.cwd() / f"{row['name']}.png").resolve()
    target.write_bytes(png)

    if _to_clipboard(str(target)):
        return f"wrote {target} · path copied"
    return f"wrote {target}"


def _to_clipboard(text: str) -> bool:
    """Textual's clipboard first, the local helpers second.

    Textual writes OSC 52, which reaches the clipboard of the machine the *terminal* is on
    — the right one when the app is running over ssh, and the only one reachable then.
    Called back on the UI thread because this runs in the action worker, and the driver
    that writes the escape sequence belongs to the app.
    """
    from .. import clipboard

    try:
        from textual.app import active_app

        app = active_app.get()
    except Exception:  # noqa: BLE001 - not running under Textual: the CLI path
        app = None

    if app is not None:
        try:
            app.call_from_thread(app.copy_to_clipboard, text)
            return True
        except Exception:  # noqa: BLE001 - fall through to the local helpers
            pass
    return clipboard.copy(text)


def _console(session, row) -> str:
    urls = ops.console_url(session, row["obj"])
    return urls["ui"]


def _grow(vm, spec: str) -> str:
    from ..cli.ops_cmds import _parse_size
    from ..errors import UsageError

    if "=" not in spec:
        raise UsageError("expected disk=size", detail=f"got {spec}")
    disk, _, size = spec.partition("=")
    result = ops.grow_disk(vm, disk.strip(), _parse_size(size))
    if not result["changed"]:
        return "already that size"
    return f"{result['from_gb']:.0f} GB → {result['to_gb']:g} GB"


def _deploy(session, row, name: str) -> str:
    from ..cli.sync_cmds import _deploy_one

    source = row["obj"]
    values = {k: (v or "", "template") for k, v, _label in ops.vapp_properties(source)}
    _deploy_one(
        session, source, name, source.parent, source.resourcePool, None, None, values, {},
        power_on=False,
    )
    session.invalidate("vm")
    return f"deployed {name}"


def _destroy_template(row) -> str:
    ops.task(row["obj"].Destroy_Task())
    return "template destroyed"


def _maintenance(row, enter: bool) -> str:
    return ops.maintenance(row["obj"], enter)
