#!/usr/bin/env python
"""Write the agent skill from the command tree, so it cannot describe a tool that moved.

An agent reading a hand-written reference is the same failure the README's command table
had, with a worse ending: by 0.2.5 sixteen commands in that table did not exist, and a
person who typed one got an error and moved on. An agent that reads `net list` from a file
does not know the group is `network` now — it retries, reasons about the failure, and picks
something else that runs. The wrong thing running is the failure mode, so the parts that go
stale are read from the code: the version, the global options, the exit codes and every
command in the tree.

The prose around them is written here, in the source, because judgement is not derivable —
which commands are safe to run unattended, what to do before one that is not, and the three
traps that have actually bitten. `tests/test_release.py` fails when the file on disk is not
what this writes, so a release that renames a command cannot ship a skill that names the
old one.

    uv run python tools/agent_skill.py            # rewrite the skill
    uv run python tools/agent_skill.py --check    # say whether it is current
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# At the repository root, beside AGENTS.md, not under `.claude/`: the two are a pair —
# AGENTS.md for an agent working *on* this repo, SKILL.md for one *using* the CLI — and a
# skill that helps any agent drive the tool has no business hidden in one vendor's folder.
SKILL = ROOT / "SKILL.md"

# Commands that only read. Everything absent from this set is treated as a change, which
# is the safe direction to be wrong in: a new read-only command misfiled as a mutation
# costs a `--dry-run`, and a mutation misfiled as a read costs an estate.
READS = frozenset({
    "doctor", "event", "find", "get", "get-all", "info", "inspect", "list", "ls", "path",
    "related", "settings", "show", "status", "targets", "task", "test", "tree", "version",
    "vmknics", "vms",
    # Inside the guest: `ps` lists, `download` writes only to the agent's own disk. `run`,
    # `kill`, `upload`, `mkdir`, `rm`, `mv`, `login` and `logout` are absent on purpose.
    "ps", "download",
})

# Commands that take the terminal over. An agent must not start any of them: they wait for
# a human, and an automated caller gets a hung process rather than an answer.
INTERACTIVE = frozenset({"tui", "ssh", "console", "edit", "keys", "screenshot"})


def _tree() -> list[tuple[str, str]]:
    """`(group, leaf)` for every visible leaf, borrowed from the README's generator."""
    sys.path.insert(0, str(ROOT / "tools"))
    from readme_commands import _tree as walk

    return walk()


def _global_options() -> list[tuple[str, str]]:
    """The flags that apply to every command, from the app itself."""
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    skip = {"--install-completion", "--show-completion", "--help", "--version"}
    out = []
    for param in typer.main.get_command(cli_app).params:
        names = "`" + "`, `".join(param.opts) + "`"
        if any(opt in skip for opt in param.opts):
            continue
        out.append((names, (param.help or "").replace("\n", " ")))
    return out


def _exit_codes() -> list[tuple[int, str]]:
    """Read from the exception classes, which are what actually sets them."""
    from zcli_vsphere import errors

    meaning = {
        0: "Success — including a `--dry-run` that resolved cleanly",
        1: "Unexpected internal error. Worth reporting, not retrying",
        2: "Usage or validation: bad flag, missing property, a refused operation",
        3: "Connection, TLS, authentication or privilege. **The one worth retrying**",
        4: "Object not found, or a name that matched more than one thing",
        5: "The vSphere task itself failed. The fault message is printed",
        6: "Aborted — an operator declined, or the run was interrupted",
        7: "Partial success in a bulk operation. Read the payload to see what landed",
    }
    codes = {0, 1}
    for name in dir(errors):
        found = getattr(errors, name)
        if isinstance(found, type) and issubclass(found, errors.ZcliError):
            codes.add(found.exit_code)
    return [(code, meaning[code]) for code in sorted(codes) if code in meaning]


def _command_table() -> str:
    groups: dict[str, list[str]] = {}
    for group, leaf in _tree():
        groups.setdefault(group, []).append(leaf)

    lines = ["| Group | Reads | Changes something |", "| --- | --- | --- |"]
    for group, leaves in groups.items():
        name = f"`{group}`" if group else "*(top level)*"
        reads = " ".join(f"`{leaf}`" for leaf in leaves if leaf in READS)
        writes = " ".join(f"`{leaf}`" for leaf in leaves
                          if leaf not in READS and leaf not in INTERACTIVE)
        held = " ".join(f"`{leaf}`" for leaf in leaves if leaf in INTERACTIVE)
        if held:
            writes = (writes + " " if writes else "") + f"⛔ {held}"
        lines.append(f"| {name} | {reads or '—'} | {writes or '—'} |")
    return "\n".join(lines)


