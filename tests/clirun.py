"""Running the console script, in this process, against a session of your choosing.

Three suites needed the same twelve lines — the dry-run sweep, the documented-command
sweep, and the live tier that stopped calling library functions and started running
commands — and the twelve lines are the ones that matter: `main()` rather than the Typer
app, because `main` is where a `ZcliError` becomes the exit code an operator actually gets,
and `sys.argv` rather than `CliRunner`'s argument list, because the global flags are hoisted
out of `sys.argv` before Click ever sees them.
"""

from __future__ import annotations

import sys
from contextlib import redirect_stdout
from io import StringIO

# Exit codes worth naming, from `zcli_vsphere/errors.py`.
OK = 0
USAGE = 2
NOT_FOUND = 4
CRASHED = 5


# Every phrasing a dry run is allowed to end on. All of them say the same thing — the
# estate was not touched — and a command that says none of them has printed a plan the
# reader has to *assume* was only a plan.
PROMISE = ("would", "already", "nothing sent", "nothing was changed",
           "nothing was transferred", "nothing was written", "nothing was created",
           "nothing was deleted", "nothing was removed", "nothing was reverted")


def promises_nothing_happened(text: str) -> bool:
    lowered = text.lower()
    return any(phrase in lowered for phrase in PROMISE)


class Mutated(AssertionError):
    """Raised the moment a run touches something that would change an estate."""


def forbid_mutation(monkeypatch) -> None:
    """Every path from a command to a change, closed.

    `ops.task` and `ops.progress` are the two funnels every vSphere task goes through;
    `_reconfigure` is the one that does not return a task handle. The mount pair talks to
    HostStorageSystem directly, the vApp membership pair moves VMs between pools, and
    `datasets._ask` is the REST write. A command that gets past all of them has not changed
    anything.
    """
    from zcli_vsphere import datasets, guest, importer, mounts, ops, settings, vapps, xvmotion

    def refuse(name):
        def stop(*_a, **_kw):
            raise Mutated(f"this run called {name}")
        return stop

    # Not every task is a change. Searching a datastore is a *read* that vCenter answers
    # with a task, so `datastore files list` funnels through `ops.task` exactly as a power
    # on does — and a trap on the funnel alone made a listing look like a mutation.
    real_task = ops.task

    def guarded_task(handle, **kwargs):
        description = str(getattr(getattr(handle, "info", None), "descriptionId", "") or "")
        if description.startswith("host.DatastoreBrowser"):
            return real_task(handle, **kwargs)
        raise Mutated(f"this run ran the task {description or 'unnamed'}")

    monkeypatch.setattr(ops, "task", guarded_task)

    # `settings.write` is the newest path from a command to a change, and the only one
    # that does not go through a task: `UpdateOptions` returns nothing and takes effect
    # immediately, so nothing above would have caught it.
    # The guest-operations writes go over Tools rather than through a task, so each is its
    # own funnel: `guest.start` carries both `run` and `--detach`, the rest are the file
    # writes and the kill.
    for module, name in ((ops, "progress"), (ops, "_reconfigure"), (settings, "write"),
                         (ops, "clone"), (ops, "destroy"),
                         (mounts, "mount"), (mounts, "remove"),
                         (vapps, "add_members"), (vapps, "remove_members"),
                         (datasets, "_ask"),
                         (guest, "start"), (guest, "kill"), (guest, "upload"),
                         (guest, "mkdir"), (guest, "remove"), (guest, "move"),
                         # The host, vApp, alarm and template writes that do not return a
                         # task handle, trapped by name since the dry runs in front of them
                         # landed — a sweep that cannot see the call cannot prove it was
                         # not made.
                         (ops, "maintenance"), (ops, "service_start"), (ops, "service_stop"),
                         (ops, "service_restart"), (ops, "service_set_policy"),
                         (ops, "acknowledge_alarm"), (ops, "clear_alarms"),
                         (vapps, "destroy"), (importer, "unsync_template"),
                         (xvmotion, "migrate")):
        monkeypatch.setattr(module, name, refuse(f"{module.__name__}.{name}"))


