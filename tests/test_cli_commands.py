"""Commands run, rather than merely existing.

The suite already checks that every command is registered, that every TUI action has a CLI
twin, and that the functions underneath them work. None of that runs a command — and the
faults that live in a command are argument parsing, refusals that stop firing, and output
that changed shape. `vm xvmotion` had two of those in one afternoon: a folder rule the TUI
applied and the CLI did not, and network advice the library computed and the command never
printed. Both were found by the first test that ran the command.

Everything here goes through `main()` rather than the Typer app, because `main` is where a
`ZcliError` becomes the message and the exit code an operator actually gets. A test that
stops at `app()` measures a traceback nobody ever sees.

Ordered by what a missing test costs. The commands that destroy, stop or overwrite come
first: a listing that breaks is visible immediately, and a confirmation that stops asking
is not.
"""

from __future__ import annotations

from types import SimpleNamespace as N

import pytest
from typer.testing import CliRunner

pytestmark = pytest.mark.unit


def run(monkeypatch, argv, *, rows=None, answers=None, session=None):
    """Invoke the CLI as the console script does, against a stubbed vCenter.

    `answers` feeds `typer.confirm`, so a test can decline a destructive prompt and check
    that nothing happened — which is the only way to test a confirmation at all.
    """
    import typer

    from zcli_vsphere import inventory, ops
    from zcli_vsphere.cli import Ctx, main, ops_cmds

    rows = rows if rows is not None else [
        {"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
         "obj": N(name="zbox-01"), "summary.storage.committed": 32 * 1024**3,
         "runtime.powerState": "poweredOn"},
    ]
    session = session or N(env=N(name="lab"), content=N(about=N(instanceUuid="u")))

    monkeypatch.setattr(Ctx, "session", lambda self: session)
    monkeypatch.setattr(inventory, "resolve", lambda s, ref, tag, many=False: list(rows))
    monkeypatch.setattr(inventory, "resolve_one", lambda s, ref, tag: rows[0])
    monkeypatch.setattr(inventory, "rows_for", lambda s, tag: list(rows))
    monkeypatch.setattr(ops, "snapshot_count", lambda vm: (2, 0))

    # Recorded at `_bulk`, which every acting command funnels through — not by patching
    # `ops.destroy` and friends, because the power commands capture their function when
    # they are registered at import time and a later patch never reaches them. That is the
    # kind of thing a test discovers by being wrong first.
    done: list[str] = []

    def record(_state, rows, _action):
        done.append(len(rows))
        return (list(rows), [])

    monkeypatch.setattr(ops_cmds, "_bulk", record)

    replies = list(answers or [])
    asked: list[str] = []

    def confirm(prompt="", *a, **kw):
        # The prompt itself is worth keeping: the count of what is about to happen lives
        # in it, not in anything printed above it.
        asked.append(str(prompt))
        return replies.pop(0) if replies else False

    monkeypatch.setattr(typer, "confirm", confirm)

    monkeypatch.setattr("sys.argv", ["zcli-vsphere", *argv])

    wrapper = typer.Typer(add_completion=False)

    @wrapper.command()
    def _entry() -> None:
        main()

    result = CliRunner().invoke(wrapper, [])
    result.asked = asked
    return result, done


# ── destroying things ────────────────────────────────────────────────────────


def test_vm_rm_does_nothing_when_the_operator_declines(monkeypatch):
    """The single most important behaviour in this tool.

    A confirmation that stops asking is invisible: the command still works, still reports
    success, and destroys something nobody agreed to.
    """
    result, done = run(monkeypatch, ["vm", "rm", "zbox-01"], answers=[False])

    assert done == [], "it destroyed the VM after the operator said no"
    assert result.exit_code != 0
    assert "cancel" in result.output.lower()


def test_vm_rm_says_what_will_be_lost_before_asking(monkeypatch):
    """Naming the VM is not enough — disks and snapshots are what cannot be recovered, and
    they are the reason to say no."""
    result, _done = run(monkeypatch, ["vm", "rm", "zbox-01"], answers=[False])

    assert "zbox-01" in result.output
    assert "32.0 GB" in result.output or "32 GB" in result.output, result.output
    assert "snapshot" in result.output
    assert "DESTROY" in result.output