def skill() -> str:
    from zcli_vsphere import __version__

    options = "\n".join(f"| {names} | {help_text} |" for names, help_text
                        in _global_options())
    codes = "\n".join(f"| `{code}` | {meaning} |" for code, meaning in _exit_codes())
    reads = ", ".join(f"`{verb}`" for verb in sorted(READS))
    held = ", ".join(f"`{verb}`" for verb in sorted(INTERACTIVE))

    return f"""---
name: zcli-vsphere
description: >-
  Query and operate VMware vSphere from the command line with `zcli-vsphere` — list and
  inspect VMs, hosts, clusters, datastores, networks, tags, vApps and OVA templates as
  JSON, and carry out lifecycle operations against one vCenter or several at once. Use
  whenever a task mentions vCenter, ESXi, vSphere, a VM, a datastore, a portgroup, an
  OVA/OVF template, or the `zcli-vsphere` command itself.
---

<!-- generated by tools/agent_skill.py from v{__version__} — do not edit by hand -->

# zcli-vsphere, for an agent

A CLI and a TUI over the same vSphere inventory. **You want the CLI.** The TUI is a
full-screen application for a human at a keyboard; starting it from an automated caller
gets a process that waits forever instead of an answer.

Everything below is generated from the command tree of **v{__version__}**. When something
here disagrees with `--help`, `--help` is right and this file is stale — say so.

## The contract

Four things make this tool safe to drive, and all four are worth using every time.

```sh
zcli-vsphere --json vm list
```

- **`--json` on any listing or `info`.** Stable field names, `null` where a value is
  genuinely unknown, and an `env` field on every row whenever a run spans more than one
  vCenter — a moref is unique inside one vCenter and not across four.
- **Confirmations.** Reads never prompt. A command that changes something asks first, and
  `-y` is the only thing that skips it — pass it on the mutating command, and reads just run.
- **Errors and warnings go to stderr.** Standard output stays parseable, so a partial
  answer still pipes into `jq`.
- **Exit codes are stable.** Branch on them rather than on message text.

| Code | Meaning |
| --- | --- |
{codes}

`3` is the connection family and is the only one worth retrying. A `2` will fail again.

## Which vCenter

Precedence is one rule with no exceptions: **flag → environment variable → stored config.**

```sh
zcli-vsphere -e cloud vm list                 # one registered environment
zcli-vsphere -e "cloud, timetest" vm list     # a named subset, in one call
zcli-vsphere --all-envs --json find 10.60.60.54   # every registered environment, live
```

With nothing registered at all — a container, CI — set `ZCLI_VSPHERE_HOST`,
`ZCLI_VSPHERE_USER` and `ZCLI_VSPHERE_PASSWORD`. Never put a password in a command line.

## Before you change anything

Commands that only read are safe to run whenever you need the answer. **Everything else
changes an estate somebody depends on**, and the rule is the same one a careful operator
follows:

1. **Resolve it first.** `--dry-run` resolves the whole plan, prints it, and exits `0`
   having touched nothing. It works on every mutating command.
2. **Show the plan and get a human's agreement** before running it for real.
3. **Then run it**, with `-y` on the mutating command so it does not stall on the
   confirmation (reads never prompt, and `-y` is the only thing that skips it).

```sh
zcli-vsphere --dry-run datastore add NFS-06 --server filer.lab --folder /export/NFS-06 --vmknic vmk1
```

The verbs that only read: {reads}.

Never start these — they hold the terminal and wait for a person: {held}.

## Every command

`⛔` marks the interactive ones. Anything in the third column changes state.

{_command_table()}

Aliases exist and are deliberately not listed: `ls` is `list` under a second name, and
`net`/`ds` still work as hidden spellings of `network`/`datastore`. Use the real names.

## Global options

| Option | What it does |
| --- | --- |
{options}

## Getting the shape of an answer

Do not guess field names — ask.

```sh
zcli-vsphere vm list --fields ?          # every extra column this listing offers
zcli-vsphere vm info zbox-01 --section ? # every section this object has
zcli-vsphere vm info zbox-01 -s storage --json   # just that section
zcli-vsphere <group> <command> --help    # the real flags, always current
```

Listings also take `--filter` (substring, repeatable), `--tag category:tag` (ANDed),
`--sort column` (`-` to reverse) and `-n/--limit`. Prefer narrowing in the tool over
pulling everything and filtering afterwards: each call is a live round trip to vCenter.

## Recipes

```sh
# every powered-on VM whose tools are not running, across two labs
zcli-vsphere -e "cloud, timetest" --json vm list \\
  | jq -r '.[] | select(.pwr=="poweredOn" and .tools!="guestToolsRunning") | "\\(.env) \\(.name)"'

# datastores past 80%, worst first
zcli-vsphere --json --all-envs datastore list \\
  | jq -r 'sort_by(-.used)[] | select(.used > 80) | "\\(.env)\\t\\(.name)\\t\\(.used)%"'

# what is behind, as a work list for a maintenance window
zcli-vsphere --json -e "cloud, timetest" env version \\
  | jq -r '.[] | select(.behind > 0) | "\\(.env)\\t\\(.name)\\t\\(.running) → \\(.available)"'

# an address off a firewall log, against every registered vCenter
zcli-vsphere --all-envs --json find 10.60.60.54 | jq -r '.[] | "\\(.env) \\(.type) \\(.name)"'

# one section of one object, straight into a check
zcli-vsphere --json host info esxi11 | jq '.sections.evacuation'
```

## Traps

Each of these has already caught somebody. They are the reason this section exists.

- **A guest data set written with `guest=NONE` looks like a success and is not.**
  `vm guest set` writes a key onto a VM's vCenter object for VMware Tools to read from
  inside — no network needed, which is what makes it worth using on a freshly cloned
  appliance. But every data set declares who may read it from the guest side, and at `NONE`
  the write is accepted, reads back correctly from vCenter, prints a tick, and the guest is
  refused every entry. `vm guest set` defaults it to `READ_ONLY`; if you set access
  yourself, `NONE` is not what you want.
- **A moref is unique inside one vCenter, not across several.** Any run that spans
  environments must key on `env` plus the moref, never the moref alone.
- **`null` is not `false`.** `template list --json` emits `null` for an environment that
  would not answer and `false` for one that answered "not synced". They lead to opposite
  next actions.
- **Commands were renamed in 0.3.0** — `net`→`network`, `ds`→`datastore`,
  `vm templates`→`vm template list`, `tasks`/`events`→`task`/`event`, `updates`→
  `env version`, and more. The table above is generated from what exists now; anything
  else you have seen may predate it. `CHANGELOG.md` has the full list.
- **Snapshots can be created, removed and reverted — each guarded more than the last.**
  `create` costs disk, `rm` cannot be undone, and `revert` throws away everything written
  since the snapshot. `rm` and `revert` draw the plan, make you type the name, and resolve
  the node by its **id** — read bare off `snapshot tree` (`vm snapshot rm <vm> 7`), because
  `#` opens a comment in a shell. A name is refused when two snapshots of one VM share it.
- **Impacting actions on a management appliance are refused, and no flag skips it.** A
  power-off, shutdown, reset, restart, hardware upgrade, destroy, `snapshot revert` or
  `snapshot rm` is refused outright on the vCenter this session connects through *and* on
  any Broadcom/VMware management appliance (a second vCenter, an NSX / SDDC / Aria node),
  recognised from its OVF product stamp. `-y` does **not** get past it — do not try to.
  Reads, power-on and `snapshot create` are unaffected; if a change to
  an appliance is genuinely intended, it is done from the vSphere Client, not this tool.
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true",
                        help="exit 1 if the skill on disk is not what this would write")
    args = parser.parse_args(argv)

    fresh = skill()
    current = SKILL.read_text() if SKILL.exists() else ""

    if args.check:
        if fresh == current:
            print("the agent skill is current")
            return 0
        print("the agent skill is stale — run: uv run python tools/agent_skill.py",
              file=sys.stderr)
        return 1

    if fresh == current:
        print("the agent skill is already current")
        return 0
    SKILL.parent.mkdir(parents=True, exist_ok=True)
    SKILL.write_text(fresh)
    print(f"wrote {SKILL.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
