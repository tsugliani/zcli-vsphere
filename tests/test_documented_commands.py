"""The command lines in the documentation, run.

`tests/test_parity.py` walks the command tree for every documented line and checks that the
subcommand exists and every option is one that command takes. That caught the fault it was
written for — a `--json` written after the subcommand — and it cannot catch the next one,
because a line that parses is not a line that works. `find --fields name,ST,VER` parsed for
a week after `ST` was renamed to `STATUS`; the website printed it, with a hand-written table
of output underneath, and nothing ran it.

So this runs them, against the recorded estate, with every path to vCenter booby-trapped.
Two things make it honest rather than decorative:

* **The exit code is the assertion.** 0 is "it worked", 4 is "no such object *here*" — the
  documentation names hosts and VMs from three different labs and the fixture is one of
  them — and 1 is a confirmation nobody answered. 2 is a usage error and 5 is a crash, and
  a documented command line may be neither.
* **Every line that is not run says why**, by command or by line, and an entry that stops
  matching anything fails the test. Skipping quietly is how a sweep becomes a decoration.
"""

from __future__ import annotations

import pathlib
import re
import shlex
from functools import cache

import pytest

from tests.clirun import demo_session, forbid_mutation, invoke
from tests.docs import documented_commands

pytestmark = pytest.mark.unit


# ── what is not run here, and why ────────────────────────────────────────────
#
# By command. Anything reaching outside this process — the network, the local config, a
# terminal — or needing a real vCenter to answer at all.
NOT_RUN: dict[str, str] = {
    "tui": "launches the full-screen app",
    "doctor": "probes the local machine and the network",
    "env add": "prompts for every value",
    "env test": "probes a vCenter over the network — TCP, TLS, login, privileges",
    "env list": "reads the operator's own registered environments",
    "vm xvmotion": "moves a VM to a second vCenter — needs one; covered live",
    "env version": "fetches release feeds over the network",
    "config path": "prints a path on the machine it runs on",
    "config passphrase set": "prompts for the new passphrase; with no stdin Click aborts first",
    "config passphrase change": "prompts for the current and the new passphrase",
    "config passphrase remove": "prompts for the current passphrase to unlock first",
    "vm guest login": "prompts for the guest password and writes the local config",
    "host ssh": "execs ssh",
    "vm ssh": "execs ssh",
    "host esxcli": "runs a live esxcli round trip — the fixture has no esxcli handler; "
                   "covered live",
    "template add": "fetches the OVF descriptor over the network",
    "template cache": "downloads an OVA",
    "vm screenshot": "writes a PNG the fixture cannot render",
    # These three the fixture genuinely cannot answer, and the live tier runs them instead
    # — see tests/test_live_cli.py, which drives the documented lines against a real
    # vCenter for exactly this reason.
    "task": "the fixture has no task manager to page through — covered live",
    "template sync": "needs a catalogued OVA and a real placement — covered live",
    "vm deploy": "needs a catalogued OVA and a real placement — covered live",
    # SPBM is a side endpoint (/pbm/sdk) the recorded estate has no answer for, so every
    # `policy` verb — the reads and the CRUD alike, `rm` included because its dry run still
    # resolves the policy through SPBM — is covered live in tests/test_live_cli.py.
    "policy storage list": "reads SPBM, which the fixture has no endpoint for — covered live",
    "policy storage get": "reads SPBM, which the fixture has no endpoint for — covered live",
    "policy storage vms": "reads SPBM, which the fixture has no endpoint for — covered live",
    "policy storage create": "writes to SPBM, which the fixture has no endpoint for — covered live",
    "policy storage rm": "resolves through SPBM, which the fixture has no endpoint for — covered live",
}