def invoke(monkeypatch, argv: list[str], *, session=None, answers=None, guest_login=True):
    """`(result, output)` for one command line. `session=None` uses the recorded estate.

    `answers` feeds `typer.confirm`, so a test can decline a destructive prompt — the only
    way to test a confirmation at all — or accept one deliberately. `guest_login=False`
    withholds the fixture's guest login, for the tests about what happens without one.
    """
    import os

    import typer
    from typer.testing import CliRunner

    from zcli_vsphere.cli import Ctx, main

    if session is not None:
        monkeypatch.setattr(Ctx, "session", lambda self, name=None: session)
        # The fixture's guests answer one login, and it is the lab's own. Exported here so a
        # documented `vm guest …` line runs against the fixture the way it runs against the
        # lab, rather than stopping at a password prompt there is nobody to answer. A test
        # that set its own wins — that is how a wrong password is tested.
        from zcli_vsphere.demo import GUEST_PASSWORD, GUEST_USER, DemoSession

        if guest_login and isinstance(session, DemoSession):
            for name, value in (("ZCLI_VSPHERE_GUEST_USER", GUEST_USER),
                                ("ZCLI_VSPHERE_GUEST_PASSWORD", GUEST_PASSWORD)):
                if name not in os.environ:
                    monkeypatch.setenv(name, value)
    if answers is not None:
        replies = list(answers)
        monkeypatch.setattr(typer, "confirm",
                            lambda *_a, **_kw: replies.pop(0) if replies else False)
    monkeypatch.setattr(sys, "argv", ["zcli-vsphere", *argv])

    wrapper = typer.Typer(add_completion=False)

    @wrapper.command()
    def _entry() -> None:
        main()

    buffer = StringIO()
    with redirect_stdout(buffer):
        result = CliRunner().invoke(wrapper, [])
    return result, buffer.getvalue() or result.stdout or ""


def demo_session():
    """A fresh recorded estate, and the inventory cache emptied with it."""
    from zcli_vsphere.demo import DemoSession

    return DemoSession()


def commands_reading_the_dry_run_flag() -> dict[str, str]:
    """`{"vm on": "ops_cmds.command"}` for every command whose body reads `state.dry_run`.

    Derived rather than listed, so the sweeps cannot fall behind the tool. Read off the
    function object rather than by name: half the commands here are closures called
    `command`, and a scan that matched on the name credited `vm export` with a dry run it
    did not have — which is how the missing one was found.

    The honest limit: a command that reads the flag only inside a helper it calls — rather
    than in its own body, which is where all of them read it today — would not be found.
    """
    import inspect

    import typer.main

    from zcli_vsphere.cli import app as cli_app

    def walk(cmd, path=()):
        subs = getattr(cmd, "commands", None)
        if subs:
            for name, sub in subs.items():
                if getattr(sub, "hidden", False) and getattr(sub, "commands", None):
                    continue          # an alias group: `ds` is `datastore`
                yield from walk(sub, (*path, name))
            return
        if not getattr(cmd, "hidden", False):
            yield " ".join(path), cmd

    found: dict[str, str] = {}
    for path, cmd in walk(typer.main.get_command(cli_app)):
        callback = getattr(cmd, "callback", None)
        function = getattr(callback, "__wrapped__", callback)
        if function is None:
            continue
        try:
            body = inspect.getsource(function)
        except (OSError, TypeError):        # pragma: no cover - a builtin would land here
            continue
        if "dry_run" in body:
            found[path] = f"{function.__module__.rsplit('.', 1)[-1]}.{function.__name__}"
    return found


__all__ = ["CRASHED", "NOT_FOUND", "OK", "PROMISE", "USAGE", "Mutated",
           "commands_reading_the_dry_run_flag", "demo_session", "forbid_mutation", "invoke",
           "promises_nothing_happened"]
