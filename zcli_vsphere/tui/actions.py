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

from .. import ops, vapps


@dataclass(frozen=True)
class Action:
    key: str  # the keystroke that runs it
    label: str  # what it says on screen
    run: Callable  # (session, row) -> str
    needs: str | None = None  # "poweredOn" / "poweredOff" precondition
    confirm: str | None = None  # a warning to show before running
    prompt: str | None = None  # ask for one value first
    note: str = ""
    # Some entries are not operations at all: they open a screen and let the operator work
    # there. Services, the console links and cross-vCenter vMotion were each a special case
    # in the runner before this field existed, which is two too many for one idea.
    opens: str | None = None


def _vm(fn):
    """Adapt an ops function that takes the managed object."""
    return lambda session, row, value=None: fn(row["obj"])


VM_ACTIONS = (
    Action("p", "power on", _vm(ops.power_on), needs="poweredOff"),
    Action(
        "s", "shutdown guest", _vm(ops.shutdown), needs="poweredOn",
        note="needs Tools",
    ),
    Action("r", "restart guest", _vm(ops.restart), needs="poweredOn", note="needs Tools"),
    Action(
        "o", "power off", _vm(ops.power_off), needs="poweredOn",
        confirm="pulls the cord — the guest is not asked to shut down",
    ),
    Action(
        "e", "reset", _vm(ops.reset), needs="poweredOn",
        confirm="hard reset, like the button",
    ),
    Action(
        "k", "send keys",
        lambda session, row, value: _send_keys(row["obj"], value),
        needs="poweredOn",
        prompt='Sequence, e.g. root @enter "pw" @enter',
    ),
    Action(
        "c", "screenshot", lambda session, row, value=None: _screenshot(session, row),
        needs="poweredOn",
    ),
    # Opens a pane rather than reporting a 200-character URL into a one-line status bar.
    Action("l", "console links", lambda session, row, value=None: _console(session, row),
           note="web + vmrc", opens="console"),
    # `V` beside `X`, so the pair reads as what it is: vMotion within this vCenter,
    # cross-vCenter vMotion out of it. Uppercase for the same reason `X` is — a migration
    # is not something a neighbouring keystroke should start by accident.
    Action("V", "vMotion", lambda session, row, value=None: "",
           note="another host here", opens="vmotion"),
    # `X`, not `x`: `x` is the actions pane itself, and a migration to another vCenter is
    # not something a neighbouring keystroke should ever start by accident.
    Action("X", "xvMotion", lambda session, row, value=None: "",
           note="move to another vCenter", opens="xvmotion"),
    Action(
        "g", "grow disk", lambda session, row, value: _grow(row["obj"], value),
        prompt="disk1=80G",
    ),
    Action(
        "d", "destroy", _vm(ops.destroy),
        confirm="destroys the VM, its disks and all its snapshots",
    ),
)

TEMPLATE_ACTIONS = (
    Action(
        "D", "deploy from this", lambda session, row, value: _deploy(session, row, value),
        prompt="New VM name",
    ),
    Action(
        "d", "delete template", lambda session, row, value=None: _destroy_template(row),
        confirm="removes the template from this vCenter",
    ),
)

# Offered on the two things that have a release line. Not appended to every type the way
# the inspector is: a datastore has no build number, and an entry that opens an empty pane
# is worse than no entry.
RELEASES = Action("u", "Available Updates", lambda session, row, value=None: "",
                  note="release notes", opens="releases")


HOST_ACTIONS = (
    Action(
        "m", "enter maintenance", lambda session, row, value=None: _maintenance(row, True),
        confirm="evacuates or refuses depending on DRS",
    ),
    Action("x", "exit maintenance", lambda session, row, value=None: _maintenance(row, False)),
    # Start/stop and enable/disable are four different decisions, so they get a screen
    # rather than four keys on this pane.
    Action("s", "services", lambda session, row, value=None: "", note="ssh · shell · ntp",
           opens="services"),
)

VAPP_ACTIONS = (
    Action("p", "power on", lambda session, row, value=None: vapps.power_on(row["obj"])),
    Action("s", "shutdown", lambda session, row, value=None: vapps.shutdown(row["obj"]),
           note="ordered, honours stop actions"),
    Action(
        "o", "power off", lambda session, row, value=None: vapps.power_off(row["obj"]),
        confirm="immediate — ignores stop order and stop actions",
    ),
    Action("u", "suspend", lambda session, row, value=None: vapps.suspend(row["obj"])),
)

ACTIONS: dict[str, tuple[Action, ...]] = {
    "vm": VM_ACTIONS,
    "tpl": TEMPLATE_ACTIONS,
    "h": (*HOST_ACTIONS, RELEASES),
    "va": VAPP_ACTIONS,
    # The vCenter has no operations of its own here — but it has a release line, and that
    # is the pane an operator opens it for.
    "vc": (RELEASES,),
    # Datastores, networks, clusters and folders are read-only here on purpose: their
    # useful operations belong to the objects inside them.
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


def available(action: Action, row: dict) -> bool:
    """Whether the precondition holds, so the screen can grey it out rather than fail."""
    if action.needs is None:
        return True
    state = row.get("runtime.powerState") or row.get("_state")
    if not state and row.get("obj") is not None:
        state = getattr(getattr(row["obj"], "runtime", None), "powerState", None)
    return state == action.needs


# ── the few actions that need more than a single ops call ────────────────────


def _send_keys(vm, sequence: str) -> str:
    import shlex

    from .. import keystrokes

    items = shlex.split(sequence)
    encoded = keystrokes.encode(items)
    sent = keystrokes.send(vm, encoded)
    return f"{sent} key events sent"


def _screenshot(session, row) -> str:
    from pathlib import Path

    _ds_path, png = ops.screenshot(session, row["obj"])
    target = Path.cwd() / f"{row['name']}.png"
    target.write_bytes(png)
    return f"wrote {target}"


def _console(session, row) -> str:
    urls = ops.console_url(session, row["obj"])
    return urls["html5"]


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