# By line, for the ones whose *arguments* are what the fixture cannot serve.
# A documented line carrying an unexpanded shell variable is a *template* — the loop on
# the memory page is `host settings set mgmt-domain-cl01 $k 0`, and `$k` is not a setting.
# Running it asserts that an unset variable produces a usage error, which is true of every
# shell everywhere and says nothing about this tool. Matched on the `$name` form only, so
# a price, a jq filter or a regex containing a bare `$` is still swept.
_SHELL_VARIABLE = re.compile(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?")

FIXTURE_CANNOT: dict[str, str] = {
    "-s physical-nics": "a host's configuration sections need a real host — covered live",
    "-s storage-devices": "a host's configuration sections need a real host — covered live",
    # Data sets are REST-only, and the fixture refuses REST on purpose (`demo._RefusedRest`)
    # so that a screenshot cannot depend on a network. tests/test_datasets.py drives them
    # against a stub that answers, and the live tier against a real vCenter.
    "vm guest list": "data sets are REST-only; the fixture refuses REST by design",
    "vm guest get-all": "data sets are REST-only; the fixture refuses REST by design",
    # `inspect` reads a host's configuration through the object rather than through any
    # collected property — the same reason `host info -s storage-devices` is live-only.
    "inspect esxi": "a host's configuration needs a real host — covered live",
    # Tags are REST, like data sets, and the fixture refuses REST on purpose.
    "tag list": "tags are REST-only; the fixture refuses REST by design",
    "vm tag list": "tags are REST-only; the fixture refuses REST by design",
    "tag vms": "tags are REST-only; the fixture refuses REST by design",
    # `env info` reports what a vCenter answered — it has to have answered.
    "env info": "the version and scope of a vCenter this fixture is not connected to",
    # The catalog is *local* config, and the suite redirects the config directory to a
    # fresh one — so there is nothing catalogued to ask about. `tests/test_config.py`
    # seeds a catalog and drives these against it.
    "template info": "the catalog is local config, and the suite's is deliberately empty",
    # The recorded estate has no snapshot manager: `CreateSnapshot_Task` is a call the
    # fixture does not answer, and a snapshot is state rather than a property to record.
    # tests/test_live_cli.py takes and removes a five-node tree against a real vCenter,
    # including two nodes deliberately sharing a name.
    "vm snapshot create": "the fixture has no snapshot manager — covered live",
    # `template inspect` reads a URL. A suite that fetches somebody's web server is a suite
    # that fails on a train — `tests/test_ovf.py` drives the reader against a local archive.
    "template inspect": "it reads an OVA over the network, which no test should do",
}

# Lines that document a *failure*: the page shows the error on purpose, so the error is
# what this asserts. Each is the exit code the page prints underneath it.
DOCUMENTED_FAILURES: dict[str, int] = {
    "find vcsa --type vm --fields name,nope": 2,     # unknown field, with the list of real ones
    "vm info zbox-35 --section nope": 2,             # unknown section, with the list of real ones
    # The vSAN reference shows the refusal itself: an upload to the root of a vSAN
    # datastore, which vCenter would answer with HTTP 500 after taking the whole transfer.
    "datastore files upload ./zbox-13.6.ova mgmt-domain-cl01-ds-vsan01:/plop": 2,
    # The 0.3.15 highlight is the refusal: `vm rm` on a protected appliance is blocked
    # before the plan or the prompt — and the fixture's sddcmgr is protected by its
    # Photon guest OS, so the guard fires here exactly as it does on the lab.
    "vm rm sddcmgr": 2,
}

# 0 did it · 4 no such object in *this* estate · 1 a confirmation nobody answered.
ALLOWED = {0, 1, 4}


def _leaf(argv: list[str]):
    """`(path, click command)` for the deepest subcommand the line names."""
    import typer.main

    from zcli_vsphere.cli import app as cli_app

    command = typer.main.get_command(cli_app)
    path: list[str] = []
    for token in argv:
        if token.startswith("-"):
            continue
        subs = getattr(command, "commands", None)
        if not subs or token not in subs:
            break
        command = subs[token]
        path.append(token)
    return " ".join(path), command


def _without_globals(argv: list[str]) -> list[str]:
    """`-e cloud vm list` → `vm list`: one recorded estate answers for every environment."""
    from zcli_vsphere.cli import GLOBAL_FLAGS

    rest, skip = [], False
    for token in argv:
        if skip:
            skip = False
            continue
        name = token.split("=", 1)[0]
        if name in GLOBAL_FLAGS:
            skip = GLOBAL_FLAGS[name] and "=" not in token
            continue
        rest.append(token)
    return rest


def _takes_a_value(command, option: str) -> bool:
    from zcli_vsphere.cli import GLOBAL_FLAGS

    for param in getattr(command, "params", []):
        if option in getattr(param, "opts", []) + getattr(param, "secondary_opts", []):
            return not getattr(param, "is_flag", False)
    return bool(GLOBAL_FLAGS.get(option))


def _needs_an_argument(command) -> bool:
    """A command that takes a positional, written with none of them.

    "`zcli-vsphere vm info` shows every section" is a sentence about a command, and it is
    indistinguishable from a command line until you notice the argument is missing. Not
    only the *required* ones: `vm on` takes an optional ref and refuses with nothing to act
    on, which is right for the command and useless as a test of the documentation.
    """
    return any(getattr(param, "param_type_name", "") == "argument"
               for param in getattr(command, "params", []))


@cache
def _in_the_repository() -> frozenset[str]:
    """Every file this repository carries, as paths relative to its root.

    Tracked files rather than files on disk, and that distinction is the whole point of
    this function. See `_names_a_local_file`.
    """
    import subprocess

    root = pathlib.Path(__file__).resolve().parent.parent
    listed = subprocess.run(["git", "ls-files"], cwd=root,
                            capture_output=True, text=True, check=False).stdout.split("\n")
    return frozenset(name for name in listed if name)


def _is_here(value: str) -> bool:
    """Is this path something the repository carries?

    Not `Path.exists()`, which was the test and which made **collection depend on the
    working directory**. A 1 GB `zbox-13.6.ova` left in the root after a template run is
    gitignored and invisible to `git status`, and it made two documented `upload` lines
    collectable on that machine and nowhere else — so the test count differed by two
    between a laptop and CI, and the README badge, which is checked against a count taken
    on whichever machine ran it, went red on a number rather than on the code.
    """
    root = pathlib.Path(__file__).resolve().parent.parent
    try:
        relative = pathlib.Path(value).expanduser().resolve().relative_to(root)
    except (ValueError, OSError):
        return False
    return str(relative) in _in_the_repository()


def _names_a_local_file(command, path: str, argv: list[str]) -> bool:
    """A documented line whose *local* file argument the reader supplies.

    `datastore files upload ./debian.iso NFS-05:/ISOS` is a real command line and
    `./debian.iso` is the reader's ISO, not one in this repository — so running it here
    exits 2 on the file rather than on anything the tool got wrong. Read off the parameter's
    declared type rather than guessed from the string: Click knows which arguments are paths
    and this scanner should not have to.

    "Not here" means *the repository does not carry it*, on every machine — never "this
    working directory happens not to have one".
    """
    def is_a_path(param) -> bool:
        # By the type's *name* rather than its class: Typer wraps Click's `Path` in its own
        # `TyperPath`, and the name is what both agree on.
        return getattr(getattr(param, "type", None), "name", "") in ("path", "file",
                                                                     "filename")

    rest = argv[len(path.split()):]
    positional = [token for token in rest if not token.startswith("-")]
    arguments = [param for param in getattr(command, "params", [])
                 if getattr(param, "param_type_name", "") == "argument"]
    for param, value in zip(arguments, positional, strict=False):
        if is_a_path(param) and not _is_here(value):
            return True
    for index, token in enumerate(rest):
        if not token.startswith("-"):
            continue
        param = next((item for item in getattr(command, "params", [])
                      if token.split("=", 1)[0] in getattr(item, "opts", [])), None)
        if param is None or not is_a_path(param):
            continue
        value = token.split("=", 1)[1] if "=" in token else (
            rest[index + 1] if index + 1 < len(rest) else "")
        # `-` is stdin, which this sweep has none of: the documented line is `--from-json -`
        # piped from something, and running it here reads an empty stream.
        if value == "-":
            return True
        if value and not _is_here(value):
            return True
    return False


def _missing_a_required_option(command, argv: list[str]) -> bool:
    """`datastore add NFS-06` — the rest of the example is behind an HTML span.

    A page that formats an example with markup inside it leaves the scanner holding the
    line up to the first tag. What survives is a real command with real arguments and no
    `--server`, which exits 2 for a reason that has nothing to do with the documentation.
    """
    written = {token.split("=", 1)[0] for token in argv if token.startswith("-")}
    for param in getattr(command, "params", []):
        if getattr(param, "param_type_name", "") != "option":
            continue
        if getattr(param, "required", False) and not written & set(param.opts):
            return True
    return False


def _runnable() -> list[tuple[str, str, list[str]]]:
    """`(source, line, argv)` for every documented line this sweep can run.

    Fragments are dropped rather than failed: a page that writes an example inside HTML,
    or a sentence that carries on past the command, leaves the scanner holding half a line,
    and half a line is a usage error about the scanner rather than about the tool.
    """
    out: list[tuple[str, str, list[str]]] = []
    for source, line in documented_commands():
        try:
            argv = _without_globals(shlex.split(line)[1:])
        except ValueError:
            continue
        if not argv:
            continue
        path, command = _leaf(argv)
        if not path or path in NOT_RUN:
            continue
        if getattr(command, "commands", None):
            continue                     # a group named in prose, not a command line
        if any(token.endswith(",") for token in argv):
            continue                     # a sentence carrying on past the example
        if argv[-1].startswith("-") and _takes_a_value(command, argv[-1]):
            continue                     # cut before the option's value
        if _needs_an_argument(command) and len(argv) == len(path.split()):
            continue                     # `vm info` in a sentence about `vm info`
        if _missing_a_required_option(command, argv):
            continue                     # an example cut before the options that make it valid
        if _names_a_local_file(command, path, argv):
            continue                     # the reader's own ISO, JSON or key file
        if any(marker in line for marker in FIXTURE_CANNOT):
            continue
        if _SHELL_VARIABLE.search(line):
            continue                     # a template, not a command line
        out.append((source, line, argv))
    return out


RUNNABLE = _runnable()


def test_the_documentation_prints_enough_command_lines_to_be_worth_running():
    """A canary on the scanner rather than on the tool.

    Every filter above can silently empty this sweep — a change to the token rule, a page
    rewritten in HTML, an over-broad skip — and an empty sweep passes every other test in
    this file.
    """
    assert len(RUNNABLE) >= 60, f"only {len(RUNNABLE)} documented lines are being run"


@pytest.mark.parametrize("source,line,argv",
                         RUNNABLE, ids=[f"{line[:60]}" for _s, line, _a in RUNNABLE])
def test_a_documented_command_line_runs(monkeypatch, source, line, argv):
    from tests.clirun import commands_reading_the_dry_run_flag

    path, _command = _leaf(argv)
    expected = next((code for text, code in DOCUMENTED_FAILURES.items() if text in line), None)

    forbid_mutation(monkeypatch)
    # A documented line that changes something is run as a dry run: the plan is the part
    # this can check, and the trap above is what proves it was only a plan.
    prefix = ["--dry-run"] if path in commands_reading_the_dry_run_flag() else []
    result, out = invoke(monkeypatch, [*prefix, *argv], session=demo_session())

    if expected is not None:
        assert result.exit_code == expected, (
            f"{source} documents this failing with {expected}, and it exited "
            f"{result.exit_code}: `{line}`")
        return
    assert result.exit_code in ALLOWED, (
        f"{source} prints `{line}` — it exited {result.exit_code}"
        + (f" ({type(result.exception).__name__})" if result.exception else "")
        + f"\n{out[-600:]}")


def test_nothing_is_skipped_for_a_reason_that_stopped_applying():
    """A skip list nobody prunes is how a sweep quietly stops covering things.

    Both dictionaries are checked against what the documentation actually contains, so a
    command that leaves the docs, or an argument nobody writes any more, has to leave here
    too.
    """
    lines = [line for _source, line in documented_commands()]
    paths = set()
    for line in lines:
        try:
            argv = _without_globals(shlex.split(line)[1:])
        except ValueError:
            continue
        if argv:
            path, _command = _leaf(argv)
            paths.add(path)

    unused = sorted(name for name in NOT_RUN if name not in paths)
    assert not unused, f"these are skipped and no longer documented: {unused}"

    never_matched = sorted(text for text in FIXTURE_CANNOT
                           if not any(text in line for line in lines))
    assert not never_matched, f"these skips match no documented line: {never_matched}"

    missing = sorted(text for text in DOCUMENTED_FAILURES
                     if not any(text in line for line in lines))
    assert not missing, f"these documented failures are no longer documented: {missing}"


def test_the_sweep_does_not_collect_differently_on_two_machines(tmp_path, monkeypatch):
    """What this file collects has to depend on the repository and nothing else.

    It did not. A documented `upload` example names an OVA the reader supplies, and the
    filter that drops those lines asked `Path.exists()` — so a gitignored `zbox-13.6.ova`
    left in the root after a template run made two more lines collectable on that machine
    than in a fresh clone. Nothing failed where the file was: the test count did, on CI,
    against a README badge generated where it was not, which is a red suite about a number.
    """
    root = pathlib.Path(__file__).resolve().parent.parent

    assert _is_here(str(root / "README.md")), "a file the repository carries is here"
    assert not _is_here(str(root / "no-such-file.ova"))

    # The case that caused it: present on disk, absent from the repository.
    stray = root / "zcli-collection-probe.ova"
    stray.write_text("not a real OVA")
    try:
        assert stray.exists()
        assert not _is_here(str(stray)), (
            "an untracked file in the working directory must not change what is collected")
    finally:
        stray.unlink()

    assert not _is_here("/etc/hosts"), "a path outside the repository is never here"