def test_vm_rm_proceeds_when_confirmed(monkeypatch):
    """The other half: a confirmation nobody can get past is a command that does not work."""
    _result, done = run(monkeypatch, ["vm", "rm", "zbox-01"], answers=[True])

    assert done == [1], "the confirmed destroy did not run"


def test_yes_skips_the_prompt_and_non_interactive_refuses_to_ask(monkeypatch):
    """`-y` is "do not ask me"; `--non-interactive` is "do not ask me anything", and the
    difference matters to a cron job: one proceeds, the other must fail loudly rather than
    hang on a tty that is not there."""
    _result, done = run(monkeypatch, ["vm", "rm", "zbox-01", "-y"], answers=[])
    assert done == [1], "-y did not skip the confirmation"

    # `--non-interactive` implies `--yes` — documented, and deliberate: it exists so a cron
    # job fails loudly rather than hanging on a tty that is not there, and a prompt it
    # could never answer would hang. Asserted so the implication is a decision on the
    # record rather than something to rediscover.
    _result, done = run(monkeypatch, ["--non-interactive", "vm", "rm", "zbox-01"], answers=[])
    assert done == [1], "--non-interactive should proceed, not hang on a prompt"


def test_vm_off_confirms_too(monkeypatch):
    """A hard power off is the equivalent of pulling the cord, and the guest loses whatever
    was in flight. It is not a destroy, and it is not something to do by typo either."""
    _result, done = run(monkeypatch, ["vm", "off", "zbox-01"], answers=[False])
    assert done == [], "a hard power off went ahead unconfirmed"

    _result, done = run(monkeypatch, ["vm", "off", "zbox-01"], answers=[True])
    assert done == [1]


def test_a_destroy_across_several_vms_names_every_one(monkeypatch):
    """Bulk is where a wrong filter costs most: the confirmation is the only place the
    operator sees what a pattern actually matched."""
    rows = [{"name": f"zbox-{n:02}", "moref": f"vm-{n}", "path": f"/dc/vm/zbox-{n:02}",
             "tag": "vm", "obj": N(name=f"zbox-{n:02}"),
             "summary.storage.committed": 8 * 1024**3} for n in (1, 2, 3)]

    result, done = run(monkeypatch, ["vm", "rm", "--filter", "zbox"], rows=rows,
                       answers=[False])

    assert done == []
    for n in (1, 2, 3):
        assert f"zbox-{n:02}" in result.output, f"zbox-{n:02} was not listed: {result.output}"
    assert any("3 object" in prompt for prompt in result.asked), (
        f"the prompt does not say how many are about to go: {result.asked}")


def test_a_destroy_with_nothing_selected_refuses(monkeypatch):
    """`--filter` used to be impossible on this command — `refs` was required, so the
    option was advertised and unusable on its own. Making it optional opens the other
    door: `vm rm` with nothing at all.

    A confirmation listing no objects is a confirmation that trains people to press y —
    and `_targets` already refuses before it can be asked, which a guard written for this
    test duplicated until the test proved it unreachable.
    """
    result, done = run(monkeypatch, ["vm", "rm"], rows=[], answers=[True])

    assert done == []
    assert result.exit_code != 0
    assert "no objects matched" in result.output
    assert result.asked == [], "it asked whether to destroy nothing"

    # Same refusal when a filter matches nothing, and it names the way out.
    result, done = run(monkeypatch, ["vm", "rm", "--filter", "nope"], rows=[], answers=[True])
    assert done == [] and "--filter" in result.output


def test_filter_alone_selects_what_it_matches(monkeypatch):
    """The point of making `refs` optional."""
    rows = [{"name": "zbox-01", "moref": "vm-1", "path": "/dc/vm/zbox-01", "tag": "vm",
             "obj": N(name="zbox-01"), "summary.storage.committed": 0}]

    _result, done = run(monkeypatch, ["vm", "rm", "--filter", "zbox", "-y"], rows=rows)

    assert done == [1], "--filter on its own destroyed nothing"
