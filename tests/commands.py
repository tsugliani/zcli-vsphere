"""Every command in the CLI, with arguments good enough to invoke it.

Derived from the command tree rather than listed, for the same reason the panes are: a
test that reads a hand-written list covers what somebody remembered to add to it. The
only hand-written thing here is what to *skip*, and each entry says why.
"""

from __future__ import annotations

SKIP = {
    "tui": "launches the full-screen app, which is not a command-line invocation",
    "doctor": "runs a diagnostic against the local machine, not a vCenter",
    "version": "prints a string and exits before anything else happens",
    # Click handles an aborted prompt inside its own standalone mode and exits 1 before
    # anything of ours runs. Turning standalone mode off to reach it would mean printing
    # every usage error ourselves, which is a worse trade than skipping one command here.
    "env add": "prompts for every value; with no stdin Click aborts before the command runs",
    "config passphrase set": "prompts for the new passphrase; with no stdin Click aborts first",
    "vm guest login": "prompts for the guest user; with no stdin Click aborts before the command runs",
}


def leaf_commands(*, aliases: bool = False) -> list[tuple[list[str], object]]:
    """`([path, to, command], click_command)` for every leaf in the tree.

    Aliases are left out. `ls` is the same command as `list` and the plural spellings are
    the same commands as the singular ones — counting them twice makes every guard that
    enumerates the tree assert things about one command under two names, which is how
    `template ls` came to be tested for behaviour that `template list` is exempt from.
    They are all hidden, and hidden is the mark: a command that does not appear in the
    help is not a second command.
    """
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    def walk(cmd, path=()):
        subs = getattr(cmd, "commands", None)
        if subs:
            for name, sub in subs.items():
                # A hidden *group* is an alias for a visible one — `ds` for `datastore` —
                # so everything under it is a second spelling rather than a second
                # command. Walking into it counted every listing twice.
                if not aliases and getattr(sub, "hidden", False) and getattr(sub, "commands", None):
                    continue
                yield from walk(sub, (*path, name))
            return
        yield list(path), cmd

    return [(path, cmd) for path, cmd in walk(typer.main.get_command(cli_app))
            if aliases or not getattr(cmd, "hidden", False)
            if " ".join(path) not in SKIP and path and path[0] not in SKIP]


def argv_for(path: list[str], command) -> list[str]:
    """The command plus a plausible value for each argument it requires.

    Values are invented — `x`, `1` — because what is being tested is the command's
    behaviour when the *vCenter* misbehaves, not its argument parsing. A command whose
    argument cannot be invented is still invoked; it fails at parsing, which is a clean
    exit and passes the tests that use this.
    """
    argv = list(path)
    for param in getattr(command, "params", []):
        if getattr(param, "param_type_name", "") != "argument":
            continue
        if not getattr(param, "required", False):
            continue
        nargs = getattr(param, "nargs", 1)
        value = "1" if "int" in str(getattr(param, "type", "")).lower() else "x"
        argv += [value] * (nargs if isinstance(nargs, int) and nargs > 0 else 1)
    # Options that are required carry the same treatment: a missing one exits 2 before
    # the command runs, which would make a fault sweep pass without testing anything.
    for param in getattr(command, "params", []):
        if getattr(param, "param_type_name", "") != "option":
            continue
        if not getattr(param, "required", False):
            continue
        argv += [param.opts[0], "x"]
    return argv


def takes_all_envs(command) -> bool:
    return "--all-envs" in {opt for param in getattr(command, "params", [])
                            for opt in getattr(param, "opts", [])}


__all__ = ["SKIP", "argv_for", "leaf_commands", "takes_all_envs"]
